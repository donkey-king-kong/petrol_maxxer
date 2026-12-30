# Implementation plan

Read `docs/SPEC.md` first. This file settles the points the spec leaves open. Where they differ, this file wins.

## Layout

```
backend/
  main.py          app, routes, static mount (frontend/ only, mounted after /api)
  config.py        .env loading
  deepseek.py      client: timeout, retry, usage logging, pydantic validation
  prices.py        fetch, parse, validate, cache
  receipt.py       image checks and receipt reading
frontend/
  optimizer.js     pure maths
  receipt.js       pure receipt analysis, on top of optimizer.js
  compare.js       pure price lookup and comparison of saved setups
  index.html       UI, CSS and page JS inline
tests/
  js/*.test.js
  backend/test_*.py
  fixtures/        already present, do not edit the expected values
```

## Changes from the spec, with reasons

1. **Model is `deepseek-flash`, not `deepseek-chat`.** DeepSeek announced `deepseek-chat` would be discontinued on 2026-07-24, and it is no longer in their model list. Read the name from `DEEPSEEK_MODEL`. Thinking is on by default, so send `"thinking": {"type": "disabled"}` as a top-level field in the request body.
2. **Price source is `https://numbers.sg/data/petrol-prices.csv`** (CC BY 4.0, meant for reuse, no key). Checked 2026-12-28: motorist.sg and petrolprice.sg both forbid automated extraction in their terms, so do not fetch them.
   - It covers **Shell and Caltex only**. For SPC, Esso and Sinopec, use the average of the covered brands for that grade and label it as an estimate. Say so in the UI. Do not scrape numbers.sg's HTML page to fill the gap.
   - Show the credit: "Source: Shell and Caltex, compiled by Numbers.sg, CC BY 4.0", linking to `https://numbers.sg/prices/petrol/` and `https://creativecommons.org/licenses/by/4.0/`.
3. **No AI for prices.** Python takes the newest row per brand and grade, which is exact and works without a key. If the CSV header is not the expected one, use the cache, or show the error if there is none.
4. **Removed features.** The promo reader, the "explain why" text and price averages from the spec are not built. DeepSeek is only used to read receipt images.
5. **Receipts are images, not pasted text,** and are analysed in the browser.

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

The UI starts blank and has no price or tank field, because users do not know them: `pricePerLitre` comes from brand and grade, and `maxLitres` is fixed at 45. `combo` is an array of counts, one per voucher row. For a percent card, `amount: 0.05` means 5%.

`computeFill(P, combo, settings)` returns `{ eligible, gross, voucherTotal, kioskDiscount, beforeCard, cardApplied, cardDiscount, final, litres, costPerLitre, savingsRate, deadZone }`. `deadZone` is true when a voucher is used, the card is enabled and its minimum is not met.

- **No rounding inside the maths.** Rounding to cents lets the optimiser find fake bargains at tiny amounts, such as a $0.01 fill. Format to cents only for display.
- Use a `1e-9` tolerance on every `>=` threshold check.
- Loop over integer cents (`P = cents / 100`), never `P += 0.01`. `P_max` is `maxLitres * pricePerLitre` floored to the cent.
- The min-spend basis is independent of the order: gross means `P`, after_kiosk means `(1 - k) * P`. All four combinations must work.
- Clamp so nothing goes negative: `beforeCard >= 0` and `cardDiscount <= beforeCard`.

**Closed form** is valid only for `vouchers_first` + `gross`, card off or fixed, every `minSpend >= value`, and `minFinalSpend >= amount`. Otherwise use brute force alone. When it is valid, run both. Tests assert they agree; in the page, a disagreement logs `console.error` and the brute-force result is used.

**Ties.** With no voucher and no reachable card discount, every P gives the same $/L. Treat savings rates within `1e-12` as equal, then prefer the larger total voucher value (fewer visits), then fewer vouchers (so a $0 voucher is not wasted), then the larger P. Mark such a result `flat: true` with `flatFrom` (the smallest P with the same rate), and have the headline say any amount from there gives the same rate. Without this the app recommends pumping $0.01.

**Performance.** Skip combinations whose minimum spend cannot be met at `P_max`. Debounce input. If there are more than 2,000 combinations, show a message instead of freezing the page.

**Voucher plan.** First repeat the best single fill, removing used vouchers, until none remain, the best fill uses no voucher, or nothing is feasible. This decides which vouchers are worth using; list the rest as unused. Then find the split of those vouchers into visits with the lowest average cost per litre (`bestSplit`, exact to the cent). Among splits that tie, take the fewest visits, then one that includes the headline fill. If there are too many combinations to search, keep the first plan, return `exact: false` and say in the UI that there may be a cheaper way. State that it assumes the card discount can be used on every visit.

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

