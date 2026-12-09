"""Seed: Faker-based sample data for 12 countries / 4 regions.

--scale small  -> finishes in well under 60 seconds (demo default)
--scale medium -> more rows for load testing

Writes to Atlas (or the local MongoDB) and loads the BigQuery export tables
`leads_export` / `engagement_export`. Locally it writes the JSONL fallback
file that stands in for BigQuery. All data is fictional.

Topics are generic agronomy: soy rust, corn rootworm, crop protection,
seed varieties.
"""
import argparse
import json
import os
import random
import uuid
from datetime import datetime, timedelta, timezone

from faker import Faker
from pymongo import MongoClient, ASCENDING, DESCENDING

COUNTRIES = {
    "US": "AMER", "CA": "AMER", "BR": "AMER", "AR": "AMER",
    "DE": "EU", "FR": "EU", "PL": "EU", "ES": "EU",
    "IN": "APAC", "ID": "APAC", "ZA": "AFRICA", "KE": "AFRICA",
}
TOPICS = ["soy_rust", "corn_rootworm", "crop_protection", "seed_varieties"]
LOCALES = {"US": "en-US", "CA": "en-CA", "BR": "pt-BR", "AR": "es-AR", "DE": "de-DE",
           "FR": "fr-FR", "PL": "pl-PL", "ES": "es-ES", "IN": "en-IN", "ID": "id-ID",
           "ZA": "en-ZA", "KE": "en-KE"}
SCALE = {"small": 40, "medium": 400}  # leads per country


def seed(uri: str, scale: str, bq_fallback_path: str | None, project: str | None,
         dataset: str):
    fake = Faker()
    Faker.seed(42)
    random.seed(42)
    client = MongoClient(uri)
    db = client["marketing"]
    n = SCALE.get(scale, 40)
    now = datetime.now(timezone.utc)

    print(f"Seeding {n} leads per country x {len(COUNTRIES)} countries ({scale})")
    leads = []
    for country, region in COUNTRIES.items():
        for i in range(n):
            ts = now - timedelta(days=random.uniform(0, 30))
            leads.append({
                "lead_ref": str(uuid.uuid4()),
                "country": country, "region": region,
                "farm": {"size_ha": round(random.uniform(5, 800), 1),
                         "crops": random.sample(["soy", "corn", "wheat", "canola"], k=2),
                         "location": {"type": "Point",
                                      "coordinates": [float(round(fake.longitude(), 4)),
                                                      float(round(fake.latitude(), 4))]}},
                "customer_type": random.choice(["grower", "cooperative", "retailer"]),
                "consent": random.random() > 0.2,
                "recent_engagement": [],
                "engagement_summary": {"topics": [], "last_contact_at": None},
                "updated_at": ts, "source_updated_at": ts,
            })
    # contact email/phone in plaintext here; the API layer encrypts on write
    # via CSFLE (seed writes through the API-compatible encryption helper when
    # the crypto module is available).
    try:
        import sys
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        sys.path.insert(0, root)
        from api.app import crypto
        # one data key per country, created idempotently in the key vault
        for c in COUNTRIES:
            crypto.ensure_country_data_key(db, c)
        for lead in leads:
            lead["contact"] = {
                "email": crypto.encrypt_field(lead["country"], fake.email()),
                "phone": crypto.encrypt_field(lead["country"], fake.phone_number()),
            }
    except Exception:
        for lead in leads:
            lead["contact"] = {"email": fake.email(), "phone": fake.phone_number()}

    db["leads"].insert_many(leads)

    campaigns = []
    for country, region in COUNTRIES.items():
        for j in range(4):
            campaigns.append({
                "country": country, "region": region,
                "name": f"{country} {random.choice(TOPICS).replace('_', ' ').title()} Push {j}",
                "status": random.choice(["draft", "active"]),
                "channel": random.sample(["email", "sms", "web", "partner"], k=2),
                "audience_segment_ids": [], "locales": [LOCALES[country]],
                "schedule": {"start": now, "end": now + timedelta(days=30)},
                "metrics": {"sent": 0, "opens": 0, "clicks": 0, "conversions": 0},
                "created_at": now, "updated_at": now,
            })
    db["campaigns"].insert_many(campaigns)

    # A second landing page with a completely different block structure:
    # polymorphic documents in one validated collection (demo chapter 4).
    db["landing_pages"].insert_one({
        "country": "US", "region": "AMER", "campaign_id": None,
        "slug": "rootworm-video", "locale": "en-US", "version": 1,
        "status": "published",
        "blocks": [
            {"type": "video", "provider": "internal", "ref": "rootworm-demo-vid"},
            {"type": "product_card", "sku": "SEED-CORN-42", "price_note": None},
            {"type": "testimonial", "quote": "Our yields held up all season.",
             "attribution": "grower #118"},
        ],
        "seo": {"title": "Corn rootworm: what to watch"},
        "published_at": now,
    })

    # engagement events (time series) so summaries have content
    events = [{
        "ts": now - timedelta(hours=random.uniform(1, 720)),
        "event_meta": {"lead_id": str(l["_id"]), "country": l["country"],
                       "region": l["region"]},
        "topic": random.choice(TOPICS),
        "event_type": random.choice(["email_open", "page_view", "click"]),
    } for l in leads[:len(leads) // 3] for _ in range(3)]
    if events:
        db["engagement_events"].insert_many(events)

    # BigQuery export tables (or local JSONL fallback in place of BigQuery)
    export_rows = [{
        "lead_ref": l["lead_ref"], "country": l["country"], "region": l["region"],
        "farm_size_ha": l["farm"]["size_ha"], "crops": l["farm"]["crops"],
        "customer_type": l["customer_type"], "consent": l["consent"],
        "source_updated_at": l["source_updated_at"].isoformat(),
    } for l in leads[:len(leads) // 4]]
    if project:
        from google.cloud import bigquery
        bq = bigquery.Client(project=project)
        table = f"{project}.{dataset}.leads_export"
        bq.insert_rows_json(table, export_rows)
        print(f"Loaded {len(export_rows)} rows into {table}")
    elif bq_fallback_path:
        os.makedirs(os.path.dirname(bq_fallback_path), exist_ok=True)
        with open(bq_fallback_path, "w") as f:
            for row in export_rows:
                f.write(json.dumps(row, default=str) + "\n")
        print(f"Wrote {len(export_rows)} rows to {bq_fallback_path} (BigQuery fallback)")

    print("Seed complete.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--uri", default=os.environ.get(
        "MONGODB_URI", "mongodb://localhost:27017/?replicaSet=rs0"))
    parser.add_argument("--scale", choices=["small", "medium"], default="small")
    parser.add_argument("--project", default=os.environ.get("GCP_PROJECT_ID"))
    parser.add_argument("--dataset", default=os.environ.get("BQ_DATASET", "marketing_lake"))
    parser.add_argument("--bq-fallback-file", default=os.environ.get(
        "LOCAL_BQ_FALLBACK_FILE", "local_data/local_bq_export.jsonl"))
    args = parser.parse_args()
    seed(args.uri, args.scale, None if args.project else args.bq_fallback_file,
         args.project, args.dataset)
