"""Session-only model connections and protocol adapters."""
from __future__ import annotations

from dataclasses import dataclass, field
import json
from threading import RLock
from urllib.parse import quote, urlsplit
from urllib.request import Request, ProxyHandler, build_opener
import uuid

from .provider import CompatibleModel, NoRedirect, ProviderError


@dataclass(frozen=True)
class Preset:
    title: str
    protocol: str
    url: str
    auth: str = "bearer"


PRESETS = {
    "openai": Preset("OpenAI", "responses", "https://api.openai.com/v1/responses"),
    "anthropic": Preset("Anthropic Claude", "anthropic", "https://api.anthropic.com/v1/messages", "x-api-key"),
    "gemini": Preset("Google Gemini", "gemini", "https://generativelanguage.googleapis.com/v1beta", "x-goog-api-key"),
    "nvidia": Preset("NVIDIA NIM", "chat", "https://integrate.api.nvidia.com/v1/chat/completions"),
    "openrouter": Preset("OpenRouter", "chat", "https://openrouter.ai/api/v1/chat/completions"),
    "groq": Preset("Groq", "chat", "https://api.groq.com/openai/v1/chat/completions"),
    "deepseek": Preset("DeepSeek", "chat", "https://api.deepseek.com/chat/completions"),
    "mistral": Preset("Mistral", "chat", "https://api.mistral.ai/v1/chat/completions"),
    "xai": Preset("xAI", "chat", "https://api.x.ai/v1/chat/completions"),
    "together": Preset("Together AI", "chat", "https://api.together.ai/v1/chat/completions"),
    "fireworks": Preset("Fireworks", "chat", "https://api.fireworks.ai/inference/v1/chat/completions"),
    "moonshot": Preset("Moonshot", "chat", "https://api.moonshot.ai/v1/chat/completions"),
    "perplexity": Preset("Perplexity", "chat", "https://api.perplexity.ai/chat/completions"),
    "huggingface": Preset("Hugging Face Router", "chat", "https://router.huggingface.co/v1/chat/completions"),
    "bedrock": Preset("Amazon Bedrock API key", "chat", ""),
    "azure": Preset("Azure OpenAI", "chat", "", "api-key"),
    "ollama": Preset("Ollama", "chat", "http://127.0.0.1:11434/v1/chat/completions", "none"),
    "lmstudio": Preset("LM Studio", "chat", "http://127.0.0.1:1234/v1/chat/completions", "none"),
    "custom": Preset("Custom endpoint", "chat", ""),
}
PROTOCOLS = {"chat", "responses", "anthropic", "gemini"}
AUTH = {"bearer", "api-key", "x-api-key", "x-goog-api-key", "none"}


def validated_endpoint(value: str) -> str:
    if not isinstance(value, str) or not value or len(value) > 500 or any(char.isspace() or char == "\\" for char in value):
        raise ProviderError("Enter a valid endpoint URL.")
    try:
        address = urlsplit(value)
        loopback = address.hostname in {"127.0.0.1", "localhost", "::1"}
        if address.port is not None and not 1 <= address.port <= 65535:
            raise ValueError
    except ValueError:
        raise ProviderError("The endpoint port or host is invalid.") from None
    if not address.hostname or address.username or address.password or address.fragment:
        raise ProviderError("Endpoint URLs must exclude credentials and fragments.")
    if address.scheme != "https" and not (address.scheme == "http" and loopback):
        raise ProviderError("Use HTTPS for a remote endpoint or HTTP on loopback.")
    if address.query:
        from urllib.parse import parse_qs

        if set(parse_qs(address.query, keep_blank_values=True)) != {"api-version"}:
            raise ProviderError("Enter credentials in the key field. Only the api-version URL option is supported.")
    return value


class RouteState:
    """Shared by runs on one session connection. No credentials or prompts."""
    def __init__(self):
        self.lock = RLock()
        self.catalog = frozenset()
        self.until = {}
        self.blocked = 0.0
        self.review_after = 0.0


@dataclass(frozen=True)
class Connection:
    id: str
    title: str
    protocol: str
    endpoint: str
    auth: str
    key: str = field(repr=False)
    tools: bool = True
    routes: RouteState = field(default_factory=RouteState, compare=False, repr=False)

    def metadata(self) -> dict:
        return {
            "id": self.id, "title": self.title, "protocol": self.protocol,
            "origin": urlsplit(self.endpoint).netloc, "tools": self.tools,
        }


