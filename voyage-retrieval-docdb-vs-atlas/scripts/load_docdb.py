#!/usr/bin/env python3
"""Embed and load the corpus into Amazon DocumentDB (Scenarios 0-2).

- Embeds documents in batches with retries + resumable progress.
- Creates per-model collections: <name>_baseline and <name>_voyage,
  because a DocumentDB vector index cannot be compound.
- Creates HNSW vector indexes (and optional Text Index v2 for the hybrid leg).

Usage:  python scripts/load_docdb.py [--scenario 2] [--drop-existing]
Requires DOCDB_URI (Terraform output) and the corpus in data/generated/.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from bench.adapters import DOCDB_COLLECTIONS, DOCDB_DB, VECTOR_FIELD
from bench.config import load_config
from bench.embeddings import make_embedder

PROGRESS = ROOT / ".cache" / "load_docdb_progress.json"
BATCH = 64


def ensure_corpus() -> None:
    """Generate the synthetic corpus if data/generated/ is missing (it is
    gitignored, so a fresh clone does not have it)."""
    marker = ROOT / "data" / "generated" / "agronomy.jsonl"
    if marker.exists():
        return
    import subprocess

    print("data/generated/ missing — running data/generate_corpus.py ...")
    subprocess.run([sys.executable, str(ROOT / "data" / "generate_corpus.py")],
                   check=True)


def load_corpus(cfg):
    """Load corpus docs (synthetic or mapped local export)."""
    if cfg.data_source == "local_export":
        return load_local_export(cfg)
    ensure_corpus()
    docs = {}
    for name in DOCDB_COLLECTIONS:
        docs[name] = [json.loads(l) for l in open(ROOT / "data" / "generated" / f"{name}.jsonl")]
    return docs


def load_local_export(cfg):
    """Load a private MongoDB Extended JSON export, mapping field names via a
    small config file; pre-existing vector fields are ignored by default."""
    import bson.json_util

    mapping = {}
    map_path = ROOT / cfg.local_field_map
    if map_path.exists():
        mapping = json.loads(map_path.read_text())
    # expected mapping shape: {"agronomy": {"text": "sourceField", ...}, ...}
    docs = {}
    for name in DOCDB_COLLECTIONS:
        path = Path(cfg.local_export_dir) / f"{name}.json"
        if not path.exists():
            continue
        field_map = mapping.get(name, {})
        raw = bson.json_util.loads(path.read_text())
        out = []
        for d in raw:
            doc = {}
            for target, src in field_map.items():
                if src in d:
                    doc[target] = d[src]
            doc["_id"] = d.get("_id")
            out.append(doc)
        docs[name] = out
    return docs


def create_vector_index(collection, field: str, dims: int, cfg) -> None:
    """HNSW vector index via createIndexes with vectorOptions.

    DocumentDB syntax requires the special "vector" key type:
      db.coll.createIndex({<field>: "vector"}, {vectorOptions: {...}})
    Passing {<field>: 1} would silently create a plain index instead.
    """
    try:
        collection.create_index(
            [(field, "vector")],
            vectorOptions={
                "type": "hnsw",
                "dimensions": dims,
                "similarity": "cosine",
                "m": cfg.hnsw_m,
                "efConstruction": cfg.hnsw_ef_construction,
            },
            name="vector_idx")
        print(f"  created HNSW vector index on {collection.name}.{field}")
    except Exception as e:  # noqa: BLE001
        print(f"  vector index on {collection.name}: {e}")


def create_text_index(collection) -> None:
    try:
        collection.create_index([("text", "text")], textIndexVersion=2, name="text_idx_v2")
    except Exception as e:  # noqa: BLE001
        print(f"  text index on {collection.name}: {e}")


def wait_vector_index_ready(collection, field: str, embedder, timeout_s: int = 600) -> None:
    """Poll with a test $vectorSearch until the HNSW build is done.

    DocumentDB builds the vector index asynchronously: createIndex returns
    immediately and queries behave as if the collection were empty until the
    graph is ready. Benchmarking too early silently scores 0.
    """
    print(f"  waiting for {collection.name} HNSW index to serve queries", flush=True)
    t0 = time.time()
    vec = embedder.embed(["seed treatment for wheat sowing"], input_type="query")[0]
    while time.time() - t0 < timeout_s:
        try:
            if list(collection.aggregate([{"$vectorSearch": {
                    "index": "vector_idx", "path": field, "queryVector": vec,
                    "numCandidates": 100, "limit": 1}}])):
                print(f"  {collection.name} index ready in {time.time() - t0:.0f}s")
                return
        except Exception as e:  # noqa: BLE001 — index may still be registering
            print(f"    (not ready: {e})")
        time.sleep(10)
    raise TimeoutError(
        f"{collection.name} vector index did not serve a query within {timeout_s}s; "
        "check the index state in the DocumentDB console before benchmarking.")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--scenario", type=int, required=True, choices=[0, 1, 2])
    ap.add_argument("--drop-existing", action="store_true")
    ap.add_argument("--no-cache", action="store_true")
    args = ap.parse_args()

    cfg = load_config()
    if not os.environ.get("DOCDB_URI"):
        print(
            "ERROR: DOCDB_URI not set. Get it from "
            "`terraform -chdir=terraform output -raw docdb_connection_string`."
        )
        return 1
    from pymongo import MongoClient, ReplaceOne

    ca = os.environ.get("DOCDB_TLS_CA", "/etc/ssl/certs/global-bundle.pem")
    client = MongoClient(
        os.environ["DOCDB_URI"], tls=True, tlsCAFile=ca if os.path.exists(ca) else None
    )
    db = client[DOCDB_DB]

    use_voyage = args.scenario == 2
    field = VECTOR_FIELD["voyage" if use_voyage else "baseline"]
    if use_voyage:
        embedder = make_embedder(
            f"voyage:{cfg.docdb_embedding_model}",
            cfg.docdb_embedding_dimensions,
            cache=not args.no_cache,
        )
    else:
        embedder = make_embedder(
            cfg.docdb_baseline_embedding_model,
            cfg.docdb_embedding_dimensions,
            cache=not args.no_cache,
        )

    corpus = load_corpus(cfg)
    progress = json.loads(PROGRESS.read_text()) if PROGRESS.exists() else {}

    for name in DOCDB_COLLECTIONS:
        docs = corpus.get(name, [])
        if not docs:
            continue
        col = db[f"{name}_{'voyage' if use_voyage else 'baseline'}"]
        if args.drop_existing:
            col.drop()
            # reset resume state or the loader will skip re-uploading everything
            progress.pop(f"{args.scenario}:{name}", None)
        text_field = "textContent" if name == "products" else "text"
        # embed in resumable batches
        done = progress.get(f"{args.scenario}:{name}", 0)
        if done:
            print(f"  {col.name}: resuming from doc {done}/{len(docs)}")
        t0 = time.time()
        for start in range(done, len(docs), BATCH):
            batch = docs[start : start + BATCH]
            texts = [d.get(text_field, "") for d in batch]
            vecs = embedder.embed(texts, input_type="document")
            for d, v in zip(batch, vecs):
                d["_id"] = d["_id"]
                d[field] = v
            ops = []
            for d in batch:
                ops.append(ReplaceOne({"_id": d["_id"]}, d, upsert=True))
            col.bulk_write(ops, ordered=False)
            progress[f"{args.scenario}:{name}"] = start + len(batch)
            PROGRESS.parent.mkdir(parents=True, exist_ok=True)
            PROGRESS.write_text(json.dumps(progress))
            rate = (start + len(batch) - done) / max(time.time() - t0, 1e-9)
            eta = (len(docs) - start - len(batch)) / max(rate, 1e-9)
            print(f"  {col.name}: {start + len(batch)}/{len(docs)} docs "
                  f"({rate:.1f} docs/s, ETA {eta / 60:.0f} min)", flush=True)
        print(f"  {col.name}: {len(docs)} docs embedded+loaded ({time.time() - t0:.0f}s)")

        create_vector_index(col, field, cfg.docdb_embedding_dimensions, cfg)
        if name != "products" and cfg.hybrid_enabled:
            create_text_index(col)
        wait_vector_index_ready(col, field, embedder)

    print("Done — all collections loaded and their vector indexes are serving queries. "
          "You can benchmark now.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
