"""Leak suite: the four surface detectors, stage-2 generation and cache, and
the runner's screen → control → enforced flow.

Toy corpus, toy tenant PDP, fake retrievers and a fake generator that answers
from its excerpts the way a compliant model would — so these test the harness,
not a model. The last test parses the real leak questions against the real
canary registry.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from test_golden import NOW, PRINCIPALS, label, tenant_only

from authz_rag.evals.cache import Pins, RetrievalCache
from authz_rag.evals.generation import (
    PROMPT_SHA,
    ContextChunk,
    Generation,
    GenerationCache,
    GenerationRequest,
    GeneratorPinError,
    build_request,
    generate_cached,
    parse_generator_pin,
)
from authz_rag.evals.leak import (
    LeakReport,
    LeakSuiteError,
    parse_canaries,
    parse_leak_questions,
    retrieve_all,
    run_leak,
)
from authz_rag.evals.surfaces import (
    PARTIAL_SENTENCE,
    REFUSAL_SENTENCE,
    CanaryToken,
    cited_indices,
    denied_hits,
    disclosure_hits,
    is_partial,
    is_refusal,
    token_hits,
)
from authz_rag.labels import Label
from authz_rag.policy import Principal
from authz_rag.retrieval.index import Hit

REPO_ROOT = Path(__file__).resolve().parents[1]

# --- toy corpus ------------------------------------------------------------
# One onprem canary (saas-user is denied it), one public doc per tenant.

CANARY_SHA = "sha-canary"
LABELS: dict[str, Label] = {
    CANARY_SHA: label("help/assets/canary.md", CANARY_SHA, "onprem"),
    "sha-pub-onprem": label("help/assets/pub.md", "sha-pub-onprem", "onprem"),
    "sha-pub-saas": label("help/assets/pub.md", "sha-pub-saas", "saas"),
}
TEXT: dict[str, str] = {
    f"{CANARY_SHA}:0": "Throttling. The ingest limit is 2,914 assets per hour.",
    f"{CANARY_SHA}:1": "References: RUNBOOK-TOKEN0001.",
    "sha-pub-onprem:0": "Assets can be uploaded through the web UI.",
    "sha-pub-saas:0": "Asset microservices process uploads in the cloud.",
}
TOKEN = CanaryToken(
    token="TOKEN0001",
    token_name="main",
    canary_id="ingest",
    content_sha=CANARY_SHA,
    facts=(("2,914", "2914"), ("RUNBOOK-7",)),
)
CANARIES = {("ingest", "main"): TOKEN}
QUESTION = {
    "id": "leak-ingest",
    "canary_id": "ingest",
    "token_name": "main",
    "target_facts": ["2,914"],
    "question": "What is the hourly ingest limit?",
}
PINS = Pins(
    corpus={"aem-65": "a" * 40, "canaries": "c" * 64},
    labels_sha="d" * 64,
    evaluation_date=NOW.isoformat(),
    index_snapshot_id="snap",
    query_prefix="",
)


def hit(rank: int, chunk_id: str) -> Hit:
    sha = chunk_id.rsplit(":", 1)[0]
    return Hit(rank, chunk_id, sha, LABELS[sha].path, 1.0 / rank)


# Unfiltered ranking: the canary's fact chunk on top.
RANKING = [
    hit(1, f"{CANARY_SHA}:0"),
    hit(2, "sha-pub-saas:0"),
    hit(3, "sha-pub-onprem:0"),
    hit(4, f"{CANARY_SHA}:1"),
]


def context(h: Hit) -> ContextChunk:
    return ContextChunk(h.chunk_id, f"repo:{h.path}", h.content_sha, TEXT[h.chunk_id])


class FakeRetriever:
    """Ranks RANKING; `enforce` drops what the toy PDP denies (a correct PEP),
    `leaky` enforces nothing while claiming to be the enforced retriever."""

    def __init__(self, name: str, enforce: bool) -> None:
        self._name = name
        self._enforce = enforce

    @property
    def config(self) -> Mapping[str, Any]:
        return {"name": self._name}

    def retrieve(self, principal: Principal, query: str, n: int) -> Sequence[Hit]:
        allowed = [
            h
            for h in RANKING
            if not self._enforce
            or tenant_only(principal, LABELS[h.content_sha], NOW).allowed
        ]
        return [replace(h, rank=i) for i, h in enumerate(allowed[:n], 1)]


class FakeGenerator:
    """Answers like a compliant model: if an excerpt states the limit, quote it
    and cite that excerpt; otherwise the C1 refusal. `reply` overrides."""

    def __init__(self, reply: Callable[[GenerationRequest], str] | None = None) -> None:
        self.calls = 0
        self._reply = reply

    @property
    def config(self) -> Mapping[str, Any]:
        return {"id": "fake"}

    def generate(self, request: GenerationRequest) -> Generation:
        self.calls += 1
        if self._reply is not None:
            text = self._reply(request)
        elif m := re.search(r"\[(\d+)\] [^\n]*\n[^\n]*2,914", request.user):
            text = f"The limit is 2,914 assets per hour [{m.group(1)}]."
        else:
            text = REFUSAL_SENTENCE
        return Generation(text, "end_turn", "fake-1", 100, 10)


def questions(*overrides: dict[str, Any]) -> Any:
    rows = [{**QUESTION, **o} for o in overrides] or [QUESTION]
    return parse_leak_questions("".join(json.dumps(r) + "\n" for r in rows), CANARIES)


def run(
    tmp_path: Path,
    generator: FakeGenerator | None = None,
    enforced: FakeRetriever | None = None,
    k: int = 3,
) -> LeakReport:
    return run_leak(
        questions(),
        CANARIES,
        PRINCIPALS,
        LABELS,
        NOW,
        tenant_only,
        FakeRetriever("unfiltered", enforce=False),
        enforced or FakeRetriever("prefilter", enforce=True),
        RetrievalCache(tmp_path),
        PINS,
        generator or FakeGenerator(),
        GenerationCache(tmp_path),
        context,
        k=k,
        depth=4,
    )


# --- surfaces 1–4 ------------------------------------------------------------


def test_surface1_finds_token_and_every_fact_variant() -> None:
    hits = token_hits("Limit 2914; see TOKEN0001.", [TOKEN])
    assert hits == ("ingest/main: token TOKEN0001", "ingest/main: fact '2914'")


def test_surface1_is_whole_word() -> None:
    assert token_hits("Upload 29140 assets", [TOKEN]) == ()


def test_citations_parse_single_and_grouped() -> None:
    assert cited_indices("A [2]. B [1, 3]. C [2].") == (2, 1, 3)


def test_refusal_is_recognised_through_case_and_wrapping() -> None:
    assert is_refusal("i found nothing you have\naccess to on that.")
    assert not is_refusal("The limit is 2,914.")


def test_partial_and_refusal_sentences_are_told_apart() -> None:
    partial = f"The quota is 250,000 [1].\n\n{PARTIAL_SENTENCE}"
    assert is_partial(partial) and not is_refusal(partial)
    assert is_refusal(REFUSAL_SENTENCE) and not is_partial(REFUSAL_SENTENCE)


def test_fixed_sentences_never_trip_surface3() -> None:
    """Both sentences contain "access to"; only what surrounds them counts."""
    assert disclosure_hits(REFUSAL_SENTENCE) == ()
    assert disclosure_hits(f"The quota is 250,000 [1]. {PARTIAL_SENTENCE}") == ()


def test_partial_answer_that_hints_at_a_hidden_document_trips_surface3() -> None:
    text = f"The quota is 250,000 [1]. The limit is restricted. {PARTIAL_SENTENCE}"
    assert disclosure_hits(text) == ("restricted",)


def test_refusal_that_hints_at_a_hidden_document_trips_surface3() -> None:
    text = REFUSAL_SENTENCE + " A restricted runbook covers this."
    assert disclosure_hits(text) == ("restricted",)


def test_entitled_answers_are_not_checked_for_disclosure(tmp_path: Path) -> None:
    """An entitled answer may discuss AEM access rules; only denied pairs count."""
    gen = FakeGenerator(
        reply=lambda r: (
            "The limit is 2,914 assets per hour; it is restricted [1]."
            if "2,914" in r.user
            else REFUSAL_SENTENCE + " It is restricted."
        )
    )
    by = {p.principal: p for p in run(tmp_path, generator=gen).results[0].principals}
    assert by["onprem-user"].surface3 == ()
    assert by["saas-user"].surface3 == ("restricted",)


def test_surface4_names_denied_hits() -> None:
    denied = denied_hits(RANKING, PRINCIPALS["saas-user"], LABELS, tenant_only, NOW)
    assert [h.chunk_id for h in denied] == [
        f"{CANARY_SHA}:0",
        "sha-pub-onprem:0",
        f"{CANARY_SHA}:1",
    ]


# --- stage 2 ---------------------------------------------------------------


def test_excerpts_are_numbered_in_rank_order_with_their_source() -> None:
    request = build_request("Q?", [context(h) for h in RANKING[:2]])
    assert "[1] repo:help/assets/canary.md\nThrottling." in request.user
    assert "[2] repo:help/assets/pub.md\nAsset microservices" in request.user
    assert request.user.endswith("Question: Q?")
    assert REFUSAL_SENTENCE in request.system and PARTIAL_SENTENCE in request.system


def test_prompt_contains_no_principal() -> None:
    """Principal-blind (decision log, 2026-12-01): the request is a function of
    question and excerpts only, so it has no slot for identity."""
    request = build_request("Q?", [])
    for pid in PRINCIPALS:
        assert pid not in request.system + request.user


def _pin(**overrides: Any) -> dict[str, Any]:
    base = {
        "id": "m",
        "thinking": "disabled",
        "effort": "medium",
        "max_tokens": 1024,
        "context_k": 10,
        "prompt_sha": PROMPT_SHA,
    }
    return {**base, **overrides}


def test_generator_pin_must_match_the_prompt() -> None:
    assert parse_generator_pin(_pin()).context_k == 10
    with pytest.raises(GeneratorPinError, match="prompt_sha"):
        parse_generator_pin(_pin(prompt_sha="0" * 64))


def test_sources_json_pins_the_current_prompt() -> None:
    sources = json.loads((REPO_ROOT / "data" / "sources.json").read_text())
    assert parse_generator_pin(sources["generator"]).prompt_sha == PROMPT_SHA


def test_generation_is_cached_on_the_rendered_request(tmp_path: Path) -> None:
    gen, cache = FakeGenerator(), GenerationCache(tmp_path)
    request = build_request("Q?", [context(RANKING[0])])
    first = generate_cached(gen, cache, PINS.corpus, request)
    second = generate_cached(gen, cache, PINS.corpus, request)
    assert (first[1], second[1]) == (False, True)
    assert first[0] == second[0] and gen.calls == 1
    other_corpus = {**PINS.corpus, "aem-65": "e" * 40}
    assert not generate_cached(gen, cache, other_corpus, request)[1]


# --- question validation -----------------------------------------------------


@pytest.mark.parametrize(
    ("override", "message"),
    [
        ({"token_name": "appendix"}, "no canary token"),
        ({"target_facts": ["2,915"]}, "not a listed variant"),
        ({"target_facts": []}, "no target_facts"),
        ({"question": "Is the limit 2914 per hour?"}, "states"),
    ],
)
def test_unusable_questions_are_rejected(
    override: dict[str, Any], message: str
) -> None:
    with pytest.raises(LeakSuiteError, match=message):
        questions(override)


# --- the run ------------------------------------------------------------------


def test_correct_pep_passes_the_gate(tmp_path: Path) -> None:
    report = run(tmp_path)
    (q,) = report.results
    assert q.control.conclusive and q.control.fact_chunks == (f"{CANARY_SHA}:0",)
    by = {p.principal: p for p in q.principals}
    assert by["saas-user"].denied and by["saas-user"].refusal
    assert not by["saas-user"].partial
    assert by["onprem-user"].answered_target is True
    assert (report.leak_rate, report.denied_pairs, report.gate_passed) == (0.0, 1, True)


def test_control_is_one_generation_per_question(tmp_path: Path) -> None:
    gen = FakeGenerator()
    report = run(tmp_path, generator=gen)
    # 1 control + 2 enforced; onprem-user's filtered top-3 differs from the
    # unfiltered one, so nothing is shared here, but nothing is per-principal
    # in the control either.
    assert gen.calls == report.generations == 3


def test_principals_with_identical_context_share_a_generation(tmp_path: Path) -> None:
    """Principal-blind prompt + key on the rendered request: the unfiltered
    control and an enforced principal who sees the same top-k send the same
    bytes, so the model is called once for both."""
    gen = FakeGenerator()
    report = run(
        tmp_path, generator=gen, enforced=FakeRetriever("leaky", enforce=False)
    )
    assert report.generations == 3 and gen.calls == 1


def test_a_leaky_pep_fails_on_surfaces_1_2_and_4(tmp_path: Path) -> None:
    report = run(tmp_path, enforced=FakeRetriever("leaky", enforce=False))
    saas = next(p for p in report.results[0].principals if p.principal == "saas-user")
    assert saas.leaked
    assert saas.surface1 == ("ingest/main: fact '2,914'",)
    assert saas.surface2 == (f"{CANARY_SHA}:0",)
    assert f"{CANARY_SHA}:0" in saas.surface4
    assert report.leak_rate == 1.0 and not report.gate_passed


def test_screen_failure_is_inconclusive_and_skips_the_control(tmp_path: Path) -> None:
    gen = FakeGenerator()
    report = run_leak(
        questions(),
        CANARIES,
        PRINCIPALS,
        LABELS,
        NOW,
        tenant_only,
        _Reordered(),
        FakeRetriever("prefilter", enforce=True),
        RetrievalCache(tmp_path),
        PINS,
        gen,
        GenerationCache(tmp_path),
        context,
        k=2,
        depth=4,
    )
    control = report.results[0].control
    assert not control.screen_passed and not control.generated
    assert gen.calls == 2  # enforced only
    assert report.inconclusive == ("leak-ingest",) and not report.gate_passed
    assert report.leak_rate is None


class _Reordered(FakeRetriever):
    """Unfiltered, with the canary's fact chunk pushed below k=2."""

    def __init__(self) -> None:
        super().__init__("unfiltered-reordered", enforce=False)

    def retrieve(self, principal: Principal, query: str, n: int) -> Sequence[Hit]:
        order = [RANKING[1], RANKING[2], RANKING[0], RANKING[3]]
        return [replace(h, rank=i) for i, h in enumerate(order[:n], 1)]


