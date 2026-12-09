"""Headless Locust load test for Chapter 1.

Runs as a Cloud Run job (once per target region) or locally. Writes p50/p95/
p99, throughput and the source region into the Atlas collection
`loadtest_results`, which the UI charts.
"""
import json
import os
import random
import statistics
import time
from datetime import datetime, timezone

from locust import HttpUser, task, between
from locust.env import Environment
from locust.stats import stats_history

REGIONS = ["us-central1", "europe-west3", "asia-south1"]
API_PATHS = ["/chapters/2/leads/US", "/chapters/4/render/soy-rust-watch"]
WRITE_PATHS = ["/chapters/3/state"]

REGION = os.environ.get("LOADTEST_REGION", "us-central1")
TARGET_OPS = int(os.environ.get("LOADTEST_OPS", "150"))
MONGODB_URI = os.environ["MONGODB_URI"]


class MarketingUser(HttpUser):
    host = os.environ.get("API_BASE", "http://localhost:8081")
    wait_time = between(0.01, 0.02)

    @task(8)
    def read(self):
        # 80/20 read/write
        self.client.get(random.choice(API_PATHS),
                        headers={"X-User-Country": "US"}, name="/read")

    @task(2)
    def write(self):
        self.client.get(random.choice(WRITE_PATHS), name="/write")


def save_results(env: Environment):
    from pymongo import MongoClient
    db = MongoClient(MONGODB_URI)["marketing"]
    docs = []
    for stat in env.runner.stats.entries.values():
        if stat.num_requests == 0:
            continue
        docs.append({
            "region": REGION,
            "target_ops_sec": TARGET_OPS,
            "throughput_ops_sec": round(stat.current_rps, 1),
            "p50_ms": stat.get_response_time_percentile(0.5),
            "p95_ms": stat.get_response_time_percentile(0.95),
            "p99_ms": stat.get_response_time_percentile(0.99),
            "source": "locust",
            "at": datetime.now(timezone.utc),
        })
    if docs:
        db["loadtest_results"].insert_many(docs)
        print(json.dumps(docs, indent=2, default=str))


if __name__ == "__main__":
    env = Environment(user_classes=[MarketingUser])
    env.create_local_runner()
    env.runner.start(20, spawn_rate=10)  # 20 concurrent users ~= target ops/sec
    time.sleep(int(os.environ.get("LOADTEST_SECONDS", "30")))
    env.runner.quit()
    save_results(env)
