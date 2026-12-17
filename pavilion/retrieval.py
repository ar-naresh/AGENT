"""On-demand, local repository lookup. No service, model or persistent source index."""
from __future__ import annotations

import io
import json
from pathlib import PurePosixPath
import re
import unicodedata

from .workspace import MAX_FILE_BYTES, Workspace, WorkspaceError, git_bytes


MAX_CANDIDATES = 64
MAX_SOURCE_BYTES = 1_500_000
MAX_REPLY_BYTES = 3_072
MAX_RESULTS = 6
STOP_WORDS = frozenset(
    "the a an to on at for i by and or of in with how where what why which is are does do can "
    "please find show explain me this that code file project repository function method class "
    "implement implementation defined definition fix bug issue error change add update".split()
)
CAMEL = re.compile(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")
DECLARATION = re.compile(
    r"\b(?:class|interface|enum|struct|def|function|fn|func|type|const|let|var|record|trait)\s+\*?([^\s({=<:,;]+)"
    r"|^\s*([\w$]+)\s*(?:=(?!=)|\([^)]*\)\s*\{)"
)


def _parts(text: str) -> list[str]:
    # Preserve combining marks (including Tamil vowels) and split snake_case / HTTPClient.
    value = unicodedata.normalize("NFKC", text)
    if value.isascii():
        return re.findall(r"[a-z0-9]+", CAMEL.sub(" ", value).lower())
    return "".join(
        char if char.isalnum() or unicodedata.category(char).startswith("M") else " "
        for char in CAMEL.sub(" ", value).casefold()
    ).split()


def _terms(query: str) -> tuple[str, ...]:
    if not isinstance(query, str) or not 1 <= len(query) <= 512:
        raise WorkspaceError("Give a short question, path or identifier (1–512 characters).")
    words = list(dict.fromkeys(_parts(query)))
    if not words:
        raise WorkspaceError("Include a keyword, path or identifier.")
    useful = [word for word in words if word not in STOP_WORDS and len(word) > 1]
    return tuple((useful or words)[:10])


def _weight(words: list[str], terms: tuple[str, ...]) -> int:
    hits = set(words).intersection(terms)
    return sum(2 + min(6, len(word)) for word in hits)


def _candidates(workspace: Workspace, terms: tuple[str, ...]) -> list[tuple[str, int]]:
    paths = workspace.list_files()
    ranks = {}
    for name in paths:
        path = PurePosixPath(name)
        ranks[name] = _weight(_parts(path.stem), terms) * 2 + _weight(_parts(name), terms)
    # On large projects, shortlist literal content hits before reading full files.
    # Git emits names only. The normal file policy still decides what may be returned.
    if len(paths) > MAX_CANDIDATES:
        args = ["--literal-pathspecs", "grep", "--threads=1", "-z", "-l", "-I", "-i", "-F"]
        for term in terms:
            args.extend(("-e", term))
        if workspace.revision:
            args.append(workspace.revision)
        args.append("--")
        remaining = 20_000  # leave room for Windows argument quoting and options
        for name in paths:
            remaining -= len(name.encode("utf-8")) + 4
            if remaining < 0:
                break
            args.append(name)
        if args[-1] != "--":
            names = git_bytes(workspace.root, *args, allow_empty=True).decode("utf-8", "replace")
            prefix = f"{workspace.revision}:" if workspace.revision else ""
            for name in names.split("\0"):
                name = name.removeprefix(prefix)
                if name in ranks:
                    ranks[name] += 1
    ordered = sorted(paths, key=lambda name: (-ranks[name], name.count("/"), name))
    # Filename-only matches require actual query terms, not just a Git substring hit.
    return [(name, ranks[name] if ranks[name] > 1 else 0) for name in ordered[:MAX_CANDIDATES]]


def _snapshot_texts(workspace: Workspace, names: list[str]):
    # Two Git invocations per snapshot lookup, independent of the number of hits.
    # Use only immutable blob IDs of eligible regular files from this revision.
    ids = [workspace._snapshot_ids[name] for name in names]
    manifest = git_bytes(workspace.root, "cat-file", "--batch-check", payload=("\n".join(ids) + "\n").encode())
    selected = []
    remaining = MAX_SOURCE_BYTES
    for name, oid, row in zip(names, ids, manifest.splitlines(), strict=True):
        actual, kind, size = row.split()
        if actual.decode() != oid or kind != b"blob":
            raise WorkspaceError("Snapshot lookup returned an unexpected object.")
        if 0 <= int(size) <= min(MAX_FILE_BYTES, remaining):
            remaining -= int(size)
            selected.append((name, oid, row, int(size)))
    if not selected:
        return
    request = "".join(oid + "\n" for _, oid, _, _ in selected)
    stream = io.BytesIO(git_bytes(workspace.root, "cat-file", "--batch", payload=request.encode()))
    for name, _, row, size in selected:
        if stream.readline() != row + b"\n":
            raise WorkspaceError("Snapshot changed while looking up context.")
        raw = stream.read(size)
        if len(raw) != size or stream.read(1) != b"\n":
            raise WorkspaceError("Incomplete snapshot during context lookup.")
        try:
            yield name, workspace._decode_text(raw)
        except WorkspaceError:
            continue


def _texts(workspace: Workspace, names: list[str]):
    if not names:
        return
    if workspace.revision:
        yield from _snapshot_texts(workspace, names)
        return
    remaining = MAX_SOURCE_BYTES
    for name in names:
        try:
            path = workspace._path(name)
            # Limit actual bytes even if the file grows between stat and read.
            if path.stat().st_size > remaining:
                continue
            with path.open("rb") as stream:
                raw = stream.read(min(MAX_FILE_BYTES + 1, remaining))
                remaining -= len(raw)
                if stream.tell() != path.stat().st_size:
                    continue
            yield name, workspace._decode_text(raw)
        except (WorkspaceError, OSError):
            continue


def find_context(workspace: Workspace, query: str) -> dict:
    terms = _terms(query)
    candidates = dict(_candidates(workspace, terms))
    ranked = []
    scanned = 0
    partial = False
    for name, text in _texts(workspace, list(candidates)):
        scanned += 1
        path_score = candidates[name]
        best = 0
        match = None
        for number, line in enumerate(text.splitlines(), 1):
            if number > 5_000:
                partial = True
                break
            if len(line) > 1024:
                partial = True
                line = line[:1024]
            folded = unicodedata.normalize("NFKC", line).casefold()
            if not any(term in folded for term in terms):
                continue
            weight = _weight(_parts(line), terms)
            if not weight:
                continue
            declaration = DECLARATION.search(line)
            defined = _weight(_parts(declaration[1] or declaration[2]), terms) if declaration else 0
            score = weight + defined * 4
            if score > best:
                best = score
                kind = "definition" if defined else "reference"
                start = max(0, min(folded.index(t) for t in terms if t in folded) - 60)
                match = {"path": name, "line": number, "text": line[start:start + 200].strip(), "kind": kind}
        if match or path_score:
            match = match or {"path": name, "line": 1, "text": "", "kind": "path"}
            ranked.append((best + path_score, match))

    result = {"matches": [], "scanned": scanned, "partial": partial or scanned < len(workspace.tracked)}
    for _, match in sorted(ranked, key=lambda item: (-item[0], item[1]["path"])):
        result["matches"].append(match)
        if len(json.dumps(result, ensure_ascii=False).encode()) > MAX_REPLY_BYTES:
            result["matches"].pop()
            result["partial"] = True
        if len(result["matches"]) == MAX_RESULTS:
            break
    if len(ranked) > len(result["matches"]):
        result["partial"] = True
    return result
