"""Log correlation: merge replica stderr logs and proxy JSON logs into a
per-request timeline.

Server log lines (stderr, from @mongodb-js/mcp-core):
    [DEBUG] 1003003 - tool: Prevented registration of find because ...
    [DEBUG] 1003001 - tool: Executing tool find
    [DEBUG] 1003001 - tool: Executed tool find
    [INFO] 1000002 - server: Server with version 3.4.0 started ...
    [INFO] 1000004 - server: Server closed
    [DEBUG] 1006010 - streamableHttpTransport: Session with ID <id> not found, ...

Proxy JSON log fields (nginx json_log): ts, request_id, session_id, method,
uri, status, upstream, upstream_response_time, request_time.

Correlation key: the proxy generates `x-request-id` and forwards it
upstream; the server logs it in the tool-execution attributes when present
(`requestIdAttr` in @mongodb-js/mcp-core reads the `x-request-id` header).
"""

from __future__ import annotations

import json
import re
from collections import defaultdict
from pathlib import Path
from typing import Iterable

LINE_RE = re.compile(
    r"^\[(?P<level>DEBUG|INFO|WARNING|ERROR)\]\s+(?P<log_id>\d+)\s+-\s+"
    r"(?P<context>[\w]+):\s+(?P<message>.*)$"
)
# x-request-id appears in the attributes object of tool-execution lines
ATTR_RE = re.compile(r"attributes:\s*(\{.*\})")
SESSION_ID_RE = re.compile(r"Session with ID (?P<sid>[0-9a-f-]+)")

REGISTRATION_ID = "1003003"
TOOL_EXECUTE_ID = "1003001"
SERVER_INIT_ID = "1000002"
SERVER_CLOSED_ID = "1000004"
SESSION_NOT_FOUND_ID = "1006010"
MONGODB_CONNECT_TRY_ID = "1004003"


def parse_server_line(line: str, replica: str, fallback_ts: float | None = None) -> dict | None:
    match = LINE_RE.match(line.strip())
    if not match:
        return None
    event = match.groupdict()
    event["replica"] = replica
    event["ts"] = fallback_ts if fallback_ts is not None else 0.0
    if event["log_id"] in (TOOL_EXECUTE_ID, REGISTRATION_ID, SESSION_NOT_FOUND_ID):
        attr = ATTR_RE.search(event["message"])
        if attr:
            try:
                attrs = json.loads(attr.group(1).replace("'", '"'))
                event["request_id"] = attrs.get("x-request-id")
            except json.JSONDecodeError:
                pass
    sid = SESSION_ID_RE.search(event["message"])
    if sid:
        event["session_id"] = sid.group("sid")
    return event


def parse_server_log(path: str | Path) -> list[dict]:
    """Parse `docker compose logs --timestamps` output for all replicas.

    Lines look like:
        <ts> mcp-1  | [DEBUG] 1003001 - tool: Executing tool find
    """
    events = []
    for raw in Path(path).read_text().splitlines():
        m = re.match(r"^(?P<ts>\S+)\s+(?P<replica>\S+?)\s*\|\s*(?P<rest>.*)$", raw)
        if not m:
            continue
        ts = _ts_to_ms(m.group("ts"))
        event = parse_server_line(m.group("rest"), m.group("replica"), ts)
        if event:
            events.append(event)
    return events


_TS_RE = re.compile(r"(?P<h>\d+):(?P<m>\d+):(?P<s>\d+)")


def _ts_to_ms(ts: str) -> float:
    m = _TS_RE.search(ts)
    if not m:
        return 0.0
    g = m.groupdict()
    return (int(g["h"]) * 3600 + int(g["m"]) * 60 + float(g["s"])) * 1000


def parse_proxy_log(path: str | Path) -> list[dict]:
    entries = []
    for raw in Path(path).read_text().splitlines():
        try:
            entry = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if "request_id" in entry:
            entries.append(entry)
    return entries


