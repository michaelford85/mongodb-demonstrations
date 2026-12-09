"""Chapter 4: one database instead of three."""
from datetime import datetime, timedelta, timezone

from bson import ObjectId
from fastapi import APIRouter, HTTPException

from .. import db as dbmod

router = APIRouter(prefix="/chapters/4", tags=["one-db"])

# Two landing pages with completely different block structures, same
# validated collection (the validator constrains required fields only).
BLOCK_SHAPES = [
    [{"type": "hero", "headline": "Protect your soybeans", "image_ref": "soy-rust-01"},
     {"type": "form", "fields": ["email", "farm_size_ha"], "cta": "Get the guide"}],
    [{"type": "video", "provider": "internal", "ref": "rootworm-demo-vid"},
     {"type": "product_card", "sku": "SEED-CORN-42", "price_note": None},
     {"type": "testimonial", "quote": "Our yields held up all season.", "attribution": "grower #118"}],
]


@router.post("/publish")
async def publish_campaign():
    """Publishing = multi-document TRANSACTION across campaigns and
    landing_pages. Either both commit or neither does."""
    db = dbmod.db()
    async with await db.client.start_session() as session:
        async with session.start_transaction():
            now = datetime.now(timezone.utc)
            # re-publishing is idempotent: reuse the campaign if it exists
            res = await db["campaigns"].find_one_and_update(
                {"name": "Soy Rust Watch 2026", "country": "US"},
                {"$set": {"status": "published", "updated_at": now},
                 "$setOnInsert": {
                     "region": "AMER", "channel": ["email", "web"],
                     "audience_segment_ids": [], "locales": ["en-US"],
                     "schedule": {"start": now, "end": now + timedelta(days=30)},
                     "metrics": {"sent": 0, "opens": 0, "clicks": 0, "conversions": 0},
                     "created_at": now}},
                upsert=True, return_document=True, session=session)
            # replace_one with upsert: the unique {country, slug, locale} index
            # makes re-publishing safe inside the transaction
            await db["landing_pages"].replace_one(
                {"country": "US", "slug": "soy-rust-watch", "locale": "en-US"},
                {"country": "US", "region": "AMER", "campaign_id": res["_id"],
                 "slug": "soy-rust-watch", "locale": "en-US", "version": 1,
                 "status": "published", "blocks": BLOCK_SHAPES[0],
                 "seo": {"title": "Soy Rust Watch"},
                 "published_at": now},
                upsert=True, session=session)
    # Render into page_cache (the "Redis replacement")
    await render_cache("soy-rust-watch")
    return {"published": True, "campaign_id": str(res["_id"])}


@router.get("/landing-pages")
async def landing_pages():
    """Show that one validated collection holds polymorphic block structures."""
    db = dbmod.db()
    docs = {}
    async for d in db["landing_pages"].find(
            {"slug": {"$in": ["soy-rust-watch", "rootworm-video"]}}, {"_id": 0}):
        if isinstance(d.get("published_at"), datetime):
            d["published_at"] = d["published_at"].isoformat()
        if d.get("campaign_id"):
            d["campaign_id"] = str(d["campaign_id"])
        # one representative page per slug
        docs.setdefault(d["slug"], d)
    return {"pages": list(docs.values()),
            "note": "two very different block structures, one validated collection"}


@router.get("/render/{slug}")
async def render(slug: str):
    """Read-through cache. TTL deletion is lazy, so reads must also filter
    on expiresAt > now (the TTL index only guarantees eventual cleanup)."""
    db = dbmod.db()
    now = datetime.now(timezone.utc)
    cached = await db["page_cache"].find_one({"slug": slug, "expiresAt": {"$gt": now}})
    if cached:
        return {"cache": "HIT", "slug": slug, "expires_at": cached["expiresAt"].isoformat()}
    await render_cache(slug)
    return {"cache": "MISS->filled", "slug": slug,
            "note": "reads filter on expiresAt > now because TTL deletion is not instant"}


async def render_cache(slug: str):
    db = dbmod.db()
    page = await db["landing_pages"].find_one({"slug": slug})
    if not page:
        raise HTTPException(404, "page not found; publish a campaign first")
    await db["page_cache"].update_one(
        {"slug": slug},
        {"$set": {"html": f"<h1>{page['slug']}</h1>", "expiresAt":
                  datetime.now(timezone.utc) + timedelta(seconds=dbmod.TTL_SECONDS)}},
        upsert=True)
    _ = ObjectId
