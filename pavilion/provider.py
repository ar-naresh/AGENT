"""OpenAI-compatible inference and a deterministic offline demonstration."""
from __future__ import annotations

import json
import os
from email.utils import parsedate_to_datetime
from http.client import HTTPException, IncompleteRead
import math
import time
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener


ENDPOINT = "https://integrate.api.nvidia.com/v1/chat/completions"
DEFAULT_MODEL = "moonshotai/kimi-k3.1-pro"
MAX_RESPONSE_BYTES = 2_000_000


class ProviderError(RuntimeError):
    pass


class ProviderTimeout(ProviderError):
    pass


class RateLimit(ProviderError):
    def __init__(self, label, retry_after=None):
        super().__init__(f"{label} rate-limited this run. Review saved progress before trying again.")
        delay = str(retry_after or "30").strip()
        self.delay = max(1, int(delay)) if delay.isascii() and delay.isdigit() and len(delay) <= 3 else None
        if self.delay is None:
            try:
                stamp = parsedate_to_datetime(delay)
                if stamp.tzinfo is not None:
                    self.delay = max(1, math.ceil(stamp.timestamp() - time.time()))
            except (TypeError, ValueError, OverflowError, OSError):
                pass


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, msg, headers, newurl):
        return None


class CompatibleModel:
    output_limit = 4096
    last_usage = None
    label = "Provider"
    key = None
    timeout = 60
    local = False

    def __init__(self, model: str, endpoint: str) -> None:
        self.model = model
        self.endpoint = endpoint

    def open(self, request: Request):
        return build_opener(NoRedirect()).open(request, timeout=self.timeout)

    def make_request(self, messages: list[dict], tools: list[dict]) -> Request:
        body = {"model": self.model, "messages": messages, "max_tokens": self.output_limit}
        if tools:
            body["tools"] = tools
            body["tool_choice"] = "auto"
        headers = {"Content-Type": "application/json"}
        if self.key:
            headers["Authorization"] = f"Bearer {self.key}"
        return Request(self.endpoint, data=json.dumps(body).encode("utf-8"), headers=headers, method="POST")

    def parse_payload(self, payload: dict) -> dict:
        choice = payload["choices"][0]
        if choice.get("finish_reason") == "length":
            raise ProviderError(f"{self.label} response reached its output budget.")
        return choice["message"]

    def complete(self, messages: list[dict], tools: list[dict]) -> dict:
        from .budget import usage
        self.last_usage = None
        request = self.make_request(messages, tools)
        try:
            with self.open(request) as response:
                raw = response.read(MAX_RESPONSE_BYTES + 1)
        except HTTPError as exc:
            if exc.code == 429:
                raise RateLimit(self.label, (exc.headers or {}).get("Retry-After")) from None
            raise ProviderError(f"{self.label} returned HTTP {exc.code}.") from None
        except (OSError, IncompleteRead, HTTPException) as exc:
            if isinstance(getattr(exc, "reason", exc), TimeoutError):
                raise ProviderTimeout(f"{self.label} response timed out after {self.timeout:g}s. Review saved progress and retry.") from None
            raise ProviderError(f"Could not reach {self.label}.") from None
        if len(raw) > MAX_RESPONSE_BYTES:
            raise ProviderError(f"{self.label} response exceeded the allowed size.")
        try:
            payload = json.loads(raw)
            if not isinstance(payload, dict):
                raise ValueError
            if isinstance(payload.get("error"), (dict, str)) and not any(
                k in payload for k in ("choices", "content", "candidates", "output")
            ):
                err = payload["error"]
                code = err.get("code") or err.get("status") if isinstance(err, dict) else None
                if code == 429 or str(code) == "RESOURCE_EXHAUSTED":
                    raise RateLimit(self.label)
                if code in (404, 408, 500, 502, 503, 504) or str(code) in ("UNAVAILABLE", "INTERNAL", "DEADLINE_EXCEEDED"):
                    raise ProviderError(f"{self.label} returned HTTP {code if isinstance(code, int) else 503}.")
                msg = err.get("message", "") if isinstance(err, dict) else str(err)
                raise ProviderError(f"{self.label} error: {str(msg)[:150] or 'upstream error.'}")
            self.last_usage = usage(payload)
            message = self.parse_payload(payload)
            if not isinstance(message, dict):
                raise ValueError
        except ProviderError:
            raise
        except (KeyError, IndexError, TypeError, ValueError):
            raise ProviderError(f"{self.label} returned an invalid completion.") from None
        return message


class Nvidia(CompatibleModel):
    label = "NVIDIA"

    def __init__(self, model: str = DEFAULT_MODEL) -> None:
        super().__init__(model, ENDPOINT)
        self.key = os.environ.get("NVIDIA_API_KEY")
        if not self.key:
            raise ProviderError("Set NVIDIA_API_KEY in the environment before selecting NVIDIA.")


class LocalModel(CompatibleModel):
    local = True
    label = "The local model"

    def __init__(self, model: str, port: int) -> None:
        super().__init__(model, f"http://127.0.0.1:{port}/v1/chat/completions")

    def open(self, request: Request):
        return build_opener(ProxyHandler({}), NoRedirect()).open(request, timeout=self.timeout)


class Demo:
    model = "offline-demo"

    def complete(self, messages: list[dict], tools: list[dict]) -> dict:
        if messages[-1]["role"] == "user":
            return {
                "content": "",
                "tool_calls": [
                    {"id": "demo-files", "type": "function", "function": {"name": "list_files", "arguments": "{}"}}
                ],
            }
        files = json.loads(messages[-1]["content"]).get("files", [])
        shown = ", ".join(files[:6]) or "no eligible tracked files"
        return {
            "content": (
                "Offline demo inspected the tracked file list. "
                f"Files seen: {shown}. "
                "This provider is deterministic. It did not interpret the request, edit code or run tests."
            )
        }
