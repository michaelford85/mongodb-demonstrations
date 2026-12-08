#!/usr/bin/env bash
# Render the HTTP topology for a mode/replica count.
#
#   scripts/render_topology.sh <mode> <replicas>
#
# Modes: round_robin | sticky_session | single_replica
#
# Emits (both gitignored):
#   topology/nginx.conf        upstream block for the mode
#   topology/docker-compose.yml replica services for the count
#
# The mcp-session-id header flows through nginx by default in every mode;
# bench/topology_config.py validates that a mode forwards it.
set -euo pipefail
DIR="$(cd "$(dirname "$0")/.." && pwd)/topology"
MODE="${1:?mode required: round_robin|sticky_session|single_replica}"
REPLICAS="${2:?replica count required}"
case "$MODE" in
  round_robin|sticky_session|single_replica) ;;
  *) echo "error: unknown proxy mode $MODE" >&2; exit 2 ;;
esac
if ! [[ "$REPLICAS" =~ ^[0-9]+$ ]] || [ "$REPLICAS" -lt 1 ]; then
  echo "error: replicas must be a positive integer" >&2; exit 2
fi

python3 - "$DIR" "$MODE" "$REPLICAS" <<'PYEOF'
import sys
from pathlib import Path

d = Path(sys.argv[1])
mode, replicas = sys.argv[2], int(sys.argv[3])

# ── nginx.conf ────────────────────────────────────────────────────────
tpl = (d / "nginx.conf.template").read_text()
start = tpl.index("upstream mcp_backend {")
end = tpl.index("}", start) + 1
lines = ["upstream mcp_backend {"]
if mode == "sticky_session":
    lines.append("    hash $http_mcp_session_id consistent;  # affinity")
if mode == "single_replica":
    lines.append("    server mcp-1:3000;  # all traffic pinned to replica 1")
else:
    for i in range(1, replicas + 1):
        lines.append(f"    server mcp-{i}:3000;")
lines.append("}")
(d / "nginx.conf").write_text(tpl[:start] + "\n".join(lines) + tpl[end:])

# ── docker-compose.yml ───────────────────────────────────────────────
ctpl = (d / "docker-compose.yml.tmpl").read_text()
marker = "  # --- replica services are rendered here by scripts/render_topology.sh ---"
svc = []
depends = []
for i in range(1, replicas + 1):
    svc.append(f"  mcp-{i}:\n    <<: *mcp-service\n")
    depends.append(f"      - mcp-{i}")
compose = ctpl.replace(marker, marker + "\n" + "\n".join(svc))
compose = compose.replace("depends_on: []   # rendered", "depends_on:\n" + "\n".join(depends))
(d / "docker-compose.yml").write_text(compose)
print(f"Rendered topology/nginx.conf and topology/docker-compose.yml (mode={mode} replicas={replicas})")
PYEOF
