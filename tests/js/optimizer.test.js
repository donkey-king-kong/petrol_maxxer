'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const path = require('node:path');
const O = require(path.join(__dirname, '../../frontend/optimizer.js'));
const cases = require('../fixtures/fill_cases.json');

const near = (actual, expected, tol = 1e-6, msg = '') =>
  assert.ok(Math.abs(actual - expected) <= tol, `${msg} expected ${expected}, got ${actual}`);

function settings(over = {}) {
  const base = {
    pricePerLitre: 3.56,
    kioskRate: 0.23,
    vouchers: [{ value: 4, minSpend: 50, qty: 2 }],
    card: { enabled: true, type: 'fixed', amount: 3, minFinalSpend: 50, cap: null },
    maxLitres: 45,
    order: 'vouchers_first',
    minSpendBasis: 'gross',
  };
  return { ...base, ...over, card: { ...base.card, ...(over.card || {}) } };
}

const forCombo = (result, combo) => result.results.find((r) => r.combo.join() === combo.join());

for (const c of cases) {
  test(`fill case: ${c.name}`, () => {
    const got = O.computeFill(c.P, c.combo, c.settings);
    assert.equal(got.eligible, c.expected.eligible);
    if (!c.expected.eligible) return;
    for (const [key, value] of Object.entries(c.expected)) {
      if (typeof value === 'number') near(got[key], value, 1e-6, key);
      else assert.equal(got[key], value, key);
    }
  });
}

test('spec 1: receipt fill gives 28.090 L', () => {
  const r = O.computeFill(100, [2], settings());
  near(r.litres, 28.09, 5e-4);
  near(r.final, 67.84);
  near(r.costPerLitre, 3.56 * 67.84 / 100);
  near(r.savingsRate, 0.3216);
});

// p=3.56, card $3 min $50, vouchers $4 min $50
const TABLE = [
  // k, vouchers, best P, final, savings %, $/L
  [0.23, 0, 64.94, 47.0038, 27.62, 2.5767],
  [0.23, 1, 68.94, 47.0038, 31.82, 2.4272],
  [0.23, 2, 100.0, 67.84, 32.16, 2.4151],
  [0, 0, 50.0, 47.0, 6.0, 3.3464],
  [0, 1, 54.0, 47.0, 12.96, 3.0985],
  [0, 2, 100.0, 89.0, 11.0, 3.1684],
];

for (const [k, n, P, final, savings, perLitre] of TABLE) {
  test(`table: k=${k}, ${n} vouchers`, () => {
    const s = settings({ kioskRate: k });
    for (const found of [forCombo(O.optimise(s), [n]), O.bestByBruteForce([n], s), O.bestByClosedForm([n], s)]) {
      near(found.P, P, 1e-9, 'P');
      near(found.final, final, 5e-5, 'final');
      near(found.savingsRate * 100, savings, 5e-3, 'savings');
      near(found.costPerLitre, perLitre, 5e-5, '$/L');
    }
  });
}

test('spec 2: best is $100 with 2 vouchers', () => {
  const { best } = O.optimise(settings());
  assert.deepEqual(best.combo, [2]);
  near(best.P, 100);
  near(best.final, 67.84);
  assert.equal(best.flat, false);
});

test('spec 3: k=0 with one voucher is $54, pay $47', () => {
  const { best } = O.optimise(settings({ kioskRate: 0, vouchers: [{ value: 4, minSpend: 50, qty: 1 }] }));
  near(best.P, 54);
  near(best.final, 47);
  near(best.savingsRate, 7 / 54);
});

test('spec 4: greedy plan is 2 visits of $54 saving $14', () => {
  const s = settings({ kioskRate: 0 });
  const plan = O.planVouchers(s);
  assert.equal(plan.visits.length, 2);
  for (const visit of plan.visits) near(visit.P, 54);
  near(plan.totalSaved, 14);
  assert.deepEqual(plan.unused, [0]);
  const oneFill = O.computeFill(100, [2], s);
  near(oneFill.gross - oneFill.final, 11);
});

test('plan beats repeating the best single fill when that is not the best split', () => {
  // Repeating the best fill gives 1 x $12 at $30, twice, then the $4 voucher alone at $59.56.
  const plan = O.planVouchers(settings({
    kioskRate: 0.1, vouchers: [{ value: 4, minSpend: 40, qty: 1 }, { value: 12, minSpend: 30, qty: 2 }],
  }));
  assert.equal(plan.exact, true);
  assert.deepEqual(plan.visits.map((v) => [v.P, v.combo]), [[100, [1, 2]]]);
});