class Connections:
    def __init__(self) -> None:
        self.lock = RLock()
        self.entries: dict[str, Connection] = {}

    def add(self, body: dict) -> Connection:
        code = body.get("preset")
        if not isinstance(code, str) or code not in PRESETS:
            raise ProviderError("Choose a connection preset.")
        preset = PRESETS[code]
        custom = code in {"custom", "azure", "bedrock", "ollama", "lmstudio"}
        endpoint = validated_endpoint((body.get("endpoint") or preset.url) if custom else preset.url)
        protocol = body.get("protocol", preset.protocol) if code == "custom" else preset.protocol
        auth = body.get("auth", preset.auth) if code in {"custom", "ollama", "lmstudio"} else preset.auth
        if not isinstance(protocol, str) or not isinstance(auth, str) or protocol not in PROTOCOLS or auth not in AUTH:
            raise ProviderError("Choose a supported protocol and credential format.")
        key = body.get("key", "")
        if not isinstance(key, str) or len(key) > 8192 or any(not 32 < ord(c) < 127 for c in key):
            raise ProviderError("Enter a single-line API key without spaces.")
        if auth != "none" and not key:
            raise ProviderError("This connection needs an API key.")
        title = body.get("title") or preset.title
        if not isinstance(title, str) or len(title) > 70:
            raise ProviderError("Enter a short name for this connection.")
        with self.lock:
            if len(self.entries) >= 32:
                raise ProviderError("Remove a session connection before adding another.")
            connection = Connection(uuid.uuid4().hex, title, protocol, endpoint, auth, key, body.get("tools") is not False)
            self.entries[connection.id] = connection
        return connection

    def get(self, identifier: str) -> Connection:
        with self.lock:
            if not isinstance(identifier, str) or identifier not in self.entries:
                raise ProviderError("Connect a model provider in this session.")
            return self.entries[identifier]

    def list(self) -> list[dict]:
        with self.lock:
            return [entry.metadata() for entry in self.entries.values()]

    def remove(self, identifier: str) -> None:
        with self.lock:
            self.get(identifier)
            self.entries.pop(identifier)


