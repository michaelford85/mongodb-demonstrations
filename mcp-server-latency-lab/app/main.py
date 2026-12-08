"""Streamlit GUI for the MCP Server latency lab.

Tabs: Status | Query runner | Benchmark | Explain & indexes | Tuning playground |
Best practices. The app works in read-only mode from saved results in results/
with no database connection or MCP server; live features degrade gracefully.
"""

from __future__ import annotations

import asyncio
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import streamlit as st

DEMO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(DEMO_ROOT))

from bench.config import DATABASE, COLLECTION, DEMO_ROOT, LabConfig, redact_uri  # noqa: E402
from bench.results import RESULTS_DIR, load_summary  # noqa: E402

st.set_page_config(page_title="MCP Server Latency Lab", layout="wide")

SECURITY_KNOBS = ("read-only", "untrusted-data warning", "index check")


def utcnow() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


@st.cache_data
def saved_runs() -> list[Path]:
    if not RESULTS_DIR.exists():
        return []
    return sorted(RESULTS_DIR.glob("run-*-summary.json"))


def show_fallback_warning(config: LabConfig) -> None:
    if config.ro_fell_back_to_rw:
        st.warning(
            "ATLAS_URI_RO is not set. The MCP server and the driver benchmark are "
            "falling back to ATLAS_URI_RW (read/write credentials). Create a "
            "read-only database user and set ATLAS_URI_RO."
        )


@st.cache_resource
def get_driver_client(uri: str):
    import pymongo

    return pymongo.MongoClient(uri, appname="mcp-latency-lab-ui", timeoutMS=30_000)


config = LabConfig.load()
show_fallback_warning(config)

tab_status, tab_query, tab_bench, tab_explain, tab_tuning, tab_docs = st.tabs(
    ["Status", "Query runner", "Benchmark", "Explain & indexes", "Tuning playground", "Best practices"]
)

# ───────────────────────────────────────────── Status ───────────────────
with tab_status:
    st.header("Status")
    live = config.atlas_uri_ro or config.atlas_uri_rw
    if not live:
        st.info(
            "No cluster configured (no .env). Browse saved runs under Benchmark → "
            "Load saved run. Everything else is disabled."
        )
    else:
        try:
            from bench.driver_runner import cluster_info, ping

            client = get_driver_client(redact_uri(live) and live)
            ping_ms = ping(client)
            info = cluster_info(client)
            c1, c2, c3 = st.columns(3)
            c1.metric("MongoDB version", info["mongodb_version"] or "?")
            c2.metric("Provider / region", f"{info['provider'] or '?'} / {info['region'] or '?'}")
            c3.metric("ping round trip", f"{ping_ms:.1f} ms")
            if ping_ms > 20:
                st.warning(
                    f"ping round trip is {ping_ms:.1f} ms (> 20 ms). The client is probably "
                    "not in the cluster's region; every number measured here includes "
                    "that network distance."
                )
        except Exception as exc:
            st.error(f"Cluster unreachable: {exc}")

        st.subheader("MCP server")
        from bench.mcp_client import server_command

        cmd, args = server_command(config)
        st.write(
            f"- Version pinned: **{config.mcp_server_version}** (package.json, exact)"
            f"\n- Launch mode: **{config.mcp_launch_mode}** (`{cmd} {' '.join(args)}`)"
            f"\n- Transport: **{config.mcp_transport}**"
            + (f" on {config.mcp_http_host}:{config.mcp_http_port}" if config.mcp_transport == "http" else "")
        )

        st.subheader("Active knobs")
        snap = config.snapshot()
        knob_cols = st.columns(4)
        labels = [
            ("mcp_read_only", "read-only"),
            ("mcp_index_check", "index check"),
            ("mcp_max_documents_per_query", "max documents"),
            ("mcp_max_bytes_per_query", "max bytes"),
            ("mcp_query_count_timeout_ms", "count timeout (ms)"),
            ("mcp_timeout_ms", "timeout (ms)"),
            ("mcp_disable_untrusted_data_warning", "untrusted-data warning disabled"),
            ("mcp_telemetry", "telemetry"),
        ]
        for i, (key, label) in enumerate(labels):
            knob_cols[i % 4].metric(label, snap[key])
        security_flags = [label for key, label in labels if key in (
            "mcp_read_only", "mcp_index_check", "mcp_disable_untrusted_data_warning")]
        st.caption(f"Security-relevant knobs: {', '.join(security_flags)}")

        if st.button("Run tools/list against a live session"):
            with st.spinner("Starting a warm MCP session..."):
                try:
                    from bench.mcp_client import list_tools, mcp_session, tool_schema_bytes

                    async def _probe():
                        async with mcp_session(config, live) as (session, _stages):
                            return await list_tools(session)

                    tools = asyncio.run(_probe())
                    st.write(f"Exposed tools: **{len(tools)}**, approx schema size: "
                             f"**{tool_schema_bytes(tools):,} bytes**")
                    st.write(", ".join(sorted(t["name"] for t in tools)))
                    st.caption(
                        "Approximate token cost ≈ schema bytes / 4. Compare with a run "
                        "where MCP_DISABLED_TOOLS hides Atlas and write tools."
                    )
                except Exception as exc:
                    st.error(f"MCP session failed: {exc}")

    st.caption(f"Checked at {utcnow()}. Read-only status: {config.mcp_read_only}")

