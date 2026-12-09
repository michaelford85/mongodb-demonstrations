# Global Cluster example (reference only)

This Terraform example shows the scale-out path for the ACDE Ag demo: a sharded
cluster with one zone per region (AMER, EU, APAC, AFRICA).

It is **not** part of `make foundation` or `make app` and is never applied by
the default flow.

Key points:

- Requires **M30+** tiers and **dedicated config servers**; auto-scaling and
  lower tiers do not support this shape.
- The future shard key is `{region: 1, country: 1, _id: 1}`
  (see `docs/scale-out.md`). Zones are defined per region so each country's
  data can be pinned to its region's zone.
- Apply manually only if you want to walk through the scale-out conversation.

```bash
cd terraform/examples/global-cluster
terraform init
terraform apply -var atlas_org_id=... -var project_id=...
```

All names and data in this demo are fictional.
