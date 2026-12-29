// Pure optimiser maths. No DOM, no rounding inside the maths.
// Classic script so that index.html also works when opened from disk.
(function () {
  'use strict';

  const EPS = 1e-9; // tolerance on every ">=" threshold
  const TIE = 1e-12; // savings rates closer than this are equal
  const MAX_COMBOS = 2000;
  const MAX_LITRES = 500; // keeps the cent-by-cent search small enough for the browser

  const voucherTotal = (combo, s) => combo.reduce((sum, n, i) => sum + n * s.vouchers[i].value, 0);
  const requiredSpend = (combo, s) => combo.reduce((sum, n, i) => sum + n * s.vouchers[i].minSpend, 0);
  const vouchersUsed = (combo) => combo.reduce((sum, n) => sum + n, 0);

  // The formula itself, for a voucher total V and a combined minimum spend.
  function evaluate(P, V, minSpend, s) {
    const k = s.kioskRate;
    const basis = s.minSpendBasis === 'after_kiosk' ? (1 - k) * P : P;
    let kioskDiscount;
    let beforeCard;
    if (s.order === 'kiosk_first') {
      kioskDiscount = k * P;
      beforeCard = Math.max(0, (1 - k) * P - V);
    } else {
      const rest = Math.max(0, P - V);
      kioskDiscount = k * rest;
      beforeCard = (1 - k) * rest;
    }
    const card = s.card;
    const cardApplied = card.enabled && beforeCard >= card.minFinalSpend - EPS;
    let cardDiscount = 0;
    if (cardApplied) {
      cardDiscount = card.type === 'percent'
        ? Math.min(card.amount * beforeCard, card.cap ?? Infinity)
        : card.amount;
      cardDiscount = Math.min(cardDiscount, beforeCard);
    }
    return {
      eligible: basis >= minSpend - EPS,
      kioskDiscount,
      beforeCard,
      cardApplied,
      cardDiscount,
      final: beforeCard - cardDiscount,
    };
  }

  function computeFill(P, combo, s) {
    const V = voucherTotal(combo, s);
    const r = evaluate(P, V, requiredSpend(combo, s), s);
    return {
      ...r,
      gross: P,
      voucherTotal: V,
      litres: P / s.pricePerLitre,
      costPerLitre: (s.pricePerLitre * r.final) / P,
      savingsRate: 1 - r.final / P,
      deadZone: vouchersUsed(combo) > 0 && s.card.enabled && !r.cardApplied,
    };
  }

  const maxCents = (s) => Math.floor(s.maxLitres * s.pricePerLitre * 100 + 1e-7);
  const maxPump = (s) => maxCents(s) / 100;
  const ceilCents = (dollars) => Math.max(1, Math.ceil(dollars * 100 - 1e-7));

  function describe(cents, firstCents, combo, s) {
    return {
      ...computeFill(cents / 100, combo, s),
      combo: combo.slice(),
      P: cents / 100,
      vouchersUsed: vouchersUsed(combo),
      flat: firstCents < cents,
      flatFrom: firstCents / 100,
    };
  }

  // Source of truth: every whole cent up to P_max.
  function bestByBruteForce(combo, s) {
    const V = voucherTotal(combo, s);
    const minSpend = requiredSpend(combo, s);
    const top = maxCents(s);
    let bestRate = -Infinity;
    let first = 0;
    let last = 0;
    for (let cents = 1; cents <= top; cents++) {
      const P = cents / 100;
      const r = evaluate(P, V, minSpend, s);
      if (!r.eligible) continue;
      const rate = 1 - r.final / P;
      if (rate > bestRate + TIE) {
        bestRate = rate;
        first = cents;
        last = cents;
      } else if (rate >= bestRate - TIE) {
        last = cents; // same rate: prefer the larger fill
      }
    }
    return last ? describe(last, first, combo, s) : null;
  }

  function closedFormValid(s) {
    return s.order === 'vouchers_first'
      && s.minSpendBasis === 'gross'
      && s.vouchers.every((v) => v.minSpend >= v.value)
      && (!s.card.enabled || (s.card.type === 'fixed' && s.card.minFinalSpend >= s.card.amount));
  }

  // The savings rate never rises with P except where the card starts to apply,
  // so only the two ends of each side of that step can be best.
  function bestByClosedForm(combo, s) {
    const V = voucherTotal(combo, s);
    const minSpend = requiredSpend(combo, s);
    const top = maxCents(s);

    let low = ceilCents(minSpend);
    while (!evaluate(low / 100, V, minSpend, s).eligible) low++;
    const candidates = [low, top];

    if (s.card.enabled) {
      let withCard = ceilCents(Math.max(minSpend, V + s.card.minFinalSpend / (1 - s.kioskRate)));
      while (withCard <= top && !evaluate(withCard / 100, V, minSpend, s).cardApplied) withCard++;
      candidates.push(withCard, withCard - 1);
    }

    const rated = candidates
      .filter((c) => c >= low && c <= top)
      .map((c) => ({ c, rate: 1 - evaluate(c / 100, V, minSpend, s).final / (c / 100) }));
    if (!rated.length) return null;
    const bestRate = Math.max(...rated.map((x) => x.rate));
    const tied = rated.filter((x) => x.rate >= bestRate - TIE).map((x) => x.c);
    return describe(Math.max(...tied), Math.min(...tied), combo, s);
  }

  // Voucher combinations whose minimum spend fits in the tank, or null if there are too many.
  function feasibleCombos(s, top = maxPump(s)) {
    const reach = s.minSpendBasis === 'after_kiosk' ? (1 - s.kioskRate) * top : top;
    const combos = [];
    const combo = [];
    function walk(i, spend) {
      if (i === s.vouchers.length) {
        combos.push(combo.slice());
        return combos.length <= MAX_COMBOS;
      }
      const { minSpend, qty } = s.vouchers[i];
      for (let n = 0; n <= qty && spend + n * minSpend <= reach + EPS; n++) {
        combo[i] = n;
        if (!walk(i + 1, spend + n * minSpend)) return false;
      }
      return true;
    }
    return walk(0, 0) ? combos : null;
  }

  // Every voucher combination usable at one pump amount, or null if there are too many.
  function eligibleFills(P, s) {
    const combos = feasibleCombos(s, P);
    return combos && combos
      .map((combo) => ({ ...computeFill(P, combo, s), combo, vouchersUsed: vouchersUsed(combo) }))
      .filter((fill) => fill.eligible);
  }

  // Higher savings rate. On a tie: more voucher money (fewer visits), then fewer vouchers
  // (so a $0 voucher is not wasted), then the larger fill.
  function isBetter(a, b) {
    if (!b) return true;
    if (Math.abs(a.savingsRate - b.savingsRate) > TIE) return a.savingsRate > b.savingsRate;
    if (Math.abs(a.voucherTotal - b.voucherTotal) > EPS) return a.voucherTotal > b.voucherTotal;
    if (a.vouchersUsed !== b.vouchersUsed) return a.vouchersUsed < b.vouchersUsed;
    return a.P > b.P + EPS;
  }

  function optimise(s) {
    const combos = feasibleCombos(s);
    if (!combos) return { tooMany: true, best: null, results: [], mismatch: false };
    const checkClosedForm = closedFormValid(s);
    let mismatch = false;
    let best = null;
    const results = [];
    for (const combo of combos) {
      const brute = bestByBruteForce(combo, s);
      if (checkClosedForm) {
        const closed = bestByClosedForm(combo, s);
        const agree = brute && closed
          ? Math.abs(brute.P - closed.P) < EPS && Math.abs(brute.savingsRate - closed.savingsRate) < EPS
          : brute === closed;
        if (!agree) {
          mismatch = true;
          console.error('Closed form disagrees with brute force; using brute force.', { combo, brute, closed });
        }
      }
      if (!brute) continue;
      results.push(brute);
      if (isBetter(brute, best)) best = brute;
    }
    return { tooMany: false, best, results, mismatch };
  }

  // Repeat the best single fill until it no longer uses a voucher. Decides which vouchers are worth using.
  function greedyPlan(s) {
    let left = s.vouchers.map((v) => v.qty);
    const visits = [];
    while (left.some((q) => q > 0)) {
      const { tooMany, best } = optimise({ ...s, vouchers: s.vouchers.map((v, i) => ({ ...v, qty: left[i] })) });
      if (tooMany) return { tooMany: true, visits: [], unused: left, totalSaved: 0 };
      if (!best || best.vouchersUsed === 0) break;
      visits.push(best);
      left = left.map((q, i) => q - best.combo[i]);
    }
    const totalSaved = visits.reduce((sum, v) => sum + v.gross - v.final, 0);
    return { tooMany: false, visits, unused: left, totalSaved };
  }

  // Beyond this many steps the exact search would freeze the page.
  const MAX_PLAN_STEPS = 3e6;

  // The lowest average cost per litre over every way of splitting these vouchers into visits.
  // For a target rate, each split scores saved - rate * gross. The best split gives a higher
  // rate, and repeating until it stops rising gives the exact optimum (Dinkelbach's method).
  // Splits that tie are ranked by fewest visits, then by including the headline fill.
  function bestSplit(s, rate, headline) {
    const qty = s.vouchers.map((v) => v.qty);
    const combos = (feasibleCombos(s) || []).filter((c) => vouchersUsed(c));
    const size = [];
    let states = 1;
    qty.forEach((q, i) => { size[i] = states; states *= q + 1; });
    if (!combos.length || states * combos.length > MAX_PLAN_STEPS) return null;
    const top = maxCents(s);
    const index = (combo) => combo.reduce((sum, n, i) => sum + n * size[i], 0);
    const shapes = combos
      .map((combo) => ({
        combo,
        V: voucherTotal(combo, s),
        minSpend: requiredSpend(combo, s),
        jump: index(combo),
        isHeadline: combo.every((n, i) => n === headline.combo[i]),
      }));
    let found = null;

    for (let round = 0; round < 50; round++) {
      for (const shape of shapes) {
        shape.score = -Infinity;
        for (let cents = 1; cents <= top; cents++) {
          const P = cents / 100;
          const r = evaluate(P, shape.V, shape.minSpend, s);
          if (!r.eligible) continue;
          const score = P - r.final - rate * P;
          if (score > shape.score + EPS) {
            shape.score = score;
            shape.cents = cents;
          }
        }
        // The headline amount wins a tie with the other amounts for its own vouchers.
        shape.headline = false;
        if (shape.isHeadline) {
          const r = evaluate(headline.P, shape.V, shape.minSpend, s);
          if (r.eligible && headline.P - r.final - rate * headline.P >= shape.score - EPS) {
            shape.cents = Math.round(headline.P * 100);
            shape.headline = true;
          }
        }
      }
      const score = new Float64Array(states).fill(-Infinity);
      const count = new Array(states);
      const withHeadline = new Array(states);
      const choice = new Array(states);
      score[0] = 0;
      count[0] = 0;
      withHeadline[0] = false;
      for (let state = 1; state < states; state++) {
        for (const shape of shapes) {
          if (shape.score === -Infinity) continue;
          if (!shape.combo.every((n, i) => n <= Math.floor(state / size[i]) % (qty[i] + 1))) continue;
          const from = state - shape.jump;
          const total = score[from] + shape.score;
          if (total < score[state] - EPS) continue;
          const visitCount = count[from] + 1;
          const headlined = withHeadline[from] || shape.headline;
          if (total <= score[state] + EPS && (visitCount > count[state]
            || (visitCount === count[state] && (withHeadline[state] || !headlined)))) continue;
          score[state] = total;
          count[state] = visitCount;
          withHeadline[state] = headlined;
          choice[state] = shape;
        }
      }
      if (!(score[states - 1] >= -EPS)) break; // nothing matches the current rate
      const visits = [];
      for (let state = states - 1; state > 0; state -= choice[state].jump) {
        visits.push(describe(choice[state].cents, choice[state].cents, choice[state].combo, s));
      }
      found = visits;
      if (!(score[states - 1] > EPS)) break; // nothing beats it: this is the best of the ties
      rate = averageRate(visits);
    }
    return { visits: found };
  }

  const averageRate = (visits) => 1 - visits.reduce((sum, v) => sum + v.final, 0) / visits.reduce((sum, v) => sum + v.gross, 0);

  // The cheapest way per litre to use the vouchers, in the fewest visits.
  // `exact` is false if there were too many to be sure.
  function planVouchers(s) {
    const plan = greedyPlan(s);
    if (!plan.visits.length) return { ...plan, exact: !plan.tooMany };
    const used = s.vouchers.map((v, i) => ({ ...v, qty: v.qty - plan.unused[i] }));
    const headline = plan.visits[0];
    const split = bestSplit({ ...s, vouchers: used }, averageRate(plan.visits), headline);
    // Best rate first, the headline fill leading its ties, and equal visits side by side.
    const isHeadline = (v) => v.P === headline.P && v.combo.join() === headline.combo.join();
    const visits = ((split && split.visits) || plan.visits).slice().sort((a, b) => (
      Math.abs(a.savingsRate - b.savingsRate) > TIE ? b.savingsRate - a.savingsRate
        : isHeadline(b) - isHeadline(a) || b.voucherTotal - a.voucherTotal || b.P - a.P));
    const totalSaved = visits.reduce((sum, v) => sum + v.gross - v.final, 0);
    return { ...plan, visits, totalSaved, exact: Boolean(split) };
  }

  // Dollars saved over a number of fill-ups. Vouchers run out, so the voucher plan's visits come
  // first and the rest are the best fill without any. Null when the headline fill is flat.
  function monthlySavings(s, fills, best = optimise(s).best, plan = planVouchers(s)) {
    if (!best || best.flat) return null;
    const visits = plan.visits.slice(0, fills);
    let total = visits.reduce((sum, v) => sum + v.gross - v.final, 0);
    const rest = fills - visits.length;
    if (rest > 0) {
      const without = { ...s, vouchers: [] };
      let plain = optimise(without).best;
      // Any amount saves the same rate, so assume the usual fill.
      if (plain.flat) plain = computeFill(best.P, [], without);
      total += rest * (plain.gross - plain.final);
    }
    return { total, voucherVisits: visits.length };
  }

  // The first whole cent at which the card discount applies to this combo, or past the top.
  function firstCardCent(combo, s) {
    let low = 1;
    let high = maxCents(s) + 1;
    while (low < high) {
      const mid = (low + high) >> 1;
      if (computeFill(mid / 100, combo, s).cardApplied) high = mid;
      else low = mid + 1;
    }
    return low;
  }

  // Best $/L across all combinations at each pump amount, for the chart. Each point also says
  // which combination wins there and whether the card discount applies to it.
  function chartSeries(s) {
    const { tooMany, best, results } = optimise(s);
    if (tooMany || !best) return [];
    const top = maxCents(s);
    // Start at $10, or lower if the optimum is lower.
    const start = Math.max(1, Math.min(1000, Math.round(best.P * 100), top));
    const step = Math.max(1, Math.ceil((top - start) / 1500));
    const samples = new Set([top]);
    for (let c = start; c <= top; c += step) samples.add(c);
    const info = results.map((r) => {
      const V = voucherTotal(r.combo, s);
      const minSpend = requiredSpend(r.combo, s);
      // Sample each side of every step, so drops and dead zones are exact to the cent.
      let eligibleFrom = ceilCents(minSpend);
      while (eligibleFrom <= top && !evaluate(eligibleFrom / 100, V, minSpend, s).eligible) eligibleFrom++;
      const steps = [Math.round(r.P * 100), eligibleFrom];
      if (s.card.enabled) steps.push(firstCardCent(r.combo, s));
      for (const c of steps) {
        for (const near of [c - 1, c]) if (near >= start && near <= top) samples.add(near);
      }
      return { combo: r.combo, V, minSpend, used: vouchersUsed(r.combo) };
    });
    return [...samples].sort((a, b) => a - b).map((cents) => {
      const P = cents / 100;
      let won = null;
      let lowest = null;
      for (const one of info) {
        const r = evaluate(P, one.V, one.minSpend, s);
        if (!r.eligible) continue;
        // Ties go the same way as the headline: more voucher money, then fewer vouchers.
        if (!won || r.final < lowest.final - EPS || (r.final <= lowest.final + EPS
          && (one.V > won.V + EPS || (one.V > won.V - EPS && one.used < won.used)))) {
          won = one;
          lowest = r;
        }
      }
      return won && {
        P,
        costPerLitre: (s.pricePerLitre * lowest.final) / P,
        combo: won.combo,
        vouchersUsed: won.used,
        cardApplied: lowest.cardApplied,
        deadZone: won.used > 0 && s.card.enabled && !lowest.cardApplied,
      };
    }).filter(Boolean);
  }

  // Where the curve drops and what starts there, and the stretches that are dead zones.
  function chartMarks(points, s) {
    const drops = [];
    const zones = [];
    points.forEach((point, i) => {
      const before = points[i - 1];
      if (point.deadZone) {
        if (before && before.deadZone) zones[zones.length - 1].to = point.P;
        else zones.push({ from: point.P, to: point.P });
      }
      if (!before || point.costPerLitre > before.costPerLitre - EPS) return;
      const vouchers = point.vouchersUsed > 0 && point.combo.join() !== before.combo.join();
      // The card starts here if this combination did not already have it just below.
      const card = point.cardApplied && !computeFill(before.P, point.combo, s).cardApplied;
      if (vouchers || card) drops.push({ index: i, P: point.P, combo: point.combo, vouchersUsed: point.vouchersUsed, vouchers, card });
    });
    return { drops, zones };
  }

  // Pump amounts where the combo's vouchers work but the card discount does not.
  function deadZoneRange(combo, s) {
    if (!vouchersUsed(combo) || !s.card.enabled) return null;
    let from = 0;
    let to = 0;
    for (let cents = 1; cents <= maxCents(s); cents++) {
      const r = computeFill(cents / 100, combo, s);
      if (!r.eligible) continue;
      if (r.cardApplied) break;
      from = from || cents;
      to = cents;
    }
    return from ? { from: from / 100, to: to / 100 } : null;
  }

  // Returns { field: message } for every bad input.
  function validate(s) {
    const errors = {};
    const amount = (key, value) => {
      if (!Number.isFinite(value) || value < 0) errors[key] = 'Enter 0 or more';
    };
    if (!Number.isFinite(s.pricePerLitre) || s.pricePerLitre <= 0) errors.pricePerLitre = 'Enter a price above 0';
    if (!Number.isFinite(s.kioskRate) || s.kioskRate < 0 || s.kioskRate >= 1) errors.kioskRate = 'Enter 0% to under 100%';
    if (!Number.isFinite(s.maxLitres) || s.maxLitres <= 0 || s.maxLitres > MAX_LITRES) {
      errors.maxLitres = `Enter litres above 0, up to ${MAX_LITRES}`;
    }
    s.vouchers.forEach((v, i) => {
      amount(`vouchers.${i}.value`, v.value);
      amount(`vouchers.${i}.minSpend`, v.minSpend);
      if (!Number.isInteger(v.qty) || v.qty < 0) errors[`vouchers.${i}.qty`] = 'Enter a whole number';
    });
    if (s.card.enabled) {
      amount('card.amount', s.card.amount);
      if (s.card.type === 'percent' && s.card.amount > 1) errors['card.amount'] = 'Enter 100% or less';
      amount('card.minFinalSpend', s.card.minFinalSpend);
      if (s.card.type === 'percent' && s.card.cap !== null) amount('card.cap', s.card.cap);
    }
    return errors;
  }

  const Optimizer = {
    MAX_COMBOS,
    computeFill,
    eligibleFills,
    maxPump,
    closedFormValid,
    bestByBruteForce,
    bestByClosedForm,
    optimise,
    planVouchers,
    monthlySavings,
    chartSeries,
    chartMarks,
    deadZoneRange,
    validate,
  };
  globalThis.Optimizer = Optimizer;
  if (typeof module !== 'undefined') module.exports = Optimizer;
})();
