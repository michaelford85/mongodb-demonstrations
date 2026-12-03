# Voyage AI Retrieval Benchmark — DocumentDB vs Atlas

An anonymized, runnable demonstration of how **Voyage AI embeddings and rerankers**
improve retrieval quality and retrieval-stage latency for a multilingual
agricultural-advisory RAG application, benchmarked against the same synthetic
corpus, the same query set, and the same evaluation harness.

## The story (step by step)

| Scenario | Embeddings | Reranker | Database | What it shows |
|---|---|---|---|---|
| **0** (control) | Baseline (`hf:intfloat/multilingual-e5-large-instruct` or `openai:text-embedding-3-small`), client-side | none | Amazon DocumentDB 8.0 | The starting point |
| **1** | Baseline, client-side | Voyage AI reranker, client-side | Amazon DocumentDB 8.0 | What the reranker alone adds (0 → 1) |
| **2** | Voyage 4, client-side | Voyage AI reranker, client-side | Amazon DocumentDB 8.0 | What Voyage embeddings add with the database held constant (1 → 2) |
| **3** | Voyage 4 via **Atlas Automated Embedding** (`autoEmbed`, in-database) | **Atlas Native Reranking** (`$rerank`, in-database) | MongoDB Atlas | What moving embedding + reranking inside the database adds (2 → 3) |

Scenarios 0–2 run **without any Atlas configuration**. Scenario 3 assumes the
cluster already exists from [`../atlas-cluster-provisioning/`](../atlas-cluster-provisioning/).

## Architecture

```mermaid
flowchart LR
  subgraph AWS["AWS (one region, dedicated VPC)"]
    subgraph VPC["Private subnets (2 AZs) + NAT gateway"]
      R[EC2 benchmark runner<br/>SSM Session Manager, no SSH]
      D[(DocumentDB 8.0<br/>instance-based cluster<br/>HNSW vector indexes<br/>private endpoint)]
    end
  end
  subgraph Atlas["MongoDB Atlas (same AWS region)"]
    A[(Atlas cluster M10+<br/>autoEmbed + $vectorSearch<br/>+ $rerank)]
  end
  V[Voyage AI API<br/>embeddings + rerank]
  R -->|client-side embed / rerank<br/>Scenarios 0-2| V
  R -->|Scenarios 0-2| D
  R -->|Scenario 3: text in, vectors + rerank in-database| A
  R -->|custom queries| S[Streamlit app<br/>results + explorer]
```

All latency numbers are measured **from the EC2 runner inside the same AWS
region** as both databases. Provision the Atlas cluster in the same region as
`AWS_REGION`; the preflight check compares regions and prints a warning on a
mismatch.

## Documentation findings (verified 2026-11-30)

Deviations from the original plan are called out:

* **Atlas Automated Embedding (`autoEmbed`)** — GA in Atlas; index field
  definition uses `type: "autoEmbed"`, `modality`, `model`, optional
  `numDimensions` (default 1024), `quantization`, `similarity`. Supported text
  models: `voyage-4-lite`, `voyage-4`, `voyage-4-large` (`voyage-code-4` Atlas
  only). `$vectorSearch` queries supply the raw text in a `query` field — no
  client-side vector. M10+ dedicated clusters **require storage auto-scaling**
  (also satisfied by `atlas-cluster-provisioning` defaults; M0/Flex also work).
  Voyage API key is **not** needed for `autoEmbed` (billed via Atlas).
  *Deviation:* the plan said M10+ auto-scaling was a hard prerequisite for all
  tiers; docs show M0/Flex supported too.
* **Atlas Native Reranking (`$rerank`)** — stage syntax:
  `{"$rerank": {"query": {"text": "..."}, "path": "...", "numDocsToRerank": N,
  "model": "..."}}`. Requires **MongoDB 9.0+** and the **project-level**
  setting "Native Reranking: $rerank in the Aggregation Pipeline" (Project
  Owner role).
  *Deviations:* the plan said 8.3+ — current docs say **9.0+**; and current
  docs do not label `$rerank` Preview in Atlas (self-managed automated
  embedding is what carries a Preview label). We still surface a Preview
  notice in the UI as a conservative measure.
