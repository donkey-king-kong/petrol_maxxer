// Pure receipt analysis. The maths is all in optimizer.js; no DOM here.
// Classic script so that index.html also works when opened from disk.
(function () {
  'use strict';

  const O = globalThis.Optimizer || require('./optimizer.js');
  const EPS = 1e-9;
  const MONEY = 0.01;
  const LITRES = 0.01;
  const SAME_RATE = 0.001; // $/L: cent rounding on a receipt stays under this
  const MIN_PRICE = 0.5; // outside this range a field was misread, and the search would be huge
  const MAX_PRICE = 20;

  const has = (x) => Number.isFinite(x) && x >= 0;
  const near = (a, b, tolerance = MONEY) => Math.abs(a - b) <= tolerance + EPS;

  // The discounts can be checked even if the page's pump price or tank space is blank.
  const usable = (s) => !Object.keys(O.validate({ ...s, pricePerLitre: 1, maxLitres: 1 })).length;

  // computeFill for a receipt's own voucher total.
  function kioskFor(order, gross, coupons, s) {
    const one = { ...s, order, vouchers: [{ value: coupons, minSpend: 0, qty: 1 }] };
    return O.computeFill(gross, [1], one).kioskDiscount;
  }

  function cardFor(amount, s) {
    return O.computeFill(amount, [], { ...s, kioskRate: 0, vouchers: [] }).cardDiscount;
  }

  // Was this the cheapest fill, at the receipt's own pump price?
  function compareWithBest(r, s) {
    if (!(r.gross > 0 && r.litres > 0 && has(r.final_total))) return null;
    const price = r.gross / r.litres;
    if (price < MIN_PRICE || price > MAX_PRICE) return null;
    const settings = { ...s, pricePerLitre: price };
    if (Object.keys(O.validate(settings)).length) return null;
    const { best } = O.optimise(settings);
    if (!best) return null;
    const difference = r.final_total / r.litres - best.costPerLitre;
    const status = difference > SAME_RATE ? 'worse' : difference < -SAME_RATE ? 'beaten' : 'optimal';
    return { status, best, difference: Math.abs(difference) };
  }

  // What could have come off at the amount actually pumped.
  function missedAt(r, s, fills) {
    if (!(r.gross > 0 && has(r.final_total) && fills && fills.length)) return null;
    const lowest = fills.reduce((a, b) => (
      b.final < a.final - EPS || (near(b.final, a.final, 0) && b.vouchersUsed < a.vouchersUsed) ? b : a));
    const amount = r.final_total - lowest.final;
    if (amount <= MONEY + EPS) return { amount: 0, lowest, names: [] };
    const names = [];
    const add = (kind, shortfall) => { if (shortfall > MONEY + EPS) names.push({ kind, amount: shortfall }); };
    add('vouchers', lowest.voucherTotal - (r.coupon_total || 0));
    if (has(r.kiosk_discount)) add('kiosk', kioskFor(s.order, r.gross, r.coupon_total || 0, s) - r.kiosk_discount);
    add('card', lowest.cardDiscount - (r.card_discount || 0));
    return { amount, lowest, names };
  }

  // Which calculation order the kiosk line fits. Null if it fits both or neither.
  function orderUsed(r, s) {
    if (!(r.gross > 0 && has(r.kiosk_discount))) return null;
    const fits = ['vouchers_first', 'kiosk_first']
      .filter((order) => near(r.kiosk_discount, kioskFor(order, r.gross, r.coupon_total || 0, s)));
    return fits.length === 1 ? { used: fits[0], matchesSetting: fits[0] === s.order } : null;
  }

  // Each printed line against the lines above it.
  function checkLines(r, s, fills, order, pagePrice) {
    const lines = [];
    let checked = 0;
    const check = (field, expected, tolerance = MONEY) => {
      checked++;
      if (!near(r[field], expected, tolerance)) lines.push({ field, expected, actual: r[field] });
    };
    const gross = r.gross > 0 ? r.gross : null;
    const coupons = r.coupon_total || 0;
    const rest = gross !== null && has(r.kiosk_discount) ? gross - coupons - r.kiosk_discount : null;
    const beforeCard = has(r.total_before_card) ? r.total_before_card : rest;

    if (gross !== null && has(r.coupon_total) && fills && fills.length) {
      const gap = (fill) => Math.abs(fill.voucherTotal - r.coupon_total);
      check('coupon_total', fills.reduce((a, b) => (gap(b) < gap(a) ? b : a)).voucherTotal);
    }
    // A kiosk line that fits the other order is reported as the order, not as a mistake.
    if (gross !== null && has(r.kiosk_discount) && !(order && !order.matchesSetting)) {
      check('kiosk_discount', kioskFor(s.order, gross, coupons, s));
    }
    if (has(r.total_before_card) && rest !== null) check('total_before_card', rest);
    if (has(r.card_discount) && beforeCard > 0) check('card_discount', cardFor(beforeCard, s));
    if (has(r.final_total) && beforeCard !== null) check('final_total', beforeCard - (r.card_discount || 0));
    if (gross !== null && has(r.litres) && pagePrice > 0) check('litres', gross / pagePrice, LITRES);
    return { lines, checked };
  }

  // r holds the receipt's numbers, each a number or null. Anything unknown is null in the result.
  function analyse(r, settings) {
    const ok = usable(settings);
    // Price does not change any discount, so a blank one is stood in for.
    const s = { ...settings, pricePerLitre: settings.pricePerLitre > 0 ? settings.pricePerLitre : 1 };
    const fills = ok && r.gross > 0 ? O.eligibleFills(r.gross, s) : null;
    const order = ok ? orderUsed(r, s) : null;
    const { lines, checked } = ok ? checkLines(r, s, fills, order, settings.pricePerLitre) : { lines: [], checked: 0 };
    return {
      usable: ok,
      costPerLitre: r.litres > 0 && has(r.final_total) ? r.final_total / r.litres : null,
      fill: ok ? compareWithBest(r, settings) : null,
      missed: ok ? missedAt(r, s, fills) : null,
      order,
      lines,
      checked,
    };
  }

  const Receipt = { analyse };
  globalThis.Receipt = Receipt;
  if (typeof module !== 'undefined') module.exports = Receipt;
})();