`tests/fixtures/fill_cases.json` has 11 `computeFill` cases. Run it against `optimizer.js`, comparing within `1e-6`. For ineligible cases, check only `eligible`.

## Backend

**DeepSeek client.** Call `POST {DEEPSEEK_BASE_URL}/chat/completions` with httpx.
- For JSON calls, send `response_format: {"type": "json_object"}`. The prompt must contain the word "json" and an example of the shape.
- `content` can be only spaces even when `finish_reason` is `stop`. Treat blank, truncated or schema-invalid output as a failed attempt.
- 15 s timeout, one retry. Do not retry 401 or 402.
- Log token usage. Never log the key.
- Inject the client so tests can fake it. No test touches the network or needs a key.

**Errors.** No key returns 503. An upstream failure returns 502. Both carry a short readable `detail` that the UI shows. Nothing AI-related may block the calculator.

**`GET /api/prices`** returns `{ prices: [{brand, grade, listed_price_per_litre, as_of_date}], source, source_url, fetched_at, stale }`.
- `as_of_date` is the date that price last changed, not the date it was checked.
- The CSV has a source line first and a second, unrelated SingStat table below the brand rows. Stop at the blank line after the brand rows.
- Reject prices outside 1.50 to 5.00.
- Fetch once per Singapore calendar day and cache in `backend/.cache/`. One request brings every brand and grade, so changing the selection never sends another. Vercel functions cannot write there, so fresh replies also carry an `s-maxage` that ends at midnight, for its CDN. If a refresh fails, return the old cache with `stale: true`. With no cache, return 502.
- Use a generic User-Agent with no personal details.

**`POST /api/read-receipt`** takes `{"image": "data:image/jpeg;base64,...", "passcode": "..."}`. JSON avoids a multipart dependency.
- PNG or JPEG only, checked by file signature, at most 8 MB decoded. Otherwise 422, or 413 if too big.
- Sent to `deepseek-flash` as an `image_url` content part with JSON output and thinking disabled. `deepseek-v4-pro` does not take images.
- Returns `gross, coupon_total, kiosk_discount, total_before_card, card_discount, final_total, litres` (positive number or null) and `brand, grade, date` (text or null). The prompt says to copy only what is printed and never calculate.
- The image is never logged or stored.
- With `RECEIPT_PASSCODE` set, a missing or wrong passcode gets 401 before anything is sent to DeepSeek. On Vercel, a key without a passcode counts as off (503), so the public site never spends the balance by accident. Locally the passcode is optional.
- The page shows the passcode field after the first 401, and keeps a passcode that worked under `petrol_maxxer.passcode`.
- Replies are capped at 500 tokens.

## Receipt analysis (`frontend/receipt.js`)

Shown in this order, leaving out what cannot be worked out:

1. Cost per litre paid: `final / litres`.
2. Optimal or not: compare with the best fill for the current settings at the receipt's own price, `gross / litres`. Differences under $0.001/L count as the same. Prices outside $0.50 to $20 mean a field was misread, so skip.
3. Discounts missed at the amount pumped: the final paid minus the lowest possible final at that amount.
4. Which order the kiosk line fits. If only the unselected one, offer to switch. If both, say nothing.
5. Lines that do not add up, with a tolerance of $0.01, and 0.01 for litres. Totals are checked against the receipt's own lines; vouchers, kiosk, card and litres against the page's settings.

2 and 3 use the vouchers and card entered on the page.

## UI

