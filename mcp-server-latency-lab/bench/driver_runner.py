"""Driver-side runners: warm driver, and find+count as the MCP tool runs it."""

from __future__ import annotations

import time
from typing import Any

from pymongo import MongoClient


def ping(client: MongoClient) -> float:
    t0 = time.perf_counter()
    client.admin.command("ping")
    return (time.perf_counter() - t0) * 1000


def cluster_info(client: MongoClient) -> dict:
    """Version, plus provider/region tags from `hello` when available."""
    info = {"mongodb_version": None, "provider": None, "region": None}
    hello = client.admin.command("hello")
    info["mongodb_version"] = hello.get("maxWireVersion") and client.server_info().get("version")
    tags = hello.get("tags") or {}
    # Atlas tags topology attributes like provider/region on the replica-set
    # config members; hello tags carry them on some tiers.
    info["provider"] = tags.get("provider") or tags.get("atlasClusterProvider")
    info["region"] = tags.get("region") or tags.get("atlasClusterRegion")
    if info["provider"] is None:
        for member in client.admin.command("replSetGetConfig")["config"]["members"]:
            tags_m = member.get("tags") or {}
            if "provider" in tags_m or "region" in tags_m:
                info["provider"] = tags_m.get("provider")
                info["region"] = tags_m.get("region")
                break
    return info


def driver_find(client: MongoClient, database: str, collection: str, filter_doc: dict,
                projection: dict | None = None, limit: int = 10) -> dict:
    """Warm-driver find. Returns docs, timing, response bytes."""
    coll = client[database][collection]
    t0 = time.perf_counter()
    cursor = coll.find(filter_doc, projection, limit=limit)
    docs = list(cursor)
    elapsed_ms = (time.perf_counter() - t0) * 1000
    return {
        "call_ms": round(elapsed_ms, 3),
        "docs": docs,
        "doc_count": len(docs),
        "total_count": None,
        "raw_text_bytes": 0,
        "stages": {"find_ms": round(elapsed_ms, 3)},
    }


def driver_find_plus_count(client: MongoClient, database: str, collection: str,
                           filter_doc: dict, projection: dict | None = None,
                           limit: int = 10) -> dict:
    """PyMongo find + count_documents on the same filter, the way the MCP
    `find` tool runs them: the count is unlimited (ignores `limit`) and runs
    concurrently with the cursor drain (verified in the pinned server's
    find tool source). This isolates the database-side cost the MCP tool adds
    compared with a plain find.
    """
    coll = client[database][collection]
    find_ms = count_ms = 0.0
    docs: list[dict] = []

    t_total = time.perf_counter()
    t0 = time.perf_counter()
    cursor = coll.find(filter_doc, projection, limit=limit)
    docs = list(cursor)
    find_ms = (time.perf_counter() - t0) * 1000
    t1 = time.perf_counter()
    total = coll.count_documents(filter_doc)
    count_ms = (time.perf_counter() - t1) * 1000
    total_ms = (time.perf_counter() - t_total) * 1000

    return {
        "call_ms": round(total_ms, 3),
        "docs": docs,
        "doc_count": len(docs),
        "total_count": total,
        "raw_text_bytes": 0,
        "stages": {"find_ms": round(find_ms, 3), "count_ms": round(count_ms, 3)},
    }


def explain_filter(client: MongoClient, database: str, collection: str,
                   filter_doc: dict) -> dict:
    """executionStats explain for the exact filter (including wrapper fields)."""
    coll = client[database][collection]
    plan = coll.find(filter_doc).explain("executionStats")
    exec_stats = plan.get("executionStats", {})
    winning = plan.get("queryPlanner", {}).get("winningPlan", {})
    stages = []

    def walk(node: dict):
        if not isinstance(node, dict):
            return
        stages.append(node)
        for key in ("inputStage", "input"):
            if key in node:
                walk(node[key])
        if "shards" in plan.get("queryPlanner", {}):
            return

    walk(winning)
    ix = next((s for s in stages if s.get("stage") in ("IXSCAN", "IDHACK")), None)
    return {
        "winning_plan_stages": [s.get("stage") for s in stages],
        "index_name": (ix or {}).get("indexName"),
        "index_bounds": (ix or {}).get("indexBounds"),
        "keys_examined": exec_stats.get("totalKeysExamined"),
        "docs_examined": exec_stats.get("totalDocsExamined"),
        "n_returned": exec_stats.get("nReturned"),
        "execution_time_ms": exec_stats.get("executionTimeMillis"),
        "raw": plan,
    }
