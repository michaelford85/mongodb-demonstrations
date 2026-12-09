# MongoDB Demonstrations

A growing collection of self-contained demos for **MongoDB Atlas** — covering provisioning, replication and sharding, search and vector search, encryption, change streams, retrieval-augmented generation, agentic AI, and several head-to-head comparisons against other cloud databases.

Each subfolder is independent and ships with its own README, `.env.example`, dependencies, and run instructions. Pick the topic you're interested in and start there.

## Prerequisites

Most demos connect to a running Atlas cluster. Two folders exist to provision one declaratively via Terraform — start with these if you don't already have a cluster handy:

| Folder | Purpose |
|---|---|
| **[`atlas-cluster-provisioning/`](./atlas-cluster-provisioning/)** | Dedicated replica-set cluster (single- or multi-region), with optional Atlas Search nodes and Compute Auto-Scale enabled by default (the prerequisite for Atlas Automated Embedding). |
| **[`atlas-sharded-cluster-provisioning/`](./atlas-sharded-cluster-provisioning/)** | Companion module for `SHARDED` and `GEOSHARDED` (Global Cluster) topologies with per-shard region control. |

Each provisioner has its own `.env.example`, a one-line `./deploy.sh`, and a matching `./teardown.sh`. Demos that need other infrastructure — Azure Cosmos DB, Aurora PostgreSQL with pgvector, and others — carry their own provisioning folder alongside the demo that uses it.

## Using a demo

```bash
cd <demo-folder>            # any folder in this repo
cat README.md               # walkthrough, setup, and run order
cp .env.example .env        # fill in connection details
# then follow the folder's README for installs and run commands
```

## Search & vector search

| Folder | Purpose |
|---|---|
| **[`full-text-search/`](./full-text-search/)** | Atlas Search (Lucene) vs. regex over `sample_mflix` — performance, relevance scoring, and fuzzy matching. |
| **[`atlas-search-index-benchmark/`](./atlas-search-index-benchmark/)** | Benchmark Search index build-to-ready time and lexical search latency/throughput (plus optional capped write churn) — plan-only by default, triple opt-in writes, non-production clusters only. |
| **[`hybrid-search-lab/`](./hybrid-search-lab/)** | Keyword, semantic, hybrid (`$rankFusion`), and reranked search side by side, each showing the exact pipeline it ran. |
| **[`voyageai-vector-embeddings/`](./voyageai-vector-embeddings/)** | Client-side Voyage AI embeddings with `$vectorSearch` and reranking over a product catalog. |
| **[`voyageai-embedding-eval/`](./voyageai-embedding-eval/)** | Streamlit evaluation of Voyage AI vs. one competing embedding model on a public BEIR benchmark using Atlas Vector Search — NDCG, MRR, Recall, Precision, MAP, with an offline dry run. |
| **[`multi-tenant-vector-search/`](./multi-tenant-vector-search/)** | Multi-tenant architecture: one shared **flat** index (pre-filtered by `tenant_id`) for the many small tenants, plus a dedicated **HNSW** index on a per-tenant **View** for each large tenant, with a router and a flat-vs-HNSW benchmark. |
| **[`product-catalog-studio/`](./product-catalog-studio/)** | GUI-first MongoDB 101/201 session: one collection holding three product shapes, a create/edit form that needs no migration, and keyword / semantic / hybrid retrieval over the same documents. |

## Networking & private connectivity

| Folder | Purpose |
|---|---|
| **[`atlas-privatelink-tgw-multiregion/`](./atlas-privatelink-tgw-multiregion/)** | Terraform lab proving a VM in one AWS region can reach both regions of an existing multi-region Atlas replica set over AWS PrivateLink, hub VPCs and inter-region Transit Gateway peering — no public Atlas connectivity, no SSH, no public IPs. |
| **[`atlas-azure-to-aws-networking/`](./atlas-azure-to-aws-networking/)** | Terraform demo comparing two connectivity patterns from an Azure-hosted application to an Atlas cluster in AWS: public TLS with a NAT-gateway IP access list, vs. site-to-site VPN + AWS PrivateLink — deployable separately or side by side. |

## Integrations & CMDB

| Folder | Purpose |
|---|---|
| **[`atlas-servicenow-cmdb-demo/`](./atlas-servicenow-cmdb-demo/)** | Exploratory, read-only sync of Atlas inventory (org → projects → clusters → processes) into a ServiceNow CMDB via the documented IRE API — mock mode with synthetic fixtures needs no credentials, dry-run by default, live writes double-gated. |

## Operational backend on Google Cloud

| Folder | Purpose |
|---|---|
| **[`atlas-gcp-marketing-backend/`](./atlas-gcp-marketing-backend/)** | "Art of the possible": Atlas as the operational backend (reads/writes, country isolation, BigQuery→Atlas sync, transactions + TTL cache) for a fictional global marketing platform on Cloud Run — BigQuery stays the lake. |

## Conventions

- **Python** demos use [PyMongo](https://pymongo.readthedocs.io/) and [`python-dotenv`](https://pypi.org/project/python-dotenv/); `.env` is the single source of truth for connection strings and credentials.
- **Sharding** scripts are written in [`mongosh`](https://www.mongodb.com/docs/mongodb-shell/) where the shell's helpers are idiomatic (`sh.shardCollection`, `sh.updateZoneKeyRange`, and friends).
- **Infrastructure** is Terraform where the target cloud has a provider; Bicep for Azure-only resources; Ansible for orchestration of multi-service local deployments.
- Secrets stay out of git: every folder's `.gitignore` excludes `.env`, and `.env.example` files contain placeholders only.

## Who this is for

Solutions architects validating a design, developers prototyping an integration, customers evaluating a feature, or anyone curious about how Atlas behaves in practice rather than only on paper. Where a demo compares Atlas to another platform (PostgreSQL + pgvector, Cosmos DB, and others), the comparison is set up symmetrically so the trade-offs are visible from real runs.
