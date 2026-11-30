"""Preflight checks for Scenario 3 (Atlas). Fails with clear messages.

Checks (verified against official docs — see README links):
  1. MongoDB server version is 9.0+ (required by the $rerank stage).
  2. Storage auto-scaling is enabled (required by autoEmbed on M10+).
  3. Native Reranking project setting: cannot be read via a stable public API,
     so we attempt $rerank and, if unavailable, print the manual Atlas UI step.
"""

from __future__ import annotations

from .adapters import DOCDB_COLLECTIONS
from .config import Config


def run_preflight(cfg: Config) -> bool:
    from pymongo import MongoClient

    ok = True
    client = MongoClient(cfg.atlas_uri, serverSelectionTimeoutMS=10000)
    try:
        info = client.server_info()
        version_str = info.get("version", "unknown")
        print(f"[+] Atlas reachable; MongoDB version {version_str}")
        if tuple(int(x) for x in version_str.split(".")[:2]) < (9, 0):
            ok = False
            print(
                f"[!] Native Reranking ($rerank) requires MongoDB 9.0+; "
                f"cluster runs {version_str}. Options: re-provision "
                "atlas-cluster-provisioning with MONGODB_VERSION=9.0 (or newer), "
                "or set ATLAS_RERANKER_MODEL=none and use client-side Voyage "
                "rerank as a clearly-labeled deviation."
            )
        else:
            print("[+] MongoDB version satisfies $rerank (9.0+)")
    except Exception as e:  # noqa: BLE001
        ok = False
        print(f"[!] Could not reach Atlas: {e}")
        print(
            "    Check ATLAS_URI and the runner IP in the Atlas network "
            "access list (Project -> Network Access)."
        )
        return False

    # Storage auto-scaling: inspect via cluster metadata if permitted.
    print(
        "[~] Storage auto-scaling cannot be verified from the data plane. "
        "Verify in Atlas UI: Cluster -> Edit Configuration -> 'Auto-Scaling' "
        "storage is enabled (required by autoEmbed on M10+ clusters). "
        "atlas-cluster-provisioning enables compute auto-scaling by default."
    )

    # Native reranking project setting: probe with a tiny $rerank.
    if cfg.atlas_reranker_model.lower() != "none":
        try:
            col = client[cfg.atlas_database][DOCDB_COLLECTIONS[0]]
            list(
                col.aggregate(
                    [
                        {"$limit": 1},
                        {
                            "$rerank": {
                                "query": {"text": "test"},
                                "path": "text",
                                "numDocsToRerank": 1,
                                "model": cfg.atlas_reranker_model,
                            }
                        },
                    ]
                )
            )
            print("[+] $rerank stage accepted (Native Reranking enabled)")
        except Exception as e:  # noqa: BLE001
            ok = False
            print(f"[!] $rerank not available: {e}")
            print(
                "    Manual step: Atlas UI -> Project Settings -> enable "
                "'Native Reranking: $rerank in the Aggregation Pipeline' "
                "(Project Owner role). $rerank is a Preview feature."
            )
    return ok
