"""Tests for src/authz_rag/labels/.

Unit tests build tiny rule sets by hand, so they run without a corpus. The
corpus-wide tests at the bottom load the real access/label_rules.yaml against
the real manifest and assert the cell counts recorded in docs/decisions.md —
they are the guard that a rules edit cannot silently move the access model out
from under the numbers in the decision log. They skip when data/raw is absent,
since that directory is gitignored and reproduced by scripts/fetch_corpus.py.
"""

from __future__ import annotations

import json
from collections import Counter
from datetime import date
from pathlib import Path

import pytest

from authz_rag.corpus.frontmatter import split_frontmatter
from authz_rag.labels import (
    DocumentFacts,
    LabelError,
    RuleError,
    assign_all,
    assign_label,
    labels_sha,
    load_rules,
    parse_overrides,
    serialize,
)
from authz_rag.labels.rules import _glob_to_regex

REPO_ROOT = Path(__file__).resolve().parents[1]
RAW_DIR = REPO_ROOT / "data" / "raw"
RULES_PATH = REPO_ROOT / "access" / "label_rules.yaml"
MANIFEST_PATH = REPO_ROOT / "data" / "corpus_manifest.jsonl"

MINIMAL = """
tenant:
  from: repo
  map: {aem-65: onprem, aem-cloud-service: saas}
entitlement:
  rules:
    - {rule_id: ent-dm, match: "help/assets/dynamic-media/**", value: dynamic-media}
  default: {rule_id: ent-base, value: assets-base}
classification:
  rules:
    - {rule_id: cls-admin, frontmatter: {role: [Admin]}, value: internal}
  default: {rule_id: cls-public, value: public}
deny_groups: {default: []}
effective_date: {default: null}
"""


def _facts(path: str, repo: str = "aem-65", **frontmatter: str) -> DocumentFacts:
    return DocumentFacts(
        repo=repo,
        path=path,
        content_sha=f"sha-{path}",
        frontmatter=dict(frontmatter),
    )


# --- glob semantics ---------------------------------------------------------


def test_double_star_crosses_slashes_single_star_does_not() -> None:
    """The distinction fnmatch cannot make, and the reason for a custom translator."""
    deep = _glob_to_regex("help/assets/**")
    assert deep.match("help/assets/dynamic-media/video.md")
    assert deep.match("help/assets/video.md")

    flat = _glob_to_regex("help/assets/*.md")
    assert flat.match("help/assets/video.md")
    assert not flat.match("help/assets/dynamic-media/video.md")


def test_glob_escapes_regex_metacharacters() -> None:
    pattern = _glob_to_regex("help/a+b.md")
    assert pattern.match("help/a+b.md")
    assert not pattern.match("help/aab.md")


# --- rule loading and validation --------------------------------------------


def test_loads_the_real_rules_file() -> None:
    ruleset = load_rules(RULES_PATH.read_text(encoding="utf-8"))
    # Four sources, two tenants: each real repo and its canary source map to
    # the same tenant, which is what keeps `tenant` mechanical for canaries
    # rather than hand-assigned (decision log, 2026-09-13).
    assert ruleset.tenant_map == {
        "aem-65": "onprem",
        "aem-65-internal-kb": "onprem",
        "aem-cloud-service": "saas",
        "aem-cloud-internal-kb": "saas",
    }
    assert "ent-dm-onprem" in ruleset.rule_ids()


@pytest.mark.parametrize(
    ("mutation", "expected"),
    [
        ("owner_group: {default: null}\n", "unknown key"),
        (None, None),
    ],
)
def test_unknown_top_level_key_is_rejected(
    mutation: str | None, expected: str | None
) -> None:
    if mutation is None:
        load_rules(MINIMAL)
        return
    with pytest.raises(RuleError, match=expected or ""):
        load_rules(MINIMAL + mutation)


def test_missing_gate_block_is_rejected() -> None:
    text = MINIMAL.replace("deny_groups: {default: []}\n", "")
    with pytest.raises(RuleError, match="missing gate block"):
        load_rules(text)


