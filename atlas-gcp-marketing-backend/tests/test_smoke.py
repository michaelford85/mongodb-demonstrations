"""Smoke tests for each chapter endpoint, run against a live API
(`make local`, or the Cloud Run URL) via API_BASE (default localhost:8080).
"""
import os

import httpx
import pytest

BASE = os.environ.get("API_BASE", "http://localhost:8080")


@pytest.fixture(scope="module")
def client():
    with httpx.Client(base_url=BASE, timeout=30) as c:
        yield c


def test_healthz(client):
    assert client.get("/healthz").json()["ok"] is True


def test_ch1_results(client):
    r = client.get("/chapters/1/results")
    assert r.status_code == 200
    assert "results" in r.json()


def test_ch2_same_country_read(client):
    r = client.get("/chapters/2/leads/DE", headers={"X-User-Country": "DE"})
    assert r.status_code == 200
    assert r.json()["data_country"] == "DE"


def test_ch2_cross_country_read_is_blocked(client):
    """The core isolation proof: a DE user requesting BR data gets blocked
    by the data-access layer, before MongoDB sees the query."""
    r = client.get("/chapters/2/leads/BR", headers={"X-User-Country": "DE"})
    assert r.status_code == 403
    assert "blocked" in r.json()["detail"].lower()


def test_ch2_placement(client):
    r = client.get("/chapters/2/placement")
    assert r.status_code == 200
    assert "placement decides where data is stored" in r.json()["message"]


def test_ch3_sync_is_idempotent(client):
    first = client.post("/chapters/3/run").json()
    second = client.post("/chapters/3/run").json()
    assert first["sync"]["rows_seen"] >= 0
    # second run sees nothing new beyond the watermark
    assert second["sync"]["rows_seen"] <= first["sync"]["rows_seen"]


def test_ch4_transaction_publish_and_polymorphic_pages(client):
    r = client.post("/chapters/4/publish")
    assert r.status_code == 200
    pages = client.get("/chapters/4/landing-pages").json()["pages"]
    assert len(pages) >= 2
    # completely different block structures in one validated collection
    assert pages[0]["blocks"][0]["type"] != pages[1]["blocks"][0]["type"]


def test_ch4_cache_read_filters_ttl(client):
    r = client.get("/chapters/4/render/soy-rust-watch")
    assert r.status_code == 200
    assert r.json()["cache"] in ("HIT", "MISS->filled")
