import json
from unittest import TestCase
from unittest.mock import patch

from pavilion.provider import DEFAULT_MODEL
from pavilion.tool_replies import TextToolError, text_tool_calls
import test_pavilion


class TextToolRecoveryTests(TestCase):
    def setUp(self):
        self.fixture = test_pavilion.PavilionTests()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        self.agent = self.fixture.agent()

    def test_only_standalone_structured_calls_are_candidates(self):
        self.assertEqual(text_tool_calls('Example: {"name":"list_files","arguments":{}}', 6), [])
        self.assertEqual(text_tool_calls('{"status":"completed","checks":[]}', 6), [])
        self.assertEqual(text_tool_calls('Example:\n```json\n{"name":"list_files","arguments":{}}\n```', 6), [])
        self.assertEqual(len(text_tool_calls('<tool_call>{"name":"list_files","arguments":{}}</tool_call>', 6)), 1)
        self.assertEqual(len(text_tool_calls('<tool_call>{"name":"list_files"}</tool_call>', 6)), 1)
        self.assertEqual(text_tool_calls('{"name":"list_files","arguments":null}', 6)[0]["function"]["arguments"], "{}")
        with self.assertRaises(TextToolError):
            text_tool_calls("functions.create_file:", 6)

    def test_fenced_tool_reply_runs_and_feeds_back_result(self):
        tool_message = {"content": '```json\n{"name":"replace_text","arguments":{"path":"counter.py","old":"return 1","new":"return 2"}}\n```'}

        class Model:
            model = "fixture"

            def complete(self, messages, tools):
                if messages[-1]["role"] == "tool":
                    outcome = json.loads(messages[-1]["content"])
                    return {"content": f"Updated {outcome['updated']}."}
                return tool_message

        with patch("pavilion.agent.Demo", return_value=Model()):
            run_id = self.agent.start("Update the counter", "code", "demo", DEFAULT_MODEL, False)
        record = self.fixture.finish(self.agent, run_id)
        self.assertEqual(record["status"], "completed", record)
        self.assertIn("+    return 2", record["diff"])
        self.assertIn("return 1", (self.fixture.repo / "counter.py").read_text())
        self.assertTrue(any("Recovered" in event["message"] for event in record["events"]))

    def test_recovered_write_still_cannot_execute_in_plan_mode(self):
        scripts = test_pavilion.Scripted([
            {"content": '{"name":"create_file","arguments":{"path":"private.txt","content":"example"}}'},
            {"content": "Done."},
        ])
        with patch("pavilion.agent.Demo", return_value=scripts):
            run_id = self.agent.start("Inspect the repo", "plan", "demo", DEFAULT_MODEL, False)
        record = self.fixture.finish(self.agent, run_id)
        self.assertEqual(record["status"], "failed", record)
        self.assertFalse((self.fixture.repo / "private.txt").exists())
        self.assertTrue(any("unavailable in this mode" in event["message"] for event in record["events"]))

    def test_invalid_tool_syntax_gets_repair_request(self):
        attempts = []

        class Model:
            model = "fixture"

            def complete(self, messages, tools):
                attempts.append(messages[-1])
                if len(attempts) == 1:
                    return {"content": "functions.list_files:"}
                if len(attempts) == 2:
                    return {"content": '{"name":"list_files","arguments":{}}'}
                return {"content": "Inspection complete."}

        with patch("pavilion.agent.Demo", return_value=Model()):
            run_id = self.agent.start("Inspect the repo", "plan", "demo", DEFAULT_MODEL, False)
        record = self.fixture.finish(self.agent, run_id)
        self.assertEqual(record["status"], "completed", record)
        self.assertIn("previous action was rejected", attempts[1]["content"])
        self.assertEqual(attempts[2]["role"], "tool")

    def test_bad_native_range_then_text_repair(self):
        model = test_pavilion.Scripted([
            {"tool_calls": [test_pavilion.call("read_file", path="counter.py", start=0, end=500)]},
            {"content": '{"name":"read_file","arguments":{"path":"counter.py","start":1,"end":250}}'},
            {"content": "Read counter."},
        ])
        with patch("pavilion.agent.Demo", return_value=model):
            run = self.agent.start("Read counter", "plan", "demo", DEFAULT_MODEL, False)
        record = self.fixture.finish(self.agent, run)
        self.assertEqual(record["status"], "completed", record)
        events = str(record["events"])
        self.assertIn("start=1, end=250", events)
        self.assertIn("Read counter.py", events)

    def test_no_progress(self):
        model = test_pavilion.Scripted([{"tool_calls": [test_pavilion.call("list_files")]}] * 4)
        with patch("pavilion.agent.Demo", return_value=model):
            run = self.agent.start("List", "plan", "demo", DEFAULT_MODEL, False)
        self.assertIn("no new information", self.fixture.finish(self.agent, run)["answer"])

    def test_timeout_retry_and_deadline(self):
        from pavilion.provider import LocalModel, ProviderTimeout
        from pavilion.agent import RunError
        from urllib.error import URLError
        model = LocalModel("fixture", 8080)
        with patch.object(model, "open", side_effect=URLError(TimeoutError())), patch.object(self.agent.store, "event"):
            with self.assertRaises(ProviderTimeout):
                self.agent._infer(model, [], [], "fixture", float("inf"))
            self.assertEqual(model.open.call_count, 2)
            with self.assertRaisesRegex(RunError, "Overall run deadline"):
                self.agent._infer(model, [], [], "fixture", 0)
            self.assertEqual(model.open.call_count, 2)