* **Amazon DocumentDB vector search** — engine **8.0** adds the
  `$vectorSearch` aggregation operator (HNSW only: `m` 2–100,
  `efConstruction` 4–1000 and ≥ 2×m, search-time `numCandidates`); engine 5.0
  supports only the classic `$search.vectorSearch` operator with `efSearch`.
  **Index dimension limit: 2,000** (voyage-4 at 2048 is rejected at config
  validation). **No in-query filter parameter is documented** — filters must
  run after the vector search, so the demo overfetches (see Known
  limitations). No separate supported-instance-class list exists for vector
  search.
* **Voyage AI API** — current models `voyage-4-large` / `voyage-4` /
  `voyage-4-lite` (32K context) all support selectable output dimensions
  **256 / 512 / 1024 (default) / 2048** via `output_dimension`. `input_type`
  is `query` or `document`. Rerank: up to **1,000 documents/request**,
  query ≤ 8,000 tokens; recommended models are `rerank-3` / `rerank-3-lite`
  (`rerank-2.5` / `rerank-2.5-lite` still supported). Official Python client:
  `voyageai`.

Doc links:

* Atlas Automated Embedding: <https://www.mongodb.com/docs/vector-search/crud-embeddings/automated-embedding/>, <https://www.mongodb.com/docs/vector-search/indexes/vector-search-type/>
* Atlas `$rerank`: <https://www.mongodb.com/docs/vector-search/query/aggregation-stages/rerank/>, <https://www.mongodb.com/docs/vector-search/query/native-reranking/managing/>
* `$rankFusion`: <https://www.mongodb.com/docs/manual/reference/operator/aggregation/rankFusion/>
* DocumentDB vector search: <https://docs.aws.amazon.com/documentdb/latest/developerguide/vector-search.html>
* Voyage AI: <https://docs.voyageai.com/docs/embeddings>, <https://docs.voyageai.com/docs/reranker>, <https://docs.voyageai.com/reference/embeddings-api>, <https://docs.voyageai.com/reference/reranker-api>, <https://docs.voyageai.com/docs/pricing>

## Synthetic data

All data is synthetic and brand-neutral (`Product A-17 Insecticide` style);
no real organization, product, or person names. Fixed seed → deterministic
output. Generated by `data/generate_corpus.py` into a gitignored
`data/generated/`:

| Collection | Count | Shape |
|---|---|---|
| `agronomy` | 1,500 | advice paragraph + `(crop: Wheat, stage: Sowing, sub-stage: ...)` metadata line, 46 crops |
| `products` | ~723 | `textContent` newline "Key: Value" label text; several products used on many crops (hard near-duplicates) |
| `articles` | 150 | pest / disease symptom + treatment text |

The committed fixture `data/eval_queries.jsonl` holds 150 farmer-style
questions with gold labels set **by construction** (each query targets specific
generated doc IDs, graded relevance 0–3): `case_id`, `intent` (AGRONOMY /
PRODUCTS), `language_script` (Roman incl. romanized Hindi, Devanagari,
Kannada, Telugu, Tamil, Gujarati), `original_question` (with misspellings and
code-mixing), `english_rephrase`, `is_follow_up` + `previous_question`,
optional `filters`, `relevant_doc_ids`. Hard cases: near-duplicate products
across crops, dose questions, follow-ups, native-script questions with no
English words.

> **Note:** native-script question text was machine-authored. Review with a
> native speaker before showing it externally.

### Optional private-data mode

Set `DATA_SOURCE=local_export`, `LOCAL_EXPORT_DIR` (gitignored), and optionally
`LOCAL_FIELD_MAP` (JSON mapping demo field names → exported field names per
collection) and `LOCAL_EVAL_QUERIES`. Pre-existing vector fields in the export
are ignored by default. Never commit or log private data.

