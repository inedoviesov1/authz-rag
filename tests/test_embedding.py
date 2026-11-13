"""Tests for the embedding pin and the real embedder.

Two groups. The config tests are pure and run anywhere. The model tests load
the pinned model from data/models/ and need the embedding stack, so they run
only in the container (`docker compose run --rm embed pytest
tests/test_embedding.py`) and skip on the host.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from authz_rag.retrieval.embedding import (
    Embedder,
    EmbeddingConfig,
    EmbeddingConfigError,
    SentenceTransformerEmbedder,
    Vectors,
    document_vector_key,
    model_dir,
    parse_embedding_config,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
SOURCES_PATH = REPO_ROOT / "data" / "sources.json"
MODELS_DIR = REPO_ROOT / "data" / "models"
SHA = "5c38ec7c405ec4b44b94cc5a9bb96e735b38267a"


def _raw(**overrides: Any) -> dict[str, Any]:
    raw: dict[str, Any] = {
        "id": "BAAI/bge-small-en-v1.5",
        "revision": SHA,
        "query_prefix": "q: ",
        "document_prefix": "",
        "normalize": True,
        "max_seq_length": 512,
        "device": "cpu",
        "dtype": "float32",
    }
    raw.update(overrides)
    return raw


def _pinned_config() -> EmbeddingConfig:
    sources = json.loads(SOURCES_PATH.read_text(encoding="utf-8"))
    return parse_embedding_config(sources["embedding_model"])


# --- config: pure, runs anywhere ------------------------------------------


def test_committed_pin_parses() -> None:
    config = _pinned_config()
    assert config.id == "BAAI/bge-small-en-v1.5"
    assert config.revision == SHA


@pytest.mark.parametrize(
    "revision", ["TODO", "", "main", "v1.5", SHA[:12], SHA.upper()]
)
def test_revision_must_be_a_full_commit_sha(revision: str) -> None:
    with pytest.raises(EmbeddingConfigError):
        parse_embedding_config(_raw(revision=revision))


def test_missing_key_is_an_error() -> None:
    raw = _raw()
    del raw["query_prefix"]
    with pytest.raises(EmbeddingConfigError, match="missing"):
        parse_embedding_config(raw)


def test_unknown_key_is_an_error() -> None:
    with pytest.raises(EmbeddingConfigError, match="unknown"):
        parse_embedding_config(_raw(batch_size=32))


@pytest.mark.parametrize(("device", "dtype"), [("mps", "float32"), ("cpu", "float16")])
def test_only_cpu_float32(device: str, dtype: str) -> None:
    with pytest.raises(EmbeddingConfigError, match="CPU float32"):
        parse_embedding_config(_raw(device=device, dtype=dtype))


def test_model_dir_carries_the_sha() -> None:
    config = parse_embedding_config(_raw())
    assert model_dir(Path("/m"), config) == Path(f"/m/BAAI__bge-small-en-v1.5@{SHA}")


def test_a_fake_satisfies_the_protocol() -> None:
    """The shape tests elsewhere will use: no model, no torch."""

    class FakeEmbedder:
        def embed_documents(self, texts: Sequence[str]) -> Vectors:
            return np.zeros((len(texts), 4), dtype=np.float32)

        def embed_queries(self, texts: Sequence[str]) -> Vectors:
            return np.ones((len(texts), 4), dtype=np.float32)

    # Assigning to an annotated variable is how a type checker verifies
    # structural conformance; at runtime this line just runs.
    embedder: Embedder = FakeEmbedder()
    assert embedder.embed_queries(["a", "b"]).shape == (2, 4)


# --- real model: container only -------------------------------------------


@pytest.fixture(scope="module")
def real_embedder() -> SentenceTransformerEmbedder:
    # importorskip returns the module if it imports, else skips every test that
    # uses this fixture. On the host, sentence_transformers is not installed.
    pytest.importorskip("sentence_transformers")
    config = _pinned_config()
    path = model_dir(MODELS_DIR, config)
    if not path.is_dir():
        pytest.skip(f"{path.name} not fetched; run `docker compose run --rm fetch`")
    return SentenceTransformerEmbedder(path, config)


def test_vectors_are_384d_unit_float32(
    real_embedder: SentenceTransformerEmbedder,
) -> None:
    vectors = real_embedder.embed_documents(["Asset ingestion", "Smart tags"])
    assert vectors.shape == (2, 384)
    assert vectors.dtype == np.float32
    np.testing.assert_allclose(np.linalg.norm(vectors, axis=1), 1.0, atol=1e-5)


def test_encoding_is_deterministic(real_embedder: SentenceTransformerEmbedder) -> None:
    text = ["How do I configure the DAM Update Asset workflow?"]
    a = real_embedder.embed_documents(text)
    b = real_embedder.embed_documents(text)
    assert np.array_equal(a, b)


def test_query_prefix_is_applied(real_embedder: SentenceTransformerEmbedder) -> None:
    """Same text as query and as document must differ: proves the prefix went in."""
    text = ["maximum upload size"]
    assert not np.array_equal(
        real_embedder.embed_queries(text), real_embedder.embed_documents(text)
    )


def test_retrieval_sanity(real_embedder: SentenceTransformerEmbedder) -> None:
    """The relevant passage outranks an unrelated one. A broken pooling or prefix
    setup tends to fail this; a working one passes it easily."""
    query = real_embedder.embed_queries(["How do I add metadata to an asset?"])
    docs = real_embedder.embed_documents(
        [
            "To edit asset metadata, select the asset and open its Properties page.",
            "The cafeteria menu changes every Tuesday.",
        ]
    )
    scores = docs @ query[0]
    assert scores[0] > scores[1]


def test_query_prefix_does_not_key_document_vectors() -> None:
    """Changing the query prefix must reuse the document index, not rebuild it."""
    base = document_vector_key(parse_embedding_config(_raw()))
    assert (
        document_vector_key(parse_embedding_config(_raw(query_prefix="other: ")))
        == base
    )
    assert (
        document_vector_key(parse_embedding_config(_raw(document_prefix="d: "))) != base
    )
    assert "query_prefix" not in base
