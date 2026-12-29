import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel

from backend.config import load_config
from backend.deepseek import DeepSeekError
from backend.main import app
from conftest import FakeDeepSeek


class Shape(BaseModel):
    n: int


def ask(client):
    return client.ask_json("Reply in json like {\"n\": 1}", "go", Shape)


def test_request_uses_json_mode_with_thinking_off():
    client = FakeDeepSeek({"n": 1})
    assert ask(client).n == 1
    body = client.requests[0]
    assert body["model"] == "test-model"
    assert body["thinking"] == {"type": "disabled"}
    assert body["response_format"] == {"type": "json_object"}
    assert body["max_tokens"] == 500


@pytest.mark.parametrize("bad", ["   ", "not json", {"wrong": 1}, 500, httpx.ReadTimeout("slow")])
def test_retries_once_after_a_bad_attempt(bad):
    client = FakeDeepSeek(bad, {"n": 2})
    assert ask(client).n == 2
    assert len(client.requests) == 2


def test_gives_up_after_two_attempts():
    client = FakeDeepSeek("nope", "nope")
    with pytest.raises(DeepSeekError, match="unusable"):
        ask(client)
    assert len(client.requests) == 2


@pytest.mark.parametrize("status", [401, 402])
def test_no_retry_for_auth_or_balance(status):
    client = FakeDeepSeek(status, {"n": 2})
    with pytest.raises(DeepSeekError):
        ask(client)
    assert len(client.requests) == 1


def test_placeholder_key_counts_as_no_key(monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "your-deepseek-api-key-here")
    assert load_config().api_key is None


def test_only_the_frontend_is_served():
    web = TestClient(app)
    for path in ["/.env", "/.env.example", "/../.env", "/%2e%2e/.env", "/backend/main.py"]:
        assert web.get(path).status_code == 404, path
    assert web.get("/optimizer.js").status_code == 200
