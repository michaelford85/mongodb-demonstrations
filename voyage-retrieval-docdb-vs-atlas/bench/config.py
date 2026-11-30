"""Configuration loading and validation.

Values come from the environment (typically a .env file loaded by
python-dotenv). Secrets are never included in the redacted snapshot.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent

DOCDB_MAX_DIMENSIONS = 2000  # DocumentDB vector index limit (verified, see README)
VOYAGE_SUPPORTED_DIMS = {256, 512, 1024, 2048}
AUTOEMBED_MODELS = {"voyage-4-lite", "voyage-4", "voyage-4-large", "voyage-code-4"}
RERANK_MODELS = {
    "rerank-3",
    "rerank-3-lite",
    "rerank-2.5",
    "rerank-2.5-lite",
    "rerank-2",
    "rerank-2-lite",
}
BASELINE_PROVIDERS = ("hf:", "openai:")


class ConfigError(ValueError):
    pass


def _bool(v: str) -> bool:
    return v.strip().lower() in ("1", "true", "yes", "on")


def _int(v: str, name: str) -> int:
    try:
        return int(v)
    except (TypeError, ValueError) as e:
        raise ConfigError(f"{name} must be an integer, got {v!r}") from e


@dataclass
class Config:
    scenarios: list[int] = field(default_factory=list)

    # Models
    docdb_baseline_embedding_model: str = "hf:intfloat/multilingual-e5-large-instruct"
    docdb_embedding_model: str = "voyage-4"
    docdb_reranker_model: str = "rerank-2.5"
    atlas_embedding_model: str = "voyage-4"
    atlas_reranker_model: str = "rerank-2.5"

    # Dimensions
    docdb_embedding_dimensions: int = 1024
    atlas_embedding_dimensions: int = 1024
    atlas_embedding_quantization: str = "scalar"

    # Retrieval knobs
    top_k: int = 5
    num_candidates: int = 100
    rerank_candidates: int = 25
    hnsw_m: int = 16
    hnsw_ef_construction: int = 64
    ef_search: int = 40
    use_metadata_filters: bool = True
    hybrid_enabled: bool = False
    rrf_k: int = 60
    query_text_field: str = "english_rephrase"

    # Data source
    data_source: str = "synthetic"
    local_export_dir: str = "local_export"
    local_field_map: str = "local_export/field_map.json"
    local_eval_queries: str = ""

    # AWS / DocumentDB
    aws_region: str = "us-east-1"
    docdb_engine_version: str = "8.0"
    docdb_instance_class: str = "db.r6g.large"
    docdb_instance_count: int = 1
    docdb_secondary_regions: str = ""
    runner_instance_type: str = "t3.small"
    name_prefix: str = "voyage-retrieval-demo"
    owner_tag: str = "your-team"

    # Atlas
    atlas_uri: str = ""
    atlas_database: str = "voyage_retrieval_demo"

    # Load test
    load_concurrency: int = 6
    load_target_qps: int = 4
    load_duration_seconds: int = 60
    warmup_queries: int = 10
    run_repetitions: int = 3

    @property
    def needs_atlas(self) -> bool:
        return 3 in self.scenarios

    @property
    def needs_docdb(self) -> bool:
        return bool(set(self.scenarios) & {0, 1, 2})

    @property
    def baseline_provider(self) -> str:
        return self.docdb_baseline_embedding_model.split(":", 1)[0]

    @property
    def baseline_model_name(self) -> str:
        return self.docdb_baseline_embedding_model.split(":", 1)[1]

    def redacted_snapshot(self) -> dict[str, Any]:
        """Config snapshot safe to store with results (no secrets)."""
        snap = {}
        for f in fields(self):
            v = getattr(self, f.name)
            if f.name in ("atlas_uri",):
                v = "<redacted>" if v else ""
            snap[f.name] = v
        return snap


def load_config(env_file: str | os.PathLike | None = None) -> Config:
    """Load and validate configuration. Raises ConfigError with a clear
    message on any problem. Atlas variables are only required when Scenario 3
    is selected."""
    load_dotenv(env_file or ROOT / ".env")
    c = Config()

    raw_scenarios = os.environ.get("SCENARIOS", "0,1,2")
    try:
        c.scenarios = sorted({int(x) for x in raw_scenarios.split(",") if x.strip()})
    except ValueError as e:
        raise ConfigError(f"SCENARIOS must be like '0,1,2', got {raw_scenarios!r}") from e
    bad = set(c.scenarios) - {0, 1, 2, 3}
    if bad:
        raise ConfigError(f"Unknown scenario(s): {sorted(bad)}. Valid: 0,1,2,3")

    c.docdb_baseline_embedding_model = os.environ.get(
        "DOCDB_BASELINE_EMBEDDING_MODEL", c.docdb_baseline_embedding_model
    )
    c.docdb_embedding_model = os.environ.get("DOCDB_EMBEDDING_MODEL", c.docdb_embedding_model)
    c.docdb_reranker_model = os.environ.get("DOCDB_RERANKER_MODEL", c.docdb_reranker_model)
    c.atlas_embedding_model = os.environ.get("ATLAS_EMBEDDING_MODEL", c.atlas_embedding_model)
    c.atlas_reranker_model = os.environ.get("ATLAS_RERANKER_MODEL", c.atlas_reranker_model)

    c.docdb_embedding_dimensions = _int(
        os.environ.get("DOCDB_EMBEDDING_DIMENSIONS", "1024"), "DOCDB_EMBEDDING_DIMENSIONS"
    )
    c.atlas_embedding_dimensions = _int(
        os.environ.get("ATLAS_EMBEDDING_DIMENSIONS", "1024"), "ATLAS_EMBEDDING_DIMENSIONS"
    )
    c.atlas_embedding_quantization = os.environ.get(
        "ATLAS_EMBEDDING_QUANTIZATION", c.atlas_embedding_quantization
    )

    c.top_k = _int(os.environ.get("TOP_K", "5"), "TOP_K")
    c.num_candidates = _int(os.environ.get("NUM_CANDIDATES", "100"), "NUM_CANDIDATES")
    c.rerank_candidates = _int(os.environ.get("RERANK_CANDIDATES", "25"), "RERANK_CANDIDATES")
    c.hnsw_m = _int(os.environ.get("HNSW_M", "16"), "HNSW_M")
    c.hnsw_ef_construction = _int(
        os.environ.get("HNSW_EF_CONSTRUCTION", "64"), "HNSW_EF_CONSTRUCTION"
    )
    c.ef_search = _int(os.environ.get("EF_SEARCH", "40"), "EF_SEARCH")
    c.use_metadata_filters = _bool(os.environ.get("USE_METADATA_FILTERS", "true"))
    c.hybrid_enabled = _bool(os.environ.get("HYBRID_ENABLED", "false"))
    c.rrf_k = _int(os.environ.get("RRF_K", "60"), "RRF_K")
    c.query_text_field = os.environ.get("QUERY_TEXT_FIELD", c.query_text_field)

    c.data_source = os.environ.get("DATA_SOURCE", c.data_source)
    c.local_export_dir = os.environ.get("LOCAL_EXPORT_DIR", c.local_export_dir)
    c.local_field_map = os.environ.get("LOCAL_FIELD_MAP", c.local_field_map)
    c.local_eval_queries = os.environ.get("LOCAL_EVAL_QUERIES", c.local_eval_queries)

    c.aws_region = os.environ.get("AWS_REGION", c.aws_region)
    c.docdb_engine_version = os.environ.get("DOCDB_ENGINE_VERSION", c.docdb_engine_version)
    c.docdb_instance_class = os.environ.get("DOCDB_INSTANCE_CLASS", c.docdb_instance_class)
    c.docdb_instance_count = _int(
        os.environ.get("DOCDB_INSTANCE_COUNT", "1"), "DOCDB_INSTANCE_COUNT"
    )
    c.docdb_secondary_regions = os.environ.get("DOCDB_SECONDARY_REGIONS", "")
    c.runner_instance_type = os.environ.get("RUNNER_INSTANCE_TYPE", c.runner_instance_type)
    c.name_prefix = os.environ.get("NAME_PREFIX", c.name_prefix)
    c.owner_tag = os.environ.get("OWNER_TAG", c.owner_tag)

    c.atlas_uri = os.environ.get("ATLAS_URI", os.environ.get("MONGODB_URI", ""))
    c.atlas_database = os.environ.get("ATLAS_DATABASE", c.atlas_database)

    c.load_concurrency = _int(os.environ.get("LOAD_CONCURRENCY", "6"), "LOAD_CONCURRENCY")
    c.load_target_qps = _int(os.environ.get("LOAD_TARGET_QPS", "4"), "LOAD_TARGET_QPS")
    c.load_duration_seconds = _int(
        os.environ.get("LOAD_DURATION_SECONDS", "60"), "LOAD_DURATION_SECONDS"
    )
    c.warmup_queries = _int(os.environ.get("WARMUP_QUERIES", "10"), "WARMUP_QUERIES")
    c.run_repetitions = _int(os.environ.get("RUN_REPETITIONS", "3"), "RUN_REPETITIONS")

    validate(c)
    return c


def validate(c: Config) -> None:
    """Cross-field validation with actionable messages."""
    # Baseline model provider prefix
    if not c.docdb_baseline_embedding_model.lower().startswith(BASELINE_PROVIDERS):
        raise ConfigError(
            "DOCDB_BASELINE_EMBEDDING_MODEL needs a provider prefix, one of "
            f"{', '.join(BASELINE_PROVIDERS)} "
            f"(got {c.docdb_baseline_embedding_model!r})"
        )

    # DocumentDB dimension limit
    if c.docdb_embedding_dimensions > DOCDB_MAX_DIMENSIONS:
        raise ConfigError(
            f"DOCDB_EMBEDDING_DIMENSIONS={c.docdb_embedding_dimensions} exceeds the "
            f"DocumentDB vector index limit of {DOCDB_MAX_DIMENSIONS}. "
            "Set DOCDB_EMBEDDING_DIMENSIONS<=2000 (e.g. 1024) — do not use "
            "voyage-4 at 2048 dims against DocumentDB."
        )
    if c.docdb_embedding_dimensions not in VOYAGE_SUPPORTED_DIMS:
        raise ConfigError(
            f"DOCDB_EMBEDDING_DIMENSIONS={c.docdb_embedding_dimensions} is not a "
            f"supported voyage-4 output dimension {sorted(VOYAGE_SUPPORTED_DIMS)}"
        )

    if c.docdb_reranker_model.lower() != "none" and c.docdb_reranker_model not in RERANK_MODELS:
        raise ConfigError(
            f"DOCDB_RERANKER_MODEL={c.docdb_reranker_model!r} is not a known Voyage "
            f"reranker. Use one of {sorted(RERANK_MODELS)} or 'none'."
        )

    if c.query_text_field not in ("english_rephrase", "original_question"):
        raise ConfigError("QUERY_TEXT_FIELD must be 'english_rephrase' or 'original_question'")

    if c.atlas_embedding_quantization not in ("float", "scalar", "binary", "binaryNoRescore"):
        raise ConfigError(
            f"ATLAS_EMBEDDING_QUANTIZATION={c.atlas_embedding_quantization!r} invalid; "
            "use float | scalar | binary | binaryNoRescore"
        )

    if c.data_source not in ("synthetic", "local_export"):
        raise ConfigError(
            f"DATA_SOURCE must be 'synthetic' or 'local_export', got {c.data_source!r}"
        )

    # Atlas: only validated when Scenario 3 is selected
    if c.needs_atlas:
        if c.atlas_embedding_model not in AUTOEMBED_MODELS:
            raise ConfigError(
                f"ATLAS_EMBEDDING_MODEL={c.atlas_embedding_model!r} is not supported by "
                f"Atlas Automated Embedding. Supported: {sorted(AUTOEMBED_MODELS)}"
            )
        if c.atlas_embedding_dimensions not in VOYAGE_SUPPORTED_DIMS:
            raise ConfigError(
                f"ATLAS_EMBEDDING_DIMENSIONS={c.atlas_embedding_dimensions} is not a "
                f"supported voyage-4 output dimension {sorted(VOYAGE_SUPPORTED_DIMS)}"
            )
        if c.atlas_reranker_model.lower() != "none" and c.atlas_reranker_model not in RERANK_MODELS:
            raise ConfigError(
                f"ATLAS_RERANKER_MODEL={c.atlas_reranker_model!r} is not a known Voyage "
                f"reranker. Use one of {sorted(RERANK_MODELS)} or 'none'."
            )
        if not c.atlas_uri:
            raise ConfigError(
                "Scenario 3 selected but ATLAS_URI is not set. Set it to the SRV "
                "connection string from ../atlas-cluster-provisioning Terraform output."
            )
        if not c.atlas_uri.startswith("mongodb"):
            raise ConfigError("ATLAS_URI must start with mongodb+srv:// or mongodb://")

    if c.rerank_candidates < c.top_k:
        raise ConfigError("RERANK_CANDIDATES must be >= TOP_K")


if __name__ == "__main__":
    try:
        cfg = load_config()
        print("config OK:", cfg.scenarios)
    except ConfigError as e:
        print(f"CONFIG ERROR: {e}")
        raise SystemExit(1)
