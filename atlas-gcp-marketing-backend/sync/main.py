"""Cloud Run job entrypoint: BigQuery -> Atlas idempotent sync."""
import os
import sys
from pymongo import MongoClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from sync.bq_to_atlas import run_sync, react_to_changes  # noqa: E402


class Cfg:
    DEMO_MODE = "gcp"
    PROJECT_ID = os.environ.get("GCP_PROJECT_ID", "")
    MONGODB_URI = os.environ.get("MONGODB_URI", "")
    BQ_DATASET = os.environ.get("BQ_DATASET", "marketing_lake")
    LOCAL_BQ_FALLBACK_FILE = os.environ.get("LOCAL_BQ_FALLBACK_FILE", "")

    @staticmethod
    def get_mongodb_uri():
        return Cfg.MONGODB_URI


if __name__ == "__main__":
    client = MongoClient(os.environ["MONGODB_URI"], maxPoolSize=10)
    db = client[os.environ.get("MONGODB_DB", "marketing")]
    result = run_sync(db, Cfg)
    result["change_stream_effects"] = react_to_changes(db)
    print(result)  # Cloud Run job logs
