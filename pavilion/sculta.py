"""Headless Sculta pure-Rust 3D modeling engine integration."""
from __future__ import annotations

from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile


SCULTA_OUTPUT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}\.(?:glb|step|3mf|stl|obj|svg|blend|png)$", re.I)
SCULTA_UNITS = frozenset({"m", "cm", "mm", "um", "in", "ft"})
SCULTA_DIALECTS = frozenset({"pipe", "compact"})
SCULTA_VIEWS = frozenset({"quad", "front", "back", "right", "left", "top", "iso"})
SCULTA_PROFILES = frozenset({"general", "mechanical", "print"})
SCULTA_TOPICS = frozenset({"deform", "curves", "uv", "normals", "remesh", "scene"})
MIME_TYPES = {
    ".glb": "model/gltf-binary",
    ".stl": "model/stl",
    ".obj": "text/plain; charset=utf-8",
    ".step": "application/step",
    ".3mf": "model/3mf",
    ".svg": "image/svg+xml",
    ".blend": "application/octet-stream",
    ".png": "image/png",
}


class ScultaError(ValueError):
    pass


def _safe_env(temp_home: Path) -> dict[str, str]:
    keep = {
        "PATH", "PATHEXT", "SYSTEMROOT", "WINDIR", "TEMP", "TMP",
        "SYSTEMDRIVE", "PROCESSOR_ARCHITECTURE", "LANG", "LC_ALL",
    }
    env = {k: v for k, v in os.environ.items() if k.upper() in keep}
    env.update({"HOME": str(temp_home), "USERPROFILE": str(temp_home), "PYTHONUTF8": "1"})
    return env


