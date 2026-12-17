import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

import hidden_bench


class HiddenBenchmarkTests(TestCase):
    def test_starter_fixtures_fail_and_reference_solutions_pass(self):
        with TemporaryDirectory() as tmp:
            scratch = Path(tmp)
            for name, spec in hidden_bench.HIDDEN_TASKS.items():
                starter = {k: spec["files"][k] for k in spec["targets"]}
                self.assertFalse(all(hidden_bench.grade_hidden_task(name, starter, scratch)), name)

            ref_quota = {
                "window.py": (
                    "def allow(events, limit, span):\n"
                    "    if limit <= 0 or span <= 0:\n        return []\n"
                    "    by_id = {}\n"
                    "    for idx, (rid, ts, tenant) in enumerate(events):\n"
                    "        prev = by_id.get(rid)\n"
                    "        if prev is None or ts < prev[1] or (ts == prev[1] and True):\n"
                    "            by_id[rid] = [rid, ts, tenant, idx]\n"
                    "    ordered = sorted(by_id.values(), key=lambda x: (x[1], x[3]))\n"
                    "    accepted = []\n"
                    "    per = {}\n"
                    "    for rid, ts, tenant, _ in ordered:\n"
                    "        q = [t for t in per.get(tenant, []) if t >= ts - span + 1]\n"
                    "        if len(q) < limit:\n"
                    "            q.append(ts)\n"
                    "            accepted.append(rid)\n"
                    "        per[tenant] = q\n"
                    "    return sorted(accepted)\n"
                ),
                "policy.py": (
                    "from window import allow\n"
                    "def summary(events, overrides, default_limit, span):\n"
                    "    by_id = {}\n"
                    "    for idx, (rid, ts, tenant) in enumerate(events):\n"
                    "        prev = by_id.get(rid)\n"
                    "        if prev is None or ts <= prev[1]:\n"
                    "            by_id[rid] = [rid, ts, tenant]\n"
                    "    grouped = {}\n"
                    "    for row in by_id.values():\n"
                    "        grouped.setdefault(row[2], []).append(row)\n"
                    "    out = []\n"
                    "    for tenant in sorted(grouped):\n"
                    "        rows = grouped[tenant]\n"
                    "        ok = len(allow(rows, overrides.get(tenant, default_limit), span))\n"
                    "        out.append([tenant, ok, len(rows) - ok])\n"
                    "    return out\n"
                ),
            }
            self.assertEqual(hidden_bench.grade_hidden_task("quota", ref_quota, scratch), [True] * 4)

            ref_billing = {
                "tiers.sql": (
                    "SELECT acct, MAX(0, units) AS units FROM ("
                    "SELECT acct, units, voided, ROW_NUMBER() OVER (PARTITION BY acct ORDER BY rev DESC) AS rn "
                    "FROM usage_log) WHERE rn = 1 AND voided = 0"
                ),
                "totals.sql": (
                    "SELECT a.acct, MAX(a.min_cents, "
                    "MIN(COALESCE(u.units, 0), 100) * 5 + "
                    "MAX(0, MIN(COALESCE(u.units, 0) - 100, 200)) * 3 + "
                    "MAX(0, COALESCE(u.units, 0) - 300) * 2) AS charge_cents "
                    "FROM accounts a LEFT JOIN active_usage u ON u.acct = a.acct "
                    "ORDER BY charge_cents DESC, a.acct ASC"
                ),
            }
            self.assertEqual(hidden_bench.grade_hidden_task("billing_sql", ref_billing, scratch), [True] * 4)

            ref_sessions = {
                "merged.sql": (
                    "WITH clipped AS ("
                    "SELECT uid, MAX(0, start_t) AS s, MIN(1000, COALESCE(end_t, 1000)) AS e "
                    "FROM pings WHERE MAX(0, start_t) < MIN(1000, COALESCE(end_t, 1000))"
                    "), ordered AS ("
                    "SELECT uid, s, e, MAX(e) OVER (PARTITION BY uid ORDER BY s, e ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING) AS prev_end "
                    "FROM clipped"
                    "), grp AS ("
                    "SELECT uid, s, e, SUM(CASE WHEN prev_end IS NULL OR s > prev_end + 5 THEN 1 ELSE 0 END) "
                    "OVER (PARTITION BY uid ORDER BY s, e ROWS UNBOUNDED PRECEDING) AS gid FROM ordered"
                    ") SELECT uid, MIN(s) AS s, MAX(e) AS e FROM grp GROUP BY uid, gid"
                ),
                "report.sql": (
                    "SELECT u.uid, COALESCE(SUM(s.e - s.s), 0) AS total_time, COUNT(s.s) AS session_count "
                    "FROM users u LEFT JOIN sessions s ON s.uid = u.uid "
                    "GROUP BY u.uid ORDER BY total_time DESC, u.uid ASC"
                ),
            }
            self.assertEqual(hidden_bench.grade_hidden_task("sessions_sql", ref_sessions, scratch), [True] * 4)

            ref_deps = {
                "plan.json": json.dumps([["core"], ["auth", "pg", "redis"], ["api", "worker"], ["app"]]),
                "critical.json": json.dumps(["core", "auth", "api", "app"]),
            }
            self.assertEqual(hidden_bench.grade_hidden_task("deps_json", ref_deps, scratch), [True] * 4)

    def test_summary_does_not_combine_partial_or_missing_tokens(self):
        summary = hidden_bench.summarize_results([
            {"agent": "pavilion", "accepted": 1, "checks_passed": 4, "checks_total": 4, "seconds": 10.0,
             "status": "completed", "input_tokens": 100, "output_tokens": 20, "tool_calls": 1, "cost_usd": None, "peak_mib": 40.0},
            {"agent": "pavilion", "accepted": 0, "checks_passed": 1, "checks_total": 4, "seconds": 120.0,
             "status": "timeout", "input_tokens": None, "output_tokens": None, "tool_calls": 0, "cost_usd": None, "peak_mib": 52.0},
        ])
        self.assertEqual(summary["pavilion"]["accepted"], 1)
        self.assertEqual(summary["pavilion"]["timeouts"], 1)
        self.assertIsNone(summary["pavilion"]["input_tokens"])
        self.assertIsNone(summary["pavilion"]["output_tokens"])
        self.assertEqual(summary["pavilion"]["peak_mib"], 52.0)
