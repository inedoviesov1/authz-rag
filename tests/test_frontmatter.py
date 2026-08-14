"""Tests for the minimal frontmatter parser.

Cases here are the shapes the parser is expected to survive, not a YAML
conformance suite. When the corpus investigation turns up a shape that breaks
it, the fix is a test here first.
"""

from __future__ import annotations

from authz_rag.corpus.frontmatter import Frontmatter, split_frontmatter, title_of


def test_no_frontmatter_returns_none_and_whole_text() -> None:
    text = "# Just a heading\n\nBody.\n"
    frontmatter, body = split_frontmatter(text)
    assert frontmatter is None
    assert body == text


def test_scalar_fields() -> None:
    text = "---\ntitle: Configure assets\ndescription: How to do it\n---\nBody\n"
    frontmatter, body = split_frontmatter(text)
    assert frontmatter is not None
    assert frontmatter.get("title") == "Configure assets"
    assert frontmatter.get("description") == "How to do it"
    assert body == "Body\n"


def test_quotes_are_stripped() -> None:
    text = "---\ntitle: 'Assets: a guide'\nother: \"quoted\"\n---\n"
    frontmatter, _ = split_frontmatter(text)
    assert frontmatter is not None
    # A colon inside a quoted value must not split the value.
    assert frontmatter.get("title") == "Assets: a guide"
    assert frontmatter.get("other") == "quoted"


def test_unquoted_value_keeps_internal_colon() -> None:
    text = "---\ntitle: Assets: a guide\n---\n"
    frontmatter, _ = split_frontmatter(text)
    assert frontmatter is not None
    assert frontmatter.get("title") == "Assets: a guide"


def test_block_list() -> None:
    text = "---\ntitle: T\nfeature-set:\n  - Experience Manager\n  - Assets\n---\n"
    frontmatter, _ = split_frontmatter(text)
    assert frontmatter is not None
    assert frontmatter.fields["feature-set"] == ["Experience Manager", "Assets"]
    # get() is scalar-only, so a list field reads as None rather than a string.
    assert frontmatter.get("feature-set") is None


def test_empty_value_is_empty_string() -> None:
    text = "---\ntitle:\ndescription: x\n---\n"
    frontmatter, _ = split_frontmatter(text)
    assert frontmatter is not None
    assert frontmatter.fields["title"] == ""


def test_nested_mapping_is_ignored_not_fatal() -> None:
    text = "---\ntitle: T\nnested:\n  key: value\nafter: y\n---\n"
    frontmatter, _ = split_frontmatter(text)
    assert frontmatter is not None
    assert frontmatter.get("title") == "T"
    assert frontmatter.get("after") == "y"


def test_unterminated_fence_is_treated_as_body() -> None:
    text = "---\ntitle: T\n\n# heading\n"
    frontmatter, body = split_frontmatter(text)
    assert frontmatter is None
    assert body == text


def test_horizontal_rule_on_first_line_is_not_frontmatter() -> None:
    text = "-----\n\ntext\n"
    frontmatter, _ = split_frontmatter(text)
    assert frontmatter is None


def test_bom_is_tolerated() -> None:
    text = "﻿---\ntitle: T\n---\nbody\n"
    frontmatter, _ = split_frontmatter(text)
    assert frontmatter is not None
    assert frontmatter.get("title") == "T"


def test_crlf_line_endings() -> None:
    text = "---\r\ntitle: T\r\n---\r\nbody\r\n"
    frontmatter, _ = split_frontmatter(text)
    assert frontmatter is not None
    assert frontmatter.get("title") == "T"


def test_empty_frontmatter_block_is_distinct_from_absent() -> None:
    frontmatter, body = split_frontmatter("---\n---\nbody\n")
    assert frontmatter == Frontmatter(fields={}, raw="")
    assert body == "body\n"


def test_title_of_convenience() -> None:
    assert title_of("---\ntitle: T\n---\n") == "T"
    assert title_of("no frontmatter") is None
