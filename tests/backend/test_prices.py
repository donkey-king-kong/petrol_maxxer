from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from backend import prices
from backend.main import app

CSV = (Path(__file__).parent.parent / "fixtures" / "numbers-sg-petrol.csv").read_text(encoding="utf-8")
NOW = datetime(2026, 12, 28, 1, tzinfo=timezone.utc)  # 9 am in Singapore
OTHER_LAYOUT = "brand | grade | price\nShell | 95 | 3.56\nCaltex | 98 | 4.30\nShell | 98 | 9.99\n"


def row(brand, grade, price, day="2026-12-01"):
    return {"brand": brand, "grade": grade, "listed_price_per_litre": price, "as_of_date": day}


def found(rows):
    return {(r.brand, r.grade): (r.listed_price_per_litre, r.as_of_date.isoformat()) for r in rows}


def offline():
    raise httpx.ConnectError("offline")


def test_csv_takes_the_newest_row_per_brand_and_grade():
    assert found(prices.parse_csv(CSV)) == {
        ("Caltex", "92"): (3.53, "2026-11-27"),
        ("Caltex", "95"): (3.56, "2026-11-27"),
        ("Caltex", "98"): (4.26, "2026-11-27"),
        ("Caltex", "diesel"): (4.04, "2026-11-04"),
        ("Shell", "95"): (3.56, "2026-11-25"),
        ("Shell", "98"): (4.08, "2026-11-25"),
        ("Shell", "diesel"): (3.99, "2026-12-15"),
        ("Shell", "premium"): (4.3, "2026-11-25"),
    }


def test_csv_rejects_out_of_range_prices_and_bad_rows():
    text = "\n".join([
        prices.HEADER,
        "2026-12-02,Shell,95,9.99,x",
        "2026-12-01,Shell,95,3.50,x",  # an older price must not stand in
        "2026-12-02,Shell,98,1.49,x",
        "not-a-date,Shell,92,3.00,x",
        "2026-12-02,Caltex,95,abc,x",
        "2026-12-02,Caltex,98,4.20,x",
        "",
        "2026-12-02,Caltex,92,3.00,x",  # after the blank line
    ])
    assert found(prices.parse_csv(text)) == {("Caltex", "98"): (4.2, "2026-12-02")}


def test_fetches_once_per_singapore_day(tmp_path):
    cache = tmp_path / "prices.json"
    first = prices.get_prices(fetch=lambda: CSV, cache_file=cache, now=NOW)
    assert first["stale"] is False
    assert first["source_url"] == "https://numbers.sg/prices/petrol/"
    assert set(first) == {"prices", "source", "source_url", "fetched_at", "stale"}

    late = NOW + timedelta(hours=14, minutes=59)  # 11:59 pm
    assert prices.get_prices(fetch=offline, cache_file=cache, now=late) == first

    midnight = NOW + timedelta(hours=15)
    fresh = prices.get_prices(fetch=lambda: CSV, cache_file=cache, now=midnight)
    assert fresh["fetched_at"] == midnight.isoformat()


def test_cdn_copy_expires_at_midnight_in_singapore():
    assert prices.seconds_left_today(NOW) == 15 * 3600
    assert prices.seconds_left_today(NOW + timedelta(hours=14, minutes=59)) == 60
    assert prices.seconds_left_today(NOW + timedelta(hours=15)) == 24 * 3600


def test_failed_refresh_returns_the_old_cache_as_stale(tmp_path):
    cache = tmp_path / "prices.json"
    first = prices.get_prices(fetch=lambda: CSV, cache_file=cache, now=NOW)
    for fetch in [offline, lambda: OTHER_LAYOUT, lambda: prices.HEADER]:
        again = prices.get_prices(fetch=fetch, cache_file=cache, now=NOW + timedelta(days=1))
        assert again == {**first, "stale": True}


def test_new_layout_without_a_cache_is_a_clear_error(tmp_path):
    with pytest.raises(prices.PriceError, match="Type your price"):
        prices.get_prices(fetch=lambda: OTHER_LAYOUT, cache_file=tmp_path / "c.json", now=NOW)


def test_route_returns_502_without_prices_or_cache(tmp_path, monkeypatch):
    monkeypatch.setattr(
        "backend.main.get_prices",
        lambda: prices.get_prices(fetch=offline, cache_file=tmp_path / "c.json"),
    )
    response = TestClient(app).get("/api/prices")
    assert response.status_code == 502
    assert "Type your price" in response.json()["detail"]


@pytest.mark.parametrize("stale", [False, True])
def test_only_fresh_prices_are_cached_by_the_cdn(monkeypatch, stale):
    monkeypatch.setattr("backend.main.get_prices", lambda: {"prices": [], "stale": stale})
    response = TestClient(app).get("/api/prices")
    assert ("s-maxage" in response.headers.get("Cache-Control", "")) is not stale
