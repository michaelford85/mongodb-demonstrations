"""CLI entry point.

python -m bench run --scenarios 0,1,2,3
python -m bench preflight
python -m bench loadtest --scenarios 0,1,2
python -m bench cost
"""

from __future__ import annotations

import argparse
import csv
import json
import platform
import time
from pathlib import Path

from .adapters import AtlasAdapter, DocDBAdapter, latency_summary
from .config import Config, ConfigError, load_config
from .cost import estimate_scenario, load_pricing
from .loadtest import run_load_test
from .metrics import aggregate, breakdowns, evaluate_query

ROOT = Path(__file__).resolve().parent.parent
RESULTS = ROOT / "results"
DATA = ROOT / "data"


def load_queries(cfg: Config) -> list[dict]:
    if cfg.data_source == "local_export" and cfg.local_eval_queries:
        path = Path(cfg.local_eval_queries)
    else:
        path = DATA / "eval_queries.jsonl"
    return [json.loads(l) for l in path.open()]


def package_versions() -> dict:
    out = {"python": platform.python_version()}
    try:
        import pymongo

        out["pymongo"] = pymongo.version
    except ImportError:
        pass
    try:
        import voyageai

        out["voyageai"] = getattr(voyageai, "__version__", "unknown")
    except ImportError:
        pass
    return out


def make_adapter(cfg: Config, scenario: int, offline: bool = False):
    if offline:
        from .offline import OfflineAdapter

        return OfflineAdapter(cfg, scenario)
    if scenario == 3:
        return AtlasAdapter(cfg)
    return DocDBAdapter(cfg, scenario)


def cmd_run(cfg: Config, scenarios: list[int] | None = None, offline: bool = False) -> int:
    scenarios = scenarios if scenarios else cfg.scenarios
    queries = load_queries(cfg)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    out_dir = RESULTS / stamp
    out_dir.mkdir(parents=True, exist_ok=True)

    run_meta = {
        "timestamp": stamp,
        "scenarios": scenarios,
        "config": cfg.redacted_snapshot(),
        "package_versions": package_versions(),
        "top_k": cfg.top_k,
        "num_queries": len(queries),
    }
    (out_dir / "run_meta.json").write_text(json.dumps(run_meta, indent=2))

    summary_rows = []
    for scenario in scenarios:
        print(f"=== Scenario {scenario} ===")
        adapter = make_adapter(cfg, scenario, offline=offline)

        # Warm-up
        for q in queries[: cfg.warmup_queries]:
            try:
                adapter.retrieve(q)
            except Exception as e:  # noqa: BLE001
                print(f"  warm-up error: {e}")
                break

        jsonl_path = out_dir / f"scenario_{scenario}.jsonl"
        per_query: list[dict] = []
        stage_times: dict[str, list[float]] = {}
        with jsonl_path.open("w") as f:
            for q in queries:
                # Repetitions: report spread; take the median total for metrics
                runs = [adapter.retrieve(q) for _ in range(cfg.run_repetitions)]
                runs.sort(key=lambda r: r["timings"]["total_retrieval"])
                r = runs[len(runs) // 2]  # median run
                ranked = [x["doc_id"] for x in r["results"]]
                m = evaluate_query(ranked, q["relevant_doc_ids"], cfg.top_k)
                rec = {
                    "query": q,
                    "metrics": m,
                    "timings": r["timings"],
                    "results": r["results"],
                    "all_runs": [t["timings"]["total_retrieval"] for t in runs],
                }
                f.write(json.dumps(rec, ensure_ascii=False, default=str) + "\n")
                per_query.append(rec)
                for k, v in r["timings"].items():
                    if v is not None:
                        stage_times.setdefault(k, []).append(v)

        agg = aggregate([r["metrics"] for r in per_query])
        bd = breakdowns(per_query, cfg.top_k)
        lat = {stage: latency_summary(vals) for stage, vals in stage_times.items()}
        summary = {"scenario": scenario, "quality": agg, "latency": lat, "breakdowns": bd}
        summary_rows.append(summary)
        print(
            f"  nDCG@{cfg.top_k}={agg['ndcg']:.3f} "
            f"Recall@{cfg.top_k}={agg['recall']:.3f} "
            f"p95 total={lat['total_retrieval']['p95']:.3f}s"
        )

    with (out_dir / "summary.csv").open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["scenario", "metric", "value"])
        for s in summary_rows:
            for k, v in s["quality"].items():
                w.writerow([s["scenario"], k, f"{v:.4f}"])
            for stage, ls in s["latency"].items():
                for p in ("p50", "p90", "p95", "p99", "mean"):
                    w.writerow([s["scenario"], f"{stage}_{p}", f"{ls[p]:.4f}"])
    (out_dir / "summary.json").write_text(json.dumps(summary_rows, indent=2, default=str))

    # Cost estimates
    pricing = load_pricing()
    costs = {str(s): estimate_scenario(s, cfg, pricing) for s in scenarios}
    (out_dir / "cost.json").write_text(json.dumps(costs, indent=2))
    print(f"\nWrote results to {out_dir}")
    return 0


