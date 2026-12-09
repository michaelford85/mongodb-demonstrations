"""HTTP client modes for the topology lab.

Every mode speaks the streamable-HTTP MCP wire protocol (the same protocol
the official MCP Python SDK's `streamable_http_client` uses — which is an
httpx/httpcore client under the hood) against the proxy URL, and runs the
same lookups and filter variants as the stdio modes.

Modes:
- http_session_per_call        new MCP session per request (initialize +
                               initialized notification + find + DELETE)
- http_persistent              one session, many find calls
- http_external_session_new_id externallyManagedSessions on: fresh client-
                               generated session id per request, no initialize
- http_external_session_reused_id
                               same, reusing one client-generated id
- http_persistent_new_tls      persistent session, but a new TCP+TLS
                               connection per request (keep-alive off)

Timing notes (documented limitation): httpx event hooks give request start,
headers-received (TTFB) and body-done. They cannot split DNS, TCP connect,
and TLS into separate components; this module therefore reports
`ttfb_ms` (connect + TLS + proxy + server start-of-response, i.e.
everything before the first byte) and `server_ms` (headers to body end).
DNS/connect/TLS are thus folded into `ttfb_ms`; the lab attributes
DNS+connect+TLS jointly as "client network + TLS".
"""

from __future__ import annotations

import json
import time
import uuid
from dataclasses import dataclass, field
from typing import Any

import httpx

JSON_HEADERS = {
    "Content-Type": "application/json",
    "Accept": "application/json, text/event-stream",
}
# JSON response mode: servers started with MDB_MCP_HTTP_RESPONSE_TYPE=json
# answer POSTs with plain JSON. In SSE response mode a direct (unproxied)
# connection keeps the POST stream open for the transport's 30 s keep-alive
# cycle and the tool response is delayed behind it (measured in the lab).
JSON_ONLY_HEADERS = {
    "Content-Type": "application/json",
    "Accept": "application/json",
}
CLIENT_NAME = "mcp-latency-lab-http"
PROTOCOL_VERSION = "2025-06-18"


class HttpProtocolError(RuntimeError):
    pass


@dataclass
class HttpTiming:
    """Client timings for one HTTP request."""

    kind: str  # initialize | initialized | tools/call | delete | sse-get
    request_start_ms: float = 0.0
    ttfb_ms: float = 0.0        # request sent → first response byte (connect+TLS+proxy+server start)
    body_done_ms: float = 0.0   # headers → body complete
    total_ms: float = 0.0
    status: int = 0
    session_id: str | None = None
    upstream: str | None = None
    request_id: str | None = None


@dataclass
class HttpCallResult:
    call_ms: float
    timings: list[HttpTiming] = field(default_factory=list)
    docs: list = field(default_factory=list)
    doc_count: int = 0
    total_count: int | None = None
    session_id: str | None = None
    upstream: str | None = None
    raw_text: str = ""

    @property
    def http_requests_per_call(self) -> int:
        return len(self.timings)


def _parse_sse_or_json(response: httpx.Response) -> dict | None:
    """Extract the JSON-RPC response from a JSON or SSE body."""
    content_type = response.headers.get("content-type", "")
    if "text/event-stream" in content_type:
        for line in response.text.splitlines():
            if line.startswith("data:"):
                try:
                    return json.loads(line[5:].strip())
                except json.JSONDecodeError:
                    continue
        return None
    try:
        return response.json()
    except json.JSONDecodeError:
        return None


def _build_find_args(database: str, collection: str, filter_doc: dict,
                     projection: dict | None, limit: int) -> dict:
    arguments: dict[str, Any] = {
        "connectionId": "preconfigured",
        "database": database,
        "collection": collection,
        "filter": filter_doc,
        "limit": limit,
    }
    if projection:
        arguments["projection"] = projection
    return arguments


