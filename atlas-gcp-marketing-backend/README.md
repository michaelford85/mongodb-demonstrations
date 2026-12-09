# ACME Ag Marketing Platform — Art of the Possible on MongoDB Atlas (GCP)

A 15-minute, four-chapter demo of MongoDB Atlas as the **operational backend**
for a fictional global marketing platform ("ACME Ag"), running on Google Cloud:
Cloud Run, with BigQuery kept strictly as the data lake.

> **All companies, names, and data in this demo are fictional.** ACME Ag is not
> a real company; every lead, campaign, and metric is generated sample data.
> No logos, no real customers, no pricing anywhere in this demo.

## Scenario (fictional)

ACME Ag plans an in-house marketing platform (campaigns, newsletters, landing
pages) for growers in 80+ countries across 4 regions (AMER, EU, APAC, AFRICA).
The planned GCP stack was Cloud Run + BigQuery (lake) + Postgres + Redis. This
demo shows Atlas covering the operational workload instead — while BigQuery
stays the lake — with:

- **Low-latency reads/writes worldwide** from a single-region cluster
  (chapter 1)
- **Country isolation**: one country's users can't read another's; regulated
  jurisdictions can be pinned to an optional in-country cluster (chapter 2)
- **BigQuery → Atlas sync** as an idempotent batch, with Atlas change streams
  reacting on the Atlas side (chapter 3)
- **One database instead of three**: transactions, polymorphic validated
  collections, and a TTL cache replace Postgres + Redis glue (chapter 4)

Out of scope: segmentation, Atlas Search, Vector Search, and pricing.

## Repository layout

```
api/            FastAPI app (Python 3.12) + lightweight UI in web/
seed/           Faker-based seed data (12 countries, 4 regions)
sync/           BigQuery → Atlas idempotent sync (Cloud Run job)
loadtest/       Headless Locust job → loadtest_results collection
tests/          pytest + httpx smoke tests (incl. cross-country block proof)
terraform/
  00-foundation/   Atlas project(s), clusters, users/roles, VPC/NAT, KMS,
                   Secret Manager, BigQuery dataset, service accounts
  10-app/          Cloud Run service + jobs, Cloud Scheduler, per-region NAT
  examples/global-cluster/   Reference-only sharded Global Cluster example
docs/           architecture.md, scale-out.md
```

## Prerequisites

- Docker (for `make local`) — the offline path needs nothing else
- Terraform >= 1.6, `gcloud`, `mongosh` (optional)
- An Atlas organization ID
- Python 3.12 for the seed/tests

## Credentials (never in files)

All credentials live in one `.env` file (git-ignored). Copy, fill in, and load
it before any `make` target:

```bash
cp .env.example .env    # then edit .env
set -a; source .env; set +a
```

`.env.example` documents every variable:

- **Atlas** — project-level API keys work; `ATLAS_PROJECT_ID` (exported to Terraform as `TF_VAR_atlas_project_id`) must point at an **existing** Atlas project,
  and either `MONGODB_ATLAS_PUBLIC_KEY` / `MONGODB_ATLAS_PRIVATE_KEY` or the
  service-account pair `MONGODB_ATLAS_CLIENT_ID` / `MONGODB_ATLAS_CLIENT_SECRET`.
- **GCP** — `GCP_PROJECT_ID`; prefer `gcloud auth application-default login`
  (run once), or point `GOOGLE_APPLICATION_CREDENTIALS` at a service-account
  key kept **outside the repo**.
- **App runtime** — `MONGODB_URI`, `IN_COUNTRY_MONGODB_URI`, `IN_COUNTRY_CODE`
  (normally injected by Terraform / Secret Manager; only needed when running
  the API by hand).
- **Local fallbacks** — `LOCAL_KMS_MASTER_KEY`, `LOCAL_BQ_FALLBACK_FILE`.

Minimum IAM roles for the GCP service account:
`roles/secretmanager.secretAccessor`, `roles/cloudkms.cryptoKeyDecrypter`,
`roles/bigquery.dataEditor`, `roles/run.developer`, `roles/run.invoker`,
plus `roles/artifactregistry.writer` for the account doing `make build`.

## Run it

### Offline (`make local`)

```bash
make local          # docker compose: local MongoDB 8 replica set + API/UI
# in another shell:
docker compose exec api python /seed/seed.py --scale small
open http://localhost:8080
```

Locally the demo falls back to a local KMS master key and a local JSONL file
in place of BigQuery — the same application code runs locally and on GCP.

### On GCP

