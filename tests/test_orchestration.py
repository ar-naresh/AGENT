"""Agent integration through the real local adapter with only its HTTP transport stubbed."""
from io import BytesIO
import json
from pathlib import Path
import sys
import tempfile
import threading
from unittest import TestCase
from unittest.mock import patch

from pavilion.agent import Agent, RunError
from pavilion.provider import LocalModel
from test_pavilion import call, init_repo


def edit(before, after):
    return {"tool_calls": [call("replace_text", path="counter.py", old=f"return {before}", new=f"return {after}")]}


class OrchestrationTests(TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.repo = init_repo(root / "project")
        check = [sys.executable, "-B", "-c",
                 "from counter import count; print('observed', count()); raise SystemExit(count() != 3)"]
        self.agent = Agent(self.repo, root / "state", check, local_port=8081)
        self.requests = []
        self.report_usage = True

        def transport(adapter, request):
            body = json.loads(request.data)
            self.requests.append((request.full_url, body))
            response = {"choices": [{"message": self.respond(body)}]}
            if self.report_usage:
                response["usage"] = {"prompt_tokens": 11, "completion_tokens": 4}
            return BytesIO(json.dumps(response).encode())

        self.enterContext(patch.object(LocalModel, "open", transport))
        self.addCleanup(self.agent.shutdown)

    def start(self, mode="code", prompt="Change the counter.", **options):
        return self.agent.start(prompt, mode, "local", "primary", False, options=options)

    def finish(self, run_id, status="completed"):
        self.agent.worker.join(45)
        self.assertFalse(self.agent.worker.is_alive())
        record = self.agent.store.get(run_id)
        self.assertEqual(record["status"], status, record)
        return record

    def test_verify_requires_a_real_patch_even_when_model_claims_success(self):
        with self.assertRaises(RunError):
            self.start("plan", verify=True)
        self.respond = lambda body: {"content": "Everything is fixed."}
        record = self.finish(self.start(verify=True), "failed")
        self.assertIn("No worktree changes", record["answer"])
        self.assertFalse(record["verified"])
        self.assertFalse(record["diff"])
        self.assertEqual(len(self.requests), 3)
        self.assertEqual(sum(e["kind"] == "repair" for e in record["events"]), 2)

    def test_verify_runs_real_check_and_repairs_before_accepting(self):
        replies = iter([edit(1, 2), {"content": "Ready."}, edit(2, 3), {"content": "Corrected."}])
        self.respond = lambda body: next(replies)
        record = self.finish(self.start(verify=True, calls=4, economyModel="small"))
        self.assertTrue(record["verified"])
        self.assertIn("+    return 3", record["diff"])
        self.assertIn("return 1", (self.repo / "counter.py").read_text())
        self.assertIn("observed 2", self.requests[2][1]["messages"][-1]["content"])
        logs = (self.agent.state / "checks").glob(f"{record['id']}-*.txt")
        self.assertEqual(sorted(path.read_text().strip() for path in logs), ["observed 2", "observed 3"])
        self.assertEqual({body["model"] for _, body in self.requests}, {"primary"})

    def test_two_advisers_overlap_and_share_the_request_limit_with_the_writer(self):
        both_ready = threading.Barrier(2, timeout=10)

        def respond(body):
            if "tools" not in body:
                both_ready.wait()
                role = body["messages"][0]["content"]
                return {"content": "Check arithmetic." if "Implementation" in role else "Cover zero."}
            return {"tool_calls": [call("list_files")]}

        self.respond = respond
        record = self.finish(self.start("plan", "Review count.", advisers=True, economyModel="small",
                                        calls=3, output=768), "failed")
        self.assertIn("request limit", record["answer"])
        self.assertEqual(len(self.requests), 3)
        first, second, writer = (body for _, body in self.requests)
        for reader in (first, second):
            self.assertNotIn("tools", reader)
            self.assertEqual(reader["max_tokens"], 512)
            self.assertEqual(reader["model"], "small")
            self.assertIn("counter.py", reader["messages"][1]["content"])
        self.assertEqual(writer["model"], "primary")
        self.assertEqual(writer["max_tokens"], 768)
        self.assertIn("Cover zero.", writer["messages"][1]["content"])
        self.assertIn("Check arithmetic.", writer["messages"][1]["content"])
        self.assertEqual({url for url, _ in self.requests}, {"http://127.0.0.1:8081/v1/chat/completions"})
        metrics = record["metrics"]
        self.assertEqual((metrics["calls"], metrics["reported"], metrics["input"], metrics["output"]),
                         (3, 3, 33, 12))

    def test_economy_route_keeps_local_endpoint_and_token_stop_blocks_another_call(self):
        self.respond = lambda body: {"tool_calls": [call("list_files")]}
        for reported in (True, False):
            with self.subTest(usage=reported):
                self.requests.clear()
                self.report_usage = reported
                record = self.finish(self.start("plan", "List files", economyModel="small", tokens=15), "failed")
                self.assertIn("Token stop", record["answer"])
                self.assertEqual(len(self.requests), 1)
                url, body = self.requests[0]
                self.assertEqual(url, "http://127.0.0.1:8081/v1/chat/completions")
                self.assertEqual((record["provider"], record["model"], body["model"]), ("local", "small", "small"))
                self.assertEqual(record["metrics"]["reported"], int(reported))
                self.assertEqual(record["metrics"]["input"], 11 if reported else 0)

    def test_steering_drops_inflight_write_and_checkpoint_remains_available(self):
        waiting, release = threading.Event(), threading.Event()

        def respond(body):
            if len(self.requests) == 1:
                return edit(1, 2)
            if len(self.requests) == 2:
                waiting.set()
                release.wait(20)
                return edit(2, 9)
            return {"content": "Kept the first edit."}

        self.respond = respond
        run_id = self.start()
        try:
            self.assertTrue(waiting.wait(30))
            pending = self.agent.store.get(run_id)
            self.assertEqual(pending["status"], "running")
            checkpoint = self.agent.patch_for(pending)
            self.assertIn(b"+    return 2", checkpoint)
            self.agent.steer(run_id, "Keep the value at 2.")
        finally:
            release.set()
        record = self.finish(run_id)
        self.assertEqual(self.agent.patch_for(record), checkpoint)
        self.assertNotIn("return 9", record["diff"])
        self.assertEqual(len(self.requests), 3)
        self.assertIn("Keep the value at 2.", self.requests[-1][1]["messages"][1]["content"])
        with self.assertRaises(RunError):
            self.agent.steer(run_id, "Too late.")

    def test_budget_exhaustion_preserves_partial_work_and_patch(self):
        replies = iter([edit(1, 2), edit(2, 3)])
        self.respond = lambda body: next(replies)
        record = self.finish(self.start(calls=1), "failed")
        self.assertIn("request limit", record["answer"])
        self.assertIn("Partial changes (1 file(s))", record["answer"])
        self.assertIn("+    return 2", record["diff"])
        self.assertTrue(record["patch_hash"])
        self.assertTrue(any("Preserved partial worktree patch" in e["message"] for e in record["events"]))
