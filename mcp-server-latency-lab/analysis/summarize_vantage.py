"""Summarize vantage-point runs into the three-point table and layer costs.

Reads results/vantage-*.json and prints/writes a JSON summary:
- three-point table (p50/p95 per vantage)
- layer costs: edge = (b) through-proxy − (a) in-network;
  distance = (c) remote − (b) edge, per delay
- gap signature: session-per-call vs persistent per delay
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

RESULTS = Path(__file__).resolve().parent.parent / "results"


def load_vantage_runs(results_dir: Path = RESULTS) -> list[dict]:
    runs = []
    for path in sorted(results_dir.glob("vantage-*.json")):
        try:
            data = json.loads(path.read_text())
        except json.JSONDecodeError:
            continue
        if data.get("type") == "vantage":
            data["_file"] = path.name
            runs.append(data)
    return runs


def latest_by_label(runs: list[dict]) -> dict[str, dict]:
    """Latest run per label (reruns supersede earlier ones)."""
    out: dict[str, dict] = {}
    for run in sorted(runs, key=lambda r: r.get("timestamp", "")):
        out[run["label"]] = run
    return out


def three_point_table(by_label: dict[str, dict]) -> list[dict]:
    rows = []
    driver = by_label.get("driver-baseline")
    innet = by_label.get("in-network")
    edge = by_label.get("edge")
    for label, run in sorted(by_label.items()):
        s = run["summary"]
        rows.append({
            "vantage": run.get("vantage"),
            "label": label,
            "mode": run.get("mode"),
            "delay_ms": run.get("delay_ms", 0),
            "p50_ms": s["p50_ms"],
            "p95_ms": s["p95_ms"],
            "over_driver_p50": round(s["p50_ms"] - driver["summary"]["p50_ms"], 3) if driver else None,
            "file": run["_file"],
        })
    return rows


def layer_costs(by_label: dict[str, dict]) -> dict:
    costs: dict = {}
    innet, edge = by_label.get("in-network"), by_label.get("edge")
    if innet and edge:
        costs["edge_p50_ms"] = round(edge["summary"]["p50_ms"] - innet["summary"]["p50_ms"], 3)
        costs["edge_p95_ms"] = round(edge["summary"]["p95_ms"] - innet["summary"]["p95_ms"], 3)
    # only the dedicated remote-distance runs count here; other vantage=remote
    # labels (keepalive/newtls comparisons) share the delay and would pollute it
    remotes = {r["delay_ms"]: r for label, r in by_label.items()
               if r.get("vantage") == "remote" and label.startswith("remote-d")}
    if edge and remotes:
        costs["distance"] = {
            f"d{d}": {
                "p50_ms": round(r["summary"]["p50_ms"] - edge["summary"]["p50_ms"], 3),
                "p95_ms": round(r["summary"]["p95_ms"] - edge["summary"]["p95_ms"], 3),
            } for d, r in sorted(remotes.items())
        }
    gaps = {}
    for label, r in by_label.items():
        if label.startswith("gap-spc-d"):
            d = r.get("delay_ms")
            gaps[f"d{d}"] = {"session_per_call_p50": r["summary"]["p50_ms"],
                             "session_per_call_p95": r["summary"]["p95_ms"]}
    # paired persistent run at the same delay, if present
    for label, r in by_label.items():
        if label.startswith("gap-persistent-d"):
            d = r.get("delay_ms")
            if f"d{d}" in gaps:
                gaps[f"d{d}"]["persistent_p50"] = r["summary"]["p50_ms"]
                gaps[f"d{d}"]["persistent_p95"] = r["summary"]["p95_ms"]
    if gaps:
        costs["gap_signature"] = {k: v for k, v in sorted(gaps.items())}
    return costs


def summarize(results_dir: Path = RESULTS) -> dict:
    runs = load_vantage_runs(results_dir)
    by_label = latest_by_label(runs)
    return {
        "runs_considered": len(runs),
        "three_point": three_point_table(by_label),
        "layer_costs": layer_costs(by_label),
    }


def main() -> int:
    summary = summarize()
    print(json.dumps(summary, indent=2))
    out = RESULTS / "vantage-summary.json"
    out.write_text(json.dumps(summary, indent=2))
    print(f"\nwrote {out}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