# ─────────────────────────────────────── Query runner ───────────────────
with tab_query:
    st.header("Query runner")
    if not (config.atlas_uri_ro or config.atlas_uri_rw):
        st.info("Requires a configured cluster. See the Benchmark tab for saved results.")
    else:
        fixtures = json.loads((DEMO_ROOT / "data" / "sample_lookups.json").read_text())
        lookups = fixtures["lookups"]
        pick = st.selectbox(
            "Lookup from fixture",
            lookups,
            format_func=lambda l: f"{l['kind']}: {l['accountId']} / {l['ruleId']} ({l['versions']} versions)",
        )
        custom_account = st.text_input("accountId (overrides)", value="")
        custom_rule = st.text_input("rule.id (overrides)", value="")
        lookup = dict(pick)
        if custom_account and custom_rule:
            lookup["accountId"], lookup["ruleId"] = custom_account, custom_rule

        variant = st.selectbox("Filter variant", ["acct_rule", "acct_rule_current", "with_id_floor"])
        use_projection = st.checkbox("Projection (exclude payload)", value=True)
        limit = st.slider("Limit", 1, 50, 10)

        if st.button("Run through driver / MCP warm / MCP cold"):
            from bench.runner import FILTER_VARIANTS, run_benchmark

            filt = FILTER_VARIANTS[variant](lookup)
            st.code(json.dumps({"tool": "find", "arguments": {
                "connectionId": "preconfigured", "database": DATABASE,
                "collection": COLLECTION, "filter": filt, "limit": limit}},
                indent=2, default=str), language="json")

            async def _run():
                return await run_benchmark(
                    config, ["driver_warm", "mcp_warm_stdio", "mcp_cold"], [lookup],
                    variant=variant, projection={"payload": 0} if use_projection else None,
                    limit=limit, iterations=5, warmup=1,
                )

            with st.spinner("Running..."):
                result = asyncio.run(_run())
            st.subheader("Summaries (5 iterations)")
            st.json(result["summaries"], expanded=True)
            st.caption(f"Saved to {result['summary_path']}")

# ────────────────────────────────────────── Benchmark ───────────────────
with tab_bench:
    st.header("Benchmark")
    all_modes = ["driver_warm", "driver_find_plus_count", "mcp_warm_stdio",
                 "mcp_warm_http", "mcp_cold", "mcp_tuned"]
    chosen = st.multiselect("Modes", all_modes, default=["driver_warm", "driver_find_plus_count", "mcp_warm_stdio", "mcp_cold"])
    iterations = st.number_input("Iterations", 5, 500, config.bench_iterations)

    if st.button("Run benchmark") and chosen:
        if not (config.atlas_uri_ro or config.atlas_uri_rw):
            st.error("No cluster configured.")
        else:
            from bench.runner import load_lookups, main_async

            with st.spinner("Benchmarking (interleaved over the fixture lookups)..."):
                result = main_async(config, chosen, iterations=int(iterations))
            st.session_state["last_summaries"] = result["summaries"]

    summaries = st.session_state.get("last_summaries")
    if saved_runs():
        pick_run = st.selectbox("Load saved run", saved_runs(), format_func=lambda p: p.name)
        if st.button("Load"):
            loaded = load_summary(pick_run)
            st.session_state["last_summaries"] = loaded["summaries"]
            st.session_state["last_config"] = loaded.get("config", {})
    if not summaries:
        st.info("Run a benchmark or load a saved run. The app works read-only from results/.")
    else:
        st.subheader("p50 / p95 per mode")
        modes = [m for m in summaries if not m.startswith("_")]
        import pandas as pd

        df = pd.DataFrame({
            "p50": [summaries[m]["p50_ms"] for m in modes],
            "p95": [summaries[m]["p95_ms"] for m in modes],
        }, index=modes)
        st.bar_chart(df)

        import plotly.express as px

        cold = summaries.get("mcp_cold", {}).get("stages", {})
        if cold:
            stacked = pd.DataFrame({"ms": list(cold.values())},
                                   index=list(cold.keys()))
            fig = px.bar(stacked, orientation="h", labels={"value": "ms"},
                         title="Cold-mode stacked breakdown (mean ms per stage)")
            st.plotly_chart(fig)

        if "_derived" in summaries:
            st.subheader("Derived")
            st.json(summaries["_derived"], expanded=True)
        st.subheader("All summaries")
        st.json(summaries, expanded=True)

