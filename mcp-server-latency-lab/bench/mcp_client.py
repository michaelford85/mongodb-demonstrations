"""MCP client wrapper: stdio and streamable HTTP, cold and warm sessions.

Uses the official MCP Python SDK (`mcp` on PyPI):
- stdio:      mcp.client.stdio.stdio_client + StdioServerParameters
- HTTP:       mcp.client.streamable_http.streamablehttp_client
- session:    mcp.ClientSession

Cold mode starts a fresh server process, initializes the session, runs ONE
tool call, and tears down — timings are split into spawn (process launch),
initialize (MCP handshake + first MongoDB connect) and the tool call itself.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Optional

from .config import DEMO_ROOT, LabConfig, redact_uri

PRECONFIGURED_CONNECTION_ID = "preconfigured"

_READ_TOOLS_FALLBACK = [
    "find", "count", "explain", "collection-indexes", "collection-schema",
    "collection-storage-metadata", "db-metadata", "list-collections", "list-databases",
]


def _node_bin() -> str:
    node = shutil.which("node")
    if not node:
        raise RuntimeError("node executable not found on PATH")
    return node


def server_command(config: LabConfig) -> tuple[str, list[str]]:
    """Return (command, args) to launch the pinned MCP server.

    local_bin: node_modules/.bin/mongodb-mcp-server installed by `npm ci`.
    npx:       npx -y mongodb-mcp-server@<pinned> — deliberately kept as a
               launch mode so the resolution cost on cold start is measurable.
    """
    if config.mcp_launch_mode == "npx":
        return _node_bin(), ["npx", "-y", f"mongodb-mcp-server@{config.mcp_server_version}"]
    local_bin = DEMO_ROOT / "node_modules" / ".bin" / "mongodb-mcp-server"
    if not local_bin.exists():
        raise RuntimeError(f"MCP server not installed at {local_bin}; run `npm ci` in the demo folder")
    return str(local_bin), []


@asynccontextmanager
async def mcp_session(config: LabConfig, connection_uri: str):
    """Yield (session, stage_timings_dict) for a live MCP session.

    stage timings: spawn_ms, initialize_ms (MCP handshake + first connect).
    """
    from mcp import ClientSession
    from mcp.client.stdio import StdioServerParameters, stdio_client

    try:
        # mcp SDK 2.x renamed the client and yields a (read, write) tuple
        from mcp.client.streamable_http import streamable_http_client as _http_cm
        _http_yields_two = True
    except ImportError:  # mcp SDK 1.x
        from mcp.client.streamable_http import streamablehttp_client as _http_cm  # type: ignore
        _http_yields_two = False

    command, args = server_command(config)
    # the log directory must be gitignored and readable only by its owner
    config.mcp_log_path.mkdir(parents=True, exist_ok=True)
    os.chmod(config.mcp_log_path, 0o700)
    env = {k: v for k, v in os.environ.items() if not k.startswith("MDB_MCP_")}
    env.update(config.mdb_env())
    env["MDB_MCP_CONNECTION_STRING"] = connection_uri

    spawn_ms: float = 0.0
    initialize_ms: float = 0.0
    session: Optional[Any] = None

    if config.mcp_transport == "http":
        url = f"http://{config.mcp_http_host}:{config.mcp_http_port}/mcp"
        t0 = time.perf_counter()
        cm = _http_cm(url)
        streams = await cm.__aenter__()
        read, write = streams if _http_yields_two else (streams[0], streams[1])
        spawn_ms = (time.perf_counter() - t0) * 1000
        try:
            t1 = time.perf_counter()
            session = ClientSession(read, write)
            session = await session.__aenter__()
            await session.initialize()
            initialize_ms = (time.perf_counter() - t1) * 1000
        except BaseException:
            await cm.__aexit__(*sys.exc_info())
            raise
        try:
            yield session, {"spawn_ms": round(spawn_ms, 3), "initialize_ms": round(initialize_ms, 3)}
        finally:
            await session.__aexit__(*sys.exc_info())
            await cm.__aexit__(None, None, None)
        return

    params = StdioServerParameters(command=command, args=args, env=env, cwd=str(DEMO_ROOT))
    t0 = time.perf_counter()
    cm = stdio_client(params)
    read, write = await cm.__aenter__()
    spawn_ms = (time.perf_counter() - t0) * 1000
    try:
        t1 = time.perf_counter()
        session = ClientSession(read, write)
        session = await session.__aenter__()
        await session.initialize()
        initialize_ms = (time.perf_counter() - t1) * 1000
    except BaseException:
        await cm.__aexit__(*sys.exc_info())
        raise
    try:
        yield session, {"spawn_ms": round(spawn_ms, 3), "initialize_ms": round(initialize_ms, 3)}
    finally:
        await session.__aexit__(*sys.exc_info())
        await cm.__aexit__(None, None, None)


async def call_find(session, database: str, collection: str, filter_doc: dict,
                    projection: dict | None = None, limit: int = 10) -> dict:
    """One `find` tool call. Returns timing + parsed response metadata."""
    from .parser import parse_find_response

    arguments: dict[str, Any] = {
        "connectionId": PRECONFIGURED_CONNECTION_ID,
        "database": database,
        "collection": collection,
        "filter": filter_doc,
        "limit": limit,
    }
    if projection:
        arguments["projection"] = projection

    t0 = time.perf_counter()
    result = await session.call_tool("find", arguments)
    call_ms = (time.perf_counter() - t0) * 1000
    parsed = parse_find_response(result)
    return {
        "call_ms": round(call_ms, 3),
        "docs": parsed.documents,
        "doc_count": len(parsed.documents),
        "total_count": parsed.total_count,
        "raw_text": parsed.raw_text,
        "raw_text_bytes": len(parsed.raw_text.encode("utf-8")),
        "parsed_from": parsed.parsed_from,
        "jsonrpc_call": {"tool": "find", "arguments": arguments},
    }


async def list_tools(session) -> list[dict]:
    result = await session.list_tools()
    schemas = []
    for tool in result.tools:
        # mcp SDK 1.x: tool.inputSchema; 2.x: tool.input_schema
        schema = getattr(tool, "input_schema", None)
        if schema is None:
            schema = getattr(tool, "inputSchema", {})
        schemas.append({"name": tool.name, "schema_json": json.dumps(schema, separators=(",", ":"))})
    return schemas


def tool_schema_bytes(tools: list[dict]) -> int:
    return sum(len(t["schema_json"].encode("utf-8")) for t in tools)


__all__ = [
    "PRECONFIGURED_CONNECTION_ID",
    "call_find",
    "list_tools",
    "mcp_session",
    "redact_uri",
    "server_command",
    "tool_schema_bytes",
    "_READ_TOOLS_FALLBACK",
]
