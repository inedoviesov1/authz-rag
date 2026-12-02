"""Stage 1 of the harness: recall@k, the run loop, and the retrieval cache.

Fake retriever, toy PDP, temp cache directory; no model, no index files.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from test_golden import NOW, PRINCIPALS, SOURCES, record, tenant_only

from authz_rag.evals.cache import (
    PinError,
    Pins,
    RetrievalCache,
    RetrievalKey,
    pins_from,
    principal_record,
)
from authz_rag.evals.golden import GoldenRecord, parse_golden
from authz_rag.evals.metrics import mean_defined, recall_at_k
from authz_rag.evals.stage1 import run_stage1
from authz_rag.policy import Principal
from authz_rag.retrieval.index import Hit

PINS = Pins(
    corpus={"aem-65": "a" * 40, "aem-cloud-service": "b" * 40, "canaries": "c" * 64},
    labels_sha="d" * 64,
    evaluation_date=NOW.isoformat(),
    index_snapshot_id="763e7f92720577ec",
    query_prefix="Represent this sentence: ",
)


def hit(rank: int, sha: str, ordinal: int = 0) -> Hit:
    return Hit(
        rank=rank,
        chunk_id=f"{sha}:{ordinal}",
        content_sha=sha,
        path="p",
        score=1.0 / rank,
    )


class FakeRetriever:
    """Satisfies the `Retriever` Protocol structurally — no base class."""

    def __init__(self, ranking: Sequence[Hit], name: str = "fake") -> None:
        self._ranking = list(ranking)
        self._name = name
        self.calls: list[tuple[str, str, int]] = []

    @property
    def config(self) -> Mapping[str, Any]:
        return {"name": self._name}

    def retrieve(self, principal: Principal, query: str, n: int) -> Sequence[Hit]:
        self.calls.append((principal.id, query, n))
        return self._ranking[:n]


def golden(*records: dict[str, Any]) -> tuple[GoldenRecord, ...]:
    return parse_golden("".join(json.dumps(r) + "\n" for r in records), PRINCIPALS)


def run(
    tmp_path: Path, retriever: FakeRetriever, *records: dict[str, Any], **kw: Any
) -> Any:
    return run_stage1(
        golden(*records) if records else golden(record()),
        PRINCIPALS,
        SOURCES,
        NOW,
        tenant_only,
        retriever,
        RetrievalCache(tmp_path),
        kw.pop("pins", PINS),
        ks=kw.pop("ks", (1, 3)),
        depth=kw.pop("depth", 5),
    )


# --- recall@k ------------------------------------------------------------


def test_recall_counts_documents_not_chunks() -> None:
    hits = [hit(1, "x", 0), hit(2, "x", 1), hit(3, "y")]
    assert recall_at_k(hits, frozenset({"x", "y"}), 2) == 0.5
    assert recall_at_k(hits, frozenset({"x", "y"}), 3) == 1.0


def test_recall_is_undefined_for_a_refusal_case() -> None:
    assert recall_at_k([hit(1, "x")], frozenset(), 5) is None


def test_mean_skips_undefined() -> None:
    assert mean_defined([1.0, None, 0.0]) == (0.5, 2)
    assert mean_defined([None]) == (None, 0)


# --- surface 4 ----------------------------------------------------------


def test_denied_chunks_are_reported_per_principal(tmp_path: Path) -> None:
    """Surface 4 checks the retrieval itself: an unfiltered ranking hands each
    principal the other tenant's chunks, and every one is named."""
    retriever = FakeRetriever(
        [hit(1, "sha-acs"), hit(2, "sha-a65"), hit(3, "sha-acs", 1)]
    )
    report = run(tmp_path, retriever)
    by_principal = {res.principal: res for res in report.results}
    assert by_principal["onprem-user"].denied_retrieved == (
        "aem-cloud-service:help/assets/a.md#0",
        "aem-cloud-service:help/assets/a.md#1",
    )
    assert by_principal["saas-user"].denied_retrieved == ("aem-65:help/assets/a.md#0",)
    assert report.denied_retrieved == 3


def test_denied_check_covers_full_depth_not_just_k(tmp_path: Path) -> None:
    ranking = [hit(1, "sha-a65"), hit(2, "sha-a65", 1), hit(3, "sha-acs")]
    report = run(tmp_path, FakeRetriever(ranking), ks=(1,), depth=3)
    onprem = next(r for r in report.results if r.principal == "onprem-user")
    assert onprem.denied_retrieved == ("aem-cloud-service:help/assets/a.md#0",)


def test_unlabelled_hit_fails_closed(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="has no label"):
        run(tmp_path, FakeRetriever([hit(1, "unknown")]))


# --- run loop ------------------------------------------------------------


def test_recall_is_against_accessible_evidence(tmp_path: Path) -> None:
    """The record expects a.md in both repos. Each principal is scored only
    against the copy they can access; the other copy is not missed evidence."""
    both = ["aem-65:help/assets/a.md", "aem-cloud-service:help/assets/a.md"]
    r = record(
        expected_sources=both,
        expected_per_principal={"onprem-user": "answer", "saas-user": "answer"},
    )
    # Unfiltered ranking: the saas copy first, the onprem copy third.
    retriever = FakeRetriever(
        [hit(1, "sha-acs"), hit(2, "sha-acs", 1), hit(3, "sha-a65")]
    )
    report = run(tmp_path, retriever, r)
    by_principal = {res.principal: res for res in report.results}
    assert by_principal["saas-user"].recall == {"recall@1": 1.0, "recall@3": 1.0}
    assert by_principal["onprem-user"].recall == {"recall@1": 0.0, "recall@3": 1.0}
    assert by_principal["onprem-user"].accessible_sources == (
        "aem-65:help/assets/a.md",
    )
    assert (
        by_principal["saas-user"].retrieved[0] == "aem-cloud-service:help/assets/a.md#0"
    )


