"""Latest Shell and Caltex pump prices from the Numbers.sg CSV, fetched once per Singapore day.

One request brings every brand and grade.
"""

import json
import logging
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import httpx
from pydantic import BaseModel, ValidationError

log = logging.getLogger("uvicorn.error")

CSV_URL = "https://numbers.sg/data/petrol-prices.csv"
SOURCE = "Shell and Caltex, compiled by Numbers.sg, CC BY 4.0"
SOURCE_URL = "https://numbers.sg/prices/petrol/"
USER_AGENT = "petrol-maxxer/1.0"
HEADER = "date,brand,grade,sgd_per_litre,how_read"
MIN_PRICE, MAX_PRICE = 1.50, 5.00
SINGAPORE = timezone(timedelta(hours=8))
CACHE_FILE = Path(__file__).resolve().parent / ".cache" / "prices.json"

class PriceRow(BaseModel):
    brand: str
    grade: str
    listed_price_per_litre: float
    as_of_date: date


class PriceError(Exception):
    """No prices are available. The message is shown to the user."""


class UnknownLayout(Exception):
    """The CSV header is not the one the parser understands."""


def in_range(price: float) -> bool:
    return MIN_PRICE <= price <= MAX_PRICE


def latest_per_brand_and_grade(rows: list[PriceRow]) -> list[PriceRow]:
    """The newest row for each brand and grade, dropping any with a price out of range."""
    newest: dict[tuple[str, str], PriceRow] = {}
    for row in rows:
        key = (row.brand, row.grade)
        if key not in newest or row.as_of_date > newest[key].as_of_date:
            newest[key] = row
    return [newest[key] for key in sorted(newest) if in_range(newest[key].listed_price_per_litre)]


def parse_csv(text: str) -> list[PriceRow]:
    lines = [line.strip() for line in text.lstrip("\ufeff").splitlines()]
    if HEADER not in lines:
        raise UnknownLayout
    rows = []
    for line in lines[lines.index(HEADER) + 1:]:
        if not line:  # a second, unrelated table follows the blank line
            break
        fields = line.split(",")
        if len(fields) != 5:
            continue
        day, brand, grade, price, _ = fields
        try:
            rows.append(PriceRow(brand=brand, grade=grade, listed_price_per_litre=price, as_of_date=day))
        except ValidationError:
            continue
    return latest_per_brand_and_grade(rows)


def fetch_csv() -> str:
    response = httpx.get(CSV_URL, headers={"User-Agent": USER_AGENT}, timeout=15, follow_redirects=True)
    response.raise_for_status()
    return response.text


def read_cache(path: Path) -> dict | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        datetime.fromisoformat(data["fetched_at"])
        return data
    except (OSError, ValueError, KeyError, TypeError):
        return None


def same_day(a: datetime, b: datetime) -> bool:
    return a.astimezone(SINGAPORE).date() == b.astimezone(SINGAPORE).date()


def seconds_left_today(now: datetime | None = None) -> int:
    """Until midnight in Singapore, when prices are next fetched."""
    local = (now or datetime.now(timezone.utc)).astimezone(SINGAPORE)
    midnight = local.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)
    return max(1, int((midnight - local).total_seconds()))


def get_prices(
    fetch=fetch_csv,
    cache_file: Path = CACHE_FILE,
    now: datetime | None = None,
) -> dict:
    now = now or datetime.now(timezone.utc)
    cached = read_cache(cache_file)
    if cached and same_day(datetime.fromisoformat(cached["fetched_at"]), now):
        return {**cached, "stale": False}

    try:
        rows = parse_csv(fetch())
        if not rows:
            raise PriceError("The price file had no usable prices")
    except (httpx.HTTPError, UnknownLayout, PriceError) as error:
        log.warning("Price refresh failed: %s", str(error) or "the price file has a new layout")
        if cached:
            return {**cached, "stale": True}
        raise PriceError("Could not get pump prices right now. Type your price in instead.") from None

    data = {
        "prices": [row.model_dump(mode="json") for row in rows],
        "source": SOURCE,
        "source_url": SOURCE_URL,
        "fetched_at": now.isoformat(),
    }
    try:
        cache_file.parent.mkdir(parents=True, exist_ok=True)
        cache_file.write_text(json.dumps(data), encoding="utf-8")
    except OSError as error:
        log.warning("Could not write the price cache: %s", error)
    return {**data, "stale": False}
