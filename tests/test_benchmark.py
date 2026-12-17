"""Grader calibration only. No model or vendor results are produced here."""
import json
from pathlib import Path
import tempfile
from unittest import TestCase
from unittest.mock import patch

from pavilion.benchmark import TASKS, finish, incident_checks, query_checks, report, start


SOLUTIONS = {
    "queue": "SELECT id, opened FROM tickets WHERE closed IS NULL ORDER BY severity DESC, opened, id;",
    "incidents": """[
        {"id":"002","timestamp":"2026-01-01T09:00:10Z","summary":"\\"desk\\" offline"},
        {"id":"007","timestamp":"2026-01-01T09:00:18Z","summary":"Restored, retry"},
        {"id":"100","timestamp":"2026-01-01T09:00:18Z","summary":"சரி"}
    ]""",
}


class BenchmarkTests(TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def test_grader_controls(self):
        self.assertTrue(all(query_checks(SOLUTIONS["queue"]).values()))
        self.assertTrue(all(incident_checks(SOLUTIONS["incidents"]).values()))
        self.assertFalse(all(query_checks(TASKS["queue"].original).values()))
        self.assertFalse(any(incident_checks(TASKS["incidents"].original).values()))
        self.assertFalse(incident_checks(SOLUTIONS["incidents"].replace(":18Z", ":00Z"))["latest"])
        for sql in ("garbage", "DELETE FROM tickets", "PRAGMA database_list",
                    "SELECT id, upper(opened) FROM tickets", SOLUTIONS["queue"] + " SELECT 1"):
            self.assertFalse(any(query_checks(sql).values()))

    def test_distinct_trials_and_verified_pairs(self):
        trials = []
        for name in TASKS:
            for label in ("solution", "untouched"):
                trial = self.root / f"{label}-{name}"
                trials.append(trial)
                start(trial, name, label, "fixture", "synthetic", 300)
                if label == "solution":
                    output = trial / "project" / TASKS[name].target
                    output.write_text(SOLUTIONS[name], encoding="utf-8")
                result = finish(trial, interventions=1, peak_mib=123, cost_usd=0.02)
                self.assertEqual(result["accepted"], int(label == "solution"))
                self.assertEqual(result["reported"]["peak_mib"], 123)
                self.assertIsNone(result["reported"]["input_tokens"])
        with self.assertRaises(FileExistsError):
            start(trials[0], "queue", "new", "fixture", "synthetic", 300)
        with self.assertRaises(ValueError):
            report(trials[:-1], self.root / "incomplete")
        with self.assertRaises(ValueError):
            report(trials + trials, self.root / "repeat")
        summary = report(trials, self.root / "results")
        self.assertEqual(summary["agents"]["solution"]["accepted"], 2)
        self.assertEqual(summary["agents"]["solution"]["cost_usd"], 0.04)
        self.assertEqual(summary["agents"]["solution"]["peak_mib"], 123)
        self.assertIsNone(summary["agents"]["solution"]["output_tokens"])
        self.assertEqual(summary["agents"]["untouched"]["accepted"], 0)
        (trials[0] / "evidence" / "queue.sql").write_bytes(b"SELECT 1;")
        with self.assertRaisesRegex(ValueError, "disagree"):
            report(trials, self.root / "changed")

    def test_deadline_scope_and_run_export(self):
        trial = self.root / "timed"
        with patch("pavilion.benchmark.time.time_ns", return_value=1):
            start(trial, "queue", "fixture", "fixture", "synthetic", 3)
        other = self.root / "worktree"
        other.mkdir()
        (other / "queue.sql").write_text(SOLUTIONS["queue"], encoding="utf-8")
        (other / "other.txt").write_bytes(b"")
        path = self.root / "run.json"
        run = {"prompt": TASKS["queue"].prompt, "model": "fixture",
               "metrics": {"calls": 2, "reported": 2, "input": 123, "output": 57}}
        path.write_text(json.dumps(run))
        with patch("pavilion.benchmark.time.time_ns", return_value=3_000_000_002):
            result = finish(trial, submission=other, pavilion_run=path)
        self.assertEqual(result["reported"]["input_tokens"], 123)
        self.assertFalse(result["accepted"])
        self.assertFalse(result["checks"]["within_budget"])
        self.assertEqual(result["regressions"], 2)
        self.assertEqual((trial / "project" / "queue.sql").read_text(), TASKS["queue"].original)

    def test_partial_usage_and_budget_validation(self):
        trial = self.root / "usage"
        start(trial, "incidents", "fixture", "fixture", "synthetic", 10)
        with self.assertRaises(ValueError):
            finish(trial, cost_usd=float("nan"))
        export = self.root / "run.json"
        run = {"prompt": "different task", "model": "fixture", "metrics":
               {"calls": 3, "reported": 2, "input": 1, "output": 1}}
        export.write_text(json.dumps(run))
        with self.assertRaisesRegex(ValueError, "match"):
            finish(trial, pavilion_run=export)
        run["prompt"] = TASKS["incidents"].prompt
        export.write_text(json.dumps(run))
        result = finish(trial, pavilion_run=export)
        self.assertIsNone(result["reported"]["input_tokens"])
        self.assertIsNone(result["reported"]["output_tokens"])
