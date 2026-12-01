"""The M1 PEP: `FilteredRetriever` and the masked `search` under it.

Unit tests use toy vectors, a fake embedder and a toy PDP (tenant membership),
so they test enforcement plumbing, not the policy. The corpus-wide test at the
bottom runs the real snapshot, labels and `can_access` with random query
vectors — no model needed.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import date
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from test_golden import NOW, label, principal, tenant_only

from authz_rag.labels import Label, parse_labels
from authz_rag.policy import Decision, Principal, parse_principals
from authz_rag.retrieval.embedding import Vectors
from authz_rag.retrieval.index import IndexSnapshot, load_current, search
from authz_rag.retrieval.retriever import (
    FilteredRetriever,
    RetrievalAudit,
    UnfilteredRetriever,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
ONPREM = principal("onprem-user", {"onprem"})
SAAS = principal("saas-user", {"saas"})
NOBODY = principal("nobody", set())


class FakeEmbedder:
    """Every query embeds to the same fixed vector."""

    def __init__(self, vector: Sequence[float]) -> None:
        v = np.array(vector, dtype=np.float32)
        self._vector = v / np.linalg.norm(v)

    def embed_documents(self, texts: Sequence[str]) -> Vectors:
        raise NotImplementedError

    def embed_queries(self, texts: Sequence[str]) -> Vectors:
        return np.stack([self._vector for _ in texts])


def _unit(*rows: list[float]) -> np.ndarray:
    v = np.array(rows, dtype=np.float32)
    return v / np.linalg.norm(v, axis=1, keepdims=True)


# Five chunks over three documents. The two best-scoring chunks belong to the
# onprem document, so a saas principal's unfiltered top-2 is entirely denied.
_CHUNKS: tuple[tuple[str, str, list[float]], ...] = (
    ("onprem:0", "sha-onprem", [1.0, 0.0]),
    ("onprem:1", "sha-onprem", [0.95, 0.05]),
    ("saas-a:0", "sha-saas-a", [0.8, 0.2]),
    ("saas-a:1", "sha-saas-a", [0.5, 0.5]),
    ("saas-b:0", "sha-saas-b", [0.0, 1.0]),
)
LABELS: dict[str, Label] = {
    "sha-onprem": label("onprem.md", "sha-onprem", "onprem"),
    "sha-saas-a": label("saas-a.md", "sha-saas-a", "saas"),
    "sha-saas-b": label("saas-b.md", "sha-saas-b", "saas"),
}


def _index() -> IndexSnapshot:
    records = [
        {"chunk_id": c, "content_sha": s, "path": f"{s}.md"} for c, s, _ in _CHUNKS
    ]
    return IndexSnapshot.from_parts(
        _unit(*(v for _, _, v in _CHUNKS)), records, {"dim": 2}
    )


def _retriever(**kw: Any) -> FilteredRetriever:
    return FilteredRetriever(
        FakeEmbedder([1.0, 0.0]),
        kw.pop("index", _index()),
        kw.pop("labels", LABELS),
        kw.pop("can_access", tenant_only),
        kw.pop("now", NOW),
        **kw,
    )


# --- masked search ----------------------------------------------------------


def test_masked_search_ranks_only_allowed_rows_from_one() -> None:
    mask = np.array([False, False, True, True, True])
    hits = search(_index(), _unit([1, 0])[0], k=5, allowed=mask)
    assert [h.chunk_id for h in hits] == ["saas-a:0", "saas-a:1", "saas-b:0"]
    assert [h.rank for h in hits] == [1, 2, 3]


def test_masked_search_never_pads_with_denied_rows() -> None:
    """The -inf trap: k above the allowed count must return fewer hits, not
    denied ones."""
    mask = np.array([False, False, False, False, True])
    hits = search(_index(), _unit([1, 0])[0], k=5, allowed=mask)
    assert [h.chunk_id for h in hits] == ["saas-b:0"]


def test_masked_scores_match_unmasked_scores() -> None:
    index = _index()
    full = {h.chunk_id: h.score for h in search(index, _unit([1, 0])[0], k=5)}
    masked = search(index, _unit([1, 0])[0], k=5, allowed=np.ones(5, dtype=np.bool_))
    assert {h.chunk_id: h.score for h in masked} == full


@pytest.mark.parametrize(
    "mask", [np.ones(4, dtype=np.bool_), np.ones(5, dtype=np.int64)]
)
def test_malformed_mask_is_rejected(mask: np.ndarray) -> None:
    with pytest.raises(ValueError, match="allowed must be bool"):
        search(_index(), _unit([1, 0])[0], k=1, allowed=mask)


# --- FilteredRetriever --------------------------------------------------------


def test_denied_chunks_are_never_returned_even_when_they_score_highest() -> None:
    hits = _retriever().retrieve(SAAS, "q", 5)
    assert {h.content_sha for h in hits} == {"sha-saas-a", "sha-saas-b"}


def test_ranking_is_the_unfiltered_ranking_minus_denied_chunks() -> None:
    """Pre-filtered exact search is the oracle: same order, same scores, with
    the denied rows removed and ranks renumbered."""
    unfiltered = UnfilteredRetriever(FakeEmbedder([1.0, 0.0]), _index())
    expected = [
        (h.chunk_id, h.score)
        for h in unfiltered.retrieve(SAAS, "q", 5)
        if h.content_sha != "sha-onprem"
    ]
    hits = _retriever().retrieve(SAAS, "q", 5)
    assert [(h.chunk_id, h.score) for h in hits] == expected
    assert [h.rank for h in hits] == list(range(1, len(hits) + 1))


def test_n_above_allowed_count_returns_only_allowed() -> None:
    hits = _retriever().retrieve(ONPREM, "q", 50)
    assert [h.chunk_id for h in hits] == ["onprem:0", "onprem:1"]


def test_a_principal_with_no_access_gets_nothing() -> None:
    assert _retriever().retrieve(NOBODY, "q", 5) == []


def test_an_unlabelled_document_fails_closed_at_construction() -> None:
    partial = {k: v for k, v in LABELS.items() if k != "sha-saas-b"}
    with pytest.raises(ValueError, match="no label"):
        _retriever(labels=partial)


def test_pdp_is_asked_once_per_document_not_per_chunk() -> None:
    calls: list[str] = []

    def counting(p: Principal, lab: Label, now: date) -> Decision:
        calls.append(lab.content_sha)
        return tenant_only(p, lab, now)

    _retriever(can_access=counting).retrieve(SAAS, "q", 5)
    assert sorted(calls) == sorted(LABELS)


def test_the_pdp_receives_the_injected_date() -> None:
    seen: list[date] = []

    def recording(p: Principal, lab: Label, now: date) -> Decision:
        seen.append(now)
        return tenant_only(p, lab, now)

    _retriever(can_access=recording, now=date(2030, 1, 1)).retrieve(SAAS, "q", 1)
    assert set(seen) == {date(2030, 1, 1)}


def test_audit_receives_every_document_decision_and_the_hits() -> None:
    records: list[RetrievalAudit] = []
    hits = _retriever(audit=records.append).retrieve(SAAS, "the question", 2)

    (audit,) = records  # exactly one record per retrieval
    assert audit.principal_id == "saas-user"
    assert audit.query == "the question"
    assert audit.now == NOW
    assert {d.content_sha: d.decision.allowed for d in audit.decisions} == {
        "sha-onprem": False,
        "sha-saas-a": True,
        "sha-saas-b": True,
    }
    assert all(d.decision.rule_id for d in audit.decisions)
    assert audit.candidates == 3
    assert audit.hits == tuple(hits)


def test_config_names_the_mechanism_and_the_date() -> None:
    assert _retriever().config == {
        "name": "prefilter",
        "search": "exact",
        "now": NOW.isoformat(),
    }


# --- corpus-wide: real snapshot, labels, principals, PDP ----------------------

_INDEX_ROOT = REPO_ROOT / "data" / "index"


@pytest.mark.skipif(
    not (_INDEX_ROOT / "CURRENT").exists(),
    reason="data/index is gitignored; run scripts/build_index.py in the container",
)
def test_no_principal_ever_retrieves_a_denied_chunk() -> None:
    """Random queries, depth above the smallest allowed set (anonymous: 102
    chunks), every principal: each hit is allowed by the real PDP, and the
    result is exactly as long as the allowed set permits."""
    from authz_rag.policy.decide import can_access

    index = load_current(_INDEX_ROOT)
    labels = {
        lab.content_sha: lab
        for lab in parse_labels(
            (REPO_ROOT / "access" / "labels.jsonl").read_text(encoding="utf-8")
        )
    }
    principals = parse_principals(
        (REPO_ROOT / "access" / "principals.jsonl").read_text(encoding="utf-8")
    )
    now = date.fromisoformat(
        json.loads((REPO_ROOT / "data" / "sources.json").read_text())["evaluation_date"]
    )
    rng = np.random.default_rng(0)
    depth = 200

    for p in principals.values():
        allowed_chunks = sum(
            can_access(p, labels[sha], now).allowed for sha in index.content_shas
        )
        for _ in range(5):
            v = rng.standard_normal(index.vectors.shape[1])
            retriever = FilteredRetriever(
                FakeEmbedder(v.tolist()), index, labels, can_access, now
            )
            hits = retriever.retrieve(p, "q", depth)
            assert len(hits) == min(depth, allowed_chunks), p.id
            denied = [
                h.chunk_id
                for h in hits
                if not can_access(p, labels[h.content_sha], now).allowed
            ]
            assert denied == [], p.id
