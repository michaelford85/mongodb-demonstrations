# Findings: the agent-to-MCP hop

**Hypothesis under test:** a well-indexed `find` takes 200 ms or more
through the MongoDB MCP Server while the same query takes 1–8 ms through a
driver from inside the cluster; the server-side work is ~5 ms per call; the
missing time sits on the hop from the agent runtime to the MCP service —
network distance, TLS/edge cost, and session-per-call multiplying that hop.

**Status: measurement blocked by local network.** The vantage-point runs
(`scripts/run_hop_checks.sh`) were prepared and smoke-tested against the
topology, but the host running the lab lost its route to the cluster
mid-session (TCP 27017 unreachable from both the host and the Docker VM;
DNS degraded). The tables below are filled by rerunning:

```bash
./scripts/run_hop_checks.sh            # all checks; bounded runs
.venv/bin/python analysis/summarize_vantage.py
.venv/bin/python analysis/parse_logs.py topology/logs/merged-gap-d*.log
```

Nothing in this file is a conclusion until the tables carry measured
numbers; results land in `results/vantage-*.json` and render in the
Streamlit app's HTTP topology tab.

## Method

One client container on the topology's Docker network (built image with
pymongo/httpx preinstalled) and the lab host time the same indexed `find`
(mixed accountId/rule.id fixture lookup, projection excluding the payload,
limit 10) from three vantage points, plus gap/edge/affinity variants:

| Point | Where | Path |
| --- | --- | --- |
| (a) in-network | client container | plain HTTP direct to a replica (`http://mcp-1:3000/mcp`) |
| (b) edge | client container | TLS proxy, keep-alive on |
| (c) remote | lab host | TLS proxy + `NET_DELAY_MS` one-way delay on the proxy ingress, at 0/10/25/35 ms |
| baseline | client container | warm pooled driver (bypasses proxy and netem) |

Layer costs are defined as: edge = (b) − (a); distance = (c) − (b).
All runs: 20 warmup + 100 timed calls (40 timed for gap-signature
session-per-call runs; 60 for affinity).

## Check 2: three-point timing (to be measured)

| Vantage | Mode | p50 | p95 | over driver |
| --- | --- | --- | --- | --- |
| (a) in-network | http persistent | pending | pending | — |
| (b) edge | http persistent | pending | pending | pending |
| (c) remote d0/d10/d25/d35 | http persistent | pending | pending | pending |
| baseline | driver warm | pending | pending | — |

Raw files: `results/vantage-in-network-*.json`, `results/vantage-edge-*.json`,
`results/vantage-remote-d*.json`, `results/vantage-driver-baseline-*.json`.

## Check 3: gap signature (to be measured)

Per delay (2 replicas, round_robin): `http_session_per_call` vs
`http_persistent`; from the merged replica logs — registration blocks per
request, gaps between block and execution, server-side time per request.

| Delay | spc p50 | spc p95 | persistent p50 | instance builds / 100 req |
| --- | --- | --- | --- | --- |
| 0 | pending | pending | pending | pending |
| 10 | pending | pending | pending | pending |
| 25 | pending | pending | pending | pending |
| 35 | pending | pending | pending | pending |

Raw files: `results/vantage-gap-*-*.json`, `topology/logs/merged-gap-d*.log`.

## Check 4: edge cost — keep-alive vs new TLS at 25 ms (to be measured)

| Mode | keep-alive p50 | new TLS p50 | TLS cost/request |
| --- | --- | --- | --- |
| persistent | pending | pending | pending |

Raw files: `results/vantage-keepalive-d25-*.json`, `results/vantage-newtls-d25-*.json`.

## Check 5: session affinity at 25 ms, 2 replicas (to be measured)

| Proxy | Mode | p50 | p95 | builds / 100 req | cross-replica sessions |
| --- | --- | --- | --- | --- | --- |
| round_robin | session-per-call | pending | pending | pending | pending |
| sticky_session | session-per-call | pending | pending | pending | pending |

Raw files: `results/vantage-affinity-*-d25-*.json`,
`topology/logs/merged-affinity-*.log`.

## Check 6: connection reuse (measured from server-side disk logs)

**There is no configuration for connection reuse — it is the default inside
a server process.** The preconfigured connection dials lazily at the first
tool call of a process and the pool is process-wide
([http-session-internals.md](http-session-internals.md#2)). Reuse breaks
only when a new process is started per call — so a deployment seeing a
fresh TCP+auth handshake per call (visible in the cluster's own NETWORK /
ACCESS log events) has a process-per-call lifecycle.

Measured from the lab's own disk logs (`analysis/connection_reuse.py`),
one benchmark session's worth of processes:

| Processes | Shape | First-call span p50 | Warm calls | Reuse saving/call |
| --- | --- | --- | --- | --- |
| 55 | one call each (cold process per call) | **611.5 ms** | — | — |
| 1 | long-lived, 55 calls | 611.5 ms | **42.5 ms** | **569.0 ms** |

Raw file: `results/connection-reuse-summary.json`. The dial duration is
inferred from the first-vs-warm delta (the server defines but never emits
a successful-dial log event — measured, not a logged fact). The warm
42.5 ms itself is two database round trips (find + the parallel count) at
the lab's RTT.

Deployment guidance this supports: one long-lived MCP server process per
agent worker (HTTP service or persistent stdio), persistent sessions; if
the cluster logs show a new connection handshake per tool call, the
deployment is starting a new server process per call, and that lifecycle —
not the query, the MCP protocol, or the database — is the latency source.

## What this shows

Pending. The write-up will state, from the tables only: the per-layer cost
of edge and distance, the delay at which session-per-call gaps land in the
50–70 ms band before the MCP pods, the end-to-end time at that delay for
both modes, and whether the observed pattern matches the hypothesis. If a
result contradicts the hypothesis, it will be stated here.

## Source check (verified from the installed 3.4.0 package)

Answered in [http-session-internals.md](http-session-internals.md): new
server instance per session (2025-era path) or per request (stateless
path); the preconfigured MongoDB client and pool are process-wide and
shared; the request-id header is `x-request-id`.