def test_illegal_gate_value_is_rejected() -> None:
    text = MINIMAL.replace("value: dynamic-media}", "value: assets}")
    with pytest.raises(RuleError, match="not in"):
        load_rules(text)


def test_duplicate_rule_id_is_rejected() -> None:
    text = MINIMAL.replace("rule_id: cls-public", "rule_id: ent-base")
    with pytest.raises(RuleError, match="duplicate rule_id"):
        load_rules(text)


def test_rule_without_a_predicate_is_rejected() -> None:
    """It would match everything and shadow the rest of the list."""
    text = MINIMAL.replace(
        '- {rule_id: ent-dm, match: "help/assets/dynamic-media/**", value: dynamic-media}',
        "- {rule_id: ent-dm, value: dynamic-media}",
    )
    with pytest.raises(RuleError, match="no predicate"):
        load_rules(text)


def test_unknown_rule_key_is_rejected() -> None:
    text = MINIMAL.replace("rule_id: cls-admin,", "rule_id: cls-admin, region: eu,")
    with pytest.raises(RuleError, match="unknown key"):
        load_rules(text)


def test_tenant_needs_a_legal_value_and_no_default() -> None:
    with pytest.raises(RuleError, match="not in"):
        load_rules(MINIMAL.replace("aem-65: onprem", "aem-65: on-premise"))
    with pytest.raises(RuleError, match="unknown key"):
        load_rules(MINIMAL.replace("from: repo", "from: repo\n  default: onprem"))


def test_default_needs_both_rule_id_and_value() -> None:
    text = MINIMAL.replace(
        "default: {rule_id: ent-base, value: assets-base}",
        "default: {value: assets-base}",
    )
    with pytest.raises(RuleError, match="rule_id"):
        load_rules(text)


# --- assignment -------------------------------------------------------------


def test_first_match_wins_then_the_default() -> None:
    ruleset = load_rules(MINIMAL)
    dm = assign_label(ruleset, _facts("help/assets/dynamic-media/video.md"))
    assert (dm.entitlement, dm.label_source.entitlement) == ("dynamic-media", "ent-dm")

    base = assign_label(ruleset, _facts("help/assets/video.md"))
    assert (base.entitlement, base.label_source.entitlement) == (
        "assets-base",
        "ent-base",
    )


def test_tenant_comes_from_the_repo_and_an_unmapped_repo_fails() -> None:
    ruleset = load_rules(MINIMAL)
    assert assign_label(ruleset, _facts("help/assets/a.md")).tenant == "onprem"
    assert (
        assign_label(
            ruleset, _facts("help/assets/a.md", repo="aem-cloud-service")
        ).tenant
        == "saas"
    )
    with pytest.raises(LabelError, match="not in tenant.map"):
        assign_label(ruleset, _facts("help/assets/a.md", repo="aem-forms"))


def test_frontmatter_predicate_matches_any_listed_value() -> None:
    """AdobeDocs writes `role: User, Admin` inline, spacing inconsistent."""
    ruleset = load_rules(MINIMAL)
    for value in ("Admin", "User, Admin", "Admin,User", " Admin "):
        label = assign_label(ruleset, _facts("help/assets/a.md", role=value))
        assert label.classification == "internal", value
    for value in ("User", "Developer", ""):
        label = assign_label(ruleset, _facts("help/assets/a.md", role=value))
        assert label.classification == "public", value


def test_missing_frontmatter_field_falls_to_the_default() -> None:
    ruleset = load_rules(MINIMAL)
    label = assign_label(ruleset, _facts("help/assets/a.md"))
    assert (label.classification, label.label_source.classification) == (
        "public",
        "cls-public",
    )


# --- coverage checks --------------------------------------------------------


def _covering_docs() -> list[DocumentFacts]:
    """One document per rule, so assign_all's coverage checks pass."""
    return [
        _facts("help/assets/dynamic-media/video.md"),
        _facts("help/assets/plain.md"),
        _facts("help/assets/admin.md", role="Admin"),
    ]


def test_assign_all_accepts_a_covering_set() -> None:
    labels = assign_all(load_rules(MINIMAL), _covering_docs())
    assert len(labels) == 3


