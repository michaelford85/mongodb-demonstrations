# HTTP session internals (verified against mongodb-mcp-server 3.4.0)

Every claim below was read from the installed package source in
`node_modules/` (file paths and line references point there) or from the
public options page, unless explicitly labeled "measured in the lab".
The pinned version is `mongodb-mcp-server@3.4.0` with
`@mongodb-js/mcp-http-runners`, `@mongodb-js/mcp-cli`, and
`@mongodb-js/mcp-core` resolved from its lock file.

## 1. Two serving paths, and who builds a server instance

**Summary: a new server instance is built per session on the 2025-era
(sessionful) path, and per request on the 2026-07-28 (stateless) path.
All instances on a replica share one process-wide MongoDB client and
connection pool for the preconfigured connection. The request-id header
is `x-request-id`.**

`MCPHttpServer` splits traffic by protocol era
(`@mongodb-js/mcp-http-runners/dist/mcpHttpServer.js:30-53`, `:147-157`):

- **Modern (2026-07-28 protocol), stateless**: "each request builds a fresh
  request-scoped server" — `createModernHandler()` constructs a new server
  via `createServerForRequest()` and calls `server.register()` for **every
  POST /mcp** (`mcpHttpServer.js:104-128`). There is no session and no
  `mcp-session-id` routing on this path.
- **2025-era (legacy), sessionful**: routed to `LegacyMcpHttpHandler`.

**Consequence:** the `Prevented registration of <tool>` debug block
(`@mongodb-js/mcp-core/dist/toolBase.js:543`, log id `1003003`) is emitted
**per server instance**. You see it once per session on the legacy path,
and once per request on the modern stateless path. A registration block
immediately before a tool call means the call landed on a freshly built
instance.

The "Server with version 3.4.0 started" line (log id `1000002`,
`serverInitialized`) is also emitted per instance, so a replica log shows
one startup line per session (legacy) or per request (modern stateless).

## 2. Per-session MongoDB client or shared? (the important one)

**Shared. The preconfigured connection and its driver client/connection
pool are process-level, not per session.**

- The app-level `SharedServerServices` owns a single `MCPConnectionStore`
  (`@mongodb-js/mcp-cli/dist/createServerServices.js:73`), created once per
  process.
- Each request-scoped server gets only a **scoped view** over that shared
  store: `connectionStore.view({ scope, owned })`
  (`createServerServices.js:224-232`).
