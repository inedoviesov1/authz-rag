"""The vector index: an immutable numpy snapshot and exact search over it.

A snapshot is a directory holding three files written together:

- `vectors.npy` — float32 `[n_chunks, dim]`, row i is chunk i
- `chunks.jsonl` — one line per row: `chunk_id`, `content_sha`, `path`
- `manifest.json` — what produced it: embedding pin, chunks file hash, batch
  size, and the sha256 of `vectors.npy`

The builder (`scripts/build_index.py`) writes all three into a `.partial`
directory and renames it into place, so a snapshot is either whole or absent.
`load_snapshot` re-checks everything on the way in. A vector file paired with
the wrong metadata would produce plausible, wrong results, and nothing
downstream could tell.

Search is exact: every row is scored (decision log, 2026-11-11). This is also
the oracle M2 measures approximate backends against, so its ordering must be
total. Ties are broken by `chunk_id`, which makes a ranking a pure function of
the inputs, with no dependence on the order of rows in the file.

Rows are keyed by `chunk_id`, never by `embed_sha`: the same section appears
verbatim in both product versions, with different tenants (see `Chunk`).

Pure and offline: `load_snapshot` reads local files.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final

import numpy as np
import numpy.typing as npt

from authz_rag.retrieval.embedding import Vectors

VECTORS_FILE: Final = "vectors.npy"
CHUNKS_FILE: Final = "chunks.jsonl"
MANIFEST_FILE: Final = "manifest.json"
_NORM_TOLERANCE: Final = 1e-3


class SnapshotError(ValueError):
    """A snapshot is malformed, or its parts do not belong together."""


@dataclass(frozen=True)
class Hit:
    rank: int
    chunk_id: str
    content_sha: str
    path: str
    score: float


@dataclass(frozen=True, eq=False)
class IndexSnapshot:
    """A loaded, validated snapshot.

    `eq=False`: the generated `__eq__` would compare numpy arrays with `==`,
    which returns an array, not a bool, and raises inside an `if`. Identity
    equality is the honest default for a large immutable blob.
    """

    vectors: Vectors
    chunk_ids: npt.NDArray[np.str_]
    content_shas: tuple[str, ...]
    paths: tuple[str, ...]
    manifest: dict[str, Any]

    @classmethod
    def from_parts(
        cls,
        vectors: npt.NDArray[Any],
        records: list[dict[str, Any]],
        manifest: dict[str, Any],
    ) -> IndexSnapshot:
        """Validate and assemble. `classmethod` is Python's static factory:
        it receives the class as `cls`, like a `static IndexSnapshot of(...)`."""
        if vectors.dtype != np.float32 or vectors.ndim != 2:
            raise SnapshotError(
                f"vectors must be 2-D float32, got {vectors.dtype} {vectors.shape}"
            )
        if vectors.shape[0] != len(records):
            raise SnapshotError(
                f"{vectors.shape[0]} vectors but {len(records)} chunk records"
            )
        if vectors.shape[1] != manifest.get("dim"):
            raise SnapshotError(
                f"vector dim {vectors.shape[1]} != manifest dim {manifest.get('dim')}"
            )
        if not np.isfinite(vectors).all():
            raise SnapshotError("vectors contain NaN or inf")
        norms = np.linalg.norm(vectors, axis=1)
        if not np.allclose(norms, 1.0, atol=_NORM_TOLERANCE):
            raise SnapshotError(
                "vectors are not L2-normalized; dot product would not be cosine"
            )
        ids = [r["chunk_id"] for r in records]
        if len(set(ids)) != len(ids):
            raise SnapshotError("duplicate chunk_id in snapshot")

        vectors.setflags(write=False)  # immutable in fact, not just by convention
        return cls(
            vectors=vectors,
            chunk_ids=np.array(ids),
            content_shas=tuple(r["content_sha"] for r in records),
            paths=tuple(r["path"] for r in records),
            manifest=manifest,
        )


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    # A `with` block is try-with-resources: the file is closed when the block
    # exits, normally or by exception.
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def load_snapshot(directory: Path) -> IndexSnapshot:
    manifest = json.loads((directory / MANIFEST_FILE).read_text(encoding="utf-8"))
    vectors_path = directory / VECTORS_FILE
    if sha256_file(vectors_path) != manifest.get("vectors_sha256"):
        raise SnapshotError(f"{vectors_path} does not match its manifest hash")
    # allow_pickle=False: a .npy can embed pickled Python objects, and loading
    # one executes code. Plain numeric arrays never need it.
    vectors = np.load(vectors_path, allow_pickle=False)
    records = [
        json.loads(line)
        for line in (directory / CHUNKS_FILE).read_text(encoding="utf-8").splitlines()
    ]
    return IndexSnapshot.from_parts(vectors, records, manifest)


CURRENT_FILE: Final = "CURRENT"


def load_current(index_root: Path) -> IndexSnapshot:
    """The snapshot `<index_root>/CURRENT` names, as the builder last set it."""
    snapshot_id = (index_root / CURRENT_FILE).read_text(encoding="utf-8").strip()
    return load_snapshot(index_root / snapshot_id)


def search(
    index: IndexSnapshot,
    query: Vectors,
    k: int,
    allowed: npt.NDArray[np.bool_] | None = None,
) -> list[Hit]:
    """Exact top-k by cosine (dot product of unit vectors).

    With `allowed` — one bool per row — only those rows are ranked: this is
    the M1 pre-filter (decision log, 2026-11-24). Without it, every row is,
    as in M0's naive retrieval.

    The allowed rows are *selected* before scoring, not scored and then
    pushed down with -inf. With fewer allowed rows than `k`, a -inf row would
    still fill a slot, and that slot would be a denied chunk.
    """
    if query.shape != (index.vectors.shape[1],):
        raise ValueError(
            f"query must have shape ({index.vectors.shape[1]},), got {query.shape}"
        )
    if k < 0:
        raise ValueError("k must be non-negative")
    if allowed is None:
        rows = np.arange(index.vectors.shape[0])
    else:
        if allowed.dtype != np.bool_ or allowed.shape != (index.vectors.shape[0],):
            raise ValueError(
                f"allowed must be bool of shape ({index.vectors.shape[0]},), "
                f"got {allowed.dtype} {allowed.shape}"
            )
        # The positions where the mask is True: the candidate set, as row numbers.
        rows = np.flatnonzero(allowed)

    # Indexing with an array of row numbers ("fancy indexing") returns a copy of
    # just those rows — at 3k x 384 floats, a few MB at most.
    scores = index.vectors[rows] @ query
    # np.lexsort sorts by its LAST key first: score descending (hence the
    # minus), then chunk_id ascending for ties. A full sort rather than
    # argpartition: at 3k rows it costs nothing and keeps tie handling exact
    # at the k boundary.
    order = np.lexsort((index.chunk_ids[rows], -scores))[:k]
    return [
        Hit(
            rank=rank,
            chunk_id=str(index.chunk_ids[rows[i]]),
            content_sha=index.content_shas[rows[i]],
            path=index.paths[rows[i]],
            score=float(scores[i]),
        )
        for rank, i in enumerate(order, start=1)
    ]
