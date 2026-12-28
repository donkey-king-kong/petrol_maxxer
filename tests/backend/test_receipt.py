import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.main import app, get_client
from backend.receipt import check_receipt, compute_fill, extract, mask_long_digits
from conftest import FakeDeepSeek

FIXTURES = Path(__file__).parent.parent / "fixtures"
CASES = json.loads((FIXTURES / "fill_cases.json").read_text())
TEXT = (FIXTURES / "spc-receipt.txt").read_text()
SETTINGS = CASES[0]["settings"]
REPLY = {
    "gross": 100.00, "coupon_total": -8.00, "kiosk_discount": -21.16, "total_before_card": 70.84,
    "card_discount": 3.00, "final_total": 67.84, "litres": 28.090,
}


def run(reply=REPLY, text=TEXT, settings=SETTINGS):
    return check_receipt(extract(text, FakeDeepSeek(reply)), settings)


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_shared_fill_cases(case):
    got = compute_fill(case["P"], case["combo"], case["settings"])
    assert got["eligible"] == case["expected"]["eligible"]
    if not case["expected"]["eligible"]:
        return
    for key, value in case["expected"].items():
        assert got[key] == pytest.approx(value, abs=1e-6), key


def test_receipt_matches_default_settings():
    result = run()
    assert result["all_ok"] is True
    assert result["combo"] == [2]
    assert result["order_note"] is None
    assert len(result["checks"]) == 7
    kiosk = next(c for c in result["checks"] if c["field"] == "kiosk_discount")
    assert kiosk["explanation"] == "23% × (100.00 − 8.00)"


def test_wrong_order_is_pointed_out():
    result = run(settings={**SETTINGS, "order": "kiosk_first"})
    assert result["all_ok"] is False
    assert "Vouchers → Kiosk % → Card" in result["order_note"]


def test_unknown_coupon_total_is_flagged_but_other_lines_still_checked():
    settings = {**SETTINGS, "vouchers": [{"value": 5, "minSpend": 50, "qty": 2}]}
    result = run(settings=settings)
    by_field = {c["field"]: c["ok"] for c in result["checks"]}
    assert by_field["coupon_total"] is False
    assert by_field["kiosk_discount"] is True
    assert result["combo"] is None


def test_numbers_not_on_the_receipt_are_dropped():
    got = extract(TEXT, FakeDeepSeek({**REPLY, "final_total": 12.34, "litres": None}))
    assert got.final_total is None
    assert got.coupon_total == 8


def test_long_digit_runs_are_masked_before_sending():
    text = TEXT + "CARD 4111 1111 1111 1111\nREF 123456-789012\n"
    client = FakeDeepSeek(REPLY)
    extract(text, client)
    sent = client.requests[0]["messages"][1]["content"]
    assert "4111" not in sent and "789012" not in sent
    assert "-8.00" in sent and "67.84" in sent
    assert mask_long_digits("100.00   -8.00  -21.16") == "100.00   -8.00  -21.16"


def test_route():
    web = TestClient(app)
    body = {"text": TEXT, "settings": SETTINGS}
    assert web.post("/api/parse-receipt", json=body).status_code == 503

    try:
        app.dependency_overrides[get_client] = lambda: FakeDeepSeek(REPLY)
        assert web.post("/api/parse-receipt", json=body).json()["all_ok"] is True

        app.dependency_overrides[get_client] = lambda: FakeDeepSeek({})
        no_gross = web.post("/api/parse-receipt", json=body)
        assert no_gross.status_code == 422
        assert "gross" in no_gross.json()["detail"]
    finally:
        app.dependency_overrides.clear()
