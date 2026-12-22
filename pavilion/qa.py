"""Browser QA for a launcher-selected origin."""
from __future__ import annotations

import os
import re
from pathlib import Path
from urllib.parse import urlsplit


class QAError(ValueError):
    pass


class BrowserSession:
    """Persistent-profile browser automation for ordinary web work.

    Each operation opens the same Chromium profile, so cookies and local
    storage survive between agent calls without exposing the user's existing
    Chrome profile.
    """

    def __init__(self, profile: Path, cdp_url: str | None = None) -> None:
        self.profile = profile.resolve()
        self.profile.mkdir(parents=True, exist_ok=True)
        self.cdp_url = cdp_url or os.getenv("PAVILION_CHROME_CDP_URL") or "http://127.0.0.1:9222"

    @staticmethod
    def _validate_url(url: str) -> str:
        if not isinstance(url, str) or not 1 <= len(url) <= 4096:
            raise QAError("Enter an http, https or file URL.")
        parts = urlsplit(url)
        if parts.scheme not in {"http", "https", "file"} or not parts.netloc and parts.scheme != "file":
            raise QAError("Use a complete http, https or file URL.")
        if any(ord(char) < 32 for char in url) or "\\" in url:
            raise QAError("The browser URL contains invalid characters.")
        return url

    def _run(self, url: str | None, width: int, height: int, actions: list[dict] | None, destination: Path | None) -> dict:
        try:
            from playwright.sync_api import Error, sync_playwright
        except ImportError:
            raise QAError("Install PavilionAgent's browser extra and a Playwright Chromium build.") from None
        if type(width) is not int or type(height) is not int or not 320 <= width <= 1920 or not 300 <= height <= 1440:
            raise QAError("Select a viewport from 320x300 through 1920x1440.")
        steps = validate_steps(actions)
        if url:
            url = self._validate_url(url)
        try:
            with sync_playwright() as playwright:
                browser = None
                context = None
                owns_context = False
                if self.cdp_url:
                    try:
                        browser = playwright.chromium.connect_over_cdp(self.cdp_url)
                        if browser.contexts:
                            context = browser.contexts[0]
                        else:
                            context = browser.new_context(
                                viewport={"width": width, "height": height}, accept_downloads=True,
                            )
                            owns_context = True
                    except Error:
                        browser = None
                        context = None
                if context is None:
                    context = playwright.chromium.launch_persistent_context(
                        str(self.profile),
                        executable_path=os.getenv("PAVILION_CHROMIUM") or None,
                        headless=os.getenv("PAVILION_BROWSER_HEADFUL") != "1",
                        viewport={"width": width, "height": height},
                        accept_downloads=True,
                    )
                    owns_context = True
                try:
                    page = context.pages[-1] if context.pages else context.new_page()
                    page.set_viewport_size({"width": width, "height": height})
                    if url:
                        page.goto(url, wait_until="domcontentloaded", timeout=15_000)
                    completed = [perform(page, step, allow_private=True) for step in steps]
                    visible = page.locator("body").inner_text(timeout=5_000)[:20_000]
                    links = page.locator("a").evaluate_all(
                        "items => items.slice(0, 80).map(item => ({text: (item.innerText || '').trim().slice(0, 180), href: item.href}))"
                    )
                    if destination:
                        destination.parent.mkdir(parents=True, exist_ok=True)
                        page.screenshot(path=str(destination), animations="disabled", full_page=False)
                    return {
                        "url": page.url,
                        "title": page.title()[:200],
                        "text": visible,
                        "links": links,
                        "steps": completed,
                    }
                finally:
                    if owns_context:
                        context.close()
        except (Error, OSError, ValueError) as exc:
            raise QAError(f"Browser operation failed: {str(exc)[:300]}") from None

    def open(self, url: str, width: int = 1280, height: int = 800, destination: Path | None = None) -> dict:
        return self._run(url, width, height, [], destination)

    def read(self, url: str | None = None, width: int = 1280, height: int = 800) -> dict:
        return self._run(url, width, height, [], None)

    def act(self, url: str | None, steps: list[dict], width: int = 1280, height: int = 800, destination: Path | None = None) -> dict:
        return self._run(url, width, height, steps, destination)


def browser_origin(value: str) -> str:
    try:
        address = urlsplit(value)
        port = address.port
    except (TypeError, ValueError):
        raise QAError("Enter a valid HTTPS site origin.") from None
    if (
        address.scheme != "https" or not address.hostname or address.username or address.password
        or address.path not in ("", "/") or address.query or address.fragment or (port is not None and not 1 <= port <= 65535)
        or any(char.isspace() or char == "\\" for char in value)
    ):
        raise QAError("Use an HTTPS origin without a path, credentials or query.")
    return "https://" + address.netloc.lower().removesuffix(":443")


def validated_post_paths(target: int | str | None, paths: tuple[str, ...]) -> frozenset[str]:
    paths = frozenset(paths)
    if paths and (
        type(target) is not int or len(paths) > 12
        or any(not re.fullmatch(r"/[a-zA-Z0-9_/-]{1,180}", path) or path.startswith("//") for path in paths)
    ):
        raise QAError("Approve exact POST paths only on a configured loopback QA port.")
    return paths


