#!/usr/bin/env python3
"""Load raw text into Atlas and create autoEmbed + filter indexes (Scenario 3).

- Loads raw text documents (no vectors) into the demo database.
- Creates one autoEmbed vector search index per collection on the text field
  plus `filter` fields (crop, type), and waits for READY + initial sync.
- Optionally creates an Atlas Search index for the hybrid ($rankFusion) leg.

Prerequisites (see README): MongoDB 9.0+ for $rerank, project-level Native
Reranking enabled, storage auto-scaling enabled on the cluster (M10+).

Usage: python scripts/load_atlas.py [--drop-existing]
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from pymongo import MongoClient

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from bench.adapters import DOCDB_COLLECTIONS
from bench.config import load_config

TEXT_FIELD = {"agronomy": "text", "products": "textContent", "articles": "text"}


def index_definitions(cfg) -> dict[str, dict]:
    out = {}
    for name in DOCDB_COLLECTIONS:
        fields = [
            {
                "type": "autoEmbed",
                "modality": "text",
                "path": TEXT_FIELD[name],
                "model": cfg.atlas_embedding_model,
                "numDimensions": cfg.atlas_embedding_dimensions,
                "quantization": cfg.atlas_embedding_quantization,
                "similarity": "dotProduct",
            },
            {"type": "filter", "path": "crop"},
            {"type": "filter", "path": "type"},
        ]
        out[name] = {
            "name": f"{name}_autoembed_idx",
            "type": "vectorSearch",  # default is "search", which needs "mappings"
            "definition": {"fields": fields},
        }
    return out


def wait_index_ready(coll, index_name: str, timeout_s: int = 1800) -> float:
    t0 = time.time()
    while time.time() - t0 < timeout_s:
        for idx in coll.list_search_indexes():
            if idx.get("name") == index_name:
                status = idx.get("status", "")
                queryable = idx.get("queryable", False)
                if status == "READY" and queryable:
                    # also require any pending initial sync to be complete
                    if not idx.get("latestDefinitionVersion"):
                        continue
                    return time.time() - t0
        time.sleep(10)
    raise TimeoutError(f"index {index_name} not READY after {timeout_s}s")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--drop-existing", action="store_true")
    args = ap.parse_args()
    cfg = load_config()
    if not cfg.atlas_uri:
        print("ERROR: ATLAS_URI not set.")
        return 1

    client = MongoClient(cfg.atlas_uri)
    db = client[cfg.atlas_database]

    # 1. Load raw text (synthetic or local export via field mapping)
    sys.path.insert(0, str(ROOT / "scripts"))
    from load_docdb import ensure_corpus, load_local_export

    if cfg.data_source == "local_export":
        corpus = load_local_export(cfg)
    else:
        ensure_corpus()
        corpus = {
            name: [json.loads(l) for l in open(ROOT / "data" / "generated" / f"{name}.jsonl")]
            for name in DOCDB_COLLECTIONS
        }

    for name, docs in corpus.items():
        col = db[name]
        if args.drop_existing:
            col.drop()
        # strip any pre-existing vector fields; autoEmbed builds them server-side
        for d in docs:
            d.pop("emb_baseline", None)
            d.pop("emb_voyage", None)
        from pymongo import ReplaceOne

        ops = [ReplaceOne({"_id": d["_id"]}, d, upsert=True) for d in docs]
        if ops:
            col.bulk_write(ops, ordered=False)
        print(f"  {name}: {len(docs)} raw docs loaded")

    # 2. Create autoEmbed vector search indexes
    for name, idef in index_definitions(cfg).items():
        col = db[name]
        try:
            col.create_search_index(idef)
            print(f"  created search index {idef['name']}")
        except Exception as e:  # noqa: BLE001
            print(f"  index {idef['name']}: {e}")

    # 3. Optional Atlas Search index for hybrid ($rankFusion)
    if cfg.hybrid_enabled:
        for name in DOCDB_COLLECTIONS:
            col = db[name]
            try:
                col.create_search_index(
                    {"name": f"{name}_text_idx", "definition": {"mappings": {"dynamic": True}}}
                )
            except Exception as e:  # noqa: BLE001
                print(f"  hybrid index {name}: {e}")

    # 4. Wait for READY + initial sync; log the time taken
    print(
        "Waiting for autoEmbed indexes to reach READY and complete initial "
        "embedding sync (this can take several minutes)..."
    )
    t_all = time.time()
    for name, idef in index_definitions(cfg).items():
        waited = wait_index_ready(db[name], idef["name"])
        print(f"  {idef['name']}: READY after {waited:.0f}s")
    print(f"All indexes ready in {time.time() - t_all:.0f}s. You can now benchmark Scenario 3.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
