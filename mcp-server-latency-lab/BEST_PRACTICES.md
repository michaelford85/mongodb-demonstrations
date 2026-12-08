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
  default, configured through service-account configurations that carry
  roles and an IP access list. Programmatic agents built on an AI framework
  should get a service-account access token and call the managed server
  directly, rather than going through the `mongodb-atlas-mcp-remote` package.

[Overview](https://www.mongodb.com/docs/mcp-server/overview/)

## 2. Keep the server and its connection warm

Run one long-lived MCP server process per agent worker. Do not start a new
process for every tool call: each cold start pays process launch, MCP
handshake, MongoDB connection setup, and TLS/auth. After the first connect,
the server reuses its MongoDB connection. Install a pinned version locally
(`npm ci` with an exact version in `package.json`) instead of running
`npx ... @latest`, which can re-resolve the package on every start.

[Overview](https://www.mongodb.com/docs/mcp-server/overview/) ·
[Release notes](https://www.mongodb.com/docs/mcp-server/local-mcp/release-notes/)

## 3. Co-locate agent, MCP server, and cluster

Every tool call pays at least one network round trip to the cluster — two
when `find` also counts. Put the agent, the MCP server process, and the
cluster in the same cloud region. Measure `ping` first: if it is above
roughly 20 ms, every number you collect includes the distance.

[Overview](https://www.mongodb.com/docs/mcp-server/overview/) ·
[Options](https://www.mongodb.com/docs/mcp-server/local-mcp/configuration/options/)

## 4. Choose the transport deliberately

Use **stdio** for a single local client. Use **streamable HTTP** bound to
`127.0.0.1` behind an authenticating reverse proxy when the server is
shared. The CLI server has no built-in inbound authentication, so never bind
it to `0.0.0.0` without authentication in front.

[Security best practices](https://www.mongodb.com/docs/mcp-server/local-mcp/security-best-practices/)

## 5. Shape every query

Give the agent filters that match a full index (equality fields first — see
the ESR rule), and always pass a `projection` and a small `limit`. Cap
payloads with `maxDocumentsPerQuery`, `maxBytesPerQuery`, and the tool-level
`responseBytesLimit`. Enable `indexCheck` to reject collection scans before
they run.

[Memory overflow](https://www.mongodb.com/docs/mcp-server/local-mcp/configuration/memory-overflow/) ·
[Options](https://www.mongodb.com/docs/mcp-server/local-mcp/configuration/options/)

## 6. Know what each tool does

The `find` tool also returns the **total number of matching documents
regardless of `limit`** (verified in the 3.4.0 source: an unlimited
`countDocuments` runs in parallel with the cursor drain). A broad filter
therefore costs more than the small returned result suggests. Bound that
step with `queryCountTimeoutMs` (and `aggregationCountTimeoutMs` for
`aggregate`); bound the whole operation with `timeoutMs`.

[Release notes](https://www.mongodb.com/docs/mcp-server/local-mcp/release-notes/) ·
[Options](https://www.mongodb.com/docs/mcp-server/local-mcp/configuration/options/)

## 7. Explain the exact filter the tool sends

Include anything a wrapper adds (for example an `_id` floor) in the explain.
Use the `explain` tool or `explain("executionStats")`, then compare server
execution time with end-to-end tool time. A plan that looks fine on a
simplified filter can pick different index bounds on the real one.

## 8. Lock it down

Use `readOnly` plus a database user with only the `read` role on the demo
database. Pass secrets through `MDB_MCP_*` environment variables, never
command-line arguments. Give Atlas API credentials least-privilege project
roles. Use `confirmationRequiredTools` for destructive tools. Restrict
filesystem permissions on the `logPath` and `exportsPath` directories. Keep
the untrusted-data wrapper on unless you have another defense against prompt
injection.

[Security best practices](https://www.mongodb.com/docs/mcp-server/local-mcp/security-best-practices/) ·
[Options](https://www.mongodb.com/docs/mcp-server/local-mcp/configuration/options/)

## 9. Expose only the tools the agent needs

Use `disabledTools` to remove Atlas and write tools from a read-only data
agent. Fewer tool schemas means less context consumed on every turn and
fewer wrong tool choices.

[Options](https://www.mongodb.com/docs/mcp-server/local-mcp/configuration/options/)

## 10. Use MCP where it fits

MCP is well suited to exploration, ad hoc questions, and agent-driven
work. For a fixed, high-volume, latency-critical lookup, have the agent call
a purpose-built tool or service function that uses a driver directly with a
warm connection pool, and keep the MCP server for the open-ended work.

## 11. Measure the right thing

Separate model/agent time, MCP tool-call time, and database execution time;
never add them into one number. Turn on the server's loggers while tuning.
Use the Performance Advisor tool or the profiler for database-side analysis.

[Options](https://www.mongodb.com/docs/mcp-server/local-mcp/configuration/options/)

## 12. Manage versions

Pin the exact version, read the release notes before upgrading, and retest
latency after each upgrade — tool behavior can change between versions
(for example, `find` gained the unconditional total match count in a 2026
release).

[Release notes](https://www.mongodb.com/docs/mcp-server/local-mcp/release-notes/)
