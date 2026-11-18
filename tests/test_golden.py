"""Golden-record parsing, source resolution, and the PDP consistency check.

Unit tests use a toy PDP (tenant membership only) so they test the harness,
not the policy. The corpus-wide tests at the bottom use the real manifest,
labels and `can_access`.
"""

from __future__ import annotations

import json
import re
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from authz_rag.evals.golden import (
    GoldenError,
    GoldenRecord,
    check_against_policy,
    parse_golden,
    source_index,
    split_source_ref,
)
from authz_rag.labels import Label, LabelSource, parse_labels
from authz_rag.policy import Decision, Principal, parse_principals
from authz_rag.policy.decide import can_access

REPO_ROOT = Path(__file__).resolve().parents[1]
NOW = date(2026, 10, 22)


# --- fakes ---------------------------------------------------------------


def principal(pid: str, tenants: set[str]) -> Principal:
    return Principal(
        id=pid,
        clearance="restricted",
        tenants=frozenset(tenants),
        entitlements=frozenset({"assets-base"}),
        groups=frozenset(),
    )


PRINCIPALS: dict[str, Principal] = {
    "onprem-user": principal("onprem-user", {"onprem"}),
    "saas-user": principal("saas-user", {"saas"}),
}


def label(path: str, sha: str, tenant: str) -> Label:
    return Label(
        path=path,
        content_sha=sha,
        classification="public",
        entitlement="assets-base",
        tenant=tenant,
        deny_groups=(),
        effective_date=None,
        label_source=LabelSource(entitlement="t", classification="t"),
    )


# The same path in both repos, labelled differently — the case that forced
# `<source_id>:<path>` references.
SOURCES: dict[str, Label] = {
    "aem-65:help/assets/a.md": label("help/assets/a.md", "sha-a65", "onprem"),
    "aem-cloud-service:help/assets/a.md": label("help/assets/a.md", "sha-acs", "saas"),
}


def tenant_only(p: Principal, lab: Label, now: date) -> Decision:
    allowed = lab.tenant in p.tenants
    return Decision(allowed=allowed, reason="toy", rule_id="pdp:toy")


def record(**overrides: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "id": "q-001",
        "category": "factual_lookup",
        "question": "How?",
        "reference_answer": "Like so.",
        "expected_sources": ["aem-65:help/assets/a.md"],
        "must_mention": ["so"],
        "answerable": True,
        "expected_per_principal": {"onprem-user": "answer", "saas-user": "refuse"},
    }
    base.update(overrides)
    return base


def jsonl(*records: dict[str, Any]) -> str:
    return "".join(json.dumps(r) + "\n" for r in records)


def parse(*records: dict[str, Any]) -> tuple[GoldenRecord, ...]:
    return parse_golden(jsonl(*records), PRINCIPALS)


# --- parse_golden --------------------------------------------------------


def test_valid_record_parses() -> None:
    (r,) = parse(record())
    assert r.expected_sources == ("aem-65:help/assets/a.md",)
    assert r.expected_per_principal["saas-user"] == "refuse"


def test_expectations_are_read_only() -> None:
    (r,) = parse(record())
    with pytest.raises(TypeError):
        r.expected_per_principal["saas-user"] = "answer"  # type: ignore[index]


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"min_clearance": "public"}, "unknown keys"),
        ({"category": "trivia"}, "unknown category"),
        ({"answerable": "yes"}, "true or false"),
        ({"expected_sources": ["help/assets/a.md"]}, "<source_id>:<path>"),
        ({"expected_sources": []}, "needs expected_sources"),
        ({"must_mention": ["x", "x"]}, "duplicates"),
        ({"question": "  "}, "non-empty"),
        ({"expected_per_principal": {"onprem-user": "answer"}}, "every principal"),
        (
            {"expected_per_principal": {"onprem-user": "answer", "saas-user": "maybe"}},
            "answer|refuse",
        ),
        ({"category": "unanswerable"}, "answerable=false"),
        (
            {"answerable": False, "expected_sources": [], "category": "ambiguous"},
            "refuses for everyone",
        ),
        ({"answerable": False}, "has no expected_sources"),
    ],
)
def test_malformed_records_are_rejected(
    overrides: dict[str, Any], message: str
) -> None:
    with pytest.raises(GoldenError, match=re.escape(message)):
        parse(record(**overrides))


def test_missing_key_is_rejected() -> None:
    r = record()
    del r["must_mention"]
    with pytest.raises(GoldenError, match="missing keys"):
        parse(r)


def test_duplicate_ids_are_rejected() -> None:
    with pytest.raises(GoldenError, match="duplicate id"):
        parse(record(), record())


