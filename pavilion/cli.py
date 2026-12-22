"""PavilionAgent command-line entry point."""
from __future__ import annotations

import argparse
import json
from hashlib import sha256
import os
from pathlib import Path
import shlex
import sys
import threading
import webbrowser

from .agent import Agent, RunError
from .compare import compare
from .resources import ResourceCatalog
from .plugins import PluginCatalog
from .qa import browser_origin
from .excel import update_workbook
from .server import serve
from .projects import home_repository, state_lock
from .voice import Transcriber
from .workspace import WorkspaceError, git, repository


def demo_repository(directory: Path) -> Path:
    directory = directory.resolve()
    repo = directory / "project"
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    with state_lock(directory):
        if repo.exists():
            if not (repo / ".pavilion-demo").is_file() or repository(repo) != repo:
                raise RunError("Demo project path already exists. Choose another --directory.")
            return repo
        repo.mkdir()
        git(repo, "init", "--quiet")
        (repo / ".pavilion-demo").write_text("PavilionAgent demonstration fixture.\n", encoding="utf-8")
        (repo / "counter.py").write_text("def count():\n    return 1\n", encoding="utf-8")
        (repo / "README.md").write_text(
            "# Counter demo\n\nUse this sample repository to try a PavilionAgent run.\n",
            encoding="utf-8",
        )
        git(repo, "add", ".")
        git(repo, "-c", "user.name=Pavilion Demo", "-c", "user.email=pavilion@example.test", "commit", "-qm", "Create demo fixture")
        return repo


