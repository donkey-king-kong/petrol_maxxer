import pytest
from fastapi.testclient import TestClient

from backend.deepseek import DeepSeekError
from backend.main import app, get_client
from backend.promo import parse_promo
from conftest import FakeDeepSeek

TEXT = "$4 off with min $50 spend on LEVO fuel. Citi card: 5% off min $50 nett spend, capped at $3."


def test_returns_only_what_the_text_mentions():
    client = FakeDeepSeek({"vouchers": [{"value": 4, "min_spend": 50, "qty": None}], "card": None})
    assert parse_promo(TEXT, client) == {"vouchers": [
        {"value": 4, "min_spend": 50, "min_spend_assumed": False, "qty": 1, "qty_assumed": True},
    ]}


def test_percentages_become_fractions():
    client = FakeDeepSeek({
        "card": {"type": "percent", "amount": 5, "min_final_spend": 50, "cap": 3},
        "kiosk_discount_percent": 23,
    })
    assert parse_promo(TEXT, client) == {
        "card": {"type": "percent", "amount": 0.05, "min_final_spend": 50, "cap": 3},
        "kiosk_rate": 0.23,
    }


@pytest.mark.parametrize("bad", [
    "not json",
    {"vouchers": [{"value": -4}]},
    {"kiosk_discount_percent": 230},
    {"card": {"type": "percent", "amount": 500}},
])
def test_rejects_malformed_replies(bad):
    with pytest.raises(DeepSeekError):
        parse_promo(TEXT, FakeDeepSeek(bad, bad))


def test_route():
    web = TestClient(app)
    no_key = web.post("/api/parse-promo", json={"text": TEXT})
    assert no_key.status_code == 503
    assert "DEEPSEEK_API_KEY" in no_key.json()["detail"]

    app.dependency_overrides[get_client] = lambda: FakeDeepSeek({"kiosk_discount_percent": 23})
    try:
        assert web.post("/api/parse-promo", json={"text": TEXT}).json() == {"kiosk_rate": 0.23}
        assert web.post("/api/parse-promo", json={"text": ""}).status_code == 422
    finally:
        app.dependency_overrides.clear()
