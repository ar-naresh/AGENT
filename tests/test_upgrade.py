import io
import json
from pathlib import Path
import sqlite3
import sys
import time
import unittest
from unittest.mock import patch
import wave

from pavilion.agent import Agent, RunError
from pavilion.compare import compare
from pavilion.provider import DEFAULT_MODEL
from pavilion.resources import ResourceCatalog
from pavilion.voice import Transcriber
import test_pavilion


class UpgradeTests(unittest.TestCase):
    def setUp(self):
        self.fixture = test_pavilion.PavilionTests()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        self.agent = self.fixture.agent()

    def scripted(self, prompt, replies, mode="code", parent=None):
        script = test_pavilion.Scripted(replies)
        with patch("pavilion.agent.Demo", return_value=script):
            run = self.agent.start(prompt, mode, "demo", DEFAULT_MODEL, False, parent_id=parent)
        return self.fixture.finish(self.agent, run)

    def test_follow_up_keeps_original_worktree_and_recovers_created_files(self):
        first = self.scripted("Keep the original untouched", [
            {"tool_calls": [test_pavilion.call("replace_text", path="counter.py", old="return 1", new="return 2")]},
            {"tool_calls": [test_pavilion.call("create_file", path="note.txt", content="before\n")]},
            {"content": "Initial patch."},
        ])
        self.assertEqual(first["status"], "completed", first)
        self.assertIn(b"+before", self.agent.patch_for(first))

        class InspectingProvider:
            model = "inspect-follow-up"

            def complete(self, messages, tools):
                if messages[-1]["role"] == "user":
                    if "Keep the original untouched" not in messages[-1]["content"]:
                        raise ValueError("Earlier request missing.")
                    return {"tool_calls": [test_pavilion.call("replace_text", path="note.txt", old="before", new="after")]}
                if json.loads(messages[-1]["content"]).get("updated") != "note.txt":
                    raise ValueError(messages[-1]["content"])
                return {"content": "Updated follow-up patch."}

        with patch("pavilion.agent.Demo", return_value=InspectingProvider()):
            run_id = self.agent.start("Update the note", "code", "demo", DEFAULT_MODEL, False, parent_id=first["id"])
        second = self.fixture.finish(self.agent, run_id)
        self.assertEqual(second["status"], "completed", second)
        self.assertEqual(second["parent_id"], first["id"])
        self.assertIn("+after", second["diff"])
        self.assertIn("+    return 2", second["diff"])
        self.assertEqual((Path(first["worktree"]) / "note.txt").read_text(), "before\n")
        self.assertIn("return 1", (self.fixture.repo / "counter.py").read_text())

    def test_patch_tampering_fails_validation(self):
        run = self.scripted("Make a change", [
            {"tool_calls": [test_pavilion.call("replace_text", path="counter.py", old="return 1", new="return 2")]},
            {"content": "Ready"},
        ])
        (self.fixture.state / "patches" / f"{run['id']}.patch").write_bytes(b"changed")
        with self.assertRaisesRegex(RunError, "integrity"):
            self.agent.patch_for(run)

    def test_migrates_and_searches_an_existing_run_database(self):
        database = self.fixture.state / "runs.sqlite3"
        with sqlite3.connect(database) as conn:
            conn.execute(
                "INSERT INTO runs (id, created, prompt, mode, provider, model, status) VALUES (?, ?, ?, ?, ?, ?, ?)",
                ("a" * 32, "then", "Original legacy request", "plan", "demo", "demo", "completed"),
            )
            for column in ("parent_id", "patch_hash", "profile", "skill"):
                conn.execute(f"ALTER TABLE runs DROP COLUMN {column}")
        upgraded = Agent(self.fixture.repo, self.fixture.state)
        self.assertEqual(upgraded.store.list("legacy")[0]["id"], "a" * 32)
        self.assertEqual(upgraded.store.get("a" * 32)["profile"], "balanced")

    def test_scheduled_plan_survives_restart_and_executes_once(self):
        job = self.agent.schedule("Inspect later", "demo", DEFAULT_MODEL, 15)
        restarted = Agent(self.fixture.repo, self.fixture.state)
        self.addCleanup(restarted.shutdown)
        restarted.tick_scheduler(time.time())
        self.assertIsNone(restarted.worker)
        future = time.time() + 30 * 60
        restarted.tick_scheduler(future)
        row = restarted.store.list_jobs()[0]
        self.assertEqual(row["id"], job)
        self.assertEqual(row["status"], "started")
        run = self.fixture.finish(restarted, row["run_id"])
        self.assertEqual(run["mode"], "plan")
        self.assertEqual(run["status"], "completed")
        restarted.tick_scheduler(future)
        self.assertEqual(len(restarted.store.list()), 1)

    def test_snapshot_search_excludes_secret_and_finds_real_result(self):
        from pavilion.workspace import Workspace, git

        root = self.fixture.repo
        snapshot = Workspace(root, git(root, "rev-parse", "HEAD").strip())
        self.assertEqual(snapshot.search("count")[0]["path"], "counter.py")
        self.assertEqual(snapshot.search("SHOULD_NOT_BE_READ"), [])
        self.assertEqual(snapshot.search("nonexistent term"), [])

    def test_compare_checks_paired_acceptance(self):
        path = self.fixture.root / "outcomes.csv"
        path.write_text(
            "task,agent,accepted,regressions,seconds,interventions\n"
            "one,Pavilion,1,0,14,0\none,Other,0,0,15,1\n"
            "two,Pavilion,0,1,10,1\ntwo,Other,1,0,12,0\n",
            encoding="utf-8",
        )
        report = compare(path)
        self.assertEqual(report["agents"]["Pavilion"]["median_seconds"], 12)
        self.assertEqual(report["paired_acceptance"][0]["first_accepted_only"], 1)
        self.assertEqual(report["paired_acceptance"][0]["second_accepted_only"], 1)

    def test_valid_wav_goes_to_local_whisper_adapter(self):
        stream = io.BytesIO()
        with wave.open(stream, "wb") as audio:
            audio.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
            audio.writeframes(bytes(3200))
        transcriber = Transcriber(Path(sys.executable), Path("test-model"))

        def simulate(command, **options):
            self.assertEqual(command[command.index("-l") + 1], "ta")
            output = Path(command[command.index("-of") + 1]).with_suffix(".txt")
            output.write_text("வணக்கம்", encoding="utf-8")

        with patch("pavilion.voice.subprocess.run", side_effect=simulate):
            self.assertEqual(transcriber.transcribe(stream.getvalue(), "ta"), "வணக்கம்")
        with self.assertRaises(ValueError):
            transcriber.transcribe(b"not audio", "en")

    def test_real_mcp_stdio_discovers_and_reads_text_resource(self):
        try:
            import mcp
        except ImportError:
            self.skipTest("MCP dependency unavailable.")
        source = self.fixture.root / "notes_mcp.py"
        source.write_text(
            'from mcp.server.fastmcp import FastMCP\n'
            'server = FastMCP("Test notes")\n'
            '@server.resource("notes://project")\n'
            'def note() -> str:\n    return "Only update the counter."\n'
            'server.run(transport="stdio")\n',
            encoding="utf-8",
        )
        settings = self.fixture.root / "mcp.json"
        settings.write_text(json.dumps({"notes": [sys.executable, str(source)]}), encoding="utf-8")
        resources = ResourceCatalog(settings)
        advertised = resources.request("notes")["resources"]
        self.assertEqual(advertised[0]["uri"], "notes://project")
        self.assertEqual(resources.request("notes", advertised[0]["uri"])["text"], "Only update the counter.")
        with self.assertRaisesRegex(ValueError, "not advertised"):
            resources.request("notes", "notes://another")


if __name__ == "__main__":
    unittest.main()
