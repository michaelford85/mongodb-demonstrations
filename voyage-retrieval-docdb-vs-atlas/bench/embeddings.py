"""Embedding providers with a single interface + disk cache.

Providers:
  voyage:<model>    Voyage AI API (voyageai client), input_type respected
  hf:<model>        local sentence-transformers (baseline, e.g. E5)
  openai:<model>    OpenAI text-embedding models

Embeddings are cached in .cache/ keyed by (model, kind, sha1(text)) so reruns
do not re-bill the API.
"""

from __future__ import annotations

import hashlib
import json
import os
import time
from pathlib import Path
from typing import Protocol

ROOT = Path(__file__).resolve().parent.parent
CACHE_DIR = ROOT / ".cache" / "embeddings"

E5_QUERY_PREFIX = "query: "
E5_DOC_PREFIX = "passage: "


def _cache_key(model: str, kind: str, text: str) -> str:
    h = hashlib.sha1(f"{model}|{kind}|{text}".encode()).hexdigest()
    return f"{h}.json"


class EmbeddingProvider(Protocol):
    name: str
    dimensions: int

    def embed(self, texts: list[str], input_type: str) -> list[list[float]]: ...


class _Cached:
    """Mixin: file-backed cache around a batch embedder."""

    model_name: str
    dimensions: int
    cache_enabled: bool = True

    def _embed_cached(self, texts: list[str], input_type: str, batch_fn) -> list[list[float]]:
        vectors: list[list[float] | None] = [None] * len(texts)
        missing: list[int] = []
        if self.cache_enabled:
            CACHE_DIR.mkdir(parents=True, exist_ok=True)
            for i, t in enumerate(texts):
                p = CACHE_DIR / _cache_key(self.model_name, input_type, t)
                if p.exists():
                    vectors[i] = json.loads(p.read_text())
                else:
                    missing.append(i)
        else:
            missing = list(range(len(texts)))
        if missing:
            fresh = batch_fn([texts[i] for i in missing], input_type)
            for i, v in zip(missing, fresh):
                vectors[i] = v
                if self.cache_enabled:
                    (CACHE_DIR / _cache_key(self.model_name, input_type, texts[i])).write_text(
                        json.dumps(v)
                    )
        return [v for v in vectors if v is not None]  # all filled


class VoyageEmbedder(_Cached):
    """Voyage AI embeddings. input_type: 'query' or 'document'."""

    def __init__(
        self,
        model: str = "voyage-4",
        dimensions: int = 1024,
        api_key: str | None = None,
        cache: bool = True,
    ):
        from voyageai import Client  # lazy import

        self.model_name = f"voyage:{model}@{dimensions}"
        self.model = model
        self.dimensions = dimensions
        self.cache_enabled = cache
        self._client = Client(api_key=api_key or os.environ.get("VOYAGE_API_KEY"))

    def embed(self, texts: list[str], input_type: str = "document") -> list[list[float]]:
        assert input_type in ("query", "document")

        def fn(batch: list[str], it: str) -> list[list[float]]:
            return self._with_retries(batch, it)

        return self._embed_cached(texts, input_type, fn)

    def _with_retries(
        self, batch: list[str], input_type: str, max_retries: int = 5
    ) -> list[list[float]]:
        delay = 2.0
        for attempt in range(max_retries):
            try:
                out = self._client.embed(
                    batch, model=self.model, input_type=input_type, output_dimension=self.dimensions
                )
                return [list(v) for v in out.embeddings]
            except Exception:
                if attempt == max_retries - 1:
                    raise
                time.sleep(delay)
                delay *= 2
        raise RuntimeError("unreachable")


class HuggingFaceEmbedder(_Cached):
    """Local sentence-transformers baseline (e.g. multilingual-e5-large-instruct).
    Runs on CPU by default — embedding latency is NOT comparable to API models;
    see README. Applies the E5 query/document prefixes."""

    def __init__(
        self,
        model: str = "intfloat/multilingual-e5-large-instruct",
        dimensions: int = 1024,
        cache: bool = True,
    ):
        self.model_name = f"hf:{model}"
        self.model = model
        self.dimensions = dimensions
        self.cache_enabled = cache
        self._model = None

    def _load(self):
        if self._model is None:
            try:
                from sentence_transformers import SentenceTransformer  # lazy
            except ModuleNotFoundError as e:
                raise RuntimeError(
                    "The hf: baseline provider needs the optional extra that "
                    "provides sentence-transformers. Install it with:\n"
                    "  pip install torch --index-url https://download.pytorch.org/whl/cpu\n"
                    "  pip install -r requirements-baseline.txt\n"
                    "(CPU-only torch first; the default CUDA build is ~7 GB. "
                    "Alternatively set DOCDB_BASELINE_EMBEDDING_MODEL="
                    "openai:text-embedding-3-small to skip the local model.)"
                ) from e
            # fp16 weights are slow on CPU; force fp32 when the kwarg is supported
            try:
                self._model = SentenceTransformer(
                    self.model, model_kwargs={"dtype": "float32"})
            except TypeError:
                self._model = SentenceTransformer(self.model)
        return self._model

    def embed(self, texts: list[str], input_type: str = "document") -> list[list[float]]:
        prefix = E5_QUERY_PREFIX if input_type == "query" else E5_DOC_PREFIX

        def fn(batch: list[str], _it: str) -> list[list[float]]:
            m = self._load()
            return [
                list(map(float, v))
                for v in m.encode([prefix + t for t in batch], normalize_embeddings=True)
            ]

        return self._embed_cached(texts, input_type, fn)


class OpenAIEmbedder(_Cached):
    def __init__(
        self, model: str = "text-embedding-3-small", dimensions: int = 1536, cache: bool = True
    ):
        self.model_name = f"openai:{model}"
        self.model = model
        self.dimensions = dimensions
        self.cache_enabled = cache

    def embed(self, texts: list[str], input_type: str = "document") -> list[list[float]]:
        from openai import OpenAI  # lazy import

        client = OpenAI()

        def fn(batch: list[str], _it: str) -> list[list[float]]:
            resp = client.embeddings.create(
                model=self.model, input=batch, dimensions=self.dimensions
            )
            return [d.embedding for d in resp.data]

        return self._embed_cached(texts, input_type, fn)


def make_embedder(provider_spec: str, dimensions: int, cache: bool = True) -> EmbeddingProvider:
    """Factory from a 'provider:model' spec."""
    provider, _, model = provider_spec.partition(":")
    if provider == "voyage":
        return VoyageEmbedder(model=model, dimensions=dimensions, cache=cache)
    if provider == "hf":
        return HuggingFaceEmbedder(model=model, dimensions=dimensions, cache=cache)
    if provider == "openai":
        return OpenAIEmbedder(model=model, dimensions=dimensions, cache=cache)
    raise ValueError(f"Unknown embedding provider spec: {provider_spec!r}")


class VoyageReranker:
    """Client-side Voyage rerank API (Scenarios 1-2 on DocumentDB)."""

    def __init__(self, model: str = "rerank-2.5", api_key: str | None = None):
        from voyageai import Client  # lazy import

        self.model = model
        self._client = Client(api_key=api_key or os.environ.get("VOYAGE_API_KEY"))

    def rerank(self, query: str, documents: list[str], top_k: int) -> list[dict]:
        """Returns [{'index': int, 'relevance_score': float}] sorted desc."""
        res = self._client.rerank(query=query, documents=documents, model=self.model, top_k=top_k)
        return [{"index": r.index, "relevance_score": r.relevance_score} for r in res.results]
