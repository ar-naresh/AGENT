"""Run separately with Python Playwright and a Chromium binary."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

from playwright.sync_api import expect, sync_playwright

from pavilion.agent import Agent
from pavilion.cli import demo_repository
from pavilion.server import serve
from test_pavilion import Scripted, call


class BrowserSmoke(unittest.TestCase):
    def test_desktop_and_mobile_run_with_reviewable_patch(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            repo = demo_repository(root / "demo")
            agent = Agent(repo, root / "state")
            with serve(agent, 0, kind="demo") as server:
                thread = threading.Thread(target=server.serve_forever, daemon=True)
                thread.start()
                try:
                    self.run_browser(agent, f"http://127.0.0.1:{server.server_port}")
                finally:
                    agent.shutdown()
                    server.shutdown()
                    thread.join(5)

    def test_browser_qa_captures_evidence_at_configured_origin(self):
        from pavilion.qa import inspect_page

        class PageFixture(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_GET(self):
                if self.path == "/redirect":
                    self.send_response(302)
                    self.send_header("Location", "http://127.0.0.1:1/another-origin")
                    self.end_headers()
                    return
                response = (b"<title>Pavilion QA Fixture</title><h1>Overview</h1>"
                            b"<button onclick=\"document.querySelector('h2').hidden=false\">Show details</button>"
                            b"<h2 hidden>Details</h2>")
                self.send_response(200)
                self.send_header("Content-Type", "text/html")
                self.send_header("Content-Length", str(len(response)))
                self.end_headers()
                self.wfile.write(response)

        with tempfile.TemporaryDirectory() as directory, ThreadingHTTPServer(("127.0.0.1", 0), PageFixture) as fixture:
            thread = threading.Thread(target=fixture.serve_forever, daemon=True)
            thread.start()
            try:
                output = Path(directory) / "fixture.png"
                result = inspect_page(fixture.server_port, "/", output, 390, 844, [
                    {"action": "click", "role": "button", "name": "Show details"},
                    {"action": "assert", "role": "heading", "name": "Details"},
                ])
                self.assertEqual(result["title"], "Pavilion QA Fixture")
                self.assertEqual(result["headings"], ["Overview", "Details"])
                self.assertEqual(len(result["steps"]), 2)
                self.assertTrue(output.read_bytes().startswith(b"\x89PNG"))
                redirect = inspect_page(fixture.server_port, "/redirect", output, 390, 844)
                self.assertEqual(redirect["status"], 409)
            finally:
                fixture.shutdown()
                thread.join(3)

    def test_loopback_browser_can_submit_a_job_and_capture_verified_text(self):
        from pavilion.qa import inspect_page

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            repo = demo_repository(root / "demo")
            agent = Agent(repo, root / "state")
            with serve(agent, 0, kind="demo") as server:
                thread = threading.Thread(target=server.serve_forever, daemon=True)
                thread.start()
                try:
                    steps = [
                        {"action": "fill", "role": "textbox", "name": "Request", "value": "Inspect the files"},
                        {"action": "click", "role": "button", "name": "Start run"},
                        {"action": "wait_text", "value": "completed"},
                        {"action": "wait_text", "value": "counter.py"},
                    ]
                    result = inspect_page(
                        server.server_port, "/", root / "demo.png", 390, 844, steps,
                        post_paths=("/api/runs",),
                    )
                    self.assertEqual(result["steps"][-1], "Observed visible text · counter.py")
                    self.assertFalse(result["horizontal_overflow"])
                    self.assertTrue((root / "demo.png").read_bytes().startswith(b"\x89PNG"))
                    self.assertEqual(agent.store.list()[0]["status"], "completed")
                finally:
                    agent.shutdown()
                    server.shutdown()
                    thread.join(5)

    def run_browser(self, agent, url):
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(
                executable_path=os.environ.get("PAVILION_CHROMIUM"),
                args=["--no-sandbox", "--disable-dev-shm-usage"],
            )
            try:
                page = browser.new_page(viewport={"width": 1280, "height": 800})
                errors = []
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.goto(url, wait_until="domcontentloaded")
                expect(page.locator("#repository")).to_have_text("project")
                idle_requests = []
                page.on("request", lambda request: idle_requests.append(request.url) if "/api/runs" in request.url else None)
                page.wait_for_timeout(2500)
                self.assertEqual(idle_requests, [])
                page.get_by_text("Explain this project", exact=True).click()
                expect(page.locator("#prompt")).to_have_value("Explain the project structure, entry points and how to run the tests.")
                expect(page.locator("#profile")).to_have_value("compact")
                page.locator("#configure").click()
                page.locator("#preset").select_option("openai")
                page.locator("#api-key").fill("browser-session-key")
                with patch("pavilion.connections.discover_models", return_value=["sample/a", "sample/b"]):
                    page.locator("#provider-form button[type=submit]").click()
                    expect(page.locator("#model-list")).to_be_visible()
                page.locator("#model-search").fill("sample/b")
                page.locator("#model-list").select_option("sample/b")
                expect(page.locator("#model")).to_have_value("sample/b")
                expect(page.locator("#provider-message")).to_contain_text("Selected sample/b")
                expect(page.locator("#api-key")).to_have_value("")
                expect(page.locator("#provider")).to_have_value("connected")
                page.locator("#manual").evaluate("d => d.open = true")
                page.locator("#provider").select_option("demo")
                page.locator("#close-settings").click()
                page.get_by_label("Request", exact=True).fill("Inspect the demo.")
                page.locator("#prompt").press("Control+Enter")
                expect(page.locator("#run-status")).to_have_text("completed", timeout=7_000)
                expect(page.locator("#answer")).to_contain_text("counter.py")
                page.get_by_role("button", name="New chat").click()
                page.locator("#mode").select_option("code")
                page.locator("#customize").click()
                page.locator("#skill").select_option("code-review")
                page.locator("#options-done").click()
                page.get_by_label("Request", exact=True).fill("Change the counter to return 2.")
                script = Scripted([
                    {"tool_calls": [call("replace_text", path="counter.py", old="return 1", new="return 2")]},
                    {"content": "Patch ready for review."},
                ])
                with patch("pavilion.agent.Demo", return_value=script):
                    page.get_by_role("button", name="Start run").click()
                    expect(page.locator("#answer")).to_have_text("Patch ready for review.", timeout=7_000)
                page.locator("#details summary").click()
                expect(page.locator("#diff")).to_contain_text("+    return 2")
                expect(page.locator("#events")).to_contain_text("Loaded skill code-review")
                with page.expect_download() as download:
                    page.get_by_role("button", name="Download patch").click()
                self.assertTrue(download.value.suggested_filename.endswith(".patch"))
                page.get_by_role("button", name="Follow up").click()
                expect(page.locator("#follow-up-status")).to_contain_text("saved snapshot")
                page.get_by_role("button", name="New chat").click()
                expect(page.locator("#follow-up-status")).to_be_hidden()
                self.assertEqual((agent.repo / "counter.py").read_text().splitlines()[-1], "    return 1")
                page.reload()
                expect(page.locator("#answer")).to_have_text("Patch ready for review.")
                page.set_viewport_size({"width": 390, "height": 780})
                self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
                page.locator("#select-model").click()
                page.locator("#manual").evaluate("d => d.open = true")
                page.locator("#provider").select_option("nvidia")
                page.locator("#close-settings").click()
                expect(page.locator("#consent")).to_be_visible()
                self.assertEqual(errors, [])
            finally:
                browser.close()


if __name__ == "__main__":
    unittest.main()
