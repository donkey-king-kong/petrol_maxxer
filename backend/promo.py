"""Promo text to calculator settings. The LLM only extracts; the user applies."""

from typing import Literal

from pydantic import BaseModel, Field

from backend.deepseek import DeepSeekClient

SYSTEM_PROMPT = (
    "Extract petrol promo terms from the text. Use only what it says; leave out anything not mentioned "
    "and never calculate. Percentages are plain numbers (23 means 23%). Reply in json like "
    '{"vouchers":[{"value":4,"min_spend":50,"qty":2}],'
    '"card":{"type":"fixed","amount":3,"min_final_spend":50,"cap":null},"kiosk_discount_percent":23}. '
    'vouchers are coupons off a minimum spend. card is a credit card rebate; type is "fixed" (dollars) '
    'or "percent". kiosk_discount_percent is the station\'s own percentage discount.'
)


class Voucher(BaseModel):
    value: float = Field(ge=0, allow_inf_nan=False)
    min_spend: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    qty: int | None = Field(default=None, ge=1, le=100)


class Card(BaseModel):
    type: Literal["fixed", "percent"] | None = None
    amount: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    min_final_spend: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    cap: float | None = Field(default=None, ge=0, allow_inf_nan=False)


class Promo(BaseModel):
    vouchers: list[Voucher] | None = None
    card: Card | None = None
    kiosk_discount_percent: float | None = Field(default=None, ge=0, lt=100)


def to_settings(promo: Promo) -> dict:
    """Only what the text mentioned, with rates as fractions."""
    result: dict = {}
    if promo.vouchers:
        result["vouchers"] = [
            {
                "value": v.value,
                "min_spend": v.min_spend if v.min_spend is not None else 0,
                "min_spend_assumed": v.min_spend is None,
                "qty": v.qty if v.qty is not None else 1,
                "qty_assumed": v.qty is None,
            }
            for v in promo.vouchers
        ]
    if promo.card:
        card = promo.card.model_dump(exclude_none=True)
        if card.get("type") == "percent" and "amount" in card:
            if card["amount"] > 100:
                raise ValueError("card percentage is over 100")
            card["amount"] = card["amount"] / 100
        if card:
            result["card"] = card
    if promo.kiosk_discount_percent is not None:
        result["kiosk_rate"] = promo.kiosk_discount_percent / 100
    return result


def parse_promo(text: str, client: DeepSeekClient) -> dict:
    return client.ask(SYSTEM_PROMPT, text, lambda reply: to_settings(Promo.model_validate_json(reply)))
