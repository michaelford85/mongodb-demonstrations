"""Topology benchmark runner: HTTP client modes + driver_warm, same
lookups, filter variants, and result format as the stdio benchmark."""

from __future__ import annotations

import time
from typing import Any

from .config import COLLECTION, DATABASE, LabConfig
from .driver_runner import driver_find, driver_find_plus_count, ping
from .http_modes import HTTP_MODES, HttpMcpClient, run_http_call
from .results import write_run
from .runner import FILTER_VARIANTS, load_lookups
from .stats import summarize
from .topology_config import TopologyConfig


def _persistent_client(mode: str, url: str, session_id: str | None = None) -> HttpMcpClient:
    return HttpMcpClient(url, keepalive=(mode != "http_persistent_new_tls"), session_id=session_id)


def run_topology_benchmark(config: LabConfig, topo: TopologyConfig, modes: list[str],
                           lookups: list[dict], variant: str = "acct_rule",
                           projection: dict | None = None, limit: int = 10,
                           iterations: int | None = None,
                           warmup: int | None = None) -> dict:
    """Interleaved rounds over the same lookups for driver + HTTP modes.

    HTTP modes need a running topology (`make topology-up`); driver_warm
    needs ATLAS_URI_RO/RW directly.
    """
    iterations = iterations or config.bench_iterations
    warmup = config.bench_warmup if warmup is None else warmup
    uri = config.effective_uri_ro
    if not uri and "driver_warm" in modes:
        raise RuntimeError("driver_warm requires ATLAS_URI_RO or ATLAS_URI_RW")

    url = topo.proxy_url
    per_call: list[dict] = []
    summaries: dict[str, dict] = {}
    extra: dict[str, Any] = {"filter_variant": variant, "iterations": iterations,
                             "warmup": warmup, "topology": topo.snapshot()}

    driver_client = None
    persistent_clients: dict[str, HttpMcpClient] = {}
    # one reused external session id for the reused-id mode
    import uuid

    reused_external_id = uuid.uuid4().hex

    import pymongo

    if "driver_warm" in modes:
        driver_client = pymongo.MongoClient(uri, appname="mcp-latency-lab", timeoutMS=config.mcp_timeout_ms)
        extra["ping_ms"] = round(ping(driver_client), 3)

    for mode in modes:
        if mode in HTTP_MODES:
            # every HTTP mode shares one keep-alive connection pool; only
            # http_persistent_new_tls pays a fresh TCP+TLS per request. This
            # keeps session behavior separate from TLS cost.
            client = _persistent_client(mode, url,
                                        session_id=reused_external_id if (topo.externally_managed_sessions and mode in ("http_persistent", "http_persistent_new_tls", "http_external_session_reused_id")) else None)
            if mode not in ("http_session_per_call", "http_external_session_new_id",
                            "http_external_session_reused_id"):
                # reused_id's session comes from implicit re-initialization on
                # its first call (the id was already initialized by
                # http_persistent's client); session_per_call initializes per
                # call; new_id never initializes.
                try:
                    client.initialize()
                except Exception:
                    raise RuntimeError(f"initialize failed during client creation for mode {mode!r}")
            persistent_clients[mode] = client

    try:
        def one_round(i: int, lookup: dict, is_warmup: bool):
            filt = FILTER_VARIANTS[variant](lookup)
            for mode in modes:
                t0 = time.perf_counter()
                if mode == "driver_warm":
                    r = driver_find(driver_client, DATABASE, COLLECTION, filt, projection, limit)
                    r["upstream"] = None
                elif mode == "driver_find_plus_count":
                    r = driver_find_plus_count(driver_client, DATABASE, COLLECTION, filt, projection, limit)
                    r["upstream"] = None
                elif mode in HTTP_MODES:
                    pc = persistent_clients.get(mode)
                    if mode == "http_external_session_new_id":
                        ext_id = None  # fresh client-generated id per call
                    elif mode == "http_external_session_reused_id":
                        ext_id = reused_external_id
                    else:
                        # persistent modes pass the shared id only when
                        # sessions are externally managed (needed for
                        # hash-based affinity to stick the initialize)
                        ext_id = reused_external_id if (
                            topo.externally_managed_sessions and mode == "http_persistent"
                            or (topo.externally_managed_sessions and mode == "http_persistent_new_tls")
                        ) else (uuid.uuid4().hex if topo.externally_managed_sessions and mode == "http_session_per_call" else None)
                    result = run_http_call(mode, url, DATABASE, COLLECTION, filt,
                                           projection, limit, persistent_client=pc,
                                           external_session_id=ext_id)
                    r = {
                        "call_ms": result.call_ms,
                        "docs": result.docs,
                        "doc_count": result.doc_count,
                        "total_count": result.total_count,
                        "upstream": result.upstream,
                        "session_id": result.session_id,
                        "http_requests_per_call": result.http_requests_per_call,
                        "request_timings": [t.__dict__ for t in result.timings],
                    }
                else:
                    raise ValueError(f"unknown mode {mode!r}")
                r["mode"] = mode
                r["filter_variant"] = variant
                r["iteration"] = i
                r["is_warmup"] = is_warmup
                r["lookup"] = {"kind": lookup.get("kind"), "accountId": lookup["accountId"],
                               "ruleId": lookup["ruleId"]}
                docs = r.pop("docs", None)
                r["docs_in_payload"] = len(docs) if isinstance(docs, list) else None
                r["response_bytes"] = len(str(docs).encode()) if docs else 0
                per_call.append(r)

        n = len(lookups)
        for i in range(warmup):
            one_round(-i - 1, lookups[i % n], is_warmup=True)
        for i in range(iterations):
            one_round(i, lookups[i % n], is_warmup=False)
    finally:
        for client in persistent_clients.values():
            client.delete_session()
            client.close()
        if driver_client is not None:
            driver_client.close()

    measured = [c for c in per_call if not c["is_warmup"]]
    for mode in modes:
        mode_calls = [c for c in measured if c["mode"] == mode]
        if mode_calls:
            summaries[mode] = summarize([c["call_ms"] for c in mode_calls])
            summaries[mode]["mean_response_bytes"] = round(
                sum(c.get("response_bytes", 0) for c in mode_calls) / len(mode_calls), 1)
            summaries[mode]["mean_http_requests_per_call"] = round(
                sum(c.get("http_requests_per_call", 0) for c in mode_calls) / len(mode_calls), 2)

    if "driver_warm" in summaries:
        for http_mode in [m for m in modes if m in HTTP_MODES]:
            summaries.setdefault("_derived", {})[f"{http_mode}_over_driver_ms"] = round(
                summaries[http_mode]["mean_ms"] - summaries["driver_warm"]["mean_ms"], 3)

    summary_path = write_run(config, modes, per_call, summaries, extra=extra)
    return {"summaries": summaries, "summary_path": str(summary_path), "per_call_count": len(measured)}