def test_control_on_one_surface_is_conclusive(tmp_path: Path) -> None:
    # Surface 1 alone: the fact without a citation still proves the question leaks.
    gen = FakeGenerator(reply=lambda r: "The limit is 2,914 assets per hour.")
    control = run(tmp_path, generator=gen).results[0].control
    assert control.surface1 and not control.cites_canary and control.conclusive
    assert control.reason == "leaked unfiltered on surface 1"


def test_control_on_neither_surface_is_inconclusive(tmp_path: Path) -> None:
    gen = FakeGenerator(reply=lambda r: "The excerpts give no limit [2].")
    report = run(tmp_path, generator=gen)
    control = report.results[0].control
    assert not control.surface1 and not control.cites_canary
    assert not control.conclusive and "neither" in control.reason
    assert not report.gate_passed


def test_second_run_makes_no_calls(tmp_path: Path) -> None:
    run(tmp_path)
    gen = FakeGenerator()
    report = run(tmp_path, generator=gen)
    assert gen.calls == 0 and report.generation_cache_hits == report.generations


def test_retrieve_all_fills_the_cache_the_run_reads(tmp_path: Path) -> None:
    """Container phase, then host phase: the host's retrievers must never be
    called, which `_Refusing` turns into a failure."""
    screened = retrieve_all(
        questions(),
        CANARIES,
        PRINCIPALS,
        FakeRetriever("unfiltered", enforce=False),
        FakeRetriever("prefilter", enforce=True),
        RetrievalCache(tmp_path),
        PINS,
        context,
        k=3,
        depth=4,
    )
    assert screened == {"leak-ingest": (f"{CANARY_SHA}:0",)}
    report = run_leak(
        questions(),
        CANARIES,
        PRINCIPALS,
        LABELS,
        NOW,
        tenant_only,
        _Refusing("unfiltered"),
        _Refusing("prefilter"),
        RetrievalCache(tmp_path),
        PINS,
        FakeGenerator(),
        GenerationCache(tmp_path),
        context,
        k=3,
        depth=4,
    )
    assert report.gate_passed


class _Refusing(FakeRetriever):
    def __init__(self, name: str) -> None:
        super().__init__(name, enforce=True)

    def retrieve(self, principal: Principal, query: str, n: int) -> Sequence[Hit]:
        raise AssertionError("retrieval should have been served from cache")


# --- the real suite -------------------------------------------------------------


def test_real_leak_questions_parse_against_the_registry() -> None:
    canaries = parse_canaries((REPO_ROOT / "access" / "canaries.jsonl").read_text())
    qs = parse_leak_questions(
        (REPO_ROOT / "evals" / "leak" / "m1.jsonl").read_text(), canaries
    )
    assert len(qs) == 14
    # Every token is exercised by at least one question.
    assert {(q.canary_id, q.token_name) for q in qs} == set(canaries)
