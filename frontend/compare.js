// Pure comparison of saved setups across brands. The maths is all in optimizer.js; no DOM here.
// Classic script so that index.html also works when opened from disk.
(function () {
  'use strict';

  const O = globalThis.Optimizer || require('./optimizer.js');
  const STAND_IN_PRICE = 3.56; // only sets how many dollars fill the tank when no price is known
  const MAX_PRICE = 20; // beyond this a break-even price means nothing

  // The brand's own price, or an estimate from the brands that publish one.
  // { notSold: true } if the brand lists its grades and this is not one; null if nothing is known.
  function priceFor(prices, brand, grade) {
    if (!brand) return null;
    const rows = prices.filter((p) => p.grade === grade);
    const own = rows.find((p) => p.brand === brand);
    if (own) return { value: own.listed_price_per_litre, estimated: false, since: own.as_of_date };
    if (prices.some((p) => p.brand === brand)) return { notSold: true };
    if (!rows.length) return null;
    const value = rows.reduce((sum, p) => sum + p.listed_price_per_litre, 0) / rows.length;
    return { value, estimated: true, from: rows.map((p) => p.brand).sort().reverse().join(' and ') };
  }

  const bestAt = (settings, price) => O.optimise({ ...settings, pricePerLitre: price }).best;

  // The pump price under which these discounts beat a cost per litre of `target`, to the cent below.
  // Price only moves the result through the tank limit, so a few rounds settle it.
  function priceToBeat(settings, target, start) {
    let price = start;
    for (let round = 0; round < 6; round++) {
      const best = bestAt(settings, price);
      if (!best) return null;
      const next = target / (1 - best.savingsRate);
      if (!(next > 0 && next <= MAX_PRICE)) return null;
      const settled = Math.abs(next - price) < 1e-9;
      price = next;
      if (settled) break;
    }
    return Math.floor(price * 100 + 1e-7) / 100 || null;
  }

  // setups: [{ id, name, settings }]. prices: the rows from /api/prices, empty if unavailable.
  // Returns every setup, cheapest first, with the ones that cannot be ranked at the end.
  function compareSetups(setups, prices, grade, maxLitres) {
    const byPrice = prices.length > 0;
    const rows = setups.map(({ id, name, settings }) => {
      const price = byPrice ? priceFor(prices, settings.brand, grade) : null;
      const row = { id, name, brand: settings.brand, estimated: Boolean(price && price.estimated) };
      if (byPrice && !price) return { ...row, problem: settings.brand ? 'noPrice' : 'noBrand' };
      if (price && price.notSold) return { ...row, problem: 'notSold' };
      const full = {
        ...settings,
        grade,
        kioskRate: settings.kioskRate || 0,
        pricePerLitre: price ? price.value : STAND_IN_PRICE,
        maxLitres,
      };
      const best = O.optimise(full).best;
      if (!best) return { ...row, problem: 'noResult' };
      return { ...row, best, settings: full, price: full.pricePerLitre, cost: byPrice ? best.costPerLitre : null };
    });

    const ranked = rows.filter((r) => !r.problem)
      .sort((a, b) => (byPrice ? a.cost - b.cost : b.best.savingsRate - a.best.savingsRate));
    const [first, ...others] = ranked;

    // An estimate cannot win outright, except against the same brand, which shares its price.
    const rivals = others.filter((r) => r.brand !== first.brand);
    const ahead = others.length > 0 && (byPrice
      ? others[0].cost - first.cost > 1e-9
      : first.best.savingsRate - others[0].best.savingsRate > 1e-12);
    const clear = ahead && (!byPrice || !rivals.some((r) => r.estimated || first.estimated));

    // The price at which an estimated setup stops, or would start, being the cheapest.
    let breakEven = null;
    if (byPrice && rivals.length) {
      let subject = null;
      let rival = first;
      if (first.estimated) {
        subject = first;
        rival = rivals.find((r) => !r.estimated) || rivals[0];
      } else subject = rivals.find((r) => r.estimated) || null;
      const price = subject && priceToBeat(subject.settings, rival.cost, subject.price);
      if (price) breakEven = { subject, rival, price, leads: subject === first };
    }

    return { byPrice, rows: [...ranked, ...rows.filter((r) => r.problem)], clear, breakEven };
  }

  const Compare = { priceFor, priceToBeat, compareSetups };
  globalThis.Compare = Compare;
  if (typeof module !== 'undefined') module.exports = Compare;
})();