class HttpMcpClient:
    """A minimal streamable-HTTP MCP client with per-request timing hooks."""

    def __init__(self, url: str, verify_tls: bool = False, keepalive: bool = True,
                 session_id: str | None = None):
        self.url = url
        # Pre-generated (client-managed) session id. When set, it is sent on
        # EVERY request including initialize, which is what makes hash-based
        # session affinity work: affinity on mcp-session-id cannot stick the
        # initialize request itself (it carries no id yet, so it hashes as ""
        # and may land on a replica that the minted id then doesn't map to).
        # Requires MDB_MCP_EXTERNALLY_MANAGED_SESSIONS=true on the servers.
        self.session_id = session_id
        self.keepalive = keepalive
        # TLS verification is off for the lab's self-signed proxy cert.
        # keepalive off ⇒ httpx opens a new TCP+TLS connection per request
        # (Connection: close makes the server close it after each response).
        self._client = httpx.Client(
            verify=verify_tls,
            timeout=httpx.Timeout(30.0),
            headers={"Connection": "close"} if not keepalive else {},
        )
        self.last_timings: list[HttpTiming] = []

    def close(self) -> None:
        self._client.close()

    def _post(self, payload: dict, kind: str) -> httpx.Response:
        timing = HttpTiming(kind=kind)
        request_id = uuid.uuid4().hex

        t0 = time.perf_counter()
        headers = dict(JSON_HEADERS)
        if self.session_id:
            headers["mcp-session-id"] = self.session_id
        with self._client.stream(
            "POST", self.url, json=payload, headers=headers,
        ) as response:
            timing.status = response.status_code
            timing.session_id = response.headers.get("mcp-session-id")
            timing.upstream = response.headers.get("x-upstream")
            timing.request_id = response.headers.get("x-request-id", request_id)
            timing.ttfb_ms = (time.perf_counter() - t0) * 1000
            response.read()
        timing.body_done_ms = (time.perf_counter() - t0) * 1000 - timing.ttfb_ms
        timing.total_ms = (time.perf_counter() - t0) * 1000
        if response.status_code >= 400:
            raise HttpProtocolError(
                f"{kind}: HTTP {response.status_code}: {response.text[:200]}"
            )
        if timing.session_id and self.session_id is None:
            self.session_id = timing.session_id
        self.last_timings.append(timing)
        return response

    def initialize(self) -> dict:
        response = self._post({
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {},
                "clientInfo": {"name": CLIENT_NAME, "version": "1.0.0"},
            },
        }, kind="initialize")
        body = _parse_sse_or_json(response)
        if not body or "result" not in body:
            raise HttpProtocolError(f"initialize failed: {response.text[:200]}")
        # the initialized notification: a POST with a notification body
        self._post({"jsonrpc": "2.0", "method": "notifications/initialized"}, kind="initialized")
        return body["result"]

    def call_find(self, database: str, collection: str, filter_doc: dict,
                  projection: dict | None = None, limit: int = 10) -> HttpCallResult:
        # timings ACCUMULATE in last_timings across initialize/notification/
        # call/delete; the result reports the slice covering this call
        start_idx = len(self.last_timings)
        t0 = time.perf_counter()
        response = self._post({
            "jsonrpc": "2.0", "id": 2, "method": "tools/call",
            "params": {
                "name": "find",
                "arguments": _build_find_args(database, collection, filter_doc, projection, limit),
            },
        }, kind="tools/call")
        call_ms = (time.perf_counter() - t0) * 1000
        body = _parse_sse_or_json(response)
        docs, total, raw = [], None, ""
        if body and "result" in body:
            content = body["result"].get("content", [])
            raw = "\n".join(block.get("text", "") for block in content if isinstance(block, dict))
            structured = body["result"].get("structuredContent")
            if isinstance(structured, dict) and "documents" in structured:
                docs = structured["documents"]
                total = structured.get("queryResultsCount")
        return HttpCallResult(
            call_ms=round(call_ms, 3),
            timings=list(self.last_timings[start_idx:]),
            docs=docs,
            doc_count=len(docs),
            total_count=total,
            session_id=self.session_id,
            upstream=self.last_timings[-1].upstream if self.last_timings else None,
            raw_text=raw,
        )

    def delete_session(self) -> None:
        if self.session_id:
            timing = HttpTiming(kind="delete")
            t0 = time.perf_counter()
            self._client.delete(
                self.url,
                headers={"mcp-session-id": self.session_id},
            )
            timing.total_ms = (time.perf_counter() - t0) * 1000
            self.last_timings.append(timing)
            self.session_id = None

    # ── external-session support ─────────────────────────────────────
    def use_external_session_id(self, session_id: str) -> None:
        """Send a client-generated session id with every request (requires
        MDB_MCP_EXTERNALLY_MANAGED_SESSIONS=true on the server)."""
        self.session_id = session_id

    def _post_with_session(self, payload: dict, kind: str) -> httpx.Response:
        headers = dict(JSON_HEADERS)
        if self.session_id:
            headers["mcp-session-id"] = self.session_id
        timing = HttpTiming(kind=kind)
        t0 = time.perf_counter()
        response = self._client.post(self.url, json=payload, headers=headers)
        timing.ttfb_ms = (time.perf_counter() - t0) * 1000
        response.read()
        timing.body_done_ms = (time.perf_counter() - t0) * 1000 - timing.ttfb_ms
        timing.total_ms = (time.perf_counter() - t0) * 1000
        timing.status = response.status_code
        timing.upstream = response.headers.get("x-upstream")
        timing.session_id = response.headers.get("mcp-session-id", self.session_id)
        self.last_timings.append(timing)
        if response.status_code >= 400:
            raise HttpProtocolError(f"{kind}: HTTP {response.status_code}: {response.text[:200]}")
        return response


