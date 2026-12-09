"""Chapter 3: BigQuery -> Atlas sync, plus change-stream reactions."""
from fastapi import APIRouter

import sys
from pathlib import Path

from .. import db as dbmod, config

# The sync core is shared with the Cloud Run job (sync/bq_to_atlas.py).
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from sync.bq_to_atlas import run_sync, react_to_changes  # noqa: E402

router = APIRouter(prefix="/chapters/3", tags=["sync"])


@router.post("/run")
async def run():
    """Run the sync live. Idempotent: a second run upserts nothing new."""
    # the sync core is synchronous pymongo; give it a short-lived sync client
    from pymongo import MongoClient
    sync_db = MongoClient(config.get_mongodb_uri() or config.MONGODB_URI,
                          maxPoolSize=2)["marketing"]
    result = run_sync(sync_db, config)
    effects = react_to_changes(sync_db)
    return {"sync": result, "change_stream_effects": effects}


@router.get("/state")
async def state():
    db = dbmod.db()
    docs = []
    async for d in db["demo_change_log"].find({}, {"_id": 0}).sort("at", -1).limit(20):
        d["at"] = str(d.get("at"))
        docs.append(d)
    wm = await db["sync_state"].find_one({"_id": "leads_export"}, {"_id": 0})
    return {"watermark": wm, "recent_changes": list(reversed(docs)),
            "label": "change streams on Atlas (never 'from BigQuery')"}
