# Log signatures (lab-generated examples)

All examples below were written by hand from this lab's own runs and
fixtures (`tests/fixtures/`). No real-world log lines are reproduced.
Line format is what `docker compose logs --timestamps` produces for the
server's stderr logger; IDs come from the pinned version's
`LogId` table (see [http-session-internals.md](http-session-internals.md#6-log-ids-the-parser-keys-on)).

## 1. New instance per request

Signature: a **full `Prevented registration` block plus a `Server … started`
line immediately before** each `Executing tool find` — meaning the call was
served by a freshly built instance. Happens with `http_session_per_call`
(new session per call), with the modern stateless path, and with
`externallyManagedSessions` on when a request lands on a replica that has
not seen the session id.

```
1700000000.251 mcp-2  | [DEBUG] 1003003 - tool: Prevented registration of create-collection because read-only mode is enabled, its operation type, `create`, is disabled in the config
1700000000.251 mcp-2  | [DEBUG] 1003003 - tool: Prevented registration of drop-database because read-only mode is enabled, its operation type, `delete`, is disabled in the config
1700000000.252 mcp-2  | [INFO] 1000002 - server: Server with version 3.4.0 started and agent runner {"name":"mcp","version":"0.1.0"}
1700000000.300 mcp-2  | [DEBUG] 1003001 - tool: Executing tool find attributes: {"x-request-id": "req-0002"}
1700000000.302 mcp-2  | [DEBUG] 1003001 - tool: Executed tool find attributes: {"x-request-id": "req-0002"}
```

Parser output for this request (`analysis/parse_logs.py`; in real
docker-composed logs the correlation id renders as
`(x-request-id=<id>)` after the message — the parser accepts both that and
the JSON-attributes form):

```json
{
  "request_id": "req-0002",
  "replica": "mcp-2",
  "tool_exec_ms": 2.0,
  "registration_ms": 1.0,
  "had_registration_block": true,
  "instance_start_seen": true,
  "proxy_upstream_ms": 49.0,
  "client_total_ms": 51.0,
  "unattributed_ms": 0.0
}
```

Read: the database work is ~2 ms; the replica spent ~1 ms building and
registering the instance; the rest of the client's time is transport and
network.

## 2. Warm session

Signature: **no registration block and no `Server … started` line before
the tool execution** — the call reused a live session on that replica.

```
1700000010.420 mcp-1  | [DEBUG] 1003001 - tool: Executing tool find attributes: {"x-request-id": "req-a3"}
1700000010.421 mcp-1  | [DEBUG] 1003001 - tool: Executed tool find attributes: {"x-request-id": "req-a3"}
```

Parser output:

```json
{
  "request_id": "req-a3",
  "replica": "mcp-1",
  "tool_exec_ms": 1.0,
  "registration_ms": 0.0,
  "had_registration_block": false,
  "instance_start_seen": false,
  "proxy_upstream_ms": 2.0,
  "client_total_ms": 118.0,
  "unattributed_ms": 116.0
}
```

Read: instance creation is ruled out for this request; `unattributed_ms`
here is network + proxy + client-side time (the fixture client total is
artificially high to illustrate the split).

## 3. Cross-replica session

Signature: **the same `mcp-session-id` is served by more than one
replica**, and the replica seeing the id for the first time logs
`Session with ID … not found, implicitly re-initializing` followed by a
registration block — a whole new instance built mid-session. This is what
round-robin load balancing does to a session when
`externallyManagedSessions` is on.

```
1700000010.250 mcp-2  | [INFO] 1000002 - server: Server with version 3.4.0 started and agent runner {"name":"mcp","version":"0.1.0"}
1700000010.251 mcp-2  | [DEBUG] 1006010 - streamableHttpTransport: Session with ID 44444444-4444-4444-4444-444444444444 not found, implicitly re-initializing
1700000010.251 mcp-2  | [DEBUG] 1003003 - tool: Prevented registration of drop-collection because read-only mode is enabled, its operation type, `delete`, is disabled in the config
1700000010.320 mcp-2  | [DEBUG] 1003001 - tool: Executing tool find attributes: {"x-request-id": "req-a2"}
1700000010.322 mcp-2  | [DEBUG] 1003001 - tool: Executed tool find attributes: {"x-request-id": "req-a2"}
```

Parser summary for the fixture:

```json
{
  "sessions_tracked": 1,
  "cross_replica_sessions": 1,
  "cross_replica_detail": {
    "44444444-4444-4444-4444-444444444444": ["mcp-1", "mcp-2"]
  },
  "instances_per_100_requests": 66.67
}
```

## 4. Warm process, reused MongoDB pool

The MongoDB client for the preconfigured connection is process-wide (see
[http-session-internals.md](http-session-internals.md#2-per-session-mongodb-client-or-shared-the-important-one)).
The pinned version defines a connect-attempt log id (`1004003`) but **never
emits it**, and a successful dial has no dedicated completion line; only
dial failures are logged (`1004001`). So the lab detects a new dial by
**absence of evidence**: a replica's first request in a window where no
connection-failure lines appear is consistent with either a reused pool or
an unlogged dial. Treat `new_mongodb_dial` in the parser output as
measured-in-the-lab, not a documented signal. If you need ground truth,
watch the server side (`currentOp`/profiler) or the replica's TCP
connections instead.
