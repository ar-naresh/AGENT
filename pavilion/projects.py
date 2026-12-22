"""Trusted local folder selection and per-project session isolation."""
from __future__ import annotations

from contextlib import contextmanager, ExitStack
from dataclasses import dataclass, field
from hashlib import sha256
import os
from pathlib import Path
import secrets
import stat
import subprocess
import sys
import tempfile
import threading

from .agent import Agent, RunError
from .workspace import MAX_FILE_BYTES, MAX_FILES, Workspace, WorkspaceError, eligible, git, git_bytes, repository


@contextmanager
def state_lock(state: Path):
    state.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (state / "server.lock").open("a+b") as stream:
        stream.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise RunError("A server is already using this state folder.") from None
        yield


def pick_folder() -> str:
    """Keep Tk on a dedicated process's main thread, separate from HTTP handlers."""
    if os.name != "nt":
        raise RunError("Paste the absolute path to your local folder.")
    script = """
import sys
from tkinter import Tk, filedialog
window = Tk()
window.withdraw()
window.attributes("-topmost", True)
folder = filedialog.askdirectory(parent=window, title="Open project in PavilionAgent", mustexist=True)
window.destroy()
if folder:
    sys.stdout.buffer.write(folder.encode("utf-8"))
"""
    try:
        result = subprocess.run(
            [sys.executable, "-I", "-c", script], stdin=subprocess.DEVNULL,
            capture_output=True, timeout=180, check=True, creationflags=subprocess.CREATE_NO_WINDOW,
        )
        return os.path.normpath(result.stdout.decode()) if result.stdout else ""
    except (OSError, subprocess.SubprocessError, UnicodeError):
        raise RunError("Folder picker unavailable. Paste the local folder path instead.") from None


def project_path(value: str) -> Path:
    if not isinstance(value, str) or not value.strip() or len(value) > 4096 or "\0" in value:
        raise RunError("Enter a local project folder.")
    value = value.strip()
    if value.startswith('"') and value.endswith('"'):
        value = value[1:-1]
    path = Path(value)
    if not path.is_absolute() or value.startswith(("\\\\", "//")):
        raise RunError("Use a full local folder path.")
    if os.name == "nt":
        import ctypes
        if ctypes.windll.kernel32.GetDriveTypeW(path.anchor) == 4:
            raise RunError("Choose a local drive.")
    path = path.resolve(strict=True)
    if not path.is_dir() or path == path.parent or path == Path.home().resolve() or str(path).startswith("\\\\"):
        raise RunError("Select a project folder on a local drive.")
    if any(part.lower() in {".git", ".ssh", ".aws", ".codex", ".pavilion"} for part in path.parts):
        raise RunError("Choose a project outside private configuration and workspace state directories.")
    return path


def _init(repo: Path) -> None:
    if not (repo / ".git").is_dir():
        repo.mkdir(mode=0o700, parents=True, exist_ok=True)
        if any(repo.iterdir()):
            raise RunError("The internal project directory is not empty.")
        git(repo, "init", "--quiet")
        git(repo, "-c", "user.name=PavilionAgent", "-c", "user.email=local@example.invalid",
            "commit", "--allow-empty", "-qm", "Empty workspace")


def home_repository(directory: Path) -> Path:
    repo = directory / "empty"
    _init(repo)
    return repo


