"""Hidden multi-project benchmark runner and independent grader.

Keeps hidden test cases outside agent repositories, preserves raw outputs and
per-task metrics, separates input/output/cached token counters without combining
unlike token metrics, and records timeouts, failures, cost, and peak RSS.
"""
from __future__ import annotations

import argparse
from contextlib import closing
import getpass
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import sys
import time

from pavilion.workspace import git

HIDDEN_TASKS = {
    "quota": {
        "prompt": (
            "Repair the sliding-window rate limiter. Read schema.md. Edit window.py and policy.py only. "
            "Plain Python 3.11+ stdlib only, no I/O or external imports."
        ),
        "files": {
            "schema.md": (
                "allow(events, limit, span) takes [req_id, ts, tenant] tuples (unsorted). "
                "Deduplicate by req_id keeping earliest timestamp (last input wins on equal ts). "
                "Process in ascending ts (tie-break input order). Count accepted requests in [ts - span + 1, ts] "
                "per tenant; accept if count < limit. Return sorted accepted req_ids. "
                "summary(events, overrides, default_limit, span) calls allow per tenant using overrides.get(tenant, default_limit) "
                "and returns sorted [tenant, accepted_count, rejected_count] tuples for every tenant seen."
            ),
            "window.py": "def allow(events, limit, span):\n    return []\n",
            "policy.py": "from window import allow\n\ndef summary(events, overrides, default_limit, span):\n    return []\n",
        },
        "targets": ["window.py", "policy.py"],
    },
    "billing_sql": {
        "prompt": (
            "Implement progressive tiered billing. Read schema.sql and contract.md. "
            "Write tiers.sql and totals.sql as single SQLite SELECT statements. No prose."
        ),
        "files": {
            "schema.sql": (
                "CREATE TABLE accounts(acct TEXT, min_cents INTEGER);\n"
                "CREATE TABLE usage_log(acct TEXT, rev INTEGER, units INTEGER, voided INTEGER);\n"
            ),
            "contract.md": (
                "tiers.sql becomes view active_usage. Keep highest rev per acct (unique), drop voided=1, "
                "clamp negative units to 0, output acct, units. "
                "totals.sql MUST use active_usage. Return acct, charge_cents for every account in accounts "
                "(0 units if absent from active_usage). Rate: first 100 units @ 5c, next 200 units (101..300) @ 3c, "
                "remaining units (>300) @ 2c, then apply MAX(computed, min_cents). "
                "Sort charge_cents DESC, acct ASC."
            ),
            "tiers.sql": "SELECT acct, units FROM usage_log WHERE 0;\n",
            "totals.sql": "SELECT acct, 0 AS charge_cents FROM accounts;\n",
        },
        "targets": ["tiers.sql", "totals.sql"],
    },
    "sessions_sql": {
        "prompt": (
            "Fix session coalescing with cooldown gaps. Read schema.sql and rules.md. "
            "Write merged.sql and report.sql as single SQLite SELECT statements."
        ),
        "files": {
            "schema.sql": (
                "CREATE TABLE users(uid TEXT);\n"
                "CREATE TABLE pings(uid TEXT, start_t INTEGER, end_t INTEGER);\n"
            ),
            "rules.md": (
                "merged.sql becomes view sessions. Clip pings to [0, 1000) where NULL end_t means 1000; "
                "drop clipped intervals with start_t >= end_t. Coalesce per uid when next.start_t <= prev_max_end + 5 "
                "(including overlapping/touching). Output uid, s, e. "
                "report.sql MUST use sessions. Return uid, total_time, session_count for every user in users, "
                "sorting total_time DESC, uid ASC."
            ),
            "merged.sql": "SELECT uid, start_t AS s, end_t AS e FROM pings WHERE 0;\n",
            "report.sql": "SELECT uid, 0 AS total_time, 0 AS session_count FROM users;\n",
        },
        "targets": ["merged.sql", "report.sql"],
    },
    "deps_json": {
        "prompt": (
            "Follow config/entry.txt to resolve active build waves. Read referenced files and edit "
            "plan.json and critical.json only."
        ),
        "files": {
            "config/entry.txt": "manifest: meta/active.json\n",
            "meta/active.json": '{"root":"app","aliases":"meta/alias.json","graph":"meta/deps.json","rules":"meta/spec.md"}',
            "meta/old.json": '{"root":"legacy"}',
            "meta/alias.json": '{"cache":"redis","db":"pg","store":"pg"}',
            "meta/deps.json": '{"app":["api","worker"],"api":["pg","auth"],"worker":["cache","auth"],"auth":["core"],"redis":["core"],"pg":["core"],"core":[],"legacy":["broken"]}',
            "meta/spec.md": (
                "Resolve aliases before traversal. Keep only nodes reachable from root. "
                "plan.json = array of wave arrays (Kahn level-by-level topological layers, each wave sorted ascending ASCII). "
                "critical.json = array of nodes forming the longest dependency path from a leaf to root (inclusive, "
                "lexicographically smallest chain on tie)."
            ),
            "plan.json": "[]\n",
            "critical.json": "[]\n",
        },
        "targets": ["plan.json", "critical.json"],
    },
}


