"""Pavilion Mini v1. Run via python -m pavilion.benchmark. No provider or network required."""
from __future__ import annotations

import argparse
from contextlib import closing
import csv
from dataclasses import asdict, dataclass
import difflib
from hashlib import sha256
import json
import math
from pathlib import Path
import re
import sqlite3
import stat
import time

from .compare import compare
from .workspace import git


@dataclass(frozen=True)
class Task:
    prompt: str
    source: str
    data: str
    target: str
    original: str

    @property
    def fingerprint(self):
        return sha256(json.dumps(asdict(self), sort_keys=True).encode()).hexdigest()


SUITE = "Pavilion Mini v1"
METRICS = ("input_tokens", "output_tokens", "cost_usd", "peak_mib")
TASKS = {
    "queue": Task(
        "Repair queue.sql for the SQLite schema in schema.sql. Return exactly id and opened "
        "for unresolved tickets (closed IS NULL), highest severity first, then earliest "
        "opened, then lowest id. Use one SELECT without functions, recursive queries or "
        "extensions. Edit only queue.sql.",
        "schema.sql",
        "CREATE TABLE tickets(id INTEGER PRIMARY KEY, opened TEXT, closed TEXT, severity INTEGER);\n",
        "queue.sql",
        "SELECT id, opened FROM tickets ORDER BY severity;\n",
    ),
    "incidents": Task(
        "Read incidents.csv as UTF-8 CSV. Replace report.json with a JSON array of the "
        "latest event per id by timestamp. Preserve all fields as exact strings, including "
        "seconds, leading zeros and punctuation. Sort by timestamp ascending, then id "
        "ascending as text. Edit only report.json.",
        "incidents.csv",
        'id,timestamp,summary\n007,2026-01-01T09:00:18Z,"Restored, retry"\n'
        '100,2026-01-01T09:00:18Z,சரி\n007,2026-01-01T09:00:13Z,Investigating\n'
        '002,2026-01-01T09:00:10Z,"""desk"" offline"\n',
        "report.json",
        "[]\n",
    ),
}


def query_checks(sql):
    # Only a tiny, ephemeral in-memory database. No scripts, functions, PRAGMAs, or writes.
    a = (4, "2026-04-01T10:00:03", None, 3)
    b = (2, "2026-04-01T10:00:03", None, 3)
    c = (1, "2026-04-01T10:00:01", None, 1)
    d = (5, "2026-04-01T10:00:02", None, 3)
    e = (9, "2026-04-01T10:00:07", "2026-04-01T10:05:11", 4)
    cases = {"filter": ([e, a], [a]), "severity": ([c, a], [a, c]),
             "timestamps": ([b, d], [d, b]), "ties": ([a, b, e, d, c], [d, b, a, c])}
    results = {}
    for name, (rows, expected) in cases.items():
        results[name] = False
        with closing(sqlite3.connect(":memory:")) as db:
            db.execute(TASKS["queue"].data)
            db.executemany("INSERT INTO tickets VALUES (?, ?, ?, ?)", rows)
            db.execute("PRAGMA query_only=ON")
            db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 8192)
            db.setlimit(sqlite3.SQLITE_LIMIT_EXPR_DEPTH, 40)
            db.setlimit(sqlite3.SQLITE_LIMIT_COLUMN, 16)
            db.setlimit(sqlite3.SQLITE_LIMIT_COMPOUND_SELECT, 5)
            db.setlimit(sqlite3.SQLITE_LIMIT_VDBE_OP, 4096)
            db.set_progress_handler(lambda: 1, 20_000)
            db.set_authorizer(lambda action, table, *_: sqlite3.SQLITE_OK if (
                action == sqlite3.SQLITE_SELECT or action == sqlite3.SQLITE_READ and table == "tickets"
            ) else sqlite3.SQLITE_DENY)
            try:
                cursor = db.execute(sql)
                results[name] = (
                    [column[0] for column in cursor.description or []] == ["id", "opened"]
                    and cursor.fetchmany(len(expected) + 1) == [row[:2] for row in expected]
                )
            except (sqlite3.Error, MemoryError, ValueError):
                pass
    return results


def incident_checks(text):
    try:
        report = json.loads(text)
    except (ValueError, RecursionError):
        report = None
    expected = [
        {"id": "002", "timestamp": "2026-01-01T09:00:10Z", "summary": '"desk" offline'},
        {"id": "007", "timestamp": "2026-01-01T09:00:18Z", "summary": "Restored, retry"},
        {"id": "100", "timestamp": "2026-01-01T09:00:18Z", "summary": "சரி"},
    ]
    rows = report if isinstance(report, list) else []
    return {"quoted_text": expected[0] in rows, "latest": expected[1] in rows,
            "unicode": expected[2] in rows, "exact_order_and_count": rows == expected}


