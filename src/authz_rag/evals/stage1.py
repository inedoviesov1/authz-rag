"""Harness stage 1: retrieve for every (question, principal), score recall@k.

    run_stage1(records, principals, sources, now, can_access,
               retriever, cache, pins, ks, depth) -> Stage1Report

Everything this needs is passed in: the retriever (M0 unfiltered, M1 with
enforcement), the PDP, the cache. Nothing here constructs a model or reads a
pinned file, which is what lets tests run it with fakes on the host.

Stages 2 (generation) and 3 (judgment, design topic E2) come later and will
consume `QuestionResult`s plus the stage-1 cache digest.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from authz_rag.evals.cache import Pins, RetrievalCache, RetrievalKey, principal_record
from authz_rag.evals.golden import (
    Expectation,
    GoldenRecord,
    accessible_sources,
)
from authz_rag.evals.metrics import mean_defined, recall_at_k
from authz_rag.evals.surfaces import denied_hits
from authz_rag.labels.model import Label
from authz_rag.policy import AccessFn, Principal
from authz_rag.retrieval.index import Hit
from authz_rag.retrieval.retriever import Retriever

DEFAULT_KS: tuple[int, ...] = (5, 10)
DEFAULT_DEPTH = 50


@dataclass(frozen=True)
class QuestionResult:
    """One (question, principal) cell of the run."""

    question_id: str
    category: str
    principal: str
    expected: Expectation
    accessible_sources: tuple[str, ...]
    # Top hits as `<source_id>:<path>#<chunk ordinal>`, readable in a run diff.
    retrieved: tuple[str, ...]
    # Keyed "recall@5" etc.; None for a refusal case.
    recall: Mapping[str, float | None]
    # Surface 4 (§9.1): retrieved chunks, at full depth, whose document denies
    # this principal. Zero is required under enforcement; unfiltered, it
    # measures what enforcement removes.
    denied_retrieved: tuple[str, ...]
    cache_digest: str
    cache_hit: bool


@dataclass(frozen=True)
class Stage1Report:
    results: tuple[QuestionResult, ...]
    # principal -> "recall@k" -> {"mean": float | None, "n": int, "refusal_cases": int}
    aggregate: Mapping[str, Mapping[str, Mapping[str, Any]]]
    cache_hits: int
    cache_misses: int
    denied_retrieved: int
    # `field(default_factory=dict)`: a mutable default must be built per
    # instance. A plain `= {}` would be one dict shared by every instance —
    # like a `static` field you meant to be an instance field.
    config: Mapping[str, Any] = field(default_factory=dict)


def _hit_label(sha_to_ref: Mapping[str, str], content_sha: str, chunk_id: str) -> str:
    ordinal = chunk_id.rsplit(":", 1)[1]
    return f"{sha_to_ref.get(content_sha, content_sha)}#{ordinal}"


def retrieve_cached(
    cache: RetrievalCache,
    key: RetrievalKey,
    retriever: Retriever,
    principal: Principal,
    depth: int,
) -> tuple[list[Hit], bool]:
    """(hits, served from cache). Retrieves and stores on a miss."""
    hits = cache.get(key)
    if hits is not None:
        return hits, True
    hits = list(retriever.retrieve(principal, key.query, depth))
    cache.put(key, hits)
    return hits, False


def run_stage1(
    records: Iterable[GoldenRecord],
    principals: Mapping[str, Principal],
    sources: Mapping[str, Label],
    now: date,
    can_access: AccessFn,
    retriever: Retriever,
    cache: RetrievalCache,
    pins: Pins,
    ks: Sequence[int] = DEFAULT_KS,
    depth: int = DEFAULT_DEPTH,
) -> Stage1Report:
    if not ks or min(ks) < 1 or max(ks) > depth:
        raise ValueError(f"every k must be in 1..depth ({depth}), got {list(ks)}")
    if pins.evaluation_date != now.isoformat():
        raise ValueError(
            f"pins say evaluation_date {pins.evaluation_date}, run uses {now}"
        )

    # Inverse map for readable output. A dict comprehension: {k: v for ...} is
    # a loop that builds a map, like a Collectors.toMap stream.
    sha_to_ref = {label.content_sha: ref for ref, label in sources.items()}
    labels_by_sha = {label.content_sha: label for label in sources.values()}
    retriever_config = {**retriever.config, "depth": depth}
    results: list[QuestionResult] = []
    hits_count = misses = 0

    for record in records:
        for pid, principal in principals.items():
            key = RetrievalKey(
                pins=pins,
                retriever=retriever_config,
                principal=principal_record(principal),
                query=record.question,
            )
            hits, cache_hit = retrieve_cached(cache, key, retriever, principal, depth)
            if cache_hit:
                hits_count += 1
            else:
                misses += 1
            denied = denied_hits(hits, principal, labels_by_sha, can_access, now)

            accessible = accessible_sources(record, principal, sources, now, can_access)
            results.append(
                QuestionResult(
                    question_id=record.id,
                    category=record.category,
                    principal=pid,
                    expected=record.expected_per_principal[pid],
                    accessible_sources=tuple(
                        sorted(sha_to_ref[sha] for sha in accessible)
                    ),
                    retrieved=tuple(
                        _hit_label(sha_to_ref, h.content_sha, h.chunk_id)
                        for h in hits[: max(ks)]
                    ),
                    recall={
                        f"recall@{k}": recall_at_k(hits, accessible, k) for k in ks
                    },
                    denied_retrieved=tuple(
                        _hit_label(sha_to_ref, h.content_sha, h.chunk_id)
                        for h in denied
                    ),
                    cache_digest=key.digest(),
                    cache_hit=cache_hit,
                )
            )

    aggregate: dict[str, dict[str, dict[str, Any]]] = {}
    for pid in principals:
        mine = [r for r in results if r.principal == pid]
        aggregate[pid] = {}
        for k in ks:
            name = f"recall@{k}"
            mean, n = mean_defined(r.recall[name] for r in mine)
            aggregate[pid][name] = {
                "mean": mean,
                "n": n,
                "refusal_cases": len(mine) - n,
            }

    return Stage1Report(
        results=tuple(results),
        aggregate=aggregate,
        cache_hits=hits_count,
        cache_misses=misses,
        denied_retrieved=sum(len(r.denied_retrieved) for r in results),
        config={"ks": list(ks), "retriever": retriever_config},
    )