def inspect_page(
    port: int | str, path: str, destination: Path, width: int, height: int, actions: list[dict] | None = None,
    *, post_paths: tuple[str, ...] | frozenset[str] = (),
) -> dict:
    try:
        from playwright.sync_api import Error, sync_playwright
    except ImportError:
        raise QAError("Install PavilionAgent's browser extra and a Playwright Chromium build.") from None

    if not isinstance(path, str) or not path.startswith("/") or path.startswith("//") or len(path) > 500:
        raise QAError("Use a relative web path beginning with one slash.")
    parts = urlsplit(path)
    if parts.scheme or parts.netloc or "\\" in path or any(ord(char) < 32 for char in path):
        raise QAError("The page must be within the configured development server.")
    if not (320 <= width <= 1920 and 300 <= height <= 1440):
        raise QAError("Select a viewport from 320×300 through 1920×1440.")

    steps = validate_steps(actions)
    origin = f"http://127.0.0.1:{port}" if isinstance(port, int) else browser_origin(port)
    approved = urlsplit(origin)
    allowed_posts = validated_post_paths(port, post_paths)
    errors = []
    failures = []
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=os.getenv("PAVILION_CHROMIUM"))
            try:
                context = browser.new_context(
                    viewport={"width": width, "height": height}, service_workers="block",
                    accept_downloads=False,
                )

                def route_request(route) -> None:
                    request = route.request
                    target = urlsplit(request.url)
                    method_allowed = request.method in {"GET", "HEAD"} or (
                        request.method == "POST" and target.path in allowed_posts and not target.query
                    )
                    if (target.scheme, target.netloc) == (approved.scheme, approved.netloc) and method_allowed:
                        response = route.fetch(max_redirects=0, timeout=5000)
                        if 300 <= response.status < 400 and response.headers.get("location"):
                            route.fulfill(status=409, body="This browser check stops at redirects.")
                        else:
                            route.fulfill(response=response)
                    else:
                        route.abort()

                context.route("**/*", route_request)
                # A QA run collects evidence from one configured origin and does not open a socket.
                context.route_web_socket("**/*", lambda connection: connection.close())
                page = context.new_page()

                def record_error(error) -> None:
                    if len(errors) < 15:
                        errors.append(str(error)[:250])

                def record_response(response) -> None:
                    if response.status >= 400 and len(failures) < 15:
                        failures.append({"path": urlsplit(response.url).path[:250], "status": response.status})

                page.on("pageerror", record_error)
                page.on("response", record_response)
                response = page.goto(origin + path, wait_until="domcontentloaded", timeout=8000)
                completed = []
                for action in steps:
                    completed.append(perform(page, action))
                page.screenshot(path=str(destination), timeout=5000, animations="disabled")
                return {
                    "status": response.status if response else None,
                    "title": page.title()[:160],
                    "headings": [item.strip()[:180] for item in page.get_by_role("heading").all_text_contents()[:12]],
                    "page_errors": errors, "failed_responses": failures,
                    "horizontal_overflow": page.evaluate("document.documentElement.scrollWidth > innerWidth"),
                    "viewport": [width, height], "steps": completed,
                }
            finally:
                browser.close()
    except (Error, OSError, AttributeError):
        destination.unlink(missing_ok=True)
        raise QAError("Browser QA could not finish. Verify Chromium and the development server.") from None


def validate_steps(actions: list[dict] | None) -> list[dict]:
    if actions is None:
        return []
    if not isinstance(actions, list) or len(actions) > 8:
        raise QAError("Use at most eight browser actions.")
    roles = {"button", "link", "checkbox", "textbox", "combobox", "tab", "radio", "heading", "dialog", "status"}
    for step in actions:
        if not isinstance(step, dict) or step.get("action") not in ("click", "fill", "press", "assert", "wait_text"):
            raise QAError("Use click, fill, press, assert or wait_text steps.")
        action, name, role = step["action"], step.get("name"), step.get("role")
        if action == "wait_text":
            value = step.get("value")
            if not isinstance(value, str) or not 1 <= len(value.strip()) <= 180:
                raise QAError("Enter the visible text to wait for.")
            continue
        if not isinstance(name, str) or not 1 <= len(name) <= 140 or not isinstance(role, str) or role not in roles:
            raise QAError("Each browser step needs a supported accessible role and a name.")
        value = step.get("value", "")
        if not isinstance(value, str) or len(value) > 500:
            raise QAError("Browser step values are limited to 500 characters.")
        if action == "press" and value not in {"Tab", "Escape", "Space", "ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight"}:
            raise QAError("Choose a navigation key for a press step.")
    return actions


def perform(page, step: dict, *, allow_private: bool = False) -> str:
    action = step["action"]
    if action == "wait_text":
        text = step["value"]
        page.get_by_text(re.compile(re.escape(text), re.IGNORECASE)).first.wait_for(state="visible", timeout=8000)
        return f"Observed visible text · {text}"
    target = page.get_by_role(step["role"], name=step["name"], exact=True)
    if action == "click":
        target.click(timeout=4000)
    elif action == "fill":
        private = target.evaluate(
            "(e) => e.type === 'password' || /password|one-time-code|cc-/.test(e.autocomplete || '')",
            timeout=2000,
        )
        if private and not allow_private:
            raise QAError("Enter credentials directly in your own browser.")
        target.fill(step.get("value", ""), timeout=4000)
    elif action == "press":
        target.press(step["value"], timeout=4000)
    else:
        target.wait_for(state="visible", timeout=4000)
    return f"{action} · {step['role']} · {step['name']}"
