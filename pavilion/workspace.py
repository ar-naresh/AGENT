"""Bounded Git and file operations for a trusted project."""
from __future__ import annotations

import os
from pathlib import Path
import re
import subprocess
import stat
import tempfile


MAX_FILES = 1500
MAX_FILE_BYTES = 256_000
MAX_EXCERPT = 12_000
EXCLUDED_DIRS = {".git", ".ssh", ".aws", ".codex", "node_modules", ".venv", "vendor", "__pycache__"}
EXCLUDED_NAMES = {"credentials.json", "secrets.json", "id_rsa", "id_ed25519"}
EXCLUDED_SUFFIXES = {".pem", ".key", ".p12", ".pfx", ".kdbx"}
WINDOWS_DEVICES = re.compile(r"^(con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\.|$)")
SECRET_MARKERS = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----|nvapi-[A-Za-z0-9_-]{15,}|gh[pousr]_[A-Za-z0-9]{20,}")


class WorkspaceError(ValueError):
    pass


class PatchConflict(WorkspaceError):
    pass


def git_bytes(workdir: Path, *args: str, allow_empty: bool = False, payload: bytes | None = None) -> bytes:
    env = {
        key: value for key, value in os.environ.items()
        if not key.startswith("GIT_")
    }
    env.update({"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1", "GIT_TERMINAL_PROMPT": "0"})
    try:
        result = subprocess.run(
            [
                "git", "--no-pager", "-c", f"core.hooksPath={os.devnull}",
                "-c", "core.fsmonitor=false",
                "-C", str(workdir), *args
            ],
            env=env, capture_output=True, check=False, timeout=20, input=payload,
        )
    except (OSError, subprocess.TimeoutExpired):
        raise WorkspaceError("Git could not start or did not finish.") from None
    if result.returncode and not (allow_empty and result.returncode == 1 and not result.stderr):
        detail = result.stderr.decode("utf-8", "replace").splitlines()
        raise WorkspaceError(detail[0][:500] if detail else "Git operation failed.")
    return result.stdout


def git(workdir: Path, *args: str) -> str:
    return git_bytes(workdir, *args).decode("utf-8", "replace")


def repository(path: Path) -> Path:
    path = path.resolve()
    if not path.is_dir():
        raise WorkspaceError("The repository folder does not exist.")
    return Path(git(path, "rev-parse", "--show-toplevel").strip()).resolve()


def create_worktree(repo: Path, target: Path, revision: str) -> "Workspace":
    target.parent.mkdir(parents=True, exist_ok=True)
    git(repo, "worktree", "add", "--detach", "--", str(target), revision)
    return Workspace(target)


def eligible(name: str) -> bool:
    parts = name.replace("\\", "/").lower().split("/")
    if any(
        part in EXCLUDED_DIRS or not part or part.endswith((".", " "))
        or any(character in part for character in '<>:"|?*')
        or any(ord(character) < 32 for character in part)
        or WINDOWS_DEVICES.match(part)
        for part in parts
    ):
        return False
    leaf = parts[-1]
    return (
        leaf not in EXCLUDED_NAMES
        and not leaf.startswith((".env", ".git"))
        and Path(leaf).suffix not in EXCLUDED_SUFFIXES
    )


