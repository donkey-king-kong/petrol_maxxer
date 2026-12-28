"""Latest Shell and Caltex pump prices from the Numbers.sg CSV, cached for 6 hours.

Python reads the CSV. DeepSeek is only asked if the file's layout changes.
"""

import json
import logging
import re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import httpx
from pydantic import BaseModel, ValidationError

from backend.deepseek import DeepSeekClient, DeepSeekError

log = logging.getLogger("uvicorn.error")

CSV_URL = "https://numbers.sg/data/petrol-prices.csv"
SOURCE = "Shell and Caltex, compiled by Numbers.sg, CC BY 4.0"
SOURCE_URL = "https://numbers.sg/prices/petrol/"
USER_AGENT = "petrol-maxxer/1.0"
HEADER = "date,brand,grade,sgd_per_litre,how_read"
MIN_PRICE, MAX_PRICE = 1.50, 5.00
CACHE_FOR = timedelta(hours=6)
CACHE_FILE = Path(__file__).resolve().parent / ".cache" / "prices.json"
LLM_SOURCE_CHARS = 6000

SYSTEM_PROMPT = (
    "Extract the current Singapore pump prices from the text. Use only values written in the text. "
    'Reply in json like {"prices":[{"brand":"Shell","grade":"95","listed_price_per_litre":3.56,'
    '"as_of_date":"2026-01-31"}]}. grade is one of 92, 95, 98, premium, diesel.'
)


class PriceRow(BaseModel):
    brand: str
    grade: str
    listed_price_per_litre: float
    as_of_date: date


class Extraction(BaseModel):
    prices: list[PriceRow]


class PriceError(Exception):
    """No prices are available. The message is shown to the user."""


class UnknownLayout(Exception):
    """The CSV header is not the one the Python parser understands."""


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


def parse_with_llm(text: str, client: DeepSeekClient) -> list[PriceRow]:
    source = text[:LLM_SOURCE_CHARS]
    written = {float(number) for number in re.findall(r"\d+(?:\.\d+)?", source)}

    def parse(reply: str) -> list[PriceRow]:
        rows = Extraction.model_validate_json(reply).prices
        kept = latest_per_brand_and_grade([row for row in rows if row.listed_price_per_litre in written])
        if not kept:
            raise ValueError("no price in the reply is both in range and in the source")
        return kept

    return client.ask(SYSTEM_PROMPT, source, parse)


def fetch_csv() -> str:
    response = httpx.get(CSV_URL, headers={"User-Agent": USER_AGENT}, timeout=15, follow_redirects=True)
    response.raise_for_status()
    return response.text


def averages(rows: list[PriceRow]) -> list[dict]:
    by_grade: dict[str, list[PriceRow]] = {}
    for row in rows:
        by_grade.setdefault(row.grade, []).append(row)
    return [
        {
            "grade": grade,
            "average_price_per_litre": round(sum(r.listed_price_per_litre for r in group) / len(group), 3),
            "brands": sorted(r.brand for r in group),
        }
        for grade, group in sorted(by_grade.items())
    ]


def read_cache(path: Path) -> dict | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        datetime.fromisoformat(data["fetched_at"])
        return data
    except (OSError, ValueError, KeyError, TypeError):
        return None


def get_prices(
    client: DeepSeekClient | None,
    fetch=fetch_csv,
    cache_file: Path = CACHE_FILE,
    now: datetime | None = None,
) -> dict:
    now = now or datetime.now(timezone.utc)
    cached = read_cache(cache_file)
    if cached and now - datetime.fromisoformat(cached["fetched_at"]) < CACHE_FOR:
        return {**cached, "stale": False}

    try:
        text = fetch()
        try:
            rows = parse_csv(text)
        except UnknownLayout:
            if client is None:
                raise PriceError("The price file has a new layout and no DeepSeek key is set") from None
            rows = parse_with_llm(text, client)
        if not rows:
            raise PriceError("The price file had no usable prices")
    except (httpx.HTTPError, DeepSeekError, PriceError) as error:
        log.warning("Price refresh failed: %s", error)
        if cached:
            return {**cached, "stale": True}
        raise PriceError("Could not get pump prices right now. Type your price in instead.") from None

    data = {
        "prices": [row.model_dump(mode="json") for row in rows],
        "averages": averages(rows),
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
