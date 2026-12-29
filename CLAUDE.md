# petrol_maxxer

## Git rules (mandatory)

- NEVER add Claude as a co-author in commits. No "Co-Authored-By: Claude" trailer and no "Generated with Claude Code" line, in commit messages or PR descriptions. Commits are authored by the user's git user only.
- NEVER commit secrets. The DeepSeek API key lives only in `.env` (gitignored). `.env.example` holds placeholders. Before every commit, check the staged diff for keys.
- Before every commit, check the message has no Claude trailer or attribution. If it does, fix it before committing.
- Use conventional commit messages (`feat:`, `fix:`, `test:`, `docs:`).
- Don't push until all tests pass. Then push to `main`.

## Purpose

Tells the user how much petrol to pump (in SGD) for the lowest cost per litre after stacking vouchers, a kiosk % discount and a card rebate. Singapore context.

Full requirements: `docs/SPEC.md`. Design decisions, which win where they differ from the spec: `docs/PLAN.md`.

## Architecture

- `frontend/optimizer.js`: all optimiser maths, pure, no DOM. **`computeFill(P, combo, settings)` lives here.** Classic script, not an ES module, so the page also works when opened from disk.
- `frontend/receipt.js`: receipt analysis, pure, no DOM, classic script. Uses `optimizer.js` for all the maths.
- `frontend/compare.js`: price lookup and comparison of saved setups, pure, no DOM, classic script.
- `frontend/index.html`: the UI, vanilla JS, no build step, no CDN.
- `backend/`: FastAPI. Serves `frontend/` only, plus the `/api` routes. Holds the DeepSeek key; the frontend never sees it.
- AI is optional. The calculator must work with no backend and no key.
- DeepSeek is only used to read receipt images. It copies printed numbers and never computes anything.
- Receipt images are never logged or stored.

## Calculation order (default, matches a real SPC receipt)

1. Voucher eligibility: Σ n·minSpend ≤ gross P
2. V = Σ n·value
3. Kiosk discount after vouchers: A = (1 − k)(P − V)
4. Card discount only if A ≥ card minimum: F = A − C
5. Cost per litre = p·F / P

Keep intermediate values unrounded. Round for display only.

The formula exists only in `frontend/optimizer.js`. Do not port it to Python. `tests/fixtures/fill_cases.json` is run against it.

## Commands

```
python3.12 -m venv .venv && source .venv/bin/activate   # system python3 is 3.9, too old
pip install -r backend/requirements.txt
uvicorn backend.main:app --reload                       # http://localhost:8000
npm test                                                # optimiser, receipt and comparison tests
python -m pytest                                        # backend tests
```