## Every environment variable

See [`.env.example`](./.env.example) — it documents every variable with safe
defaults. Highlights:

* **Scenario selection** — `SCENARIOS` (e.g. `0,1,2`; omit Atlas variables
  unless 3 is selected).
* **Models** — `DOCDB_BASELINE_EMBEDDING_MODEL` (prefix `hf:` or `openai:`),
  `DOCDB_EMBEDDING_MODEL`, `DOCDB_RERANKER_MODEL` (or `none`),
  `ATLAS_EMBEDDING_MODEL`, `ATLAS_RERANKER_MODEL` (or `none`).
* **Dimensions** — `DOCDB_EMBEDDING_DIMENSIONS` (validated ≤ 2000),
  `ATLAS_EMBEDDING_DIMENSIONS`, `ATLAS_EMBEDDING_QUANTIZATION`.
* **Retrieval knobs** — `TOP_K`, `NUM_CANDIDATES`, `RERANK_CANDIDATES`,
  `HNSW_M`, `HNSW_EF_CONSTRUCTION`, `EF_SEARCH`, `USE_METADATA_FILTERS`,
  `HYBRID_ENABLED`, `RRF_K`, `QUERY_TEXT_FIELD` (`english_rephrase` vs
  `original_question` — the toggle that shows multilingual models skipping the
  translation step).
* **Data source** — `DATA_SOURCE`, `LOCAL_EXPORT_DIR`, `LOCAL_FIELD_MAP`,
  `LOCAL_EVAL_QUERIES`.
* **AWS / DocumentDB** — `AWS_REGION`, `DOCDB_ENGINE_VERSION`,
  `DOCDB_INSTANCE_CLASS`, `DOCDB_INSTANCE_COUNT`, `DOCDB_SECONDARY_REGIONS`
  (empty by default; DocumentDB is regional — the Terraform provider used here
  does not manage DocumentDB Global Clusters, so multi-region is documented as
  unsupported in this demo rather than half-implemented),
  `RUNNER_INSTANCE_TYPE`, `NAME_PREFIX`, `OWNER_TAG`.
* **Atlas (Scenario 3)** — `ATLAS_URI` (or the repo-standard equivalent
  emitted by `atlas-cluster-provisioning`), `ATLAS_DATABASE`.
* **Secrets (environment only, never echoed)** — `VOYAGE_API_KEY`,
  optional `OPENAI_API_KEY`. Do not put AWS keys here; use `AWS_PROFILE` / the
  standard credential chain.
* **Load test** — `LOAD_CONCURRENCY` (6), `LOAD_TARGET_QPS` (4, matching the
  observed production peak), `LOAD_DURATION_SECONDS`, `WARMUP_QUERIES`,
  `RUN_REPETITIONS`.

## Setup

```bash
cd voyage-retrieval-docdb-vs-atlas
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt -r requirements-dev.txt
cp .env.example .env    # fill in; SCENARIOS=0,1,2 needs no Atlas variables

# Only for the hf: baseline (Scenario 0-1 with DOCDB_BASELINE_EMBEDDING_MODEL
# =hf:intfloat/multilingual-e5-large-instruct): install the local-model extra.
# It needs ~2 GB RAM at load time — the default t3.xlarge runner has plenty;
# on a t3.small/large, switch the baseline to openai:text-embedding-3-small.
pip install -r requirements-baseline.txt
```

### AWS infrastructure (Scenarios 0–2)

```bash
cd terraform
./tf.sh init
./tf.sh fmt          # fmt -check
./tf.sh validate
./tf.sh apply        # you must do this; not run during implementation
aws ssm start-session --target $(terraform -chdir=. output -raw runner_instance_id)
```