- Two tabs under the header, "Before pumping" (default) and "After pumping" (`#after`, so it can be linked to and the back button works). Switching only hides and shows, so nothing typed or being read is lost. "Clear all" is on both.
- Before pumping: inputs on the left and results on the right. Below 900px it is one column in the order of use: saved setups, form, save, answer, analysis. If the details are complete when the page opens there, they start as a small card of labelled values (Petrol, Kiosk, Voucher, Card), so the answer is at the top. After that only Done closes the form, so it never closes while in use.
- After pumping: the receipt check on the left and "Your receipt" on the right, with a short empty state. It uses the discounts from the first tab and says so, with a link, when there are none.
- The answer card is there from the start and updates as you type. It uses whatever is complete: a half-filled voucher or card discount is left out and named under the figures. A figure that is not known yet is a dash, and the line below says what it needs. The best amount needs one discount, "My amount" needs only an amount, and litres need a brand. The other panels appear with the first result.
- If prices cannot be loaded, Brand and Grade are hidden and cost per litre is left out, never guessed.
- Grade, card discount type and "How discounts are applied" are segmented controls, built on radio buttons.
- The receipt check is one card with a "Photo" or "Type it in" switch. Typing asks for pump amount, amount paid and litres; the four discount fields sit under a closed "Add discounts from the receipt" row. Blank fields have no placeholder and mean not known.
- A photo read fills the typed view and opens the discount row if any discount was found. A read that finds nothing leaves typed numbers alone.
- The answer card says "You save $X compared with paying full price", with the percentage smaller.
- A line under the answer gives the brand, grade and price, then "Last updated 29 Dec": `fetched_at` (when it was last checked) in Singapore time, not `as_of_date`. An estimated price says "about". With `stale: true` it says the price may be out of date. The comparison card shows the same date.
- While the headline is off screen on the Before tab, the answer stays in view: in the toolbar at 900px and up, and below that in a pill floating at the bottom ("Pump $100", "$2.42/L"; "about" when estimated, "pay $67.84" when there is no price). Tapping it goes to the answer card. An "Edit discounts" button floats at the bottom right of a phone whenever the form is closed or scrolled away; it opens the form and goes to it. While the form is on screen the same button is "Done": it closes the form and shows the details card and answer. If something is half filled in, the form stays open and Done goes to the answer, which says what is not counted. It never moves: the answer pill takes the room beside it. The page gets bottom padding and focused fields are scrolled clear of it.
- Under `file://`, Brand, Grade and the Photo view are hidden and everything else works.
- The answer card has two tabs along its top edge, "Best amount" (default) and "My amount". They are underlined text, so they do not look like the page switch above them. The second replaces the headline with an outlined field, "How much do you want to pump?", for an amount in dollars. It starts empty, as a filled-in amount in the headline style was mistaken for an answer. What you pay and the litres, with the cheapest vouchers for that amount (`bestAtAmount`), are the two biggest things on the card, with the saving and cost per litre under them. Below, one piece of advice says how much more or less to pump to reach the best amount, why (card discount, vouchers), and what that changes in the bill and litres, with a button that fills it in. Both use the same discounts. The breakdown, chart and pinned answer follow the typed amount; the voucher table and visit plan are hidden, as they are only about the best one. It notes a fill over 45 L, and a missed card minimum if the advice does not cover it. Without a price the litres are left out. Neither the choice nor the amount is saved.
- The table compares fills for one visit. Voucher counts that need more than 45 L get one closing row that says so and links to the plan.
- Draw the chart as inline SVG, with the optimum marked. The cost axis runs on to a labelled line well below the lowest cost, so the best point does not look like zero. The label sits under the point with a background-coloured outline, and stays visible while another point is being read.
- `chartSeries` says, for each point, which combination wins and whether the card applies. `chartMarks` turns that into the drops and the dead zones. Each drop has its amount and what starts there in one row above the plot, and the widest dead zone says "No card discount" inside its shading. If that is too narrow, as on a phone, a line under the chart with a matching swatch gives the amounts instead ("$50 to $68.93 is too little for your card discount"): a label beside the shading seemed to be about the wrong part. The top row says "card discount", or "card −$3" if that does not fit. If the drop labels do not all fit, the best fill's and the card's are kept first.
- Light or dark is a sun and moon pair in the header, with the one in use raised, as a bare switch there did not say what it was for. It is one button, announced as a "Dark mode" switch.
- The icon is a white petrol pump on the accent colour. `icons/icon.svg` is the source; the PNGs are drawn from it, full-bleed with more margin, for home screens. `manifest.json` names them and keeps `display: browser`, so a saved page still opens as a normal tab.
- Insert user and server text with `textContent`, never `innerHTML`.

## Saved setups

Kept in `localStorage` under `petrol_maxxer.setups` as `{ loaded, items: [{ id, name, settings }] }`. `settings` holds brand, grade, kiosk rate, vouchers, card, order and minimum-spend basis, never the price, so a loaded setup uses today's. Every stored field is checked on load. A name that is taken gets a number. "Clear all" forgets which setup is loaded but never deletes one.

## Where to pump (`frontend/compare.js`)

Shown on the Before tab when two or more saved setups are complete. Each setup's best fill is worked out at the selected grade and its own brand's price, cheapest first. SPC, Esso and Sinopec are estimates, so an estimate is never marked "Cheapest" over another brand, and the card gives the pump price at which it stops (or would start) winning. A brand that lists its grades but not this one says so. Without prices the setups are ranked by percentage saved. Tapping a row loads that setup and keeps the selected grade.

## Commit order

1. `docs:` or `chore:` CLAUDE.md, `.claude/settings.json`, `.gitignore`, `.env.example`
2. Remaining scaffold: docs, fixtures, test config
3. Optimiser and its tests
4. Backend and its tests, one commit per feature
5. Frontend
6. README
