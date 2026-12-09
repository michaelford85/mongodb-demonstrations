# Scale-out path: Global Cluster

The demo runs on a single-region replica set in the same GCP region as Cloud
Run. That is the right size for the stated workload (~5 ops/sec average,
~150 ops/sec peak, 80/20 read/write). When it outgrows one region, the path is
a **Global Cluster** (sharded, with zones).

## Future shard key

```
{ region: 1, country: 1, _id: 1 }
```

- `region` first so each region's zone owns its data and stays close to its
  users.
- `country` second, so isolation stays enforceable end to end.
- `_id` last to guarantee unbounded cardinality and even chunk distribution.

## How to get there

- One zone per demo region: AMER, EU, APAC, AFRICA.
- Requires **M30+** tiers and dedicated config servers (see
  `terraform/examples/global-cluster/`, reference only — not applied by the
  default flow).
- Move the regulated jurisdiction's data into its own zone (or keep the
  dedicated in-country cluster; both patterns compose).

## What changes in the app

Almost nothing. The data-access layer already pins every query to a country;
adding the region/country prefix to the shard key means those same queries
target a single shard.
