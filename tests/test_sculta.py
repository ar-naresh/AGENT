"""Tests for the pure-Rust Sculta 3D modeling engine integration."""
import json
import os
from pathlib import Path
import re
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from pavilion.agent import Agent
from pavilion.projects import home_repository
from pavilion.provider import DEFAULT_MODEL
from pavilion.sculta import ScultaEngine, ScultaError
from pavilion.server import serve
from test_pavilion import Scripted, call


class ScultaTests(unittest.TestCase):
    def setUp(self):
        self.engine = ScultaEngine.configured()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_validation_and_env_disable(self):
        with patch.dict(os.environ, {"PAVILION_SCULTA": "off"}):
            self.assertIsNone(ScultaEngine.configured())
        engine = self.engine or ScultaEngine(Path("sculta"))
        with self.assertRaisesRegex(ScultaError, "simple filenames"):
            engine.eval("box(1,1,1)", self.root, outputs=["../escape.stl"])
        with self.assertRaisesRegex(ScultaError, "Unknown spec topic"):
            engine.spec("unknown_topic")

    def test_live_sculta_eval_inspect_and_http_roundtrip(self):
        if not self.engine:
            self.skipTest("Sculta binary is not installed on this machine.")
        self.assertIn("sculta", self.engine.version().lower())
        spec = self.engine.spec("deform")
        self.assertIn("solidify", spec["spec"])

        agent = Agent(home_repository(self.root / "home"), self.root / "state", has_project=False, sculta=self.engine)
        self.addCleanup(agent.shutdown)

        # Home Auto mode automatically enters tool-enabled 3D run without needing an opened folder.
        script = Scripted([
            {"tool_calls": [call("sculta_spec", topic="deform")]},
            {"tool_calls": [call("sculta_eval", code="box(1.2, 0.8, 0.5) | cut(cyl(0.2, 0.8))", outputs=["bracket.glb", "bracket.stl"], view="iso")]},
            {"tool_calls": [call("sculta_inspect", filename="bracket.stl")]},
            {"content": "Created bracket.glb and bracket.stl with Sculta."},
        ])
        with patch("pavilion.agent.Demo", return_value=script):
            run_id = agent.start("Create a 3D bracket and export bracket.glb and bracket.stl", "auto", "demo", DEFAULT_MODEL, False)
        agent.worker.join(20)
        run = agent.store.get(run_id)
        self.assertEqual(run["status"], "completed", run)
        self.assertEqual(run["mode"], "plan")
        model3d = [json.loads(e["message"]) for e in run["events"] if e["kind"] == "model3d"]
        self.assertEqual(len(model3d), 1)
        self.assertEqual(model3d[0]["exported"], ["bracket.glb", "bracket.stl"])
        self.assertTrue((agent.state / "screenshots" / f"{model3d[0]['screenshot']}.png").is_file())
        self.assertTrue((agent.state / "models" / run_id / "bracket.stl").is_file())

        # Serve over HTTP and test /api/info, /api/sculta workbench, and /api/models download + path guard.
        server = serve(agent, 0, kind="home")
        self.addCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        base = f"http://127.0.0.1:{server.server_port}"
        with urlopen(base, timeout=5) as resp:
            token = re.search(r'name="pavilion-token" content="([^"]+)"', resp.read().decode()).group(1)
        headers = {"X-Pavilion-Token": token, "Content-Type": "application/json"}

        with urlopen(Request(base + "/api/info", headers=headers), timeout=5) as resp:
            info = json.load(resp)
        self.assertIn("sculta", info["sculta"].lower())

        # Direct workbench render & export.
        wb_req = Request(
            base + "/api/sculta",
            data=json.dumps({"code": "cyl(0.5, 1.0) | bevel(top_rim, 0.05)", "outputs": ["peg.stl"], "view": "quad"}).encode(),
            headers=headers,
        )
        with urlopen(wb_req, timeout=20) as resp:
            wb = json.load(resp)
        self.assertTrue(wb["ok"])
        self.assertEqual(wb["exported"], ["peg.stl"])
        self.assertTrue(wb["screenshot"])

        # Download both run export and preview PNG.
        with urlopen(Request(f"{base}/api/models/{run_id}/bracket.glb", headers=headers), timeout=5) as resp:
            glb = resp.read()
        self.assertTrue(glb.startswith(b"glTF"))
        with urlopen(Request(f"{base}/api/models/workbench/peg.stl", headers=headers), timeout=5) as resp:
            self.assertGreater(len(resp.read()), 84)
        with urlopen(Request(f"{base}/api/screenshots/{wb['screenshot']}", headers=headers), timeout=5) as resp:
            self.assertTrue(resp.read().startswith(b"\x89PNG"))

        # Reject path traversal outside run models directory.
        with self.assertRaises(HTTPError) as blocked:
            urlopen(Request(f"{base}/api/models/{run_id}/../../runs.sqlite3", headers=headers), timeout=5)
        self.assertEqual(blocked.exception.code, 404)
