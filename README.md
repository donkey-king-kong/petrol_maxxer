# petrol_maxxer

Calculates the petrol pump amount that gets the lowest cost per litre after stacking fuel vouchers, kiosk discounts and credit card rebates. Built for Singapore (SGD).

With the default settings ($3.56/L, 23% kiosk discount, two $4-off-$50 vouchers, $3 card rebate on $50 nett) it says: **pump $100.00 using 2 vouchers and pay $67.84**.

## Run

The calculator alone needs nothing: open `frontend/index.html` in a browser.

For price autofill and the AI features, run the server (Python 3.11 or newer):

```
python3.12 -m venv .venv && source .venv/bin/activate
pip install -r backend/requirements.txt
cp .env.example .env    # then add your DEEPSEEK_API_KEY
uvicorn backend.main:app --reload
```

Then open <http://localhost:8000>.

A DeepSeek key is optional. Without one the calculator and price autofill still work, and the AI buttons say they are off. `.env` is gitignored; never commit it.

## Features

- Best pump amount for every voucher combination, with a receipt breakdown, a cost-per-litre chart and dead zone warnings.
- A plan for using up all your vouchers. It repeats the best single fill, assumes the card rebate can be used on every visit, and is not guaranteed to be the best overall.
- Latest pump prices.
- With a key: read promo text into settings (you click Apply), check a pasted receipt against your settings, and explain the result in plain English. The text you paste is sent to DeepSeek; runs of 12 or more digits in receipts are masked first.

The AI only extracts or rephrases. All prices, discounts and optimums are computed by the code.

## Pump prices

Source: Shell and Caltex, compiled by [Numbers.sg](https://numbers.sg/prices/petrol/), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).

**Only Shell and Caltex are covered.** Type in SPC, Esso and Sinopec prices yourself. These are listed pump prices before discounts, cached for 6 hours.

## Calculation order

The default matches a real SPC receipt: vouchers, then the kiosk percentage, then the card rebate if the remaining amount meets its minimum. The other order and the voucher minimum-spend basis can be changed on the page.

## Tests

```
npm test           # optimiser (Node)
python -m pytest   # backend; no network or key needed
```

Design notes are in [docs/SPEC.md](docs/SPEC.md) and [docs/PLAN.md](docs/PLAN.md).
