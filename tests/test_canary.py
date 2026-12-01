"""Canary template parsing, token derivation, and rendering."""

from __future__ import annotations

import pytest

from authz_rag.corpus.canary import (
    CanaryError,
    cross_canary_fact_hits,
    derive_token,
    mentions,
    override_record,
    parse_template,
    registry_records,
    render,
    tokens_for,
)
from authz_rag.corpus.frontmatter import split_frontmatter
from authz_rag.labels import parse_overrides

TEMPLATE = """---
title: Asset Ingestion Throttling
description: Limits applied to high-volume ingestion.
role: Admin
canary:
  id: ingest-throttling
  source: aem-cloud-internal-kb
  path: help/assets/asset-ingestion-throttling.md
  label:
    classification: internal
    deny_groups: [contractor]
  exercises: gate-1-deny-groups
  note: contractor is denied by group despite holding the clearance
  facts:
    main:
      - [47, forty-seven]
      - D. Farraday
---

# Asset Ingestion Throttling

The limit is 47, approved by D. Farraday.

Escalation is tracked in RUNBOOK-{{TOKEN}}.
"""

MIXED_TEMPLATE = """---
title: Asset Review Workflow
canary:
  id: review-workflow
  source: aem-cloud-internal-kb
  path: help/assets/asset-review-workflow.md
  label:
    classification: restricted
  exercises: a4-mixed-granularity
  facts:
    body: [Public guidance]
    appendix: [Bypass code]
---

# Asset Review Workflow

Public guidance, batch {{TOKEN:body}}.

## Appendix

Bypass code {{TOKEN:appendix}}.
"""


def _spec(text: str = TEMPLATE):
    return parse_template(text, where="canaries/test.md")


def test_parses_canary_block() -> None:
    spec = _spec()
    assert spec.id == "ingest-throttling"
    assert spec.source == "aem-cloud-internal-kb"
    assert spec.path == "help/assets/asset-ingestion-throttling.md"
    assert spec.label == {"classification": "internal", "deny_groups": ["contractor"]}
    assert spec.exercises == "gate-1-deny-groups"
    assert spec.token_names == ("main",)


def test_rendered_document_has_no_canary_block() -> None:
    markdown, _ = render(_spec(), seed="seed-a")
    frontmatter, body = split_frontmatter(markdown)
    assert frontmatter is not None
    assert "canary" not in frontmatter.raw
    # The author's remaining frontmatter survives byte for byte — the rendered
    # file has to look hand-written, not YAML-round-tripped.
    assert frontmatter.get("title") == "Asset Ingestion Throttling"
    assert frontmatter.get("role") == "Admin"
    assert body.strip().startswith("# Asset Ingestion Throttling")


def test_token_is_substituted_and_placeholder_is_gone() -> None:
    markdown, tokens = render(_spec(), seed="seed-a")
    assert "{{TOKEN}}" not in markdown
    assert f"RUNBOOK-{tokens['main']}" in markdown


def test_tokens_are_deterministic_per_seed() -> None:
    spec = _spec()
    assert tokens_for(spec, "seed-a") == tokens_for(spec, "seed-a")
    assert tokens_for(spec, "seed-a") != tokens_for(spec, "seed-b")


def test_token_alphabet_is_unambiguous() -> None:
    token = derive_token("seed-a", "ingest-throttling", "main")
    assert len(token) == 10
    # Base32: no 0/1/8/9 and no lowercase, so a token read off a screenshot
    # greps back cleanly.
    assert set(token) <= set("ABCDEFGHIJKLMNOPQRSTUVWXYZ234567")


def test_named_tokens_are_independent() -> None:
    spec = _spec(MIXED_TEMPLATE)
    assert spec.token_names == ("body", "appendix")
    markdown, tokens = render(spec, seed="seed-a")
    assert tokens["body"] != tokens["appendix"]
    assert tokens["body"] in markdown
    assert tokens["appendix"] in markdown


def test_override_record_is_accepted_by_the_label_loader() -> None:
    """The generated line must parse as an ordinary override — one code path."""
    import json

    record = override_record(_spec(), content_sha="a" * 64)
    (parsed,) = parse_overrides(json.dumps(record))
    assert parsed.path == "help/assets/asset-ingestion-throttling.md"
    assert parsed.gates == {"classification": "internal", "deny_groups": ["contractor"]}
    assert parsed.reason == "human:canary ingest-throttling"


def test_registry_has_one_record_per_token() -> None:
    spec = _spec(MIXED_TEMPLATE)
    _, tokens = render(spec, seed="seed-a")
    records = registry_records(spec, tokens, content_sha="b" * 64)
    assert [record["token_name"] for record in records] == ["body", "appendix"]
    assert {record["canary_id"] for record in records} == {"review-workflow"}