def test_a_rule_that_matches_nothing_fails_the_build() -> None:
    ruleset = load_rules(MINIMAL)
    docs = [d for d in _covering_docs() if "dynamic-media" not in d.path]
    with pytest.raises(LabelError, match="matched nothing"):
        assign_all(ruleset, docs)


def test_a_path_outside_the_scoped_corpus_fails_the_build() -> None:
    docs = [*_covering_docs(), _facts("help/forms/overview.md")]
    with pytest.raises(LabelError, match="outside help/assets/"):
        assign_all(load_rules(MINIMAL), docs)


def test_duplicate_content_sha_fails_the_build() -> None:
    docs = [*_covering_docs(), _covering_docs()[0]]
    with pytest.raises(LabelError, match="duplicate content_sha"):
        assign_all(load_rules(MINIMAL), docs)


def test_empty_document_set_fails() -> None:
    with pytest.raises(LabelError, match="no documents"):
        assign_all(load_rules(MINIMAL), [])


def test_output_is_sorted_by_tenant_then_path() -> None:
    docs = [*_covering_docs(), _facts("help/assets/aaa.md", repo="aem-cloud-service")]
    labels = assign_all(load_rules(MINIMAL), docs)
    assert [(label.tenant, label.path) for label in labels] == sorted(
        (label.tenant, label.path) for label in labels
    )


# --- overrides --------------------------------------------------------------


def _override_line(**changes: object) -> str:
    record = {
        "path": "help/assets/plain.md",
        "content_sha": "sha-help/assets/plain.md",
        "label": {"classification": "restricted"},
        "label_source": "human:canary neighbour",
    }
    record.update(changes)
    return json.dumps(record)


def test_override_replaces_only_the_named_gates() -> None:
    overrides = parse_overrides(_override_line())
    labels = assign_all(load_rules(MINIMAL), _covering_docs(), overrides)
    plain = next(label for label in labels if label.path == "help/assets/plain.md")

    assert plain.classification == "restricted"
    assert plain.label_source.classification == "human:canary neighbour"
    # Untouched gates keep deciding themselves, and say so.
    assert plain.entitlement == "assets-base"
    assert plain.label_source.entitlement == "ent-base"


def test_override_carries_deny_groups_and_effective_date() -> None:
    line = _override_line(
        label={"deny_groups": ["contractor"], "effective_date": "2027-01-15"}
    )
    labels = assign_all(load_rules(MINIMAL), _covering_docs(), parse_overrides(line))
    plain = next(label for label in labels if label.path == "help/assets/plain.md")
    assert plain.deny_groups == ("contractor",)
    assert plain.effective_date == date(2027, 1, 15)


def test_override_against_a_changed_document_is_rejected() -> None:
    """The content_sha binding is what makes a stale hand label detectable (§5.3)."""
    line = _override_line(content_sha="sha-something-else")
    with pytest.raises(LabelError, match="not in the manifest"):
        assign_all(load_rules(MINIMAL), _covering_docs(), parse_overrides(line))


def test_override_must_declare_human_provenance() -> None:
    with pytest.raises(LabelError, match="human:"):
        parse_overrides(_override_line(label_source="rule:ent-base"))


def test_override_gate_and_value_are_validated() -> None:
    with pytest.raises(LabelError, match="not a gate"):
        parse_overrides(_override_line(label={"region": "eu"}))
    with pytest.raises(LabelError, match="not legal"):
        assign_all(
            load_rules(MINIMAL),
            _covering_docs(),
            parse_overrides(_override_line(label={"classification": "secret"})),
        )


def test_comments_and_blank_lines_are_skipped() -> None:
    assert parse_overrides("# a comment\n\n") == ()


# --- freezing ---------------------------------------------------------------


def test_serialization_is_byte_stable_and_hashes_change_with_content() -> None:
    ruleset = load_rules(MINIMAL)
    first = serialize(assign_all(ruleset, _covering_docs()))
    second = serialize(assign_all(ruleset, list(reversed(_covering_docs()))))
    assert first == second, "record order must not depend on input order"
    assert labels_sha(first) == labels_sha(second)

    changed = serialize(
        assign_all(ruleset, _covering_docs(), parse_overrides(_override_line()))
    )
    assert labels_sha(changed) != labels_sha(first)