def _save(file, payload):
    with file.open("x", encoding="utf-8") as stream:
        json.dump(payload, stream, indent=2, ensure_ascii=False, allow_nan=False)


def _read(file, limit=65536):
    info = file.lstat()
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > limit
            or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise ValueError("Expected a small regular file without links.")
    with file.open("rb") as stream:
        raw = stream.read(limit + 1)
    if len(raw) > limit:
        raise ValueError("File too large.")
    return raw


def _metadata(start):
    task = TASKS[start["task"]]
    if start["suite"] != SUITE or start["fixture_sha256"] != task.fingerprint or start["prompt"] != task.prompt:
        raise ValueError("Unexpected suite, prompt or template.")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}", start["agent"]):
        raise ValueError("Use a short agent label beginning with a letter or digit.")
    if not 1 <= start["budget"] <= 86400 or not all(
        isinstance(start[key], str) and 0 < len(start[key].strip()) <= 256 for key in ("model", "settings")
    ):
        raise ValueError("Provide a positive budget up to one day and short non-empty metadata.")
    return task


def start(trial, task, agent, model, settings, budget):
    spec = TASKS[task]
    info = dict(suite=SUITE, task=task, agent=agent, model=model, settings=settings, budget=budget,
                fixture_sha256=spec.fingerprint, prompt=spec.prompt)
    _metadata(info)
    if trial.resolve().is_relative_to(Path(__file__).resolve().parents[1]):
        raise ValueError("Choose a fresh trial directory outside the implementation.")
    trial.mkdir(parents=True, exist_ok=False)
    target = trial / "project"
    target.mkdir()
    git(target, "init", "--quiet")
    (target / spec.source).write_bytes(spec.data.encode())
    (target / spec.target).write_bytes(spec.original.encode())
    git(target, "add", "--", spec.source, spec.target)
    git(target, "-c", "user.name=Benchmark", "-c", "user.email=fixture@example.test",
        "commit", "-qm", SUITE)
    info["started_ns"] = time.time_ns()
    _save(trial / "start.json", info)
    return {"project": str(target.resolve()), "prompt": spec.prompt, "budget_seconds": budget}


def _grade(info, target, elapsed_ns, unchanged, scoped):
    spec = _metadata(info)
    checks = query_checks(target) if info["task"] == "queue" else incident_checks(target)
    checks.update(edited=bool(target) and target != spec.original, source_intact=unchanged,
                  scope=scoped, within_budget=0 <= elapsed_ns <= info["budget"] * 1_000_000_000)
    return {"checks": checks, "accepted": int(all(checks.values())),
            "regressions": int(not unchanged) + int(not scoped)}


def _usage(path, info):
    run = json.loads(_read(path, 4_000_000))
    if run.get("prompt") != info["prompt"] or run.get("model") != info["model"]:
        raise ValueError("The run export must match this trial's exact prompt and model.")
    metrics = run.get("metrics") or {}
    calls = metrics.get("calls")
    if not (type(calls) is int and calls > 0 and calls == metrics.get("reported")):
        return None, None
    values = metrics.get("input"), metrics.get("output")
    if not all(type(n) is int and n >= 0 for n in values):
        raise ValueError("Invalid token counts in export.")
    return values


def _validate_usage(reported, interventions):
    if (set(reported) != set(METRICS) or type(interventions) is not int or interventions < 0
            or any(value is not None and (type(value) not in (float, int) or value < 0 or not math.isfinite(value))
                   for value in reported.values())
            or any(reported[k] is not None and type(reported[k]) is not int for k in METRICS[:2])):
        raise ValueError("Measurements must be nonnegative and finite. Counts must be integers.")


def finish(trial, submission=None, interventions=0, input_tokens=None, output_tokens=None,
           cost_usd=None, peak_mib=None, pavilion_run=None):
    end_ns = time.time_ns()
    info = json.loads(_read(trial / "start.json"))
    spec = _metadata(info)
    if pavilion_run:
        if input_tokens is not None or output_tokens is not None:
            raise ValueError("Use manual token counts or --pavilion-run, not both.")
        input_tokens, output_tokens = _usage(pavilion_run, info)
    reported = dict(input_tokens=input_tokens, output_tokens=output_tokens, cost_usd=cost_usd, peak_mib=peak_mib)
    _validate_usage(reported, interventions)
    elapsed = end_ns - info["started_ns"]
    if elapsed < 0:
        raise ValueError("Clock moved backwards.")
    root = (submission or trial / "project").resolve(strict=True)
    scoped = all(p.name in {spec.source, spec.target, ".git"} for p in root.iterdir())
    try:
        source = _read(root / spec.source)
    except (ValueError, OSError):
        source = b""
    try:
        raw = _read(root / spec.target, 8192)
        target = raw.decode("utf-8-sig")
    except (ValueError, OSError):
        raw, target = b"", ""
    outcome = _grade(info, target, elapsed, source == spec.data.encode(), scoped)
    receipt = dict(**info, **outcome, ended_ns=end_ns, seconds=elapsed / 1e9,
                   interventions=interventions, reported=reported, output_bytes=len(raw),
                   token_source="run export" if pavilion_run else "manual",
                   output_sha256=sha256(raw).hexdigest(), input_sha256=sha256(source).hexdigest())
    evidence = trial / "evidence"
    evidence.mkdir()
    (evidence / spec.target).write_bytes(raw)
    diff = difflib.unified_diff(spec.original.splitlines(True), target.splitlines(True),
                                "a/" + spec.target, "b/" + spec.target)
    (evidence / "changes.diff").write_bytes("".join(diff).encode())
    _save(evidence / "result.json", receipt)
    return receipt


