import json

from analysis.summarize_vantage import latest_by_label, layer_costs, load_vantage_runs, three_point_table


def _run(label, vantage, mode, p50, p95, delay=0, ts="2026-12-09T10:00:00-0600"):
    return {
        "type": "vantage", "label": label, "vantage": vantage, "mode": mode,
        "delay_ms": delay, "timestamp": ts, "_file": f"{label}.json",
        "summary": {"p50_ms": p50, "p95_ms": p95},
    }


def test_latest_by_label_supersedes_reruns():
    runs = [_run("edge", "edge", "http", 30, 40, ts="T1"),
            _run("edge", "edge", "http", 35, 45, ts="T2")]
    by = latest_by_label(runs)
    assert by["edge"]["summary"]["p50_ms"] == 35


def test_three_point_table_computes_over_driver():
    by = {"driver-baseline": _run("driver-baseline", "driver", "driver", 20, 22),
          "in-network": _run("in-network", "in-network", "http", 25, 28),
          "edge": _run("edge", "edge", "http", 30, 35)}
    rows = three_point_table(by)
    over = {r["label"]: r["over_driver_p50"] for r in rows}
    assert over["edge"] == 10.0 and over["in-network"] == 5.0


def test_layer_costs_edge_and_distance():
    by = {"in-network": _run("in-network", "in-network", "http", 25, 28),
          "edge": _run("edge", "edge", "http", 30, 35),
          "remote-d10": _run("remote-d10", "remote", "http", 50, 60, delay=10),
          "remote-d25": _run("remote-d25", "remote", "http", 90, 100, delay=25)}
    costs = layer_costs(by)
    assert costs["edge_p50_ms"] == 5.0
    assert costs["distance"]["d10"]["p50_ms"] == 20.0
    assert costs["distance"]["d25"]["p50_ms"] == 60.0


def test_layer_costs_gap_signature():
    by = {"gap-spc-d20": _run("gap-spc-d20", "gap-signature", "http_session_per_call", 239, 250, delay=20),
          "gap-persistent-d20": _run("gap-persistent-d20", "gap-signature", "http", 99, 128, delay=20)}
    gaps = layer_costs(by)["gap_signature"]
    assert gaps["d20"]["session_per_call_p50"] == 239
    assert gaps["d20"]["persistent_p50"] == 99


def test_load_vantage_runs_skips_malformed(tmp_path):
    (tmp_path / "vantage-a.json").write_text(json.dumps(
        _run("a", "edge", "http", 30, 31)))
    (tmp_path / "vantage-bad.json").write_text("{not json")
    (tmp_path / "other.json").write_text('{"type": "config"}')
    runs = load_vantage_runs(tmp_path)
    assert [r["label"] for r in runs] == ["a"]
