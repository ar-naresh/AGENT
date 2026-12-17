from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest import TestCase
from playwright.sync_api import sync_playwright, expect
from pavilion.agent import Agent
from pavilion.projects import home_repository
from pavilion.server import serve


class HomeBrowser(TestCase):
    def test_greeting_and_local_folder(self):
        with TemporaryDirectory() as tmp, sync_playwright() as pw:
            root = Path(tmp)
            folder = root / "My project"
            folder.mkdir()
            (folder / "example.py").write_text("print(1)")
            agent = Agent(home_repository(root / "home"), root / "home/state")
            with serve(agent, 0, kind="home") as server:
                Thread(target=server.serve_forever, daemon=True).start()
                browser = pw.chromium.launch()
                try:
                    page = browser.new_page(viewport={"width": 1280, "height": 800})
                    page.set_default_timeout(6000)
                    errors = []
                    page.on("pageerror", lambda e: errors.append(str(e)))
                    page.goto(f"http://127.0.0.1:{server.server_port}")
                    expect(page.locator("#repository")).to_have_text("Open folder")
                    expect(page.locator("#mode")).to_have_value("chat")
                    page.locator("#prompt").fill("hi hi")
                    page.locator("#prompt").press("Enter")
                    expect(page.locator("#answer")).to_have_text("Hi! How can I help?")
                    for name in ["details", "activity", "voice", "run-status", "follow-up", "usage"]:
                        expect(page.locator("#" + name)).to_be_hidden()
                    self.assertFalse((agent.state / "worktrees").exists())
                    page.locator("#open-folder").click()
                    page.locator("#folder-path").fill(str(folder))
                    page.locator("#open-project").click()
                    expect(page.locator("#repository")).to_have_text(folder.name)
                    expect(page.locator("#mode")).to_have_value("auto")
                    page.set_viewport_size({"width": 390, "height": 800})
                    # Slash command palette works in the composer without manual mode dropdown click.
                    page.locator("#prompt").fill("/")
                    expect(page.locator("#slash-menu")).to_be_visible()
                    page.locator("#prompt").press("Escape")
                    expect(page.locator("#slash-menu")).to_be_hidden()
                    page.locator("#prompt").fill("hi hi")
                    page.locator("#prompt").press("Enter")
                    expect(page.locator("#answer")).to_have_text("Hi! How can I help?")
                    expect(page.locator("#details")).to_be_hidden()
                    if agent.sculta:
                        page.locator("#sculta-panel summary").click()
                        page.locator("#sculta-code").fill("box(1,1,1) | bevel(top_rim, 0.05)")
                        page.locator("#sculta-export").fill("demo.stl")
                        page.locator("#sculta-run").click()
                        expect(page.locator("#sculta-image")).to_be_visible(timeout=15000)
                        expect(page.locator("#sculta-links button")).to_have_text("Download demo.stl")
                    self.assertFalse((folder / ".git").exists())
                    self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
                    self.assertEqual(errors, [])
                finally:
                    browser.close()
                    server.shutdown()
                    agent.shutdown()