# ───────────────────────────────── Explain & indexes ────────────────────
with tab_explain:
    st.header("Explain & indexes")
    st.markdown(
        "Run `explain(\"executionStats\")` for each filter variant against both "
        "indexes. **Run explain on the exact filter the tool sends**, including "
        "any `_id` floor a wrapper adds."
    )
    if not (config.atlas_uri_ro or config.atlas_uri_rw):
        st.info("Requires a configured cluster.")
    else:
        from bench.driver_runner import explain_filter
        from bench.runner import FILTER_VARIANTS, load_lookups

        lookup = load_lookups()[0]
        index_choice = st.selectbox("Assumed index", ["acct_current_rule", "acct_rule_current"])
        variant = st.selectbox("Filter variant", list(FILTER_VARIANTS), key="explain_variant")
        if st.button("Explain"):
            try:
                client = get_driver_client(config.effective_uri_ro)
                filt = FILTER_VARIANTS[variant](lookup)
                result = explain_filter(client, DATABASE, COLLECTION, filt)
                c1, c2, c3, c4 = st.columns(4)
                c1.metric("keys examined", result["keys_examined"])
                c2.metric("docs examined", result["docs_examined"])
                c3.metric("n returned", result["n_returned"])
                c4.metric("execution time (ms)", result["execution_time_ms"])
                st.write("Plan stages:", " → ".join(result["winning_plan_stages"]))
                st.write("Index bounds:", result["index_bounds"])
                with st.expander("Raw explain output"):
                    st.json(result["raw"], expanded=False)
                st.caption(
                    "Hint: run the same explain with the other index hinted "
                    "(`.hint(index_name)`) to compare bounds, and through the MCP "
                    "`explain` tool to compare server time with tool time."
                )
            except Exception as exc:
                st.error(f"Explain failed: {exc}")

# ────────────────────────────────── Tuning playground ───────────────────
with tab_tuning:
    st.header("Tuning playground")
    st.markdown(
        "Change MCP knobs, restart the warm session with the new settings, and "
        "rerun a short benchmark. Security-relevant knobs are marked."
    )
    c1, c2, c3 = st.columns(3)
    ro = st.checkbox("read-only (security)", value=config.mcp_read_only)
    index_check = st.checkbox("index check (security)", value=config.mcp_index_check)
    untrusted_off = st.checkbox(
        "disable untrusted-data warning (security trade-off)", value=config.mcp_disable_untrusted_data_warning
    )
    max_docs = st.number_input("max documents per query", 1, 1000, config.mcp_max_documents_per_query)
    max_bytes = st.number_input("max bytes per query", 1024, 4_194_304, config.mcp_max_bytes_per_query)
    count_timeout = st.number_input("query count timeout (ms)", 10, 10_000, config.mcp_query_count_timeout_ms)

    if st.button("Restart warm session and run short benchmark"):
        if not (config.atlas_uri_ro or config.atlas_uri_rw):
            st.error("No cluster configured.")
        else:
            config.mcp_read_only = ro
            config.mcp_index_check = index_check
            config.mcp_disable_untrusted_data_warning = untrusted_off
            config.mcp_max_documents_per_query = int(max_docs)
            config.mcp_max_bytes_per_query = int(max_bytes)
            config.mcp_query_count_timeout_ms = int(count_timeout)
            from bench.runner import load_lookups, main_async

            with st.spinner("Restarting session and benchmarking..."):
                result = main_async(
                    config, ["driver_find_plus_count", "mcp_warm_stdio", "mcp_tuned"],
                    iterations=10,
                )
            st.json(result["summaries"], expanded=True)
            st.caption(f"Saved to {result['summary_path']}")

# ─────────────────────────────────────── Best practices ────────────────
with tab_docs:
    st.header("Best practices")
    bp = DEMO_ROOT / "BEST_PRACTICES.md"
    st.markdown(bp.read_text(), unsafe_allow_html=False)
