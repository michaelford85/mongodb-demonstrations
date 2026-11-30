"""Offline (credential-free) adapter for end-to-end smoke runs.

Uses deterministic token-overlap scoring over the local synthetic corpus —
no AWS, Atlas, or API keys required. Timings reflect only local CPU work and
carry no infrastructure meaning; they exist so the harness, results files,
and Streamlit dashboard can be exercised offline.
"""

from __future__ import annotations

import json
import time
from pathlib import Path

from .adapters import BaseAdapter
from .config import Config

ROOT = Path(__file__).resolve().parent.parent


def _tokens(text: str) -> set[str]:
    return {
        w for w in "".join(c if c.isalnum() else " " for c in text.lower()).split() if len(w) > 2
    }


class OfflineAdapter(BaseAdapter):
    scenario = -1  # set per instance

    def __init__(self, config: Config, scenario: int):
        self.config = config
        self.scenario = scenario
        marker = ROOT / "data" / "generated" / "agronomy.jsonl"
        if not marker.exists():
            import subprocess
            import sys

            print("data/generated/ missing — running data/generate_corpus.py ...")
            subprocess.run([sys.executable, str(ROOT / "data" / "generate_corpus.py")],
                           check=True)
        corpus = {}
        for name in ("agronomy", "products", "articles"):
            corpus[name] = [
                json.loads(l) for l in open(ROOT / "data" / "generated" / f"{name}.jsonl")
            ]
        self._corpus = corpus
        self.name = f"offline-{scenario}"

    def retrieve(self, query: dict) -> dict:
        t0 = time.perf_counter()
        text = query[self.config.query_text_field]
        qt = _tokens(text)
        pool = "products" if query["intent"] == "PRODUCTS" else "agronomy"
        scored = []
        for d in self._corpus[pool]:
            body = d.get("textContent") or d.get("text", "")
            toks = _tokens(body)
            if not toks:
                continue
            overlap = len(qt & toks) / (len(qt | toks) ** 0.5)
            f = query.get("filters") or {}
            if self.config.use_metadata_filters and f.get("crop") and d.get("crop") != f["crop"]:
                continue
            scored.append((overlap, d))
        scored.sort(key=lambda x: -x[0])
        docs = scored[: self.config.rerank_candidates]
        t_db = time.perf_counter() - t0
        t0 = time.perf_counter()
        # "rerank" leg: for offline runs, keep order (no API) but report timing
        if self.scenario in (1, 2) and self.config.docdb_reranker_model != "none":
            pass  # offline mode does not call the rerank API
        t_rr = time.perf_counter() - t0
        return {
            "results": [
                {
                    "doc_id": d["_id"],
                    "score": s,
                    "rerank_score": None,
                    "text": (d.get("textContent") or d.get("text", ""))[:400],
                }
                for s, d in docs[: self.config.top_k]
            ],
            "timings": {
                "query_embedding": 0.0,
                "database": t_db,
                "rerank": t_rr,
                "db_plus_rerank": t_db + t_rr,
                "total_retrieval": t_db + t_rr,
            },
        }

    def describe(self) -> dict:
        return {
            "scenario": self.scenario,
            "database": "offline (token overlap)",
            "notes": ["Credential-free smoke mode; not a retrieval baseline."],
        }
