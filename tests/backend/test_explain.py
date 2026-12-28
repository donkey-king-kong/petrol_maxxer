import pytest
from fastapi.testclient import TestClient

from backend.deepseek import DeepSeekError
from backend.explain import explain
from backend.main import app, get_client
from conftest import FakeDeepSeek

FACTS = {"Pump amount": "$100.00", "Vouchers used": "2", "You pay": "$67.84", "Savings": "32.16%"}
GOOD = "Pump $100 so both of your 2 vouchers count. You pay $67.84, which is 32.16% off."
INVENTED = "Pump $100.00 and save $32.20."


def test_accepts_a_reply_using_only_supplied_numbers():
    client = FakeDeepSeek(GOOD)
    assert explain(FACTS, client) == GOOD
    assert "response_format" not in client.requests[0]


def test_retries_an_invented_number_then_gives_up():
    assert explain(FACTS, FakeDeepSeek(INVENTED, GOOD)) == GOOD
    with pytest.raises(DeepSeekError):
        explain(FACTS, FakeDeepSeek(INVENTED, INVENTED))


def test_route():
    web = TestClient(app)
    assert web.post("/api/explain", json={"facts": FACTS}).status_code == 503
    try:
        app.dependency_overrides[get_client] = lambda: FakeDeepSeek(GOOD)
        assert web.post("/api/explain", json={"facts": FACTS}).json() == {"explanation": GOOD}

        app.dependency_overrides[get_client] = lambda: FakeDeepSeek(500, 500)
        assert web.post("/api/explain", json={"facts": FACTS}).status_code == 502
    finally:
        app.dependency_overrides.clear()