What it creates: dedicated VPC (private subnets across 2 AZs + 1 NAT gateway
for outbound Voyage API calls), security groups, DocumentDB subnet + cluster
parameter groups, instance-based DocumentDB 8.0 cluster (TLS on, encryption at
rest, deletion protection off for the demo, master password in Secrets
Manager), and a t3.xlarge EC2 runner reached via SSM Session Manager only (no
public SSH, no public DocumentDB endpoint). Every resource is tagged with
`NAME_PREFIX`, `OWNER_TAG`, and `purpose=demo`.

On the runner — **all load and benchmark steps for Scenarios 0–2 run here,
not on your laptop** (DocumentDB has no public endpoint; its security group
only accepts port 27017 from the runner):

```bash
# 1. open a session from your laptop (the only step that runs locally after apply)
aws ssm start-session --target $(cd terraform && terraform output -raw runner_instance_id)

# ----- everything below runs ON the runner (Amazon Linux 2023) -----
sudo -su ec2-user
cd ~   # user-data already prepared ~/venv and the TLS bundle ~/bundle/global-bundle.pem

# 2. get this demo folder onto the runner (it is NOT there yet)
git clone https://github.com/michaelford85/mongodb-demonstrations.git demo
cd demo/voyage-retrieval-docdb-vs-atlas
~/venv/bin/pip install -r requirements.txt

# 3. copy your filled-in .env up from your laptop (or re-create it here):
#    cp .env.example .env and fill in the same values. The .env is small and
#    gitignored, so pasting it in a nano session is usually the simplest route.

# 4. point the runner at DocumentDB. The Terraform output only exists where the
#    state lives (your laptop), so either copy it over or read it from Secrets Manager:
export DOCDB_URI='mongodb://demoadmin:<password>@voyage-retrieval-demo-cluster.cluster-XXXXXXXX:27017/?tls=true&replicaSet=rs0'
export DOCDB_TLS_CA=/home/ec2-user/bundle/global-bundle.pem
#    (the master password is in Secrets Manager under
#     "<NAME_PREFIX>-docdb-master"; DOCDB_TLS_CA makes load_docdb.py use the RDS bundle)

# 5. preflight, load, and benchmark — from inside the same region/VPC
~/venv/bin/python -m bench preflight
~/venv/bin/python scripts/load_docdb.py --scenario 0
~/venv/bin/python scripts/load_docdb.py --scenario 2 --drop-existing
~/venv/bin/python -m bench run --scenarios 0,1,2
```

`python -m bench run --offline` and the Streamlit dashboard *do* run fine on
your laptop; only live DocumentDB runs must go through the runner.

### First-time run on the runner (the smooth path)

Everything below runs **on the runner**, in this order — each step depends on
the previous one being complete:

```bash
su - ec2-user                                   # lands in /home/ec2-user (writable)
git clone https://github.com/michaelford85/mongodb-demonstrations.git demo --branch devel
cd demo/voyage-retrieval-docdb-vs-atlas
cp .env.example .env && nano .env               # include DOCDB_URI + DOCDB_TLS_CA (see README top)
~/venv/bin/pip install -r requirements.txt
~/venv/bin/pip install torch --index-url https://download.pytorch.org/whl/cpu  # CPU wheel FIRST
~/venv/bin/pip install -r requirements-baseline.txt             # only for the hf: baseline
python -m bench preflight
python scripts/load_docdb.py --scenario 0       # embeds, uploads, creates HNSW indexes,
                                                # and WAITS until each index serves queries
python scripts/load_docdb.py --scenario 2       # Voyage API — a few minutes
python -m bench run --scenarios 0,1,2
```

Notes that save an hour:

* Long jobs: run with `nohup ... > load0.log 2>&1 &` and `tail -f load0.log`.
  The SSM session dies after ~20 min idle (input counts, output doesn't); a
  `nohup`'d job survives. Raise the idle timeout in Systems Manager →
  Session Manager → Preferences if you want longer interactive sessions.
* `load_docdb.py` checkpoints progress every 64 docs and caches every
  embedding, so re-runs resume instead of re-billing.
* If the first benchmark returns all-zero metrics at ~2 ms latency, the vector
  index was not ready (older clones) or collections are empty — the loader now
  waits for the index automatically; verify with `mongosh` (installed on the
  runner by user-data):
  `mongosh "$DOCDB_URI" --tlsCAFile ~/bundle/global-bundle.pem --eval 'db.getSiblingDB("voyage_retrieval_demo").agronomy_baseline.countDocuments({})'`

Estimated AWS cost: DocumentDB `db.r6g.large` + storage ≈ **$0.28/hr**, NAT
gateway ≈ **$0.045/hr**, t3.xlarge runner ≈ **$0.166/hr** → roughly **$10–11 per
day** plus data transfer.

### Atlas (Scenario 3 only)

The cluster comes from [`../atlas-cluster-provisioning/`](../atlas-cluster-provisioning/)
(defaults: AWS replica set, compute auto-scaling enabled — the `autoEmbed`
prerequisite; set `MONGODB_VERSION=9.0` there so `$rerank` is available).
Manual steps this demo cannot do for you:

1. **Enable Native Reranking** — Atlas UI → Project → Settings → enable
   "Native Reranking: $rerank in the Aggregation Pipeline" (Project Owner).
2. **Network access** — add the runner's public egress IP (via the NAT
   gateway) to the project's IP access list, or use a private endpoint.
3. Provision the cluster in the **same AWS region as `AWS_REGION`**.

Then in `.env`: `SCENARIOS=0,1,2,3`, `ATLAS_URI=...`, and run
`python scripts/load_atlas.py --drop-existing` (loads raw text, creates
`autoEmbed` + filter indexes, waits for READY, and logs initial-sync time).

## Run

```bash
# credential-free smoke run (no AWS/Atlas/API keys; token-overlap scoring)
.venv/bin/python -m bench run --offline --scenarios 0,1,2,3

# load embeddings into DocumentDB (per scenario), then create HNSW indexes
.venv/bin/python scripts/load_docdb.py --scenario 0
.venv/bin/python scripts/load_docdb.py --scenario 2 --drop-existing

# preflight (checks DOCDB_URI; for Scenario 3: MongoDB 9.0+, $rerank probe,
# auto-scaling guidance)
.venv/bin/python -m bench preflight

# the real benchmark
.venv/bin/python -m bench run --scenarios 0,1,2        # DocumentDB only
.venv/bin/python -m bench run --scenarios 0,1,2,3      # with Atlas

# load test (6 concurrent / 4 QPS; add --two-x for 12 / 8)
.venv/bin/python -m bench loadtest --scenarios 0,1,2,3

# cost estimates per 1,000 queries
.venv/bin/python -m bench cost

# dashboard + explorer (works offline from results/)
.venv/bin/streamlit run app/app.py
```

Results land in gitignored `results/<timestamp>/`: per-query JSONL,
`summary.csv`, `summary.json`, `cost.json`, `run_meta.json` (redacted config
snapshot, model names, dimensions, package versions) — so every run is
reproducible from the recorded config.

### Getting results off the runner

The Terraform creates a `<name_prefix>-results-<account_id>` S3 bucket the
runner can write to (no SSH needed — there is none).

**On the runner** (set BUCKET in every new shell, or add it to `.env`):

```bash
BUCKET=voyage-retrieval-demo-results-$(aws sts get-caller-identity --query Account --output text)
aws s3 sync results/ s3://$BUCKET/results/
```

**On your laptop** (same region default profile):

```bash
BUCKET=voyage-retrieval-demo-results-980128770015   # your account id; or: aws s3 ls | grep voyage-retrieval
aws s3 sync s3://$BUCKET/results/ results/
streamlit run app/app.py                            # select the new run in the dropdown
```

One-off alternative for a single folder: on the runner,
`tar czf /tmp/results.tgz -C ~/demo/voyage-retrieval-docdb-vs-atlas results`,
then `aws s3 cp /tmp/results.tgz s3://<any-bucket-you-own>/` and untar locally.

