# Architecture

> All names and data in this demo are fictional. "ACME Ag" is not a real company.

## Big picture

```
                                   ┌──────────────────────────────┐
  Growers in 80+ countries         │        Cloud Run             │
  (12 seeded: US CA BR AR          │  API + UI (FastAPI, port 8080)│
   DE FR PL ES IN ID ZA KE)  ───▶  │  Direct VPC egress via NAT    │
                                   └──────┬───────────────┬───────┘
                                          │               │
                             operational  │               │ scheduled batch
                             reads/writes │               │ (15 min, paused by default)
                                          ▼               ▼
                              ┌──────────────────┐   ┌──────────────────┐
                              │  MongoDB Atlas    │◀──│     BigQuery      │
                              │  (GCP, same region│   │  data lake        │
                              │  as Cloud Run)    │   └──────────────────┘
                              │  M10 default      │            ▲
                              └───────┬──────────┘             │
                                      │ change streams          │
                                      ▼                        │
                              ┌──────────────────┐             │
                              │ Pub/Sub (sink) ───┼─────────────┘ (reverse path)
                              └──────────────────┘
```

## The one-sentence story

Cloud Run + Atlas covers the **operational** workload (transactional data,
caching, operational reads) while BigQuery stays the **lake** — the app cannot
query the lake directly, so the data it needs is synced in.

## Isolation model

**Placement decides where data is stored; access control and encryption decide
who can read it.**

1. **Placement** — one single-region Atlas cluster in the same GCP region as
   Cloud Run holds most countries. An optional second, small "in-country"
   cluster (Terraform `enable_in_country_cluster`, off by default) isolates a
   regulated jurisdiction. In production it belongs in its own Atlas project;
   this demo uses project-level API keys, so it deploys the extra cluster in
   the same project and isolates it via app-side routing.
2. **Access control** — enforced in three layers:
   - the app's data-access layer (`api/app/isolation.py`) rejects cross-country
     requests before MongoDB sees them;
   - per-country analyst database users with custom roles granting `find` only
     on that country's view (`leads_view_br`, `leads_view_de`, ...);
   - Atlas IP access list limited to the Cloud NAT static egress IPs and an
     explicit `developer_cidr` (never 0.0.0.0/0).
3. **Encryption** — Client-Side Field-Level Encryption with one data key per
   country. A DE key cannot decrypt a BR lead's contact fields, period.

## Data flow

- **Inbound (lake → Atlas):** a scheduled Cloud Run job pulls rows changed
  since a watermark from `leads_export` and upserts them into Atlas with an
  idempotent `bulkWrite` keyed on a stable business ID. Field-ownership rules
  decide which fields the sync may touch.
- **Reactive (on Atlas):** change streams recompute `engagement_summary` and
  invalidate `page_cache`.
- **Outbound (Atlas → lake):** Atlas change streams → Pub/Sub → BigQuery.
  Note that Atlas Stream Processing cannot read from BigQuery or Pub/Sub
  today; Pub/Sub is supported as a *sink* only.

## Why one database instead of three

The originally planned stack (Cloud Run → BigQuery + Postgres + Redis) needs
three operational stores glued together. Atlas replaces Postgres (transactions,
validated polymorphic collections) and Redis (TTL `page_cache`) in one place,
with change streams as the reactive layer — see demo chapter 4.

## Cloud Run notes

- `maxPoolSize` is capped at 10. Each Cloud Run instance opens its own
  connection pool; when instances scale out under a load spike, large pools
  cause **connection storms** on the cluster. Keep per-instance pools small
  and let the instance count carry the load.
- Min/max instances are set by Terraform (`cloud_run_min_instances` /
  `cloud_run_max_instances`).
- Traffic egresses through Cloud NAT with a reserved static IP, which is the
  only IP on the Atlas access list (plus an explicit developer CIDR).