def _candidates(folder: Path, repo: Path):
    """Discard links and ignored paths before reading file contents."""
    candidates = []
    seen = 0
    pending = [folder]
    while pending:
        directory = pending.pop()
        with os.scandir(directory) as entries:
            for entry in entries:
                seen += 1
                if seen > 15000:
                    raise RunError("Too many entries. Choose a smaller folder or a committed Git project.")
                path = Path(entry.path)
                name = path.relative_to(folder).as_posix()
                if entry.name.startswith(".") or not eligible(name):
                    continue
                details = entry.stat(follow_symlinks=False)
                if stat.S_ISLNK(details.st_mode) or getattr(details, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                    continue
                if stat.S_ISDIR(details.st_mode):
                    if (entry.name.lower() not in {"build", "dist", "venv", "target"}
                            and not (path / ".git").exists()):
                        pending.append(path)
                    continue
                if not stat.S_ISREG(details.st_mode) or details.st_size > MAX_FILE_BYTES:
                    continue
                candidates.append(name)
    if not candidates:
        return
    ignored = git_bytes(repo, f"--work-tree={folder}", "check-ignore", "--no-index", "-z", "--stdin",
                        payload=("\0".join(candidates) + "\0").encode(), allow_empty=True)
    excluded = set(ignored.decode().split("\0"))
    yield from (name for name in candidates if name not in excluded)


def _copy_text(folder: Path, staging: Path, repo: Path) -> None:
    budget = 16 * 1024 * 1024
    count = 0
    for name in _candidates(folder, repo):
        path = folder / name
        # Windows' DirEntry.stat omits the link count. Check the path directly
        # and recheck the opened handle before reading.
        if path.stat(follow_symlinks=False).st_nlink != 1 or not path.resolve().is_relative_to(folder):
            continue
        with path.open("rb") as stream:
            if os.fstat(stream.fileno()).st_nlink != 1:
                continue
            data = stream.read(MAX_FILE_BYTES + 1)
        try:
            Workspace._decode_text(data)
        except WorkspaceError:
            continue
        budget -= len(data)
        count += 1
        if count > MAX_FILES or budget < 0:
            raise RunError("Project exceeds 1,500 files or 16 MiB of text. Open a smaller folder or use Git.")
        destination = staging / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        with destination.open("xb") as output:
            output.write(data)


def snapshot(folder: Path, state: Path) -> Path:
    # The private repository holds Git objects only. The user's directory is
    # never used as a writable work tree, and reopening refreshes the snapshot.
    repo = state / "snapshot"
    _init(repo)
    with tempfile.TemporaryDirectory(dir=state, prefix="import-") as temporary:
        staging = Path(temporary)
        _copy_text(folder, staging, repo)
        tree = f"--work-tree={staging}"
        git(repo, tree, "read-tree", "--empty")
        git(repo, tree, "add", "--all", "--", ".")
        if git(repo, tree, "diff", "--cached", "--name-only", "HEAD"):
            git(repo, tree, "-c", "user.name=PavilionAgent", "-c", "user.email=local@example.invalid",
                "commit", "-qm", "Refresh local text snapshot")
    return repo


@dataclass(frozen=True)
class Project:
    agent: Agent
    path: Path | None
    kind: str
    token: str = field(default_factory=lambda: secrets.token_urlsafe(32), repr=False)

    def info(self):
        return {"repository": self.path.name if self.path else "No folder",
                "projectPath": str(self.path) if self.path else "",
                "projectKind": self.kind, "picker": os.name == "nt"}


class ProjectSession:
    def __init__(self, initial: Agent, kind: str, directory: Path):
        if kind == "home":
            initial.has_project = False
        self.initial = Project(initial, None if kind == "home" else initial.repo, kind)
        self.current = self.initial
        self.directory = directory.resolve()
        self.lock = threading.Lock()
        self.open_state = ExitStack()
        self.pending = 0
        self.closed = False

    def apply_patch(self, project: Project, run_id: str, *, approved: bool = False) -> dict:
        if approved is not True:
            raise RunError("Confirm applying this patch to your local project.")
        agent = project.agent
        if project.kind == "home" or not project.path:
            raise RunError("Open a local project folder before applying a patch.")
        if project.kind == "git":
            return agent.apply_patch(run_id, approved=True)
        # Snapshot folder: apply cleanly in a temporary detached worktree, then sync eligible targets.
        from .agent import RUN_ID
        from .workspace import MAX_FILE_BYTES, create_worktree
        if not isinstance(run_id, str) or not RUN_ID.fullmatch(run_id):
            raise RunError("Select a valid completed run.")
        run = agent.store.get(run_id)
        patch = agent.patch_for(run)
        if not patch.strip():
            raise RunError("This run has no patch changes to apply.")
        root = project.path.resolve()
        with tempfile.TemporaryDirectory(dir=agent.state, prefix="apply-") as temporary:
            target = Path(temporary) / "work"
            wt = create_worktree(agent.repo, target, run["commit_hash"])
            git_bytes(wt.root, "apply", "--index", "--whitespace=nowarn", "-", payload=patch)
            wt.include_added_paths()
            entries = [
                row.split("\t", 1)
                for row in git(wt.root, "diff", "--name-status", "HEAD", "--").splitlines()
                if "\t" in row
            ]
            written = []
            for status_code, rel in entries:
                code = status_code[:1]
                if not eligible(rel) or "\\" in rel:
                    raise RunError(f"Refused unsafe path in patch: {rel}")
                dest = root
                for part in rel.split("/"):
                    dest = dest / part
                    try:
                        info = dest.lstat()
                        attrs = getattr(info, "st_file_attributes", 0)
                        if stat.S_ISLNK(info.st_mode) or attrs & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0):
                            raise RunError(f"Refused linked path in target folder: {rel}")
                    except FileNotFoundError:
                        continue
                if not dest.resolve().is_relative_to(root):
                    raise RunError(f"Path outside target folder: {rel}")
                if code == "D":
                    if dest.exists():
                        if dest.stat().st_nlink > 1:
                            raise RunError(f"Refused hard-linked target file: {rel}")
                        dest.unlink()
                else:
                    src = wt.root / rel
                    data = src.read_bytes()
                    if len(data) > MAX_FILE_BYTES:
                        raise RunError(f"Updated file exceeds limit: {rel}")
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    if dest.exists() and dest.stat().st_nlink > 1:
                        raise RunError(f"Refused hard-linked target file: {rel}")
                    fd, tmp_file = tempfile.mkstemp(prefix=".pavilion-", dir=dest.parent)
                    tmp_path = Path(tmp_file)
                    try:
                        with os.fdopen(fd, "wb") as stream:
                            stream.write(data)
                        os.replace(tmp_path, dest)
                    finally:
                        tmp_path.unlink(missing_ok=True)
                written.append(f"{code} {rel}")
        agent.store.event(run_id, "status", "Applied worktree patch to snapshot folder.")
        return {"applied": True, "files": written}

    @contextmanager
    def action(self, project):
        with self.lock:
            if self.closed or self.current is not project:
                raise RunError("The project changed. Reload the page.")
            self.pending += 1
        try:
            yield
        finally:
            with self.lock:
                self.pending -= 1

    def switch(self, project: Project, value: str) -> Project:
        with self.lock:
            old = project.agent
            if self.closed or project is not self.current or self.pending != 1 or old.run_id:
                raise RunError("Finish the active request before switching folders.")
            folder = project_path(value)
            for protected in (self.initial.agent.state, self.directory):
                if folder.is_relative_to(protected) or protected.is_relative_to(folder):
                    raise RunError("Choose a folder separate from the agent's state directory.")
            scheduled = old.scheduler is not None
            if scheduled:
                old.scheduler_stop.set()
                old.scheduler.join()
                old.scheduler = None
                old.scheduler_stop.clear()
            try:
                # A scheduled job may have started just before the scheduler stopped.
                if old.run_id:
                    raise RunError("Finish the active run before switching folders.")
                with ExitStack() as acquired:
                    if folder == self.initial.path:
                        new = Project(self.initial.agent, folder, self.initial.kind)
                    else:
                        key = sha256(os.fsencode(os.path.normcase(folder))).hexdigest()[:24]
                        state = self.directory / key
                        if state != old.state:
                            acquired.enter_context(state_lock(state))
                        if (folder / ".git").exists():
                            if repository(folder) != folder:
                                raise RunError("Choose the root of a trusted Git repository.")
                            if git_bytes(folder, "rev-parse", "--verify", "--quiet", "HEAD^{commit}", allow_empty=True):
                                repo, kind = folder, "git"
                            else:
                                repo, kind = snapshot(folder, state), "snapshot"
                        else:
                            repo, kind = snapshot(folder, state), "snapshot"
                        agent = Agent(
                            repo, state, local_port=old.local_port, voice=old.voice,
                            desktop=old.desktop.available, full_computer=old.desktop.full_computer,
                            browser=old.browser is not None,
                            chrome_cdp=old.browser.cdp_url if old.browser else None,
                            sculta=old.sculta,
                        )
                        agent.connections = old.connections
                        new = Project(agent, folder, kind)
                    if new.agent.state != old.state:
                        self.open_state.close()
                        self.open_state = acquired.pop_all()
                    self.current = new
                    return new
            finally:
                if scheduled:
                    self.current.agent.start_scheduler()

    def close(self):
        with self.lock:
            self.closed = True
            if self.current.agent is not self.initial.agent:
                self.current.agent.shutdown()
            self.open_state.close()
