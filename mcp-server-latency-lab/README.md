# MCP Server Latency Lab

An anonymized, reproducible demonstration of where the time goes when an
application or agent runs a simple, well-indexed `find` through the official
MongoDB MCP Server, compared with the same query through a MongoDB driver —
and which configuration and usage patterns close the gap.

The scenario: a single account-scoped configuration lookup that returns a
handful of documents. The demo makes the extra cost of an MCP tool call
visible, stage by stage, and never assumes the cause ahead of time.

> Everything here is synthetic: the data model, the account ids, and the
> fixture lookups are generated with a fixed random seed. Any resemblance to
> real systems is coincidental.

## Architecture

```mermaid
flowchart LR
    subgraph client host ["Client host (same region as the cluster)"]
        UI["Streamlit app / bench CLI"]
        DRV["PyMongo driver\n(warm MongoClient)"]
        MCP["mcp Python SDK client"]
        SRV["mongodb-mcp-server\n(pinned 3.4.0, local_bin or npx)"]
    end
    subgraph atlas ["Atlas cluster (from atlas-cluster-provisioning)"]
        DB[("mcp_latency_lab\nrouting_rules\n~500k docs")]
    end
    UI --> DRV -->|ping / find / explain / count| DB
    UI --> MCP
    MCP -->|"stdio (pipes)\nor streamable HTTP\non 127.0.0.1"| SRV
    SRV -->|"find + countDocuments\n+ explain + collection-indexes"| DB
```

Driver path: one network round trip for a warm `find` (plus one for the
hidden count in the `find`+`count` mode).
MCP path: JSON-RPC over stdio/HTTP, then the server runs `find` **and** an
unlimited `countDocuments` in parallel, then the response is serialized,
optionally wrapped as untrusted data, and returned.

## Modes and hypotheses

| Mode | What it does | Hypothesis it tests |
| --- | --- | --- |
| `driver_warm` | PyMongo with a reused client, `find(...).limit(n)`; also times `ping` | The floor: one warm network round trip should be low single-digit ms near the cluster |
| `driver_find_plus_count` | `find` + unlimited `count_documents` run the way the server runs them (concurrently) | The database-side cost the MCP `find` tool adds over a plain find |
| `mcp_cold` (`local_bin`) | Fresh server process, initialize, one `find`, shutdown — per call | If warm mode removes most of the time, process startup + connection/TLS/auth setup dominate |
| `mcp_cold` (`npx`) | Same, launched via `npx -y mongodb-mcp-server@<pinned>` | npx package resolution adds measurable cost on cold start |
| `mcp_warm_stdio` | One persistent stdio session, repeated `find` | Process/connection costs disappear; what remains is JSON-RPC + serialization + the count step |
| `mcp_warm_http` | Same over streamable HTTP on 127.0.0.1 | Transport overhead vs stdio is small but measurable |
| `mcp_tuned` | Warm session, tightest filter (`isCurrent: true`), projection, small limit, low `queryCountTimeoutMs`, ESR index | Query shaping and count timeout shrink the residual gap |
| optional `mcp_count` / `mcp_explain` | Individual tool calls | The standalone cost of each tool |

Derived numbers reported by the benchmark:
- **MCP overhead** = MCP warm `find` − driver find+count (JSON-RPC, serialization, wrapper, count step as experienced by the tool)
- **Cold-start penalty** = MCP cold − MCP warm

No expected latency numbers are stated anywhere in this repo: run it and let
the measurements speak. Always benchmark from a host in the cluster's
region; the UI warns when `ping` exceeds ~20 ms.

## Verified facts about the pinned version (3.4.0)

- npm latest at time of writing: **3.4.0**, pinned exactly in `package.json`
  (no `@latest` anywhere). Verified with `npm view mongodb-mcp-server version`.
- Tool schemas captured from a live `tools/list` against the installed
  binary. `connectionId` is a **required** argument for `find`, `count`,
  `explain`, and `collection-indexes`; the value **`"preconfigured"`**
  selects the connection string the server was started with
  (`bench/mcp_client.py:PRECONFIGURED_CONNECTION_ID`).
