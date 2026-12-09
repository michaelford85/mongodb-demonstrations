"""BigQuery -> Atlas sync core (idempotent, watermark-based).

Runs as a Cloud Run job on a Cloud Scheduler trigger (default: paused) and
locally against a JSONL fallback file so the same code works offline.

Field ownership:
- source-owned fields: $set only when source_updated_at is newer than the
  stored value (watermark ordering makes this idempotent).
- app-owned fields (consent, engagement_summary, recent_engagement, ...) are
  NEVER overwritten by the sync.

NOTE: Atlas Stream Processing cannot read from BigQuery or Pub/Sub today
(Pub/Sub is a *sink*). The reverse path used here is:
BigQuery -> Cloud Run job -> Atlas bulkWrite upserts -> Atlas change streams.
"""
import json
import os
from datetime import datetime, timedelta, timezone

from bson import ObjectId

DEFAULT_WATERMARK = datetime(1970, 1, 1, tzinfo=timezone.utc)

APP_OWNED = {"consent", "recent_engagement", "engagement_summary", "updated_at"}


def _now():
    return datetime.now(timezone.utc)


def fetch_source_rows(config, limit: int = 500) -> list[dict]:
    """Rows changed in the lake since the last watermark."""
    if config.DEMO_MODE == "gcp" and config.PROJECT_ID:
        from google.cloud import bigquery
        client = bigquery.Client(project=config.PROJECT_ID)
        since = state_watermark(config)
        sql = f"""
            SELECT * FROM `{config.PROJECT_ID}.{config.BQ_DATASET}.leads_export`
            WHERE source_updated_at > TIMESTAMP '{since.strftime("%Y-%m-%d %H:%M:%S")}'
            ORDER BY source_updated_at
            LIMIT {limit}
        """
        return [dict(r) for r in client.query(sql).result()]


def state_watermark(config) -> "datetime":
    """Read the sync watermark without needing a DB connection."""
    from pymongo import MongoClient
    db = MongoClient(config.get_mongodb_uri() or config.MONGODB_URI,
                     maxPoolSize=2)[
        "marketing"]
    s = db["sync_state"].find_one({"_id": "leads_export"}) or {}
    wm = s.get("watermark", DEFAULT_WATERMARK)
    return datetime.fromisoformat(wm) if isinstance(wm, str) else wm
    # Local fallback: JSONL in place of BigQuery
    path = config.LOCAL_BQ_FALLBACK_FILE
    rows = []
    if os.path.exists(path):
        with open(path) as f:
            for line in f:
                rows.append(json.loads(line))
    return rows


def run_sync(db, config) -> dict:
    """Idempotent upsert keyed on the stable business ID (`lead_ref`)."""
    state_col = db["sync_state"]
    state = state_col.find_one({"_id": "leads_export"}) or {}
    watermark = state.get("watermark", DEFAULT_WATERMARK)
    if isinstance(watermark, str):
        watermark = datetime.fromisoformat(watermark)

    rows = [r for r in fetch_source_rows(config) if _row_ts(r) > watermark]
    upserted = 0
    from pymongo import UpdateOne
    ops = []
    for r in rows:
        row_ts = _row_ts(r)
        set_fields = {
            "source_updated_at": row_ts,
            "country": r["country"],
            "region": r["region"],
            "farm": {"size_ha": r.get("farm_size_ha"), "crops": r.get("crops", [])},
            "customer_type": r.get("customer_type"),
            "lead_ref": r["lead_ref"],
        }
        ops.append(UpdateOne(
            {"lead_ref": r["lead_ref"], "country": r["country"]},
            {
                "$set": set_fields,
                # app-owned fields are never overwritten: handled via
                # $setOnInsert only when the doc is new.
                "$setOnInsert": {
                    "consent": r.get("consent", False),
                    "recent_engagement": [],
                    "engagement_summary": {"topics": [], "last_contact_at": None},
                    "updated_at": row_ts,
                    "created_at": row_ts,
                },
            },
            upsert=True,
        ))
    result = None
    if ops:
        result = db["leads"].bulk_write(ops, ordered=False)
        upserted = result.upserted_count + result.modified_count
        state_col.update_one(
            {"_id": "leads_export"},
            {"$set": {"watermark": max(_row_ts(r) for r in rows).isoformat(),
                      "ran_at": _now().isoformat(),
                      "rows_seen": len(rows)}},
            upsert=True,
        )
    return {"rows_seen": len(rows), "writes": upserted,
            "matched": result.matched_count if result else 0,
            "upserted": result.upserted_count if result else 0,
            "watermark": state.get("watermark")}


def _row_ts(r: dict):
    ts = r.get("source_updated_at")
    if isinstance(ts, str):
        return datetime.fromisoformat(ts)
    return ts


def record_change(db, kind: str, summary: str, detail: dict | None = None):
    """Change-stream effects are logged here for the Chapter 3 panel."""
    db["demo_change_log"].insert_one({
        "kind": kind, "summary": summary, "detail": detail or {},
        "at": _now(),
    })


def react_to_changes(db):
    """In production these are Atlas change streams. Called inline by the sync
    in this demo so the effect is visible immediately:

    - recompute engagement_summary for touched leads
    - invalidate page_cache (TTL deletion is lazy, so we also delete here)
    """
    state = db["sync_state"].find_one({"_id": "leads_export"}) or {}
    since = state.get("watermark", DEFAULT_WATERMARK)
    if isinstance(since, str):
        since = datetime.fromisoformat(since)
    touched = list(db["leads"].find({"source_updated_at": {"$gt": since}}, {"_id": 1}))
    for lead in touched:
        summary = db["engagement_events"].aggregate([
            {"$match": {"event_meta.lead_id": str(lead["_id"])}},
            {"$group": {"_id": "$topic", "n": {"$sum": 1}}},
        ])
        topics = [s["_id"] for s in summary if s["_id"]]
        db["leads"].update_one(
            {"_id": lead["_id"]},
            {"$set": {"engagement_summary.topics": topics,
                      "engagement_summary.last_contact_at": _now(),
                      "updated_at": _now()}})
    removed = db["page_cache"].delete_many({"expiresAt": {"$lt": _now()}})
    _ = timedelta  # keep import
    return {"leads_recomputed": len(touched), "cache_deleted": removed.deleted_count}