- The preconfigured entry is seeded once at store construction
  (`connectionStore.js:43-62`) and carries `scope === undefined`, which
  makes it **visible to every scope** ("the registry only surfaces entries
  of that scope plus shared ones (`entry.scope === undefined`, e.g. the
  preconfigured entry)", `connectionStore.js:106-119`).
- The store "dials the preconfigured connection ahead of the first tool
  call" (`connectionStore.js:193`) and concurrent resolves share one dial
  (`preconfiguredDials`, `connectionStore.js:33`).

So a new session (or a new stateless request) builds a new MCP server
instance but reuses the process-wide MongoDB client and pool for the
preconfigured connection. **Measured-in-the-lab implication:** in a warm
process, the "new instance" cost is Node object construction and tool
registration, not MongoDB connection setup — MongoDB connection setup shows
up once per process. First-call-after-start on a cold process pays DNS, TLS,
and auth. (Note on logs: the pinned version defines `mongodbConnectTry`
(`1004003`) but never emits it, and a successful dial has no dedicated
completion id; only dial failures (`1004001`) are logged. New-dial
detection in the lab's parser is therefore by absence of evidence, and is
labeled measured-in-the-lab, not a documented signal.)

For a multi-replica deployment this also means: **each replica process has
its own pool.** A session that drifts from replica A to replica B pays a
full connect (DNS/TLS/auth) on B the first time.

## 3. Session lifecycle (legacy/2025-era path)

`LegacyMcpHttpHandler` (`legacyMcpHttpHandler.js`):

- `POST /mcp` with an `initialize` body creates a session: a
  transport/server pair built by `createSessionInstance()` (`:207`), stored
  in a `SessionStore` with defaults **idleTimeoutMS 600000, maxSessions
  1000, evictionIdleGraceMS 120000** (`mcpHttpServer.js:82-91`).
- Session-carrying requests are routed to the stored transport; an unknown
  id is a `404` with JSON-RPC error `-32003` "session not found" when
  `externallyManagedSessions` is off (`:376-385`).
- `DELETE /mcp` closes the session; the transport's `onclose` tears the
  server instance down (`:244-270`).
- GET /mcp is the SSE idle stream; it is rejected with `405` in JSON
  response mode (`:299-302`). SSE mode runs a 30 s keep-alive ping loop,
  which JSON mode skips (`:127-131`).

## 4. `externallyManagedSessions`

Option `externallyManagedSessions`, default **false**
(`userConfig.js:225-229`; env var `MDB_MCP_EXTERNALLY_MANAGED_SESSIONS`
using the documented `MDB_MCP_` + snake-cased-key rule,
`parseUserConfig.js:127`).

Behavior verified in `legacyMcpHttpHandler.js`:

- **Off (default):** an `initialize` that carries a client-supplied
  `mcp-session-id` is rejected with error `-32005`, "cannot provide
  sessionId when externally managed sessions are disabled" (`:326-338`).
  A request carrying an unseen session id gets `404` `session not found`
  (`:376-385`).
- **On:** a session-carrying request for an id the replica has never seen
  is **implicitly re-initialized**: the replica builds a fresh
  session/instance under the supplied id and restores the client's
  negotiated capabilities from the persisted session store if available
  (`:387-398`). An `initialize` with a client-supplied id is accepted and
  creates the session under that id (`:326`, `:341`).

**Consequence for a load-balanced deployment:** with
`externallyManagedSessions` on and no sticky sessions, every request that
lands on a replica that has not seen the id pays a full instance build
(the registration block) on that replica — the cross-replica signature.

## 5. Related options (exact names, defaults, env vars)

| Option | Default | Env var | Verified at |
| --- | --- | --- | --- |
| `transport` | `stdio` | `MDB_MCP_TRANSPORT` | `userConfig.js` |
| `httpHost` | — | `MDB_MCP_HTTP_HOST` | `userConfig.js` |
| `httpPort` | — | `MDB_MCP_HTTP_PORT` | `userConfig.js` |
| `dangerousHostBinding` | false | `MDB_MCP_DANGEROUS_HOST_BINDING` | `expressBasedHttpServer.js:27-31`; required since 3.0.0 to bind a non-loopback host |
| `httpResponseType` | `sse` (`json` also supported) | `MDB_MCP_HTTP_RESPONSE_TYPE` | `userConfig.js:328-332` |
| `maxSessions` | 1000 | `MDB_MCP_MAX_SESSIONS` | `userConfig.js:201-207`, `mcpHttpServer.js:86` |
| `idleTimeoutMs` | 600000 | `MDB_MCP_IDLE_TIMEOUT_MS` | `userConfig.js:208-212`, `mcpHttpServer.js:84` |
| `notificationTimeoutMs` | 540000 | `MDB_MCP_NOTIFICATION_TIMEOUT_MS` | `userConfig.js:213-216` |
| `evictionIdleGraceMS` | 120000 | `MDB_MCP_EVICTION_IDLE_GRACE_M_S` | `userConfig.js:221-224` |
| `externallyManagedSessions` | false | `MDB_MCP_EXTERNALLY_MANAGED_SESSIONS` | `userConfig.js:225-229` |
| `connectionScope` | `session` | `MDB_MCP_CONNECTION_SCOPE` | `userConfig.js:199` (deprecated; moving to `global`) |

The env-var rule is mechanical: `MDB_MCP_` + the camelCase key with `_`
inserted before each capital, uppercased (`parseUserConfig.js:127`).

## 6. Log IDs the parser keys on

From `@mongodb-js/mcp-core/dist/logId.js`; rendered lines look like
`[DEBUG] <id> - <context>: <message>` on stderr:

| id | context | message pattern | meaning |
| --- | --- | --- | --- |
| `1000002` | server | `Server with version <v> started and agent runner …` | a new server instance was built (per session on the legacy path, per request stateless) |
| `1003003` | tool | `Prevented registration of <tool> because … is disabled in the config` | instance tool registration block |
| `1003001` | tool | `Executing tool <tool>` / `Executed tool <tool>` | tool execution span; carries `x-request-id` in attributes when the client/proxy sent one (`requestIdAttr`, `helpers/requestIdAttr.js`) |
| `1006003` | — | session close notification | session close on DELETE |
| `1006005` | streamableHttpTransport | `Error handling request: …` | request failure |
| `1006010` | streamableHttpTransport | `Session with ID <id> not found` (and `…, implicitly re-initializing`) | unseen session id |
| `1004003` | — | MongoDB connect attempt | new driver dial (absence = reused pool) |

The `x-request-id` attribute is only logged when the incoming headers
carry one — so the proxy must generate it (or forward the client's) for
per-request correlation.