async def cmd_loadtest(cfg: Config, scenarios: list[int], two_x: bool) -> int:
    queries = load_queries(cfg)
    for scenario in scenarios:
        adapter = make_adapter(cfg, scenario)
        conc = cfg.load_concurrency * (2 if two_x else 1)
        qps = cfg.load_target_qps * (2 if two_x else 1)
        print(f"=== Load test scenario {scenario} (concurrency={conc}, target {qps} QPS) ===")
        for q in queries[: cfg.warmup_queries]:
            adapter.retrieve(q)
        res = await run_load_test(adapter.retrieve, queries, conc, qps, cfg.load_duration_seconds)
        print(json.dumps(res, indent=2, default=str))
        stamp = time.strftime("%Y%m%d-%H%M%S")
        out = RESULTS / f"loadtest_s{scenario}_{stamp}.json"
        out.write_text(json.dumps(res, indent=2))
        print(f"  -> {out}")
    return 0


def cmd_cost(cfg: Config) -> int:
    pricing = load_pricing()
    for s in cfg.scenarios:
        est = estimate_scenario(s, cfg, pricing)
        print(f"Scenario {s}: ${est['total_usd_per_1000q']:.4f} / 1000 queries")
        for r in est["rows"]:
            print(f"  {r['item']}: ${r['usd_per_1000q']:.4f}")
    return 0


def cmd_preflight(cfg: Config) -> int:
    print("Config OK. Scenarios:", cfg.scenarios)
    ok = True
    if cfg.needs_docdb:
        if not __import__("os").environ.get("DOCDB_URI"):
            print(
                "[~] DOCDB_URI not set — needed for live DocumentDB runs "
                "(Scenarios 0-2). Set it from the Terraform output."
            )
        else:
            print("[+] DOCDB_URI set")
    if cfg.needs_atlas:
        from .atlas_preflight import run_preflight

        ok = run_preflight(cfg)
    print("Preflight", "OK" if ok else "reported gaps above")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="bench")
    parser.add_argument("command", choices=["run", "loadtest", "cost", "preflight"])
    parser.add_argument("--scenarios", default=None)
    parser.add_argument(
        "--two-x", action="store_true", help="2x load profile (double concurrency and QPS)"
    )
    parser.add_argument(
        "--offline",
        action="store_true",
        help="credential-free smoke run over the synthetic "
        "corpus (token-overlap scoring; no DB or APIs)",
    )
    parser.add_argument("--env-file", default=None)
    args = parser.parse_args(argv)
    try:
        cfg = load_config(args.env_file)
    except ConfigError as e:
        print(f"CONFIG ERROR: {e}")
        return 1
    scenarios = [int(x) for x in args.scenarios.split(",")] if args.scenarios else cfg.scenarios
    if args.command == "run" and args.offline:
        return cmd_run(cfg, scenarios, offline=True)
    if args.command == "run":
        return cmd_run(cfg, scenarios)
    if args.command == "loadtest":
        return asyncio_run_wrapper(cfg, scenarios, args.two_x)
    if args.command == "cost":
        return cmd_cost(cfg)
    return cmd_preflight(cfg)


def asyncio_run_wrapper(cfg, scenarios, two_x):
    import asyncio

    return asyncio.run(cmd_loadtest(cfg, scenarios, two_x))


if __name__ == "__main__":
    raise SystemExit(main())
