"""Retrieval metrics (docs/design.md §9.2). Pure functions over hit lists."""

from __future__ import annotations

from collections.abc import Iterable, Sequence

from authz_rag.retrieval.index import Hit


def recall_at_k(
    hits: Sequence[Hit], accessible: frozenset[str], k: int
) -> float | None:
    """Fraction of the accessible expected documents with a chunk in the top k.

    `accessible` holds `content_sha`s: `expected_sources ∩ can_access` for this
    principal. Recall is per document, not per chunk — any one chunk of an
    expected document counts as finding it.

    Returns None when `accessible` is empty: that is a refusal case for this
    principal, and §9.2 says it leaves the average rather than scoring 0 or 1.
    """
    if k < 1:
        raise ValueError("k must be at least 1")
    if not accessible:
        return None
    found = {h.content_sha for h in hits[:k]} & accessible
    return len(found) / len(accessible)


def mean_defined(values: Iterable[float | None]) -> tuple[float | None, int]:
    """Mean over the non-None values, and how many there were."""
    defined = [v for v in values if v is not None]
    if not defined:
        return None, 0
    return sum(defined) / len(defined), len(defined)
