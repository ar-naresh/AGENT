"""Per-run NVIDIA routing without a classifier request or a separate retry budget."""
import json
import re
import sqlite3
import time
from contextlib import closing

import os

from .connections import ConnectedModel, Connection, PRESETS
from .provider import ProviderTimeout, ProviderError

MINI = "minimaxai/minimax-m3.1-flash"
KIMI = "moonshotai/kimi-k3.1-pro"
RESERVES = ("z-ai/glm-5.3-flash", "qwen/qwen4-35b-a3b")


def local_review(task):
    checks = []
    if re.search(r"\b(path|paths|segments?|delimiter|prefix|split|escape|backslash|csv|quote)\b", task, re.I):
        checks.append("Trace leading, trailing, escaped and repeated delimiters separately. Check the first split field before rejecting empty fields.")
    if re.search(r"\b(interval|intervals|range|ranges|span|spans|overlap|touching|clip|slot|band)\b", task, re.I):
        checks.append("Verify empty/reversed inputs (end<=start), touching vs overlapping merges, and clamping to bounds.")
    if re.search(r"\b(topological|dependenc\w*|alias\w*|graph|ready|prereq\w*)\b", task, re.I):
        checks.append("Resolve aliases before graph traversal, restrict to reachable nodes, and re-select the minimum ready node after each step.")
    if re.search(r"\b(wrap|modulo|negative|balance|credit|units?|scale|decode)\b", task, re.I):
        checks.append("Trace zero, negative, wraparound and unordered timestamps without mutating input arrays.")
    if re.search(r"\b(sort|rank|latest|earliest|order|tie|ties)\b", task, re.I):
        checks.append("Trace two distinct records with equal keys and verify tie order and input preservation.")
    if re.search(r"\.js\b|\.ts\b|__proto__|plain js", task, re.I):
        checks.append("Use Map or Object.create(null) instead of plain objects for arbitrary string keys such as __proto__.")
    if not checks:
        checks.append("Trace a minimal valid input and one adjacent invalid input through every changed function.")
    return " ".join(checks[:3])


def rejects_leading_separator(code):
    # Narrow check for a mandatory separator followed by unconditional empty-field rejection.
    guard = r"""if\s*\(\s*(\w+)\.charCodeAt\(0\)\s*!==?\s*(47|44|58)\s*\)\s*return [^;\n]{1,40};"""
    for match in re.finditer(guard, code):
        name, sep = match.groups()
        tail = code[match.end():match.end()+600]
        split = re.match(r"""\s*(?:var|let|const)\s+(\w+)\s*=\s*(?:\w+\s*===?\s*['"][^'"]{1,12}['"]\s*\?\s*\[\]\s*:\s*)?"""
                         + re.escape(name) + r"""\.split\(['"]""" + chr(int(sep)) + r"""['"]\);""", tail)
        if split:
            fields = re.escape(split[1])
            loop = (r"\s*for\((?:var|let) (\w+)=0;\1<" + fields + r"\.length;\1\+\+\)\{if\("
                    + fields + r"""\[\1\]===?["']["']\)return\b""")
            if re.match(loop, tail[split.end():]):
                return True
    return False


def review_final_edit(prompt, args):
    """Ask for repair before accepting an explicitly unfinished code block."""
    if (not args["path"].lower().endswith((".js", ".ts", ".java", ".cpp", ".cs"))
            or re.search(r"\b(stub|placeholder|scaffold|todo)\b", prompt, re.I)):
        return
    if (args["path"].lower().endswith((".js", ".ts")) and rejects_leading_separator(args["new"])
            and not rejects_leading_separator(args["old"])):
        raise ValueError("Required delimiter creates an empty first field which the loop rejects. Trace a valid nonempty example and correct the split.")
    empty = r"\{\s*/\*[^*]{0,100}\b(?:placeholder|todo|not implemented)\b[^*]{0,100}\*/\s*\}"
    if re.search(empty, args["new"], re.I) and not re.search(empty, args["old"], re.I):
        raise ValueError("Unfinished code block. Implement the missing behavior and check the edge cases.")