HTTP_MODES = (
    "http_session_per_call",
    "http_persistent",
    "http_external_session_new_id",
    "http_external_session_reused_id",
    "http_persistent_new_tls",
)


def run_http_call(mode: str, url: str, database: str, collection: str,
                  filter_doc: dict, projection: dict | None = None,
                  limit: int = 10, persistent_client: HttpMcpClient | None = None,
                  external_session_id: str | None = None) -> HttpCallResult:
    """Run one find through the topology in the chosen mode.

    For http_persistent / http_persistent_new_tls, pass a persistent_client
    (created once by the runner); it is only closed by the caller.
    """
    if mode == "http_session_per_call":
        # end-to-end: initialize + notification + find + DELETE, since a
        # session-per-call runtime pays all of it per request. The TCP/TLS
        # connection is shared (kept out of this mode's comparison); only
        # the MCP session is fresh.
        client = persistent_client or HttpMcpClient(url, session_id=external_session_id)
        t0 = time.perf_counter()
        if external_session_id:
            client.use_external_session_id(external_session_id)
        client.initialize()
        result = client.call_find(database, collection, filter_doc, projection, limit)
        client.delete_session()
        result.call_ms = round((time.perf_counter() - t0) * 1000, 3)
        result.timings = client.last_timings[-4:]
        return result
    if mode == "http_persistent":
        assert persistent_client is not None
        return persistent_client.call_find(database, collection, filter_doc, projection, limit)
    if mode == "http_persistent_new_tls":
        assert persistent_client is not None
        # same persistent MCP session, but every request rides a fresh
        # TCP+TLS connection (keepalive off)
        return persistent_client.call_find(database, collection, filter_doc, projection, limit)
    if mode in ("http_external_session_new_id", "http_external_session_reused_id"):
        # a persistent (keep-alive) client is expected here so TLS cost stays
        # out of the session comparison; fresh id per call or reused id
        assert persistent_client is not None, "external-session modes need a shared client"
        persistent_client.use_external_session_id(
            external_session_id if mode == "http_external_session_reused_id" and external_session_id
            else uuid.uuid4().hex)
        return persistent_client.call_find(database, collection, filter_doc, projection, limit)
    raise ValueError(f"unknown http mode {mode!r}")
