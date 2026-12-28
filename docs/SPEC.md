# petrol_maxxer: petrol fill optimiser with AI helpers

Tells me how much petrol to pump (in $) to get the LOWEST cost per litre after stacking vouchers, a kiosk % discount and a credit card rebate. Singapore context (SGD, SPC/Shell/Esso/Caltex/Sinopec).

## Architecture
- backend/: Python 3.11+, FastAPI, httpx, pydantic, python-dotenv. Serves the frontend and the /api routes. Holds DEEPSEEK_API_KEY from .env. The frontend never sees the key.
- frontend/: a single index.html with vanilla JS (no build step), served by FastAPI.
- The optimiser maths lives in a pure JS module (frontend/optimizer.js), so it works offline. The AI features are optional extras: if the backend or the key is missing, the calculator still works with manual input.
- DeepSeek: OpenAI-compatible API (base URL https://api.deepseek.com, model "deepseek-chat"). Use JSON output mode and validate every response with pydantic. Never let the LLM compute prices, discounts or the optimum.

## Inputs (all editable, saved to localStorage)
- Pump price per litre, p (e.g. 3.56). Can be autofilled by the AI price fetch (see below).
- Kiosk discount rate, k (e.g. 23%). Can be 0.
- Vouchers: a list of rows, each with value v (e.g. $4), min spend m (e.g. $50), quantity available q. Add/remove rows.
- Card discount: type (fixed $ or %), amount c (e.g. $3), min FINAL spend M (e.g. $50), optional cap for % type. Toggle on/off.
- Max tank space in litres, L_max (caps the pump amount at P_max = L_max × p)
- Order setting (dropdown), default = "Vouchers → Kiosk % → Card"; alternative = "Kiosk % → Vouchers → Card"
- Voucher min-spend basis (dropdown): default = "gross pump amount"; alternative = "amount after kiosk %"

## Calculation (default order, which matches a real SPC receipt)
Let P = gross pump amount, n_i = vouchers of type i used.
1. Voucher eligibility: Σ n_i·m_i ≤ P (each voucher needs its own min spend; 2×$4-off-$50 needs P ≥ 100)
2. Voucher total: V = Σ n_i·v_i
3. Kiosk discount applies AFTER vouchers: A = (1 − k)(P − V)
4. Card discount applies only if A ≥ M: F = A − C, else F = A
   (C = c for fixed; for %, C = min(c%·A, cap))
5. Litres = P / p; cost per litre = F / (P/p) = p·F/P
6. Savings rate S = 1 − F/P

For the alternative order (kiosk first): A0 = (1−k)P, vouchers checked against the selected basis, A = A0 − V, then card check on A.

## Optimisation
- For every voucher combination (0..q_i of each type), find the best P.
- Closed form (default order, fixed card): with V and the combination's min spend Σn_i·m_i fixed, S = k + ((1−k)V + C)/P, which DECREASES as P increases, so the best P is the smallest feasible one:
  - with card:    P* = max(Σ n_i·m_i, V + M/(1−k))
  - without card: P* = Σ n_i·m_i (or any P > 0 if no vouchers)
  Round P* UP to the nearest cent and re-check that all conditions still hold.
- Discard P* > P_max. Pick the combination with the lowest cost per litre.
- ALSO run a brute-force check over P from $0.01 to P_max in 1-cent steps (all combos) and assert it agrees with the closed form. Use the brute force as the source of truth for % card discounts and the alternative order.

## Output
- Big headline: "Pump $X.XX using N vouchers → pay $Y.YY → $Z.ZZZ/L (S% off)"
- Table of the best P for each voucher count/combination: pump, vouchers, kiosk discount, card discount, final pay, litres, $/L, savings %
- Line chart of $/L vs pump amount (0..P_max), with the optimum marked
- Step-by-step breakdown of the chosen fill, laid out like a receipt (gross → coupons → kiosk discount → card → total)
- "Plan all my vouchers" section: greedily repeat the best single fill with the remaining vouchers until none are left (or the next fill isn't worth it); show each visit and the total saved
- Warning text if a pump amount falls into a "dead zone" (voucher used but card min not met)

## AI features (DeepSeek)

### 1. Latest pump prices (GET /api/prices)
- DeepSeek cannot browse the web. The backend must FETCH a real public source first: find a reputable page listing current Singapore pump prices by brand and grade (e.g. 92/95/98/Premium/Diesel), check its robots.txt / terms allow fetching, and tell me which source you chose.
- Pass the fetched HTML/text to DeepSeek and ask it to extract strict JSON: [{brand, grade, listed_price_per_litre, as_of_date}]. Validate with pydantic. Reject any price outside $1.50–$5.00/L. Keep only prices that literally appear in the source text (string check), so nothing is invented.
- Compute averages per grade in Python, not with the LLM.
- Cache the result for 6 hours (local JSON file). Show "source + as-of date" in the UI. If the fetch or the parse fails, return the last cached value with a "stale" flag, or let the user type the price in.
- UI: pick brand + grade → autofill p, or use "average of all brands" for that grade.

### 2. Promo text → settings (POST /api/parse-promo)
- I paste promo text (e.g. "$4 off with min $50 spend on LEVO fuel" or "Citi card: $3 off min $50 nett spend"). DeepSeek returns strict JSON that maps onto the voucher rows / card fields / kiosk %.
- Show the parsed result as a preview diff. Only apply it to the inputs after I click "Apply". Never auto-apply.

### 3. Receipt check (POST /api/parse-receipt)
- I paste receipt text (OCR is optional: if you add it, use pytesseract on an uploaded image). DeepSeek extracts gross, coupon total, kiosk discount, card discount, final total and litres as JSON.
- Then the CODE recomputes the receipt from my settings and flags any mismatch (e.g. "kiosk discount 21.16 = 23% × (100 − 8) ✓"). This also lets me check the calculation order from a real receipt.

### 4. Plain-English explanation (POST /api/explain)
- Send the optimiser's computed result (numbers only) to DeepSeek and ask for a 2–3 sentence casual explanation of why that pump amount is best. The prompt must say to use ONLY the numbers provided. Display it under the headline.

### AI safety rules
- Timeouts (15s), a retry once, and a clear error message in the UI.
- Log token usage per call to the console; keep prompts short.
- Unit-test the parsers with saved sample HTML/text fixtures and a mocked DeepSeek client (no real API calls in tests).

## Tests (must pass)
Optimiser (JS, run with Node):
1. p=3.56, k=23%, 2 vouchers $4/$50, card $3 min final $50, P=100 → coupons 8.00, kiosk 21.16, before card 70.84, final 67.84, 28.090 L
2. Same setup, optimiser → best is P=100 with 2 vouchers (32.16% off, ~$2.415/L), beating 1 voucher at P=68.94 (~31.8%)
3. k=0, 1 voucher $4/$50, card $3 min $50 → best P=54.00, final 47.00 (12.96% off)
4. k=0, 2 vouchers → best is 1 voucher at $54 per fill; the greedy plan gives 2 visits × $54, saving $14 in total vs $11 for one $100 fill
Backend (pytest):
5. The price parser rejects invented/out-of-range prices and handles a malformed LLM response
6. The receipt check on this text flags a match with the default settings: gross 100.00, coupon -8.00, discounts -21.16, total 70.84, card disc 3.00, final 67.84, 28.090 LTR

## Run instructions (put in README)
- cp .env.example .env, then add DEEPSEEK_API_KEY
- pip install -r backend/requirements.txt
- uvicorn backend.main:app --reload, then open http://localhost:8000

Keep the code readable, with the formula logic in its own pure function computeFill(P, combo, settings) so it's easy to test.