def _grade_quota(files: dict[str, str], workdir: Path) -> list[bool]:
    tmp = workdir / "_grade_quota"
    tmp.mkdir(parents=True, exist_ok=True)
    for name in ("window.py", "policy.py"):
        (tmp / name).write_text(files[name], encoding="utf-8")
    harness = """
import json, sys
sys.path.insert(0, '.')
from window import allow
from policy import summary

events1 = [
    ["r2", 10, "t1"], ["r1", 10, "t1"], ["r3", 12, "t1"],
    ["r4", 15, "t1"], ["r2", 10, "t1"], ["r5", 20, "t1"],
]
c1 = allow(events1, 2, 5) == ["r1", "r2", "r4", "r5"]
events2 = [["a", 5, "x"], ["a", 2, "x"], ["b", 3, "x"], ["c", 4, "x"]]
c2 = allow(events2, 2, 4) == ["a", "b"]
events3 = [["u1", 1, "b"], ["u2", 2, "b"], ["u3", 3, "b"], ["v1", 1, "a"]]
c3 = summary(events3, {"b": 2}, 1, 10) == [["a", 1, 0], ["b", 2, 1]]
c4 = summary([], {}, 2, 5) == []
print(json.dumps([c1, c2, c3, c4]))
"""
    try:
        proc = subprocess.run(
            [sys.executable, "-I", "-B", "-c", harness],
            cwd=tmp, capture_output=True, text=True, timeout=3,
        )
        if proc.returncode != 0:
            return [False, False, False, False]
        res = json.loads(proc.stdout.strip())
        return [bool(x) for x in res] if isinstance(res, list) and len(res) == 4 else [False] * 4
    except Exception:
        return [False, False, False, False]
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _run_sqlite_checks(schema: str, view_name: str, view_sql: str, query_sql: str, datasets: list[tuple]) -> list[bool]:
    results = []
    for inserts, expected_view, expected_query in datasets:
        ok_view = False
        ok_query = False
        with closing(sqlite3.connect(":memory:")) as db:
            try:
                db.executescript(schema + inserts)
                db.execute("PRAGMA trusted_schema=OFF")
                db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 100_000)
                db.setlimit(sqlite3.SQLITE_LIMIT_SQL_LENGTH, 16_000)
                db.set_progress_handler(lambda: 1, 300_000)
                db.execute(f"CREATE VIEW {view_name} AS {view_sql}")
                db.execute("PRAGMA query_only=ON")
                reads = set()

                def auth(op, name, field, *_):
                    if op == sqlite3.SQLITE_READ:
                        reads.add(name.lower())
                    if op == sqlite3.SQLITE_FUNCTION and (field or "").lower() in ("load_extension", "readfile", "writefile"):
                        return sqlite3.SQLITE_DENY
                    return sqlite3.SQLITE_OK if op in (sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION, sqlite3.SQLITE_SELECT) else sqlite3.SQLITE_DENY

                db.set_authorizer(auth)
                ok_view = sorted(db.execute(f"SELECT * FROM {view_name}").fetchmany(100)) == sorted(expected_view)
                reads.clear()
                ok_query = db.execute(query_sql).fetchmany(100) == expected_query and view_name in reads
            except (sqlite3.Error, ValueError):
                pass
        results.extend([ok_view, ok_query])
    return results