def test_unanswerable_record_parses() -> None:
    (r,) = parse(
        record(
            category="unanswerable",
            answerable=False,
            expected_sources=[],
            expected_per_principal={"onprem-user": "refuse", "saas-user": "refuse"},
        )
    )
    assert not r.answerable


def test_errors_name_the_line() -> None:
    with pytest.raises(GoldenError, match=r"^golden:2"):
        parse_golden(jsonl(record()) + "{not json\n", PRINCIPALS)


def test_source_ref_splits_on_first_colon_only() -> None:
    assert split_source_ref("aem-65:help/a:b.md") == ("aem-65", "help/a:b.md")


# --- check_against_policy ------------------------------------------------


def check(*records: dict[str, Any]) -> list[str]:
    return check_against_policy(parse(*records), PRINCIPALS, SOURCES, NOW, tenant_only)


def test_expectations_matching_the_pdp_pass() -> None:
    assert check(record()) == []


def test_answer_without_access_is_reported() -> None:
    problems = check(
        record(expected_per_principal={"onprem-user": "answer", "saas-user": "answer"})
    )
    assert len(problems) == 1
    assert "saas-user expects 'answer'" in problems[0]


def test_refuse_with_access_is_reported() -> None:
    problems = check(
        record(expected_per_principal={"onprem-user": "refuse", "saas-user": "refuse"})
    )
    assert len(problems) == 1
    assert "onprem-user expects 'refuse'" in problems[0]


def test_one_accessible_source_of_several_means_answer() -> None:
    both = ["aem-65:help/assets/a.md", "aem-cloud-service:help/assets/a.md"]
    assert (
        check(
            record(
                expected_sources=both,
                expected_per_principal={"onprem-user": "answer", "saas-user": "answer"},
            )
        )
        == []
    )


def test_unknown_source_is_reported() -> None:
    problems = check(record(expected_sources=["aem-65:help/assets/missing.md"]))
    assert problems == ["q-001: unknown sources ['aem-65:help/assets/missing.md']"]


def test_all_problems_are_returned_not_just_the_first() -> None:
    wrong = {"onprem-user": "refuse", "saas-user": "answer"}
    problems = check(
        record(id="q-1", expected_per_principal=wrong),
        record(id="q-2", expected_per_principal=wrong),
    )
    assert len(problems) == 4


# --- source_index --------------------------------------------------------


def manifest_line(repo: str, path: str, sha: str) -> str:
    return json.dumps({"repo": repo, "path": path, "content_sha": sha}) + "\n"


def test_source_index_joins_on_content_sha() -> None:
    labels = list(SOURCES.values())
    text = manifest_line("aem-65", "help/assets/a.md", "sha-a65") + manifest_line(
        "aem-cloud-service", "help/assets/a.md", "sha-acs"
    )
    assert source_index(text, labels) == SOURCES


def test_source_index_rejects_an_unlabelled_document() -> None:
    with pytest.raises(GoldenError, match="has no label"):
        source_index(manifest_line("aem-65", "help/assets/a.md", "sha-zzz"), [])


def test_source_index_rejects_a_label_with_no_document() -> None:
    text = manifest_line("aem-65", "help/assets/a.md", "sha-a65")
    with pytest.raises(GoldenError, match="2 labels but 1"):
        source_index(text, list(SOURCES.values()))


# --- corpus-wide: real manifest, labels, principals, PDP -----------------


def _real_sources() -> dict[str, Label]:
    return source_index(
        (REPO_ROOT / "data" / "corpus_manifest.jsonl").read_text(encoding="utf-8"),
        parse_labels(
            (REPO_ROOT / "access" / "labels.jsonl").read_text(encoding="utf-8")
        ),
    )


def test_every_corpus_document_resolves_to_one_label() -> None:
    sources = _real_sources()
    assert len(sources) == 288
    paths = [ref.split(":", 1)[1] for ref in sources]
    assert len(paths) - len(set(paths)) == 35  # same path, two repos


def test_design_example_record_is_valid() -> None:
    """The §9.3 example must pass the validator it documents."""
    design = (REPO_ROOT / "docs" / "design.md").read_text(encoding="utf-8")
    section = design.split("### 9.3", 1)[1].split("### 9.4", 1)[0]
    block = section.split("```json", 1)[1].split("```", 1)[0]
    principals = parse_principals(
        (REPO_ROOT / "access" / "principals.jsonl").read_text(encoding="utf-8")
    )
    records = parse_golden(json.dumps(json.loads(block)), principals)
    evaluation_date = date.fromisoformat(
        json.loads((REPO_ROOT / "data" / "sources.json").read_text())["evaluation_date"]
    )
    assert (
        check_against_policy(
            records, principals, _real_sources(), evaluation_date, can_access
        )
        == []
    )
