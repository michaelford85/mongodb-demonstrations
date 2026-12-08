"""Topology configuration and validation for the HTTP-topology modes.

Validated rules:
- The proxy host port must bind to 127.0.0.1 (never 0.0.0.0).
- The rendered nginx config must forward the `mcp-session-id` header;
  a mode whose rendered config drops it is rejected.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from .config import DEMO_ROOT

PROXY_MODES = ("round_robin", "sticky_session", "single_replica")
SESSION_HEADER = "mcp-session-id"
DEFAULT_PROXY_URL = "https://127.0.0.1:8443/mcp"


class TopologyConfigError(ValueError):
    pass


@dataclass
class TopologyConfig:
    proxy_mode: str = "round_robin"
    replicas: int = 2
    net_delay_ms: int = 0
    proxy_url: str = DEFAULT_PROXY_URL
    externally_managed_sessions: bool = False
    http_response_type: str = "sse"

    def __post_init__(self) -> None:
        if self.proxy_mode not in PROXY_MODES:
            raise TopologyConfigError(
                f"proxy_mode must be one of {PROXY_MODES}, got {self.proxy_mode!r}"
            )
        if self.replicas < 1:
            raise TopologyConfigError("replicas must be >= 1")
        if self.net_delay_ms < 0:
            raise TopologyConfigError("net_delay_ms must be >= 0")

    def snapshot(self) -> dict:
        return {
            "proxy_mode": self.proxy_mode,
            "replicas": self.replicas,
            "net_delay_ms": self.net_delay_ms,
            "proxy_url": self.proxy_url,
            "externally_managed_sessions": self.externally_managed_sessions,
            "http_response_type": self.http_response_type,
        }


def validate_host_port_binding(host_port_spec: str) -> None:
    """Refuse 0.0.0.0 (or ::) host-port bindings like '0.0.0.0:8443:8443'."""
    match = re.match(r"^(?P<host>[^:]+):\d+:\d+$", host_port_spec.strip())
    if not match:
        raise TopologyConfigError(f"unparseable host-port spec {host_port_spec!r}")
    host = match.group("host")
    if host in ("0.0.0.0", "::"):
        raise TopologyConfigError(
            f"refusing to publish a port on {host!r}: bind host ports to 127.0.0.1 only"
        )


def validate_nginx_forwards_session_id(nginx_conf: str | Path) -> None:
    """Reject a rendered proxy config that does not forward mcp-session-id.

    Accepts a file path or the config text itself.
    nginx forwards request headers by default, but an explicit
    proxy_set_header for the session header is what this lab requires — a
    config that sets proxy_set_header without covering mcp-session-id could
    be stripping it (proxy_set_header inherits from the previous level only
    when the level defines none at all).
    """
    text = Path(nginx_conf).read_text() if isinstance(nginx_conf, Path) else str(nginx_conf)
    if "location /mcp" not in text:
        raise TopologyConfigError("nginx config has no location /mcp block")
    location_body = text.split("location /mcp", 1)[1]
    if f"proxy_set_header {SESSION_HEADER}" not in location_body:
        raise TopologyConfigError(
            "proxy config does not forward 'mcp-session-id' "
            f"(missing proxy_set_header {SESSION_HEADER} in the /mcp location)"
        )


def validate_tls_available(certs_dir: Path | None = None) -> bool:
    """True when a self-signed cert exists for the proxy (see gen_tls.sh)."""
    certs = certs_dir or DEMO_ROOT / "topology" / "certs"
    return (certs / "tls.crt").exists() and (certs / "tls.key").exists()
