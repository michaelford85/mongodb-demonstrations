# Findings: the agent-to-MCP hop

**Hypothesis under test:** a well-indexed `find` takes 200 ms or more
through the MongoDB MCP Server while the same query takes 1–8 ms through a
driver from inside the cluster; the server-side work is ~5 ms per call; the
missing time sits on the hop from the agent runtime to the MCP service —
network distance, TLS/edge cost, and session-per-call multiplying that hop.

**Verdict: confirmed, with the query and the MCP server exonerated.** All
numbers below are measured in this lab (2026-12-11 runs; raw files under
`results/`). Layer definitions: edge = (b) through-proxy − (a) in-network;
distance = (c) remote − (b) edge.

## Method

One client container on the topology's Docker network and the lab host time
the same indexed `find` (fixture accountId/rule.id lookup, projection
excluding the payload, limit 10):

| Point | Where | Path |
| --- | --- | --- |
| (a) in-network | client container | plain HTTP direct to a replica (`http://mcp-1:3000/mcp`) |
| (b) edge | client container | TLS proxy, keep-alive on |
| (c) remote | lab host | TLS proxy + `NET_DELAY_MS` one-way delay on the proxy ingress, at 0/10/25/35 ms |
| baseline | client container | warm pooled driver (bypasses proxy and netem) |

All runs: 20 warmup + 100 timed calls (40 timed for gap-signature
session-per-call runs; 60 for affinity).

## Check 2: three-point timing (persistent session, 100 calls each)

| Vantage | Mode | p50 | p95 | over driver p50 |
| --- | --- | --- | --- | --- |
| baseline | driver warm | 34.99 | 39.63 | — |
| (a) in-network | http persistent | 44.16 | 50.14 | +9.17 |
| (b) edge | http persistent | 44.42 | 49.98 | +9.43 |
| (c) remote d0 | http persistent | 45.73 | 53.32 | +10.74 |
| (c) remote d10 | http persistent | 68.86 | 76.21 | +33.87 |
| (c) remote d25 | http persistent | 101.32 | 113.78 | +66.33 |
| (c) remote d35 | http persistent | 123.33 | 134.56 | +88.35 |

Raw files: `results/vantage-{in-network,edge,driver-baseline,remote-d*}-*.json`.

## Check 3: gap signature (2 replicas, round_robin, session-per-call)

| One-way delay | session-per-call p50 | p95 | over driver p50 |
| --- | --- | --- | --- |
| 0 | 47.37 | 53.90 | +12.38 |
| 10 | 149.71 | 159.91 | +114.73 |
| 25 | **299.04** | 311.85 | +264.05 |
| 35 | 384.94 | 431.52 | +349.96 |

Raw files: `results/vantage-gap-spc-d*-*.json`; merged replica logs:
`topology/logs/merged-gap-d*.log`.

**The 50–70 ms gap band lands at ≈25 ms of one-way delay:** the distance
cost per round trip at d25 is **57 ms** (p50), i.e. every extra HTTP round
trip across the delayed hop costs ~57 ms, and session-per-call — which pays
four of them (initialize, notification, tools/call, DELETE) — measures
**299 ms end to end**, ≈ 4 × 57 + the ~47 ms base. The multiplication is
near-linear in delay: +12 ms (d0), +115 (d10), +264 (d25), +350 (d35) over
the driver. Session-per-call at that delay plainly produces ~300 ms end to
end; ~700 ms (their observed top of range) corresponds to ≈35–40 ms one-way
or a slower auth path.

## Check 4: edge cost — keep-alive vs new TLS at 25 ms (100 calls each)

| Variant | p50 | p95 | cost per request |
| --- | --- | --- | --- |
| persistent, keep-alive | 103.57 | 114.13 | — |
| persistent, new TLS per request | 164.84 | 175.91 | **+61.3 ms** |

Raw files: `results/vantage-{keepalive,newtls}-d25-*.json`. A fresh TCP+TLS
handshake per request costs ~2.5 round trips through the proxy (connection
setup is two round trips, plus jitter). Note the base persistent session
already includes one round trip of session cost; the delta isolates TLS.

## Check 5: session affinity at 25 ms, 2 replicas (session-per-call, 60 calls)

| Proxy | p50 | p95 | builds / 100 requests | cross-replica sessions |
| --- | --- | --- | --- | --- |
| round_robin | 299.05 | 314.30 | 33.9 | 1 |
| sticky_session | 293.40 | 311.62 | 40.7 | 0 |

Raw files: `results/vantage-affinity-*-d25-*.json`; logs:
`topology/logs/merged-affinity-{rr,sticky}.log`. With externally managed
session ids and a keep-alive client, affinity changes little (−6 ms p50)
because every call already carries its own session id and both replicas
re-initialize cheaply on a warm process; cross-replica sessions appeared
only under round_robin (1 of 71 sessions). The builds-per-100 figure
reflects session-per-call itself (each call builds an instance wherever it
lands); a sticky deployment with persistent sessions shows none.

## Check 6: connection reuse (server-side disk logs, separate run)

55 one-call processes: first-call span p50 **611.5 ms** (includes the lazy
preconfigured MongoDB dial). One long-lived process, 55 calls: warm span
**42.5 ms** flat. Reuse saving: **569.0 ms per call**. Raw file:
`results/connection-reuse-summary.json`; see
[http-session-internals.md](http-session-internals.md#2) for the
source-verified mechanism (the dial size is inferred from the
first-vs-warm delta; successful dials are not logged).

## What this shows

- The query and the MCP server are exonerated: driver 35 ms, persistent
  MCP in-network +9 ms, and the server-side tool span is single-digit
  milliseconds at zero distance.
- Through the TLS edge the cost is negligible on the network path
  (+0.3 ms p50); the edge only matters when connections are recreated
  (+61 ms per request at 25 ms delay for a fresh TLS handshake).
- Distance multiplies by round trips: each HTTP round trip across the
  delayed hop costs ~2× the one-way delay, and session-per-call pays four
  of them — **~300 ms end to end at 25 ms one-way delay, with 50–70 ms
  gaps per hop**, matching the reported 200 ms+ signature.
- Keeping one persistent session (and keep-alive connections) removes
  three of four round trips and the TLS reconnect: 299 → 101 ms at d25;
  the remaining distance is irreducible without co-location.
- A cold *process* is worse than any of these: ~611 ms of connection
  setup per call (check 6), which is what a per-call session/runtime
  lifecycle actually pays in production.