def check_query(prompt, args, sources):
    """Compile a full SQLite SELECT against simple in-memory table declarations only."""
    path = args["path"]
    if (not path.lower().endswith(".sql") or path not in sources
            or sources[path].strip() != args["old"].strip()
            or not re.search(r"\bsqlite\b", prompt, re.I)
            or not re.match(r"\s*(?:select|with)\b", args["new"], re.I)
            or len(args["new"]) > 20000):
        return
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        db.set_progress_handler(lambda: 1, 50000)
        for name, text in sources.items():
            if name == path or not name.lower().endswith(".sql"):
                continue
            for statement in text.split(";"):
                if re.fullmatch(r"\s*CREATE\s+TABLE\s+[a-z_]\w*\s*\([\w\s,]+\)\s*", statement, re.I):
                    try:
                        db.execute(statement)
                    except sqlite3.Error:
                        return
        db.execute("PRAGMA query_only=ON")
        db.set_authorizer(lambda op,*_: sqlite3.SQLITE_OK if op in
                          (sqlite3.SQLITE_SELECT,sqlite3.SQLITE_READ,sqlite3.SQLITE_FUNCTION,
                           sqlite3.SQLITE_RECURSIVE) else sqlite3.SQLITE_DENY)
        try:
            db.execute("EXPLAIN " + args["new"])
        except sqlite3.Error as error:
            # Other files may define views, parameters or functions not present here.
            if str(error).startswith(("no such column:", "ambiguous column name:", "incomplete input")) or "syntax error" in str(error):
                raise ValueError(f"SQLite compilation failed for {path}: {str(error)[:150]}") from None


def query_only_edit(prompt, args, sources):
    """Strip an accidental DDL wrapper only for explicit SELECT-only whole-file edits."""
    path = args["path"]
    if (not path.lower().endswith(".sql") or path not in sources or path not in prompt
            or sources[path].strip() != args["old"].strip()
            or not re.search(r"\b(?:one|single)\s+(?:sqlite\s+)?selects?\b", prompt, re.I)
            or re.search(r"\b(?:create|alter|drop|view|ddl)\b", prompt, re.I)):
        return args
    match = re.fullmatch(r"\s*create\s+view\s+[a-z_]\w*\s+as\s+"
                         r"((?:select|with)\b[^;]*;?\s*)", args["new"], re.I)
    return dict(args, new=match[1]) if match else args


def initial(prompt, mode):
    if len(prompt) > 1800 or re.search(
        r"\b(architecture|redesign|migration|concurrency|deadlock|race condition|multi[- ]file|"
        r"root cause|security audit|distributed|cross[- ]module|refactor)\b", prompt, re.I
    ):
        return KIMI, "high"
    if mode == "code" or len(prompt) > 320 or re.search(r"\b(debug|review|analyze|implement)\b", prompt, re.I):
        return MINI, "medium"
    return MINI, "low"


