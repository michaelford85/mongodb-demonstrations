"""Scenario adapters: one interface, four retrieval designs.

    adapter.retrieve(query_record) -> {"results": [...], "timings": {...}}

Timings (seconds) are per stage: query_embedding, database, rerank, total.
DocumentDB note: DocumentDB does not support a filter parameter inside the
vector query, so metadata filters are applied AFTER the vector search by
overfetching (OVERFETCH_MULTIPLIER) and trimming. This trades recall for
precision-of-filtering; the effect is documented in the README.
"""

from __future__ import annotations

import os
import time
from typing import Any

from .config import Config
from .embeddings import EmbeddingProvider, VoyageReranker, make_embedder

OVERFETCH_MULTIPLIER = 3  # filters run post-vector-search on DocumentDB

DOCDB_COLLECTIONS = ("agronomy", "products", "articles")
VECTOR_FIELD = {"baseline": "emb_baseline", "voyage": "emb_voyage"}
DOCDB_DB = "voyage_retrieval_demo"


def percentile(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    s = sorted(values)
    idx = min(len(s) - 1, max(0, round(p / 100 * (len(s) - 1))))
    return s[idx]


def latency_summary(values: list[float]) -> dict[str, float]:
    return {
        "p50": percentile(values, 50),
        "p90": percentile(values, 90),
        "p95": percentile(values, 95),
        "p99": percentile(values, 99),
        "mean": sum(values) / len(values) if values else 0.0,
    }


class BaseAdapter:
    name: str = "base"
    scenario: int = -1
    host_database_latency: bool = True  # can we separate db from embedding time?

    def retrieve(self, query: dict[str, Any]) -> dict[str, Any]:
        raise NotImplementedError

    def describe(self) -> dict[str, Any]:
        raise NotImplementedError


# ---------------------------------------------------------------------------
# DocumentDB scenarios 0 / 1 / 2
# ---------------------------------------------------------------------------


class DocDBAdapter(BaseAdapter):
    def __init__(self, config: Config, scenario: int, client=None):
        self.config = config
        self.scenario = scenario
        self.use_voyage_embeddings = scenario == 2
        self.rerank_model = (
            None
            if scenario == 0 or config.docdb_reranker_model.lower() == "none"
            else config.docdb_reranker_model
        )
        suffix = "voyage" if self.use_voyage_embeddings else "baseline"
        self.vector_field = VECTOR_FIELD[suffix]
        self.collections = {n: f"{n}_{suffix}" for n in DOCDB_COLLECTIONS}
        self.overfetch = (
            OVERFETCH_MULTIPLIER * config.rerank_candidates
            if self.rerank_model
            else OVERFETCH_MULTIPLIER * config.top_k * 2
        )
        if self.use_voyage_embeddings:
            self.embedder: EmbeddingProvider = make_embedder(
                f"voyage:{config.docdb_embedding_model}", config.docdb_embedding_dimensions
            )
        else:
            self.embedder = make_embedder(
                config.docdb_baseline_embedding_model, config.docdb_embedding_dimensions
            )
        self._reranker: VoyageReranker | None = None
        self._client = client  # injected (tests / caller); else lazy connect
        if self._client is None:
            self._client = self._connect()
        self.db = self._client[DOCDB_DB]

    def _connect(self):
        from pymongo import MongoClient

        host = os.environ.get("DOCDB_URI")
        if not host:
            raise RuntimeError(
                "DOCDB_URI is not set. Get it from the Terraform output "
                "(terraform output -raw docdb_connection_string) or the AWS console."
            )
        import ssl  # noqa: F401

        ca = os.environ.get("DOCDB_TLS_CA", "/etc/ssl/certs/global-bundle.pem")
        return MongoClient(host, tls=True, tlsCAFile=ca if os.path.exists(ca) else None)

    # -- pipeline construction ---------------------------------------------
    def _vector_stage(self, collection: str, vector: list[float]) -> dict:
        if self.config.docdb_engine_version.startswith("8"):
            return {
                "$vectorSearch": {
                    "index": "vector_idx",
                    "path": self.vector_field,
                    "queryVector": vector,
                    "numCandidates": self.config.num_candidates,
                    "limit": self.overfetch,
                    "exact": False,
                }
            }
        # Classic operator for engine 5.0
        return {
            "$search": {
                "vectorSearch": {
                    "vector": vector,
                    "path": self.vector_field,
                    "similarity": "cosine",
                    "k": self.overfetch,
                    "efSearch": self.config.ef_search,
                }
            }
        }

    def _collection_for_query(self, query: dict) -> str:
        return "products" if query["intent"] == "PRODUCTS" else "agronomy"

    def retrieve(self, query: dict[str, Any]) -> dict[str, Any]:
        cfg = self.config
        timings: dict[str, float] = {}
        text = query[cfg.query_text_field]

        t0 = time.perf_counter()
        qvec = self.embedder.embed([text], input_type="query")[0]
        timings["query_embedding"] = time.perf_counter() - t0

        col = self.db[self.collections[self._collection_for_query(query)]]
        overfetch = self.overfetch
        if cfg.use_metadata_filters and query.get("filters"):
            overfetch = max(overfetch, cfg.top_k * 10)

        t0 = time.perf_counter()
        stages = [self._vector_stage(self._collection_for_query(query), qvec)]
        # DocumentDB only supports $meta: "textScore"; vector results arrive
        # in relevance order with no score field, so no $meta stage here.
        if cfg.use_metadata_filters and query.get("filters"):
            match: dict[str, Any] = {}
            if "crop" in query["filters"]:
                match["crop"] = query["filters"]["crop"]
            if "type" in query["filters"]:
                match["type"] = query["filters"]["type"]
            if match:
                stages.append({"$match": match})
        stages.append({"$limit": overfetch if self.rerank_model else cfg.top_k})
        t_db_start = t0
        docs = list(col.aggregate(stages))
        timings["database"] = time.perf_counter() - t0

        t0 = time.perf_counter()
        if self.rerank_model and docs:
            if self._reranker is None:
                self._reranker = VoyageReranker(model=self.rerank_model)
            cand = docs[: cfg.rerank_candidates]
            text_field = "textContent" if query["intent"] == "PRODUCTS" else "text"
            rr = self._reranker.rerank(text, [d.get(text_field, "") for d in cand], top_k=cfg.top_k)
            docs = []
            kept = {r["index"]: r for r in rr}
            for i, d in enumerate(cand):
                if i in kept:
                    d = dict(d)
                    d["rerank_score"] = kept[i]["relevance_score"]
                    docs.append(d)
        timings["rerank"] = time.perf_counter() - t0

        timings["db_plus_rerank"] = timings["database"] + timings["rerank"]
        timings["total_retrieval"] = time.perf_counter() - t_db_start

        results = [
            {
                "doc_id": d["_id"],
                "score": d.get("score"),
                "rerank_score": d.get("rerank_score"),
                "text": d.get("textContent") or d.get("text", "")[:400],
            }
            for d in docs[: cfg.top_k]
        ]
        return {"results": results, "timings": timings}

    def describe(self) -> dict[str, Any]:
        return {
            "scenario": self.scenario,
            "database": "Amazon DocumentDB",
            "collections": self.collections,
            "vector_field": self.vector_field,
            "embedding_model": self.embedder.model_name,
            "reranker": self.rerank_model or "none",
            "pipeline": [
                self._vector_stage("agronomy_voyage", "<vector>"),
                {"$match": {"crop": "<filter>"}},
                {"$limit": self.config.top_k},
            ],
            "notes": [
                (
                    "(DocumentDB limitation) Metadata filters are applied "
                    f"after the vector search; the query overfetches {self.overfetch} "
                    "candidates before filtering."
                )
            ],
        }


# ---------------------------------------------------------------------------
# Atlas scenario 3 (autoEmbed + $rerank)
# ---------------------------------------------------------------------------


def cfg_atlas_db(cfg: Config) -> str:
    return cfg.atlas_database


class AtlasAdapter(BaseAdapter):
    def __init__(self, config: Config, client=None):
        from pymongo import MongoClient

        self.config = config
        self.scenario = 3
        self._client = client or MongoClient(config.atlas_uri)
        self.db = self._client[cfg_atlas_db(config)]
        self._reranker = None

    def _pipeline(self, query: dict, collection: str, with_rerank: bool = True) -> list[dict]:
        cfg = self.config
        vs: dict[str, Any] = {
            "index": f"{collection}_autoembed_idx",
            "path": "text" if collection != "products" else "textContent",
            "query": query[cfg.query_text_field],
            "limit": cfg.rerank_candidates
            if with_rerank and cfg.atlas_reranker_model.lower() != "none"
            else cfg.top_k,
        }
        if cfg.use_metadata_filters and query.get("filters"):
            f: dict[str, Any] = {}
            if "crop" in query["filters"]:
                f["crop"] = query["filters"]["crop"]
            if "type" in query["filters"]:
                f["type"] = query["filters"]["type"]
            if f:
                vs["filter"] = f
        stages = [{"$vectorSearch": vs}, {"$addFields": {"score": {"$meta": "vectorSearchScore"}}}]
        if with_rerank and cfg.atlas_reranker_model.lower() != "none":
            text_path = vs["path"]
            stages.append(
                {
                    "$rerank": {
                        "query": {"text": query[cfg.query_text_field]},
                        "path": text_path,
                        "numDocsToRerank": cfg.rerank_candidates,
                        "model": cfg.atlas_reranker_model,
                    }
                }
            )
            stages.append({"$addFields": {"rerank_score": {"$meta": "score"}}})
        stages.append({"$limit": cfg.top_k})
        stages.append(
            {
                "$project": {
                    "text": {"$ifNull": ["$textContent", "$text"]},
                    "score": 1,
                    "rerank_score": 1,
                }
            }
        )
        return stages

    def _collection_for_query(self, query: dict) -> str:
        return "products" if query["intent"] == "PRODUCTS" else "agronomy"

    def retrieve(self, query: dict[str, Any]) -> dict[str, Any]:
        col = self.db[self._collection_for_query(query)]
        t0 = time.perf_counter()
        docs = list(col.aggregate(self._pipeline(query, self._collection_for_query(query))))
        total = time.perf_counter() - t0
        timings = {
            "query_embedding": 0.0,  # happens inside Atlas (autoEmbed)
            "database": total,
            "rerank": None,
            "total_retrieval": total,
            "db_plus_rerank": total,
        }
        # Break out $rerank time where possible: time the same pipeline
        # without the rerank stage on a sample basis (done by the harness).
        return {
            "results": [
                {
                    "doc_id": d["_id"],
                    "score": d.get("score"),
                    "rerank_score": d.get("rerank_score"),
                    "text": (d.get("text") or "")[:400],
                }
                for d in docs
            ],
            "timings": timings,
        }

    def rerank_breakout(self, query: dict) -> tuple[float, float]:
        """Time pipelines with and without $rerank to isolate rerank cost."""
        col = self.db[self._collection_for_query(query)]
        t0 = time.perf_counter()
        list(col.aggregate(self._pipeline(query, self._collection_for_query(query), True)))
        with_r = time.perf_counter() - t0
        t0 = time.perf_counter()
        list(col.aggregate(self._pipeline(query, self._collection_for_query(query), False)))
        without_r = time.perf_counter() - t0
        return without_r, with_r

    def describe(self) -> dict[str, Any]:
        cfg = self.config
        return {
            "scenario": 3,
            "database": "MongoDB Atlas",
            "collections": list(DOCDB_COLLECTIONS),
            "index": {
                "fields": [
                    {
                        "type": "autoEmbed",
                        "modality": "text",
                        "path": "text",
                        "model": cfg.atlas_embedding_model,
                        "numDimensions": cfg.atlas_embedding_dimensions,
                        "quantization": cfg.atlas_embedding_quantization,
                        "similarity": "dotProduct",
                    },
                    {"type": "filter", "path": "crop"},
                    {"type": "filter", "path": "type"},
                ]
            },
            "reranker": cfg.atlas_reranker_model,
            "pipeline": self._pipeline(
                {cfg.query_text_field: "<query text>", "filters": {"crop": "<crop>"}}, "agronomy"
            ),
            "notes": [
                (
                    "$rerank is a Preview feature; requires MongoDB 9.0+ and "
                    "the project-level Native Reranking setting."
                )
            ],
        }