@dataclass(frozen=True)
class ScultaEngine:
    executable: Path

    @classmethod
    def configured(cls, executable: Path | str | None = None) -> "ScultaEngine | None":
        if executable is not None:
            path = Path(executable)
            return cls(path) if path.is_file() else None
        override = os.environ.get("PAVILION_SCULTA")
        if override is not None:
            cleaned = override.strip()
            if cleaned.lower() in {"", "0", "false", "none", "off"}:
                return None
            path = Path(cleaned)
            return cls(path) if path.is_file() else None
        candidates: list[Path] = []
        which = shutil.which("sculta")
        if which:
            candidates.append(Path(which))
        if os.name == "nt":
            local_app = os.environ.get("LOCALAPPDATA")
            if local_app:
                candidates.append(Path(local_app) / "sculta" / "bin" / "sculta.exe")
        for candidate in candidates:
            if candidate.is_file():
                return cls(candidate)
        return None

    def _run(self, args: list[str], *, cwd: Path | None = None, stdin_text: str | None = None, timeout: int = 30) -> subprocess.CompletedProcess[str]:
        with tempfile.TemporaryDirectory(prefix="pavilion-sculta-") as sandbox:
            workdir = cwd if cwd else Path(sandbox)
            workdir.mkdir(parents=True, exist_ok=True)
            try:
                return subprocess.run(
                    [str(self.executable), *args],
                    cwd=workdir,
                    env=_safe_env(Path(sandbox)),
                    input=stdin_text,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    capture_output=True,
                    check=False,
                    timeout=timeout,
                    creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
                )
            except subprocess.TimeoutExpired:
                raise ScultaError(f"Sculta timed out after {timeout} seconds.") from None
            except OSError as exc:
                raise ScultaError(f"Failed to launch Sculta: {exc}") from None

    def version(self) -> str:
        proc = self._run(["--version"], timeout=6)
        if proc.returncode != 0:
            return ""
        return (proc.stdout or proc.stderr).strip()[:80]

    def spec(self, topic: str = "", *, dialect: str = "pipe") -> dict:
        if dialect not in SCULTA_DIALECTS:
            raise ScultaError("Dialect must be 'pipe' or 'compact'.")
        if topic and topic not in SCULTA_TOPICS:
            raise ScultaError("Unknown spec topic. Choose deform, curves, uv, normals, remesh, or scene.")
        args = ["spec", "--dialect", dialect]
        if topic:
            args.extend(["--topic", topic])
        proc = self._run(args, timeout=8)
        if proc.returncode != 0:
            raise ScultaError((proc.stderr or proc.stdout or "Failed to load Sculta spec.").strip()[:400])
        return {"dialect": dialect, "topic": topic or "overview", "spec": proc.stdout[:16_000]}

    def eval(
        self,
        code: str,
        out_dir: Path,
        *,
        outputs: list[str] | tuple[str, ...] = (),
        preview_path: Path | None = None,
        dialect: str = "pipe",
        unit: str = "m",
        strict: bool = True,
        critique: bool = True,
        scene: bool = False,
        view: str = "quad",
        size: int = 512,
        profile: str = "general",
    ) -> dict:
        if not isinstance(code, str) or not 1 <= len(code.strip()) <= 32_000:
            raise ScultaError("Provide a Sculta script of 1 to 32,000 characters.")
        if dialect not in SCULTA_DIALECTS:
            raise ScultaError("Dialect must be 'pipe' or 'compact'.")
        if unit not in SCULTA_UNITS:
            raise ScultaError("Unit must be one of m, cm, mm, um, in, or ft.")
        if view not in SCULTA_VIEWS:
            raise ScultaError("View must be one of quad, front, back, right, left, top, or iso.")
        if profile not in SCULTA_PROFILES:
            raise ScultaError("Profile must be general, mechanical, or print.")
        if type(size) is not int or not 128 <= size <= 1024:
            raise ScultaError("Preview size must be an integer between 128 and 1024.")
        if not isinstance(outputs, (list, tuple)) or len(outputs) > 8:
            raise ScultaError("Export up to 8 output files per call.")
        validated_outputs: list[str] = []
        for item in outputs:
            if not isinstance(item, str) or not SCULTA_OUTPUT.fullmatch(item.strip()):
                raise ScultaError("Output names must be simple filenames ending in .glb, .step, .3mf, .stl, .obj, .svg, .blend, or .png.")
            validated_outputs.append(item.strip())

        out_dir.mkdir(parents=True, exist_ok=True)
        args = [
            "eval", "--json", "--no-fs",
            "--dialect", dialect,
            "--unit", unit,
            "--strict" if strict else "--no-strict",
            "--view", view,
            "--size", str(size),
            "--profile", profile,
        ]
        if critique:
            args.append("--critique")
        if scene:
            args.append("--scene")
        for filename in validated_outputs:
            args.extend(["--out", str(out_dir / filename)])
        if preview_path is not None:
            preview_path.parent.mkdir(parents=True, exist_ok=True)
            args.extend(["--render", str(preview_path)])
        args.append("-")

        proc = self._run(args, cwd=out_dir, stdin_text=code, timeout=30)
        payload = {}
        if proc.stdout.strip():
            try:
                payload = json.loads(proc.stdout)
            except ValueError:
                payload = {}
        if proc.returncode != 0 or payload.get("ok") is False:
            detail = payload.get("error") or payload.get("text") or proc.stderr or proc.stdout or f"Sculta exited with {proc.returncode}."
            raise ScultaError(str(detail).strip()[:600])

        saved = [name for name in validated_outputs if (out_dir / name).is_file()]
        return {
            "ok": True,
            "elapsed_ms": payload.get("elapsed_ms"),
            "boolean_approximate": bool(payload.get("boolean_approximate")),
            "parts": payload.get("parts", {}),
            "warnings": payload.get("warnings", [])[:20],
            "diff": payload.get("diff", ""),
            "summary": str(payload.get("text", ""))[:4_000],
            "exported": saved,
            "preview_created": bool(preview_path and preview_path.is_file()),
        }

    def inspect(self, path: Path, *, unit: str = "m") -> dict:
        if unit not in SCULTA_UNITS:
            raise ScultaError("Unit must be one of m, cm, mm, um, in, or ft.")
        if path.suffix.lower() not in {".glb", ".obj", ".stl"}:
            raise ScultaError("Sculta inspect supports .glb, .obj, and .stl files.")
        if not path.is_file():
            raise ScultaError("Exported 3D file was not found.")
        proc = self._run(["inspect", "--json", "--unit", unit, str(path)], timeout=15)
        if proc.returncode != 0:
            raise ScultaError((proc.stderr or proc.stdout or "Failed to inspect 3D file.").strip()[:400])
        try:
            return json.loads(proc.stdout)
        except ValueError:
            return {"raw": proc.stdout[:4_000]}