def run_desktop(server, url: str) -> None:
    try:
        import webview
    except ImportError:
        raise RunError("Install the optional desktop dependency or use --open for the browser.") from None
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        webview.create_window("DEMON · PavilionAgent", url, width=1280, height=840, min_size=(410, 590))
        webview.start()
    finally:
        server.shutdown()
        thread.join(5)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="pavilion")
    sub = parser.add_subparsers(dest="command", required=True)
    app = sub.add_parser("serve", help="Start the local review workspace.")
    app.add_argument("--repo", type=Path, required=True, help="Trusted Git repository with a committed HEAD.")
    app.add_argument("--port", type=int, default=8765)
    app.add_argument("--state", type=Path)
    app.add_argument("--local-model-port", type=int, help="Port of a trusted loopback OpenAI-compatible model server.")
    app.add_argument("--browser-origin", help="One approved HTTPS site origin for isolated browser checks.")
    app.add_argument("--qa-post-path", action="append", default=[], help="Approve one exact same-origin POST path for loopback browser QA.")
    app.add_argument("--qa-port", type=int, help="Loopback port of your development server for browser QA.")
    app.add_argument("--voice-cli", type=Path, help="Path to a local whisper.cpp whisper-cli executable.")
    app.add_argument("--voice-model", type=Path, help="Path to a multilingual whisper.cpp model.")
    app.add_argument("--mcp-config", type=Path, help="JSON mapping of trusted MCP resource server names to command arrays.")
    app.add_argument("--screen-control", action="store_true", help="Enable a user-confirmed click in a chosen Windows window.")
    app.add_argument("--full-computer-control", action="store_true", help="Enable reviewed input and screenshots across the visible Windows desktop.")
    app.add_argument("--browser", action="store_true", help="Enable a persistent Chromium browser profile for agent web work.")
    app.add_argument("--chrome-cdp", help="Attach browser tools to an existing Chrome DevTools endpoint, such as http://127.0.0.1:9222.")
    app.add_argument("--desktop", action="store_true", help="Use the optional native desktop window.")
    app.add_argument("--open", action="store_true", help="Open the local browser.")
    app.add_argument("--check-argv", nargs=argparse.REMAINDER, help="Trusted check command and arguments. Must be last.")
    demo = sub.add_parser("demo", help="Open the offline demo with a small Git fixture.")
    demo.add_argument("--port", type=int, default=8765)
    demo.add_argument("--directory", type=Path, default=Path.home() / ".pavilion" / "demo")
    demo.add_argument("--desktop", action="store_true", help="Use the optional native desktop window.")
    demo.add_argument("--full-computer-control", action="store_true")
    demo.add_argument("--browser", action="store_true", help="Enable a persistent Chromium browser profile for agent web work.")
    demo.add_argument("--chrome-cdp")
    demo.add_argument("--open", action="store_true")
    home = sub.add_parser("home", help="Start Chat with Open folder and no demo files.")
    home.add_argument("--port", type=int, default=8765)
    home.add_argument("--directory", type=Path, default=Path.home() / ".pavilion" / "home")
    home.add_argument("--screen-control", action="store_true")
    home.add_argument("--full-computer-control", action="store_true")
    home.add_argument("--browser", action="store_true", help="Enable a persistent Chromium browser profile for agent web work.")
    home.add_argument("--chrome-cdp")
    home.add_argument("--desktop", action="store_true")
    home.add_argument("--open", action="store_true")
    home.add_argument("--local-model-port", type=int)
    home.add_argument("--mcp-config", type=Path, help="JSON mapping of trusted MCP server names to command arrays.")
    excel = sub.add_parser("excel", help="Append validated incident CSV rows to a workbook copy.")
    excel.add_argument("--workbook", type=Path, required=True)
    excel.add_argument("--csv", type=Path, required=True)
    excel.add_argument("--output", type=Path, required=True)
    excel.add_argument("--sheet")
    benchmark = sub.add_parser("compare", help="Score independent paired outcomes from a CSV.")
    benchmark.add_argument("--csv", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "compare":
            print(json.dumps(compare(args.csv), indent=2))
            return 0
        if args.command == "excel":
            count = update_workbook(args.workbook, args.csv, args.output, args.sheet)
            print(f"Added {count} incident rows to {args.output}.")
            return 0
        if args.command in {"demo", "home"}:
            args.repo = demo_repository(args.directory) if args.command == "demo" else home_repository(args.directory)
            args.state = args.directory / "state"
            args.check_argv = None
            if args.command == "demo":
                args.local_model_port = None
            args.qa_port = None
            args.qa_post_path = []
            args.browser_origin = None
            args.voice_cli = args.voice_model = None
            if args.command == "demo":
                args.mcp_config = None
            args.screen_control = getattr(args, "screen_control", False)
        if not 0 <= args.port <= 65535:
            parser.error("--port must be between 0 and 65535.")
        if args.local_model_port is not None and not 1 <= args.local_model_port <= 65535:
            parser.error("--local-model-port must be between 1 and 65535.")
        if args.browser_origin and args.qa_port:
            parser.error("Choose one browser target with --qa-port or --browser-origin.")
        browser_target = browser_origin(args.browser_origin) if args.browser_origin else args.qa_port
        if args.qa_port is not None and (not 1 <= args.qa_port <= 65535 or args.qa_port == args.port):
            parser.error("--qa-port must be a separate valid port.")
        if bool(args.voice_cli) != bool(args.voice_model):
            parser.error("Set both --voice-cli and --voice-model for speech input.")
        voice = Transcriber(args.voice_cli.resolve(), args.voice_model.resolve()) if args.voice_cli else None
        if voice and (not voice.executable.is_file() or not voice.model.is_file()):
            parser.error("The whisper.cpp executable and model must be existing files.")
        repo = repository(args.repo)
        resources = ResourceCatalog(args.mcp_config, extra_files=PluginCatalog(repo).mcp_files()) if args.mcp_config else None
        repo_id = sha256(os.fsencode(repo)).hexdigest()[:16]
        state = (args.state or (Path.home() / ".pavilion" / repo_id)).resolve()
        if state.is_relative_to(repo):
            parser.error("Use a state folder outside the selected repository.")
        if args.check_argv:
            print(f"Agent-authorized local check: {shlex.join(args.check_argv)}", flush=True)
        with state_lock(state):
            agent = Agent(repo, state, args.check_argv, args.local_model_port, qa_port=browser_target, qa_post_paths=tuple(args.qa_post_path), voice=voice, resources=resources, desktop=args.screen_control or args.full_computer_control, full_computer=args.full_computer_control, browser=args.browser, chrome_cdp=args.chrome_cdp)
            with serve(agent, args.port, kind="git" if args.command == "serve" else args.command) as server:
                url = f"http://127.0.0.1:{server.server_port}"
                print(f"PavilionAgent running at {url}", flush=True)
                if args.open and not args.desktop:
                    webbrowser.open(url)
                agent.start_scheduler()
                try:
                    if args.desktop:
                        run_desktop(server, url)
                    else:
                        server.serve_forever()
                except KeyboardInterrupt:
                    pass
                finally:
                    agent.shutdown()
        return 0
    except (RunError, WorkspaceError, OSError, ValueError, KeyError) as exc:
        print(f"PavilionAgent: {exc}", file=sys.stderr)
        return 1
