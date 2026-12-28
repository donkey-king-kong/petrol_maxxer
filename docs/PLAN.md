# Implementation plan

Read `docs/SPEC.md` first. This file settles the points the spec leaves open. Where they differ, this file wins.

## Layout

```
backend/
  main.py          app, routes, static mount (frontend/ only, mounted after /api)
  config.py        .env loading
  deepseek.py      client: timeout, retry, usage logging, pydantic validation
  prices.py        fetch, parse, validate, average, cache
  promo.py         promo text -> settings
  receipt.py       receipt extraction, Python compute_fill, comparison
  explain.py       explanation
frontend/
  optimizer.js     pure maths
  index.html       UI, CSS and page JS inline
tests/
  js/optimizer.test.js
  backend/test_*.py
  fixtures/        already present, do not edit the expected values
```

Delete each `.gitkeep` once its folder has a real file.

## Changes from the spec, with reasons

1. **Model is `deepseek-flash`, not `deepseek-chat`.** DeepSeek announced `deepseek-chat` would be discontinued on 2026-07-24, and it is no longer in their model list. Read the name from `DEEPSEEK_MODEL`. Thinking is on by default, so send `"thinking": {"type": "disabled"}` as a top-level field in the request body.
2. **Price source is `https://numbers.sg/data/petrol-prices.csv`** (CC BY 4.0, meant for reuse, no key). Checked 2026-12-28: motorist.sg and petrolprice.sg both forbid automated extraction in their terms, so do not fetch them.
   - It covers **Shell and Caltex only**. SPC, Esso and Sinopec prices are typed in by hand. Say so in the UI. Do not scrape numbers.sg's HTML page to fill the gap.
   - Show the credit: "Source: Shell and Caltex, compiled by Numbers.sg, CC BY 4.0", linking to `https://numbers.sg/prices/petrol/` and `https://creativecommons.org/licenses/by/4.0/`.
3. **The CSV is parsed in Python first; DeepSeek is the fallback.** The file is a history of price changes, so an old price also "literally appears in the source" and would pass the spec's string check. Python takes the newest row per brand and grade, which is exact and works without a key. If the CSV header is not the expected one and a key is set, use the DeepSeek extractor described in the spec, with its range and string checks. Build and test both paths.

## Optimiser

`optimizer.js` is a classic script. It sets `globalThis.Optimizer` and also `module.exports` when `module` exists. ES modules fail over `file://`, and the calculator must work when `index.html` is opened from disk.

Settings object (rates are fractions; the UI shows percentages):

```js
{ pricePerLitre: 3.56, kioskRate: 0.23,
  vouchers: [{ value: 4, minSpend: 50, qty: 2 }],
  card: { enabled: true, type: "fixed" /* or "percent" */, amount: 3, minFinalSpend: 50, cap: null },
  maxLitres: 45,
  order: "vouchers_first",      // or "kiosk_first"
  minSpendBasis: "gross" }      // or "after_kiosk"
```

These are also the UI defaults. `combo` is an array of counts, one per voucher row. For a percent card, `amount: 0.05` means 5%.

`computeFill(P, combo, settings)` returns `{ eligible, gross, voucherTotal, kioskDiscount, beforeCard, cardApplied, cardDiscount, final, litres, costPerLitre, savingsRate, deadZone }`. `deadZone` is true when a voucher is used, the card is enabled and its minimum is not met.

- **No rounding inside the maths.** Rounding to cents lets the optimiser find fake bargains at tiny amounts, such as a $0.01 fill. Format to cents only for display.
- Use a `1e-9` tolerance on every `>=` threshold check.
- Loop over integer cents (`P = cents / 100`), never `P += 0.01`. `P_max` is `maxLitres * pricePerLitre` floored to the cent.
- The min-spend basis is independent of the order: gross means `P`, after_kiosk means `(1 - k) * P`. All four combinations must work.
- Clamp so nothing goes negative: `beforeCard >= 0` and `cardDiscount <= beforeCard`.

**Closed form** is valid only for `vouchers_first` + `gross`, card off or fixed, every `minSpend >= value`, and `minFinalSpend >= amount`. Otherwise use brute force alone. When it is valid, run both. Tests assert they agree; in the page, a disagreement logs `console.error` and the brute-force result is used.

**Ties.** With no voucher and no reachable card discount, every P gives the same $/L. Treat savings rates within `1e-12` as equal, then prefer fewer vouchers, then the larger P. Mark such a result `flat: true` with `flatFrom` (the smallest P with the same rate), and have the headline say any amount from there gives the same rate. Without this the app recommends pumping $0.01.

**Performance.** Skip combinations whose minimum spend cannot be met at `P_max`. Debounce input. If there are more than 2,000 combinations, show a message instead of freezing the page.

