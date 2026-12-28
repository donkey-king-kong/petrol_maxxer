'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const path = require('node:path');
const { analyse } = require(path.join(__dirname, '../../frontend/receipt.js'));

const near = (actual, expected, tol = 5e-4) =>
  assert.ok(Math.abs(actual - expected) <= tol, `expected ${expected}, got ${actual}`);

const SETTINGS = {
  pricePerLitre: 3.56,
  kioskRate: 0.23,
  vouchers: [{ value: 4, minSpend: 50, qty: 2 }],
  card: { enabled: true, type: 'fixed', amount: 3, minFinalSpend: 50, cap: null },
  maxLitres: 45,
  order: 'vouchers_first',
  minSpendBasis: 'gross',
};

const SAMPLE = {
  gross: 100, coupon_total: 8, kiosk_discount: 21.16, total_before_card: 70.84,
  card_discount: 3, final_total: 67.84, litres: 28.09,
};

const receipt = (over) => ({ ...SAMPLE, ...over });
const blank = Object.fromEntries(Object.keys(SAMPLE).map((key) => [key, null]));

test('the sample receipt is optimal, misses nothing and used vouchers first', () => {
  const a = analyse(SAMPLE, SETTINGS);
  near(a.costPerLitre, 2.415);
  assert.equal(a.fill.status, 'optimal');
  assert.equal(a.missed.amount, 0);
  assert.deepEqual(a.order, { used: 'vouchers_first', matchesSetting: true });
  assert.deepEqual(a.lines, []);
  assert.equal(a.checked, 6);
});

test('a receipt without the card discount misses $3.00', () => {
  const a = analyse(receipt({ card_discount: null, final_total: 70.84 }), SETTINGS);
  assert.equal(a.fill.status, 'worse');
  near(a.fill.best.P, 100);
  near(a.missed.amount, 3, 1e-6);
  assert.deepEqual(a.missed.names.map((n) => n.kind), ['card']);
  near(a.missed.names[0].amount, 3, 1e-6);
  assert.deepEqual(a.lines, []);
});

test('$60 misses nothing at that amount but $100 is cheaper per litre', () => {
  const a = analyse(receipt({
    gross: 60, coupon_total: 4, kiosk_discount: 12.88, total_before_card: null,
    card_discount: null, final_total: 43.12, litres: 16.854,
  }), SETTINGS);
  near(a.costPerLitre, 2.558);
  assert.equal(a.missed.amount, 0);
  assert.equal(a.fill.status, 'worse');
  near(a.fill.best.P, 100);
  assert.equal(a.fill.best.vouchersUsed, 2);
  near(a.fill.difference, 0.143);
});

test('a kiosk discount taken before vouchers is recognised', () => {
  const a = analyse({ ...blank, gross: 100, coupon_total: 8, kiosk_discount: 23, final_total: 66 }, SETTINGS);
  assert.deepEqual(a.order, { used: 'kiosk_first', matchesSetting: false });
  assert.ok(!a.lines.some((line) => line.field === 'kiosk_discount'));
});

test('no vouchers on the receipt fits both orders, so nothing is said', () => {
  const a = analyse({ ...blank, gross: 100, kiosk_discount: 23 }, SETTINGS);
  assert.equal(a.order, null);
});

test('lines that do not add up show what was expected', () => {
  const a = analyse(receipt({ total_before_card: 72, final_total: 67, litres: 30, coupon_total: 7 }), SETTINGS);
  const byField = Object.fromEntries(a.lines.map((line) => [line.field, line]));
  near(byField.coupon_total.expected, 8, 1e-6);
  assert.equal(byField.coupon_total.actual, 7);
  near(byField.total_before_card.expected, 71.84, 1e-6);
  near(byField.final_total.expected, 69, 1e-6);
  near(byField.litres.expected, 28.09);
});

test('a cent of difference is within tolerance, two are not', () => {
  assert.deepEqual(analyse(receipt({ final_total: 67.85 }), SETTINGS).lines, []);
  assert.equal(analyse(receipt({ final_total: 67.86 }), SETTINGS).lines[0].field, 'final_total');
});

test('insights that cannot be worked out are left out', () => {
  const a = analyse(blank, SETTINGS);
  assert.deepEqual(
    [a.costPerLitre, a.fill, a.missed, a.order, a.lines, a.checked],
    [null, null, null, null, [], 0],
  );
  const noLitres = analyse(receipt({ litres: null }), SETTINGS);
  assert.equal(noLitres.costPerLitre, null);
  assert.equal(noLitres.fill, null);
  assert.equal(noLitres.missed.amount, 0);
});

test('a misread litres field does not start a huge search', () => {
  assert.equal(analyse(receipt({ litres: 0.001 }), SETTINGS).fill, null);
});

test('a blank page price still allows the discount checks', () => {
  const a = analyse(SAMPLE, { ...SETTINGS, pricePerLitre: NaN });
  assert.equal(a.fill.status, 'optimal');
  assert.equal(a.missed.amount, 0);
  assert.equal(a.checked, 5);
});

test('bad discount settings leave only the price paid', () => {
  const a = analyse(SAMPLE, { ...SETTINGS, kioskRate: NaN });
  assert.equal(a.usable, false);
  near(a.costPerLitre, 2.415);
  assert.deepEqual([a.fill, a.missed, a.order, a.checked], [null, null, null, 0]);
});
