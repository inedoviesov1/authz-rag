"""Tests for the numpy index snapshot and exact search. No model needed."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from authz_rag.retrieval.index import (
    CHUNKS_FILE,
    MANIFEST_FILE,
    VECTORS_FILE,
    IndexSnapshot,
    SnapshotError,
    load_snapshot,
    search,
    sha256_file,
)


def _unit(*rows: list[float]) -> np.ndarray:
    v = np.array(rows, dtype=np.float32)
    return v / np.linalg.norm(v, axis=1, keepdims=True)


def _records(*ids: str) -> list[dict[str, Any]]:
    return [{"chunk_id": i, "content_sha": f"sha-{i}", "path": f"{i}.md"} for i in ids]


def _snapshot(vectors: np.ndarray, ids: tuple[str, ...]) -> IndexSnapshot:
    return IndexSnapshot.from_parts(vectors, _records(*ids), {"dim": vectors.shape[1]})


def test_search_orders_by_score() -> None:
    index = _snapshot(_unit([1, 0], [0.6, 0.8], [0, 1]), ("a", "b", "c"))
    hits = search(index, _unit([1, 0])[0], k=3)
    assert [h.chunk_id for h in hits] == ["a", "b", "c"]
    assert [h.rank for h in hits] == [1, 2, 3]
    assert hits[0].score == pytest.approx(1.0)


def test_ties_break_by_chunk_id_not_row_order() -> None:
    """The ranking must not depend on the order rows were written in."""
    same = [1.0, 0.0]
    forward = _snapshot(_unit(same, same, same), ("c", "a", "b"))
    hits = search(forward, _unit(same)[0], k=2)
    assert [h.chunk_id for h in hits] == ["a", "b"]


def test_k_larger_than_index_returns_everything() -> None:
    index = _snapshot(_unit([1, 0], [0, 1]), ("a", "b"))
    assert len(search(index, _unit([1, 0])[0], k=10)) == 2


def test_wrong_query_shape_is_rejected() -> None:
    index = _snapshot(_unit([1, 0]), ("a",))
    with pytest.raises(ValueError):
        search(index, np.ones(3, dtype=np.float32), k=1)


@pytest.mark.parametrize(
    ("vectors", "ids", "message"),
    [
        (np.ones((2, 2), dtype=np.float64), ("a", "b"), "float32"),
        (_unit([1, 0]), ("a", "b"), "records"),
        (np.ones((1, 2), dtype=np.float32), ("a",), "normalized"),
        (_unit([1, 0], [0, 1]), ("a", "a"), "duplicate"),
    ],
)
def test_malformed_snapshots_are_rejected(
    vectors: np.ndarray, ids: tuple[str, ...], message: str
) -> None:
    with pytest.raises(SnapshotError, match=message):
        _snapshot(vectors, ids)


def test_vectors_are_read_only() -> None:
    index = _snapshot(_unit([1, 0]), ("a",))
    with pytest.raises(ValueError):
        index.vectors[0, 0] = 0.0


def _write(directory: Path, vectors: np.ndarray, ids: tuple[str, ...]) -> None:
    directory.mkdir()
    np.save(directory / VECTORS_FILE, vectors, allow_pickle=False)
    (directory / CHUNKS_FILE).write_text(
        "".join(json.dumps(r) + "\n" for r in _records(*ids)), encoding="utf-8"
    )
    manifest = {
        "dim": vectors.shape[1],
        "vectors_sha256": sha256_file(directory / VECTORS_FILE),
    }
    (directory / MANIFEST_FILE).write_text(json.dumps(manifest), encoding="utf-8")


def test_round_trip(tmp_path: Path) -> None:
    _write(tmp_path / "s", _unit([1, 0], [0, 1]), ("a", "b"))
    index = load_snapshot(tmp_path / "s")
    assert list(index.chunk_ids) == ["a", "b"]


def test_tampered_vectors_fail_the_hash_check(tmp_path: Path) -> None:
    _write(tmp_path / "s", _unit([1, 0], [0, 1]), ("a", "b"))
    np.save(tmp_path / "s" / VECTORS_FILE, _unit([0, 1], [1, 0]), allow_pickle=False)
    with pytest.raises(SnapshotError, match="hash"):
        load_snapshot(tmp_path / "s")
