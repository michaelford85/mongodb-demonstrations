"""Benchmark orchestration: interleaved modes over the same lookups.

Every mode implements: run(lookup, filter_variant) ->
{docs, timings, response_bytes, metadata}.
"""

from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path
from typing import Any

from .config import COLLECTION, DATABASE, DEMO_ROOT, LabConfig
from .driver_runner import driver_find, driver_find_plus_count, ping
from .mcp_client import call_find, mcp_session
from .stats import summarize

FILTER_VARIANTS = {
    # The typical query. Leaves isCurrent unbounded against either index.
    "acct_rule": lambda lookup: {"accountId": lookup["accountId"], "rule.id": lookup["ruleId"]},
    # ESR-friendly: one document returned, tight index bounds.
    "acct_rule_current": lambda lookup: {
        "accountId": lookup["accountId"],
        "rule.id": lookup["ruleId"],
        "isCurrent": True,
    },
    # Wrapper pattern: an _id floor added by application code around the filter.
    "with_id_floor": lambda lookup: {
        "_id": {"$gt": "0" * 24},  # a floor ObjectId below any real document id
        "accountId": lookup["accountId"],
        "rule.id": lookup["ruleId"],
    },
}

DEFAULT_PROJECTION = {"payload": 0}


def load_lookups(path: Path | None = None) -> list[dict]:
    path = path or DEMO_ROOT / "data" / "sample_lookups.json"
    return json.loads(Path(path).read_text())["lookups"]


# ─────────────────────────────────────────────
# Mode implementations
# ─────────────────────────────────────────────

def run_driver_warm(client, config: LabConfig, lookup: dict, variant: str,
                    projection: dict | None = None, limit: int = 10) -> dict:
    filt = FILTER_VARIANTS[variant](lookup)
    result = driver_find(client, DATABASE, COLLECTION, filt, projection, limit)
    result.update({"mode": "driver_warm", "filter_variant": variant, "metadata": {}})
    return result


def run_driver_find_plus_count(client, config: LabConfig, lookup: dict, variant: str,
                               projection: dict | None = None, limit: int = 10) -> dict:
    filt = FILTER_VARIANTS[variant](lookup)
    result = driver_find_plus_count(client, DATABASE, COLLECTION, filt, projection, limit)
    result.update({"mode": "driver_find_plus_count", "filter_variant": variant, "metadata": {}})
    return result


async def run_mcp(session, config: LabConfig, lookup: dict, variant: str,
                  projection: dict | None = None, limit: int = 10,
                  mode: str = "mcp_warm_stdio") -> dict:
    filt = FILTER_VARIANTS[variant](lookup)
    result = await call_find(session, DATABASE, COLLECTION, filt, projection, limit)
    result.update({"mode": mode, "filter_variant": variant, "metadata": {}})
    return result


async def run_mcp_cold(config: LabConfig, connection_uri: str, lookup: dict, variant: str,
                       projection: dict | None = None, limit: int = 10) -> dict:
    """Fresh server process + session for a single call. Stage timings:
    spawn (process launch), initialize (MCP handshake + first MongoDB
    connect), call (the tool call itself)."""
    filt = FILTER_VARIANTS[variant](lookup)
    async with mcp_session(config, connection_uri) as (session, stages):
        result = await call_find(session, DATABASE, COLLECTION, filt, projection, limit)
    result["mode"] = "mcp_cold"
    result["filter_variant"] = variant
    result["stages"] = stages
    result.setdefault("metadata", {})["launch_mode"] = config.mcp_launch_mode
    return result


# ─────────────────────────────────────────────
# Interleaved benchmark loop
# ─────────────────────────────────────────────

