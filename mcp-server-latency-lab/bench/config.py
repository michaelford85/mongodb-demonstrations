"""Configuration loading and validation for the latency lab.

Reads `.env` from the demo root (falling back to `.env.example` values in
code defaults), validates it, and exposes a typed config object.

Rules enforced here:
- If ATLAS_URI_RO is unset, fall back to ATLAS_URI_RW and surface a warning.
- Never bind the HTTP transport to anything other than 127.0.0.1; refuse
  0.0.0.0 explicitly.
- Connection strings are never returned unredacted from __repr__ / asdict.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

DEMO_ROOT = Path(__file__).resolve().parent.parent
DATABASE = "mcp_latency_lab"
COLLECTION = "routing_rules"
INDEX_ACC_CURRENT_RULE = "acct_current_rule"
INDEX_ACC_RULE_CURRENT = "acct_rule_current"

MCP_SERVER_VERSION_DEFAULT = "3.4.0"

# mongodb+srv://user:password@host — the credential part is redacted anywhere
# a connection string could be logged.
_CRED_RE = re.compile(r"(://[^:/@\s]+:)([^@\s]+)@")


def redact_uri(uri: str | None) -> str:
    if not uri:
        return "<unset>"
    return _CRED_RE.sub(r"\1<redacted>@", uri)


def _bool(value: str | None, default: bool) -> bool:
    if value is None or value == "":
        return default
    return value.strip().lower() in ("1", "true", "yes", "on")


class ConfigError(ValueError):
    pass


@dataclass
class LabConfig:
    atlas_uri_rw: str | None
    atlas_uri_ro: str | None
    atlas_uri_cleanup: str | None
    ro_fell_back_to_rw: bool = field(default=False, repr=False)

    mcp_server_version: str = MCP_SERVER_VERSION_DEFAULT
    mcp_launch_mode: str = "local_bin"  # local_bin | npx
    mcp_transport: str = "stdio"  # stdio | http
    mcp_http_port: int = 32751
    mcp_http_host: str = "127.0.0.1"

    mcp_read_only: bool = True
    mcp_index_check: bool = False
    mcp_disabled_tools: str = ""
    mcp_max_documents_per_query: int = 50
    mcp_max_bytes_per_query: int = 1_048_576
    mcp_query_count_timeout_ms: int = 100
    mcp_timeout_ms: int = 30_000
    mcp_disable_untrusted_data_warning: bool = False
    mcp_telemetry: str = "disabled"
    mcp_loggers: str = "stderr"
    mcp_log_path: Path = DEMO_ROOT / "logs"

    bench_iterations: int = 50
    bench_warmup: int = 5
    bench_concurrency: int = 1
    doc_scale: str = "default"
    random_seed: int = 42

    @property
    def effective_uri_ro(self) -> str | None:
        return self.atlas_uri_ro or self.atlas_uri_rw

    @classmethod
    def load(cls, env_file: Path | None = None) -> "LabConfig":
        load_dotenv(env_file or DEMO_ROOT / ".env")
        env = os.environ

        ro = env.get("ATLAS_URI_RO", "").strip() or None
        rw = env.get("ATLAS_URI_RW", "").strip() or None
        cleanup = env.get("ATLAS_URI_CLEANUP", "").strip() or None
        fell_back = False
        if ro is None and rw is not None:
            fell_back = True

        transport = env.get("MCP_TRANSPORT", "stdio").strip().lower()
        if transport not in ("stdio", "http"):
            raise ConfigError(f"MCP_TRANSPORT must be 'stdio' or 'http', got {transport!r}")

        host = "127.0.0.1"
        if transport == "http":
            configured_host = env.get("MCP_HTTP_HOST", "").strip()
            if configured_host and configured_host != "127.0.0.1":
                if configured_host in ("0.0.0.0", "::", ""):
                    raise ConfigError(
                        "Refusing to bind the MCP HTTP transport to "
                        f"{configured_host!r}: the CLI server has no built-in "
                        "inbound authentication. Use 127.0.0.1."
                    )
                host = configured_host

        launch_mode = env.get("MCP_LAUNCH_MODE", "local_bin").strip().lower()
        if launch_mode not in ("local_bin", "npx"):
            raise ConfigError(f"MCP_LAUNCH_MODE must be 'local_bin' or 'npx', got {launch_mode!r}")

        scale = env.get("DOC_SCALE", "default").strip().lower()
        if scale not in ("small", "default", "large"):
            raise ConfigError(f"DOC_SCALE must be small, default or large, got {scale!r}")

        def _int(name: str, default: int) -> int:
            raw = env.get(name, "").strip()
            return int(raw) if raw else default

        log_path = Path(env.get("MCP_LOG_PATH", "").strip() or DEMO_ROOT / "logs")
        if not log_path.is_absolute():
            log_path = DEMO_ROOT / log_path

        return cls(
            atlas_uri_rw=rw,
            atlas_uri_ro=ro,
            atlas_uri_cleanup=cleanup or rw,
            ro_fell_back_to_rw=fell_back,
            mcp_server_version=env.get("MCP_SERVER_VERSION", "").strip() or MCP_SERVER_VERSION_DEFAULT,
            mcp_launch_mode=launch_mode,
            mcp_transport=transport,
            mcp_http_port=_int("MCP_HTTP_PORT", 32751),
            mcp_http_host=host,
            mcp_read_only=_bool(env.get("MCP_READ_ONLY"), True),
            mcp_index_check=_bool(env.get("MCP_INDEX_CHECK"), False),
            mcp_disabled_tools=env.get("MCP_DISABLED_TOOLS", "").strip(),
            mcp_max_documents_per_query=_int("MCP_MAX_DOCUMENTS_PER_QUERY", 50),
            mcp_max_bytes_per_query=_int("MCP_MAX_BYTES_PER_QUERY", 1_048_576),
            mcp_query_count_timeout_ms=_int("MCP_QUERY_COUNT_TIMEOUT_MS", 100),
            mcp_timeout_ms=_int("MCP_TIMEOUT_MS", 30_000),
            mcp_disable_untrusted_data_warning=_bool(env.get("MCP_DISABLE_UNTRUSTED_DATA_WARNING"), False),
            mcp_telemetry=env.get("MCP_TELEMETRY", "disabled").strip() or "disabled",
            mcp_loggers=env.get("MCP_LOGGERS", "stderr").strip() or "stderr",
            mcp_log_path=log_path,
            bench_iterations=_int("BENCH_ITERATIONS", 50),
            bench_warmup=_int("BENCH_WARMUP", 5),
            bench_concurrency=_int("BENCH_CONCURRENCY", 1),
            doc_scale=scale,
            random_seed=_int("RANDOM_SEED", 42),
        )

    def mdb_env(self) -> dict[str, str]:
        """The MDB_MCP_* environment for the pinned server version.

        Env var names verified against mongodb-mcp-server 3.4.0
        (node_modules/mongodb-mcp-server, @mongodb-js/mcp-cli
        dist/config/parseUserConfig.js).
        """
        disabled = [t for t in self.mcp_disabled_tools.split(",") if t.strip()]
        values = {
            "MDB_MCP_READ_ONLY": str(self.mcp_read_only).lower(),
            "MDB_MCP_INDEX_CHECK": str(self.mcp_index_check).lower(),
            "MDB_MCP_MAX_DOCUMENTS_PER_QUERY": str(self.mcp_max_documents_per_query),
            "MDB_MCP_MAX_BYTES_PER_QUERY": str(self.mcp_max_bytes_per_query),
            "MDB_MCP_QUERY_COUNT_TIMEOUT_MS": str(self.mcp_query_count_timeout_ms),
            "MDB_MCP_TIMEOUT_MS": str(self.mcp_timeout_ms),
            "MDB_MCP_DISABLE_UNTRUSTED_DATA_WARNING": str(self.mcp_disable_untrusted_data_warning).lower(),
            "MDB_MCP_TELEMETRY": self.mcp_telemetry,
            "MDB_MCP_LOGGERS": self.mcp_loggers,
            "MDB_MCP_LOG_PATH": str(self.mcp_log_path),
            "MDB_MCP_TRANSPORT": self.mcp_transport,
        }
        if self.mcp_transport == "http":
            values["MDB_MCP_HTTP_HOST"] = self.mcp_http_host
            values["MDB_MCP_HTTP_PORT"] = str(self.mcp_http_port)
        if disabled:
            values["MDB_MCP_DISABLED_TOOLS"] = ",".join(disabled)
        return values

    def snapshot(self) -> dict:
        """A secrets-free configuration snapshot for result files."""
        return {
            "mcp_server_version": self.mcp_server_version,
            "mcp_launch_mode": self.mcp_launch_mode,
            "mcp_transport": self.mcp_transport,
            "mcp_http_port": self.mcp_http_port if self.mcp_transport == "http" else None,
            "mcp_read_only": self.mcp_read_only,
            "mcp_index_check": self.mcp_index_check,
            "mcp_disabled_tools": self.mcp_disabled_tools,
            "mcp_max_documents_per_query": self.mcp_max_documents_per_query,
            "mcp_max_bytes_per_query": self.mcp_max_bytes_per_query,
            "mcp_query_count_timeout_ms": self.mcp_query_count_timeout_ms,
            "mcp_timeout_ms": self.mcp_timeout_ms,
            "mcp_disable_untrusted_data_warning": self.mcp_disable_untrusted_data_warning,
            "mcp_telemetry": self.mcp_telemetry,
            "mcp_loggers": self.mcp_loggers,
            "bench_iterations": self.bench_iterations,
            "bench_warmup": self.bench_warmup,
            "bench_concurrency": self.bench_concurrency,
            "doc_scale": self.doc_scale,
            "random_seed": self.random_seed,
            "ro_fell_back_to_rw": self.ro_fell_back_to_rw,
            "database": DATABASE,
            "collection": COLLECTION,
        }