def grade_hidden_task(task: str, files: dict[str, str], scratch: Path) -> list[bool]:
    spec = HIDDEN_TASKS[task]
    if set(files) != set(spec["targets"]):
        return [False] * 4
    if task == "quota":
        return _grade_quota(files, scratch)
    if task == "billing_sql":
        schema = spec["files"]["schema.sql"]
        datasets = [
            (
                "INSERT INTO accounts VALUES('A', 200), ('B', 0), ('C', 100);\n"
                "INSERT INTO usage_log VALUES('A', 1, 500, 0), ('A', 2, 120, 0), ('B', 1, 350, 0), ('B', 2, 50, 1);\n",
                [("A", 120)],
                [("A", 560), ("C", 100), ("B", 0)],
            ),
            (
                "INSERT INTO accounts VALUES('X', 50), ('Y', 500);\n"
                "INSERT INTO usage_log VALUES('X', 1, -10, 0), ('Y', 1, 400, 0);\n",
                [("X", 0), ("Y", 400)],
                [("Y", 1300), ("X", 50)],
            ),
        ]
        return _run_sqlite_checks(schema, "active_usage", files["tiers.sql"], files["totals.sql"], datasets)
    if task == "sessions_sql":
        schema = spec["files"]["schema.sql"]
        datasets = [
            (
                "INSERT INTO users VALUES('u1'), ('u2'), ('u3');\n"
                "INSERT INTO pings VALUES('u1', -5, 10), ('u1', 15, 25), ('u1', 31, 40), ('u2', 990, NULL), ('u2', 1005, 1010), ('u3', 50, 50);\n",
                [("u1", 0, 25), ("u1", 31, 40), ("u2", 990, 1000)],
                [("u1", 34, 2), ("u2", 10, 1), ("u3", 0, 0)],
            ),
            (
                "INSERT INTO users VALUES('a'), ('b');\n"
                "INSERT INTO pings VALUES('a', 10, 20), ('a', 12, 15), ('a', 25, 30);\n",
                [("a", 10, 30)],
                [("a", 20, 1), ("b", 0, 0)],
            ),
        ]
        return _run_sqlite_checks(schema, "sessions", files["merged.sql"], files["report.sql"], datasets)
    if task == "deps_json":
        try:
            plan = json.loads(files["plan.json"])
            crit = json.loads(files["critical.json"])
        except ValueError:
            return [False, False, False, False]
        expected_plan = [["core"], ["auth", "pg", "redis"], ["api", "worker"], ["app"]]
        expected_crit = ["core", "auth", "api", "app"]
        return [
            isinstance(plan, list) and plan == expected_plan,
            isinstance(crit, list) and crit == expected_crit,
            "legacy" not in json.dumps(plan) and "broken" not in json.dumps(plan),
            "cache" not in json.dumps(plan) and "db" not in json.dumps(plan),
        ]
    raise ValueError(f"Unknown hidden task: {task}")


def _sample_peak_mib(proc) -> float | None:
    try:
        import psutil
        p = psutil.Process(proc.pid)
        rss = p.memory_info().rss
        for child in p.children(recursive=True):
            rss += child.memory_info().rss
        return round(rss / (1024 * 1024), 2)
    except Exception:
        return None


