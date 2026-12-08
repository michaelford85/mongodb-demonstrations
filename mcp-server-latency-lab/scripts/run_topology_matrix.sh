#!/usr/bin/env bash
# Scripted experiment matrix for the HTTP topology.
#
# Prerequisites:
#   - .env with ATLAS_URI_RO (the topology servers use it as their
#     preconfigured connection; never the RW uri)
#   - Docker running
#   - the dataset seeded (scripts/seed_atlas.py)
#
# Usage:
#   ./scripts/run_topology_matrix.sh [iterations]
#
# Experiments (results land in results/ with a labeled topology snapshot):
#   1. driver floor:        driver_warm vs http_persistent (single_replica, no delay)
#   2. session setup cost:  http_session_per_call vs http_persistent (single_replica)
#   3. implicit instances:  http_external_session_new_id vs ..._reused_id
#   4. affinity:            round_robin vs sticky_session (persistent + reused-id)
#   5. TLS per request:     http_persistent vs http_persistent_new_tls
#   6. distance x round trips: experiments 1, 2, 4 with NET_DELAY_MS 0/5/20
set -euo pipefail
cd "$(dirname "$0")/.."

ITERATIONS="${1:-20}"
PY=".venv/bin/python"
COMPOSE="docker compose -f topology/docker-compose.yml"

if [ ! -f .env ]; then
  echo "error: .env not found; copy .env.example and set ATLAS_URI_RO first" >&2
  exit 2
fi

run_cli() { # modes proxy-mode replicas delay externally label
  local modes="$1" pmode="$2" replicas="$3" delay="$4" ext="$5"
  echo "=== $modes | proxy=$pmode replicas=$replicas delay=${delay}ms ext=$ext | iter=$ITERATIONS ==="
  NET_DELAY_MS="$delay" MDB_MCP_EXTERNALLY_MANAGED_SESSIONS="$ext" \
  MCP_REPLICAS="$replicas" PROXY_MODE="$pmode" \
    make -s topology-up
  sleep 2  # let nginx resolve upstreams
  $PY -m bench run-http --modes "$modes" --proxy-mode "$pmode" --replicas "$replicas" \
    --net-delay-ms "$delay" ${ext:+--externally-managed-sessions} --iterations "$ITERATIONS"
  make -s topology-down
}

# 1. driver floor
run_cli "driver_warm,http_persistent" single_replica 1 0 ""
# 2. session setup cost
run_cli "http_session_per_call,http_persistent" single_replica 1 0 ""
# 3. implicit instance creation
run_cli "http_external_session_new_id,http_external_session_reused_id" single_replica 1 0 "true"
# 4. affinity
run_cli "http_persistent,http_external_session_reused_id" round_robin 2 0 "true"
run_cli "http_persistent,http_external_session_reused_id" sticky_session 2 0 "true"
# 5. TLS per request
run_cli "http_persistent,http_persistent_new_tls" single_replica 1 0 ""
# 6. distance multiplier on 1, 2, 4
for delay in 0 5 20; do
  run_cli "driver_warm,http_persistent" single_replica 1 "$delay" ""
  run_cli "http_session_per_call,http_persistent" single_replica 1 "$delay" ""
  run_cli "http_persistent,http_external_session_reused_id" round_robin 2 "$delay" "true"
done

make -s topology-down
echo "Matrix complete. Compare runs in results/ (Streamlit → HTTP topology tab)."
