import json
from pathlib import Path
import subprocess
import tempfile
import unittest

from pavilion.agent import Agent
from pavilion.budget import Ledger, Options
from pavilion.provider import LocalModel
from pavilion.plugins import PluginCatalog
from pavilion.qa import BrowserSession, QAError
from pavilion.resources import ResourceCatalog
from pavilion.workspace import Workspace, git


class CapabilityTests(unittest.TestCase):
    def make_repo(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name) / "repo"
        root.mkdir()
        subprocess.run(["git", "init", "-q", str(root)], check=True)
        (root / "main.py").write_text("print('ok')\n", encoding="utf-8")
        (root / "src").mkdir()
        (root / "src" / "AGENTS.md").write_text("Keep source changes focused.\n", encoding="utf-8")
        plugin = root / ".codex" / "plugins" / "fixture" / ".codex-plugin"
        plugin.mkdir(parents=True)
        (plugin / "plugin.json").write_text(json.dumps({"name": "fixture", "description": "Fixture plugin", "skills": "skills"}), encoding="utf-8")
        skill = plugin.parent / "skills" / "fixture-skill"
        skill.mkdir(parents=True)
        (skill / "SKILL.md").write_text("Use the fixture skill.\n", encoding="utf-8")
        (plugin.parent / ".mcp.json").write_text(json.dumps({"mcpServers": {"fixture": ["python", "server.py"]}}), encoding="utf-8")
        git(root, "add", ".")
        git(root, "-c", "user.name=Fixture", "-c", "user.email=fixture@example.test", "commit", "-qm", "Initial")
        return root

    def test_codex_plugin_manifest_skill_and_mcp_are_discovered(self):
        root = self.make_repo()
        catalog = PluginCatalog(root)
        self.assertIn("fixture-skill", catalog.skill_names)
        self.assertEqual(catalog.guidance("fixture-skill").strip(), "Use the fixture skill.")
        self.assertIn("fixture", {item["name"] for item in catalog.list()})
        resources = ResourceCatalog(extra_files=catalog.mcp_files())
        self.assertIn({"name": "fixture", "transport": "stdio"}, resources.list())

    def test_shell_tool_runs_in_workspace(self):
        root = self.make_repo()
        state = root.parent / "state"
        agent = Agent(root, state)
        self.addCleanup(agent.shutdown)
        result = agent._dispatch("a" * 32, "run_shell", {"command": "python -c \"print('shell-ok')\""}, Workspace(root))
        self.assertEqual(result["exit_code"], 0)
        self.assertIn("shell-ok", result["stdout"])
        self.assertEqual(Path(result["cwd"]), root.resolve())

    def test_nested_agents_instructions_are_loaded(self):
        root = self.make_repo()
        agent = Agent(root, root.parent / "state")
        self.addCleanup(agent.shutdown)
        instructions = agent._instructions(Workspace(root))
        self.assertIn("[src/AGENTS.md]", instructions)
        self.assertIn("Keep source changes focused.", instructions)

    def test_full_browser_rejects_unsafe_scheme_before_playwright(self):
        browser = BrowserSession(Path(tempfile.mkdtemp()))
        with self.assertRaises(QAError):
            browser.read("javascript:alert(1)")

    def test_delegate_is_read_only_and_uses_shared_inference(self):
        root = self.make_repo()
        agent = Agent(root, root.parent / "state")
        self.addCleanup(agent.shutdown)
        adapter = LocalModel("fixture-model", 8080)
        ledger = Ledger(Options(calls=3, output=1024))
        delegation = {"adapter": adapter, "deadline": float("inf"), "ledger": ledger, "used": 0}
        original = agent._infer
        self.addCleanup(lambda: setattr(agent, "_infer", original))
        calls = []

        def infer(*args, **kwargs):
            calls.append((args, kwargs))
            return {"content": "The edge case is an empty repository."}

        agent._infer = infer
        result = agent._dispatch(
            "a" * 32, "delegate", {"task": "Review empty input handling", "role": "test reviewer"},
            Workspace(root), delegation=delegation,
        )
        self.assertEqual(result["role"], "test reviewer")
        self.assertIn("empty repository", result["answer"])
        self.assertEqual(delegation["used"], 1)
        self.assertTrue(calls[0][1]["adviser"])
        self.assertEqual(calls[0][0][2], [])


if __name__ == "__main__":
    unittest.main()
