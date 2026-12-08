# Best practices for running the MongoDB MCP Server

A concise, vendor-neutral guide. Every point was verified against the
pinned server version (`mongodb-mcp-server@3.4.0`) and the official
documentation linked in each section. Points that could not be verified
were dropped.

## 1. Choose the right deployment type

- **Local MCP Server** (`mongodb-mcp-server`): you run, secure, and upgrade
  it. Data access can be scoped down to the collection level through the
  database user you give it.
- **Atlas Managed MCP Server**: hosted by MongoDB, Atlas-only, read-only by
  default, configured through MCP configurations that carry roles and an
  IP access list. See section 2 for how to connect.

**Is it production-ready?** The local server is GA and is built mainly for
AI developer tools: exploration, code generation, and admin tasks. You can
run it in production if you harden it — read-only database access, stdio or
an authenticated loopback-bound HTTP transport, and least-privilege
credentials. For automated agents and production pipelines on Atlas, the
docs recommend the Atlas Managed MCP Server with programmatic access
(MCP configurations) rather than self-hosting. And for a fixed,
latency-critical lookup on an application's hot path, skip MCP entirely and
call a driver directly from a purpose-built tool (see section 12).

[Overview](https://www.mongodb.com/docs/mcp-server/overview/) ·
[Access models](https://www.mongodb.com/docs/mcp-server/remote-mcp/access-models/) ·
[Security best practices](https://www.mongodb.com/docs/mcp-server/local-mcp/security-best-practices/) ·
[Tools](https://www.mongodb.com/docs/mcp-server/tools/)

## 2. Connect to the Atlas Managed MCP Server

There are two access models, and the choice matters for agents:

- **User-delegated access** (plugin or connector): for interactive work in
  pre-registered AI clients only. An Organization Owner must enable AI
  Clients first — it is off by default. The client acts with the
  authorizing user's own Atlas permissions and cannot exceed them. Do not
  build agents on this model; the supported client list changes, so check
  the docs rather than hard-coding it.
- **Programmatic access** (MCP configuration): for agents you build
  yourself and for production workflows. An Organization Owner (org scope)
  or Project Owner (project scope) creates one under **Access Manager →
  Service Accounts → Atlas Managed MCP**. The configuration carries its own
  Atlas roles, an optional IP access list, and a read-only setting that is
  preselected at creation. The client secret is shown only once — store it
  in a secret manager, not in the agent's code.

**From an agent framework**, exchange the configuration's client ID and
secret for an access token with an OAuth client-credentials grant
(`POST https://cloud.mongodb.com/api/oauth/token`, Basic auth, `grant_type=client_credentials`),
then call `https://mcp.mongodb.com` over streamable HTTP with a
`Authorization: Bearer <token>` header. Keep both credentials in
environment variables, never in code:

```python
client_id = os.environ["MCP_CLIENT_ID"]
client_secret = os.environ["MCP_CLIENT_SECRET"]
```

Do not use the `mongodb-atlas-mcp-remote` wrapper for this: it is a stdio
proxy that exists for AI clients that connect through a config file; a
programmatic agent should get a token and call the managed server directly.

Rate limits apply to requests sent to the managed server. And because it is
a remote HTTP endpoint, every tool call crosses the network to
MongoDB-hosted infrastructure and then to your cluster — measure its
latency from your workload's vantage point rather than assuming it is lower
than a local server.

[Access models](https://www.mongodb.com/docs/mcp-server/remote-mcp/access-models/) ·
[Get started](https://www.mongodb.com/docs/mcp-server/get-started/) ·
[Rate limits](https://www.mongodb.com/docs/mcp-server/remote-mcp/rate-limits/)

## 3. Keep the server and its connection warm

Run one long-lived MCP server process per agent worker. Do not start a new
process for every tool call. With stdio, the client application launches
the MCP server as a child process communicating over standard pipes, and —
since 3.0.0 — the server shuts down when the client closes the connection.
The session's lifetime is the process's lifetime.

Some agent-framework MCP adapters open a new session for every tool call by
default. For example, the `langchain-mcp-adapters` README states that its
`MultiServerMCPClient` example starts a new MCP `ClientSession` for each
tool invocation, and documents `client.session(...)` to keep one session
open (the library has since moved into `langchain.mcp`; check your
framework's current adapter docs). Use the documented persistent-session
API instead.

A cold tool call pays for all of this before any query runs: Node startup
and package load, the MCP initialize handshake, and a new MongoDB
connection (DNS/SRV lookup, TLS, authentication, server discovery). Add
`npx` package resolution if the server is launched via `npx`. After the
first connect, the server reuses its MongoDB connection.

Install a pinned version locally (`npm ci` with an exact version in
`package.json`) instead of running `npx ... @latest`, which can re-resolve
the package on every start.

[Security best practices](https://www.mongodb.com/docs/mcp-server/local-mcp/security-best-practices/) ·
[Release notes](https://www.mongodb.com/docs/mcp-server/local-mcp/release-notes/) ·
[langchain-mcp-adapters README](https://github.com/langchain-ai/langchain-mcp-adapters)

## 4. Diagnose a slow tool call

Work through this checklist before changing anything:

- Compare server execution time from `explain("executionStats")` with the
  end-to-end tool time. If the database takes a few milliseconds and the
  tool call takes hundreds, the cost is outside the database.
- Call the same `find` twice in one persistent session. A much faster
  second call points to cold start.
- Check whether the MCP server's process ID changes between calls. If it
  does, a new process is starting each time.
- Count the tool calls per agent request. Since 2.0.0, database operations
  require an explicit connection id (the `connect`, `atlas-connect-cluster`,
  and `atlas-local-connect-deployment` tools return one; a pre-configured
  connection uses the id `preconfigured` — verified in the pinned
  version's tool schemas). An agent that calls `connect` or
  `list-connections` before every `find` doubles the round trips.
- Turn on the server's `loggers` and `logPath` options to separate MCP
  server time from client and model time.
- Make sure no model call is counted inside the "query" timing.
- Reproduce each cost with the demo's `driver_warm`, `mcp_cold`, and
  `mcp_warm_*` benchmark modes (see the README).

[Release notes](https://www.mongodb.com/docs/mcp-server/local-mcp/release-notes/) ·
[Options](https://www.mongodb.com/docs/mcp-server/local-mcp/configuration/options/) ·
[Tools](https://www.mongodb.com/docs/mcp-server/tools/)

## 5. Co-locate agent, MCP server, and cluster

Every tool call pays at least one network round trip to the cluster. The
`find` tool issues two database operations — the cursor drain and the
total-count — that run **concurrently**, not two sequential round trips
(verified in the pinned source). They add server load and can extend the
call when the count is the slower of the two, but the call still costs
about one round trip of wall-clock network time. Put the agent, the MCP
server process, and the cluster in the same cloud region. Measure `ping`
first: if it is above roughly 20 ms, every number you collect includes the
distance.

[Options](https://www.mongodb.com/docs/mcp-server/local-mcp/configuration/options/)

## 6. Choose the transport deliberately

Use **stdio** for a single local client. Use **streamable HTTP** bound to
`127.0.0.1` behind an authenticating reverse proxy when the server is
shared. The CLI server has no built-in inbound authentication, so never
bind it to a non-loopback address without authentication in front — since
3.0.0, doing so anyway requires an explicit `dangerousHostBinding` opt-in
(environment variable `MDB_MCP_DANGEROUS_HOST_BINDING`, verified in the
pinned package). For a shared HTTP deployment, `maxSessions` bounds how
many concurrent sessions the HTTP transport holds in memory; each session
holds a full server instance, so size it to available memory.

[Security best practices](https://www.mongodb.com/docs/mcp-server/local-mcp/security-best-practices/) ·
[Release notes](https://www.mongodb.com/docs/mcp-server/local-mcp/release-notes/) ·
[Options](https://www.mongodb.com/docs/mcp-server/local-mcp/configuration/options/)

## 7. Shape every query

Give the agent filters that match a full index (equality fields first — see
the ESR rule), and always pass a `projection` and a small `limit`. Cap
payloads with `maxDocumentsPerQuery`, `maxBytesPerQuery`, and the tool-level
`responseBytesLimit`. Enable `indexCheck` to reject collection scans before
they run.

[Memory overflow](https://www.mongodb.com/docs/mcp-server/local-mcp/configuration/memory-overflow/) ·
[Options](https://www.mongodb.com/docs/mcp-server/local-mcp/configuration/options/)

## 8. Know what each tool does

The `find` tool also returns the **total number of matching documents
regardless of `limit`** (verified in the 3.4.0 source: an unlimited
`countDocuments` runs in parallel with the cursor drain). On a selective,
well-indexed filter the extra count is cheap, so it rarely explains a large
gap by itself; it matters on broad filters, where the count can be the
slower of the two operations. Bound that step with `queryCountTimeoutMs`
(and `aggregationCountTimeoutMs` for `aggregate`); bound the whole
operation with `timeoutMs`.

Results are also serialized to Extended JSON and wrapped in the
untrusted-data notice. That costs a little for small results and grows
with document size — another reason to use projections.

[Release notes](https://www.mongodb.com/docs/mcp-server/local-mcp/release-notes/) ·
[Options](https://www.mongodb.com/docs/mcp-server/local-mcp/configuration/options/)

## 9. Explain the exact filter the tool sends

Explain what the tool actually sends, including any filter terms an
application or wrapper layer adds. Use the `explain` tool or
`explain("executionStats")`, then compare server execution time with
end-to-end tool time. A plan that looks fine on a simplified filter can
pick different index bounds on the real one.

[Tools](https://www.mongodb.com/docs/mcp-server/tools/)

## 10. Lock it down

Use `readOnly` plus a database user with only the `read` role on the
databases the agent needs. Pass secrets through `MDB_MCP_*` environment
variables, never command-line arguments. Give Atlas API credentials
least-privilege project roles. Use `confirmationRequiredTools` for
destructive tools. Restrict filesystem permissions on the `logPath` and
`exportsPath` directories. Keep the untrusted-data wrapper on unless you
have another defense against prompt injection.

[Security best practices](https://www.mongodb.com/docs/mcp-server/local-mcp/security-best-practices/) ·
[Options](https://www.mongodb.com/docs/mcp-server/local-mcp/configuration/options/)

## 11. Expose only the tools the agent needs

Use `disabledTools` to remove Atlas and write tools from a read-only data
agent. Fewer tool schemas means less context consumed on every turn and
fewer wrong tool choices.

[Options](https://www.mongodb.com/docs/mcp-server/local-mcp/configuration/options/)

## 12. Use MCP where it fits

MCP is well suited to exploration, ad hoc questions, and agent-driven
work. Even a warm MCP session adds a process hop, JSON-RPC, serialization,
and the count step, so it will not match a pooled driver call — treat that
as a floor, not a bug. For a fixed, high-volume, latency-critical lookup,
give the agent a purpose-built tool for the hot path that uses a shared
driver client with a warm connection pool, and keep the MCP server for the
exploratory and ad hoc work.

[Overview](https://www.mongodb.com/docs/mcp-server/overview/)

## 13. Measure the right thing

Split the time into four parts: model time, agent and framework overhead
(session setup, tool dispatch), MCP server tool time, and database
execution time; never add them into one number. Turn on the server's
loggers while tuning. Use the Performance Advisor tool or the profiler for
database-side analysis.

[Options](https://www.mongodb.com/docs/mcp-server/local-mcp/configuration/options/)

## 14. Manage versions

Pin the exact version, read the release notes before upgrading, and retest
latency after each upgrade — tool behavior can change between versions. Notable
recent changes: 2.0.0 made explicit connection ids mandatory for all
database operations, and 3.0.0 changed stdio shutdown behavior and added
the `dangerousHostBinding` requirement for non-loopback HTTP binding.
Upgrades can change agent behavior and latency, so retest after each one.

[Release notes](https://www.mongodb.com/docs/mcp-server/local-mcp/release-notes/)

## 15. Over HTTP, keep sessions persistent and pinned to a replica

Verified in this lab (see `docs/http-session-internals.md` for the source
analysis and `docs/log-signatures.md` for the signatures):

- Over streamable HTTP, keep the MCP session alive for the agent worker's
  lifetime. A session-per-request pattern pays a full server-instance build
  (the `Prevented registration` block) on every call — the server emits it
  per instance, and a warm session never shows it.
- When running more than one replica behind a load balancer, use session
  affinity on `mcp-session-id`, or `externallyManagedSessions` with a
  runtime that reuses ids. Without either, a request that lands on a
  replica that has not seen the id forces an implicit re-initialization —
  a new instance on that replica, mid-session.
- An agent runtime that manages sessions itself (a fresh session id or a
  fresh session per invocation) turns every call into a cold call. Confirm
  what your runtime does before blaming the database.
- The MongoDB client and pool for the preconfigured connection are
  process-wide and shared by all sessions on a replica (verified in source,
  `docs/http-session-internals.md#2`); instance creation does not reopen
  the pool. Connection setup is a per-replica-process cost, which is
  another reason to keep sessions pinned.

**Measured in this lab** (single-digit-ms driver baseline, same lookups,
p50; see the README's benchmark section and `results/` for the method —
treat the deltas, not the absolutes, as transferable):

- MCP over HTTP with a persistent session: roughly half an RTT over a
  warm driver call (protocol + serialization + the count step).
- A session-per-call runtime over HTTP pays the MCP handshake plus three
  extra HTTP round trips per call, so its cost scales with distance:
  measured ~8 ms on a LAN path, ~50 ms at 5 ms one-way added delay, and
  ~140 ms at 20 ms — on top of the persistent-session cost, and before
  any model time.
- Building a fresh server instance on a warm process (externally managed
  ids, no affinity) is nearly free (~1–2 ms); the expensive cold path is a
  fresh *process*, which pays MongoDB connection setup (DNS/SRV, TLS,
  auth) once per process.
- Per-request TLS reconnection costs ~1 RTT — use keep-alive connection
  pools in the MCP client, and only re-handshake deliberately.
- Hash-based affinity on `mcp-session-id` cannot stick the `initialize`
  request itself (it carries no id yet). With `externallyManagedSessions`,
  a client that pre-generates its session id makes hash affinity work
  end to end; otherwise a proxy that hashes the id after initialize is
  required.

[Options](https://www.mongodb.com/docs/mcp-server/local-mcp/configuration/options/)
