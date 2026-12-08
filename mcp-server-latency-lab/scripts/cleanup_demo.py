#!/usr/bin/env python3
"""Cleanup for the MCP Server latency lab.

- Drops ONLY the mcp_latency_lab database on the cluster (never the cluster
  or any other database).
- Deletes local results/ and logs/ folders.
Requires an explicit --confirm flag. Requires ATLAS_URI_RW.

Usage:
    python scripts/cleanup_demo.py --confirm
"""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

DEMO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(DEMO_ROOT))

from bench.config import DATABASE, LabConfig, redact_uri  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--confirm", action="store_true",
                        help="Actually delete data. Without this flag nothing happens.")
    args = parser.parse_args()

    if not args.confirm:
        print("Nothing done. Re-run with --confirm to drop the demo database and local results.")
        return 1

    config = LabConfig.load()
    uri = config.atlas_uri_rw
    if uri:
        from pymongo import MongoClient

        client = MongoClient(uri, appname="mcp-latency-lab-cleanup")
        databases = client.list_database_names()
        if DATABASE not in databases:
            print(f"Database {DATABASE!r} not found on {redact_uri(uri)}; nothing to drop.")
        else:
            client.drop_database(DATABASE)
            print(f"Dropped database {DATABASE!r}.")
        remaining = [db for db in client.list_database_names()]
        print(f"Remaining databases on the cluster (untouched): {remaining}")
        client.close()
    else:
        print("ATLAS_URI_RW unset; skipping cluster cleanup (local cleanup only).")

    for folder in ("results", "logs"):
        path = DEMO_ROOT / folder
        if path.exists():
            shutil.rmtree(path)
            print(f"Removed {path}")
    print("Cleanup complete. The cluster itself was never modified.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