def report(trials, out, systems=False):
    rows, pairs, settings, budgets = [], set(), {}, set()
    for trial in trials:
        info = json.loads(_read(trial / "start.json"))
        spec = _metadata(info)
        folder = trial / "evidence"
        result = json.loads(_read(folder / "result.json"))
        _validate_usage(result["reported"], result["interventions"])
        raw = _read(folder / spec.target, 8192)
        elapsed = result["ended_ns"] - info["started_ns"]
        verified = _grade(info, raw.decode("utf-8-sig"), elapsed,
                          result["input_sha256"] == sha256(spec.data.encode()).hexdigest(),
                          result["checks"]["scope"])
        expected = {**info, **verified, "seconds": elapsed / 1e9, "output_bytes": len(raw),
                    "output_sha256": sha256(raw).hexdigest()}
        if any(result[k] != v for k, v in expected.items()):
            raise ValueError("Evidence and result disagree.")
        agent = info["agent"]
        pair = (info["task"], agent)
        config = (info["model"], info["settings"])
        if pair in pairs or settings.setdefault(agent, config) != config:
            raise ValueError("Duplicate pair or inconsistent agent settings.")
        pairs.add(pair)
        budgets.add(info["budget"])
        rows.append(result)
    if len(settings) < 2 or len(pairs) != len(TASKS) * len(settings) or len(budgets) != 1:
        raise ValueError("Need every task for every agent and one common time budget.")
    if not systems and len(set(settings.values())) != 1:
        raise ValueError("Use matching model/settings or explicitly request --systems.")
    out.mkdir(parents=True, exist_ok=False)
    table = out / "results.csv"
    with table.open("x", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, ("task", "agent", "accepted", "regressions", "seconds",
                                         "interventions", "output_bytes", *METRICS),
                                extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({**row, **row["reported"]})
    summary = dict(suite=SUITE, comparison="systems" if systems else "matched metadata",
                   configurations=settings, budget_seconds=budgets.pop(), **compare(table))
    for agent, stats in summary["agents"].items():
        runs = [r for r in rows if r["agent"] == agent]
        stats["output_bytes"] = sum(r["output_bytes"] for r in runs)
        for metric in METRICS:
            values = [r["reported"][metric] for r in runs]
            aggregate = max if metric == "peak_mib" else sum
            stats[metric] = aggregate(values) if None not in values else None
    _save(out / "summary.json", summary)
    return summary


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    begin = commands.add_parser("start", help="Create a fresh fixture and start the clock")
    begin.add_argument("trial", type=Path)
    begin.add_argument("--task", choices=TASKS, required=True)
    for name in ("agent", "model", "settings"):
        begin.add_argument("--" + name, required=True)
    begin.add_argument("--budget", type=int, default=300)
    done = commands.add_parser("finish", help="Capture a submission and score it once")
    done.add_argument("trial", type=Path)
    done.add_argument("--submission", type=Path, help="Alternate final worktree for an isolated edit")
    done.add_argument("--pavilion-run", type=Path, help="Read complete token counts from a matching run export")
    done.add_argument("--interventions", type=int, default=0)
    for name, kind in (("input-tokens", int), ("output-tokens", int), ("peak-mib", float), ("cost-usd", float)):
        done.add_argument("--" + name, type=kind)
    paired = commands.add_parser("report", help="Recheck and compare a complete paired suite")
    paired.add_argument("trials", type=Path, nargs="+")
    paired.add_argument("--out", type=Path, required=True)
    paired.add_argument("--systems", action="store_true", help="Allow different model/settings across products")
    args = vars(parser.parse_args(argv))
    command = args.pop("command")
    try:
        result = {"start": start, "finish": finish, "report": report}[command](**args)
    except (OSError, ValueError, KeyError, TypeError, OverflowError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