test('plan is never beaten by any other split', () => {
  const rand = (n) => Math.floor(Math.random() * n);
  for (let i = 0; i < 25; i++) {
    const s = settings({
      kioskRate: rand(25) / 100, maxLitres: 30,
      vouchers: [{ value: 3 + rand(6), minSpend: 30 + 10 * rand(3), qty: 1 + rand(3) },
        { value: 3 + rand(9), minSpend: 30 + 10 * rand(5), qty: 1 + rand(2) }],
      card: i % 2 ? {} : { type: 'percent', amount: 0.05, minFinalSpend: 50, cap: 4 },
    });
    const plan = O.planVouchers(s);
    if (!plan.visits.length) continue;
    const goal = s.vouchers.map((v, j) => v.qty - plan.unused[j]);
    for (let j = 0; j < goal.length; j++) assert.equal(plan.visits.reduce((n, v) => n + v.combo[j], 0), goal[j]);
    const rate = plan.totalSaved / plan.visits.reduce((sum, v) => sum + v.gross, 0);
    for (let k = 0; k < 400; k++) { // random splits at random eligible amounts
      let left = goal.slice();
      let gross = 0;
      let paid = 0;
      while (left.some((q) => q > 0)) {
        const combo = left.map((q) => rand(q + 1));
        if (!combo.some((n) => n > 0)) continue;
        const need = combo.reduce((sum, n, j) => sum + n * s.vouchers[j].minSpend, 0);
        if (need > O.maxPump(s)) continue;
        const P = Math.min(O.maxPump(s), need + (rand(2) ? 0 : rand(4000) / 100));
        gross += P;
        paid += O.computeFill(P, combo, s).final;
        left = left.map((q, j) => q - combo[j]);
      }
      assert.ok(1 - paid / gross <= rate + 1e-9, JSON.stringify(s));
    }
  }
});

test('plan lists vouchers it cannot use', () => {
  const plan = O.planVouchers(settings({ vouchers: [{ value: 4, minSpend: 500, qty: 3 }] }));
  assert.equal(plan.visits.length, 0);
  assert.deepEqual(plan.unused, [3]);
});

test('no voucher and no reachable card is flat and recommends the largest fill', () => {
  const s = settings({ vouchers: [], card: { enabled: false } });
  const { best } = O.optimise(s);
  assert.equal(best.flat, true);
  near(best.flatFrom, 0.01);
  near(best.P, 160.2);
  near(best.savingsRate, 0.23);
});

test('unreachable card is also flat', () => {
  const { best } = O.optimise(settings({ vouchers: [], card: { minFinalSpend: 1000 } }));
  assert.equal(best.flat, true);
  near(best.P, 160.2);
});

test('equal rates prefer fewer vouchers', () => {
  const s = settings({ vouchers: [{ value: 0, minSpend: 50, qty: 2 }], card: { enabled: false } });
  const { best } = O.optimise(s);
  assert.deepEqual(best.combo, [0]);
  near(best.P, 160.2);
});

const noCard = (qty) => settings({ vouchers: [{ value: 4, minSpend: 50, qty }], card: { enabled: false } });

test('equal rates use more voucher money, so one visit is enough', () => {
  const s = noCard(2);
  const { best } = O.optimise(s);
  assert.deepEqual(best.combo, [2]);
  near(best.P, 100);
  near(best.final, 70.84);
  const plan = O.planVouchers(s);
  assert.deepEqual(plan.visits.map((v) => [v.P, v.combo]), [[100, [2]]]);
});

test('four vouchers with no card take two visits, one of them the headline fill', () => {
  const s = noCard(4);
  const { best } = O.optimise(s);
  near(best.P, 150);
  const plan = O.planVouchers(s);
  assert.deepEqual(plan.visits.map((v) => [v.P, v.combo]), [[150, [3]], [50, [1]]]);
  near(plan.totalSaved / 200, best.savingsRate, 1e-12);
});

test('mixed vouchers that tie are planned in the fewest visits', () => {
  // $4 off $50 and $8 off $100 save the same rate, alone or together.
  const s = settings({
    vouchers: [{ value: 4, minSpend: 50, qty: 2 }, { value: 8, minSpend: 100, qty: 1 }],
    card: { enabled: false },
  });
  const { best } = O.optimise(s);
  near(best.P, 150);
  near(best.voucherTotal, 12);
  const plan = O.planVouchers(s);
  assert.equal(plan.visits.length, 2);
  near(plan.visits.reduce((sum, v) => sum + v.gross, 0), 200);
  assert.ok(plan.visits.some((v) => v.P === best.P && v.combo.join() === best.combo.join()));
});

