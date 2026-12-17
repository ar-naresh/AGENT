"""Per-run limits shared across the writer, retry requests and optional advisers."""
from dataclasses import dataclass
import re
import threading
import time


@dataclass(frozen=True)
class Options:
    persona: str = "default"
    autoModel: bool = False
    retrieve: bool = False
    advisers: bool = False
    verify: bool = False
    allowMcpTools: bool = False
    economyModel: str = ""
    calls: int = 16
    output: int = 4096
    seconds: int = 0
    tokens: int = 0

    @classmethod
    def parse(cls, data):
        data = {} if data is None else data
        if not isinstance(data, dict) or data.keys() - cls.__annotations__.keys():
            raise ValueError("Unknown run options.")
        value = cls(**data)
        if value.persona not in ("default", "demon", "copilot", "brief"):
            raise ValueError("Unknown speaking style.")
        if any(type(flag) is not bool for flag in (value.autoModel, value.retrieve, value.advisers, value.verify, value.allowMcpTools)):
            raise ValueError("Run switches must be boolean.")
        for name, lo, hi in (("calls", 1, 30), ("output", 256, 4096), ("seconds", 0, 7200), ("tokens", 0, 2000000)):
            number = getattr(value, name)
            if type(number) is not int or not lo <= number <= hi:
                raise ValueError(f"Choose {name} between {lo} and {hi}.")
        if value.autoModel and value.economyModel:
            raise ValueError("Choose Auto or a manual economy model.")
        if value.advisers and value.autoModel and value.calls < 2:
            raise ValueError("Reserve two requests for one adviser and the writer.")
        if value.advisers and not value.autoModel and value.calls < 3:
            raise ValueError("Reserve at least three requests for two advisers and a writer.")
        if not isinstance(value.economyModel, str) or (value.economyModel and not re.fullmatch(
                r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}", value.economyModel)):
            raise ValueError("Enter a valid economy model ID.")
        return value

    def route(self, prompt, mode, model, *, rich=False):
        # Conservative routing. No change of account, endpoint, or protocol.
        if (self.economyModel and mode == "plan" and not rich and len(prompt) <= 240
                and re.match(r"(?i)^\s*(?:list|locate|find|where is|summari[sz]e|பட்டியலிடு|சுருக்கமாக)(?:\s|$)", prompt)
                and not re.search(r"(?i)\b(?:security|audit|design|review|migration|debug|and|then)\b|[;\n]", prompt)):
            return self.economyModel
        return model


def usage(payload):
    """Normalize counters, never guess token counts from character length."""
    data = payload.get("usage") or payload.get("usageMetadata")
    if not isinstance(data, dict):
        return None
    for before, after, extras in (
        ("prompt_tokens", "completion_tokens", ()),
        ("input_tokens", "output_tokens", ("cache_creation_input_tokens", "cache_read_input_tokens")),
        ("promptTokenCount", "candidatesTokenCount", ("thoughtsTokenCount",)),
    ):
        if before not in data or after not in data:
            continue
        if any(type(data.get(k, 0)) is not int or not 0 <= data.get(k, 0) <= 10**9 for k in (before, after, *extras)):
            return None
        extra = sum(data.get(k, 0) for k in extras)
        return (data[before], data[after] + extra) if before == "promptTokenCount" else (data[before] + extra, data[after])
    return None


class Ledger:
    def __init__(self, options):
        self.options = options
        self.lock = threading.Lock()
        self.started = time.monotonic()
        self.calls = self.reported = self.inputs = self.outputs = self.pending = 0

    def reserve(self, adviser=False):
        with self.lock:
            if self.calls >= self.options.calls - int(adviser):
                raise ValueError("Model request limit reached. Review saved progress before resuming.")
            if self.options.tokens and (self.inputs + self.outputs >= self.options.tokens or
                                        self.reported + self.pending < self.calls):
                raise ValueError("Token stop reached or usage missing. No further requests sent.")
            self.calls += 1
            self.pending += 1

    def record(self, counts):
        with self.lock:
            self.pending -= 1
            if counts is not None:
                self.reported += 1
                self.inputs += counts[0]
                self.outputs += counts[1]

    def snapshot(self):
        with self.lock:
            return {"calls": self.calls, "reported": self.reported, "input": self.inputs,
                    "output": self.outputs, "seconds": round(time.monotonic() - self.started, 2)}
