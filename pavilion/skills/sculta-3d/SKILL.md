---
name: sculta-3d
description: Create, verify, render, and export watertight 3D models with Sculta.
---

Use Sculta 3D tools (`sculta_spec`, `sculta_eval`, `sculta_inspect`, or configured `sculta` MCP tools) when the user requests 3D geometry, CAD parts, assemblies, meshes, or `.glb`/`.stl`/`.obj`/`.step`/`.3mf`/`.svg` exports.

Guidelines:
- If unsure of exact Sculta-Pipe syntax or flags (`deform`, `curves`, `uv`, `normals`, `remesh`, `scene`), call `sculta_spec` before guessing.
- Prefer `sculta_eval` with `strict=true` to guarantee watertight manifold geometry and clean booleans. Request `outputs` filenames only (single-segment names like `gear.glb`, `part.stl`) — DEMON exports them into the isolated run models directory and automatically renders a preview PNG.
- Pass `scene=true` when the script defines multiple named parts so all parts render and export together.
- Verify exported binary meshes with `sculta_inspect` when precision tolerances, dimensions, or component counts matter.
- Respect the user's exact units (`mm`, `cm`, `m`, `in`) and report any manifold/lint warnings honestly without claiming unsaved exports.

