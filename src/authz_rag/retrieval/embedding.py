"""The embedding function: its pinned configuration, its interface, and the one
real implementation.

Everything that moves a vector is pinned in `data/sources.json` under
`embedding_model` and parsed here into `EmbeddingConfig` (decision log,
2026-11-09). The model *files* are fixed by `revision`, a Hugging Face commit
SHA; the settings our code applies on top — prefixes, normalization, device —
are fixed by the other fields.

Library code depends on `Embedder`, never on a concrete model. `Embedder` is a
`Protocol`: Python's structural interface. Unlike a Java interface, a class
satisfies it by having the right methods, with no `implements` clause, so a
test fake is just a small class with `embed_documents` and `embed_queries`.
`scripts/` constructs `SentenceTransformerEmbedder` and passes it in — the same
constructor injection the eval harness uses for its model client.

Pure and offline: nothing here touches the network. `SentenceTransformerEmbedder`
reads model files from a local directory and refuses to fall back to the Hub.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final, Protocol

import numpy as np
import numpy.typing as npt

if TYPE_CHECKING:
    # Imported for type hints only. At runtime the import happens inside
    # SentenceTransformerEmbedder.__init__, so the host — which cannot install
    # torch — can still import this module, and tests using a fake never load
    # torch at all.
    from sentence_transformers import SentenceTransformer

Vectors = npt.NDArray[np.float32]

_CONFIG_KEYS: Final[frozenset[str]] = frozenset(
    {
        "id",
        "revision",
        "query_prefix",
        "document_prefix",
        "normalize",
        "max_seq_length",
        "device",
        "dtype",
    }
)
_UNPINNED: Final[frozenset[str]] = frozenset({"", "TODO"})
_SHA_LENGTH: Final[int] = 40


class EmbeddingConfigError(ValueError):
    """`embedding_model` in data/sources.json is missing, malformed, or unpinned."""


@dataclass(frozen=True)
class EmbeddingConfig:
    """`embedding_model` from data/sources.json.

    Frozen because it is part of the stage-1 cache key (design §11.3): a config
    that could change after the key was computed would key the wrong vectors.
    """

    id: str
    revision: str
    query_prefix: str
    document_prefix: str
    normalize: bool
    max_seq_length: int
    device: str
    dtype: str


def parse_embedding_config(raw: Mapping[str, Any]) -> EmbeddingConfig:
    """Validate `sources["embedding_model"]` strictly.

    Unknown keys are errors, not ignored: a setting someone added to the pin but
    nothing reads would look pinned while changing nothing — or worse, be read
    by one code path and not the cache key.
    """
    keys = set(raw)
    if missing := _CONFIG_KEYS - keys:
        raise EmbeddingConfigError(f"embedding_model is missing {sorted(missing)}")
    if unknown := keys - _CONFIG_KEYS:
        raise EmbeddingConfigError(
            f"embedding_model has unknown keys {sorted(unknown)}"
        )

    revision = raw["revision"]
    if revision in _UNPINNED:
        raise EmbeddingConfigError("embedding_model.revision is not pinned")
    if not (
        isinstance(revision, str)
        and len(revision) == _SHA_LENGTH
        and all(c in "0123456789abcdef" for c in revision)
    ):
        # A branch or tag name would pass a weaker check and silently track
        # whatever it points at today (decision log, 2026-11-09).
        raise EmbeddingConfigError(
            f"embedding_model.revision must be a 40-hex commit SHA, got {revision!r}"
        )
    if raw["device"] != "cpu" or raw["dtype"] != "float32":
        raise EmbeddingConfigError(
            "reported runs are CPU float32 only (decision log, 2026-11-09); "
            f"got device={raw['device']!r} dtype={raw['dtype']!r}"
        )

    return EmbeddingConfig(
        id=str(raw["id"]),
        revision=revision,
        query_prefix=str(raw["query_prefix"]),
        document_prefix=str(raw["document_prefix"]),
        normalize=bool(raw["normalize"]),
        max_seq_length=int(raw["max_seq_length"]),
        device=str(raw["device"]),
        dtype=str(raw["dtype"]),
    )


def document_vector_key(config: EmbeddingConfig) -> dict[str, Any]:
    """The config fields that determine *document* vectors.

    Everything except `query_prefix`, which only moves query vectors. The index
    snapshot id hashes this, so changing the query prefix reuses the document
    index; `query_prefix` belongs in the stage-1 retrieval cache key instead.
    """
    key = asdict(config)
    del key["query_prefix"]
    return key


def model_dir(models_root: Path, config: EmbeddingConfig) -> Path:
    """Where the pinned model lives: `<models_root>/<org>__<name>@<sha>`.

    The SHA is in the directory name so two revisions can never share a
    directory, and a stale download is never mistaken for the pinned one. `/` in
    the Hub id becomes `__` because it is a path separator.
    """
    return models_root / f"{config.id.replace('/', '__')}@{config.revision}"


class Embedder(Protocol):
    """Turns text into vectors. Rows of the result align with the input order.

    Documents and queries are separate methods because asymmetric models embed
    them differently (bge prefixes queries only), and a single `embed(texts)`
    would leave the caller to remember which prefix applies.
    """

    def embed_documents(self, texts: Sequence[str]) -> Vectors: ...

    def embed_queries(self, texts: Sequence[str]) -> Vectors: ...


class SentenceTransformerEmbedder:
    """`Embedder` backed by a sentence-transformers model on local disk.

    Construct it in `scripts/` and inject it; library code should only ever see
    the `Embedder` type. Runs in the container only (decision log, 2026-11-09).
    """

    def __init__(self, path: Path, config: EmbeddingConfig) -> None:
        # Deferred import; see the TYPE_CHECKING note at the top of the module.
        from sentence_transformers import SentenceTransformer

        if not path.is_dir():
            raise FileNotFoundError(
                f"{path} not found. Run `docker compose run --rm fetch` first."
            )
        self._config = config
        # local_files_only: never consult the Hub, even to check for updates.
        # trust_remote_code=False: never execute Python shipped with a model.
        self._model: SentenceTransformer = SentenceTransformer(
            str(path),
            device=config.device,
            local_files_only=True,
            trust_remote_code=False,
        )
        # The model repo sets max_seq_length too. If the two disagree, either
        # the pin or the download is wrong, and guessing which would hide it.
        if self._model.max_seq_length != config.max_seq_length:
            raise EmbeddingConfigError(
                f"model at {path} has max_seq_length={self._model.max_seq_length}, "
                f"pin says {config.max_seq_length}"
            )

    def embed_documents(self, texts: Sequence[str]) -> Vectors:
        return self._encode(texts, self._config.document_prefix)

    def embed_queries(self, texts: Sequence[str]) -> Vectors:
        return self._encode(texts, self._config.query_prefix)

    def _encode(self, texts: Sequence[str], prefix: str) -> Vectors:
        # The prefix is added here and nowhere else, so it is applied exactly
        # once. Callers pass raw text.
        vectors = self._model.encode(
            [prefix + t for t in texts],
            normalize_embeddings=self._config.normalize,
            convert_to_numpy=True,
            show_progress_bar=False,
        )
        return np.asarray(vectors, dtype=np.float32)
