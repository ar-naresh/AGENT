"""Loopback-only UI served with a per-process request token."""
from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import secrets
import shlex
from urllib.parse import parse_qs, urlsplit
import uuid

from .agent import Agent, CONTEXT_PROFILES, RUN_ID, RunError, SKILLS
from .provider import DEFAULT_MODEL, ProviderError
from .connections import ConnectedModel, PRESETS
from .projects import ProjectSession, pick_folder
from .sculta import MIME_TYPES, SCULTA_OUTPUT, ScultaError
from .voice import LocalWhisperTranscriber, MAX_WAV, MAX_SPEECH_TEXT, PARADEE_VOICES, ParadeeOutput


WEB = Path(__file__).with_name("web")
JOB_PATH = re.compile(r"^/api/jobs/([a-f0-9]{32})/cancel$")
RUN_PATH = re.compile(r"^/api/runs/([a-f0-9]{32})(?:/(stop|patch|apply))?$")
MODEL_PATH = re.compile(r"^/api/models/([a-f0-9]{32}|workbench)/([A-Za-z0-9][A-Za-z0-9._-]{0,63})$")
MAX_REQUEST = 180_000


def serve(agent: Agent, port: int, *, kind: str = "git") -> ThreadingHTTPServer:
    from threading import Lock

    from .listener import Listener
    listener = Listener()
    projects = ProjectSession(agent, kind, agent.state.parent / "projects")
    picking = Lock()
    transcribing = Lock()
    playback = ParadeeOutput.configured()
    browser_checks = Lock()
    sculta_lock = Lock()
    trial_lock = Lock()
    tested = {}
    assets = {
        "/": ("index.html", "text/html; charset=utf-8"),
        "/assistant.js": ("assistant.js", "text/javascript; charset=utf-8"),
        "/app.js": ("app.js", "text/javascript; charset=utf-8"),
        "/format.js": ("format.js", "text/javascript; charset=utf-8"),
        "/connect.js": ("connect.js", "text/javascript; charset=utf-8"),
        "/voice.js": ("voice.js", "text/javascript; charset=utf-8"),
        "/audio-processor.js": ("audio-processor.js", "text/javascript; charset=utf-8"),
        "/style.css": ("style.css", "text/css; charset=utf-8"),
    }

    class Handler(BaseHTTPRequestHandler):
        def setup(self) -> None:
            super().setup()
            self.connection.settimeout(10)

        def log_message(self, _format: str, *args: object) -> None:
            return

        def _send(self, status: int, data: bytes, mime: str) -> None:
            self.send_response(status)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Permissions-Policy", "microphone=(self), display-capture=(self)")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data: blob:; "
                "connect-src 'self'; media-src 'self' blob:; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
            )
            self.end_headers()
            self.wfile.write(data)

        def _json(self, status: int, data: dict) -> None:
            self._send(status, json.dumps(data, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

        def _allowed(self, api: bool, token: str) -> bool:
            host = f"127.0.0.1:{self.server.server_port}"
            origin = self.headers.get("Origin")
            if self.headers.get("Host") != host or origin not in (None, f"http://{host}"):
                self._json(403, {"error": "Open the app at the displayed local address."})
                return False
            if api and not secrets.compare_digest(self.headers.get("X-Pavilion-Token", ""), token):
                self._json(403, {"error": "Reload PavilionAgent to refresh your session."})
                return False
            return True

        def _body(self, maximum: int) -> bytes:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= maximum:
                raise RunError("Request size is invalid.")
            data = self.rfile.read(size)
            if len(data) != size:
                raise RunError("Request ended early.")
            return data

        def do_GET(self) -> None:
            project = projects.current
            agent = project.agent
            url = urlsplit(self.path)
            path = url.path
            if not self._allowed(path.startswith("/api/"), project.token):
                return
            if path in assets:
                name, mime = assets[path]
                data = (WEB / name).read_bytes()
                if path == "/":
                    data = data.replace(b"__PAVILION_TOKEN__", project.token.encode("ascii"))
                self._send(200, data, mime)
                return
            if path == "/api/info":
                paradee_voices = {}
                if playback:
                    avail = getattr(playback, "available_voices", None)
                    custom = avail() if callable(avail) else None
                    paradee_voices = custom if isinstance(custom, dict) else PARADEE_VOICES
                has_voice_input = agent.voice is not None or LocalWhisperTranscriber.configured() is not None
                self._json(200, {
                    **project.info(), "model": DEFAULT_MODEL, "checks": bool(agent.check_command),
                    "check_command": shlex.join(agent.check_command) if agent.check_command else "",
                    "paradee": paradee_voices, "speech_limit": MAX_SPEECH_TEXT,
                    "skills": list(agent.skill_names), "plugins": agent.plugin_list, "local": agent.local_port is not None,
                    "profiles": list(CONTEXT_PROFILES), "microphone": has_voice_input, "windows_voice": os.name == "nt", "qa": bool(agent.qa_port), "desktop": agent.desktop.available, "full_computer": agent.desktop.full_computer, "browser": agent.browser is not None, "chrome_takeover": bool(agent.browser and agent.browser.cdp_url), "browser_target": agent.qa_port,
                    "sculta": agent.sculta.version() if agent.sculta else "",
                })
                return
            if path == "/api/connections":
                self._json(200, {
                    "tested": dict(tested),
                    "connections": agent.connections.list(),
                    "presets": [{"id": key, "title": value.title, "endpoint": value.url, "protocol": value.protocol, "auth": value.auth}
                                for key, value in PRESETS.items()],
                })
                return
            if path == "/api/memory":
                self._json(200, {"note": agent.store.workspace_note()})
                return
            if path == "/api/mcp":
                self._json(200, {"servers": agent.resources.list()})
                return
            if path == "/api/jobs":
                self._json(200, {"jobs": agent.store.list_jobs()})
                return
            if path == "/api/runs":
                query = parse_qs(url.query).get("query", [""])[0][:180]
                self._json(200, {"runs": agent.store.list(query), "active": agent.run_id is not None})
                return
            model_match = MODEL_PATH.fullmatch(path)
            if model_match:
                bucket, filename = model_match.groups()
                if SCULTA_OUTPUT.fullmatch(filename):
                    base_dir = (agent.state / "models" / bucket).resolve()
                    target = (base_dir / filename).resolve()
                    if target.is_relative_to(base_dir) and target.is_file():
                        self._send(200, target.read_bytes(), MIME_TYPES.get(target.suffix.lower(), "application/octet-stream"))
                        return
            match = RUN_PATH.fullmatch(path)
            if path.startswith("/api/screenshots/"):
                identifier = path.rsplit("/", 1)[-1]
                if RUN_ID.fullmatch(identifier):
                    try:
                        image = (agent.state / "screenshots" / f"{identifier}.png").read_bytes()
                    except FileNotFoundError:
                        pass
                    else:
                        self._send(200, image, "image/png")
                        return
            if match and match.group(2) != "stop":
                try:
                    run = agent.store.get(match.group(1))
                    if match.group(2) == "patch":
                        self._send(200, agent.patch_for(run), "text/plain; charset=utf-8")
                    else:
                        if run.get("parent_id") and parse_qs(url.query).get("history") == ["1"]:
                            run["previous"] = agent.store.recent_messages(run["parent_id"])[::-1]
                        self._json(200, run)
                except RunError as exc:
                    self._json(404, {"error": str(exc)})
                return
            self._json(404, {"error": "Page not found."})

        def do_POST(self) -> None:
            project = projects.current
            if not self._allowed(True, project.token):
                return
            try:
                with projects.action(project):
                    self._post(project)
            except RunError as exc:
                self._json(409, {"error": str(exc)})

        def _post(self, project) -> None:
            agent = project.agent
            path = urlsplit(self.path).path
            model_match = MODEL_PATH.fullmatch(path)
            if model_match:
                bucket, filename = model_match.groups()
                if SCULTA_OUTPUT.fullmatch(filename):
                    base_dir = (agent.state / "models" / bucket).resolve()
                    target = (base_dir / filename).resolve()
                    if target.is_relative_to(base_dir) and target.is_file():
                        self._send(200, target.read_bytes(), MIME_TYPES.get(target.suffix.lower(), "application/octet-stream"))
                        return
            match = RUN_PATH.fullmatch(path)
            cancel_job = JOB_PATH.fullmatch(path)
            try:
                if cancel_job:
                    if not agent.store.set_job_status(cancel_job.group(1), "cancelled"):
                        raise RunError("Only a waiting job can be cancelled.")
                    self._json(200, {"status": "cancelled"})
                    return
                if match and match.group(2) == "stop":
                    agent.stop(match.group(1))
                    self._json(202, {"status": "stopping"})
                    return
                if match and match.group(2) == "apply":
                    if self.headers.get_content_type() != "application/json":
                        raise RunError("Use a JSON request.")
                    data = json.loads(self._body(MAX_REQUEST))
                    if not isinstance(data, dict):
                        raise RunError("Request must be an object.")
                    self._json(200, projects.apply_patch(project, match.group(1), approved=data.get("approved") is True))
                    return
                if path == "/api/voice":
                    voice_input = agent.voice or LocalWhisperTranscriber.configured()
                    if not voice_input or self.headers.get_content_type() not in {"audio/wav", "audio/wave"}:
                        raise RunError("Local speech input requires the configured Whisper adapter and WAV audio.")
                    audio = self._body(MAX_WAV)
                    language = parse_qs(urlsplit(self.path).query).get("language", ["auto"])[0]
                    if not transcribing.acquire(blocking=False):
                        raise RunError("Another recording is being transcribed.")
                    try:
                        if hasattr(voice_input, "transcribe_info"):
                            self._json(200, voice_input.transcribe_info(audio, language))
                        else:
                            self._json(200, {"transcript": voice_input.transcribe(audio, language)})
                    finally:
                        transcribing.release()
                    return
                if path not in {
                    "/api/projects/pick", "/api/projects/open", "/api/check-command", "/api/sculta",
                    "/api/runs", "/api/browser", "/api/jobs", "/api/connections", "/api/connections/test", "/api/mini", "/api/connections/models",
                    "/api/connections/remove", "/api/mcp", "/api/mcp/action", "/api/mcp/remove",
                    "/api/listen", "/api/desktop/plan", "/api/desktop/draft", "/api/desktop/stop", "/api/desktop/open", "/api/desktop/bind", "/api/desktop/click", "/api/memory", "/api/speech", "/api/steer",
                }:
                    self._json(404, {"error": "Page not found."})
                    return
                if self.headers.get_content_type() != "application/json":
                    raise RunError("Use a JSON request.")
                data = json.loads(self._body(MAX_REQUEST))
                if not isinstance(data, dict):
                    raise RunError("Request must be an object.")
                if path == "/api/projects/pick":
                    if not picking.acquire(False):
                        raise RunError("The folder picker is already open.")
                    try:
                        self._json(200, {"path": pick_folder()})
                    finally:
                        picking.release()
                    return
                if path == "/api/projects/open":
                    try:
                        opened = projects.switch(project, data.get("path"))
                    except (OSError, RuntimeError):
                        raise RunError("Unable to open the local folder. Check its path and permissions.") from None
                    self._json(200, opened.info())
                    return
                if path == "/api/steer":
                    agent.steer(data.get("run"), data.get("text"))
                    self._json(202, {"queued": True})
                    return
                if path == "/api/speech":
                    if playback is None:
                        raise RunError("Local Paradee output is disabled.")
                    if not transcribing.acquire(blocking=False):
                        raise RunError("Local speech is busy. Try again shortly.")
                    try:
                        audio = playback.synthesize(data.get("text"), data.get("voice"))
                    finally:
                        transcribing.release()
                    self._send(200, audio, "audio/wav")
                    return
                if path == "/api/connections":
                    self._json(201, agent.connections.add(data).metadata())
                    return
                if path == "/api/connections/remove":
                    agent.connections.remove(data.get("id", ""))
                    tested.pop(data.get("id", ""), None)
                    self._json(200, {"removed": True})
                    return
                if path == "/api/connections/models":
                    from .connections import discover_models
                    self._json(200, {"models": discover_models(agent.connections.get(data.get("id")))})
                    return
                if path == "/api/connections/test":
                    name = data.get("model")
                    if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}", name):
                        raise RunError("Enter a valid model ID.")
                    adapter = ConnectedModel(name, agent.connections.get(data.get("id", "")))
                    adapter.complete([{"role": "system", "content": "Reply briefly."}, {"role": "user", "content": "Reply with OK."}], [])
                    tested[data["id"]] = name
                    self._json(200, {"connected": True})
                    return
                if path == "/api/mini":
                    from .trials import run
                    identifier = data.get("id")
                    entry = agent.connections.get(identifier)
                    model = tested.get(identifier)
                    if not model or model != data.get("model") or not entry.tools or data.get("approved") is not True:
                        raise RunError("Test a tool-enabled model and approve the two trials.")
                    if not trial_lock.acquire(False):
                        raise RunError("A benchmark is already running.")
                    try:
                        folder = agent.state / "mini" / secrets.token_hex(8)
                        scores = list(run(folder, None, model, connections=agent.connections,
                                          connection=identifier, auto=data.get("autoModel") is True))
                        self._json(200, {"folder": str(folder), "scores": scores})
                    finally:
                        trial_lock.release()
                    return
                if path == "/api/memory":
                    agent.store.save_workspace_note(data.get("note"))
                    self._json(200, {"saved": True})
                    return
                if path == "/api/mcp":
                    agent.resources.add_remote(data.get("name"), data.get("transport"), data.get("url"), data.get("token", ""))
                    self._json(201, {"connected": True})
                    return
                if path == "/api/mcp/remove":
                    name = data.get("name")
                    if not isinstance(name, str):
                        raise RunError("Choose a server to remove.")
                    agent.resources.remove(name)
                    self._json(200, {"removed": True})
                    return
                if path == "/api/mcp/action":
                    action = data.get("action", "discover")
                    if action == "tool" and data.get("approved") is not True:
                        raise RunError("Confirm the selected MCP tool call.")
                    self._json(200, agent.resources.request(
                        data.get("server"), data.get("uri"), action=action, item=data.get("item", ""), arguments=data.get("arguments"),
                    ))
                    return
                if path == "/api/listen":
                    self._json(200, listener.action(data))
                    return
                if path == "/api/desktop/plan":
                    try:
                        self._json(200, agent.desktop.run_plan(data.get("script"), data.get("binding"), data.get("approved")))
                    except ValueError as exc:
                        self._json(400, {"error": str(exc)[:350], "report": agent.desktop.last_report})
                    return
                if path == "/api/desktop/draft":
                    if not agent.desktop.available:
                        raise RunError("Windows pointer control is disabled.")
                    meta = agent.desktop.target_meta or {}
                    draft = agent.desktop.draft_from_steps(
                        data.get("steps"),
                        meta.get("width"),
                        meta.get("height"),
                        normalized=data.get("normalized", True) is True,
                    )
                    self._json(200, draft)
                    return
                if path == "/api/desktop/stop":
                    self._json(200, agent.desktop.stop_plan())
                    return
                if path == "/api/desktop/open":
                    self._json(200, agent.desktop.launch(data.get("app"), data.get("approved")))
                    return
                if path == "/api/desktop/bind":
                    self._json(200, agent.desktop.bind())
                    return
                if path == "/api/desktop/click":
                    self._json(200, agent.desktop.click(data.get("x"), data.get("y"), data.get("approved") is True, data.get("action", "click"), data.get("text", "")))
                    return
                if path == "/api/browser":
                    width, height = data.get("width"), data.get("height")
                    if type(width) is not int or type(height) is not int:
                        raise RunError("Provide integer viewport dimensions.")
                    if not browser_checks.acquire(blocking=False):
                        raise RunError("Another browser check is running.")
                    try:
                        self._json(200, agent.inspect("", data.get("path"), width, height, data.get("steps")))
                    finally:
                        browser_checks.release()
                    return
                if path == "/api/jobs":
                    if project.kind == "home":
                        raise RunError("Open a folder before scheduling a project plan.")
                    provider = data.get("provider")
                    if not isinstance(provider, str):
                        raise RunError("Choose a supported provider.")
                    job = agent.schedule(
                        data.get("prompt"), provider, data.get("model", DEFAULT_MODEL),
                        data.get("minutes"), data.get("skill", "auto"),
                    )
                    self._json(202, {"id": job})
                    return
                if path == "/api/check-command":
                    argv = agent.set_check_command(data.get("command"), approved=data.get("approved") is True)
                    self._json(200, {"checks": bool(argv), "check_command": shlex.join(argv) if argv else ""})
                    return
                if path == "/api/sculta":
                    if not agent.sculta:
                        raise RunError("Sculta 3D engine is unavailable.")
                    if not sculta_lock.acquire(blocking=False):
                        raise RunError("Another Sculta 3D render is running.")
                    try:
                        evidence = uuid.uuid4().hex
                        preview = agent.state / "screenshots" / f"{evidence}.png"
                        try:
                            out = agent.sculta.eval(
                                data.get("code"),
                                agent.state / "models" / "workbench",
                                outputs=data.get("outputs") or [],
                                preview_path=preview,
                                unit=data.get("unit", "m"),
                                dialect=data.get("dialect", "pipe"),
                                strict=data.get("strict", True) is True,
                                scene=data.get("scene", False) is True,
                                view=data.get("view", "quad"),
                            )
                        except ScultaError as exc:
                            raise RunError(str(exc)) from None
                        if out.get("preview_created"):
                            out["screenshot"] = evidence
                        self._json(200, out)
                    finally:
                        sculta_lock.release()
                    return
                mode = data.get("mode", "auto")
                provider = data.get("provider", "demo")
                if not isinstance(mode, str) or not isinstance(provider, str):
                    raise RunError("Mode and provider must be text.")
                if project.kind == "home" and mode not in ("chat", "auto"):
                    raise RunError("Open a folder for project work or switch to Auto / Chat.")
                run_id = agent.start(
                    data.get("prompt"), mode, provider,
                    data.get("model", DEFAULT_MODEL), data.get("cloudAllowed") is True, data.get("skill", "auto"),
                    data.get("parent"), data.get("profile", "balanced"), connection=data.get("connection", ""), image=data.get("image", ""),
                    use_memory=data.get("useMemory") is True, options=data.get("options"),
                )
                self._json(202, {"id": run_id, "mode": agent.store.get(run_id)["mode"]})
            except (RunError, ProviderError, ValueError, TimeoutError) as exc:
                self._json(400, {"error": str(exc)[:350]})

    class ProjectServer(ThreadingHTTPServer):
        def server_close(self):
            super().server_close()
            listener.close()
            projects.close()

    server = ProjectServer(("127.0.0.1", port), Handler)
    server.daemon_threads = True
    return server
