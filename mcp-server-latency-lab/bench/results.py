"""Result persistence: JSONL per call, summary JSON, summary CSV, config snapshot."""

from __future__ import annotations

import csv
import json
import platform
import sys
import time
from pathlib import Path

from .config import DEMO_ROOT, LabConfig

RESULTS_DIR = DEMO_ROOT / "results"


def results_dir() -> Path:
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    return RESULTS_DIR


def run_snapshot(config: LabConfig, modes: list[str], extra: dict | None = None) -> dict:
    snap = config.snapshot()
    snap.update(
        {
            "modes": modes,
            "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "python_version": sys.version.split()[0],
            "node_version": _node_version(),
            "platform": platform.platform(),
        }
    )
    if extra:
        snap.update(extra)
    return snap


def _node_version() -> str | None:
    import shutil
    import subprocess

    node = shutil.which("node")
    if not node:
        return None
    try:
        return subprocess.run([node, "--version"], capture_output=True, text=True, timeout=10).stdout.strip()
    except Exception:
        return None


def write_run(config: LabConfig, modes: list[str], per_call: list[dict],
              summaries: dict[str, dict], extra: dict | None = None) -> Path:
    out = results_dir()
    stamp = time.strftime("%Y%m%d-%H%M%S")
    base = out / f"run-{stamp}"

    snap = run_snapshot(config, modes, extra)

    jsonl_path = base.with_suffix(".jsonl")
    with jsonl_path.open("w") as fh:
        fh.write(json.dumps({"type": "config", **snap}, default=str) + "\n")
        for call in per_call:
            call = dict(call)
            # documents can be large; keep a size marker instead of the payload
            docs = call.pop("docs", None)
            call["docs_in_payload"] = len(docs) if isinstance(docs, list) else None
            fh.write(json.dumps({"type": "call", **call}, default=str) + "\n")

    summary_path = base.with_name(base.name + "-summary.json")
    summary_path.write_text(json.dumps({"config": snap, "summaries": summaries}, indent=2, default=str))

    csv_path = base.with_name(base.name + "-summary.csv")
    with csv_path.open("w", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["mode", "n", "p50_ms", "p90_ms", "p95_ms", "p99_ms", "mean_ms", "stddev_ms"])
        for mode, s in summaries.items():
            writer.writerow([mode, s.get("n"), s.get("p50_ms"), s.get("p90_ms"),
                             s.get("p95_ms"), s.get("p99_ms"), s.get("mean_ms"), s.get("stddev_ms")])

    return summary_path


def load_summary(path: Path) -> dict:
    return json.loads(Path(path).read_text())