**Voucher plan.** Repeat the best single fill, removing used vouchers. Stop when none remain, when the best fill uses no voucher, or when nothing is feasible. List any unused vouchers. State in the UI that it assumes the card discount can be used on every visit, and that a greedy plan is not guaranteed to be the overall best.

Validate inputs (p > 0, 0 <= k < 1, non-negative amounts, whole-number quantities) and show errors beside the field.

## Expected results (independently checked)

p=3.56, card $3 min $50, vouchers $4 min $50:

| k | vouchers used | best P | final | savings | $/L |
|---|---|---|---|---|---|
| 23% | 0 | 64.94 | 47.0038 | 27.62% | 2.5767 |
| 23% | 1 | 68.94 | 47.0038 | 31.82% | 2.4272 |
| **23%** | **2** | **100.00** | **67.84** | **32.16%** | **2.4151** |
| 0 | 0 | 50.00 | 47.00 | 6.00% | 3.3464 |
| **0** | **1** | **54.00** | **47.00** | **12.96%** | **3.0985** |
| 0 | 2 | 100.00 | 89.00 | 11.00% | 3.1684 |

`tests/fixtures/fill_cases.json` has 11 `computeFill` cases. Run it against both the JS and Python versions, comparing within `1e-6`. For ineligible cases, check only `eligible`.

## Backend

**DeepSeek client.** Call `POST {DEEPSEEK_BASE_URL}/chat/completions` with httpx.
- For JSON calls, send `response_format: {"type": "json_object"}`. The prompt must contain the word "json" and an example of the shape.
- `content` can be only spaces even when `finish_reason` is `stop`. Treat blank, truncated or schema-invalid output as a failed attempt.
- 15 s timeout, one retry. Do not retry 401 or 402.
- Log token usage. Never log the key.
- Inject the client so tests can fake it. No test touches the network or needs a key.

**Errors.** No key returns 503. An upstream failure returns 502. Both carry a short readable `detail` that the UI shows. Nothing AI-related may block the calculator.

**`GET /api/prices`** returns `{ prices: [{brand, grade, listed_price_per_litre, as_of_date}], averages, source, source_url, fetched_at, stale }`.
- `as_of_date` is the date that price last changed, not the date it was checked. Show both dates in the UI, clearly labelled.
- The CSV has a source line first and a second, unrelated SingStat table below the brand rows. Stop at the blank line after the brand rows.
- Reject prices outside 1.50 to 5.00. In the DeepSeek path, compare the string check numerically so `4.3` matches `4.30`.
- Averages are per grade, over the latest price per brand. Label them "average of Shell and Caltex", not "all brands".
- Cache for 6 hours in `backend/.cache/`. If a refresh fails, return the old cache with `stale: true`. With no cache, return 502.
- Use a generic User-Agent with no personal details.

**`POST /api/parse-promo`** takes `{text}` and returns only the fields the text mentions: `{ vouchers?, card?, kiosk_rate? }`. Vouchers in the preview are added as rows, not used to replace existing ones. Missing quantity defaults to 1 and is flagged in the preview. Apply only on click.

**`POST /api/parse-receipt`** takes `{text, settings}`.
- DeepSeek extracts gross, coupon total, kiosk discount, total before card, card discount, final and litres. Any may be null. Treat signs as noise and store positive amounts.
- Every extracted number must appear in the pasted text, or it is dropped.
- Python then finds the voucher combination matching the coupon total, runs `compute_fill`, and returns one check per line: `{ field, receipt, expected, ok, explanation }`. Tolerance is $0.01 for money and 0.01 for litres.
- If the kiosk line fails under the selected order but passes under the other, say so. That is how the user confirms the order.
- Mask digit runs of 12 or more (allowing spaces and dashes) before sending, since receipts can carry card numbers. Skip OCR.

**`POST /api/explain`** takes the computed result, already formatted for display. Reject a reply containing a number that was not supplied, retry once, then return an error. Fetch it on a button click, not on every input change. Clear it when inputs change.

## UI

- Mobile first, since it is used at the pump. Show the headline without scrolling past a long form.
- Draw the chart as inline SVG. Plot the best $/L across combinations at each P, from the lowest meaningful P to `P_max`, with the optimum marked.
- Insert LLM and user text with `textContent`, never `innerHTML`.
- Under `file://` or with the backend down, AI sections show a short "needs the server" note and everything else works.

## Commit order

1. `docs:` or `chore:` CLAUDE.md, `.claude/settings.json`, `.gitignore`, `.env.example`
2. Remaining scaffold: docs, fixtures, test config
3. Optimiser and its tests
4. Backend and its tests, one commit per feature
5. Frontend
6. README
