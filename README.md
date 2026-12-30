# petrol_maxxer

On screen the app is called **Petrol Maxxer**.

Calculates the petrol pump amount that gets the lowest cost per litre after stacking fuel vouchers, kiosk discounts and credit card rebates. Built for Singapore (SGD).

For example ($3.56/L, 23% kiosk discount, two $4-off-$50 vouchers, $3 card rebate on $50 nett) it says: **pump $100.00 using 2 vouchers and pay $67.84**.

## Run

The calculator alone needs nothing: open `frontend/index.html` in a browser.

For live pump prices and receipt image reading, run the server (Python 3.11 or newer):

```
python3.12 -m venv .venv && source .venv/bin/activate
pip install -r backend/requirements.txt
cp .env.example .env    # then add your DEEPSEEK_API_KEY
uvicorn backend.main:app --reload
```

Then open <http://localhost:8000>.

A DeepSeek key is optional and only used to read receipt images. Without one the calculator, live prices and manual receipt entry still work. `.env` is gitignored; never commit it.

## Deploy to Vercel

1. In the project's Settings, set **Root Directory** to the repository root (leave it empty), not `backend`. `pyproject.toml` tells Vercel where the app is.
2. For receipt photos, add `DEEPSEEK_API_KEY` under Environment Variables. Also add `RECEIPT_PASSCODE`, a long passcode of your choice: the site is public, and reading a photo spends your DeepSeek balance. Without a passcode, photo reading stays off on Vercel. `.env` is not deployed.
3. Redeploy.

## Features

- On a phone, the answer stays pinned to the bottom of the screen while you edit.
- How much the fill saves against full price.
- **My setups**: save your discounts under a name and load them with one tap. They stay in your browser, and the price is always today's.
- **Where to pump**: with two or more saved setups, they are ranked by cost per litre at each brand's price. Estimated prices are marked, with the price at which the ranking would change.
- Two tabs: **Before pumping** to find the cheapest fill, and **After pumping** (`#after`) to check a receipt.
- Best pump amount for every voucher combination, with a breakdown, a cost-per-litre chart that labels each price drop and shades dead zones, and dead zone warnings.
- **Best amount** or **My amount**: tabs on the answer card, there from the start. Type any pump amount to see what you would pay, the litres you would get and how it compares with the best amount. It uses the discounts entered so far and picks the cheapest vouchers.
- A plan for using up all your vouchers, shown when it takes more than one visit or leaves some unused. It finds the split with the lowest cost per litre overall, and assumes the card discount works on every visit.
- Pick a brand and grade, and today's pump price is looked up for you.
- Results update as you fill things in. A discount counts once all its boxes are filled, and litres need a brand. Fills are limited to 45 L, and the answer says how many litres that is, so you can tell if your tank has room.
- Check a receipt: cost per litre paid, whether the fill was optimal, discounts missed, which calculation order it used and any line that does not add up. Upload a photo and correct what was read, or type in three numbers: pump amount, amount paid and litres. The discounts on the receipt are optional and add the line and order checks.

## Receipt photos

The photo is shrunk in your browser to at most 2000px and re-saved as JPEG, which strips location data. It is then sent to DeepSeek, so cover any card number first. The server does not log or store it. If `RECEIPT_PASSCODE` is set, the page asks for it the first time, and nothing is sent to DeepSeek until it is right. Your browser then remembers it. DeepSeek only copies the printed numbers; all the maths is done by the code.

## Pump prices

Source: Shell and Caltex, compiled by [Numbers.sg](https://numbers.sg/prices/petrol/), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).

**Only Shell and Caltex are covered.** For SPC, Esso and Sinopec the cost per litre is an estimate from the average Shell and Caltex price for that grade, or the one price if only one of them sells it. A line under the answer shows the price used, with "about" if it is an estimate, and the day it was last updated, and warns if it may be out of date. The best amount to pump does not depend on the price, unless the 45 L limit is reached. These are listed pump prices before discounts. One request a day fetches every brand and grade.

## Calculation order

The default matches a real SPC receipt: vouchers, then the kiosk percentage, then the card rebate if the remaining amount meets its minimum. The other order and the voucher minimum-spend basis can be changed on the page.

## Tests

```
npm test           # optimiser, receipt analysis and comparison (Node)
python -m pytest   # backend; no network or key needed
```

Design notes are in [docs/SPEC.md](docs/SPEC.md) and [docs/PLAN.md](docs/PLAN.md).
