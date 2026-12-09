#!/usr/bin/env bash
# Three-point timing + gap-signature + edge + affinity checks.
#
# Vantage points:
#   (a) in-network : inside the client container, direct to a replica over
#                    plain HTTP by service name
#   (b) edge       : same container, through the TLS proxy, keep-alive on
#   (c) remote     : this host through the proxy, with NET_DELAY_MS one-way
#                    delay applied on the proxy ingress, at 0/10/25/35 ms
#
# Everything is bounded: 20 warmup + 100 timed calls per configuration
# (pass ITERATIONS/WARMUP to override). Results land in results/ as
# vantage-*.json; merged replica logs land in topology/logs/ for the
# gap-signature check.
set -uo pipefail
cd "$(dirname "$0")/.."

ITERATIONS="${ITERATIONS:-100}"
WARMUP="${WARMUP:-20}"
PY=".venv/bin/python"
COMPOSE="docker compose --env-file .env -f topology/docker-compose.yml"
CLIENT="docker compose --env-file .env -f topology/docker-compose.yml run --rm client"
VANTAGE="python -m bench.vantage"

run_vantage() { # mode label vantage delay extra-args...
  local mode="$1" label="$2" vantage="$3" delay="$4"; shift 4
  echo "=== $label (delay=${delay}ms) ==="
  if [ "$mode" = "driver" ]; then
    $CLIENT $VANTAGE --mode driver --label "$label" --vantage "$vantage" \
      --delay-ms "$delay" --iterations "$ITERATIONS" --warmup "$WARMUP" || return 1
  else
    $CLIENT $VANTAGE --mode http --url "$1" --label "$label" --vantage "$vantage" \
      --delay-ms "$delay" --iterations "$ITERATIONS" --warmup "$WARMUP" "${@:2}" || return 1
  fi
}

host_vantage() { # label delay extra-args...
  local label="$1" delay="$2"; shift 2
  echo "=== $label (delay=${delay}ms) ==="
  $PY -m bench.vantage --mode http --url https://127.0.0.1:8443/mcp \
    --label "$label" --vantage remote --delay-ms "$delay" \
    --iterations "$ITERATIONS" --warmup "$WARMUP" "$@" || return 1
}

echo "########## Check 2: three-point timing (persistent session) ##########"
# bring the topology up: 2 replicas, single_replica proxy (one stable upstream
# for the persistent session), no delay
PROXY_MODE=single_replica ./scripts/render_topology.sh single_replica 2 >/dev/null
MDB_MCP_EXTERNALLY_MANAGED_SESSIONS=false NET_DELAY_MS=0 make -s topology-up PROXY_MODE=single_replica MCP_REPLICAS=2 >/dev/null
sleep 5

# (a) in-network: direct to a replica over plain HTTP
run_vantage http in-network in-network 0 http://mcp-1:3000/mcp
# (b) through the edge: via the TLS proxy, keep-alive on
run_vantage http edge edge 0 https://proxy:8443/mcp
# driver baseline from the same client container
run_vantage driver driver-baseline driver 0

# (c) remote agent: host, through the proxy, delay sweep (netem on proxy ingress)
for d in 0 10 25 35; do
  NET_DELAY_MS=$d make -s topology-up PROXY_MODE=single_replica MCP_REPLICAS=2 >/dev/null
  sleep 2
  host_vantage "remote-d${d}" "$d"
done

echo "########## Check 3: gap signature (2 replicas, round_robin) ##########"
for d in 0 10 25 35; do
  MDB_MCP_EXTERNALLY_MANAGED_SESSIONS=true NET_DELAY_MS=$d make -s topology-up PROXY_MODE=round_robin MCP_REPLICAS=2 >/dev/null
  sleep 2
  make -s topology-logs >/dev/null   # pre-call marker
  # session-per-call: 40 timed calls (bounded, still yields a p50/p95)
  $PY -m bench.vantage --mode http --url https://127.0.0.1:8443/mcp \
    --label "gap-spc-d${d}" --vantage gap-signature --delay-ms "$d" \
    --session-per-call --iterations 40 --warmup 10 || true
  make -s topology-logs >/dev/null
  cp topology/logs/merged.log "topology/logs/merged-gap-d${d}.log"
done

echo "########## Check 4: edge cost, keep-alive vs new TLS at 25 ms ##########"
NET_DELAY_MS=25 make -s topology-up PROXY_MODE=single_replica MCP_REPLICAS=1 >/dev/null
sleep 2
host_vantage "keepalive-d25" 25
host_vantage "newtls-d25" 25 --no-keepalive

echo "########## Check 5: affinity at 25 ms, 2 replicas ##########"
MDB_MCP_EXTERNALLY_MANAGED_SESSIONS=true NET_DELAY_MS=25 make -s topology-up PROXY_MODE=round_robin MCP_REPLICAS=2 >/dev/null
sleep 2
make -s topology-logs >/dev/null
$PY -m bench.vantage --mode http --url https://127.0.0.1:8443/mcp \
  --label "affinity-rr-d25" --vantage affinity --delay-ms 25 \
  --session-per-call --iterations 60 --warmup 10 || true
make -s topology-logs >/dev/null
cp topology/logs/merged.log topology/logs/merged-affinity-rr.log
MDB_MCP_EXTERNALLY_MANAGED_SESSIONS=true NET_DELAY_MS=25 make -s topology-up PROXY_MODE=sticky_session MCP_REPLICAS=2 >/dev/null
sleep 2
make -s topology-logs >/dev/null
$PY -m bench.vantage --mode http --url https://127.0.0.1:8443/mcp \
  --label "affinity-sticky-d25" --vantage affinity --delay-ms 25 \
  --session-per-call --iterations 60 --warmup 10 || true
make -s topology-logs >/dev/null
cp topology/logs/merged.log topology/logs/merged-affinity-sticky.log

make -s topology-down >/dev/null
echo "All checks complete. Analyze with:"
echo "  .venv/bin/python analysis/summarize_vantage.py   # three-point + layer costs"
echo "  .venv/bin/python analysis/parse_logs.py topology/logs/merged-gap-d*.log"
