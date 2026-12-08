import os
import shutil
import subprocess
from pathlib import Path

import pytest

from bench.http_modes import HttpMcpClient, HttpTiming
from bench.topology_config import (
    PROXY_MODES,
    TopologyConfig,
    TopologyConfigError,
    validate_host_port_binding,
    validate_nginx_forwards_session_id,
)

ROOT = Path(__file__).resolve().parents[1]


def test_refuses_0000_host_port():
    with pytest.raises(TopologyConfigError, match="refusing to publish"):
        validate_host_port_binding("0.0.0.0:8443:8443")
    with pytest.raises(TopologyConfigError):
        validate_host_port_binding(":::8443:8443")
    validate_host_port_binding("127.0.0.1:8443:8443")  # ok


def test_proxy_mode_validation():
    with pytest.raises(TopologyConfigError):
        TopologyConfig(proxy_mode="least_conn")
    for mode in PROXY_MODES:
        TopologyConfig(proxy_mode=mode)


def test_rendered_nginx_must_forward_session_id():
    good = "location /mcp {\n  proxy_set_header mcp-session-id $http_mcp_session_id;\n}"
    validate_nginx_forwards_session_id(good)
    bad = "location /mcp {\n  proxy_set_header x-request-id $request_id;\n}"
    with pytest.raises(TopologyConfigError, match="mcp-session-id"):
        validate_nginx_forwards_session_id(bad)


def test_render_topology_outputs():
    try:
        subprocess.run(["bash", str(ROOT / "scripts" / "render_topology.sh"),
                        "sticky_session", "3"], check=True, capture_output=True)
        conf = (ROOT / "topology" / "nginx.conf").read_text()
        compose = (ROOT / "topology" / "docker-compose.yml").read_text()
        validate_nginx_forwards_session_id(conf)
        assert "hash $http_mcp_session_id consistent" in conf
        assert "mcp-3:3000" in conf and "mcp-4:3000" not in conf
        assert "mcp-3:" in compose

        subprocess.run(["bash", str(ROOT / "scripts" / "render_topology.sh"),
                        "single_replica", "2"], check=True, capture_output=True)
        conf = (ROOT / "topology" / "nginx.conf").read_text()
        assert "pinned to replica 1" in conf
    finally:
        for name in ("nginx.conf", "docker-compose.yml"):
            path = ROOT / "topology" / name
            if path.exists():
                path.unlink()


class _FakeResponse:
    status_code = 200
    headers = {"mcp-session-id": "sid-1", "x-upstream": "10.0.0.11:3000",
               "x-request-id": "req-9", "content-type": "application/json"}
    _body = ('{"jsonrpc":"2.0","id":2,"result":{"content":[],'
             '"structuredContent":{"documents":[{"_id":"a"}],"queryResultsCount":7}}}')

    def read(self):
        pass

    @property
    def text(self):
        return self._body

    def json(self):
        import json
        return json.loads(self._body)


class _FakeStream:
    def __init__(self, response):
        self._response = response

    def __enter__(self):
        return self._response

    def __exit__(self, *exc):
        return False


class _FakeHttpClient:
    """Stands in for httpx.Client; records requests, returns canned responses."""

    def __init__(self):
        self.requests = []

    def stream(self, method, url, json=None, headers=None):
        self.requests.append(json["method"])
        return _FakeStream(_FakeResponse())

    def delete(self, url, headers=None):
        self.requests.append("delete")
        return _FakeResponse()

    def close(self):
        pass


def test_http_timing_hooks_with_mock_transport(monkeypatch):
    client = HttpMcpClient("https://127.0.0.1:8443/mcp")
    monkeypatch.setattr(client, "_client", _FakeHttpClient())
    assert client.session_id is None

    result = client.call_find("db", "coll", {"accountId": "x"})

    assert client.session_id == "sid-1"
    assert result.session_id == "sid-1"
    assert result.upstream == "10.0.0.11:3000"
    assert result.doc_count == 1
    assert result.total_count == 7
    assert result.http_requests_per_call == 1
    timing = result.timings[0]
    assert timing.kind == "tools/call"
    assert timing.status == 200
    assert timing.request_id == "req-9"
    assert timing.ttfb_ms >= 0 and timing.total_ms >= timing.ttfb_ms


def test_http_timing_record_fields():
    t = HttpTiming(kind="tools/call")
    assert t.total_ms == 0.0 and t.status == 0


def test_session_per_call_counts_all_requests(monkeypatch):
    """Regression: session setup requests (initialize, notification, DELETE)
    must be included in the per-call request count and timings — a
    session-per-call runtime pays them on every call."""
    client = HttpMcpClient("https://127.0.0.1:8443/mcp")
    fake = _FakeHttpClient()
    monkeypatch.setattr(client, "_client", fake)
    t0 = __import__("time").perf_counter()
    client.initialize()
    result = client.call_find("db", "coll", {"accountId": "x"})
    client.delete_session()
    result.call_ms = (__import__("time").perf_counter() - t0) * 1000
    result.timings = list(client.last_timings)
    assert fake.requests == ["initialize", "notifications/initialized", "tools/call", "delete"]
    assert result.http_requests_per_call == 4
