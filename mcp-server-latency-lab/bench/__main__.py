"""CLI entry point: python -m bench run --modes driver_warm,mcp_warm_stdio,mcp_cold"""

from __future__ import annotations

import argparse
import json
import sys

from .config import DEMO_ROOT, LabConfig, redact_uri
from .driver_runner import cluster_info, ping
from .runner import load_lookups, main_async

MODES_HELP = (
    "driver_warm | driver_find_plus_count | mcp_warm_stdio | mcp_warm_http | "
    "mcp_cold | mcp_tuned"
)


def cmd_run(args: argparse.Namespace) -> int:
    config = LabConfig.load()
    modes = [m.strip() for m in args.modes.split(",") if m.strip()]
    if not modes:
        print("error: --modes must list at least one mode", file=sys.stderr)
        return 2

    if config.ro_fell_back_to_rw:
        print(
            "WARNING: ATLAS_URI_RO is not set; falling back to ATLAS_URI_RW. "
            "The MCP server and the benchmark will connect with read/write credentials.",
            file=sys.stderr,
        )
    if not (config.atlas_uri_ro or config.atlas_uri_rw):
        print(
            "error: no cluster connection configured. Copy .env.example to .env and set "
            "ATLAS_URI_RW (and ideally ATLAS_URI_RO).",
            file=sys.stderr,
        )
        return 2

    if args.status:
        _print_status(config)
        return 0

    kwargs = {}
    if args.iterations is not None:
        kwargs["iterations"] = args.iterations
    if args.filter_variant:
        kwargs["variant"] = args.filter_variant
    if args.limit is not None:
        kwargs["limit"] = args.limit

    lookups = load_lookups()
    print(f"Running modes {modes} over {len(lookups)} lookups "
          f"({config.bench_warmup} warmup + {args.iterations or config.bench_iterations} measured)...")
    result = main_async(config, modes, **kwargs)
    print(json.dumps(result["summaries"], indent=2, default=str))
    print(f"\nWrote results to {result['summary_path']}")
    return 0


def _print_status(config: LabConfig) -> None:
    print("Configuration (secrets redacted):")
    print(f"  ATLAS_URI_RO: {redact_uri(config.effective_uri_ro)}")
    print(f"  ATLAS_URI_RW: {redact_uri(config.atlas_uri_rw)}")
    print(f"  MCP server version: {config.mcp_server_version} (launch: {config.mcp_launch_mode})")
    print(f"  Transport: {config.mcp_transport} ({config.mcp_http_host}:{config.mcp_http_port})")
    snap = config.snapshot()
    for key in ("mcp_read_only", "mcp_index_check", "mcp_max_documents_per_query",
                "mcp_max_bytes_per_query", "mcp_query_count_timeout_ms", "mcp_timeout_ms",
                "mcp_disable_untrusted_data_warning", "mcp_telemetry"):
        print(f"  {key}: {snap[key]}")
    try:
        import pymongo

        client = pymongo.MongoClient(config.effective_uri_ro, serverSelectionTimeoutMS=5000,
                                     appname="mcp-latency-lab")
        print(f"  ping round trip: {ping(client):.1f} ms")
        print(f"  cluster: {cluster_info(client)}")
        client.close()
    except Exception as exc:
        print(f"  cluster: unreachable ({exc})")


def main() -> int:
    parser = argparse.ArgumentParser(prog="bench", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    run_p = sub.add_parser("run", help="Run an interleaved benchmark")
    run_p.add_argument("--modes", required=True, help=f"comma-separated: {MODES_HELP}")
    run_p.add_argument("--iterations", type=int, default=None)
    run_p.add_argument("--warmup", type=int, default=None)
    run_p.add_argument("--filter-variant", default=None,
                       choices=["acct_rule", "acct_rule_current", "with_id_floor"])
    run_p.add_argument("--limit", type=int, default=None)
    run_p.add_argument("--status", action="store_true", help="Print status and ping, then exit")

    args = parser.parse_args()
    if args.command == "run":
        return cmd_run(args)
    return 2


if __name__ == "__main__":
    sys.exit(main())