def test_serialized_records_match_the_design_shape() -> None:
    text = serialize(assign_all(load_rules(MINIMAL), _covering_docs()))
    record = json.loads(text.splitlines()[0])
    assert list(record) == [
        "path",
        "content_sha",
        "classification",
        "entitlement",
        "tenant",
        "deny_groups",
        "effective_date",
        "label_source",
    ]


# --- the real corpus --------------------------------------------------------


# The two cloned repos. The manifest also holds the staged canary sources
# (decision log, 2026-09-13), which must not move the counts this file pins
# against docs/decisions.md — those numbers describe the real corpus.
REAL_REPOS = frozenset({"aem-65", "aem-cloud-service"})


def _corpus_documents(repos: frozenset[str] | None = None) -> list[DocumentFacts]:
    documents: list[DocumentFacts] = []
    for line in MANIFEST_PATH.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        entry = json.loads(line)
        if repos is not None and entry["repo"] not in repos:
            continue
        source = RAW_DIR / entry["repo"] / entry["path"]
        frontmatter, _ = split_frontmatter(source.read_text(encoding="utf-8"))
        documents.append(
            DocumentFacts(
                repo=entry["repo"],
                path=entry["path"],
                content_sha=entry["content_sha"],
                frontmatter=dict(frontmatter.fields) if frontmatter else {},
            )
        )
    return documents


def _overrides_text(name: str) -> str:
    path = REPO_ROOT / "access" / name
    return path.read_text(encoding="utf-8") if path.exists() else ""


needs_corpus = pytest.mark.skipif(
    not RAW_DIR.exists() or not MANIFEST_PATH.exists(),
    reason="data/raw is gitignored; run scripts/fetch_corpus.py",
)


@needs_corpus
def test_real_rules_reproduce_the_counts_in_the_decision_log() -> None:
    """Guards the numbers in docs/decisions.md against a silent rules edit."""
    labels = assign_all(
        load_rules(RULES_PATH.read_text(encoding="utf-8")),
        _corpus_documents(REAL_REPOS),
    )
    assert len(labels) == 276

    cells = Counter((label.tenant, label.entitlement) for label in labels)
    assert cells[("onprem", "assets-base")] == 87
    assert cells[("onprem", "dynamic-media")] == 50
    assert cells[("onprem", "content-fragments")] == 13
    assert cells[("saas", "assets-base")] == 58
    assert cells[("saas", "dynamic-media")] == 55
    assert cells[("saas", "content-fragments")] == 13

    classifications = Counter(label.classification for label in labels)
    assert classifications == {"internal": 182, "public": 94}


@needs_corpus
def test_content_fragments_is_symmetric_across_tenants() -> None:
    """The fixture the open §6 precedence question needs — see the decision log."""
    labels = assign_all(
        load_rules(RULES_PATH.read_text(encoding="utf-8")), _corpus_documents()
    )
    per_tenant = Counter(
        label.tenant for label in labels if label.entitlement == "content-fragments"
    )
    assert per_tenant["onprem"] == per_tenant["saas"] == 13


@needs_corpus
def test_frozen_file_on_disk_matches_a_fresh_build() -> None:
    """access/labels.jsonl is committed, so it must not drift from the rules."""
    frozen = REPO_ROOT / "access" / "labels.jsonl"
    if not frozen.exists():
        pytest.skip("run scripts/build_labels.py")
    overrides = (
        *parse_overrides(_overrides_text("overrides.jsonl")),
        *parse_overrides(_overrides_text("canary_overrides.jsonl")),
    )
    labels = assign_all(
        load_rules(RULES_PATH.read_text(encoding="utf-8")),
        _corpus_documents(),
        overrides,
    )
    assert frozen.read_text(encoding="utf-8") == serialize(labels)

    sources = json.loads(
        (REPO_ROOT / "data" / "sources.json").read_text(encoding="utf-8")
    )
    assert sources["labels_sha"] == labels_sha(serialize(labels))
