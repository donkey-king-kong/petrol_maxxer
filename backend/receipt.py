"""Receipt reading: DeepSeek copies the numbers off a photo. frontend/receipt.js does all the maths."""

import base64
import binascii

from pydantic import BaseModel, ConfigDict, Field, field_validator

from backend.deepseek import DeepSeekClient

MAX_IMAGE_BYTES = 8 * 1024 * 1024
SIGNATURES = {"image/png": b"\x89PNG\r\n\x1a\n", "image/jpeg": b"\xff\xd8\xff"}

SYSTEM_PROMPT = (
    "Read the petrol receipt in the image and copy only what is printed. Never calculate, add up, convert "
    "or guess: use null for anything that is not printed or not legible. Reply in json like "
    '{"gross":100.00,"coupon_total":8.00,"kiosk_discount":21.16,"total_before_card":70.84,'
    '"card_discount":3.00,"final_total":67.84,"litres":28.09,"brand":"SPC","grade":"95","date":"31/01/2026"}. '
    "gross is the pump amount before discounts, coupon_total the vouchers, kiosk_discount the station "
    "discount, total_before_card the total after those two, card_discount the credit card rebate, "
    "final_total the amount paid. Write discounts as positive numbers."
)


class ImageError(Exception):
    """The upload is not an image we accept. The message is shown to the user."""

    def __init__(self, message: str, status: int = 422):
        super().__init__(message)
        self.status = status


class Extracted(BaseModel):
    model_config = ConfigDict(coerce_numbers_to_str=True)

    gross: float | None = Field(default=None, allow_inf_nan=False)
    coupon_total: float | None = Field(default=None, allow_inf_nan=False)
    kiosk_discount: float | None = Field(default=None, allow_inf_nan=False)
    total_before_card: float | None = Field(default=None, allow_inf_nan=False)
    card_discount: float | None = Field(default=None, allow_inf_nan=False)
    final_total: float | None = Field(default=None, allow_inf_nan=False)
    litres: float | None = Field(default=None, allow_inf_nan=False)
    brand: str | None = None
    grade: str | None = None
    date: str | None = None

    @field_validator(
        "gross", "coupon_total", "kiosk_discount", "total_before_card", "card_discount", "final_total", "litres"
    )
    @classmethod
    def positive_or_nothing(cls, value: float | None) -> float | None:
        return abs(value) or None if value is not None else None  # signs are noise

    @field_validator("brand", "grade", "date")
    @classmethod
    def short_text(cls, value: str | None) -> str | None:
        return (value or "").strip()[:40] or None


def check_image(data_url: str) -> str:
    """Return the data URL unchanged if it is a PNG or JPEG of an acceptable size."""
    header, _, encoded = data_url.partition(",")
    mime = header.removeprefix("data:").removesuffix(";base64")
    if header != f"data:{mime};base64" or mime not in SIGNATURES:
        raise ImageError("Send a PNG or JPEG image.")
    too_big = ImageError("That image is over 8 MB.", status=413)
    if len(encoded) > MAX_IMAGE_BYTES * 4 // 3 + 4:  # before spending memory on decoding it
        raise too_big
    try:
        image = base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError):
        raise ImageError("That image is damaged.") from None
    if len(image) > MAX_IMAGE_BYTES:
        raise too_big
    if not image.startswith(SIGNATURES[mime]):
        raise ImageError("That file is not a PNG or JPEG image.")
    return data_url


def read_receipt(data_url: str, client: DeepSeekClient) -> Extracted:
    content = [{"type": "image_url", "image_url": {"url": check_image(data_url)}}]
    return client.ask_json(SYSTEM_PROMPT, content, Extracted)
