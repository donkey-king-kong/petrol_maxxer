from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from backend import prices
from backend.main import app
from conftest import FakeDeepSeek

CSV = (Path(__file__).parent.parent / "fixtures" / "numbers-sg-petrol.csv").read_text(encoding="utf-8")
NOW = datetime(2026, 12, 28, 12, tzinfo=timezone.utc)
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


def test_llm_prices_must_be_in_range_and_in_the_source():
    client = FakeDeepSeek({"prices": [
        row("Shell", "95", 3.56),
        row("Caltex", "98", 4.3),  # written as 4.30
        row("Shell", "92", 3.11),  # invented
        row("Shell", "98", 9.99),  # out of range
    ]})
    assert found(prices.parse_with_llm(OTHER_LAYOUT, client)) == {
        ("Caltex", "98"): (4.3, "2026-12-01"),
        ("Shell", "95"): (3.56, "2026-12-01"),
    }


@pytest.mark.parametrize("bad", ["not json", "   ", {"prices": "none"}, {"prices": [row("Shell", "95", 3.11)]}])
def test_malformed_llm_reply_is_an_error(bad):
    client = FakeDeepSeek(bad, bad)
    with pytest.raises(prices.DeepSeekError):
        prices.parse_with_llm(OTHER_LAYOUT, client)
    assert len(client.requests) == 2


def test_works_without_a_key_then_caches_for_six_hours(tmp_path):
    cache = tmp_path / "prices.json"
    first = prices.get_prices(None, fetch=lambda: CSV, cache_file=cache, now=NOW)
    assert first["stale"] is False
    assert first["source_url"] == "https://numbers.sg/prices/petrol/"
    by_grade = {a["grade"]: a for a in first["averages"]}
    assert by_grade["98"]["average_price_per_litre"] == 4.17
    assert by_grade["98"]["brands"] == ["Caltex", "Shell"]
    assert by_grade["92"]["brands"] == ["Caltex"]

    later = prices.get_prices(None, fetch=offline, cache_file=cache, now=NOW + timedelta(hours=5))
    assert later == first


def test_failed_refresh_returns_the_old_cache_as_stale(tmp_path):
    cache = tmp_path / "prices.json"
    first = prices.get_prices(None, fetch=lambda: CSV, cache_file=cache, now=NOW)
    for fetch in [offline, lambda: OTHER_LAYOUT, lambda: prices.HEADER]:
        again = prices.get_prices(None, fetch=fetch, cache_file=cache, now=NOW + timedelta(hours=7))
        assert again == {**first, "stale": True}


def test_new_layout_falls_back_to_the_llm(tmp_path):
    client = FakeDeepSeek({"prices": [row("Shell", "95", 3.56)]})
    result = prices.get_prices(client, fetch=lambda: OTHER_LAYOUT, cache_file=tmp_path / "c.json", now=NOW)
    assert result["prices"] == [row("Shell", "95", 3.56)]


def test_route_returns_502_without_prices_or_cache(tmp_path, monkeypatch):
    monkeypatch.setattr(
        "backend.main.get_prices",
        lambda client: prices.get_prices(client, fetch=offline, cache_file=tmp_path / "c.json"),
    )
    response = TestClient(app).get("/api/prices")
    assert response.status_code == 502
    assert "Type your price" in response.json()["detail"]
