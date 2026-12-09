"""Configuration: env vars, with Secret Manager used on GCP for the Atlas URI."""
import os
import json

DEMO_MODE = os.environ.get("DEMO_MODE", "gcp")  # "local" or "gcp"
PROJECT_ID = os.environ.get("GCP_PROJECT_ID", "")

MONGODB_URI = os.environ.get("MONGODB_URI", "mongodb://localhost:27017/?replicaSet=rs0")

# Low maxPoolSize: Cloud Run scales instances out under load, and each instance
# opens its own pool. A high pool size per instance causes connection storms on
# the cluster. See README "Why maxPoolSize=10".
MAX_POOL_SIZE = int(os.environ.get("MAX_POOL_SIZE", "10"))

# Optional in-country cluster (Terraform `enable_in_country_cluster`).
IN_COUNTRY_URI = os.environ.get("IN_COUNTRY_MONGODB_URI", "")
IN_COUNTRY_CODE = os.environ.get("IN_COUNTRY_CODE", "DE").lower()

# BigQuery (leave empty locally: JSONL fallback is used instead)
BQ_DATASET = os.environ.get("BQ_DATASET", "marketing_lake")
LOCAL_BQ_FALLBACK_FILE = os.environ.get("LOCAL_BQ_FALLBACK_FILE", "local_data/local_bq_export.jsonl")

# CSFLE master keys: on GCP each country's master key lives in Cloud KMS;
# locally a single base64 local key is used for every country.
LOCAL_KMS_MASTER_KEY = os.environ.get("LOCAL_KMS_MASTER_KEY", "")
KMS_KEYRING = os.environ.get("KMS_KEYRING", "acme-marketing-demo")
KMS_LOCATION = os.environ.get("KMS_LOCATION", "us-central1")


def get_mongodb_uri() -> str:
    """On GCP, prefer the Secret Manager secret; fall back to env var."""
    if MONGODB_URI:
        return MONGODB_URI
    if DEMO_MODE == "gcp" and PROJECT_ID:
        try:
            from google.cloud import secretmanager
            client = secretmanager.SecretManagerServiceClient()
            name = f"projects/{PROJECT_ID}/secrets/mongodb-connection-string/versions/latest"
            return client.access_secret_version(request={"name": name}).payload.data.decode()
        except Exception:
            return ""
    return ""
