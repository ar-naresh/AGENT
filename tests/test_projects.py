"""Exercise folder switching over the same authenticated local interface as the UI."""
import json
import os
from pathlib import Path
import re
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from pavilion.agent import Agent, RunError
from pavilion.projects import ProjectSession, home_repository, project_path, snapshot
from pavilion.server import serve
from pavilion.workspace import git, Workspace
from test_pavilion import Scripted, call, init_repo


class FolderTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.home = self.root / "app"
        self.folder = self.root / "local folder"
        self.folder.mkdir()

    def test_snapshot_refreshes_without_touching_input(self):
        p = self.folder
        state = self.home / "project"
        (p / "source.py").write_text("before")
        (p / "token.txt").write_text("nvapi-" + "x" * 32)
        (p / "binary").write_bytes(b"A\0B")
        (p / ".env").write_text("not included")
        (p / ".gitignore").write_text("private*\n")
        (p / "private.txt").write_text("ignored")
        (p / "node_modules").mkdir()
        (p / "node_modules" / "skip.py").write_text("dependency")
        (p / "nested").mkdir()
        (p / "nested" / "data.csv").write_text("sample")
        (self.root / "private").write_text("no hard links")
        try:
            os.link(self.root / "private", p / "second")
        except PermissionError:
            pass  # Some Windows sandboxes prohibit hard-link creation.
        repo = snapshot(p, state)
        revision = git(repo, "rev-parse", "HEAD").strip()
        self.assertEqual(Workspace(repo, revision).list_files(), ["nested/data.csv", "source.py"])
        snapshot(p, state)
        self.assertEqual(git(repo, "rev-parse", "HEAD").strip(), revision)
        (p / "source.py").write_text("after")
        (p / "nested" / "data.csv").unlink()
        snapshot(p, state)
        updated = Workspace(repo, git(repo, "rev-parse", "HEAD").strip())
        self.assertEqual(updated.list_files(), ["source.py"])
        self.assertIn("after", updated.read("source.py", 1, 1))
        self.assertIn("before", Workspace(repo, revision).read("source.py", 1, 1))
        self.assertFalse((p / ".git").exists())

    def test_open_refuses_stale_actions_and_busy_agent(self):
        for path in ("../something", "", None, "//server/share", str(self.root.anchor)):
            with self.subTest(path=path), self.assertRaises(RunError):
                project_path(path)
        agent = Agent(home_repository(self.home), self.home / "state", ["echo", "test"], qa_port=8555)
        self.addCleanup(agent.shutdown)
        projects = ProjectSession(agent, "home", self.home / "projects")
        self.addCleanup(projects.close)
        old = projects.current
        agent.start_scheduler()
        with projects.action(old):
            agent.run_id = "active"
            with self.assertRaises(RunError):
                projects.switch(old, str(self.folder))
            agent.run_id = None
            with projects.action(old), self.assertRaises(RunError):
                projects.switch(old, str(self.folder))
            with self.assertRaises(RunError):
                projects.switch(old, str(self.home))
            self.assertIs(old, projects.current)
            new = projects.switch(old, str(self.folder))
        with self.assertRaises(RunError), projects.action(old):
            self.fail("stale request was admitted")
        self.assertIsNone(new.agent.qa_port)
        self.assertIsNone(new.agent.check_command)
        self.assertTrue(new.agent.scheduler.is_alive())
        self.assertIsNone(old.agent.scheduler)

    def test_isolated_edit_after_opening_plain_folder(self):
        agent = Agent(home_repository(self.home), self.home / "state")
        self.addCleanup(agent.shutdown)
        projects = ProjectSession(agent, "home", self.home / "projects")
        self.addCleanup(projects.close)
        source = self.folder / "example.py"
        source.write_text("x = 1")
        with projects.action(projects.current):
            work = projects.switch(projects.current, str(self.folder)).agent
        model = Scripted([{"tool_calls": [call("replace_text", path="example.py", old="x = 1", new="x = 2")]},
                          {"content": "Ready."}])
        with patch("pavilion.agent.Demo", return_value=model):
            run_id = work.start("Change x to 2", "code", "demo", "sample", False)
        work.worker.join(20)
        record = work.store.get(run_id)
        self.assertEqual(record["status"], "completed", record)
        self.assertIn("+x = 2", record["diff"])
        self.assertEqual(source.read_text(), "x = 1")
        self.assertEqual(list(self.folder.iterdir()), [source])

    def test_http_open_rotates_token_keeps_model_and_separates_projects(self):
        agent = Agent(home_repository(self.home), self.home / "state")
        self.addCleanup(agent.shutdown)
        server = serve(agent, 0, kind="home")
        self.addCleanup(server.server_close)
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        self.addCleanup(server.shutdown)
        base = f"http://127.0.0.1:{server.server_port}"

        def reload():
            with urlopen(base, timeout=5) as response:
                return re.search(r'name="pavilion-token" content="([^"]+)"', response.read().decode()).group(1)

        def api(path, data=None):
            request = Request(base + "/api/" + path, data=json.dumps(data).encode() if data is not None else None,
                              headers={"X-Pavilion-Token": token, "Content-Type": "application/json"})
            with urlopen(request, timeout=20) as response:
                return json.load(response)

        token = reload()
        info = api("info")
        self.assertEqual((info["projectKind"], info["projectPath"]), ("home", ""))
        entry = api("connections", {"preset": "openai", "key": "fixture-session-only"})
        with patch("pavilion.server.pick_folder", return_value=""):
            self.assertEqual(api("projects/pick", {}), {"path": ""})
        repo = init_repo(self.root / "my repo")
        self.assertEqual(api("projects/open", {"path": str(repo)})["projectKind"], "git")
        with self.assertRaises(HTTPError) as invalid:
            api("memory")
        self.assertEqual(invalid.exception.code, 403)
        token = reload()
        self.assertEqual(api("info")["repository"], "my repo")
        self.assertEqual(api("memory")["note"], "")
        api("memory", {"note": "git note"})
        api("jobs", {"minutes": 15, "prompt": "Inspect", "provider": "demo"})
        self.assertEqual(api("projects/open", {"path": str(self.folder)})["projectKind"], "snapshot")
        token = reload()
        self.assertEqual(api("info")["projectPath"], str(self.folder.resolve()))
        self.assertEqual(api("jobs")["jobs"], [])
        self.assertEqual(api("memory")["note"], "")
        self.assertEqual(api("connections")["connections"], [entry])
        self.assertNotIn("fixture-session-only", str(entry))
        api("projects/open", {"path": str(repo)})
        token = reload()
        self.assertEqual(api("memory")["note"], "git note")
        self.assertEqual(len(api("jobs")["jobs"]), 1)

    def test_http_apply_patch_and_check_command_on_git_and_snapshot(self):
        agent = Agent(home_repository(self.home), self.home / "state")
        self.addCleanup(agent.shutdown)
        server = serve(agent, 0, kind="home")
        self.addCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        base = f"http://127.0.0.1:{server.server_port}"

        def reload():
            with urlopen(base, timeout=5) as response:
                return re.search(r'name="pavilion-token" content="([^"]+)"', response.read().decode()).group(1)

        def api(path, data=None):
            request = Request(base + "/api/" + path, data=json.dumps(data).encode() if data is not None else None,
                              headers={"X-Pavilion-Token": token, "Content-Type": "application/json"})
            with urlopen(request, timeout=20) as response:
                return json.load(response)

        token = reload()
        # Open plain folder (snapshot mode) and test Auto mode + check command + apply patch.
        source = self.folder / "app.py"
        source.write_text("VALUE = 1\n", encoding="utf-8")
        api("projects/open", {"path": str(self.folder)})
        token = reload()
        chk = api("check-command", {"command": "python -m unittest -q", "approved": True})
        self.assertTrue(chk["checks"])
        self.assertIn("unittest", api("info")["check_command"])
        script = Scripted([
            {"tool_calls": [call("replace_text", path="app.py", old="VALUE = 1", new="VALUE = 42")]},
            {"content": "Updated VALUE to 42."},
        ])
        with patch("pavilion.agent.Demo", return_value=script):
            started = api("runs", {"prompt": "Change VALUE to 42 in app.py", "mode": "auto", "provider": "demo", "model": "demo"})
        self.assertEqual(started["mode"], "code")
        for _ in range(120):
            run = api("runs/" + started["id"])
            if run["status"] in ("completed", "failed", "cancelled"):
                break
            time.sleep(0.05)
        self.assertEqual(run["status"], "completed")
        self.assertEqual(source.read_text(encoding="utf-8"), "VALUE = 1\n")
        applied = api(f"runs/{started['id']}/apply", {"approved": True})
        self.assertTrue(applied["applied"])
        self.assertEqual(source.read_text(encoding="utf-8"), "VALUE = 42\n")

        # Switch to Git repo and apply a patch cleanly too.
        repo = init_repo(self.root / "git_apply")
        api("projects/open", {"path": str(repo)})
        token = reload()
        git_script = Scripted([
            {"tool_calls": [call("write_file", path="src/helper.py", content="def greet():\n    return 'hi'\n")]},
            {"content": "Created src/helper.py."},
        ])
        with patch("pavilion.agent.Demo", return_value=git_script):
            git_run = api("runs", {"prompt": "Create src/helper.py", "mode": "auto", "provider": "demo", "model": "demo"})
        self.assertEqual(git_run["mode"], "code")
        for _ in range(120):
            g = api("runs/" + git_run["id"])
            if g["status"] in ("completed", "failed", "cancelled"):
                break
            time.sleep(0.05)
        self.assertEqual(g["status"], "completed")
        self.assertFalse((repo / "src" / "helper.py").exists())
        api(f"runs/{git_run['id']}/apply", {"approved": True})
        self.assertIn("def greet", (repo / "src" / "helper.py").read_text(encoding="utf-8"))