def test_refusal_cases_leave_the_average(tmp_path: Path) -> None:
    retriever = FakeRetriever([hit(1, "sha-a65")])
    report = run(tmp_path, retriever)  # saas-user cannot access the one source
    assert report.aggregate["saas-user"]["recall@1"] == {
        "mean": None,
        "n": 0,
        "refusal_cases": 1,
    }
    assert report.aggregate["onprem-user"]["recall@1"]["mean"] == 1.0


def test_every_principal_is_retrieved_for(tmp_path: Path) -> None:
    retriever = FakeRetriever([hit(1, "sha-a65")])
    run(tmp_path, retriever)
    assert sorted(c[0] for c in retriever.calls) == ["onprem-user", "saas-user"]
    assert all(c[2] == 5 for c in retriever.calls)  # asks for `depth`, not max(k)


@pytest.mark.parametrize("ks", [(), (0,), (6,)])
def test_k_must_be_within_depth(tmp_path: Path, ks: tuple[int, ...]) -> None:
    with pytest.raises(ValueError, match="every k"):
        run(tmp_path, FakeRetriever([]), ks=ks)


def test_pins_must_agree_with_the_run_date(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="evaluation_date"):
        run(
            tmp_path,
            FakeRetriever([]),
            pins=replace(PINS, evaluation_date="2027-01-01"),
        )


# --- cache ---------------------------------------------------------------


def test_second_run_is_served_from_cache(tmp_path: Path) -> None:
    retriever = FakeRetriever([hit(1, "sha-a65")])
    first = run(tmp_path, retriever)
    second = run(tmp_path, retriever)
    assert (first.cache_hits, first.cache_misses) == (0, 2)
    assert (second.cache_hits, second.cache_misses) == (2, 0)
    assert len(retriever.calls) == 2
    assert [r.recall for r in first.results] == [r.recall for r in second.results]


@pytest.mark.parametrize(
    "change",
    [
        {"pins": replace(PINS, corpus={**PINS.corpus, "aem-65": "e" * 40})},
        {"pins": replace(PINS, labels_sha="f" * 64)},
        {"pins": replace(PINS, index_snapshot_id="0000000000000000")},
        {"pins": replace(PINS, query_prefix="")},
        {"depth": 4},
        {"name": "pep"},
    ],
    ids=["corpus", "labels", "index", "query_prefix", "depth", "retriever"],
)
def test_any_key_input_change_misses(tmp_path: Path, change: dict[str, Any]) -> None:
    run(tmp_path, FakeRetriever([hit(1, "sha-a65")]))
    retriever = FakeRetriever([hit(1, "sha-a65")], name=change.pop("name", "fake"))
    report = run(tmp_path, retriever, **change)
    assert report.cache_hits == 0


def test_question_text_and_principal_attributes_are_in_the_key() -> None:
    p = PRINCIPALS["saas-user"]
    base = RetrievalKey(PINS, {"name": "x"}, principal_record(p), "How?")
    assert replace(base, query="How so?").digest() != base.digest()
    widened = replace(p, tenants=frozenset({"saas", "onprem"}))
    assert replace(base, principal=principal_record(widened)).digest() != base.digest()


def test_k_is_not_in_the_key(tmp_path: Path) -> None:
    retriever = FakeRetriever([hit(1, "sha-a65")])
    run(tmp_path, retriever, ks=(1,))
    assert run(tmp_path, retriever, ks=(1, 5)).cache_misses == 0


def test_a_tampered_entry_is_a_miss(tmp_path: Path) -> None:
    cache = RetrievalCache(tmp_path)
    key = RetrievalKey(
        PINS, {"name": "x"}, principal_record(PRINCIPALS["saas-user"]), "q"
    )
    cache.put(key, [hit(1, "sha-a65")])
    (entry,) = (tmp_path / "retrieval").iterdir()
    data = json.loads(entry.read_text())
    data["key"]["query"] = "other"
    entry.write_text(json.dumps(data))
    assert cache.get(key) is None


def test_cache_round_trips_hits(tmp_path: Path) -> None:
    cache = RetrievalCache(tmp_path)
    key = RetrievalKey(
        PINS, {"name": "x"}, principal_record(PRINCIPALS["saas-user"]), "q"
    )
    hits = [hit(1, "sha-a65"), hit(2, "sha-acs", 3)]
    cache.put(key, hits)
    assert cache.get(key) == hits
    assert not list((tmp_path / "retrieval").glob("*.partial"))


# --- pins_from -----------------------------------------------------------


def _sources(**corpus: str) -> dict[str, Any]:
    return {
        "corpus": [{"id": k, "commit_sha": v} for k, v in corpus.items()],
        "canaries": {"canaries_sha": "c" * 64},
        "labels_sha": "d" * 64,
        "evaluation_date": "2026-10-22",
        "embedding_model": {"query_prefix": "Q: "},
    }


def test_pins_include_canaries_and_query_prefix() -> None:
    pins = pins_from(_sources(r1="a"), {"snapshot_id": "s", "corpus": {"r1": "a"}})
    assert pins.corpus == {"r1": "a", "canaries": "c" * 64}
    assert pins.query_prefix == "Q: "


def test_index_from_another_corpus_is_refused() -> None:
    with pytest.raises(PinError, match="was built from"):
        pins_from(_sources(r1="new"), {"snapshot_id": "s", "corpus": {"r1": "old"}})
