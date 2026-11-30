"""Cost estimator: tokens x pricing table -> USD per 1,000 queries."""

from __future__ import annotations

import json
from pathlib import Path

PRICING = Path(__file__).resolve().parent / "pricing.json"


def load_pricing() -> dict:
    return json.loads(PRICING.read_text())


def estimate_scenario(scenario: int, cfg, pricing: dict | None = None) -> dict:
    """Estimated API cost per 1,000 queries for a scenario.

    Assumes one query embedding + rerank over RERANK_CANDIDATES docs per
    query. Scenario 0/1/2 embed documents once at load time (amortized, shown
    separately); Scenario 3 bills embedding via Atlas.
    """
    p = pricing or load_pricing()
    q_tokens = p["avg_tokens_per_query"] * 1000
    r_tokens = p["avg_tokens_per_doc"] * cfg.rerank_candidates * 1000
    rows = []
    if scenario in (0, 1, 2):
        emb_key = cfg.docdb_embedding_model if scenario == 2 else cfg.docdb_baseline_embedding_model
        emb_price = p["embedding_usd_per_mtok"].get(emb_key, 0.0)
        rows.append(
            {"item": f"query embedding ({emb_key})", "usd_per_1000q": q_tokens / 1e6 * emb_price}
        )
    if scenario == 3:
        emb_price = p["embedding_usd_per_mtok"].get(f"voyage:{cfg.atlas_embedding_model}", 0.0)
        rows.append(
            {
                "item": f"query embedding via autoEmbed ({cfg.atlas_embedding_model})",
                "usd_per_1000q": q_tokens / 1e6 * emb_price,
            }
        )
    reranker = (
        cfg.docdb_reranker_model
        if scenario in (1, 2)
        else cfg.atlas_reranker_model
        if scenario == 3
        else "none"
    )
    if reranker.lower() != "none":
        rr_price = p["rerank_usd_per_mtok"].get(reranker, 0.0)
        rows.append(
            {
                "item": f"rerank x{cfg.rerank_candidates} docs ({reranker})",
                "usd_per_1000q": r_tokens / 1e6 * rr_price,
            }
        )
    return {
        "scenario": scenario,
        "rows": rows,
        "total_usd_per_1000q": sum(r["usd_per_1000q"] for r in rows),
        "infrastructure_note": "Add infrastructure cost manually in pricing.json "
        "(infrastructure_usd_per_1000_queries slot).",
    }