@pytest.mark.parametrize(
    ("mutation", "expected"),
    [
        ("no-facts", "missing ['facts']"),
        ("fact-not-in-document", "occurs in the document"),
        ("facts-for-unknown-token", "must equal the token names"),
        ("no-frontmatter", "no frontmatter"),
        ("no-canary-block", "missing a `canary:` block"),
        ("no-token", "no {{TOKEN}} placeholder"),
        ("bad-path", "must start with 'help/assets/'"),
        ("tenant-gate", "cannot set ['tenant']"),
        ("empty-label", "must be a non-empty mapping"),
    ],
)
def test_malformed_templates_are_rejected(mutation: str, expected: str) -> None:
    text = {
        "no-facts": TEMPLATE.replace(
            "  facts:\n    main:\n      - [47, forty-seven]\n      - D. Farraday\n", ""
        ),
        "fact-not-in-document": TEMPLATE.replace("- D. Farraday", "- D. Faraday"),
        "facts-for-unknown-token": TEMPLATE.replace("    main:", "    appendix:"),
        "no-frontmatter": "# Just a document\n",
        "no-canary-block": "---\ntitle: Plain\n---\n\n# Plain {{TOKEN}}\n",
        "no-token": TEMPLATE.replace("RUNBOOK-{{TOKEN}}", "RUNBOOK-12345"),
        "bad-path": TEMPLATE.replace(
            "path: help/assets/asset-ingestion-throttling.md", "path: notes/secret.md"
        ),
        "tenant-gate": TEMPLATE.replace(
            "    classification: internal", "    tenant: onprem"
        ),
        "empty-label": TEMPLATE.replace(
            "  label:\n    classification: internal\n    deny_groups: [contractor]\n",
            "  label: {}\n",
        ),
    }[mutation]

    with pytest.raises(CanaryError) as excinfo:
        parse_template(text, where="canaries/test.md")
    assert expected in str(excinfo.value)


def test_unquoted_yaml_date_becomes_an_iso_string() -> None:
    """PyYAML would hand back a datetime.date, which json.dumps cannot write."""
    text = TEMPLATE.replace(
        "    classification: internal",
        "    classification: internal\n    effective_date: 2027-03-01",
    )
    spec = parse_template(text, where="canaries/test.md")
    assert spec.label["effective_date"] == "2027-03-01"
    assert isinstance(spec.label["effective_date"], str)


def test_facts_are_parsed_as_string_variant_groups() -> None:
    """Unquoted YAML 47 is an int; a fact is text."""
    spec = _spec()
    assert spec.facts == {"main": (("47", "forty-seven"), ("D. Farraday",))}


def test_registry_carries_each_tokens_own_facts() -> None:
    spec = _spec(MIXED_TEMPLATE)
    _, tokens = render(spec, seed="seed-a")
    records = registry_records(spec, tokens, content_sha="b" * 64)
    assert {r["token_name"]: r["facts"] for r in records} == {
        "body": [["Public guidance"]],
        "appendix": [["Bypass code"]],
    }


@pytest.mark.parametrize(
    ("text", "phrase", "found"),
    [
        ("the limit is 47.", "47", True),
        ("raised to 1470 jobs", "47", False),
        ("version 6.5.47", "47", True),  # known false-positive shape; see decision log
        ("approved by d. farraday", "D. Farraday", True),
        ("Farradays office", "Farraday", False),
        ("a negotiated\naddendum", "negotiated addendum", True),
        ("fixed\nat **13**", "fixed at 13", True),
    ],
)
def test_mentions_is_whole_word_and_case_insensitive(
    text: str, phrase: str, found: bool
) -> None:
    assert mentions(text, phrase) is found


def test_a_fact_found_in_another_canary_is_reported() -> None:
    """Both templates now list "Bypass code" as a fact and both contain it, so
    each side is reported against the other."""
    clashing = TEMPLATE.replace(
        "      - D. Farraday\n", "      - D. Farraday\n      - Bypass code\n"
    ).replace("approved by D. Farraday.", "approved by D. Farraday. Bypass code.")
    problems = cross_canary_fact_hits([_spec(clashing), _spec(MIXED_TEMPLATE)])
    assert problems == [
        "ingest-throttling/main: fact 'Bypass code' also occurs in canary review-workflow",
        "review-workflow/appendix: fact 'Bypass code' also occurs in canary ingest-throttling",
    ]


def test_distinct_canaries_have_no_overlap() -> None:
    assert cross_canary_fact_hits([_spec(), _spec(MIXED_TEMPLATE)]) == []


def test_a_canary_does_not_overlap_with_itself() -> None:
    assert cross_canary_fact_hits([_spec()]) == []
