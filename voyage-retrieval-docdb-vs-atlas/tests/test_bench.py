import json
import subprocess
import sys
from pathlib import Path

import pytest

from bench.config import Config, ConfigError, validate

HERE = Path(__file__).resolve().parent.parent


# ---------------------------------------------------------------------------
# Metrics
# ---------------------------------------------------------------------------


class TestMetrics:
    def test_precision_recall(self):
        from bench.metrics import precision_at_k, recall_at_k

        ranked = ["a", "b", "c", "d", "e"]
        rel = {"a": 3, "c": 1, "z": 2}
        assert precision_at_k(ranked, rel, 5) == 2 / 5
        assert recall_at_k(ranked, rel, 5) == 2 / 3
        assert precision_at_k(ranked, rel, 1) == 1.0
        assert recall_at_k(ranked, rel, 1) == 1 / 3

    def test_mrr(self):
        from bench.metrics import mrr_at_k

        assert mrr_at_k(["x", "a"], {"a": 2}, 2) == 0.5
        assert mrr_at_k(["a", "x"], {"a": 2}, 2) == 1.0
        assert mrr_at_k(["x", "y"], {"a": 2}, 2) == 0.0

    def test_ndcg_perfect(self):
        from bench.metrics import ndcg_at_k

        assert ndcg_at_k(["a", "b"], {"a": 3, "b": 1}, 2) == pytest.approx(1.0)

    def test_ndcg_ordering(self):
        from bench.metrics import ndcg_at_k

        perfect = ndcg_at_k(["a", "b"], {"a": 3, "b": 1}, 2)
        swapped = ndcg_at_k(["b", "a"], {"a": 3, "b": 1}, 2)
        assert swapped < perfect

    def test_hit_rate(self):
        from bench.metrics import hit_rate_at_k

        assert hit_rate_at_k(["x", "a"], {"a": 1}, 2) == 1.0
        assert hit_rate_at_k(["x", "y"], {"a": 1}, 2) == 0.0

    def test_rrf(self):
        from bench.metrics import rrf_fuse

        fused = rrf_fuse([["a", "b", "c"], ["b", "a"]], k=60)
        assert fused[0] in ("a", "b")
        # doc appearing high in both lists beats doc high in only one
        fused2 = rrf_fuse([["a", "x"], ["a", "y"]], k=60)
        assert fused2[0] == "a"
        assert set(fused2) == {"a", "x", "y"}


# ---------------------------------------------------------------------------
# Config validation
# ---------------------------------------------------------------------------


def base_config(**overrides) -> Config:
    c = Config()
    c.scenarios = [0, 1, 2]
    for k, v in overrides.items():
        setattr(c, k, v)
    return c


class TestConfigValidation:
    def test_valid_without_atlas(self):
        validate(base_config())  # must not raise: Atlas vars not needed

    def test_atlas_vars_not_required_when_scenario_3_off(self):
        c = base_config()
        c.atlas_uri = ""
        c.atlas_embedding_model = "not-a-model"
        validate(c)  # no raise

    def test_atlas_uri_required_when_scenario_3_on(self):
        c = base_config(scenarios=[3], atlas_uri="")
        with pytest.raises(ConfigError, match="ATLAS_URI"):
            validate(c)

    def test_docdb_dimension_limit(self):
        c = base_config(docdb_embedding_dimensions=2048)
        with pytest.raises(ConfigError, match="2000"):
            validate(c)

    def test_baseline_provider_prefix_required(self):
        c = base_config(docdb_baseline_embedding_model="intfloat/e5")
        with pytest.raises(ConfigError, match="provider prefix"):
            validate(c)

    def test_query_text_field(self):
        c = base_config(query_text_field="question")
        with pytest.raises(ConfigError, match="QUERY_TEXT_FIELD"):
            validate(c)

    def test_reranker_accepts_none(self):
        validate(base_config(docdb_reranker_model="none"))

    def test_unknown_reranker(self):
        c = base_config(docdb_reranker_model="rerank-99")
        with pytest.raises(ConfigError, match="reranker"):
            validate(c)

    def test_snapshot_redacts_uri(self):
        c = base_config(scenarios=[3], atlas_uri="mongodb+srv://user:pw@h")
        assert "pw" not in str(c.redacted_snapshot()["atlas_uri"])


# ---------------------------------------------------------------------------
# Data generation determinism + gold labels
# ---------------------------------------------------------------------------


class TestDataGeneration:
    def run(self, script: str) -> str:
        out = subprocess.run(
            [sys.executable, str(HERE / "data" / script)],
            capture_output=True,
            text=True,
            check=True,
        )
        return out.stdout

    def test_corpus_deterministic(self, tmp_path):
        # run twice, compare hashes
        hashes = []
        for _ in range(2):
            self.run("generate_corpus.py")
            h = [
                open(HERE / "data" / "generated" / n, "rb").read()
                for n in ("agronomy.jsonl", "products.jsonl", "articles.jsonl")
            ]
            hashes.append([x for x in h])
        assert hashes[0] == hashes[1]

    def test_gold_labels_resolve(self):
        ids = set()
        for name in ("agronomy", "products", "articles"):
            for line in open(HERE / "data" / "generated" / f"{name}.jsonl"):
                ids.add(json.loads(line)["_id"])
        for line in open(HERE / "data" / "eval_queries.jsonl"):
            q = json.loads(line)
            assert q["relevant_doc_ids"], q["case_id"]
            for g in q["relevant_doc_ids"]:
                assert g["doc_id"] in ids
                assert 0 <= g["relevance"] <= 3

    def test_query_fixture_shape(self):
        for line in open(HERE / "data" / "eval_queries.jsonl"):
            q = json.loads(line)
            for key in (
                "case_id",
                "intent",
                "language_script",
                "original_question",
                "english_rephrase",
                "is_follow_up",
                "relevant_doc_ids",
            ):
                assert key in q, key