- **How `find` computes the total count** (read from
  `node_modules/@mongodb-js/mcp-tools-mongodb/dist/tools/read/find.js`):
  the tool runs `countDocuments` on the same filter **in parallel** with the
  find cursor, inside a `Promise.all`. The count ignores `limit` and the
  cursor's document cap entirely — it counts every match. `queryCountTimeoutMs`
  is applied as `timeoutMS` on the count (capped by the client's CSOT
  `timeoutMS` when set, see `getCountPhaseTimeoutOptions`); if the count
  times out or fails, it falls back silently and the response says
  "indeterminable number of documents". The text response is wrapped in
  `<untrusted-user-data-<uuid>>` tags unless
  `MDB_MCP_DISABLE_UNTRUSTED_DATA_WARNING=true`.
- Configuration environment-variable names verified against
  `node_modules/@mongodb-js/mcp-cli/dist/config/parseUserConfig.js`:
  `MDB_MCP_READ_ONLY`, `MDB_MCP_INDEX_CHECK`, `MDB_MCP_DISABLED_TOOLS`,
  `MDB_MCP_CONFIRMATION_REQUIRED_TOOLS`, `MDB_MCP_MAX_DOCUMENTS_PER_QUERY`,
  `MDB_MCP_MAX_BYTES_PER_QUERY`, `MDB_MCP_QUERY_COUNT_TIMEOUT_MS`,
  `MDB_MCP_AGGREGATION_COUNT_TIMEOUT_MS`, `MDB_MCP_TIMEOUT_MS`,
  deprecated `MDB_MCP_MAX_TIME_M_S`,
  `MDB_MCP_DISABLE_UNTRUSTED_DATA_WARNING`, `MDB_MCP_TRANSPORT`,
  `MDB_MCP_HTTP_HOST`, `MDB_MCP_HTTP_PORT`, `MDB_MCP_LOGGERS`,
  `MDB_MCP_LOG_PATH`, `MDB_MCP_TELEMETRY`.
- The MCP Python SDK (`mcp` on PyPI) client APIs used:
  `mcp.client.stdio.stdio_client` + `StdioServerParameters`, and
  `mcp.client.streamable_http.streamablehttp_client`, both wrapped in
  `mcp.ClientSession` (see `bench/mcp_client.py`).

