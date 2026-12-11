import json

from analysis.connection_reuse import load_events, process_report, reuse_summary, tool_spans


def _line(ts_ms: int, log_id: int, msg: str, severity: str = "D1"):
    from datetime import datetime, timezone

    t = datetime.fromtimestamp(ts_ms / 1000, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.") + f"{ts_ms % 1000:03d}Z"
    return json.dumps({"t": {"$date": t}, "s": severity, "c": "MONGODB-MCP",
                       "id": log_id, "ctx": "tool", "msg": msg, "attr": {}})


def _process_log(path, first_ms: float, warm_ms: float, warm_n: int, start=0):
    lines = [_line(start, 1002002, "Telemetry is disabled.", "I")]
    t = start + 30
    lines.append(_line(t, 1000002, "Server with version 3.4.0 started", "I"))
    lines.append(_line(t, 1003001, "Executing tool find"))
    lines.append(_line(t + first_ms, 1003001, "Executed tool find"))
    for i in range(warm_n):
        t += warm_ms
        lines.append(_line(t, 1003001, "Executing tool find"))
        lines.append(_line(t + 5, 1003001, "Executed tool find"))
    path.write_text("\n".join(lines))


def test_tool_spans_measures_executing_to_executed(tmp_path):
    p = tmp_path / "p_log"
    _process_log(p, first_ms=600, warm_ms=40, warm_n=3)
    spans = tool_spans(load_events(p))
    assert len(spans) == 4
    assert spans[0] == 600.0  # first span honors first_ms (the dial + call)
    assert all(s == 5.0 for s in spans[1:])  # warm spans use the fixed 5 ms gap


def test_process_report_distinguishes_cold_and_warm(tmp_path):
    p = tmp_path / "p_log"
    # first call carries the dial: make executing->executed 600 ms
    lines = [_line(0, 1002002, "Telemetry is disabled.", "I")]
    t = 30
    lines.append(_line(t, 1003001, "Executing tool find"))
    lines.append(_line(600, 1003001, "Executed tool find"))
    for i in range(1, 4):
        lines.append(_line(600 + i * 40, 1003001, "Executing tool find"))
        lines.append(_line(600 + i * 40 + 30, 1003001, "Executed tool find"))
    p.write_text("\n".join(lines))
    report = process_report(p)
    assert report["calls"] == 4
    assert report["first_call_ms"] == 570.0
    assert report["warm_mean_ms"] == 30.0
    assert report["dial_estimate_ms"] == 540.0
    assert not report["single_call_process"]


def test_single_call_process_flag(tmp_path):
    p = tmp_path / "p_log"
    _process_log(p, first_ms=600, warm_ms=40, warm_n=0)
    report = process_report(p)
    assert report["single_call_process"] is True
    assert report["warm_mean_ms"] is None


def test_reuse_summary_counts_processes(tmp_path):
    one = tmp_path / "one_log"
    many = tmp_path / "many_log"
    _process_log(one, first_ms=600, warm_ms=40, warm_n=0)
    _process_log(many, first_ms=600, warm_ms=40, warm_n=9)
    reports = [r for r in (process_report(one), process_report(many)) if r]
    summary = reuse_summary(reports)
    assert summary["processes_with_tool_calls"] == 2
    assert summary["one_call_processes"] == 1
    assert summary["long_lived_processes"] == 1
    assert summary["first_call_p50_ms"] == 600.0
    assert summary["warm_mean_p50_ms"] == 5.0
    assert summary["reuse_savings_ms"] == 595.0
