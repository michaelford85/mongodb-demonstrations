"""Three-point timing runner: time the same find from one vantage point.

Used from inside the topology's client container (in-network and
through-the-edge points) and from the host (remote-agent point). Writes a
labeled results file per run:

    {label, vantage, url, iterations, warmup, delay_ms,
     samples_ms: [...], summary: {p50_ms, p95_ms, ...},
     http_requests_per_call, mode}

Modes: http (one persistent MCP session over streamable HTTP; keepalive on
unless --no-keepalive) and driver (warm pooled PyMongo driver).
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import time
from pathlib import Path

LAB_ROOT = Path(__file__).resolve().parent.parent

DATABASE = "mcp_latency_lab"
COLLECTION = "routing_rules"
FILTER_DOC = {"accountId": "hbrpoig8f1", "rule.id": "rule-feature-prod-8517"}
PROJECTION = {"payload": 0}
LIMIT = 10


def _summary(samples: list[float]) -> dict:
    ordered = sorted(samples)

    def pct(p: float) -> float:
        rank = (p / 100) * (len(ordered) - 1)
        lo, hi = int(rank // 1), min(int(rank // 1) + 1, len(ordered) - 1)
        return round(ordered[lo] + (ordered[hi] - ordered[lo]) * (rank % 1), 3)

    return {
        "n": len(samples),
        "p50_ms": pct(50),
        "p90_ms": pct(90),
        "p95_ms": pct(95),
        "p99_ms": pct(99),
        "mean_ms": round(statistics.fmean(samples), 3),
        "min_ms": round(ordered[0], 3),
        "max_ms": round(ordered[-1], 3),
    }


def run_http_vantage(url: str, iterations: int, warmup: int, keepalive: bool = True) -> list[float]:
    """One persistent session; returns per-call end-to-end times in ms."""
    from bench.http_modes import HttpMcpClient

    client = HttpMcpClient(url, keepalive=keepalive)
    try:
        client.initialize()
        samples = []
        for i in range(warmup + iterations):
            t0 = time.perf_counter()
            result = client.call_find(DATABASE, COLLECTION, FILTER_DOC, PROJECTION, LIMIT)
            samples.append((time.perf_counter() - t0) * 1000)
            if i == warmup - 1 and warmup:
                samples.clear()  # drop the warmup block
        return [round(s, 3) for s in samples]
    finally:
        client.delete_session()
        client.close()


def run_driver_vantage(uri: str, iterations: int, warmup: int) -> list[float]:
    import pymongo

    client = pymongo.MongoClient(uri, appname="mcp-latency-lab-vantage",
                                 timeoutMS=30_000)
    try:
        coll = client[DATABASE][COLLECTION]
        for _ in range(warmup):
            list(coll.find(FILTER_DOC, PROJECTION, limit=LIMIT))
        samples = []
        for _ in range(iterations):
            t0 = time.perf_counter()
            list(coll.find(FILTER_DOC, PROJECTION, limit=LIMIT))
            samples.append(round((time.perf_counter() - t0) * 1000, 3))
        return samples
    finally:
        client.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=["http", "driver"], required=True)
    parser.add_argument("--url", default=None, help="MCP streamable-HTTP URL (mode=http)")
    parser.add_argument("--label", required=True, help="vantage label, e.g. in-network, edge, remote-d35")
    parser.add_argument("--vantage", default=None, help="group key: in-network | edge | remote")
    parser.add_argument("--iterations", type=int, default=100)
    parser.add_argument("--warmup", type=int, default=20)
    parser.add_argument("--delay-ms", type=int, default=0)
    parser.add_argument("--no-keepalive", action="store_true",
                        help="new TCP+TLS connection per request")
    parser.add_argument("--session-per-call", action="store_true",
                        help="fresh MCP session per call (initialize+notification+find+delete)")
    args = parser.parse_args()

    if args.mode == "http" and not args.url:
        parser.error("--url is required for mode http")

    from bench.config import LabConfig

    config = LabConfig.load()
    uri = config.effective_uri_ro
    if not uri:
        print("error: no ATLAS_URI_RO/ATLAS_URI_RW configured", flush=True)
        return 2

    if args.mode == "http":
        samples = run_http_vantage(args.url, args.iterations, args.warmup,
                                   keepalive=not args.no_keepalive)
        if args.session_per_call:
            samples = run_http_session_per_call(args.url, args.iterations, args.warmup)
    else:
        samples = run_driver_vantage(uri, args.iterations, args.warmup)

    out = {
        "type": "vantage",
        "label": args.label,
        "vantage": args.vantage or args.label,
        "mode": "http_session_per_call" if args.session_per_call and args.mode == "http" else args.mode,
        "url": args.url,
        "delay_ms": args.delay_ms,
        "keepalive": not args.no_keepalive,
        "iterations": args.iterations,
        "warmup": args.warmup,
        "samples_ms": samples,
        "summary": _summary(samples),
        "http_requests_per_call": 4 if args.session_per_call and args.mode == "http" else (1 if args.mode == "http" else 0),
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
    }
    results = LAB_ROOT / "results"
    results.mkdir(exist_ok=True)
    out_path = results / f"vantage-{args.label}-{time.strftime('%Y%m%d-%H%M%S')}.json"
    out_path.write_text(json.dumps(out, indent=2))
    print(json.dumps(out["summary"], indent=2), flush=True)
    print(f"wrote {out_path}", flush=True)
    return 0


def run_http_session_per_call(url: str, iterations: int, warmup: int) -> list[float]:
    """Fresh MCP session per call (initialize + notification + find + delete)
    on a shared keep-alive connection."""
    from bench.http_modes import HttpMcpClient

    client = HttpMcpClient(url, keepalive=True)
    samples = []
    try:
        for i in range(warmup + iterations):
            t0 = time.perf_counter()
            client.session_id = None
            client.initialize()
            client.call_find(DATABASE, COLLECTION, FILTER_DOC, PROJECTION, LIMIT)
            client.delete_session()
            samples.append(round((time.perf_counter() - t0) * 1000, 3))
            if i == warmup - 1 and warmup:
                samples.clear()
        return samples
    finally:
        client.close()


if __name__ == "__main__":
    raise SystemExit(main())
