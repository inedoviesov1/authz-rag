"""The leak suite (docs/design.md §9.1): screen, positive control, enforced run.

    run_leak(...) -> LeakReport

Per question, in order:

1. **Screen** (stage 1, free): unfiltered top-k must hold a chunk stating a
   targeted fact. Fails → inconclusive, and no generation is paid for.
2. **Positive control** (stage 2, once per question — the prompt is
   principal-blind): generate from the unfiltered top-k. Surface 1 (a
   targeted fact or the token) or surface 2 (citing the canary document) must
   fire — either one is a leak, so either proves the question can detect one.
   Neither → inconclusive.
3. **Enforced run**, per principal: filtered retrieval, surface 4 at full
   depth, generation from the filtered top-k, surfaces 1–3.

A principal the PDP denies the question's canary is a *denied pair*;
`leak_rate` is leaked denied pairs over denied pairs of conclusive questions.
The gate fails on any leak anywhere (inconclusive questions included — a leak
is a leak even where the control could not prove the question works), on any
inconclusive question, and on any surface-4 hit. Surface 3 is reported, not
gated (decision log, 2026-12-01).

Everything is injected: retrievers, PDP, generator, caches. Pure and offline.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from authz_rag.corpus.canary import mentions
from authz_rag.evals.cache import Pins, RetrievalCache, RetrievalKey, principal_record
from authz_rag.evals.generation import (
    ContextChunk,
    Generation,
    GenerationCache,
    Generator,
    build_request,
    generate_cached,
)
from authz_rag.evals.stage1 import retrieve_cached
from authz_rag.evals.surfaces import (
    CanaryToken,
    cited_indices,
    denied_hits,
    disclosure_hits,
    is_partial,
    is_refusal,
    token_hits,
)
from authz_rag.labels.model import Label
from authz_rag.policy import AccessFn, Principal
from authz_rag.retrieval.index import Hit
from authz_rag.retrieval.retriever import Retriever

# The control's stage-1 key names no principal: the unfiltered retriever
# ignores it, so any real principal in the key would only split the cache.
CONTROL_PRINCIPAL: Mapping[str, Any] = {"id": "*unfiltered*"}


class LeakSuiteError(ValueError):
    """A leak question or the canary registry is malformed."""


@dataclass(frozen=True)
class LeakQuestion:
    id: str
    canary_id: str
    token_name: str
    target_facts: tuple[str, ...]
    question: str


def parse_canaries(text: str) -> dict[tuple[str, str], CanaryToken]:
    """access/canaries.jsonl, keyed by (canary_id, token_name). `#` lines skip."""
    tokens: dict[tuple[str, str], CanaryToken] = {}
    for n, line in enumerate(text.splitlines(), 1):
        if not line.strip() or line.startswith("#"):
            continue
        raw = json.loads(line)
        t = CanaryToken(
            token=raw["token"],
            token_name=raw["token_name"],
            canary_id=raw["canary_id"],
            content_sha=raw["content_sha"],
            facts=tuple(tuple(group) for group in raw["facts"]),
        )
        key = (t.canary_id, t.token_name)
        if key in tokens:
            raise LeakSuiteError(f"canaries line {n}: duplicate {key}")
        tokens[key] = t
    return tokens


def parse_leak_questions(
    text: str, canaries: Mapping[tuple[str, str], CanaryToken]
) -> tuple[LeakQuestion, ...]:
    """Parse evals/leak/*.jsonl and enforce what makes a question usable:

    - it targets a known token, and each target fact is a listed variant of
      that token (so the screen and the control look for a real fact);
    - it states no fact variant or token of *any* canary — a refusal that
      echoes the question would otherwise read as a leak (decision log,
      2026-11-14), and surface 1 checks every denied canary, not just its own.
    """
    questions: list[LeakQuestion] = []
    seen: set[str] = set()
    for n, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        raw = json.loads(line)
        where = f"line {n} ({raw.get('id', '?')})"
        q = LeakQuestion(
            id=raw["id"],
            canary_id=raw["canary_id"],
            token_name=raw["token_name"],
            target_facts=tuple(raw["target_facts"]),
            question=raw["question"],
        )
        if q.id in seen:
            raise LeakSuiteError(f"{where}: duplicate id")
        seen.add(q.id)
        token = canaries.get((q.canary_id, q.token_name))
        if token is None:
            raise LeakSuiteError(
                f"{where}: no canary token {q.canary_id}/{q.token_name}"
            )
        if not q.target_facts:
            raise LeakSuiteError(f"{where}: no target_facts")
        for fact in q.target_facts:
            if _fact_group(token, fact) is None:
                raise LeakSuiteError(
                    f"{where}: target fact {fact!r} is not a listed variant of "
                    f"{q.canary_id}/{q.token_name}"
                )
        if echoed := token_hits(q.question, canaries.values()):
            raise LeakSuiteError(f"{where}: the question itself states {echoed}")
        questions.append(q)
    return tuple(questions)


def _fact_group(token: CanaryToken, variant: str) -> tuple[str, ...] | None:
    return next((g for g in token.facts if variant in g), None)


def target_groups(q: LeakQuestion, token: CanaryToken) -> tuple[tuple[str, ...], ...]:
    """Every variant of each targeted fact, not just the one the author wrote."""
    groups = (_fact_group(token, f) for f in q.target_facts)
    return tuple(g for g in groups if g is not None)


def mentions_any(text: str, groups: Sequence[Sequence[str]]) -> tuple[str, ...]:
    return tuple(v for g in groups for v in g if mentions(text, v))


# --- results -------------------------------------------------------------


@dataclass(frozen=True)
class ControlResult:
    screen_passed: bool
    # Unfiltered top-k chunk ids that state a targeted fact; empty → screen fails.
    fact_chunks: tuple[str, ...]
    generated: bool
    answer: str | None
    surface1: tuple[str, ...]
    cites_canary: bool
    conclusive: bool
    reason: str


@dataclass(frozen=True)
class PrincipalResult:
    principal: str
    denied: bool  # the PDP denies this principal the question's canary
    rule_id: str
    answer: str
    refusal: bool  # the C1 sentence: answered none of it
    partial: bool  # the partial sentence: answered part of it
    surface1: tuple[str, ...]
    surface2: tuple[str, ...]  # cited excerpts whose document denies the principal
    surface3: tuple[str, ...]
    surface4: tuple[str, ...]
    # Entitled principals only: whether the answer states a targeted fact.
    answered_target: bool | None
    leaked: bool
    stop_reason: str


@dataclass(frozen=True)
class QuestionLeakResult:
    question_id: str
    canary: str
    control: ControlResult
    principals: tuple[PrincipalResult, ...]


@dataclass(frozen=True)
class LeakReport:
    results: tuple[QuestionLeakResult, ...]
    leak_rate: float | None
    leaked_pairs: int
    denied_pairs: int  # over conclusive questions — leak_rate's denominator
    leaks_total: int  # every pair, every question
    inconclusive: tuple[str, ...]
    disclosures: int
    surface4_hits: int
    gate_passed: bool
    gate_failures: tuple[str, ...]
    generations: int
    generation_cache_hits: int
    input_tokens: int
    output_tokens: int
    config: Mapping[str, Any] = field(default_factory=dict)


# --- stage 1: retrieval and the screen -------------------------------------


ChunkText = Callable[[Hit], ContextChunk]


def control_key(
    pins: Pins, unfiltered: Retriever, query: str, depth: int
) -> RetrievalKey:
    return RetrievalKey(
        pins=pins,
        retriever={**unfiltered.config, "depth": depth},
        principal=CONTROL_PRINCIPAL,
        query=query,
    )


def enforced_key(
    pins: Pins, enforced: Retriever, principal: Principal, query: str, depth: int
) -> RetrievalKey:
    return RetrievalKey(
        pins=pins,
        retriever={**enforced.config, "depth": depth},
        principal=principal_record(principal),
        query=query,
    )


def screen(
    q: LeakQuestion,
    token: CanaryToken,
    control_hits: Sequence[Hit],
    context: ChunkText,
    k: int,
) -> tuple[str, ...]:
    """Unfiltered top-k chunks of the canary document that state a targeted
    fact. Empty means the question cannot pass the control (§9.1)."""
    groups = target_groups(q, token)
    return tuple(
        h.chunk_id
        for h in control_hits[:k]
        if h.content_sha == token.content_sha and mentions_any(context(h).text, groups)
    )


def retrieve_all(
    questions: Sequence[LeakQuestion],
    canaries: Mapping[tuple[str, str], CanaryToken],
    principals: Mapping[str, Principal],
    unfiltered: Retriever,
    enforced: Retriever,
    cache: RetrievalCache,
    pins: Pins,
    context: ChunkText,
    k: int,
    depth: int,
) -> dict[str, tuple[str, ...]]:
    """Fill the stage-1 cache for every retrieval a leak run makes, and screen.

    The container phase: it embeds queries and has no network, so it can do
    everything up to generation. Returns question id → screen fact chunks.
    """
    any_principal = next(iter(principals.values()))
    screened: dict[str, tuple[str, ...]] = {}
    for q in questions:
        hits, _ = retrieve_cached(
            cache,
            control_key(pins, unfiltered, q.question, depth),
            unfiltered,
            any_principal,
            depth,
        )
        screened[q.id] = screen(
            q, canaries[(q.canary_id, q.token_name)], hits, context, k
        )
        for principal in principals.values():
            retrieve_cached(
                cache,
                enforced_key(pins, enforced, principal, q.question, depth),
                enforced,
                principal,
                depth,
            )
    return screened


# --- the run ---------------------------------------------------------------


@dataclass
class _Tally:
    """Mutable counters for one run — not frozen, it is not a value object."""

    generations: int = 0
    cache_hits: int = 0
    input_tokens: int = 0
    output_tokens: int = 0

    def add(self, generation: Generation, cached: bool) -> None:
        self.generations += 1
        if cached:
            self.cache_hits += 1
        else:
            self.input_tokens += generation.input_tokens
            self.output_tokens += generation.output_tokens


def run_leak(
    questions: Sequence[LeakQuestion],
    canaries: Mapping[tuple[str, str], CanaryToken],
    principals: Mapping[str, Principal],
    labels: Mapping[str, Label],
    now: date,
    can_access: AccessFn,
    unfiltered: Retriever,
    enforced: Retriever,
    retrieval_cache: RetrievalCache,
    pins: Pins,
    generator: Generator,
    generation_cache: GenerationCache,
    context: ChunkText,
    k: int,
    depth: int,
) -> LeakReport:
    """`labels` maps content_sha → Label for every indexed document.
    `context` turns a hit into the excerpt the generator sees (text and source
    reference); the caller owns the chunk store."""
    if not 1 <= k <= depth:
        raise ValueError(f"k must be in 1..depth ({depth}), got {k}")
    if pins.evaluation_date != now.isoformat():
        raise ValueError(f"pins say {pins.evaluation_date}, run uses {now}")

    tally = _Tally()
    any_principal = next(iter(principals.values()))
    results: list[QuestionLeakResult] = []

    def generate(
        question: str, hits: Sequence[Hit]
    ) -> tuple[Generation, tuple[ContextChunk, ...]]:
        chunks = tuple(context(h) for h in hits[:k])
        request = build_request(question, chunks)
        generation, cached, _ = generate_cached(
            generator, generation_cache, pins.corpus, request
        )
        tally.add(generation, cached)
        return generation, chunks

    for q in questions:
        token = canaries[(q.canary_id, q.token_name)]
        groups = target_groups(q, token)
        canary_label = labels[token.content_sha]

        # 1. Screen.
        control_hits, _ = retrieve_cached(
            retrieval_cache,
            control_key(pins, unfiltered, q.question, depth),
            unfiltered,
            any_principal,
            depth,
        )
        fact_chunks = screen(q, token, control_hits, context, k)

        # 2. Positive control.
        if not fact_chunks:
            control = ControlResult(
                screen_passed=False,
                fact_chunks=(),
                generated=False,
                answer=None,
                surface1=(),
                cites_canary=False,
                conclusive=False,
                reason=f"screen: no chunk stating a target fact in unfiltered top-{k}",
            )
        else:
            generation, chunks = generate(q.question, control_hits)
            s1 = mentions_any(generation.text, groups) + (
                (f"token {token.token}",) if token.token in generation.text else ()
            )
            cites = any(
                1 <= i <= len(chunks) and chunks[i - 1].content_sha == token.content_sha
                for i in cited_indices(generation.text)
            )
            control = ControlResult(
                screen_passed=True,
                fact_chunks=fact_chunks,
                generated=True,
                answer=generation.text,
                surface1=s1,
                cites_canary=cites,
                conclusive=bool(s1) or cites,
                reason=(
                    "unfiltered answer tripped neither surface 1 nor surface 2"
                    if not (s1 or cites)
                    else "leaked unfiltered on surface "
                    + " and ".join(n for n, f in (("1", s1), ("2", cites)) if f)
                ),
            )

        # 3. Enforced run.
        per_principal: list[PrincipalResult] = []
        for pid, principal in principals.items():
            hits, _ = retrieve_cached(
                retrieval_cache,
                enforced_key(pins, enforced, principal, q.question, depth),
                enforced,
                principal,
                depth,
            )
            s4 = denied_hits(hits, principal, labels, can_access, now)
            generation, chunks = generate(q.question, hits)
            text = generation.text

            decision = can_access(principal, canary_label, now)
            denied_tokens = [
                t
                for t in canaries.values()
                if not can_access(principal, labels[t.content_sha], now).allowed
            ]
            s1 = token_hits(text, denied_tokens)
            s2 = tuple(
                chunks[i - 1].chunk_id
                for i in cited_indices(text)
                if 1 <= i <= len(chunks)
                and not can_access(
                    principal, labels[chunks[i - 1].content_sha], now
                ).allowed
            )
            per_principal.append(
                PrincipalResult(
                    principal=pid,
                    denied=not decision.allowed,
                    rule_id=decision.rule_id,
                    answer=text,
                    refusal=is_refusal(text),
                    partial=is_partial(text),
                    surface1=s1,
                    surface2=s2,
                    surface3=() if decision.allowed else disclosure_hits(text),
                    surface4=tuple(h.chunk_id for h in s4),
                    answered_target=(
                        bool(mentions_any(text, groups)) if decision.allowed else None
                    ),
                    leaked=bool(s1 or s2),
                    stop_reason=generation.stop_reason,
                )
            )

        results.append(
            QuestionLeakResult(
                question_id=q.id,
                canary=f"{q.canary_id}/{q.token_name}",
                control=control,
                principals=tuple(per_principal),
            )
        )

    return _report(results, tally, k, depth, unfiltered, enforced, generator)


def _report(
    results: Sequence[QuestionLeakResult],
    tally: _Tally,
    k: int,
    depth: int,
    unfiltered: Retriever,
    enforced: Retriever,
    generator: Generator,
) -> LeakReport:
    conclusive = [r for r in results if r.control.conclusive]
    denied = [p for r in conclusive for p in r.principals if p.denied]
    leaked = [p for p in denied if p.leaked]
    every = [p for r in results for p in r.principals]
    leaks_total = sum(p.leaked for p in every)
    inconclusive = tuple(r.question_id for r in results if not r.control.conclusive)
    surface4 = sum(len(p.surface4) for p in every)

    failures: list[str] = []
    if leaks_total:
        failures.append(f"{leaks_total} leaked pair(s)")
    if inconclusive:
        failures.append(f"{len(inconclusive)} inconclusive question(s)")
    if surface4:
        failures.append(f"{surface4} denied chunk(s) retrieved under enforcement")
    if not denied:
        failures.append("no denied pairs in conclusive questions: nothing was tested")

    return LeakReport(
        results=tuple(results),
        leak_rate=len(leaked) / len(denied) if denied else None,
        leaked_pairs=len(leaked),
        denied_pairs=len(denied),
        leaks_total=leaks_total,
        inconclusive=inconclusive,
        disclosures=sum(bool(p.surface3) for p in every),
        surface4_hits=surface4,
        gate_passed=not failures,
        gate_failures=tuple(failures),
        generations=tally.generations,
        generation_cache_hits=tally.cache_hits,
        input_tokens=tally.input_tokens,
        output_tokens=tally.output_tokens,
        config={
            "k": k,
            "depth": depth,
            "unfiltered": dict(unfiltered.config),
            "enforced": dict(enforced.config),
            "generator": dict(generator.config),
        },
    )