## Verification checklist

```bash
.venv/bin/python -m pytest -q            # 18 offline tests
./terraform/tf.sh fmt && ./terraform/tf.sh validate
.venv/bin/python -m bench preflight      # SCENARIOS=0,1,2 passes with no Atlas vars
.venv/bin/python -m bench run --offline --scenarios 0,1,2,3
.venv/bin/streamlit run app/app.py       # dashboard loads the offline run
```

## Cleanup / teardown

Order matters — stop the hourly cost first, then the stateful services.

**1. Copy any results you want to keep off the runner** (see "Getting results
off the runner" above) — destroying the stack deletes the results bucket.

**2. Tear down AWS (from your laptop, `terraform/`):**

```bash
cd terraform
./tf.sh destroy        # type "yes". Takes ~10 min: DocumentDB cluster and the
                       # NAT gateway are the slow parts.
```

* `skip_final_snapshot = true` — no snapshot charges; `aws_default_security_group`
  owns the DB access rules, so its deletion revokes them cleanly (no
  `DependencyViolation`).
* The Secrets Manager master-password secret has `recovery_window_in_days = 0`
  — deleted immediately.
* If you previously added **manual** SG rules (e.g. following older
  troubleshooting steps), the runner SG may fail with `DependencyViolation`.
  Fix: revoke the referencing rule, then re-run `./tf.sh destroy` (idempotent
  — it cleans up whatever state remains). See Troubleshooting below.

**3. Tear down Atlas (only if you provisioned it for Scenario 3):**

```bash
cd ../../atlas-cluster-provisioning
./teardown.sh          # prompts you to type the cluster name to confirm
```

**4. Verify nothing is left billing (laptop):**

```bash
aws docdb describe-db-clusters --query 'DBClusters[].[DBClusterIdentifier,Status]' --output text
aws ec2 describe-instances --filters "Name=tag:purpose,Values=demo" \
  --query 'Reservations[].Instances[].[InstanceId,State.Name]' --output text
aws ec2 describe-nat-gateways --filter "Name=tag:Name,Values=voyage-retrieval-demo*" \
  --query 'NatGateways[].[NatGatewayId,State]' --output text   # "deleting" is fine
aws s3 ls | grep voyage-retrieval                               # results bucket should be gone
```

**5. Local leftovers (laptop, optional):**

```bash
.venv/bin/python scripts/cleanup_demo.py --confirm   # deletes local generated
    # data, embedding caches, and results. Also drops demo-owned collections in
    # DocumentDB/Atlas if reachable (they won't be after destroy; it warns and
    # continues). NEVER touches the Atlas cluster itself.
```

## Interpreting results

* **Quality** — Precision@K, Recall@K, MRR@K, nDCG@K, hit rate at `TOP_K`,
  overall and by `intent`, `language_script`, `is_follow_up`.
* **Latency** — per stage: query embedding, database, rerank, total retrieval
  (p50/p90/p95/p99), median over `RUN_REPETITIONS` after `WARMUP_QUERIES`
  warm-up. Scenario 3 reports total retrieval (embedding happens in-database)
  with a `$rerank` breakout (`rerank_breakout`) timing pipelines with and
  without the stage.
* **Fairness flag** — the baseline E5 embedding runs on local CPU; its
  embedding latency is not comparable to an API call. Report and compare
  `db_plus_rerank` (database + rerank) instead; the harness emits both.
* **Cost** — `bench/cost.py` counts embedding + rerank tokens per scenario and
  prices them from `bench/pricing.json` (with "last verified" date and doc
  links). Infrastructure cost is a manual slot in the same file.

## Troubleshooting (from real runs)

* **`ServerSelectionTimeoutError` / port 27017 blocked from the runner, cluster
  reports `available`** — DocumentDB instances always inherit the VPC **default**
  security group (the provider's `aws_docdb_cluster` resource has no SG
  argument). This demo therefore manages the default SG's rules via
  `aws_default_security_group` (commit `fb03401` and later — apply any commit
  of that vintage or newer). On older deployments, check the SG the instance
  actually has and repair its rules:
  ```bash
  aws docdb describe-db-instances \
    --query 'DBInstances[0].VpcSecurityGroups' --output json   # often the "default" SG
  aws ec2 describe-security-groups --group-ids <that-sg-id> \
    --query 'SecurityGroups[0].[VpcId, IpPermissions]' --output json
  ```
  It must show `tcp/27017` sourced from the runner SG. If missing, repair and
  then run `./tf.sh apply` to reconcile state:
  ```bash
  aws ec2 authorize-security-group-ingress --group-id <docdb-sg-id> \
    --protocol tcp --port 27017 --source-group <runner-sg-id>
  ```
  Also verify DocumentDB *instance* status (not just the cluster) is
  `available`, that the endpoint resolves inside the VPC CIDR, and —
  importantly — that the instance's `VpcSecurityGroups` is the
  **Terraform-managed** `*-docdb-*` SG, not the VPC `default` SG (a group
  named "default" means the cluster missed its managed SG; check
  `aws docdb describe-db-instances --query 'DBInstances[0].VpcSecurityGroups'`).
* **`DependencyViolation` when destroying the runner SG** — some SG rule in
  the VPC references the runner SG. Known sources: a manual repair rule added
  to the VPC default SG (the `aws_default_security_group` resource removes
  only the rules it knows about), or an SG-to-SG reference left after an
  in-place instance replacement. The referrer is usually the VPC `default` SG.
  **Important:** do NOT combine the `ip-permission.group-id` and
  `egress.ip-permission.group-id` filters in one `describe-security-groups`
  call — they AND together and an ingress-only referrer matches nothing.
  Copy-paste runbook (only the SG id needs substituting):
  ```bash
  SG=<runner-sg-id-that-failed>          # from the destroy error line
  VPC=<vpc-id>                           # from the VPC destroy line in the plan
  REF=$(aws ec2 describe-security-groups \
    --filters Name=vpc-id,Values=$VPC Name=ip-permission.group-id,Values=$SG \
    --query 'SecurityGroups[0].GroupId' --output text)
  aws ec2 describe-security-group-rules --filters Name=group-id,Values=$REF \
    --query "SecurityGroupRules[?ReferencedGroupInfo.GroupId=='$SG'].{id:SecurityGroupRuleId,egress:IsEgress,port:FromPort}" \
    --output table
  aws ec2 revoke-security-group-ingress --group-id $REF \
    --security-group-rule-ids $(aws ec2 describe-security-group-rules \
      --filters Name=group-id,Values=$REF \
      --query "SecurityGroupRules[?ReferencedGroupInfo.GroupId=='$SG' && IsEgress==\`false\`].SecurityGroupRuleId" \
      --output text)
  aws ec2 revoke-security-group-egress --group-id $REF \
    --security-group-rule-ids $(aws ec2 describe-security-group-rules \
      --filters Name=group-id,Values=$REF \
      --query "SecurityGroupRules[?ReferencedGroupInfo.GroupId=='$SG' && IsEgress==\`true\`].SecurityGroupRuleId" \
      --output text)
  aws ec2 delete-security-group --group-id $SG && echo DELETED
  ./tf.sh destroy    # finishes the rest (fast)
  ```
  Also check for orphan ENIs if no referrer is found:
  `aws ec2 describe-network-interfaces --filters Name=group-id,Values=$SG`.
* **Runner booted without pip/git (`~/venv` missing, cloud-init
  `scripts-user` failed at boot)** — user-data ran before the NAT gateway was
  serving outbound traffic, so `dnf` failed on first boot (fixed in
  commit `4907991`: user-data now waits for outbound connectivity and retries
  each install). Recover an affected runner manually:
  ```bash
  sudo dnf install -y python3.11 python3.11-pip git nmap-ncat
  python3.11 -m venv ~/venv && ~/venv/bin/pip install -U pip
  mkdir -p ~/bundle
  curl -sS https://truststore.pki.rds.amazonaws.com/global/global-bundle.pem \
    -o ~/bundle/global-bundle.pem
  ```
  (mongosh optional — see the repo setup in `terraform/main.tf` user-data.)
  Diagnose with `cloud-init status` and
  `sudo tail -40 /var/log/cloud-init-output.log`.
* **`pip install sentence-transformers` fills the disk** — pip pulled the
  CUDA torch build (~7 GB). Install CPU-only torch first (see
  `requirements-baseline.txt`); the runner root volume defaults to 20 GB
  (`RUNNER_ROOT_VOLUME_GB`).
* **Fresh clone has no corpus** — `data/generated/` is gitignored;
  `load_docdb.py`, `load_atlas.py`, and the offline adapter auto-run
  `data/generate_corpus.py` when it is missing.
* **Cannot clone on the runner / permission denied** — `sudo -su ec2-user`
  keeps the previous working directory; use `su - ec2-user` or `cd ~` first.
* **`ec2-user` cannot run `aws docdb describe-*` on the runner** — the role
  only has read-only describe permissions added for diagnostics; re-`apply`
  if the role predates commit `7e89f46`.

## Known limitations

* `$rerank` is a Preview-stage feature requiring MongoDB 9.0+ and a
  project-level setting toggle; it cannot be used inside `$rankFusion`
  sub-pipelines, on views, or with CSFLE/QE.
* DocumentDB applies metadata filters **after** the vector query; the demo
  overfetches (`OVERFETCH_MULTIPLIER`) which can reduce effective recall under
  selective filters.
* DocumentDB vector indexes cannot be compound, so embeddings live in
  per-model collections (`agronomy_baseline`, `agronomy_voyage`, …).
* `HYBRID_ENABLED` on DocumentDB uses a `$text` leg + client-side RRF — an
  approximation; production systems typically pair DocumentDB with a dedicated
  keyword engine. On Atlas, hybrid uses `$rankFusion` before `$rerank`.
* Baseline E5 embedding latency is CPU-hosted and not comparable (see above).
* Synthetic data approximates a real agri-advisory corpus in shape only;
  absolute metric values will differ on production data.
* `DOCDB_SECONDARY_REGIONS` is parsed and validated but the Terraform in this
  folder manages a single regional cluster; DocumentDB Global Clusters are not
  covered by the provider resources used here.
* Native-script fixture text is machine-authored — review before external use.

## Repository hygiene

* `.gitignore` covers `.env`, `data/generated/`, `results/`, `.cache/`,
  `local_export/`, Terraform state/plans (state is treated as sensitive).
* No secrets, connection strings, or real names anywhere in this folder.
* Sibling demos and `atlas-cluster-provisioning` are untouched.

## Files

| Path | Purpose |
|---|---|
| `data/generate_corpus.py` | deterministic synthetic corpus |
| `data/generate_queries.py` | regenerates the committed `data/eval_queries.jsonl` |
| `data/eval_queries.jsonl` | 150-query evaluation fixture with gold labels |
| `bench/` | config, adapters (DocDB / Atlas / offline), metrics, load test, cost |
| `scripts/load_docdb.py` | embed + load DocumentDB, HNSW (+optional Text v2) indexes |
| `scripts/load_atlas.py` | raw-text load, `autoEmbed` + filter (+Search) indexes, wait READY |
| `scripts/cleanup_demo.py` | `--confirm`-gated demo-owned cleanup |
| `terraform/` | VPC + DocumentDB + SSM runner; `tf.sh` |
| `app/app.py` | Streamlit dashboard / explorer / under-the-hood |
| `tests/` | offline unit tests (metrics, config, RRF, data determinism) |
