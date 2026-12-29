import base64

import pytest
from fastapi.testclient import TestClient

from backend.main import app, get_client
from backend.receipt import MAX_IMAGE_BYTES, ImageError, check_image, read_receipt
from conftest import FakeDeepSeek

REPLY = {
    "gross": 100.00, "coupon_total": -8.00, "kiosk_discount": -21.16, "total_before_card": 70.84,
    "card_discount": 3.00, "final_total": 67.84, "litres": 28.090, "brand": "SPC", "grade": 95, "date": None,
}
JPEG = b"\xff\xd8\xff\xe0 not a real photo"
PNG = b"\x89PNG\r\n\x1a\n rest"


def url(data=JPEG, mime="image/jpeg"):
    return f"data:{mime};base64,{base64.b64encode(data).decode()}"


def test_sends_the_image_as_a_content_part_with_json_output():
    client = FakeDeepSeek(REPLY)
    got = read_receipt(url(), client)
    body = client.requests[0]
    assert body["messages"][1]["content"] == [{"type": "image_url", "image_url": {"url": url()}}]
    assert body["response_format"] == {"type": "json_object"}
    assert body["thinking"] == {"type": "disabled"}
    assert "Never calculate" in body["messages"][0]["content"]
    assert (got.coupon_total, got.kiosk_discount, got.grade) == (8, 21.16, "95")


def test_missing_zero_and_blank_values_are_null():
    got = read_receipt(url(), FakeDeepSeek({"gross": 0, "litres": None, "brand": "  "}))
    assert set(got.model_dump().values()) == {None}


@pytest.mark.parametrize("image", [url(), url(PNG, "image/png")])
def test_accepts_png_and_jpeg(image):
    assert check_image(image) == image


@pytest.mark.parametrize("image", [
    "", "hello", "https://example.com/a.jpg",
    url(b"GIF89a", "image/gif"),
    url(PNG, "image/jpeg"),  # the signature does not match the type
    url(b"plain text"),
    "data:image/jpeg;base64,@@@@",
])
def test_rejects_anything_else(image):
    with pytest.raises(ImageError) as error:
        check_image(image)
    assert error.value.status == 422


@pytest.mark.parametrize("extra", [1, 1000])
def test_rejects_more_than_8_mb(extra):
    with pytest.raises(ImageError) as error:
        check_image(url(b"\xff\xd8\xff".ljust(MAX_IMAGE_BYTES + extra, b"0")))
    assert error.value.status == 413


def test_accepts_exactly_8_mb():
    check_image(url(b"\xff\xd8\xff".ljust(MAX_IMAGE_BYTES, b"0")))


def test_route(caplog):
    web = TestClient(app)
    body = {"image": url()}
    no_key = web.post("/api/read-receipt", json=body)
    assert no_key.status_code == 503
    assert "manually" in no_key.json()["detail"]

    try:
        app.dependency_overrides[get_client] = lambda: FakeDeepSeek(REPLY)
        assert web.post("/api/read-receipt", json=body).json()["final_total"] == 67.84
        assert web.post("/api/read-receipt", json={"image": "data:text/plain;base64,aGk="}).status_code == 422

        app.dependency_overrides[get_client] = lambda: FakeDeepSeek("nope", "nope")
        assert web.post("/api/read-receipt", json=body).status_code == 502
    finally:
        app.dependency_overrides.clear()
    assert url().split(",")[1] not in caplog.text


@pytest.fixture
def deepseek(monkeypatch):
    """The real get_client, but with a client that replays replies and records what was sent."""
    fake = FakeDeepSeek(REPLY)
    monkeypatch.setattr("backend.main.DeepSeekClient", lambda *args: fake)
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    return fake


@pytest.mark.parametrize("sent", [{}, {"passcode": ""}, {"passcode": "Correct horse"}, {"passcode": "caf\u00e9"}])
def test_nothing_is_sent_without_the_right_passcode(monkeypatch, deepseek, sent):
    monkeypatch.setenv("RECEIPT_PASSCODE", "correct horse")
    response = TestClient(app).post("/api/read-receipt", json={"image": url(), **sent})
    assert response.status_code == 401
    assert deepseek.requests == []


def test_the_right_passcode_reads_the_receipt(monkeypatch, deepseek):
    monkeypatch.setenv("RECEIPT_PASSCODE", "correct horse")
    monkeypatch.setenv("VERCEL", "1")
    response = TestClient(app).post("/api/read-receipt", json={"image": url(), "passcode": " correct horse "})
    assert response.json()["final_total"] == 67.84
    assert "correct horse" not in str(deepseek.requests)


@pytest.mark.parametrize("name", ["VERCEL", "VERCEL_ENV", "AWS_LAMBDA_FUNCTION_NAME"])
def test_photo_reading_is_off_on_the_public_site_without_a_passcode(monkeypatch, deepseek, name):
    monkeypatch.setenv(name, "1")
    response = TestClient(app).post("/api/read-receipt", json={"image": url()})
    assert response.status_code == 503
    assert deepseek.requests == []


def test_no_passcode_is_needed_on_your_own_computer(deepseek):
    assert TestClient(app).post("/api/read-receipt", json={"image": url()}).status_code == 200
