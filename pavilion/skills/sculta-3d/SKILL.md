---
name: sculta-3d
description: Create and inspect 3D models with the separately installed Sculta MCP server.
---

Use Sculta MCP tools only when the user requests 3D geometry, CAD, a mesh, or a supported model export. The configured MCP name is usually `sculta`. Discover that server's tools first. Follow its live input schema and Sculta-Pipe reference rather than guessing syntax. The MCP server is started per request, so do not expect geometry state to survive separate calls. Prefer one compact `eval` call with `strict: true` and `out` containing the requested files, then inspect the returned result. Treat dimensions and units from the user as authoritative. Report approximation or manifold warnings. Do not claim a model was saved unless the tool confirms its output path. Ask before overwriting an existing asset. Never use the modeling tools as authority to operate external systems.