test('uncapped percent card with no vouchers is flat from the card minimum', () => {
  const s = settings({ vouchers: [], card: { type: 'percent', amount: 0.05 } });
  const { best } = O.optimise(s);
  assert.equal(best.flat, true);
  near(best.flatFrom, 64.94);
  near(best.P, 160.2);
});

test('capped percent card is flat only up to the cap', () => {
  const s = settings({ vouchers: [], card: { type: 'percent', amount: 0.05, cap: 3 } });
  const { best } = O.optimise(s);
  assert.equal(best.flat, true);
  near(best.flatFrom, 64.94);
  near(best.P, 77.92); // 3 / 0.05 / 0.77 = 77.922
});

test('all four order and basis combinations work', () => {
  const expected = {
    'vouchers_first/gross': [100, 67.84],
    'vouchers_first/after_kiosk': [68.94, 47.0038],
    'kiosk_first/gross': [100, 66],
    'kiosk_first/after_kiosk': [70.13, 47.0001],
  };
  for (const [key, [P, final]] of Object.entries(expected)) {
    const [order, minSpendBasis] = key.split('/');
    const { best } = O.optimise(settings({ order, minSpendBasis }));
    near(best.P, P, 1e-9, key);
    near(best.final, final, 1e-6, key);
  }
});

test('closed form is only used where it is valid', () => {
  assert.equal(O.closedFormValid(settings()), true);
  assert.equal(O.closedFormValid(settings({ card: { enabled: false } })), true);
  assert.equal(O.closedFormValid(settings({ order: 'kiosk_first' })), false);
  assert.equal(O.closedFormValid(settings({ minSpendBasis: 'after_kiosk' })), false);
  assert.equal(O.closedFormValid(settings({ card: { type: 'percent', amount: 0.05 } })), false);
  assert.equal(O.closedFormValid(settings({ vouchers: [{ value: 10, minSpend: 5, qty: 1 }] })), false);
  assert.equal(O.closedFormValid(settings({ card: { amount: 60 } })), false);
});

test('closed form agrees with brute force over many settings', () => {
  let seed = 12345;
  const rand = (n) => (seed = (seed * 48271) % 2147483647) % n;
  for (let i = 0; i < 300; i++) {
    const value = rand(8);
    const amount = rand(6);
    const s = settings({
      pricePerLitre: (200 + rand(250)) / 100,
      kioskRate: rand(4) === 0 ? 0 : rand(40) / 100,
      vouchers: [
        { value, minSpend: value + rand(60), qty: rand(3) },
        { value: 5, minSpend: 5 + rand(80), qty: rand(3) },
      ],
      card: { enabled: rand(5) !== 0, amount, minFinalSpend: amount + rand(90) },
      maxLitres: 1 + rand(60),
    });
    assert.equal(O.closedFormValid(s), true);
    for (let a = 0; a <= s.vouchers[0].qty; a++) {
      for (let b = 0; b <= s.vouchers[1].qty; b++) {
        const brute = O.bestByBruteForce([a, b], s);
        const closed = O.bestByClosedForm([a, b], s);
        const label = `case ${i} combo ${a},${b}`;
        if (brute === null) {
          assert.equal(closed, null, label);
          continue;
        }
        near(closed.P, brute.P, 1e-9, label);
        near(closed.savingsRate, brute.savingsRate, 1e-12, label);
        assert.equal(closed.flat, brute.flat, label);
        near(closed.flatFrom, brute.flatFrom, 1e-9, label);
      }
    }
    assert.equal(O.optimise(s).mismatch, false);
  }
});

test('nothing goes negative', () => {
  const s = settings({
    vouchers: [{ value: 40, minSpend: 0, qty: 2 }],
    card: { amount: 30, minFinalSpend: 0 },
  });
  for (const order of ['vouchers_first', 'kiosk_first']) {
    const r = O.computeFill(10, [2], { ...s, order });
    assert.ok(r.beforeCard >= 0 && r.final >= 0 && r.kioskDiscount >= 0);
    assert.ok(r.cardDiscount <= r.beforeCard);
  }
});

test('maxPump is floored to the cent', () => {
  near(O.maxPump(settings()), 160.2);
  near(O.maxPump(settings({ pricePerLitre: 3.33, maxLitres: 10.01 })), 33.33);
});

test('combinations that cannot fit in the tank are skipped', () => {
  const { results } = O.optimise(settings({ maxLitres: 20 })); // P_max 71.20
  assert.deepEqual(results.map((r) => r.combo), [[0], [1]]);
});

test('too many combinations is reported, not computed', () => {
  const rows = [1, 2, 3, 4].map(() => ({ value: 1, minSpend: 1, qty: 10 }));
  const result = O.optimise(settings({ vouchers: rows }));
  assert.equal(result.tooMany, true);
  assert.equal(result.best, null);
  assert.equal(O.planVouchers(settings({ vouchers: rows })).tooMany, true);
});