```bash
cp .env.example .env    # fill in, then: set -a; source .env; set +a
gcloud auth application-default login

cp terraform/00-foundation/terraform.tfvars.example terraform/00-foundation/terraform.tfvars
cp terraform/10-app/terraform.tfvars.example terraform/10-app/terraform.tfvars
make init && make foundation      # Atlas + GCP foundation (~10-20 min)
bash scripts/set_secrets.sh       # version the Atlas URI in Secret Manager
make build                        # Cloud Build → Artifact Registry
make app                          # Cloud Run service + jobs + scheduler
make seed                         # load sample data into Atlas + BigQuery
make demo                         # prints the Cloud Run URL
```

The optional in-country cluster is enabled with
`enable_in_country_cluster = true` in the foundation tfvars (off by default).

## Teardown warning

`make destroy` **permanently deletes** the Atlas cluster(s) (and all data),
Cloud Run services/jobs, Cloud Scheduler, the VPC/NAT egress IPs, Secret
Manager secrets, KMS key versions, and the BigQuery dataset. There is no undo.

### Verifying everything is gone

After `make destroy`, audit leftovers:

```bash
make status    # lists any surviving Cloud Run, Compute, KMS, Scheduler resources
```

The first two passes of `make destroy` already handle the one asynchronous
straggler: Direct VPC egress leaves a `serverless-ipv4-cloudrun-*` address
reservation behind each Cloud Run service; it releases on Google's schedule
(minutes to a few hours) and blocks subnet deletion until then. The destroy
loop polls for up to 10 minutes; if it times out, just run `make destroy`
again later.

Two resources intentionally survive and are both free:

- **The KMS key ring** — GCP never deletes key rings (GUI or API). The next
  `make foundation` imports it automatically. Key *versions* are destroyed.
- **Google's `default` network** in your project — not created by this demo.

### Deleting the VPC and subnet in the console (optional)

If you prefer the GUI over re-running `make destroy`:

1. Open **VPC network → IP addresses** in the console. If a
   `serverless-ipv4-cloudrun-*` address still exists, it cannot be deleted
   yet — come back when its "in use by" reference is gone (then it deletes
   with no prompt).
2. **VPC network → VPC networks → `marketing-demo-vpc` → DELETE**. This
   deletes the subnet(s) with it. If the subnet refuses with
   `resourceInUseByAnotherResource`, the reservation from step 1 hasn't
   released yet — wait and retry.

After deleting anything manually in the console, clear Terraform's stale
memory of it so the next `make foundation` starts clean:

```bash
cd terraform/00-foundation && rm -f terraform.tfstate terraform.tfstate.backup
cd ../10-app          && rm -f terraform.tfstate terraform.tfstate.backup
```

(`.env` and `terraform.tfvars` must survive — they hold your credentials.)

## 15-minute demo script

1. **(0:00) Setup.** Open the UI. "ACME Ag sells to growers in 80+ countries.
   Planned stack: Cloud Run, BigQuery lake, Postgres + Redis. We replaced the
   operational half with one Atlas cluster."
2. **(1:00) Chapter 1 — Performance.** Run the load test at 5 / 150 / 1,500
   ops/sec. Talk track: p50 in-region, p95/p99 across continents against a
   single cluster; 1,500 ops/sec = 10x peak headroom. Saved runs are shown as
   fallback, so the live run is optional.
3. **(5:00) Chapter 2 — Country isolation.** DE user requests BR data →
   blocked at the data-access layer. Then `analyst_de` reading
   `leads_view_br` → authorization error. Then BR contact fields decrypt with
   the BR key and fail with the DE key. Placement view: main cluster holds
   most countries; DE optionally routed to its own in-country cluster.
   Key line: "placement decides where data is stored; access control and
   encryption decide who can read it."
4. **(9:00) Chapter 3 — Sync.** Run the sync live; run it again — no
   duplicates (watermark + idempotent upsert). Field ownership: sync only
   touches source-owned fields, and only when newer. Change-stream panel
   recomputes summaries and invalidates the cache — say "change streams on
   Atlas", never "from BigQuery". Note honestly: Atlas Stream Processing
   cannot read from BigQuery or Pub/Sub today (Pub/Sub is a sink only); its
   fit here is the reverse path.
5. **(12:00) Chapter 4 — One database.** Publish a campaign (multi-document
   transaction), show two very different block structures in one validated
   collection, hit the TTL cache, and close on the before/after diagram.
6. **(14:00) Close** with the three audience questions below.

## Audience questions

1. How fresh does synced data need to be?
2. Which countries legally require in-country storage?
3. Does the per-profile size estimate include event history?