async def run_benchmark(config: LabConfig, modes: list[str], lookups: list[dict],
                        variant: str = "acct_rule", projection: dict | None = None,
                        limit: int = 10, iterations: int | None = None,
                        warmup: int | None = None) -> dict:
    """Run all modes interleaved over the same lookups; return summaries."""
    iterations = iterations or config.bench_iterations
    warmup = config.bench_warmup if warmup is None else warmup
    uri = config.effective_uri_ro
    if not uri:
        raise RuntimeError("No ATLAS_URI_RO/ATLAS_URI_RW configured; cannot run a live benchmark")

    per_call: list[dict] = []
    summaries: dict[str, dict] = {}
    extra: dict[str, Any] = {"filter_variant": variant, "iterations": iterations, "warmup": warmup}

    driver_client = None

    needs_driver = any(m.startswith("driver_") for m in modes)
    needs_warm_mcp = any(m.startswith("mcp_warm") or m == "mcp_tuned" for m in modes)

    import pymongo

    if needs_driver:
        driver_client = pymongo.MongoClient(uri, appname="mcp-latency-lab", timeoutMS=config.mcp_timeout_ms)
        if "driver_warm" in modes:
            extra["ping_ms"] = round(ping(driver_client), 3)
        if "driver_warm" in modes or "driver_find_plus_count" in modes:
            # warm up the pool
            ping(driver_client)

    # The warm MCP session must be entered and exited inside `async with` in
    # this task: the SDK's task groups cannot be torn down across tasks.
    async def _with_warm_session(body):
        if not needs_warm_mcp:
            await body(None)
            return
        async with mcp_session(config, uri) as (session, stages):
            extra["warm_session_stages_ms"] = stages
            await session.list_tools()  # force server tool registration
            await body(session)

    async def one_round(session, i: int, lookup: dict, is_warmup: bool):
        for mode in modes:
            if mode == "driver_warm":
                r = run_driver_warm(driver_client, config, lookup, variant, projection, limit)
            elif mode == "driver_find_plus_count":
                r = run_driver_find_plus_count(driver_client, config, lookup, variant, projection, limit)
            elif mode == "mcp_warm_stdio":
                r = await run_mcp(session, config, lookup, variant, projection, limit, mode="mcp_warm_stdio")
            elif mode == "mcp_warm_http":
                r = await run_mcp(session, config, lookup, variant, projection, limit, mode="mcp_warm_http")
            elif mode == "mcp_tuned":
                r = await run_mcp(session, config, lookup, "acct_rule_current",
                                  {"payload": 0, "rule.conditions": 0, "rule.action": 0},
                                  min(limit, 5), mode="mcp_tuned")
            elif mode == "mcp_cold":
                r = await run_mcp_cold(config, uri, lookup, variant, projection, limit)
            else:
                raise ValueError(f"Unknown mode {mode!r}")
            r["iteration"] = i
            r["is_warmup"] = is_warmup
            r["lookup"] = {"kind": lookup.get("kind"), "accountId": lookup["accountId"],
                           "ruleId": lookup["ruleId"]}
            r["response_bytes"] = r.pop("raw_text_bytes", 0) or _docs_bytes(r.get("docs"))
            per_call.append(r)

    async def run_all(session):
        n_lookups = len(lookups)
        for i in range(warmup):
            await one_round(session, -i - 1, lookups[i % n_lookups], is_warmup=True)
        for i in range(iterations):
            await one_round(session, i, lookups[i % n_lookups], is_warmup=False)

    try:
        await _with_warm_session(run_all)
    finally:
        if driver_client is not None:
            driver_client.close()

    measured = [c for c in per_call if not c["is_warmup"]]
    for mode in modes:
        mode_calls = [c for c in measured if c["mode"] == mode]
        if mode_calls:
            summaries[mode] = summarize([c["call_ms"] for c in mode_calls])
            summaries[mode]["mean_response_bytes"] = round(
                sum(c.get("response_bytes", 0) for c in mode_calls) / len(mode_calls), 1
            )
            summaries[mode]["stages"] = _stage_summary(mode_calls)

    if "driver_warm" in summaries and "driver_find_plus_count" in summaries:
        summaries["_derived"] = {
            "db_cost_of_count_ms": round(
                summaries["driver_find_plus_count"]["mean_ms"] - summaries["driver_warm"]["mean_ms"], 3
            )
        }
    if "driver_find_plus_count" in summaries and (
        "mcp_warm_stdio" in summaries or "mcp_warm_http" in summaries
    ):
        warm_mode = "mcp_warm_stdio" if "mcp_warm_stdio" in summaries else "mcp_warm_http"
        summaries["_derived"]["mcp_overhead_ms"] = round(
            summaries[warm_mode]["mean_ms"] - summaries["driver_find_plus_count"]["mean_ms"], 3
        )
    if "mcp_cold" in summaries and ("mcp_warm_stdio" in summaries or "mcp_warm_http" in summaries):
        warm_mode = "mcp_warm_stdio" if "mcp_warm_stdio" in summaries else "mcp_warm_http"
        summaries.setdefault("_derived", {})["cold_start_penalty_ms"] = round(
            summaries["mcp_cold"]["mean_ms"] - summaries[warm_mode]["mean_ms"], 3
        )

    from .results import write_run

    summary_path = write_run(config, modes, per_call, summaries, extra=extra)
    return {"summaries": summaries, "summary_path": str(summary_path), "per_call_count": len(measured)}


def _docs_bytes(docs: Any) -> int:
    return len(json.dumps(docs, default=str).encode("utf-8")) if docs else 0


def _stage_summary(mode_calls: list[dict]) -> dict:
    stages: dict[str, dict] = {}
    for call in mode_calls:
        for key, value in (call.get("stages") or {}).items():
            stages.setdefault(key, []).append(value)
    return {k: round(sum(v) / len(v), 3) for k, v in stages.items() if v}


def main_async(config: LabConfig, modes: list[str], **kwargs) -> dict:
    lookups = load_lookups()
    return asyncio.run(run_benchmark(config, modes, lookups, **kwargs))
