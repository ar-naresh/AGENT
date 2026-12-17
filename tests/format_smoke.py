"""Exercise the small message renderer in real Chromium without a model."""
import os
from pathlib import Path
import unittest

from playwright.sync_api import expect, sync_playwright


class MessageBrowser(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        playwright = cls.enterClassContext(sync_playwright())
        cls.browser = playwright.chromium.launch(executable_path=os.environ.get("PAVILION_CHROMIUM"))
        cls.addClassCleanup(cls.browser.close)

    def setUp(self):
        self.page = self.browser.new_page()
        self.addCleanup(self.page.close)
        self.page.set_content('<div id="answer"></div>')
        self.page.add_script_tag(path=Path(__file__).resolve().parents[1] / "pavilion/web/format.js")

    def render(self, text):
        self.page.evaluate("s => renderMessage(document.getElementById('answer'), s)", text)

    def test_plain_greeting_and_replacement(self):
        plain = "Hi! வணக்கம். 2 * 3 * 4 and a_file_name."
        self.render("### Old\n- one")
        self.render(plain)
        self.assertEqual(self.page.locator("#answer").text_content(), plain)
        self.assertEqual(self.page.locator("#answer *").count(), 0)
        log = "## Log\n" * 2000
        self.render(log)
        self.assertEqual(self.page.locator("#answer").text_content(), log)
        self.assertEqual(self.page.locator("#answer *").count(), 0)

    def test_structured_reply(self):
        self.render("## Changes\n**Scope** and *details*\n- `main.py`\n- tests\n3. check\n4. review\n"
                    "| File | Status |\n| :--- | ---: |\n| a\\|b | **done** |\nAfter")
        expect(self.page.locator("h2")).to_have_text("Changes")
        expect(self.page.locator("p strong")).to_have_text("Scope")
        expect(self.page.locator("p em")).to_have_text("details")
        expect(self.page.locator("ul code")).to_have_text("main.py")
        expect(self.page.locator("ol")).to_have_attribute("start", "3")
        expect(self.page.locator("ol li")).to_have_text(["check", "review"])
        expect(self.page.locator("th")).to_have_text(["File", "Status"])
        expect(self.page.locator("td")).to_have_text(["a|b", "done"])
        expect(self.page.locator("p").last).to_have_text("After")

    def test_inert_markup_and_exact_copy(self):
        requests = []
        self.page.on("request", lambda request: requests.append(request.url))
        self.page.route("**/*", lambda route: route.abort())
        self.page.evaluate("""Object.defineProperty(navigator, 'clipboard', {
            value: {writeText: async value => { window.copied = value; }}
        })""")
        markup = '<img src="https://example.invalid/pixel"><script>window.ran=true</script>'
        code = "  one < two\n\n" + markup
        self.render(f"{markup}\n[link](https://example.invalid)\n```html\n{code}\n```\n")
        self.assertEqual(self.page.locator("#answer img, #answer script, #answer a").count(), 0)
        self.assertEqual(self.page.locator("pre code").text_content(), code)
        self.page.get_by_role("button", name="Copy code").click()
        expect(self.page.locator(".code-bar button")).to_have_text("Copied")
        self.assertEqual(self.page.evaluate("window.copied"), code)
        self.assertFalse(self.page.evaluate("window.ran"))
        self.assertFalse(requests)
