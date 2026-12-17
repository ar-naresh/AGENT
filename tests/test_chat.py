"""Conversation replies must not enter repository mode, even with a code parent."""
from io import BytesIO
import json
from pathlib import Path
import tempfile
import threading
from unittest import TestCase
from unittest.mock import patch
from urllib.request import Request, urlopen

from pavilion.agent import Agent, RunError
from pavilion.chat import detect_language, greeting_answer
from pavilion.provider import LocalModel
import test_pavilion
from test_pavilion import call, init_repo


class ChatTests(TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        # A chat should work even before a project exists.
        self.agent = Agent(self.root / "not-a-project", self.root / "state", local_port=8081)
        self.addCleanup(self.agent.shutdown)
        self.bodies = []
        self.reply = {"content": "Chat response"}

        def request(adapter, http_request):
            self.bodies.append(json.loads(http_request.data))
            return BytesIO(json.dumps({
                "choices": [{"message": self.reply}],
                "usage": {"prompt_tokens": 5, "completion_tokens": 2},
            }).encode())

        self.enterContext(patch.object(LocalModel, "open", request))

    def send(self, prompt, mode="chat", provider="local", parent=None, **kwargs):
        identifier = self.agent.start(prompt, mode, provider, "sample", False, parent_id=parent, **kwargs)
        self.agent.worker.join(15)
        self.assertFalse(self.agent.worker.is_alive())
        return self.agent.store.get(identifier)

    def test_greetings_do_not_search_connect_or_create_worktrees(self):
        with patch("pavilion.agent.git", side_effect=AssertionError), patch("pavilion.agent.Demo") as demo:
            for mode in ("code", "plan", "chat"):
                for provider in ("", "demo", "local", "connected", "nvidia"):
                    with self.subTest(mode=mode, provider=provider):
                        run = self.send("Hi hi 👋!", mode, provider, options={"retrieve": True, "advisers": True})
                        self.assertEqual(run["status"], "completed")
                        self.assertEqual(run["mode"], "chat")
                        self.assertEqual(run["provider"], "builtin")
                        self.assertIn("Hi!", run["answer"])
                        self.assertEqual(run["metrics"]["calls"], 0)
                        self.assertFalse(run["events"])
                        self.assertIsNone(run["worktree"])
                        self.assertIsNone(run["commit_hash"])
            demo.assert_not_called()
        self.assertFalse(self.bodies)
        self.assertFalse((self.agent.state / "worktrees").exists())
        self.assertIn("வணக்கம்", greeting_answer("வணக்கம்!"))
        for task in ("Hi, review this.", "hi.py", "வணக்கம், பிழையை சரிசெய்யவும்.", "hi\nfix", "hi123"):
            self.assertFalse(greeting_answer(task))

    def test_demo_chat_requests_a_connection_for_a_real_question(self):
        with self.assertRaisesRegex(RunError, "Connect a model"):
            self.send("What is SQLite?", provider="demo")
        with self.assertRaisesRegex(RunError, "Connect a model"):
            self.agent.start("Inspect project.", "plan", "", "", False)
        with self.assertRaisesRegex(RunError, "Confirm"):
            self.send("What is SQLite?", provider="nvidia")
        self.assertFalse(self.agent.store.list())

    def test_http_greeting_before_model_or_folder_selection(self):
        with test_pavilion.PavilionTests().running_server(self.agent) as url:
            with urlopen(url, timeout=5) as response:
                token = response.read().decode().split('name="pavilion-token" content="')[1].split('"')[0]
            headers = {"X-Pavilion-Token": token, "Content-Type": "application/json"}
            data = {"prompt": "hi hi", "mode": "chat", "provider": "", "model": ""}
            with urlopen(Request(url + "/api/runs", json.dumps(data).encode(), headers), timeout=5) as response:
                identifier = json.load(response)["id"]
            self.agent.worker.join(5)
            with urlopen(Request(url + "/api/runs/" + identifier, headers=headers), timeout=5) as response:
                result = json.load(response)
            self.assertEqual(result["answer"], "Hi! How can I help?")
            self.assertEqual(result["status"], "completed")
            self.assertEqual(result["metrics"]["calls"], 0)
            self.assertFalse(result["events"])
            self.assertIsNone(result["worktree"])

    def test_chat_uses_only_selected_notes_and_recent_messages_without_tools(self):
        self.agent.store.save_workspace_note("unique project note")
        with patch("pavilion.agent.git", side_effect=AssertionError), patch.object(self.agent, "_dispatch") as dispatch:
            first = self.send("Please explain recursion.", use_memory=True,
                              options={"retrieve": True, "advisers": True, "output": 512})
            self.assertEqual(first["status"], "completed")
            self.assertEqual(first["metrics"]["calls"], 1)
            self.assertEqual(self.bodies[0]["max_tokens"], 512)
            self.assertIn("unique project note", self.bodies[0]["messages"][-1]["content"])
            self.agent.store.event(first["id"], "tool", "unrequested content")
            self.agent.store.update(first["id"], diff="diff should stay local")
            second = self.send("Give an example.", parent=first["id"])
            self.assertEqual(second["status"], "completed")
            self.assertIsNone(second["commit_hash"])
            self.assertIsNone(second["worktree"])
            self.assertEqual(len(self.bodies), 2)
            body = self.bodies[1]
            self.assertNotIn("tools", body)
            for text in ("unique project note", "unrequested content", "diff should stay local"):
                self.assertNotIn(text, json.dumps(body))
            self.assertEqual(body["messages"][1:], [
                {"role": "user", "content": first["prompt"]},
                {"role": "assistant", "content": first["answer"]},
                {"role": "user", "content": second["prompt"]},
            ])
            dispatch.assert_not_called()

    def test_no_native_or_text_tool_execution(self):
        with patch.object(self.agent, "_dispatch") as dispatch:
            self.reply = {"tool_calls": [call("list_files")]}
            result = self.send("Explain the directory layout.")
            self.assertEqual(result["status"], "failed")
            self.reply = {"content": '{"name": "list_files", "arguments": {}}'}
            result = self.send("Show a JSON example.")
            self.assertEqual(result["answer"], self.reply["content"])
            dispatch.assert_not_called()

    def test_chat_is_bounded_and_can_be_cancelled(self):
        parent = None
        for i in range(9):
            parent = self.send(f"Give example {i}.", parent=parent)["id"]
        self.assertEqual(len(self.bodies[-1]["messages"]), 14)
        self.assertEqual(self.bodies[-1]["messages"][1]["content"], "Give example 2.")
        entered, resume = threading.Event(), threading.Event()

        def pending(*args):
            entered.set()
            resume.wait(10)
            return {"content": "stale reply"}

        with patch.object(LocalModel, "complete", pending):
            run_id = self.agent.start("Explain again.", "chat", "local", "sample", False)
            try:
                self.assertTrue(entered.wait(10))
                self.agent.stop(run_id)
            finally:
                resume.set()
            self.agent.worker.join(10)
        self.assertEqual(self.agent.store.get(run_id)["status"], "cancelled")

    def test_chat_between_edits_preserves_previous_patch_without_restoring_in_chat(self):
        self.agent.repo = init_repo(self.root / "project")
        self.reply = {"tool_calls": [call("replace_text", path="counter.py", old="return 1", new="return 2")]}
        with patch.object(LocalModel, "complete", side_effect=[self.reply, {"content": "Updated."}]):
            first = self.send("Change the counter.", mode="code")
        self.assertEqual(first["status"], "completed", first)
        self.reply = {"content": "Ready."}
        with patch("pavilion.agent.git", side_effect=AssertionError), patch("pavilion.agent.create_worktree") as create:
            discussion = self.send("Explain that change.", parent=first["id"])
            self.assertEqual(discussion["status"], "completed")
            create.assert_not_called()
        continued = self.send("Keep the change.", mode="code", parent=discussion["id"])
        self.assertEqual(continued["status"], "completed", continued)
        self.assertIn("+    return 2", continued["diff"])
        self.assertIn("return 1", (self.agent.repo / "counter.py").read_text())

    def test_auto_language_detection_and_tamil_reply_instruction(self):
        self.assertEqual(detect_language("Explain counter.py"), "en")
        self.assertEqual(detect_language("வணக்கம், இந்த பிழையை சரி செய்யுங்கள்."), "ta")
        self.assertEqual(detect_language("counter.py debug pannu"), "mixed")
        self.assertIn("நல்வரவு", greeting_answer("நன்றி"))

        run = self.send("இந்த கோப்பை விளக்குங்கள்")
        self.assertEqual(run["status"], "completed")
        self.assertIn("Tamil", self.bodies[-1]["messages"][0]["content"])

        self.agent.repo = init_repo(self.root / "project_ta")
        self.reply = {"content": "பதில் தயார்."}
        plan_run = self.send("counter.py பிழையை பாருங்கள்", mode="plan")
        self.assertEqual(plan_run["status"], "completed")
        self.assertTrue(any("Tamil" in e["message"] for e in plan_run["events"]))

    def test_demon_persona_and_greetings(self):
        self.assertIn("DEMON online", greeting_answer("Hey Demon"))
        self.assertIn("DEMON தயார்", greeting_answer("வணக்கம் demon"))
        self.assertIn("DEMON online", greeting_answer("Vanakkam demon"))
        run = self.send("Summarize your role.", mode="chat", options={"persona": "demon"})
        self.assertEqual(run["status"], "completed")
        self.assertIn("DEMON", self.bodies[-1]["messages"][0]["content"])
