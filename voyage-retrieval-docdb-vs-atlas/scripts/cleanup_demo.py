#!/usr/bin/env python3
"""Cleanup demo-owned resources. Requires --confirm.

Drops ONLY the demo-owned collections and indexes in:
  - DocumentDB database `voyage_retrieval_demo` (if DOCDB_URI is set)
  - the Atlas demo database ATLAS_DATABASE (if ATLAS_URI is set)
  - local generated data, embedding caches, results, and load progress

It NEVER drops or modifies the Atlas cluster, other databases, or users.
"""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from bench.adapters import DOCDB_DB


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--confirm", action="store_true", help="actually delete demo-owned resources")
    args = ap.parse_args()
    if not args.confirm:
        print("Refusing to run without --confirm. Nothing was deleted.")
        return 1

    import os

    from dotenv import load_dotenv

    load_dotenv(ROOT / ".env")

    from bench.config import load_config

    cfg = load_config()

    if os.environ.get("DOCDB_URI"):
        from pymongo import MongoClient

        try:
            client = MongoClient(os.environ["DOCDB_URI"], tls=True, timeoutMS=10000)
            client.drop_database(DOCDB_DB)
            print(f"[+] Dropped DocumentDB database {DOCDB_DB!r} (demo-owned only)")
        except Exception as e:  # noqa: BLE001
            print(f"[!] DocumentDB cleanup failed: {e}")
    else:
        print("[~] DOCDB_URI not set; skipping DocumentDB cleanup")

    if cfg.atlas_uri:
        from pymongo import MongoClient

        try:
            client = MongoClient(cfg.atlas_uri, timeoutMS=10000)
            client.drop_database(cfg.atlas_database)
            print(
                f"[+] Dropped Atlas demo database {cfg.atlas_database!r} "
                "(cluster and all other databases untouched)"
            )
        except Exception as e:  # noqa: BLE001
            print(f"[!] Atlas cleanup failed: {e}")
    else:
        print("[~] ATLAS_URI not set; skipping Atlas cleanup")

    for path in [ROOT / "data" / "generated", ROOT / ".cache", ROOT / "results"]:
        if path.exists():
            shutil.rmtree(path)
            print(f"[+] Deleted {path.relative_to(ROOT)}")
    print(
        "Done. The Atlas cluster itself is NOT managed by this script — "
        "tear it down with atlas-cluster-provisioning/teardown.sh, and the "
        "AWS VPC/DocumentDB stack with terraform/ (terraform destroy)."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
