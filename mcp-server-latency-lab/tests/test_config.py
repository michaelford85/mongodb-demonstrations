import os

import pytest

from bench.config import ConfigError, LabConfig, redact_uri


@pytest.fixture
def clean_env(monkeypatch):
    # never let tests read the real .env (offline, deterministic, no secrets)
    import bench.config

    monkeypatch.setattr(bench.config, "load_dotenv", lambda *a, **k: None)
    for key in [
        "ATLAS_URI_RW", "ATLAS_URI_RO", "ATLAS_URI_CLEANUP", "MCP_TRANSPORT", "MCP_HTTP_HOST", "MCP_LAUNCH_MODE",
        "MCP_READ_ONLY", "MCP_INDEX_CHECK", "MCP_DISABLED_TOOLS", "MCP_MAX_DOCUMENTS_PER_QUERY",
        "MCP_MAX_BYTES_PER_QUERY", "MCP_QUERY_COUNT_TIMEOUT_MS", "MCP_TIMEOUT_MS",
        "MCP_DISABLE_UNTRUSTED_DATA_WARNING", "MCP_TELEMETRY", "MCP_LOGGERS", "MCP_LOG_PATH",
        "BENCH_ITERATIONS", "BENCH_WARMUP", "BENCH_CONCURRENCY", "DOC_SCALE", "RANDOM_SEED",
    ]:
        monkeypatch.delenv(key, raising=False)
    yield


def test_fallback_warning_flag_when_ro_missing(clean_env, monkeypatch):
    monkeypatch.setenv("ATLAS_URI_RW", "mongodb+srv://u:p@example.com/")
    config = LabConfig.load()
    assert config.ro_fell_back_to_rw is True
    assert config.effective_uri_ro == "mongodb+srv://u:p@example.com/"


def test_no_fallback_when_ro_set(clean_env, monkeypatch):
    monkeypatch.setenv("ATLAS_URI_RW", "mongodb+srv://u:p@example.com/")
    monkeypatch.setenv("ATLAS_URI_RO", "mongodb+srv://ro:ro@example.com/")
    config = LabConfig.load()
    assert config.ro_fell_back_to_rw is False
    assert config.effective_uri_ro == "mongodb+srv://ro:ro@example.com/"


def test_refuses_0000_binding(clean_env, monkeypatch):
    monkeypatch.setenv("MCP_TRANSPORT", "http")
    monkeypatch.setenv("MCP_HTTP_HOST", "0.0.0.0")
    with pytest.raises(ConfigError, match="Refusing to bind"):
        LabConfig.load()


def test_invalid_transport_rejected(clean_env, monkeypatch):
    monkeypatch.setenv("MCP_TRANSPORT", "grpc")
    with pytest.raises(ConfigError):
        LabConfig.load()


def test_mdb_env_names_match_pinned_version(clean_env, monkeypatch):
    monkeypatch.setenv("MCP_TRANSPORT", "http")
    config = LabConfig.load()
    env = config.mdb_env()
    # verified against mongodb-mcp-server 3.4.0 parseUserConfig.js
    for key in [
        "MDB_MCP_READ_ONLY", "MDB_MCP_INDEX_CHECK", "MDB_MCP_MAX_DOCUMENTS_PER_QUERY",
        "MDB_MCP_MAX_BYTES_PER_QUERY", "MDB_MCP_QUERY_COUNT_TIMEOUT_MS", "MDB_MCP_TIMEOUT_MS",
        "MDB_MCP_DISABLE_UNTRUSTED_DATA_WARNING", "MDB_MCP_TELEMETRY", "MDB_MCP_LOGGERS",
        "MDB_MCP_LOG_PATH", "MDB_MCP_TRANSPORT", "MDB_MCP_HTTP_HOST", "MDB_MCP_HTTP_PORT",
    ]:
        assert key in env, key


def test_snapshot_has_no_secrets(clean_env, monkeypatch):
    monkeypatch.setenv("ATLAS_URI_RW", "mongodb+srv://u:secretpw@example.com/")
    config = LabConfig.load()
    snap = config.snapshot()
    assert "secretpw" not in str(snap)
    assert "ATLAS_URI" not in str(snap)


def test_redact_uri_hides_credentials():
    redacted = redact_uri("mongodb+srv://appuser:supersecret@cluster.example.net/")
    assert "supersecret" not in redacted
    assert "appuser" in redacted and "<redacted>" in redacted