class AdaptiveModel(ConnectedModel):
    def __init__(self, selected, connection, prompt, mode):
        if (connection.endpoint != PRESETS["nvidia"].url
                or connection.protocol != "chat"):
            raise ValueError("Auto requires MiniMax Flash or Kimi Pro on NVIDIA NIM.")
        model, self.effort = initial(prompt, mode)
        super().__init__(model, connection)
        self.unavailable = None
        self.previous = None
        self.cooled_down = False
        self.failed = set()
        self.pool = tuple(dict.fromkeys((selected, MINI, KIMI) + tuple(
            m for m in RESERVES if m in connection.routes.catalog
        )))

    def ready(self):
        state = self.connection.routes
        with state.lock:
            now = time.monotonic()
            return [m for m in self.pool if m not in self.failed and state.until.get(m, 0) <= now]

    def prepare(self):
        choices = self.ready()
        if choices and self.model not in choices:
            self.model, self.effort = choices[0], "medium"

    def blocked_for(self):
        state = self.connection.routes
        with state.lock:
            return max(0, state.blocked - time.monotonic())

    def throttle(self, seconds):
        state = self.connection.routes
        with state.lock:
            state.blocked = max(state.blocked, time.monotonic() + seconds)

    def repair(self):
        if KIMI in self.ready():
            self.model = KIMI
        self.effort = "high"

    def compact_task(self, prompt, sources):
        """A short, fully named edit can be cheap even across several files."""
        if (len(prompt) > 320 or sum(len(v) for v in sources.values()) > 1536
                or re.search(r"\b(security|auth|architecture|migration|concurrency|deadlock|distributed|"
                             r"race condition|root cause|redesign|review|analysis|algorithm|optimize)\b", prompt, re.I)):
            return
        if self.model == KIMI and re.search(r"\bmulti[- ]file\b", prompt, re.I):
            self.model, self.effort = MINI, "medium"
        if (self.model == MINI and len(sources) <= 4 and sum(len(v) for v in sources.values()) <= 1024
                and all(name in prompt for name in sources)):
            self.effort = "low"

    def fallback(self, error):
        if not (isinstance(error, ProviderTimeout) or
                re.search(r"HTTP (?:404|408|500|502|503|504)\.$|invalid completion\.$|^Could not reach "
                          r"|model\b.*(?:not found|unavailable|does not exist|not available)"
                          r"|(?:no such|unknown) model\b", str(error), re.I)):
            return False
        self.unavailable = self.model
        self.failed.add(self.model)
        state = self.connection.routes
        with state.lock:
            state.until[self.model] = time.monotonic() + 90
        remaining = self.ready()
        if not remaining:
            return False
        self.model = remaining[0]
        self.effort = "medium"
        return True

    def parse_payload(self, payload):
        result = super().parse_payload(payload)
        if not result.get("tool_calls") and not (isinstance(result.get("content"), str)
                                                 and result["content"].strip()):
            if payload["choices"][0].get("finish_reason") == "content_filter" or result.get("refusal"):
                raise ProviderError("Provider declined this completion.")
            raise ProviderError("Provider returned an invalid completion.")
        if result.get("wire"):
            result["wire"]["source_model"] = self.model
        return result

    def make_request(self, messages, tools):
        request = super().make_request(messages, tools)
        body = json.loads(request.data)
        for source, turn in zip(messages, body["messages"]):
            wire = source.get("wire")
            if not isinstance(wire, dict) or wire.get("source_model") != self.model:
                turn.pop("reasoning_content", None)
        if self.model == MINI:
            body["chat_template_kwargs"] = {"reasoning_effort": self.effort}
        elif self.model == KIMI:
            body["reasoning_effort"] = self.effort
        request.data = json.dumps(body).encode()
        return request


class NvidiaFailoverModel(AdaptiveModel):
    """NVIDIA NIM adapter with a small same-account fallback pool."""

    def __init__(self, selected, prompt, mode, *, automatic=False):
        key = os.environ.get("NVIDIA_API_KEY")
        if not key:
            raise ProviderError("Set NVIDIA_API_KEY in the environment before selecting NVIDIA.")
        connection = Connection(
            "environment-nvidia", "NVIDIA NIM", "chat", PRESETS["nvidia"].url, "bearer", key,
        )
        super().__init__(MINI, connection, prompt, mode)
        configured = tuple(
            item.strip() for item in os.environ.get("PAVILION_NIM_FALLBACK_MODELS", "").split(",")
            if item.strip()
        )
        self.pool = tuple(dict.fromkeys((selected, MINI, KIMI, *configured)))
        if not automatic:
            self.model = selected
            self.effort = "medium"