test('chart series is the best $/L at each pump amount and includes the optimum', () => {
  const s = settings();
  const { best } = O.optimise(s);
  const points = O.chartSeries(s);
  near(points[points.length - 1].P, 160.2);
  const lowest = points.reduce((a, b) => (b.costPerLitre < a.costPerLitre ? b : a));
  near(lowest.costPerLitre, best.costPerLitre);
  assert.ok(points.some((p) => Math.abs(p.P - best.P) < 1e-9));
});

test('chart marks name what starts at each drop, and where the dead zone is', () => {
  const s = settings();
  const points = O.chartSeries(s);
  const { drops, zones } = O.chartMarks(points, s);
  assert.deepEqual(drops.map((d) => [d.P, d.vouchers, d.card, d.combo]), [
    [50, true, false, [1]],
    [68.94, false, true, [1]],
    [100, true, false, [2]],
  ]);
  assert.deepEqual(zones, [{ from: 50, to: 68.93 }]);
  const at = (P) => points.find((point) => point.P === P);
  assert.equal(at(68.93).deadZone, true);
  assert.equal(at(68.94).cardApplied, true);
  assert.deepEqual(at(100).combo, [2]);
});

test('there is no dead zone on the chart without a card', () => {
  const s = settings({ card: { enabled: false } });
  const { drops, zones } = O.chartMarks(O.chartSeries(s), s);
  assert.deepEqual(zones, []);
  assert.deepEqual(drops.map((d) => d.P), [50, 100]);
});

test('validation names the bad fields', () => {
  assert.deepEqual(O.validate(settings()), {});
  const errors = O.validate(settings({
    pricePerLitre: 0,
    kioskRate: 1,
    maxLitres: NaN,
    vouchers: [{ value: -1, minSpend: 50, qty: 1.5 }],
    card: { amount: -3, minFinalSpend: NaN },
  }));
  assert.deepEqual(Object.keys(errors).sort(), [
    'card.amount', 'card.minFinalSpend', 'kioskRate', 'maxLitres',
    'pricePerLitre', 'vouchers.0.qty', 'vouchers.0.value',
  ]);
});

test('dead zone range is where a voucher is used but the card minimum is missed', () => {
  assert.deepEqual(O.deadZoneRange([1], settings()), { from: 50, to: 68.93 });
  assert.deepEqual(O.deadZoneRange([1], settings({ maxLitres: 15 })), { from: 50, to: 53.4 });
  assert.equal(O.deadZoneRange([2], settings()), null);
  assert.equal(O.deadZoneRange([0], settings()), null);
  assert.equal(O.deadZoneRange([1], settings({ card: { enabled: false } })), null);
});

test('eligible fills lists every combination usable at one amount, tank size aside', () => {
  const s = settings({ maxLitres: 1 });
  assert.deepEqual(O.eligibleFills(100, s).map((f) => f.combo), [[0], [1], [2]]);
  assert.deepEqual(O.eligibleFills(60, s).map((f) => f.combo), [[0], [1]]);
  near(O.eligibleFills(100, s)[2].final, 67.84);
  const rows = [1, 2, 3, 4].map(() => ({ value: 1, minSpend: 1, qty: 10 }));
  assert.equal(O.eligibleFills(100, settings({ vouchers: rows })), null);
});

test('best at a chosen amount uses the cheapest vouchers for it', () => {
  const full = O.bestAtAmount(100, settings());
  assert.deepEqual(full.combo, [2]);
  near(full.final, 67.84);
  near(full.litres, 100 / 3.56);
  assert.deepEqual(O.bestAtAmount(60, settings()).combo, [1]);
  near(O.bestAtAmount(60, settings()).final, 43.12);
  // Below the voucher minimum, only the kiosk discount is left.
  near(O.bestAtAmount(30, settings()).final, 23.1);
  // A voucher that costs a bigger card discount is not worth using.
  const card = O.bestAtAmount(65, settings({ card: { amount: 5 } }));
  assert.deepEqual(card.combo, [0]);
  near(card.final, 45.05);
});

test('best at a chosen amount works with no discounts and gives up on too many vouchers', () => {
  near(O.bestAtAmount(50, settings({ kioskRate: 0, vouchers: [], card: { enabled: false } })).final, 50);
  const rows = [1, 2, 3, 4].map(() => ({ value: 1, minSpend: 1, qty: 10 }));
  assert.equal(O.bestAtAmount(100, settings({ vouchers: rows })), null);
});
