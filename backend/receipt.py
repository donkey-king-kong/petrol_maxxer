"""Receipt check: the LLM reads the numbers, this code recomputes them.

compute_fill is a port of frontend/optimizer.js. tests/fixtures/fill_cases.json
runs against both, so change them together.
"""

import itertools
import math
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from backend.deepseek import DeepSeekClient

EPS = 1e-9
MONEY_TOLERANCE = 0.01
LITRES_TOLERANCE = 0.01
MAX_COMBOS = 2000
NUMBER = re.compile(r"\d+(?:,\d{3})*(?:\.\d+)?")
# 12 or more digits, possibly split by single spaces or dashes: card numbers and the like.
LONG_DIGITS = re.compile(r"\d(?:[ -]?\d){11,}")

SYSTEM_PROMPT = (
    "Read the petrol receipt and copy out its numbers. Never calculate or guess: use null if a line is "
    'missing. Reply in json like {"gross":100.00,"coupon_total":8.00,"kiosk_discount":21.16,'
    '"total_before_card":70.84,"card_discount":3.00,"final_total":67.84,"litres":28.09}. '
    "gross is the pump amount, coupon_total the vouchers, kiosk_discount the station discount, "
    "card_discount the credit card rebate, final_total the amount paid."
)

Amount = Field(ge=0, allow_inf_nan=False)


class VoucherRow(BaseModel):
    value: float = Amount
    minSpend: float = Amount
    qty: int = Field(ge=0, le=1000)


class CardTerms(BaseModel):
    enabled: bool
    type: Literal["fixed", "percent"]
    amount: float = Amount
    minFinalSpend: float = Amount
    cap: float | None = Field(default=None, ge=0, allow_inf_nan=False)


class Settings(BaseModel):
    model_config = ConfigDict(extra="ignore")

    pricePerLitre: float = Field(gt=0, allow_inf_nan=False)
    kioskRate: float = Field(ge=0, lt=1)
    vouchers: list[VoucherRow] = Field(max_length=50)
    card: CardTerms
    order: Literal["vouchers_first", "kiosk_first"]
    minSpendBasis: Literal["gross", "after_kiosk"]


class Extracted(BaseModel):
    gross: float | None = None
    coupon_total: float | None = None
    kiosk_discount: float | None = None
    total_before_card: float | None = None
    card_discount: float | None = None
    final_total: float | None = None
    litres: float | None = None


class ReceiptError(Exception):
    """The receipt cannot be checked. The message is shown to the user."""


def compute_fill(P: float, combo: list[int], settings: dict) -> dict:
    k = settings["kioskRate"]
    card = settings["card"]
    V = sum(n * v["value"] for n, v in zip(combo, settings["vouchers"]))
    min_spend = sum(n * v["minSpend"] for n, v in zip(combo, settings["vouchers"]))
    basis = (1 - k) * P if settings["minSpendBasis"] == "after_kiosk" else P

    if settings["order"] == "kiosk_first":
        kiosk_discount = k * P
        before_card = max(0.0, (1 - k) * P - V)
    else:
        rest = max(0.0, P - V)
        kiosk_discount = k * rest
        before_card = (1 - k) * rest

    card_applied = card["enabled"] and before_card >= card["minFinalSpend"] - EPS
    card_discount = 0.0
    if card_applied:
        if card["type"] == "percent":
            cap = card.get("cap")
            card_discount = min(card["amount"] * before_card, math.inf if cap is None else cap)
        else:
            card_discount = card["amount"]
        card_discount = min(card_discount, before_card)

    final = before_card - card_discount
    return {
        "eligible": basis >= min_spend - EPS,
        "gross": P,
        "voucherTotal": V,
        "kioskDiscount": kiosk_discount,
        "beforeCard": before_card,
        "cardApplied": card_applied,
        "cardDiscount": card_discount,
        "final": final,
        "litres": P / settings["pricePerLitre"],
        "costPerLitre": settings["pricePerLitre"] * final / P,
        "savingsRate": 1 - final / P,
        "deadZone": sum(combo) > 0 and card["enabled"] and not card_applied,
    }


def mask_long_digits(text: str) -> str:
    return LONG_DIGITS.sub("[number]", text)


def extract(text: str, client: DeepSeekClient) -> Extracted:
    masked = mask_long_digits(text)
    written = {float(n.replace(",", "")) for n in NUMBER.findall(masked)}
    reply = client.ask_json(SYSTEM_PROMPT, masked, Extracted)
    # Signs are noise; a number that is not on the receipt is dropped.
    values = {
        name: abs(value) if value is not None and abs(value) in written else None
        for name, value in reply.model_dump().items()
    }
    return Extracted(**values)