def _arguments(call: dict) -> dict:
    try:
        value = json.loads(call["function"]["arguments"])
    except (KeyError, TypeError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def _call(identifier: str, name: str, arguments: dict | str) -> dict:
    return {
        "id": identifier, "type": "function",
        "function": {"name": name, "arguments": arguments if isinstance(arguments, str) else json.dumps(arguments)},
    }


def _merge(turns: list[dict], role: str, content: list[dict], field: str = "content") -> None:
    if turns and turns[-1]["role"] == role:
        turns[-1][field].extend(content)
    else:
        turns.append({"role": role, field: content})


class ConnectedModel(CompatibleModel):
    label = "The connected provider"

    def __init__(self, model: str, connection: Connection) -> None:
        super().__init__(model, connection.endpoint)
        self.connection = connection

    @property
    def local(self):
        return urlsplit(self.endpoint).hostname in {"127.0.0.1", "localhost", "::1"}

    def open(self, request: Request):
        if self.local:
            return build_opener(ProxyHandler({}), NoRedirect()).open(request, timeout=self.timeout)
        return super().open(request)

    def make_request(self, messages: list[dict], tools: list[dict]) -> Request:
        connection = self.connection
        tools = tools if connection.tools else []
        headers = {"Content-Type": "application/json"}
        if connection.auth == "bearer":
            headers["Authorization"] = "Bearer " + connection.key
        elif connection.auth != "none":
            headers[connection.auth] = connection.key
        url = self.endpoint
        definitions = [entry["function"] for entry in tools]
        protocol = connection.protocol
        if protocol == "anthropic":
            headers["anthropic-version"] = "2023-06-01"
            body = self.anthropic_body(messages, definitions)
        elif protocol == "gemini":
            url = url.rstrip("/") + "/models/" + quote(self.model.removeprefix("models/"), safe="") + ":generateContent"
            body = self.gemini_body(messages, definitions)
        elif protocol == "responses":
            body = self.responses_body(messages, definitions)
        else:
            turns = []
            for message in messages:
                turn = {key: value for key, value in message.items()
                        if key in {"role", "content", "tool_calls", "tool_call_id"}}
                native = message.get("wire")
                if turn["role"] == "assistant" and isinstance(native, dict) and isinstance(native.get("reasoning_content"), str):
                    turn["reasoning_content"] = native["reasoning_content"]
                turns.append(turn)
            body = {"model": self.model, "messages": turns, "max_tokens": self.output_limit}
            if tools:
                body["tools"] = tools
                body["tool_choice"] = "auto"
        return Request(url, data=json.dumps(body).encode(), headers=headers, method="POST")

    def anthropic_body(self, messages, definitions):
        turns = []
        for message in messages[1:]:
            role = message["role"]
            if role == "tool":
                _merge(turns, "user", [{"type": "tool_result", "tool_use_id": message["tool_call_id"], "content": message["content"]}])
            elif role == "assistant" and message.get("tool_calls"):
                content = [
                    {"type": "tool_use", "id": call["id"], "name": call["function"]["name"], "input": _arguments(call)}
                    for call in message["tool_calls"]
                ]
                _merge(turns, role, content)
            else:
                blocks = message["content"]
                if isinstance(blocks, list):
                    blocks = [
                        {"type": "image", "source": {"type": "base64", "media_type": block["image_url"]["url"].split(";")[0][5:],
                                                     "data": block["image_url"]["url"].split(",", 1)[1]}}
                        if block["type"] == "image_url" else block for block in blocks
                    ]
                else:
                    blocks = [{"type": "text", "text": blocks}]
                _merge(turns, role, blocks)
        body = {"model": self.model, "system": messages[0]["content"] if messages[0]["role"] == "system" else "", "max_tokens": self.output_limit, "messages": turns}
        if definitions:
            body["tools"] = [{"name": item["name"], "description": item["description"], "input_schema": item["parameters"]} for item in definitions]
        return body

    def gemini_body(self, messages, definitions):
        turns, names, call_ids = [], {}, set()
        for message in messages[1:]:
            role = message["role"]
            if role == "assistant" and message.get("tool_calls"):
                names.update((call["id"], call["function"]["name"]) for call in message["tool_calls"])
                call_ids.update(part["functionCall"]["id"] for part in message.get("wire", [])
                                if part.get("functionCall", {}).get("id"))
                _merge(turns, "model", message.get("wire") or [
                    {"functionCall": {"name": call["function"]["name"], "args": _arguments(call)}} for call in message["tool_calls"]
                ], "parts")
            elif role == "tool":
                _merge(turns, "user", [{"functionResponse": {
                    "name": names[message["tool_call_id"]], "response": {"result": message["content"]},
                    **({"id": message["tool_call_id"]} if message["tool_call_id"] in call_ids else {}),
                }}], "parts")
            else:
                blocks = message["content"]
                if isinstance(blocks, list):
                    blocks = [
                        {"inlineData": {"mimeType": block["image_url"]["url"].split(";")[0][5:],
                                        "data": block["image_url"]["url"].split(",", 1)[1]}}
                        if block["type"] == "image_url" else {"text": block["text"]} for block in blocks
                    ]
                else:
                    blocks = [{"text": blocks}]
                _merge(turns, "model" if role == "assistant" else "user", blocks, "parts")
        body = {"systemInstruction": {"parts": [{"text": messages[0]["content"]}]}, "contents": turns, "generationConfig": {"maxOutputTokens": self.output_limit}}
        if definitions:
            body["tools"] = [{"functionDeclarations": [
                {"name": item["name"], "description": item["description"], "parametersJsonSchema": item["parameters"]}
                for item in definitions
            ]}]
        return body

    def responses_body(self, messages, definitions):
        items = []
        for message in messages[1:]:
            role = message["role"]
            if role == "tool":
                items.append({"type": "function_call_output", "call_id": message["tool_call_id"], "output": message["content"]})
            elif role == "assistant" and message.get("tool_calls"):
                items.extend(message.get("wire") or [
                    {"type": "function_call", "call_id": call["id"], **call["function"]} for call in message["tool_calls"]
                ])
            else:
                content = message["content"]
                if isinstance(content, list):
                    content = [
                        {"type": "input_image", "image_url": block["image_url"]["url"]}
                        if block["type"] == "image_url" else {"type": "input_text", "text": block["text"]}
                        for block in content
                    ]
                items.append({"role": role, "content": content})
        body = {"model": self.model, "instructions": messages[0]["content"], "input": items, "max_output_tokens": self.output_limit, "store": False, "include": ["reasoning.encrypted_content"]}
        if definitions:
            body["tools"] = [{"type": "function", **item, "strict": False} for item in definitions]
        return body

    def parse_payload(self, payload: dict) -> dict:
        protocol = self.connection.protocol
        if protocol == "chat":
            answer = super().parse_payload(payload)
            if isinstance(answer.get("reasoning_content"), str) and answer.get("tool_calls"):
                return {**answer, "wire": {"reasoning_content": answer["reasoning_content"]}}
            return answer
        if protocol == "anthropic":
            items = payload["content"]
            if payload.get("stop_reason") == "max_tokens":
                raise ProviderError("Model reached its output budget.")
            if not isinstance(items, list) or not items:
                raise ProviderError(f"{self.label} returned an invalid completion.")
            return {"content": "\n".join(item["text"] for item in items if item.get("type") == "text"), "tool_calls": [
                _call(item["id"], item["name"], item["input"]) for item in items if item.get("type") == "tool_use"
            ]}
        if protocol == "gemini":
            candidate = payload["candidates"][0]
            reason = candidate.get("finishReason")
            if reason == "MAX_TOKENS":
                raise ProviderError("Model reached its output budget.")
            if reason in {"SAFETY", "RECITATION", "BLOCKLIST", "PROHIBITED_CONTENT", "SPII"}:
                raise ProviderError("Provider declined this completion.")
            items = candidate["content"]["parts"]
            return {"content": "\n".join(item["text"] for item in items if "text" in item and not item.get("thought")),
                    "tool_calls": [_call(call.get("id") or uuid.uuid4().hex, call["name"], call.get("args", {}))
                                   for item in items if (call := item.get("functionCall"))], "wire": items}
        if payload.get("status") == "incomplete":
            raise ProviderError("OpenAI returned an incomplete response.")
        if payload.get("status") == "failed":
            raise ProviderError(f"{self.label} returned HTTP 503.")
        items = payload["output"]
        return {
            "content": "\n".join(part["text"] for item in items if item["type"] == "message"
                                 for part in item["content"] if part["type"] == "output_text"),
            "tool_calls": [_call(item["call_id"], item["name"], item["arguments"])
                           for item in items if item["type"] == "function_call"],
            "wire": [item for item in items if item["type"] in {"function_call", "reasoning"}],
        }
def discover_models(connection):
    """List models at the configured origin only, without sending conversation data."""
    import re
    from urllib.error import HTTPError
    address = urlsplit(connection.endpoint)
    path = address.path.rstrip("/")
    if connection.protocol == "gemini":
        path += "/models"
    else:
        for suffix in ("/chat/completions", "/responses", "/messages"):
            if path.endswith(suffix):
                path = path[:-len(suffix)] + "/models"
                break
        else:
            raise ProviderError("No standard model catalog for this endpoint. Use manual setup.")
    adapter = ConnectedModel("catalog", connection)
    adapter.timeout = 12
    headers = {"Accept": "application/json"}
    if connection.auth == "bearer":
        headers["Authorization"] = "Bearer " + connection.key
    elif connection.auth != "none":
        headers[connection.auth] = connection.key
    if connection.protocol == "anthropic":
        headers["anthropic-version"] = "2023-06-01"
    url = address._replace(path=path).geturl()
    names = set()
    try:
        with adapter.open(Request(url, headers=headers)) as response:
            raw = response.read(4_000_001)
        if len(raw) > 4_000_000:
            raise ProviderError("Model catalog exceeds the size limit.")
        payload = json.loads(raw)
        rows = payload.get("data", payload.get("models"))
        if not isinstance(rows, list):
            raise ValueError
        for row in rows:
            if not isinstance(row, dict):
                continue
            if connection.protocol == "gemini" and "generateContent" not in row.get("supportedGenerationMethods", []):
                continue
            name = row.get("id") or row.get("name")
            if isinstance(name, str):
                if connection.protocol == "gemini":
                    name = name.removeprefix("models/")
                if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}", name) and not (connection.key and connection.key in name):
                    names.add(name)
    except HTTPError as exc:
        if exc.code in (401, 403):
            raise ProviderError("Access denied. Check your API key and provider permissions.") from None
        raise ProviderError(f"Model listing returned HTTP {exc.code}. Retry or use manual setup.") from None
    except (OSError, ValueError, TypeError, AttributeError):
        raise ProviderError("Could not load the model catalog. Retry or use manual setup.") from None
    if not names:
        raise ProviderError("No compatible model IDs returned. Try manual setup.")
    with connection.routes.lock:
        connection.routes.catalog = frozenset(names)
    return sorted(names, key=str.casefold)
