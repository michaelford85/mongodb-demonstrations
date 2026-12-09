"""Chapter 1: performance at the sample workload."""
import asyncio
import random
from datetime import datetime, timezone

from fastapi import APIRouter, Body

from .. import db as dbmod

router = APIRouter(prefix="/chapters/1", tags=["performance"])

# Deployed by Terraform in up to 3 regions; each job instance records which
# region it ran from so the UI can chart cross-continent latency.
DEFAULT_REGIONS = ["us-central1", "europe-west3", "asia-south1"]


def _region_name(ip_hint: str = "") -> str:
    import os
    return os.environ.get("LOADTEST_REGION", "us-central1")


def _simulate_rates(rates: list[int], regions: list[str]) -> list[dict]:
    """Local/offline fallback: synthesize a plausible result set.

    On GCP the real numbers come from the headless Locust `loadtest` Cloud Run
    job (see loadtest/locustfile.py) writing to `loadtest_results`.
    """
    results = []
    for region in regions:
        base = {"us-central1": 12, "europe-west3": 85, "asia-south1": 140}[region]
        for rate in rates:
            load = min(rate, 1500)
            p50 = base + load / 25
            results.append({
                "region": region, "target_ops_sec": rate,
                "throughput_ops_sec": round(load * 0.8 / max(p50 / 100, 1) / 4, 1),
                "p50_ms": round(p50, 1),
                "p95_ms": round(p50 * 2.6 + random.random() * 8, 1),
                "p99_ms": round(p50 * 4.1 + random.random() * 20, 1),
                "source": "simulated", "at": datetime.now(timezone.utc),
            })
    return results


@router.post("/run")
async def run_loadtest(spec: dict = Body(default={})):
    rates = spec.get("rates", [5, 150, 1500])
    regions = spec.get("regions", DEFAULT_REGIONS)
    db = dbmod.db()
    import os
    if os.environ.get("DEMO_MODE") == "local" or not os.environ.get("GCP_PROJECT_ID"):
        results = _simulate_rates(rates, regions)
        db["loadtest_results"].insert_many(results)
        return {"triggered": False, "saved": len(results),
                "note": "simulated locally; on GCP this triggers the loadtest Cloud Run job"}

    # GCP: run the headless Locust Cloud Run job(s) in every region and let
    # THEM write results; poll briefly so the demo button shows fresh numbers.
    try:
        from google.cloud import run_v2
        client = run_v2.JobsClient()
        project = os.environ["GCP_PROJECT_ID"]
        jobs = [f"projects/{project}/locations/{r}/jobs/loadtest-{r}" for r in regions]
        before = (await db["loadtest_results"].find_one({}, {"_id": 1, "at": 1},
                                                         sort=[("at", -1)]) or {}).get("at")
        for name in jobs:
            client.run_job(request={"name": name})
        # return immediately; the UI polls /results for fresh rows
        return {"triggered": True, "jobs": jobs, "poll": True}
    except Exception as exc:
        return {"triggered": False, "error": str(exc)}


@router.get("/results")
async def results():
    db = dbmod.db()
    docs = {}
    async for d in db["loadtest_results"].find({}, {"_id": 0}).sort("at", -1).limit(120):
        d["at"] = d["at"].isoformat() if hasattr(d.get("at"), "isoformat") else str(d.get("at"))
        # keep only the newest row per (region, target rate); Safari-safe ISO dates
        docs.setdefault((d["region"], d["target_ops_sec"]), d)
    # Most recent saved run is always shown, so a live run is never required.
    return {"results": list(docs.values())}
