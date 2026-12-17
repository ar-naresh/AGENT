"""Recovery for models that serialize a tool call as their entire text reply."""
from __future__ import annotations

import json
import re
import uuid


FENCE = re.compile(r"```(?:json)?[ \t]*\r?\n(.*?)\r?\n?```", re.IGNORECASE | re.DOTALL)
TAG = re.compile(r"<tool_call>\s*(.*?)\s*</tool_call>", re.DOTALL)
FUNCTION_HEADER = re.compile(r"^functions\.[a-zA-Z0-9_-]+:\s*$")


class TextToolError(ValueError):
    pass


def _looks_like_call(value: object) -> bool:
    return isinstance(value, dict) and (
        "tool_calls" in value or "function" in value
        or ("name" in value and "arguments" in value)
    )


def text_tool_calls(content: object, limit: int) -> list[dict]:
    if not isinstance(content, str):
        return []
    text = content.strip()
    if FUNCTION_HEADER.fullmatch(text):
        raise TextToolError("The tool name arrived without arguments.")
    fenced = FENCE.fullmatch(text)
    raw = fenced.group(1).strip() if fenced else text
    tags = list(TAG.finditer(raw))
    explicit = raw.startswith("<tool_call>")
    if tags and not TAG.sub("", raw).strip():
        chunks = [match.group(1) for match in tags]
    elif explicit:
        raise TextToolError("The tool-call tags were incomplete or contained extra text.")
    else:
        if not raw.startswith(("{", "[")):
            return []
        chunks = [raw]
    if len(raw) > 120_000:
        raise TextToolError("The tool-shaped reply exceeded the size limit.")
    try:
        decoded = [json.loads(chunk) for chunk in chunks]
    except ValueError:
        if explicit or ('"name"' in raw and '"arguments"' in raw) or '"tool_calls"' in raw:
            raise TextToolError("The tool-shaped reply contained invalid JSON.") from None
        return []
    values = decoded if len(chunks) > 1 else decoded[0]
    if isinstance(values, dict) and set(values) == {"tool_calls"}:
        values = values["tool_calls"]
        explicit = True
    if not isinstance(values, list):
        values = [values]
    if not explicit and not any(_looks_like_call(value) for value in values):
        return []
    if not values or len(values) > limit:
        raise TextToolError("Return a supported number of tool calls.")

    calls = []
    for entry in values:
        if not isinstance(entry, dict):
            raise TextToolError("Each tool call must be an object.")
        if "function" in entry:
            if not set(entry) <= {"function", "id", "type"}:
                raise TextToolError("The tool envelope contained extra fields.")
            entry = entry["function"]
        if not isinstance(entry, dict):
            raise TextToolError("Each tool call needs only a name and arguments.")
        if set(entry) == {"name"} and explicit:
            entry = {"name": entry["name"], "arguments": {}}
        if set(entry) != {"name", "arguments"}:
            raise TextToolError("Each tool call needs only a name and arguments.")
        name, arguments = entry["name"], entry["arguments"]
        if arguments is None:
            arguments = {}
        if not isinstance(name, str) or not isinstance(arguments, (str, dict)):
            raise TextToolError("Use a tool name and an arguments object.")
        calls.append({
            "id": "recovered-" + uuid.uuid4().hex, "type": "function",
            "function": {
                "name": name,
                "arguments": arguments if isinstance(arguments, str) else json.dumps(arguments, ensure_ascii=False),
            },
        })
    return calls
