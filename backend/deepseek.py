"""DeepSeek chat client: timeout, one retry, usage logging, reply validation."""

import logging
from typing import Callable, TypeVar

import httpx
from pydantic import BaseModel

log = logging.getLogger("uvicorn.error")

TIMEOUT_SECONDS = 15
ATTEMPTS = 2
NO_RETRY = {401: "DeepSeek rejected the API key", 402: "The DeepSeek account has no balance"}

T = TypeVar("T")


class NotConfigured(Exception):
    """No API key, so the AI features are off."""


class DeepSeekError(Exception):
    """DeepSeek could not give a usable answer. The message is shown to the user."""


class DeepSeekClient:
    def __init__(self, api_key: str, base_url: str, model: str, transport: httpx.BaseTransport | None = None):
        self._api_key = api_key
        self._url = base_url.rstrip("/") + "/chat/completions"
        self._model = model
        self._transport = transport

    def ask(self, system: str, user: str, parse: Callable[[str], T], json_mode: bool = True) -> T:
        """Return parse(reply). A ValueError from parse counts as a failed attempt."""
        body = {
            "model": self._model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "thinking": {"type": "disabled"},
        }
        if json_mode:
            body["response_format"] = {"type": "json_object"}

        problem = "DeepSeek request failed"
        for attempt in range(1, ATTEMPTS + 1):
            try:
                return parse(self._post(body))
            except httpx.TimeoutException:
                problem = "DeepSeek took too long to reply"
            except httpx.HTTPStatusError as error:
                status = error.response.status_code
                if status in NO_RETRY:
                    raise DeepSeekError(NO_RETRY[status]) from None
                problem = f"DeepSeek returned HTTP {status}"
            except httpx.HTTPError:
                problem = "Could not reach DeepSeek"
            except ValueError:  # includes pydantic and JSON errors
                problem = "DeepSeek sent an unusable reply"
            log.warning("DeepSeek attempt %d failed: %s", attempt, problem)
        raise DeepSeekError(problem)

    def ask_json(self, system: str, user: str, shape: type[BaseModel]):
        return self.ask(system, user, shape.model_validate_json)

    def _post(self, body: dict) -> str:
        with httpx.Client(timeout=TIMEOUT_SECONDS, transport=self._transport) as http:
            response = http.post(self._url, json=body, headers={"Authorization": f"Bearer {self._api_key}"})
        response.raise_for_status()
        data = response.json()
        usage = data.get("usage") or {}
        log.info(
            "DeepSeek tokens: prompt=%s completion=%s total=%s",
            usage.get("prompt_tokens"), usage.get("completion_tokens"), usage.get("total_tokens"),
        )
        try:
            choice = data["choices"][0]
            content = choice["message"]["content"]
        except (KeyError, IndexError, TypeError):
            raise ValueError("unexpected response shape") from None
        if choice.get("finish_reason") == "length":
            raise ValueError("reply was truncated")
        if not content or not content.strip():
            raise ValueError("reply was blank")
        return content.strip()