def build_timeline(server_events: Iterable[dict], proxy_entries: Iterable[dict]) -> list[dict]:
    """One timeline entry per proxy request, with server-side spans joined
    on request_id (server) and session_id (registration blocks)."""
    proxy_by_id = {e["request_id"]: e for e in proxy_entries}
    tool_events = [e for e in server_events if e["log_id"] == TOOL_EXECUTE_ID]
    registrations = [e for e in server_events if e["log_id"] == REGISTRATION_ID]

    # a registration block = consecutive 1003003 lines on one replica with no
    # other ids in between; bounded by non-registration events
    blocks: list[dict] = []
    current: list[dict] = []
    for event in server_events:
        if event["log_id"] == REGISTRATION_ID:
            current.append(event)
        else:
            if current:
                blocks.append(_mk_block(current))
                current = []
    if current:
        blocks.append(_mk_block(current))

    # A registration block belongs to the first tool execution on the same
    # replica that follows it within 500 ms; matched blocks are consumed so
    # one block cannot explain two requests.
    unconsumed = list(blocks)

    def block_near(request_id: str, replica: str, tool_ts: float) -> dict | None:
        candidates = [b for b in unconsumed
                      if b["replica"] == replica and 0 <= tool_ts - b["end_ms"] <= 500]
        if not candidates:
            return None
        block = min(candidates, key=lambda b: tool_ts - b["end_ms"])
        unconsumed.remove(block)
        return block

    timelines = []
    for exec_start in [e for e in tool_events if e["message"].startswith("Executing tool")]:
        req_id = exec_start.get("request_id")
        replica = exec_start["replica"]
        proxy = proxy_by_id.get(req_id, {})
        # match Executed tool on the same replica
        exec_end = next((e for e in tool_events
                         if e["replica"] == replica and e["message"].startswith("Executed tool")
                         and e["ts"] >= exec_start["ts"]), None)
        tool_exec_ms = (exec_end["ts"] - exec_start["ts"]) if exec_end else None
        block = block_near(req_id or "", replica, exec_start["ts"])
        upstream_time = float(proxy.get("upstream_response_time") or 0) * 1000
        client_total = float(proxy.get("request_time") or 0) * 1000
        registration_ms = (block["duration_ms"] if block else 0.0)
        attributed = (upstream_time if client_total and upstream_time else 0.0)
        timelines.append({
            "request_id": req_id,
            "session_id": proxy.get("session_id") or exec_start.get("session_id"),
            "replica": replica,
            "tool": exec_start["message"].split("Executing tool ", 1)[-1],
            "tool_exec_ms": round(tool_exec_ms, 3) if tool_exec_ms is not None else None,
            "registration_ms": round(registration_ms, 3),
            "had_registration_block": block is not None,
            "instance_start_seen": any(
                e["log_id"] == SERVER_INIT_ID and e["replica"] == replica
                and 0 <= exec_start["ts"] - e["ts"] <= 60_000
                for e in server_events
            ),
            "new_mongodb_dial": any(
                e["log_id"] == MONGODB_CONNECT_TRY_ID and e["replica"] == replica
                and 0 <= exec_start["ts"] - e["ts"] <= 60_000
                for e in server_events
            ),
            "proxy_upstream_ms": round(upstream_time, 3),
            "client_total_ms": round(client_total, 3),
            "unattributed_ms": round(max(0.0, client_total - max(attributed, tool_exec_ms or 0)), 3),
        })
    return timelines


def _mk_block(events: list[dict]) -> dict:
    return {
        "replica": events[0]["replica"],
        "start_ms": events[0]["ts"],
        "end_ms": events[-1]["ts"],
        "duration_ms": events[-1]["ts"] - events[0]["ts"],
        "lines": len(events),
        "request_id": next((e.get("request_id") for e in events if e.get("request_id")), None),
    }


def detect_cross_replica_sessions(timelines: list[dict]) -> dict:
    sessions: dict[str, set[str]] = defaultdict(set)
    for t in timelines:
        if t.get("session_id") and t.get("replica"):
            sessions[t["session_id"]].add(t["replica"])
    cross = {sid: sorted(reps) for sid, reps in sessions.items() if len(reps) > 1}
    return {
        "sessions_tracked": len(sessions),
        "cross_replica_sessions": len(cross),
        "cross_replica_detail": cross,
        "instances_per_100_requests": round(
            100 * sum(1 for t in timelines if t.get("had_registration_block")) / max(1, len(timelines)), 2
        ),
    }


def summarize_timeline(timelines: list[dict]) -> dict:
    from bench.stats import summarize as stats_summarize

    out: dict[str, dict] = {}
    for key in ("tool_exec_ms", "registration_ms", "proxy_upstream_ms", "client_total_ms", "unattributed_ms"):
        values = [t[key] for t in timelines if t.get(key) is not None]
        if values:
            out[key] = stats_summarize(values)
    return out


def analyze(server_log: str | Path, proxy_log: str | Path) -> dict:
    events = parse_server_log(server_log)
    entries = parse_proxy_log(proxy_log)
    timelines = build_timeline(events, entries)
    return {
        "timelines": timelines,
        "summary": summarize_timeline(timelines),
        "cross_replica": detect_cross_replica_sessions(timelines),
    }