Doc links verified live (HTTP 200):
[Overview](https://www.mongodb.com/docs/mcp-server/overview/) ·
[Options](https://www.mongodb.com/docs/mcp-server/local-mcp/configuration/options/) ·
[Memory overflow](https://www.mongodb.com/docs/mcp-server/local-mcp/configuration/memory-overflow/) ·
[Security best practices](https://www.mongodb.com/docs/mcp-server/local-mcp/security-best-practices/) ·
[Release notes](https://www.mongodb.com/docs/mcp-server/local-mcp/release-notes/) ·
[MCP Python SDK](https://pypi.org/project/mcp/)

## Prerequisites

- Python 3.11+
- Node.js 20+ and npm
- An existing Atlas cluster provisioned by `atlas-cluster-provisioning`
  (do **not** create or modify clusters from this demo). Record the cluster
  tier, provider, region, and MongoDB version from that demo's outputs.
- Network access from this host's IP, added to the project's IP access list.

## Environment variables

Copy `.env.example` to `.env` and set:

| Variable | Purpose |
| --- | --- |
| `ATLAS_URI_RW` | Seeding + driver fallback; `readWrite` on `mcp_latency_lab` |
| `ATLAS_URI_RO` | MCP server + driver benchmark; `read` on `mcp_latency_lab`. Falls back to `ATLAS_URI_RW` with a visible warning if unset |
| `ATLAS_URI_CLEANUP` | Optional dedicated cleanup identity (`dbAdmin` on `mcp_latency_lab` makes `dropDatabase` work; `readWrite` suffices for the collection-level fallback). Falls back to `ATLAS_URI_RW` |
| `MCP_SERVER_VERSION` | Exact pinned npm version (`3.4.0`) |
| `MCP_LAUNCH_MODE` | `local_bin` (default) or `npx` |
| `MCP_TRANSPORT` | `stdio` (default) or `http`; HTTP binds to 127.0.0.1 only — `0.0.0.0` is refused |
| `MCP_HTTP_PORT` | Port for the HTTP transport |
| `MCP_READ_ONLY` | → `MDB_MCP_READ_ONLY` (default true) |
| `MCP_INDEX_CHECK` | → `MDB_MCP_INDEX_CHECK` (default false) |
| `MCP_DISABLED_TOOLS` | → `MDB_MCP_DISABLED_TOOLS` (default: all Atlas + write tools off) |
| `MCP_MAX_DOCUMENTS_PER_QUERY` | → `MDB_MCP_MAX_DOCUMENTS_PER_QUERY` |
| `MCP_MAX_BYTES_PER_QUERY` | → `MDB_MCP_MAX_BYTES_PER_QUERY` |
| `MCP_QUERY_COUNT_TIMEOUT_MS` | → `MDB_MCP_QUERY_COUNT_TIMEOUT_MS` |
| `MCP_TIMEOUT_MS` | → `MDB_MCP_TIMEOUT_MS` (deprecated `maxTimeMS` → `MDB_MCP_MAX_TIME_M_S`, unused here) |
| `MCP_DISABLE_UNTRUSTED_DATA_WARNING` | Security trade-off; labeled in the UI |
| `MCP_TELEMETRY` | Default `disabled` for clean numbers |
| `MCP_LOGGERS`, `MCP_LOG_PATH` | Server logging; the log dir is gitignored, owner-only permissions |
| `BENCH_ITERATIONS` / `BENCH_WARMUP` / `BENCH_CONCURRENCY` | Benchmark settings (50 / 5 / 1) |
| `DOC_SCALE` / `RANDOM_SEED` | `small` (~50k docs) / `default` (~800k) / `large`; deterministic seed |
| `PROXY_MODE` / `MCP_REPLICAS` / `NET_DELAY_MS` | HTTP topology: `round_robin` \| `sticky_session` \| `single_replica`; replica count; one-way delay (0 default) |
| `MDB_MCP_EXTERNALLY_MANAGED_SESSIONS` | Topology servers accept client-generated session ids |
| `MDB_MCP_HTTP_RESPONSE_TYPE` | `sse` (default) or `json` for the topology servers |
| `MDB_MCP_MAX_SESSIONS` / `MDB_MCP_IDLE_TIMEOUT_MS` | Session-store caps for the topology servers (1000 / 600000) |

Credentials are never echoed; connection strings are redacted before logging
(`bench.config.redact_uri`).

## Manual Atlas steps (no automation in this repo)

1. Use the cluster from `atlas-cluster-provisioning` (M10+, MongoDB 8.0,
   single region is fine). Note its provider and region.
2. Add this host's public IP to **Network Access**.
3. Create a **read-write demo user** (`readWrite` on `mcp_latency_lab`) for
   seeding/cleanup, and a **read-only demo user** (`read` on
   `mcp_latency_lab`) for the MCP server and benchmarks. Put the
   corresponding connection strings into `ATLAS_URI_RW` / `ATLAS_URI_RO`.

## Setup

From scratch (clean cluster, empty `.env`) the whole lab is:

```bash
cd mcp-server-latency-lab
npm ci                                  # installs mongodb-mcp-server@3.4.0 exactly (package-lock.json)
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env                    # fill in the three ATLAS_URI_* values (see "Manual Atlas steps")
.venv/bin/python data/generate.py       # synthetic data (JSONL under data/generated/)
.venv/bin/python scripts/seed_atlas.py  # bulk-load + indexes (~10 min at ~25 ms RTT)
.venv/bin/python -m bench run --modes driver_warm,driver_find_plus_count,mcp_warm_stdio,mcp_cold
./scripts/run_topology_matrix.sh 20     # HTTP topology experiments 1-6 (~20 min)
.venv/bin/streamlit run app/main.py     # Status / Benchmark / HTTP topology tabs
.venv/bin/python scripts/cleanup_demo.py --confirm   # when done
```

Each step is detailed below.

```bash
cd mcp-server-latency-lab
npm ci                 # installs mongodb-mcp-server@3.4.0 exactly (package-lock.json)
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env   # then fill in ATLAS_URI_RW / ATLAS_URI_RO / ATLAS_URI_CLEANUP
```

## Seed the data

```bash
.venv/bin/python data/generate.py            # writes data/generated/*.jsonl (+ --write-fixture to refresh the fixture)
.venv/bin/python scripts/seed_atlas.py       # bulk-loads, creates both indexes, prints counts; safe to rerun
```

## Run

```bash
.venv/bin/streamlit run app/main.py          # GUI: status, query runner, benchmark, explain, tuning, best practices
# or the CLI:
.venv/bin/python -m bench run --status
.venv/bin/python -m bench run --modes driver_warm,driver_find_plus_count,mcp_warm_stdio,mcp_cold
.venv/bin/python -m bench run --modes mcp_warm_http --filter-variant acct_rule_current
```

Results land in the gitignored `results/` folder (JSONL per call + summary
JSON + CSV, with a secrets-free configuration snapshot). Compare saved runs
in the app's Benchmark tab.

## Running from a small EC2 instance

For fair numbers (single-digit-ms driver baseline) and a stable network
path, run the lab from an instance in the cluster's region:

1. Launch an Ubuntu 22.04/24.04 instance in the cluster's region
   (`t3.small` is enough for the default topology; `t3.medium` for
   `DOC_SCALE=large`). Assign an **Elastic IP** so the address doesn't
   rotate.
2. Security group: SSH (22) from your IP only. Do **not** open 8443 or
   8501 — reach the UI through SSH port-forwarding.
3. Add the instance's IP (a `/32` is enough) to the Atlas project's IP
   access list.
4. On the instance:
   ```bash
   ./scripts/bootstrap_ec2.sh        # Docker, Node 22, deps, TLS, .env
   # fill in the ATLAS_URI_* values in .env, then:
   .venv/bin/python scripts/seed_atlas.py
   .venv/bin/python -m bench run --status   # ping should be single-digit ms in-region
   ./scripts/run_hop_checks.sh
   ```
5. View the UI locally: `ssh -L 8501:127.0.0.1:8501 <user>@<instance>` and
   open `http://localhost:8501`.
6. Cost note: a t3.small runs the lab for roughly a cent per hour; tear the
   instance down when finished (the script is idempotent — relaunching and
   re-running it reproduces the environment).

The script never creates, modifies, or scales Atlas resources; the access
list entry is the only Atlas-side step.

## HTTP topology (replicas behind a proxy)

To reproduce a production-like deployment — several MCP server replicas
over streamable HTTP behind an nginx proxy with TLS, with the client on a
delayed network path — use the `topology/` folder:

```mermaid
flowchart LR
    C["Client (bench CLI / Streamlit)\nseparate process or host"] -->|"optional delay\nNET_DELAY_MS (tc netem)"| P["nginx proxy (TLS, self-signed)\nround_robin | sticky_session | single_replica\nadds x-request-id, x-upstream"]
    P --> R1["mcp replica 1\n(streamable HTTP)"]
    P --> R2["mcp replica 2\n(streamable HTTP)"]
    R1 --> A[("Atlas cluster\nATLAS_URI_RO")]
    R2 --> A
```

```bash
make topology-up      # PROXY_MODE=round_robin MCP_REPLICAS=2 NET_DELAY_MS=0
make topology-logs    # merge replica + proxy logs (docker compose logs --timestamps)
make topology-down
# then correlate and analyze:
.venv/bin/python analysis/parse_logs.py topology/logs/merged.log topology/logs/proxy.jsonl
# or run the scripted experiment matrix (experiments 1-6):
./scripts/run_topology_matrix.sh
```

New client modes (CLI: `python -m bench run-http`): `http_session_per_call`,
`http_persistent`, `http_external_session_new_id`,
`http_external_session_reused_id`, `http_persistent_new_tls`, with
`driver_warm` as the baseline from the same host. Each request records
TTFB, body time, the serving replica (`x-upstream` header), the MCP session
id, and the number of HTTP requests per tool call. **Documented limitation:**
httpx event hooks cannot split DNS, TCP connect, and TLS; they are folded
into the TTFB component.

The Streamlit app's **HTTP topology** tab renders request waterfalls, the
instances-created-per-100-requests metric, and cross-replica session
counts — online or from saved results.

### Interpreting results

No conclusions are stated here; each experiment confirms or rules out one
hypothesis:

| Experiment | If the gap shows up... | Hypothesis confirmed / ruled out |
| --- | --- | --- |
| 1. `driver_warm` vs `http_persistent` (single replica, no delay) | ...even with one warm session and no distance: the residual is protocol + serialization + count step | Rules out cold start and affinity; confirms the MCP-over-HTTP floor |
| 2. `http_session_per_call` vs `http_persistent` | ...mostly in session-per-call mode, with a registration block before every call | Session/instance setup dominates — keep sessions persistent |
| 3. `http_external_session_new_id` vs `..._reused_id` | ...only in the new-id mode, and the parser shows implicit re-initialization (`1006010`) on the replicas | Unseen session ids force implicit instance creation per request |
| 4. `round_robin` vs `sticky_session` | ...round_robin shows cross-replica sessions and per-replica instance builds; sticky removes them | Session affinity (or its absence) explains intermittent spikes |
| 5. `http_persistent` vs `http_persistent_new_tls` | ...only the new-TLS mode slows down | TLS/TCP setup per request dominates; keep-alive matters |
| 6. Delay sweep 0/5/20 ms | ...the gap grows with delay in proportion to the HTTP requests per tool call | Round-trip count multiplies distance |

Cross-check the server-side picture with `analysis/parse_logs.py`: if
`tool_exec_ms` stays at a few milliseconds while `client_total_ms` is in
the hundreds, the cost is transport, session, or proxy — not the database.

## Cleanup

```bash
.venv/bin/python scripts/cleanup_demo.py --confirm   # drops ONLY mcp_latency_lab + local results/logs
```

## Reading the results

- Start from `driver_warm` + `ping`: that is the network floor. If it is
  above ~20 ms, move the client into the cluster's region before drawing
  conclusions.
- `driver_find_plus_count` − `driver_warm` is the database-side cost of the
  count step. Compare it across filter variants and indexes: the
  `acct_current_rule` index with a filter lacking `isCurrent` does extra
  seeks; adding `isCurrent: true` (or using the ESR `acct_rule_current`
  index) tightens bounds to one document.
- `mcp_cold` stage timings (spawn / initialize / call) show process startup,
  MCP handshake, and first-connection cost. Compare `local_bin` vs `npx`.
- MCP warm − driver find+count is the protocol/serialization overhead.
  `mcp_tuned` shows how much of the remainder query shaping removes.
- Heavy fixture lookups make the count step expensive on purpose; a low
  `queryCountTimeoutMs` converts that cost into "indeterminable count"
  instead of latency.

## Known limitations

- Fully synthetic data model; document shapes are not production-like
  beyond size distribution.
- Single-region topology; no multi-region network paths are exercised.
- No LLM in the loop by default: the benchmark measures the MCP tool-call
  path itself, not model time.
- The count timeout only *bounds* the count; on timeout the response loses
  the total (the server falls back to "indeterminable").
- The app's live features require a cluster and Node; everything else works
  read-only from saved results.

## Anonymization

`scripts/check_anonymization.sh` scans the subfolder against the
gitignored `.denylist.local` patterns plus structural checks (credentialed
connection strings, 24-char hex ids, `*.mongodb.net` hostnames outside
`.env.example` placeholders). Run it before every commit.

## Repository conventions followed

Folder layout, `requirements.txt` + `.env.example` + `.gitignore` per
folder, Streamlit entry point, and `pytest` tests match the sibling demos
(e.g. `multi-tenant-vector-search`, `product-catalog-studio`,
`atlas-iceberg-demo`).
