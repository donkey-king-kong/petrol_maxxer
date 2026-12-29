'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const path = require('node:path');
const O = require(path.join(__dirname, '../../frontend/optimizer.js'));
const C = require(path.join(__dirname, '../../frontend/compare.js'));

const PRICES = [
  { brand: 'Shell', grade: '95', listed_price_per_litre: 3.6, as_of_date: '2026-11-27' },
  { brand: 'Shell', grade: '98', listed_price_per_litre: 4.1, as_of_date: '2026-11-27' },
  { brand: 'Caltex', grade: '95', listed_price_per_litre: 3.52, as_of_date: '2026-11-27' },
  { brand: 'Caltex', grade: '92', listed_price_per_litre: 3.4, as_of_date: '2026-11-27' },
];

const setup = (name, brand, kioskRate, qty = 0) => ({
  id: name,
  name,
  settings: {
    brand, grade: '95', kioskRate,
    vouchers: qty ? [{ value: 4, minSpend: 50, qty }] : [],
    card: { enabled: true, type: 'fixed', amount: 3, minFinalSpend: 50, cap: null },
    order: 'vouchers_first', minSpendBasis: 'gross',
  },
});

const names = (result) => result.rows.map((r) => r.name);
const costAt = (row, price) => O.optimise({ ...row.settings, pricePerLitre: price }).best.costPerLitre;

test('a brand with no published price is estimated from the others', () => {
  assert.deepEqual(C.priceFor(PRICES, 'SPC', '95'), { value: 3.56, estimated: true, from: 'Shell and Caltex' });
  assert.equal(C.priceFor(PRICES, 'Shell', '95').value, 3.6);
  assert.deepEqual(C.priceFor(PRICES, 'Shell', '92'), { notSold: true });
  assert.equal(C.priceFor(PRICES, '', '95'), null);
  assert.equal(C.priceFor([], 'Shell', '95'), null);
});

test('setups are listed cheapest first at each brand price', () => {
  const result = C.compareSetups([setup('Shell', 'Shell', 0.1), setup('Caltex', 'Caltex', 0.2)], PRICES, '95', 45);
  assert.deepEqual(names(result), ['Caltex', 'Shell']);
  assert.equal(result.clear, true);
  assert.equal(result.breakEven, null);
  const [, shell] = result.rows;
  assert.ok(Math.abs(shell.cost - (3.6 * shell.best.final) / shell.best.gross) < 1e-9);
});

test('an estimate in front is not a clear winner and comes with the price where it stops winning', () => {
  const result = C.compareSetups([setup('Shell', 'Shell', 0.15), setup('SPC', 'SPC', 0.23, 2)], PRICES, '95', 45);
  assert.deepEqual(names(result), ['SPC', 'Shell']);
  assert.equal(result.rows[0].estimated, true);
  assert.equal(result.clear, false);
  const { subject, rival, price, leads } = result.breakEven;
  assert.deepEqual([subject.name, rival.name, leads], ['SPC', 'Shell', true]);
  assert.ok(price > subject.price);
  assert.ok(costAt(subject, price - 0.005) < rival.cost);
  assert.ok(costAt(subject, price + 0.01) >= rival.cost);
});

test('an estimate in second place gets the price at which it would win', () => {
  const result = C.compareSetups([setup('SPC', 'SPC', 0.1), setup('Shell', 'Shell', 0.23, 2)], PRICES, '95', 45);
  assert.deepEqual(names(result), ['Shell', 'SPC']);
  assert.equal(result.clear, false);
  const { subject, rival, price, leads } = result.breakEven;
  assert.deepEqual([subject.name, rival.name, leads], ['SPC', 'Shell', false]);
  assert.ok(price < subject.price);
  assert.ok(costAt(subject, price - 0.005) < rival.cost);
  assert.ok(costAt(subject, price + 0.01) >= rival.cost);
});

test('two setups for the same estimated brand can be ranked outright', () => {
  const result = C.compareSetups([setup('Plain', 'SPC', 0.1), setup('With vouchers', 'SPC', 0.23, 2)], PRICES, '95', 45);
  assert.deepEqual(names(result), ['With vouchers', 'Plain']);
  assert.equal(result.clear, true);
  assert.equal(result.breakEven, null);
});

test('a brand without the grade is listed last with no price', () => {
  const result = C.compareSetups([setup('Shell', 'Shell', 0.23), setup('Caltex', 'Caltex', 0.1)], PRICES, '92', 45);
  assert.deepEqual(names(result), ['Caltex', 'Shell']);
  assert.equal(result.rows[1].problem, 'notSold');
  assert.equal(result.clear, false);
});

test('no setup that can be priced leaves nothing ranked', () => {
  const result = C.compareSetups([setup('A', '', 0.1), setup('B', '', 0.2)], PRICES, '95', 45);
  assert.deepEqual(result.rows.map((r) => r.problem), ['noBrand', 'noBrand']);
  assert.equal(result.clear, false);
});

test('without prices, setups are ranked by percentage saved', () => {
  const result = C.compareSetups([setup('Low', 'Shell', 0.1), setup('High', '', 0.23)], [], '95', 45);
  assert.equal(result.byPrice, false);
  assert.deepEqual(names(result), ['High', 'Low']);
  assert.equal(result.rows[0].cost, null);
  assert.equal(result.clear, true);
  assert.equal(result.breakEven, null);
});
