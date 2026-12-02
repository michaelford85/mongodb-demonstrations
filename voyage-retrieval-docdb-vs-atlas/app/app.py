"""Streamlit UI for the Voyage retrieval benchmark (DocumentDB vs Atlas).

Works in three modes:
  - Read-only from saved results (no database connection needed).
  - Live DocumentDB mode (Scenarios 0-2) for the side-by-side explorer.
  - Live Atlas mode (Scenario 3) for the side-by-side explorer.

Run:  streamlit run app/app.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

RESULTS = ROOT / "results"

st.set_page_config(page_title="Voyage Retrieval Benchmark", layout="wide")

st.title("Voyage AI Retrieval Benchmark — DocumentDB vs Atlas")
st.caption(
    "Scenario 0: baseline embeddings, no reranker (DocumentDB) · "
    "Scenario 1: + Voyage reranker (client-side) · "
    "Scenario 2: Voyage 4 embeddings + reranker · "
    "Scenario 3: Atlas Automated Embedding (autoEmbed) + Atlas Native Reranking "
    "($rerank — Preview feature)."
)


@st.cache_data
def list_runs():
    if not RESULTS.exists():
        return []
    return sorted([p for p in RESULTS.iterdir() if p.is_dir()])


def load_summary(run_dir: Path):
    f = run_dir / "summary.json"
    return json.loads(f.read_text()) if f.exists() else None


def load_meta(run_dir: Path):
    f = run_dir / "run_meta.json"
    return json.loads(f.read_text()) if f.exists() else None


tab_dash, tab_explore, tab_under = st.tabs(
    ["Results dashboard", "Side-by-side explorer", "Under the hood"]
)

# ---------------------------------------------------------------- dashboard
with tab_dash:
    runs = list_runs()
    if not runs:
        st.info(
            "No saved runs found in `results/`. Run "
            "`python -m bench run --scenarios 0,1,2` first, or benchmark live."
        )
        st.stop()
    run_dir = st.selectbox("Run", runs, format_func=lambda p: p.name)
    summary = load_summary(run_dir)
    meta = load_meta(run_dir)
    if summary is None:
        st.error("This run has no summary.json.")
        st.stop()

    st.subheader("Scenario comparison")
    meta_cfg = (meta or {}).get("config", {})

    def scenario_label(scn: int) -> str:
        if scn == 3:
            emb = f"voyage via autoEmbed ({meta_cfg.get('atlas_embedding_model', '?')})"
            rr = f"+ $rerank ({meta_cfg.get('atlas_reranker_model', '?')})"
            return f"3 · {emb} · {rr} · Atlas"
        emb = ("voyage-4 (client)" if scn == 2 else meta_cfg.get(
            "docdb_baseline_embedding_model", "baseline"))
        rr = meta_cfg.get("docdb_reranker_model", "?")
        rr = "no reranker" if rr == "none" else f"+ rerank {rr} (client)"
        return f"{scn} · {emb} · {rr} · DocumentDB"

    labels = {s["scenario"]: scenario_label(s["scenario"]) for s in summary}
    rows = []
    prev = None
    for s in summary:
        row = {
            "scenario": s["scenario"],
            "setup": labels[s["scenario"]],
            **{f"{k}@K": round(v, 4) for k, v in s["quality"].items()},
            "p50 total (s)": s["latency"]["total_retrieval"]["p50"],
            "p95 total (s)": s["latency"]["total_retrieval"]["p95"],
        }
        # Delta vs the previous scenario (0→1→2→3 story) and vs control
        if prev is not None:
            row["Δ nDCG vs prev"] = round(
                s["quality"]["ndcg"] - prev["quality"]["ndcg"], 4)
            row["Δ Recall vs prev"] = round(
                s["quality"]["recall"] - prev["quality"]["recall"], 4)
        prev = s
        rows.append(row)
    df = pd.DataFrame(rows).set_index("scenario")
    ctrl = summary[0]
    for scn in summary[1:]:
        df.loc[scn["scenario"], "Δ nDCG vs 0"] = round(
            scn["quality"]["ndcg"] - ctrl["quality"]["ndcg"], 4)
        df.loc[scn["scenario"], "Δ Recall vs 0"] = round(
            scn["quality"]["recall"] - ctrl["quality"]["recall"], 4)
    st.dataframe(df, use_container_width=True)

    st.subheader("What each step added (Δ vs previous scenario)")
    st.caption(
        "Quality columns compare against the immediately preceding scenario — "
        "0→1 isolates the reranker's contribution, 1→2 isolates the Voyage "
        "embedding model, 2→3 (when present) isolates moving embedding+rerank "
        "into Atlas. Latency columns show what that step cost at p95.")
    step_rows = []
    prev = None
    for s in summary:
        if prev is None:
            step_rows.append({"step": f"baseline (scenario {s['scenario']})",
                              "Δ nDCG": 0.0, "Δ Recall": 0.0,
                              "Δ p95 total (s)": 0.0,
                              "Δ p95 db+rerank (s)": 0.0})
        else:
            step_rows.append({
                "step": f"s{prev['scenario']} → s{s['scenario']}",
                "Δ nDCG": round(s["quality"]["ndcg"] - prev["quality"]["ndcg"], 4),
                "Δ Recall": round(s["quality"]["recall"] - prev["quality"]["recall"], 4),
                "Δ p95 total (s)": round(
                    s["latency"]["total_retrieval"]["p95"]
                    - prev["latency"]["total_retrieval"]["p95"], 4),
                "Δ p95 db+rerank (s)": round(
                    s["latency"].get("db_plus_rerank", {}).get("p95", 0)
                    - prev["latency"].get("db_plus_rerank", {}).get("p95", 0), 4),
            })
        prev = s
    st.dataframe(pd.DataFrame(step_rows), use_container_width=True, hide_index=True)

    st.subheader("Latency percentiles by stage")
    lat_rows = []
    for s in summary:
        for stage, ls in s["latency"].items():
            lat_rows.append(
                {
                    "scenario": s["scenario"],
                    "stage": stage,
                    "p50": ls["p50"],
                    "p90": ls["p90"],
                    "p95": ls["p95"],
                    "p99": ls["p99"],
                }
            )
    lat_df = pd.DataFrame(lat_rows)
    stage_choice = st.selectbox("Stage", sorted(lat_df["stage"].unique()))
    chart = (
        alt.Chart(lat_df[lat_df["stage"] == stage_choice])
        .transform_fold(["p50", "p90", "p95", "p99"], as_=["percentile", "seconds"])
        .mark_bar()
        .encode(
            x="scenario:N",
            y=alt.Y("seconds:Q", title="seconds"),
            color="percentile:N",
            column="percentile:N",
        )
    )
    st.altair_chart(chart, use_container_width=True)

    st.subheader("Breakdowns")
    for s in summary:
        st.markdown(f"**Scenario {s['scenario']}**")
        st.dataframe(
            pd.DataFrame(
                [
                    {"group": k, **{m: round(v, 3) for m, v in d.items()}}
                    for k, d in s["breakdowns"].items()
                ]
            ),
            use_container_width=True,
        )

    if meta:
        with st.expander("Run configuration (secrets redacted)"):
            st.json(meta)

# ---------------------------------------------------------------- explorer
with tab_explore:
    st.markdown(
        "Pick a fixture query or type your own, choose the query text "
        "(native question or English rephrase), and compare top-K results "
        "across enabled scenarios. Works offline against a saved run; live "
        "mode needs DOCDB_URI / ATLAS_URI in the environment."
    )
    queries = [json.loads(l) for l in open(ROOT / "data" / "eval_queries.jsonl")]
    qs = st.selectbox(
        "Fixture query",
        queries,
        format_func=lambda q: (
            f"{q['case_id']} ({q['language_script']}) — {q['original_question'][:60]}"
        ),
    )
    mode = st.radio("Query text", ["original_question", "english_rephrase"])
    custom = st.text_input("…or type a custom query (overrides selection)")
    query_text = custom or qs[mode]

    offline = st.checkbox("Offline (use saved per-query results)", value=True)
    if offline:
        # find the saved results for this fixture query in the selected run
        run_dir = (
            st.selectbox("Saved run", list_runs(), format_func=lambda p: p.name, key="explore_run")
            if list_runs()
            else None
        )
        if run_dir:
            for scen in sorted(meta["scenarios"] if meta else []):
                f = run_dir / f"scenario_{scen}.jsonl"
                if not f.exists():
                    continue
                match = None
                for line in open(f):
                    rec = json.loads(line)
                    if rec["query"]["case_id"] == qs["case_id"]:
                        match = rec
                        break
                if match:
                    gold = {g["doc_id"] for g in qs["relevant_doc_ids"] if g["relevance"] > 0}
                    with st.container(border=True):
                        st.markdown(
                            f"**Scenario {scen}** — "
                            f"nDCG={match['metrics']['ndcg']:.3f}, "
                            f"total={match['timings']['total_retrieval']:.3f}s"
                        )
                        for r in match["results"]:
                            hit = "🟢 gold" if r["doc_id"] in gold else "▫️"
                            st.markdown(
                                f"- {hit} `{r['doc_id']}` "
                                f"score={r['score'] if r['score'] is not None else '—'} "
                                f"rerank={r['rerank_score'] if r['rerank_score'] is not None else '—'}"
                            )
                            st.caption(r["text"][:200])
        else:
            st.info("No saved runs; uncheck Offline for live mode.")

# ------------------------------------------------------------- under the hood
with tab_under:
    st.markdown("The actual pipelines and index definitions used per scenario.")
    try:
        from bench.config import load_config

        cfg = load_config()
        from bench.adapters import AtlasAdapter, DocDBAdapter

        for scen in cfg.scenarios:
            try:
                adapter = AtlasAdapter(cfg) if scen == 3 else DocDBAdapter(cfg, scen)
                st.json(adapter.describe())
            except Exception as e:  # noqa: BLE001
                st.warning(f"Scenario {scen}: cannot build adapter here ({e})")
    except Exception as e:  # noqa: BLE001
        st.info(f"Configure .env to see live pipeline definitions ({e}).")

st.sidebar.markdown("**Notes**")
st.sidebar.markdown(
    "- `autoEmbed` is GA in Atlas; on M10+ clusters storage auto-scaling must "
    "be enabled.\n"
    "- `$rerank` is a Preview feature (MongoDB 9.0+ required).\n"
    "- Baseline (E5) embedding runs on local CPU: its embedding latency is not "
    "comparable; compare `db_plus_rerank` instead."
)
