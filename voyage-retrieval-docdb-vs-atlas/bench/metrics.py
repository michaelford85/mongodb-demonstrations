"""Retrieval quality metrics over graded relevance labels (0-3)."""

from __future__ import annotations

import math
from collections import defaultdict
from typing import Any


def _gain(rel: float) -> float:
    return 2.0**rel - 1.0


def precision_at_k(ranked: list[str], relevant: dict[str, float], k: int) -> float:
    if k <= 0:
        return 0.0
    hits = sum(1 for d in ranked[:k] if relevant.get(d, 0) > 0)
    return hits / k


def recall_at_k(ranked: list[str], relevant: dict[str, float], k: int) -> float:
    n_rel = sum(1 for r in relevant.values() if r > 0)
    if n_rel == 0:
        return 0.0
    hits = sum(1 for d in ranked[:k] if relevant.get(d, 0) > 0)
    return hits / n_rel


def mrr_at_k(ranked: list[str], relevant: dict[str, float], k: int) -> float:
    for i, d in enumerate(ranked[:k], start=1):
        if relevant.get(d, 0) > 0:
            return 1.0 / i
    return 0.0


def ndcg_at_k(ranked: list[str], relevant: dict[str, float], k: int) -> float:
    dcg = sum(_gain(relevant.get(d, 0)) / math.log2(i + 2) for i, d in enumerate(ranked[:k]))
    ideal = sorted(relevant.values(), reverse=True)[:k]
    idcg = sum(_gain(r) / math.log2(i + 2) for i, r in enumerate(ideal))
    return dcg / idcg if idcg > 0 else 0.0


def hit_rate_at_k(ranked: list[str], relevant: dict[str, float], k: int) -> float:
    return 1.0 if any(relevant.get(d, 0) > 0 for d in ranked[:k]) else 0.0


METRICS = {
    "precision": precision_at_k,
    "recall": recall_at_k,
    "mrr": mrr_at_k,
    "ndcg": ndcg_at_k,
    "hit_rate": hit_rate_at_k,
}


def evaluate_query(ranked: list[str], gold: list[dict], k: int) -> dict[str, float]:
    relevant = {g["doc_id"]: g["relevance"] for g in gold}
    return {name: fn(ranked, relevant, k) for name, fn in METRICS.items()}


def aggregate(per_query: list[dict[str, float]]) -> dict[str, float]:
    if not per_query:
        return {name: 0.0 for name in METRICS}
    return {name: sum(q[name] for q in per_query) / len(per_query) for name in METRICS}


def breakdowns(results: list[dict[str, Any]], k: int) -> dict[str, dict[str, float]]:
    """Aggregate metrics grouped by intent, language_script, and is_follow_up."""
    out: dict[str, dict[str, float]] = {}
    groups: dict[str, list[dict]] = defaultdict(list)
    for r in results:
        q = r["query"]
        groups[f"intent={q['intent']}"].append(r)
        groups[f"language_script={q['language_script']}"].append(r)
        groups[f"is_follow_up={q['is_follow_up']}"].append(r)
    for gname, rows in sorted(groups.items()):
        out[gname] = aggregate([r["metrics"] for r in rows])
    return out


def rrf_fuse(result_lists: list[list[str]], k: int = 60, top: int | None = None) -> list[str]:
    """Reciprocal Rank Fusion of multiple ranked id lists."""
    scores: dict[str, float] = defaultdict(float)
    for ranked in result_lists:
        for i, doc_id in enumerate(ranked):
            scores[doc_id] += 1.0 / (k + i + 1)
    ordered = [d for d, _ in sorted(scores.items(), key=lambda x: -x[1])]
    return ordered[:top] if top else ordered
