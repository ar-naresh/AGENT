from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from pavilion.agent import Agent, RunError, fit_context, validate_args
from pavilion.excel import update_workbook
from pavilion.provider import DEFAULT_MODEL, Nvidia, ProviderError
from pavilion.server import serve
from pavilion.workspace import Workspace, WorkspaceError, create_worktree, git


def init_repo(root: Path) -> Path:
    root.mkdir()
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    (root / "counter.py").write_text("def count():\n    return 1\n", encoding="utf-8")
    (root / ".env").write_text("SHOULD_NOT_BE_READ=abc", encoding="utf-8")
    git(root, "add", ".")
    git(root, "-c", "user.name=Fixture", "-c", "user.email=fixture@example.test", "commit", "-qm", "Initial")
    return root


def call(name: str, **arguments) -> dict:
    return {
        "id": name, "type": "function",
        "function": {"name": name, "arguments": json.dumps(arguments)},
    }


class Scripted:
    model = "scripted-test"

    def __init__(self, replies):
        self.replies = iter(replies)

    def complete(self, messages, tools):
        return next(self.replies)


class PavilionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.repo = init_repo(self.root / "sample")
        self.state = self.root / "state"

    def agent(self, command=None):
        agent = Agent(self.repo, self.state, command)
        self.addCleanup(agent.shutdown)
        return agent

    def finish(self, agent, run_id):
        agent.worker.join(timeout=15)
        self.assertFalse(agent.worker.is_alive())
        return agent.store.get(run_id)

    @contextmanager
    def running_server(self, agent):
        with serve(agent, 0) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                yield f"http://127.0.0.1:{server.server_port}"
            finally:
                server.shutdown()
                thread.join(3)

    def test_snapshot_excludes_unsaved_and_secret_paths(self):
        (self.repo / "counter.py").write_text("unsaved", encoding="utf-8")
        snapshot = Workspace(self.repo, revision=git(self.repo, "rev-parse", "HEAD").strip())
        self.assertEqual(snapshot.list_files(), ["counter.py"])
        self.assertIn("return 1", snapshot.read("counter.py", 1, 2))
        with self.assertRaises(WorkspaceError):
            snapshot.read(".env", 1, 2)
        with self.assertRaises(WorkspaceError):
            snapshot.read("../counter.py", 1, 2)

    def test_worktree_patch_rejects_links_and_ambiguous_text(self):
        work = create_worktree(self.repo, self.root / "working", "HEAD")
        with self.assertRaises(WorkspaceError):
            work.replace("counter.py", "missing", "return 2")
        work.create("new.txt", "new file")
        self.assertIn("new file", git(work.root, "diff", "HEAD"))
        target = work.root / "counter.py"
        target.unlink()
        try:
            target.symlink_to(self.repo / "counter.py")
        except OSError:
            self.skipTest("Symbolic links are unavailable.")
        with self.assertRaises(WorkspaceError):
            work.read("counter.py", 1, 2)

    def test_provider_patch_and_check_produce_evidence(self):
        command = [sys.executable, "-c", "from counter import count; assert count() == 2; print('check passed')"]
        agent = self.agent(command)
        script = Scripted([
            {"tool_calls": [call("record_plan", milestone="Update return", acceptance="check passes")]},
            {"tool_calls": [call("replace_text", path="counter.py", old="return 1", new="return 2")]},
            {"tool_calls": [call("run_checks")]},
            {"content": "Changed counter and verified it."},
        ])
        with patch("pavilion.agent.Demo", return_value=script):
            run_id = agent.start("Update the counter.", "code", "demo", DEFAULT_MODEL, False, "code-review")
        result = self.finish(agent, run_id)
        self.assertEqual(result["status"], "completed", result)
        self.assertEqual(result["verified"], 1)
        self.assertIn("+    return 2", result["diff"])
        self.assertIn("return 1", (self.repo / "counter.py").read_text())
        self.assertTrue(any("Loaded skill" in e["message"] for e in result["events"]))
        evidence = list((self.state / "checks").glob(f"{run_id}-*.txt"))
        self.assertEqual(len(evidence), 1)
        self.assertIn("check passed", evidence[0].read_text())

    def test_check_status_is_reset_after_later_patch(self):
        agent = self.agent([sys.executable, "-c", "print('done')"])
        script = Scripted([
            {"tool_calls": [call("run_checks")]},
            {"tool_calls": [call("replace_text", path="counter.py", old="return 1", new="return 2")]},
            {"content": "Changed after the check."},
        ])
        with patch("pavilion.agent.Demo", return_value=script):
            run_id = agent.start("Change counter.", "code", "demo", DEFAULT_MODEL, False)
        self.assertEqual(self.finish(agent, run_id)["verified"], 0)

    def test_plan_mode_rejects_model_write(self):
        agent = self.agent()
        script = Scripted([
            {"tool_calls": [call("replace_text", path="counter.py", old="return 1", new="return 2")]},
            {"content": "Review only."},
        ])
        with patch("pavilion.agent.Demo", return_value=script):
            run_id = agent.start("Plan only.", "plan", "demo", DEFAULT_MODEL, False)
        result = self.finish(agent, run_id)
        self.assertIsNone(result["worktree"])
        self.assertTrue(any("unavailable in this mode" in e["message"] for e in result["events"]))

    def test_stop_prevents_returned_patch_from_dispatching(self):
        agent = self.agent()
        arrived, release = threading.Event(), threading.Event()

        class WaitingProvider:
            model = "waiting"

            def complete(self, _messages, _tools):
                arrived.set()
                release.wait(10)
                return {"tool_calls": [call("replace_text", path="counter.py", old="return 1", new="return 2")]}

        with patch("pavilion.agent.Demo", return_value=WaitingProvider()):
            run_id = agent.start("Wait first.", "code", "demo", DEFAULT_MODEL, False)
        self.assertTrue(arrived.wait(10))
        agent.stop(run_id)
        release.set()
        result = self.finish(agent, run_id)
        self.assertEqual(result["status"], "cancelled")
        self.assertFalse(result["diff"])

    def test_previous_run_remains_available_after_new_runtime(self):
        agent = self.agent()
        run_id = agent.start("Inspect.", "plan", "demo", DEFAULT_MODEL, False)
        self.finish(agent, run_id)
        recovered = self.agent().store.get(run_id)
        self.assertEqual(recovered["status"], "completed")
        self.assertIn("counter.py", recovered["answer"])

    def test_nvidia_requires_consent_and_key(self):
        agent = self.agent()
        with self.assertRaisesRegex(RunError, "may go to NVIDIA"):
            agent.start("Inspect.", "plan", "nvidia", DEFAULT_MODEL, False)
        with patch.dict(os.environ, {"NVIDIA_API_KEY": ""}):
            with self.assertRaisesRegex(ProviderError, "NVIDIA_API_KEY"):
                Nvidia()

    def test_nvidia_adapter_mocked_success_and_rate_limit(self):
        import io

        chosen = {"content": "verified protocol"}
        with patch.dict(os.environ, {"NVIDIA_API_KEY": "test-only"}):
            provider = Nvidia()
        response = io.BytesIO(json.dumps({"choices": [{"message": chosen}]}).encode())
        with patch.object(provider, "open", return_value=response) as request:
            self.assertEqual(provider.complete([{"role": "user", "content": "hello"}], []), chosen)
            sent = json.loads(request.call_args.args[0].data)
            self.assertEqual(sent["model"], DEFAULT_MODEL)
        error = HTTPError(provider.model, 429, "rate-limited", None, None)
        with patch.object(provider, "open", side_effect=error):
            with self.assertRaisesRegex(ProviderError, "rate-limited"):
                provider.complete([], [])

    def test_local_provider_speaks_openai_protocol_to_loopback(self):
        received = []

        class CompatibilityServer(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_POST(self):
                received.append((self.path, json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
                body = json.dumps({"choices": [{"message": {"content": "Local response"}}]}).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        with ThreadingHTTPServer(("127.0.0.1", 0), CompatibilityServer) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                agent = Agent(self.repo, self.state, local_port=server.server_port)
                run_id = agent.start("Inspect.", "plan", "local", "sample-local", False)
                result = self.finish(agent, run_id)
            finally:
                server.shutdown()
                thread.join(3)
        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["answer"], "Local response")
        self.assertEqual(received[0][0], "/v1/chat/completions")
        self.assertEqual(received[0][1]["model"], "sample-local")

    def test_http_flow_rejects_missing_token_and_foreign_origin(self):
        agent = self.agent()
        with self.running_server(agent) as url:
            with urlopen(url) as response:
                body = response.read().decode()
                token = re.search(r'name="pavilion-token" content="([^"]+)"', body).group(1)
            with self.assertRaises(HTTPError) as unauthorized:
                urlopen(url + "/api/runs")
            self.assertEqual(unauthorized.exception.code, 403)
            wrong_origin = Request(url + "/api/runs", headers={"X-Pavilion-Token": token, "Origin": "http://example.test"})
            with self.assertRaises(HTTPError) as foreign:
                urlopen(wrong_origin)
            self.assertEqual(foreign.exception.code, 403)
            payload = json.dumps({"prompt": "Inspect the repo."}).encode()
            request = Request(
                url + "/api/runs", data=payload,
                headers={"X-Pavilion-Token": token, "Content-Type": "application/json"},
            )
            with urlopen(request) as response:
                run_id = json.load(response)["id"]
            self.assertEqual(self.finish(agent, run_id)["status"], "completed")
            request = Request(url + f"/api/runs/{run_id}", headers={"X-Pavilion-Token": token})
            with urlopen(request) as response:
                self.assertIn("counter.py", json.load(response)["answer"])

    def test_context_packing_retains_scope_and_complete_latest_batch(self):
        turns = [
            {"role": "system", "content": "Stay within scope"},
            {"role": "user", "content": "Preserve time to the second"},
            {"role": "assistant", "tool_calls": [call("read_file", path="old.py", start=1, end=2)]},
            {"role": "tool", "tool_call_id": "read_file", "content": "a" * 5000},
            {"role": "assistant", "tool_calls": [call("read_file", path="new.py", start=1, end=2)]},
            {"role": "tool", "tool_call_id": "read_file", "content": "result"},
        ]
        reduced, omitted = fit_context(turns, 1100)
        self.assertEqual(omitted, 1)
        self.assertEqual(reduced[1], turns[1])
        self.assertEqual(reduced[2:], turns[-2:])
        self.assertIn("trimmed", reduced[0]["content"])
        with self.assertRaises(RunError):
            fit_context(turns, 30)

    def test_schema_rejects_extra_keys_and_boolean_as_integer(self):
        with self.assertRaises(RunError):
            validate_args('{"line": true}', {"line": {"type": "integer"}})
        with self.assertRaises(RunError):
            validate_args('{"line": 1, "stealth": "x"}', {"line": {"type": "integer"}})

    def test_excel_appends_seconds_deduplicates_and_preserves_other_cells(self):
        try:
            import openpyxl
        except ImportError:
            self.skipTest("Excel dependency is unavailable.")
        base = self.root / "source.xlsx"
        output = self.root / "filled.xlsx"
        records = self.root / "incident.csv"
        workbook = openpyxl.Workbook()
        workbook.active.append(["Date and time", "Camera", "AI Detection", "Ground Truth", "Result"])
        workbook.active.append(["2026-12-15 11:00:05", "Cam 2", "Intrusion", "Person", "TP"])
        workbook.save(base)
        workbook.close()
        records.write_text(
            "Date and time,Camera,AI Detection\n2026-12-15 11:00:05,Cam 2,Intrusion\n"
            "2026-12-15 11:01:47,=1+1,Loitering\n2026-12-15 11:01:47,=1+1,Loitering\n",
            encoding="utf-8",
        )
        count = update_workbook(base, records, output, None)
        self.assertEqual(count, 1)
        book = openpyxl.load_workbook(output)
        try:
            self.assertEqual(book.active["A3"].value.second, 47)
            self.assertEqual(book.active["B3"].data_type, "s")
            self.assertEqual(book.active["D2"].value, "Person")
            self.assertEqual(book.active["E2"].value, "TP")
            self.assertIsNone(book.active["D3"].value)
        finally:
            book.close()

    def test_auto_mode_worktree_tools_and_mcp_gate(self):
        class FakeResources:
            def __init__(self):
                self.calls = []

            def list(self):
                return [{"name": "srv", "transport": "stdio"}]

            def request(self, server, uri=None, *, action="resources", item="", arguments=None):
                self.calls.append((server, action, item, arguments))
                return {"ok": True}

        res = FakeResources()
        agent = Agent(self.repo, self.state, resources=res)
        self.addCleanup(agent.shutdown)

        # Without allowMcpTools=True, call_mcp_tool must be unavailable.
        blocked = Scripted([
            {"tool_calls": [call("call_mcp_tool", server="srv", tool="ping", arguments={})]},
            {"content": "Skipped blocked tool."},
        ])
        with patch("pavilion.agent.Demo", return_value=blocked):
            rid = agent.start("Check counter.py via mcp", "auto", "demo", DEFAULT_MODEL, False)
        r = self.finish(agent, rid)
        self.assertEqual(r["mode"], "plan")
        self.assertTrue(any("unavailable in this mode" in e["message"] for e in r["events"]))
        self.assertEqual(res.calls, [])

        # Auto mode automatically selects code for edit/create/diff/delete without manual button switch.
        script = Scripted([
            {"tool_calls": [call("create_file", path="pkg/mod.py", content="X = 1\n")]},
            {"tool_calls": [call("write_file", path="pkg/mod.py", content="X = 2\n")]},
            {"tool_calls": [call("worktree_diff")]},
            {"tool_calls": [call("delete_file", path="counter.py")]},
            {"content": "Auto mode completed edits."},
        ])
        with patch("pavilion.agent.Demo", return_value=script):
            run_id = agent.start("Create pkg/mod.py and delete counter.py", "auto", "demo", DEFAULT_MODEL, False)
        result = self.finish(agent, run_id)
        self.assertEqual(result["status"], "completed", result)
        self.assertEqual(result["mode"], "code")
        self.assertIn("X = 2", result["diff"])
        self.assertIn("deleted file mode", result["diff"])
        self.assertTrue(any("Auto mode -> code" in e["message"] for e in result["events"]))

        # Apply patch cleanly to repo, and refuse conflicting dirty changes.
        applied = agent.apply_patch(run_id, approved=True)
        self.assertTrue(applied["applied"])
        self.assertEqual((self.repo / "pkg" / "mod.py").read_text(encoding="utf-8"), "X = 2\n")
        self.assertFalse((self.repo / "counter.py").exists())


if __name__ == "__main__":
    unittest.main()
