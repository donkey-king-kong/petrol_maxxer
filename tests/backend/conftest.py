import json

import httpx
import pytest

from backend.deepseek import DeepSeekClient


class FakeDeepSeek(DeepSeekClient):
    """A real client whose transport replays canned replies. No network, no key."""

    def __init__(self, *replies):
        self.requests = []
        self._replies = list(replies)
        super().__init__("test-key", "https://deepseek.invalid", "test-model", httpx.MockTransport(self._handle))

    def _handle(self, request):
        self.requests.append(json.loads(request.content))
        reply = self._replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        if isinstance(reply, int):
            return httpx.Response(reply)
        if isinstance(reply, (dict, list)):
            reply = json.dumps(reply)
        return httpx.Response(200, json={
            "choices": [{"message": {"content": reply}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
        })


@pytest.fixture(autouse=True)
def no_key_or_network(monkeypatch):
    """A real .env or socket must never be used by a test."""
    monkeypatch.setattr("backend.config.load_dotenv", lambda *args, **kwargs: None)
    for name in ["DEEPSEEK_API_KEY", "RECEIPT_PASSCODE", "VERCEL", "VERCEL_ENV", "AWS_LAMBDA_FUNCTION_NAME"]:
        monkeypatch.delenv(name, raising=False)

    def refuse(*args, **kwargs):
        raise AssertionError("tests must not use the network")

    monkeypatch.setattr("socket.socket.connect", refuse)
