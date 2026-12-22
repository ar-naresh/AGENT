"""Discovery of Codex-compatible local plugins and skills.

Pavilion does not execute plugin code implicitly. It discovers manifests, loads
their Markdown skills, and exposes MCP configuration files to the existing
explicitly configured MCP client.
"""
from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path


@dataclass(frozen=True)
class Plugin:
    name: str
    root: Path
    manifest: dict

    @property
    def description(self) -> str:
        value = self.manifest.get("description", "")
        return value[:500] if isinstance(value, str) else ""

    @property
    def skills_root(self) -> Path:
        configured = self.manifest.get("skills", "skills")
        if not isinstance(configured, str):
            configured = "skills"
        path = (self.root / configured).resolve()
        return path if path.is_relative_to(self.root) else self.root / "skills"

    def skill_files(self) -> list[Path]:
        root = self.skills_root
        if not root.is_dir():
            return []
        return sorted(path for path in root.rglob("SKILL.md") if path.is_file())[:200]

    def mcp_files(self) -> list[Path]:
        candidates = [self.root / ".mcp.json", self.root / "mcp.json"]
        return [path for path in candidates if path.is_file()]


_GLOBAL_PLUGIN_CACHE: dict[Path, list[Plugin]] = {}


class PluginCatalog:
    """Find local Codex plugin manifests without importing plugin code."""

    def __init__(self, project: Path | None = None) -> None:
        self.project = project.resolve() if project else None
        self.plugins = self._discover()
        self._skills: dict[str, Path] = {}
        self._plugin_for_skill: dict[str, str] = {}
        self._index_skills()

    def _roots(self) -> list[Path]:
        roots = []
        if self.project:
            roots.extend((self.project / name for name in (".codex/plugins", ".pavilion/plugins", "plugins")))
            roots.extend((self.project / name for name in (".codex/skills", ".pavilion/skills")))
        home = Path.home()
        roots.extend((home / name for name in (".agents/plugins", "plugins", ".codex/plugins", ".codex/skills")))
        return [path for path in roots if path.is_dir()]

    def _discover(self) -> list[Plugin]:
        found: dict[Path, Plugin] = {}
        global_root = (Path.home() / ".codex" / "plugins").resolve()
        global_plugins = _GLOBAL_PLUGIN_CACHE.get(global_root)
        if global_plugins is None and global_root.is_dir():
            global_plugins = self._scan_roots([global_root])
            _GLOBAL_PLUGIN_CACHE[global_root] = global_plugins
        for plugin in global_plugins or []:
            found[plugin.root] = plugin
        local_roots = [path for path in self._roots() if path.resolve() != global_root]
        for plugin in self._scan_roots(local_roots):
            found[plugin.root] = plugin
        return sorted(found.values(), key=lambda item: (item.name, str(item.root)))

    @staticmethod
    def _scan_roots(roots: list[Path]) -> list[Plugin]:
        found: dict[Path, Plugin] = {}
        for root in roots:
            if root.name == "skills":
                continue
            manifests = []
            direct = root / ".codex-plugin" / "plugin.json"
            if direct.is_file():
                manifests.append(direct)
            try:
                manifests.extend(root.rglob(".codex-plugin/plugin.json"))
            except OSError:
                continue
            for manifest_path in manifests[:300]:
                try:
                    data = json.loads(manifest_path.read_text(encoding="utf-8"))
                    name = data.get("name")
                    if not isinstance(name, str) or not name or len(name) > 80:
                        continue
                    plugin_root = manifest_path.parent.parent.resolve()
                    found[plugin_root] = Plugin(name, plugin_root, data)
                except (OSError, ValueError, TypeError):
                    continue
        return list(found.values())

    def _index_skills(self) -> None:
        builtin = Path(__file__).with_name("skills")
        for path in builtin.glob("*/SKILL.md"):
            self._skills[path.parent.name] = path
            self._plugin_for_skill[path.parent.name] = "pavilion"
        for root in self._roots():
            if root.name == "skills":
                for path in root.glob("*/SKILL.md"):
                    self._skills.setdefault(path.parent.name, path)
                    self._plugin_for_skill.setdefault(path.parent.name, "local")
        for plugin in self.plugins:
            for path in plugin.skill_files():
                name = path.parent.name
                if name and name not in self._skills:
                    self._skills[name] = path
                    self._plugin_for_skill[name] = plugin.name

    @property
    def skill_names(self) -> tuple[str, ...]:
        return tuple(sorted(self._skills))

    def has_skill(self, name: str) -> bool:
        return name in self._skills

    def guidance(self, name: str) -> str:
        path = self._skills.get(name)
        if not path:
            raise KeyError(name)
        return path.read_text(encoding="utf-8")[:40_000]

    def mcp_files(self) -> list[Path]:
        files: list[Path] = []
        if self.project:
            files.extend(path for path in (self.project / ".mcp.json", self.project / ".codex" / ".mcp.json") if path.is_file())
        for plugin in self.plugins:
            files.extend(plugin.mcp_files())
        return list(dict.fromkeys(files))

    def list(self) -> list[dict]:
        return [
            {"name": plugin.name, "description": plugin.description, "root": str(plugin.root),
             "skills": len(plugin.skill_files()), "mcp": bool(plugin.mcp_files())}
            for plugin in self.plugins
        ]
