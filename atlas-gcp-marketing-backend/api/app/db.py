"""MongoDB connection, collections, indexes (idempotent) and JSON Schema validators."""
from motor.motor_asyncio import AsyncIOMotorClient
from pymongo import ASCENDING, DESCENDING

from . import config

client: AsyncIOMotorClient | None = None
in_country_client: AsyncIOMotorClient | None = None


def connect():
    global client, in_country_client
    if client is None:
        client = AsyncIOMotorClient(config.get_mongodb_uri(), maxPoolSize=config.MAX_POOL_SIZE)
    if config.IN_COUNTRY_URI and in_country_client is None:
        in_country_client = AsyncIOMotorClient(config.IN_COUNTRY_URI, maxPoolSize=config.MAX_POOL_SIZE)
    return client


def db(name: str = "marketing"):
    return connect()[name]


def in_country_db(name: str = "marketing_de"):
    """The optional, isolated cluster for the regulated jurisdiction."""
    return in_country_client[name]


LEADS_VALIDATOR = {
    "$jsonSchema": {
        "required": ["country", "region", "contact"],
        "properties": {
            "country": {"bsonType": "string"},
            "region": {"bsonType": "string"},
        },
    }
}

LANDING_PAGE_VALIDATOR = {
    "$jsonSchema": {
        # Required fields only: `blocks` is polymorphic by design, so its shape
        # is not constrained. Two pages with completely different block
        # structures can therefore live in the same validated collection.
        "required": ["country", "slug", "locale", "blocks"],
        "properties": {
            "country": {"bsonType": "string"},
            "slug": {"bsonType": "string"},
            "locale": {"bsonType": "string"},
            "blocks": {"bsonType": "array"},
        },
    }
}

INDEXES = {
    "campaigns": [
        (("country", ASCENDING), ("status", ASCENDING), ("updated_at", DESCENDING)),
    ],
    "landing_pages": [
        # unique per country/slug/locale
        (("country", ASCENDING), ("slug", ASCENDING), ("locale", ASCENDING)),
    ],
    "leads": [
        (("country", ASCENDING), ("updated_at", DESCENDING)),
    ],
    "page_cache": [
        # TTL index: Atlas deletes expired cache docs lazily, so reads must
        # still filter on expiresAt > now. See routers/one_db.py.
        (("expiresAt", ASCENDING),),
    ],
    "sync_state": [],
}

TTL_SECONDS = 300


async def ensure_indexes():
    from pymongo import IndexModel, GEOSPHERE
    database = db()
    for coll, keys in INDEXES.items():
        if coll == "page_cache":
            models = [IndexModel([("expiresAt", ASCENDING)],
                                 expireAfterSeconds=TTL_SECONDS,
                                 name="ttl_expiresAt")]
        else:
            models = []
            for k in keys:
                unique = coll == "landing_pages"
                models.append(IndexModel(list(k), unique=unique))
        if models:
            await database[coll].create_indexes(models)

    await database["leads"].create_index([("farm.location", GEOSPHERE)])
    await database.create_collection("engagement_events", timeseries={
        "timeField": "ts",
        "metaField": "event_meta",
        "granularity": "hours",
    })
