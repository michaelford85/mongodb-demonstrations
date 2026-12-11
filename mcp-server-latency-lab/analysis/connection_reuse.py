"""Connection-reuse check: per-process first-call vs warm-call spans.

The MCP server dials the preconfigured MongoDB connection lazily, at the
first tool call of a process, and shares that pool with every later session
and request (source-verified; see docs/http-session-internals.md). The
server does not log successful dials (id 1004003 is defined but never
emitted), so this check measures reuse indirectly but measurably:

- Group disk-log files (or one merged log) by process.
- Per process: the FIRST `Executing -> Executed tool` span (includes the
  lazy dial) vs the mean of the remaining spans (pool already warm).
- A long-lived process shows first-span >> warm-span and a single
  cold-start; N one-call processes show every span cold.

Usage:
    python analysis/connection_reuse.py logs/            # disk-log files
    python analysis/connection_reuse.py merged.log       # compose merged log
"""

from __future__ import annotations

import json
import statistics
import sys
from datetime import datetime
from pathlib import Path


def _ts(e: dict) -> datetime:
    return datetime.fromisoformat(e["t"]["$date"].replace("Z", "+00:00"))


def load_events(path: Path) -> list[dict]:
    events = []
    for line in Path(path).read_text().splitlines():
        try:
            events.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return events


def tool_spans(events: list[dict]) -> list[float]:
    """Executing -> Executed spans (ms) in event order."""
    spans = []
    for i, e in enumerate(events):
        if e.get("id") == 1003001 and str(e.get("msg", "")).startswith("Executing tool"):
            end = next((x for x in events[i + 1:]
                        if x.get("id") == 1003001 and str(x.get("msg", "")).startswith("Executed")), None)
            if end is not None:
                spans.append((_ts(end) - _ts(e)).total_seconds() * 1000)
    return spans


def process_report(path: Path) -> dict | None:
    events = load_events(path)
    spans = tool_spans(events)
    if not spans:
        return None
    return {
        "process": path.name,
        "tool": "find",
        "calls": len(spans),
        "first_call_ms": round(spans[0], 1),
        "warm_mean_ms": round(statistics.fmean(spans[1:]), 1) if len(spans) > 1 else None,
        "dial_estimate_ms": round(spans[0] - statistics.fmean(spans[1:]), 1)
        if len(spans) > 1 else None,
        "single_call_process": len(spans) == 1,
    }


def reuse_summary(reports: list[dict]) -> dict:
    multi = [r for r in reports if not r["single_call_process"]]
    cold = [r["first_call_ms"] for r in reports]
    warm = [r["warm_mean_ms"] for r in multi]
    return {
        "processes_with_tool_calls": len(reports),
        "one_call_processes": sum(1 for r in reports if r["single_call_process"]),
        "long_lived_processes": len(multi),
        "first_call_p50_ms": round(statistics.median(cold), 1) if cold else None,
        "warm_mean_p50_ms": round(statistics.median(warm), 1) if warm else None,
        "reuse_savings_ms": (round(statistics.median(cold) - statistics.median(warm), 1)
                             if cold and warm else None),
        "note": "first_call includes the lazy preconfigured MongoDB dial "
                "(DNS SRV, TCP, TLS, auth); warm calls reuse the process-wide "
                "pool. Successful dials are not logged by the server, so the "
                "dial size is inferred from the first-vs-warm delta (measured).",
    }


def main() -> int:
    targets = [Path(p) for p in sys.argv[1:]] or [Path("logs")]
    reports = []
    for target in targets:
        if target.is_dir():
            reports += [r for r in (process_report(f) for f in sorted(target.glob("*_log")))
                        if r is not None]
        elif target.exists():
            reports += [r for r in (process_report(target),) if r is not None]
    if not reports:
        print("no tool-call spans found in the given logs")
        return 1
    out = {"reports": reports, "summary": reuse_summary(reports)}
    print(json.dumps(out["summary"], indent=2))
    out_path = Path("results") / "connection-reuse-summary.json"
    out_path.parent.mkdir(exist_ok=True)
    out_path.write_text(json.dumps(out, indent=2))
    print(f"\nwrote {out_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