def find_combo(coupon_total: float, gross: float, settings: dict) -> list[int] | None:
    """The voucher counts adding up to the coupon total, preferring eligible, then fewest."""
    ranges = [range(row["qty"] + 1) for row in settings["vouchers"]]
    if math.prod(len(r) for r in ranges) > MAX_COMBOS:
        raise ReceiptError("Too many voucher combinations to check. Reduce the quantities.")
    matches = [
        list(combo)
        for combo in itertools.product(*ranges)
        if abs(sum(n * v["value"] for n, v in zip(combo, settings["vouchers"])) - coupon_total)
        <= MONEY_TOLERANCE + EPS
    ]
    if not matches:
        return None
    return min(matches, key=lambda c: (not compute_fill(gross, c, settings)["eligible"], sum(c)))


def kiosk_formula(P: float, V: float, settings: dict) -> str:
    percent = f"{settings['kioskRate'] * 100:g}%"
    if settings["order"] == "kiosk_first" or V == 0:
        return f"{percent} × {P:.2f}"
    return f"{percent} × ({P:.2f} − {V:.2f})"


def check_receipt(receipt: Extracted, settings: dict) -> dict:
    P = receipt.gross
    if not P:
        raise ReceiptError("Could not find the pump amount (gross) on this receipt.")

    coupons = receipt.coupon_total or 0.0
    combo = find_combo(coupons, P, settings)
    used = settings
    if combo is None:
        # Still check the other lines, using the receipt's coupon total as one voucher.
        used = {**settings, "vouchers": [{"value": coupons, "minSpend": 0, "qty": 1}]}
        fill = compute_fill(P, [1], used)
    else:
        fill = compute_fill(P, combo, settings)

    checks = []

    def check(field, expected, explanation, tolerance=MONEY_TOLERANCE, ok=None):
        value = getattr(receipt, field)
        if value is None:
            return
        if ok is None:
            ok = abs(value - expected) <= tolerance + EPS
        checks.append({"field": field, "receipt": value, "expected": expected, "ok": ok, "explanation": explanation})

    check("gross", P, "pump amount used for the checks below")
    if combo is None:
        check("coupon_total", None, "no combination of your vouchers adds up to this", ok=False)
    elif not fill["eligible"]:
        check("coupon_total", fill["voucherTotal"], "your vouchers' minimum spend is not met at this amount", ok=False)
    else:
        check("coupon_total", fill["voucherTotal"], f"{sum(combo)} voucher(s) from your list")

    V = fill["voucherTotal"]
    check("kiosk_discount", fill["kioskDiscount"], kiosk_formula(P, V, settings))
    check("total_before_card", fill["beforeCard"], f"{P:.2f} − {V:.2f} coupons − {fill['kioskDiscount']:.2f} kiosk")
    card = settings["card"]
    if fill["cardApplied"]:
        card_note = f"card applies: {fill['beforeCard']:.2f} meets the {card['minFinalSpend']:.2f} minimum"
    elif card["enabled"]:
        card_note = f"card does not apply: {fill['beforeCard']:.2f} is under the {card['minFinalSpend']:.2f} minimum"
    else:
        card_note = "the card discount is switched off in your settings"
    check("card_discount", fill["cardDiscount"], card_note)
    check("final_total", fill["final"], f"{fill['beforeCard']:.2f} − {fill['cardDiscount']:.2f} card")
    check("litres", fill["litres"], f"{P:.2f} ÷ {settings['pricePerLitre']:g} per litre", LITRES_TOLERANCE)

    order_note = None
    if any(c["field"] == "kiosk_discount" and not c["ok"] for c in checks):
        other = "kiosk_first" if settings["order"] == "vouchers_first" else "vouchers_first"
        alternative = compute_fill(P, [1], {**used, "order": other, "vouchers": [{"value": V, "minSpend": 0, "qty": 1}]})
        if abs(receipt.kiosk_discount - alternative["kioskDiscount"]) <= MONEY_TOLERANCE + EPS:
            name = "Kiosk % → Vouchers → Card" if other == "kiosk_first" else "Vouchers → Kiosk % → Card"
            order_note = f"The kiosk discount matches the other order: {name}. Try switching the order setting."

    return {
        "checks": checks,
        "combo": combo,
        "order_note": order_note,
        "all_ok": all(c["ok"] for c in checks),
    }
