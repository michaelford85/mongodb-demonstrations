#!/usr/bin/env python3
"""Seed Atlas with the synthetic routing_rules dataset.

- Creates database mcp_latency_lab, collection routing_rules.
- Bulk-loads in batches with progress output. Safe to rerun: documents are
  (accountId, rule.id, version) unique, so a rerun replaces existing docs
  with a delete+insert per batch keyed on _id derived deterministically.
- Creates both index variants:
    acct_current_rule: { accountId: 1, isCurrent: 1, "rule.id": 1 }
    acct_rule_current: { accountId: 1, "rule.id": 1, isCurrent: 1 }
- Prints final counts. Never touches the cluster itself.

Requires ATLAS_URI_RW (readWrite on mcp_latency_lab). Credentials are never
printed; connection strings are redacted in all output.

Usage:
    python scripts/seed_atlas.py [--scale default] [--drop-existing]
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

DEMO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(DEMO_ROOT))

from bench.config import COLLECTION, DATABASE, LabConfig, redact_uri  # noqa: E402
from data.generate import iter_documents, fixture_records  # noqa: E402

BATCH_SIZE = 1000


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scale", choices=["small", "default", "large"], default=None)
    parser.add_argument("--drop-existing", action="store_true",
                        help="Drop the collection before loading (fresh load)")
    parser.add_argument("--skip-data", action="store_true",
                        help="Only create indexes and print counts")
    args = parser.parse_args()

    config = LabConfig.load()
    uri = config.atlas_uri_rw
    if not uri:
        print("error: ATLAS_URI_RW is not set. Copy .env.example to .env first.", file=sys.stderr)
        return 2
    if config.ro_fell_back_to_rw:
        print("note: ATLAS_URI_RO unset; RW used for seeding (seeding always uses RW).")

    from pymongo import MongoClient, ASCENDING, InsertOne, DeleteOne, ReplaceOne

    client = MongoClient(uri, appname="mcp-latency-lab-seed")
    coll = client[DATABASE][COLLECTION]
    print(f"Target: {DATABASE}.{COLLECTION} at {redact_uri(uri)}")

    if args.drop_existing:
        print("Dropping existing collection...")
        coll.drop()

    scale = args.scale or config.doc_scale
    if not args.skip_data:
        fixture: dict[str, list] = {"typical": [], "many_version": [], "heavy": []}
        batch = []
        total = 0
        t0 = datetime.now(timezone.utc)

        def flush():
            nonlocal batch, total
            if not batch:
                return
            ops = []
            for doc in batch:
                # deterministic _id from (accountId, rule.id, version) keeps
                # reruns idempotent
                seed_id = f"{doc['accountId']}-{doc['rule']['id']}-{doc['version']}"
                import hashlib

                oid_bytes = hashlib.sha1(seed_id.encode()).digest()[:12]
                from bson import ObjectId

                doc["_id"] = ObjectId(oid_bytes)
                # iter_documents yields datetimes; the JSONL files store strings
                for field in ("effectiveFrom", "updatedAt"):
                    value = doc[field]
                    if isinstance(value, str):
                        doc[field] = datetime.fromisoformat(value).replace(tzinfo=None)
                    else:
                        doc[field] = value.replace(tzinfo=None)
                ops.append(ReplaceOne({"_id": doc["_id"]}, doc, upsert=True))
            result = coll.bulk_write(ops, ordered=False)
            total += result.upserted_count + result.modified_count
            batch = []
            if total % 10_000 < BATCH_SIZE:
                print(f"  loaded {total:,} docs ({(datetime.now(timezone.utc) - t0).total_seconds():.0f}s)")

        for doc in iter_documents(scale, config.random_seed, fixture):
            batch.append(doc)
            if len(batch) >= BATCH_SIZE:
                flush()
        flush()
        print(f"Loaded {total:,} documents.")

    print("Creating indexes...")
    coll.create_index(
        [("accountId", ASCENDING), ("isCurrent", ASCENDING), ("rule.id", ASCENDING)],
        name="acct_current_rule",
    )
    coll.create_index(
        [("accountId", ASCENDING), ("rule.id", ASCENDING), ("isCurrent", ASCENDING)],
        name="acct_rule_current",
    )

    total_docs = coll.estimated_document_count()
    accounts = len(coll.distinct("accountId"))
    current_docs = coll.count_documents({"isCurrent": True})
    print(f"Counts: {total_docs:,} documents, {accounts:,} accounts, {current_docs:,} current versions")
    print("Indexes:", json.dumps(coll.index_information(), default=str))

    fixture_path = DEMO_ROOT / "data" / "sample_lookups.json"
    if fixture_path.exists():
        data = json.loads(fixture_path.read_text())
        sample = data["lookups"][:3]
        resolved = 0
        for look in sample:
            found = coll.count_documents({"accountId": look["accountId"], "rule.id": look["ruleId"]})
            resolved += 1 if found else 0
        print(f"Fixture check: {resolved}/{len(sample)} sample lookups resolve against the loaded data")
    else:
        print("note: data/sample_lookups.json missing; run data/generate.py --write-fixture")

    client.close()
    print("Done.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
