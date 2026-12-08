from analysis.parse_logs import (
    build_timeline,
    detect_cross_replica_sessions,
    parse_proxy_log,
    parse_server_line,
    parse_server_log,
    summarize_timeline,
)
from pathlib import Path

FIXTURES = Path(__file__).resolve().parents[1] / "tests" / "fixtures"


def test_parse_server_line_extracts_request_id():
    line = ('[DEBUG] 1003001 - tool: Executing tool find '
            'attributes: {"x-request-id": "req-1"}')
    event = parse_server_line(line, "mcp-1", 1000.0)
    assert event["log_id"] == "1003001"
    assert event["request_id"] == "req-1"
    assert event["replica"] == "mcp-1"


def test_parse_server_line_paren_attribute_format():
    # format observed in real docker-composed stderr logs of the pinned version
    line = "[DEBUG] 1003001 - tool: Executing tool find (x-request-id=5cbab60ffe415acd4dd02ad8f3d453a3)"
    event = parse_server_line(line, "mcp-1", 0.0)
    assert event["request_id"] == "5cbab60ffe415acd4dd02ad8f3d453a3"


def test_parse_compose_log_both_layouts(tmp_path):
    log = tmp_path / "merged.log"
    log.write_text(
        "2026-12-08T22:10:00.035Z mcp-1  | [DEBUG] 1003001 - tool: Executing tool find (x-request-id=r1)\n"
        "mcp-2-1  | 2026-12-08T22:10:01.035087926Z [DEBUG] 1003001 - tool: Executed tool find (x-request-id=r2)\n"
    )
    events = parse_server_log(log)
    assert [e["replica"] for e in events] == ["mcp-1", "mcp-2-1"]
    assert [e["request_id"] for e in events] == ["r1", "r2"]
    assert events[1]["ts"] > events[0]["ts"]


def test_parse_registration_line():
    line = ("[DEBUG] 1003003 - tool: Prevented registration of find because "
            "read-only mode is enabled, its operation type, `create`, is disabled in the config")
    event = parse_server_line(line, "mcp-2", 5.0)
    assert event["log_id"] == "1003003"
    assert "Prevented registration of find" in event["message"]


def test_parse_log_fixture_new_instance_per_request():
    events = parse_server_log(FIXTURES / "server_log_new_instance_per_request.log")
    assert events, "parser found no events"
    execs = [e for e in events if e["log_id"] == "1003001" and e["message"].startswith("Executing tool")]
    assert len(execs) == 3
    registrations = [e for e in events if e["log_id"] == "1003003"]
    assert len(registrations) >= 3
    # signature: a registration block immediately precedes each execution
    for e in execs:
        prior = [r for r in registrations
                 if r["replica"] == e["replica"] and 0 <= e["ts"] - r["ts"] <= 500]
        assert prior, f"no registration block before {e['request_id']}"


def test_timeline_math():
    entries = parse_proxy_log(FIXTURES / "proxy_log_new_instance_per_request.jsonl")
    events = parse_server_log(FIXTURES / "server_log_new_instance_per_request.log")
    timelines = build_timeline(events, entries)
    assert len(timelines) == 3
    for t in timelines:
        assert t["had_registration_block"] is True
        assert t["tool_exec_ms"] is not None and t["tool_exec_ms"] < 10
        assert t["client_total_ms"] >= t["proxy_upstream_ms"]
        # the registration block happens upstream; client total covers it
        assert t["proxy_upstream_ms"] >= 40  # fixture proxy logs ~50 ms
    assert timelines[0]["replica"] == "mcp-1"
    assert timelines[1]["replica"] == "mcp-2"


def test_cross_replica_detection():
    events = parse_server_log(FIXTURES / "server_log_cross_replica.log")
    entries = parse_proxy_log(FIXTURES / "proxy_log_cross_replica.jsonl")
    timelines = build_timeline(events, entries)
    cross = detect_cross_replica_sessions(timelines)
    assert cross["cross_replica_sessions"] == 1
    assert cross["sessions_tracked"] == 1
    assert cross["cross_replica_detail"]["44444444-4444-4444-4444-444444444444"] == ["mcp-1", "mcp-2"]
    # 2 of 3 requests hit a fresh instance
    assert cross["instances_per_100_requests"] == round(100 * 2 / 3, 2)
    # the drifted request (req-a2) shows a registration block + new instance
    drifted = next(t for t in timelines if t["request_id"] == "req-a2")
    assert drifted["had_registration_block"] and drifted["instance_start_seen"]
    warm = next(t for t in timelines if t["request_id"] == "req-a3")
    assert not warm["had_registration_block"]


def test_summarize_timeline_keys():
    events = parse_server_log(FIXTURES / "server_log_new_instance_per_request.log")
    entries = parse_proxy_log(FIXTURES / "proxy_log_new_instance_per_request.jsonl")
    timelines = build_timeline(events, entries)
    summary = summarize_timeline(timelines)
    assert {"tool_exec_ms", "registration_ms", "proxy_upstream_ms",
            "client_total_ms", "unattributed_ms"} <= set(summary)
