"""Inspect explicitly configured MCP servers over stdio, HTTP, or SSE."""
from __future__ import annotations

import asyncio
from contextlib import AsyncExitStack
from dataclasses import dataclass, field
import json
from pathlib import Path
import re
from threading import RLock

from .connections import validated_endpoint


class ResourceError(ValueError):
    pass


@dataclass(frozen=True)
class Transport:
    kind: str
    address: str = ""
    argv: tuple[str, ...] = ()
    token: str = field(default="", repr=False)


class ResourceCatalog:
    def __init__(self, file: Path | None = None, *, extra_files: list[Path] | tuple[Path, ...] = ()) -> None:
        self.servers: dict[str, Transport] = {}
        self.lock = RLock()
        sources = [file, *extra_files] if file else list(extra_files)
        for source_file in sources:
            self._load(source_file)

    def _load(self, file: Path | None) -> None:
        if not file:
            return
        try:
            source = json.loads(file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raise ResourceError(f"Unable to read MCP configuration: {file}") from None
        if isinstance(source, dict) and isinstance(source.get("mcpServers"), dict):
            source = source["mcpServers"]
        if not isinstance(source, dict):
            raise ResourceError("MCP configuration must be a named server object.")
        for name, config in source.items():
            if isinstance(config, list) and config and all(isinstance(arg, str) and arg and "\0" not in arg for arg in config):
                self._store(name, Transport("stdio", argv=tuple(config)))
            elif isinstance(config, dict):
                if isinstance(config.get("command"), str):
                    args = config.get("args", [])
                    if not isinstance(args, list) or not all(isinstance(arg, str) and arg for arg in args):
                        raise ResourceError("MCP stdio args must be a string array.")
                    self._store(name, Transport("stdio", argv=(config["command"], *args)))
                else:
                    self.add_remote(name, config.get("transport", "http"), config.get("url"), config.get("token", ""))
            else:
                raise ResourceError("Use a command array or a remote transport configuration.")

    def _store(self, name: str, transport: Transport) -> None:
        if not isinstance(name, str) or not re.fullmatch(r"[a-z0-9-]{1,48}", name):
            raise ResourceError("Server names use lowercase letters, digits and hyphens.")
        with self.lock:
            if name not in self.servers and len(self.servers) >= 12:
                raise ResourceError("Remove a connection before adding another server.")
            self.servers[name] = transport

    def add_remote(self, name: str, kind: str, url: str, token: str = "") -> None:
        if kind not in ("http", "sse"):
            raise ResourceError("Select Streamable HTTP or legacy SSE.")
        if not isinstance(token, str) or len(token) > 8192 or any(not 32 < ord(c) < 127 for c in token):
            raise ResourceError("The bearer token must fit on one line.")
        self._store(name, Transport(kind, validated_endpoint(url), token=token))

    def list(self) -> list[dict]:
        with self.lock:
            return [{"name": name, "transport": value.kind} for name, value in self.servers.items()]

    def remove(self, name: str) -> None:
        with self.lock:
            if name not in self.servers:
                raise ResourceError("Choose a configured MCP server.")
            self.servers.pop(name)

    def request(
        self, name: str, uri: str | None = None, *,
        action: str = "resources", item: str = "", arguments: dict | None = None,
    ) -> dict:
        with self.lock:
            transport = self.servers.get(name) if isinstance(name, str) else None
        if not transport:
            raise ResourceError("Choose a configured MCP server.")
        if uri is not None and (not isinstance(uri, str) or not uri or len(uri) > 800):
            raise ResourceError("Choose an advertised resource URI.")
        if not isinstance(item, str) or len(item) > 220 or action not in ("resources", "discover", "prompt", "tool"):
            raise ResourceError("Choose an advertised MCP item.")
        if arguments is not None and (not isinstance(arguments, dict) or len(json.dumps(arguments)) > 24_000):
            raise ResourceError("MCP arguments must be a JSON object below 24,000 characters.")
        result = asyncio.run(self._request(transport, uri, action, item, arguments or {}))
        if result is None:
            raise ResourceError("The requested item was not advertised by this server.")
        return result

    async def _request(self, transport, uri, action, item, arguments):
        try:
            from mcp import ClientSession, StdioServerParameters
            from mcp.client.stdio import stdio_client
            from mcp.client.sse import sse_client
            from mcp.client.streamable_http import streamable_http_client
            import httpx
        except ImportError:
            raise ResourceError("Install the optional PavilionAgent MCP dependency.") from None
        try:
            async with asyncio.timeout(16), AsyncExitStack() as stack:
                if transport.kind == "stdio":
                    configuration = StdioServerParameters(command=transport.argv[0], args=list(transport.argv[1:]))
                    read, write = await stack.enter_async_context(stdio_client(configuration))
                else:
                    headers = {"Authorization": f"Bearer {transport.token}"} if transport.token else {}
                    if transport.kind == "sse":
                        def local_client(headers=None, timeout=None, auth=None):
                            return httpx.AsyncClient(headers=headers, timeout=timeout, auth=auth, follow_redirects=False, trust_env=False)

                        read, write = await stack.enter_async_context(
                            sse_client(transport.address, headers=headers, httpx_client_factory=local_client)
                        )
                    else:
                        client = await stack.enter_async_context(httpx.AsyncClient(headers=headers, follow_redirects=False, timeout=10, trust_env=False))
                        read, write, _ = await stack.enter_async_context(streamable_http_client(transport.address, http_client=client))
                session = await stack.enter_async_context(ClientSession(read, write))
                info = await session.initialize()
                return await self._operation(session, info.capabilities, uri, action, item, arguments)
        except Exception:
            raise ResourceError("The MCP request failed or timed out. Check the server, credentials and transport.") from None

    async def _operation(self, session, capabilities, uri, action, item, arguments):
        from pydantic import AnyUrl

        if action in {"discover", "resources"}:
            resources = (await session.list_resources()).resources[:80] if capabilities.resources else []
            advertised = [{"uri": str(entry.uri), "name": entry.name[:130]} for entry in resources]
            if uri is not None:
                if uri not in {entry["uri"] for entry in advertised}:
                    return None
                contents = (await session.read_resource(AnyUrl(uri))).contents
                return {"text": "\n".join(entry.text[:12_000] for entry in contents[:8] if hasattr(entry, "text"))[:12_000]}
            result = {"resources": advertised}
            if action == "discover":
                tools = (await session.list_tools()).tools[:40] if capabilities.tools else []
                prompts = (await session.list_prompts()).prompts[:40] if capabilities.prompts else []
                result["tools"] = [
                    {"name": tool.name, "description": (tool.description or "")[:250], "schema": tool.inputSchema}
                    for tool in tools if len(json.dumps(tool.inputSchema)) <= 10_000
                ]
                result["prompts"] = [
                    {"name": prompt.name, "arguments": [argument.name for argument in (prompt.arguments or [])]}
                    for prompt in prompts
                ]
            return result
        if action == "prompt" and capabilities.prompts:
            prompts = (await session.list_prompts()).prompts
            if item not in {entry.name for entry in prompts} or any(not isinstance(value, str) for value in arguments.values()):
                return None
            prompt = await session.get_prompt(item, arguments)
            return {"text": "\n".join(message.content.text for message in prompt.messages if hasattr(message.content, "text"))[:12_000]}
        if action == "tool" and capabilities.tools:
            tools = (await session.list_tools()).tools
            if item not in {entry.name for entry in tools}:
                return None
            reply = await session.call_tool(item, arguments)
            return {
                "text": "\n".join(entry.text for entry in reply.content if hasattr(entry, "text"))[:12_000],
                "isError": bool(reply.isError),
            }
        return None