class Workspace:
    def __init__(self, root: Path, revision: str | None = None) -> None:
        self.root = root.resolve()
        self.revision = revision
        commit = revision or "HEAD"
        entries = git(root, "ls-tree", "-rz", commit).split("\0")
        self.tracked = set()
        self._snapshot_ids: dict[str, str] = {}
        for entry in entries:
            metadata, separator, name = entry.partition("\t")
            mode = metadata.split(" ", 1)[0]
            if separator and mode in {"100644", "100755"} and eligible(name):
                self.tracked.add(name)
                if revision:
                    self._snapshot_ids[name] = metadata.rsplit(" ", 1)[-1]

    def include_added_paths(self) -> None:
        added = git(self.root, "diff", "--cached", "--name-only", "--diff-filter=A", "-z", "HEAD")
        self.tracked.update(name for name in added.split("\0") if name and eligible(name))

    def list_files(self) -> list[str]:
        return sorted(self.tracked)[:MAX_FILES]

    def find_context(self, query: str) -> dict:
        from .retrieval import find_context

        return find_context(self, query)

    def _resolve_file(self, name: str) -> Path:
        if not isinstance(name, str) or not eligible(name):
            raise WorkspaceError("Select an eligible project path.")
        logical = self.root
        for part in name.split("/"):
            logical = logical / part
            try:
                details = logical.lstat()
            except FileNotFoundError:
                continue
            attributes = getattr(details, "st_file_attributes", 0)
            if stat.S_ISLNK(details.st_mode) or attributes & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0):
                raise WorkspaceError("Linked paths are outside the file tool's scope.")
        if not logical.resolve().is_relative_to(self.root):
            raise WorkspaceError("File is outside the workspace.")
        return logical

    def _path(self, name: str) -> Path:
        if not isinstance(name, str) or name not in self.tracked:
            raise WorkspaceError("Select an eligible tracked file.")
        logical = self._resolve_file(name)
        if not logical.is_file():
            raise WorkspaceError("File is unavailable.")
        details = logical.stat()
        if details.st_nlink > 1:
            raise WorkspaceError("Hard-linked files are outside the file tool's scope.")
        if details.st_size > MAX_FILE_BYTES:
            raise WorkspaceError("File exceeds the size limit.")
        return logical

    def _text(self, name: str) -> str:
        if name not in self.tracked:
            raise WorkspaceError("Select an eligible tracked file.")
        if self.revision:
            blob = f"{self.revision}:{name}"
            size = int(git(self.root, "cat-file", "-s", blob).strip())
            if size > MAX_FILE_BYTES:
                raise WorkspaceError("File exceeds the size limit.")
            raw = git_bytes(self.root, "cat-file", "blob", blob)
        else:
            path = self._path(name)
            with path.open("rb") as stream:
                raw = stream.read(MAX_FILE_BYTES + 1)
        return self._decode_text(raw)

    @staticmethod
    def _decode_text(raw: bytes) -> str:
        if len(raw) > MAX_FILE_BYTES or b"\0" in raw:
            raise WorkspaceError("File is binary or exceeds the size limit.")
        try:
            value = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise WorkspaceError("Only UTF-8 text is supported.") from None
        if SECRET_MARKERS.search(value):
            raise WorkspaceError("File contains a recognized credential marker.")
        return value

    def named_sources(self, prompt: str) -> dict:
        """Only complete small files explicitly named in the request."""
        import re
        names = list(dict.fromkeys(re.findall(
            r"(?<![\w./\\-])[\w/-]+(?:\.[\w-]+)+(?![\w/\\-])", prompt)))
        if not 1 <= len(names) <= 4:
            return {}
        result = {}
        remaining = 3072
        for name in names:
            try:
                content = self._text(name)
            except (WorkspaceError, OSError, ValueError):
                return {}
            remaining -= len(content.encode("utf8"))
            if remaining < 0:
                return {}
            result[name] = content
        if re.search(r"\bfollow (?:the )?(?:referenced files|file references)\b", prompt, re.I):
            # Expand literal tracked references only for an explicit request.
            pending = list(result.values())
            while pending and len(result) < 12 and remaining > 0:
                for name in re.findall(r"(?<![\w./\\-])[\w/-]+(?:\.[\w-]+)+(?![\w/\\-])", pending.pop(0)):
                    if name in result or name not in self.tracked or len(result) >= 12:
                        continue
                    try:
                        text = self._text(name)
                    except (WorkspaceError, OSError, ValueError):
                        continue
                    size = len(text.encode("utf8"))
                    if size <= remaining:
                        result[name] = text
                        remaining -= size
                        pending.append(text)
        return result

    def read(self, name: str, start: int, end: int, *, numbered: bool = True) -> str:
        if type(start) is not int or type(end) is not int or not 1 <= start <= end <= start + 249:
            first = start if type(start) is int and start >= 1 else 1
            raise WorkspaceError(f"Use 1-based inclusive integers, up to 250 lines. Retry with start={first}, end={first + 249}.")
        lines = self._text(name).splitlines()
        if not numbered:
            return "\n".join(lines[start - 1:end])[:MAX_EXCERPT]
        return "\n".join(f"{i}: {line}" for i, line in enumerate(lines[start - 1:end], start))[:MAX_EXCERPT]

    def search(self, query: str) -> list[dict]:
        if not isinstance(query, str) or not 1 <= len(query) <= 160 or any(char in query for char in "\0\r\n"):
            raise WorkspaceError("Search text must contain 1–160 characters.")
        matches = []
        grep_args = ["grep", "-z", "-l", "-I", "-i", "-F", "-e", query]
        if self.revision:
            grep_args.append(self.revision)
        candidates = git_bytes(self.root, *grep_args, "--", allow_empty=True).decode("utf-8", "replace")
        names = {
            name.removeprefix(self.revision + ":") if self.revision else name
            for name in candidates.split("\0")
        }
        names &= self.tracked
        ranked = sorted(names, key=lambda name: (query.casefold() not in Path(name).name.casefold(), name.count("/"), name))
        for name in ranked[:350]:
            try:
                lines = self._text(name).splitlines()
            except (WorkspaceError, OSError):
                continue
            for i, line in enumerate(lines, 1):
                if query.casefold() in line.casefold():
                    matches.append({"path": name, "line": i, "text": line[:300]})
                    if len(matches) >= 30:
                        return matches
        return matches

    def create(self, name: str, content: str) -> None:
        if self.revision:
            raise WorkspaceError("The committed snapshot is read-only.")
        if not isinstance(name, str) or "\\" in name or not isinstance(content, str):
            raise WorkspaceError("Use a relative file path and a text body.")
        data = content.encode("utf-8")
        if len(data) > MAX_FILE_BYTES or SECRET_MARKERS.search(content):
            raise WorkspaceError("New file exceeds the content limit or contains a credential marker.")
        self._create_bytes(name, data)

    def save_png(self, name: str, data: bytes) -> None:
        if (
            not isinstance(name, str) or not name.lower().endswith(".png")
            or len(data) > 4_000_000 or not data.startswith(b"\x89PNG\r\n\x1a\n")
        ):
            raise WorkspaceError("Choose a new PNG file and a screenshot within the size limit.")
        self._create_bytes(name, data)

    def _create_bytes(self, name: str, data: bytes) -> None:
        if self.revision or "\\" in name:
            raise WorkspaceError("Choose a relative path in a writable worktree.")
        target = self._resolve_file(name)
        if not target.parent.exists():
            target.parent.mkdir(parents=True, exist_ok=True)
        elif not target.parent.is_dir():
            raise WorkspaceError("Parent path is not a directory.")
        with target.open("xb") as stream:
            stream.write(data)
        try:
            git(self.root, "add", "--intent-to-add", "--", name)
        except WorkspaceError:
            target.unlink(missing_ok=True)
            raise
        self.tracked.add(name)

    def write(self, name: str, content: str) -> str:
        """Create a new text file or atomically overwrite an existing eligible file."""
        if self.revision or "\\" in name or not isinstance(name, str) or not isinstance(content, str):
            raise WorkspaceError("Use a relative file path and text body in a writable worktree.")
        data = content.encode("utf-8")
        if len(data) > MAX_FILE_BYTES or SECRET_MARKERS.search(content):
            raise WorkspaceError("File exceeds the content limit or contains a credential marker.")
        if name in self.tracked:
            candidate = self._path(name)
            descriptor, temporary_name = tempfile.mkstemp(prefix=".pavilion-", dir=candidate.parent)
            temporary = Path(temporary_name)
            try:
                with os.fdopen(descriptor, "wb") as stream:
                    stream.write(data)
                temporary.chmod(candidate.stat().st_mode & 0o777)
                os.replace(temporary, candidate)
            finally:
                temporary.unlink(missing_ok=True)
            return "updated"
        self._create_bytes(name, data)
        return "created"

    def delete(self, name: str) -> None:
        """Delete an eligible tracked file from the writable worktree."""
        if self.revision or "\\" in name or not isinstance(name, str):
            raise WorkspaceError("Choose a relative path in a writable worktree.")
        candidate = self._path(name)
        candidate.unlink()
        git(self.root, "rm", "-f", "--cached", "--ignore-unmatch", "-q", "--", name)
        self.tracked.discard(name)

    def status_diff(self) -> dict:
        """Return changed files and a bounded diff against HEAD."""
        status_lines = [line for line in git(self.root, "status", "--porcelain", "-uall").splitlines() if line.strip()]
        diff = git_bytes(self.root, "diff", "--no-ext-diff", "--no-textconv", "HEAD", "--").decode("utf-8", "replace")
        return {
            "files": status_lines[:100],
            "diff": diff[:16_000] + ("\n[Diff truncated]" if len(diff) > 16_000 else ""),
        }

    def replace(self, name: str, old: str, new: str) -> None:
        if self.revision:
            raise WorkspaceError("The committed snapshot is read-only.")
        if not isinstance(old, str) or not isinstance(new, str) or not old or max(len(old), len(new)) > 20_000:
            raise WorkspaceError("Replace a nonempty block of up to 20,000 characters.")
        candidate = self._path(name)
        raw = candidate.read_bytes()
        original = self._text(name)
        old = old.replace("\r\n", "\n")
        new = new.replace("\r\n", "\n")
        normalized = original.replace("\r\n", "\n")
        if normalized.count(old) != 1:
            raise PatchConflict("The old text must occur exactly once. Use the raw current file content for old.")
        updated = normalized.replace(old, new, 1)
        if SECRET_MARKERS.search(updated):
            raise WorkspaceError("The proposed replacement contains a recognized credential marker.")
        if b"\r\n" in raw:
            updated = updated.replace("\n", "\r\n")
        encoding = "utf-8-sig" if raw.startswith(b"\xef\xbb\xbf") else "utf-8"
        encoded = updated.encode(encoding)
        if len(encoded) > MAX_FILE_BYTES:
            raise WorkspaceError("Replacement exceeds the file size limit.")
        descriptor, temporary_name = tempfile.mkstemp(prefix=".pavilion-", dir=candidate.parent)
        temporary = Path(temporary_name)
        try:
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(encoded)
            temporary.chmod(candidate.stat().st_mode & 0o777)
            if candidate.read_bytes() != raw:
                raise WorkspaceError("File changed during patch preparation. Read it again.")
            os.replace(temporary, candidate)
        finally:
            temporary.unlink(missing_ok=True)