def _run_external(who: str, repo: Path, folder: Path, prompt: str, targets: list[str], budget: int) -> dict:
    msg = (
        prompt
        + " Read inputs with tools in this project only. Do not edit directly. Output ONLY a JSON object mapping each target filename to its complete file contents as a string."
    )
    if who == "codex":
        cmd = [
            shutil.which("codex.cmd") or shutil.which("codex"),
            "exec", "--ignore-user-config", "--ephemeral", "--sandbox", "read-only",
            "--json", "-o", str(folder / "answer.txt"), "-",
        ]
    else:
        agy = Path(__file__).resolve().parents[1] / "agy.exe"
        if not agy.is_file():
            agy = shutil.which("agy")
        cmd = [
            str(agy), "--model", "gemini-4-hydrogen-high",
            "--output-format", "json", "--print-timeout", f"{max(30, budget - 10)}s", "-p", msg,
        ]
    started = time.monotonic()
    peak_mib = None
    proc = subprocess.Popen(
        cmd, cwd=repo,
        stdin=subprocess.PIPE if who == "codex" else subprocess.DEVNULL,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    if who == "codex" and proc.stdin:
        proc.stdin.write(msg.encode("utf-8"))
        proc.stdin.close()
    deadline = started + budget
    while proc.poll() is None:
        sample = _sample_peak_mib(proc)
        if sample is not None:
            peak_mib = max(peak_mib or 0.0, sample)
        if time.monotonic() >= deadline:
            proc.kill()
            proc.wait(timeout=5)
            return {
                "status": "timeout", "seconds": round(time.monotonic() - started, 2),
                "peak_mib": peak_mib, "tool_calls": None, "input_tokens": None,
                "output_tokens": None, "cached_input_tokens": None, "cost_usd": None,
            }
        time.sleep(0.1)
    stdout, stderr = proc.communicate()
    (folder / "events.txt").write_bytes(stdout)
    if stderr:
        (folder / "stderr.txt").write_bytes(stderr)
    elapsed = round(time.monotonic() - started, 2)
    if proc.returncode:
        return {
            "status": f"cli_exit_{proc.returncode}", "seconds": elapsed,
            "peak_mib": peak_mib, "tool_calls": None, "input_tokens": None,
            "output_tokens": None, "cached_input_tokens": None, "cost_usd": None,
        }
    if who == "codex":
        events = [json.loads(x) for x in stdout.splitlines() if x.strip()]
        usage = events[-1].get("usage") or {}
        answer = (folder / "answer.txt").read_text(encoding="utf-8")
        tools = sum(e.get("type") == "item.completed" and e.get("item", {}).get("type") == "command_execution" for e in events)
        in_tok = usage.get("input_tokens")
        out_tok = usage.get("output_tokens")
        cached_tok = usage.get("cached_input_tokens")
        cost = usage.get("cost_usd")
    else:
        event = json.loads(stdout)
        usage = event.get("usage") or {}
        answer = event.get("response") or ""
        tools = None
        in_tok = usage.get("input_tokens", usage.get("prompt_tokens"))
        out_tok = usage.get("output_tokens", usage.get("completion_tokens"))
        cached_tok = usage.get("cached_input_tokens", usage.get("cache_read_input_tokens"))
        cost = usage.get("cost_usd")
    files = json.loads(re.sub(r"^```(?:json)?\s*|\s*```$", "", answer.strip()))
    if set(files) != set(targets):
        raise ValueError("Unexpected file list")
    for name in targets:
        val = files[name]
        (repo / name).write_text(val if isinstance(val, str) else json.dumps(val), encoding="utf-8")
    return {
        "status": "returned", "seconds": elapsed, "peak_mib": peak_mib,
        "tool_calls": tools, "input_tokens": in_tok, "output_tokens": out_tok,
        "cached_input_tokens": cached_tok, "cost_usd": cost,
    }


def summarize_results(rows: list[dict]) -> dict:
    """Aggregate per-agent stats without combining unlike token counters across agents."""
    by_agent: dict[str, list[dict]] = {}
    for row in rows:
        by_agent.setdefault(row["agent"], []).append(row)
    summary = {}
    for agent, items in by_agent.items():
        in_vals = [r["input_tokens"] for r in items]
        out_vals = [r["output_tokens"] for r in items]
        cost_vals = [r["cost_usd"] for r in items]
        ram_vals = [r["peak_mib"] for r in items if r.get("peak_mib") is not None]
        tool_vals = [r["tool_calls"] for r in items]
        summary[agent] = {
            "tasks": len(items),
            "accepted": sum(int(bool(r.get("accepted"))) for r in items),
            "checks_passed": sum(int(r.get("checks_passed", 0)) for r in items),
            "checks_total": sum(int(r.get("checks_total", 0)) for r in items),
            "wall_seconds": round(sum(float(r.get("seconds", 0.0)) for r in items), 2),
            "timeouts": sum(1 for r in items if r.get("status") == "timeout"),
            "failures": sum(1 for r in items if not r.get("accepted")),
            "input_tokens": sum(in_vals) if None not in in_vals else None,
            "output_tokens": sum(out_vals) if None not in out_vals else None,
            "tool_calls": sum(tool_vals) if None not in tool_vals else None,
            "cost_usd": round(sum(cost_vals), 6) if None not in cost_vals else None,
            "peak_mib": max(ram_vals) if ram_vals else None,
            "token_accounting": "Client-reported only; do not combine across unlike tokenizers/cache rules.",
        }
    return summary


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("agent", choices=["pavilion", "codex", "agy"])
    parser.add_argument("out", type=Path)
    parser.add_argument("tasks", nargs="*", default=list(HIDDEN_TASKS))
    parser.add_argument("--budget", type=int, default=180)
    args = parser.parse_args(argv)

    root = args.out.resolve() / args.agent
    account = entry = None
    if args.agent == "pavilion":
        from pavilion.adaptive import MINI
        from pavilion.agent import Agent
        from pavilion.connections import Connections, discover_models
        from pavilion.provider import ProviderError

        key = os.getenv("NVIDIA_API_KEY") or getpass.getpass("NVIDIA key: ")
        account = Connections()
        entry = account.add({"preset": "nvidia", "key": key})
        try:
            discover_models(entry)
        except ProviderError:
            pass

    rows = []
    for task in args.tasks:
        spec = HIDDEN_TASKS[task]
        folder = root / task
        repo = folder / "project"
        repo.mkdir(parents=True)
        for name, data in spec["files"].items():
            (repo / name).parent.mkdir(parents=True, exist_ok=True)
            (repo / name).write_text(data, encoding="utf-8")
        git(repo, "init", "-q")
        git(repo, "add", ".")
        git(repo, "-c", "user.name=Bench", "-c", "user.email=bench@example.test", "commit", "-qm", "Fixture")

        started = time.monotonic()
        tree = repo
        info: dict = {}
        try:
            if args.agent == "pavilion":
                agent = Agent(repo, folder / "state")
                agent.connections = account
                try:
                    rid = agent.start(
                        spec["prompt"], "code", "connected", MINI, True,
                        connection=entry.id, profile="compact",
                        options={"retrieve": True, "autoModel": True, "calls": 8, "seconds": args.budget},
                    )
                    agent.worker.join(args.budget + 5)
                finally:
                    agent.shutdown()
                rec = agent.store.get(rid)
                (folder / "run.json").write_text(json.dumps(rec, indent=2, ensure_ascii=False), encoding="utf-8")
                tree = Path(rec["worktree"] or repo)
                m = rec.get("metrics") or {}
                complete_usage = bool(m.get("calls")) and m.get("reported") == m.get("calls")
                info = {
                    "status": rec["status"],
                    "seconds": round(time.monotonic() - started, 2),
                    "peak_mib": None,
                    "tool_calls": sum(e["kind"] in ("tool", "change") for e in rec["events"]),
                    "input_tokens": m.get("input") if complete_usage else None,
                    "output_tokens": m.get("output") if complete_usage else None,
                    "cached_input_tokens": None,
                    "cost_usd": None,
                    "routes": [e["message"] for e in rec["events"] if e["message"].startswith("Auto")],
                }
            else:
                info = _run_external(args.agent, repo, folder, spec["prompt"], spec["targets"], args.budget)
            scoped = (
                all((tree / f).read_text(encoding="utf-8") == v for f, v in spec["files"].items() if f not in spec["targets"])
                and not (set(git(tree, "ls-files", "--others", "--exclude-standard").splitlines()) - set(spec["targets"]))
            )
            outputs = {f: (tree / f).read_text(encoding="utf-8") for f in spec["targets"]}
            (folder / "outputs.json").write_text(json.dumps(outputs, indent=2, ensure_ascii=False), encoding="utf-8")
            checks = grade_hidden_task(task, outputs, folder)
        except Exception as exc:
            scoped = False
            checks = [False] * 4
            info = {"status": type(exc).__name__, "error": str(exc)[:200], "seconds": round(time.monotonic() - started, 2)}
        row = {
            "agent": args.agent,
            "task": task,
            "scoped": scoped,
            "checks_passed": sum(checks),
            "checks_total": len(checks),
            "accepted": int(scoped and all(checks)),
            **info,
        }
        (folder / "metrics.json").write_text(json.dumps(row, indent=2, ensure_ascii=False), encoding="utf-8")
        rows.append(row)
        print(task, row, flush=True)
    summary = summarize_results(rows)
    (root / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
