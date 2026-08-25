"""Tests for src/authz_rag/corpus/normalize.py.

Unit tests cover each transform against hand-built fixtures. The corpus-wide
test at the bottom runs every rule against the real pinned files under
data/raw and asserts no `[!TYPE]` marker survives unhandled — the guard
against a future corpus update introducing an admonition type this module
does not yet know about. It skips itself when data/raw is absent, since that
directory is gitignored and reproduced by scripts/fetch_corpus.py.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from authz_rag.corpus.normalize import (
    _ADMONITION_START,
    NormalizedDocument,
    normalize_admonitions,
    normalize_body,
    normalize_document,
    strip_html_comments,
    strip_image_embeds,
    unwrap_inline_markers,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
RAW_DIR = REPO_ROOT / "data" / "raw"
SOURCES_PATH = REPO_ROOT / "data" / "sources.json"


def _scoped_corpus_files() -> list[Path]:
    """Every Markdown file within the scope declared in data/sources.json.

    Mirrors scripts/build_manifest.py's scoping, but only the `/**` shape
    that scope currently uses — the M0 scope is `help/assets/**` in both
    repos. Scanning the whole sparse checkout instead would pull in sections
    like help/mobile that are deliberately out of scope and use admonition
    types this module has no reason to handle yet.
    """
    sources = json.loads(SOURCES_PATH.read_text(encoding="utf-8"))
    files: list[Path] = []
    for entry in sources["corpus"]:
        repo_root = RAW_DIR / entry["id"]
        for pattern in entry["scope"]:
            assert pattern.endswith("/**"), f"unsupported scope pattern: {pattern}"
            base = repo_root / pattern[: -len("/**")]
            if base.is_dir():
                files.extend(base.rglob("*.md"))
    return files


def test_unwrap_dnl() -> None:
    assert unwrap_inline_markers("[!DNL Experience Manager] is great") == (
        "Experience Manager is great"
    )


def test_unwrap_uicontrol() -> None:
    assert unwrap_inline_markers("Click **[!UICONTROL Save & Close]**.") == (
        "Click **Save & Close**."
    )


def test_unwrap_leaves_other_bang_markers_alone() -> None:
    # Admonition markers share the `[!...]` syntax but not the DNL/UICONTROL
    # keyword, so the inline unwrapper must not touch them.
    assert unwrap_inline_markers(">[!NOTE]") == ">[!NOTE]"


def test_strip_html_comments_single_line() -> None:
    assert strip_html_comments("a <!-- drop me --> b") == "a  b"


def test_strip_html_comments_multiline() -> None:
    text = "a\n<!-- TBD:\nmore notes\n-->\nb"
    assert strip_html_comments(text) == "a\n\nb"


def test_strip_image_embeds() -> None:
    text = "before\n![alt text](assets/foo.png)\nafter"
    assert strip_image_embeds(text) == "before\n\nafter"


def test_note_is_flattened_with_label() -> None:
    text = "para\n\n>[!NOTE]\n>\n>You need Read and Modify permissions.\n\nafter"
    result = normalize_admonitions(text)
    assert "Note: You need Read and Modify permissions." in result
    assert "[!NOTE]" not in result
    assert ">" not in result


def test_note_multi_paragraph_preserves_line_breaks() -> None:
    text = ">[!NOTE]\n>\n>First fact.\n>\n>Second fact."
    result = normalize_admonitions(text)
    lines = result.split("\n")
    assert lines[0] == "Note: First fact."
    assert "" in lines  # the paragraph break survives
    assert lines[-1] == "Second fact."


def test_caution_and_tip_get_their_own_labels() -> None:
    assert "Caution: Do not." in normalize_admonitions(">[!CAUTION]\n>\n>Do not.")
    assert "Tip: Use this." in normalize_admonitions(">[!TIP]\n>\n>Use this.")


def test_prerequisites_flattened_like_note() -> None:
    text = ">[!PREREQUISITES]\n>\n>* Requires Edit ACL.\n>* Requires SMTP config."
    result = normalize_admonitions(text)
    assert result == "Prerequisites: * Requires Edit ACL.\n* Requires SMTP config."


def test_morelikethis_is_dropped_entirely() -> None:
    text = "before\n\n>[!MORELIKETHIS]\n>\n>* [Link](https://example.com)\n\nafter"
    result = normalize_admonitions(text)
    assert "MORELIKETHIS" not in result
    assert "Link" not in result
    assert "before" in result and "after" in result


def test_video_marker_dropped_body_untouched() -> None:
    text = "before\n\n>[!VIDEO](https://video.tv.adobe.com/v/1)\n\nafter"
    result = normalize_admonitions(text)
    assert "VIDEO" not in result
    assert "before" in result and "after" in result


def test_tabs_markers_dropped_content_passes_through() -> None:
    text = ">[!BEGINTABS]\n\n>[!TAB First]\n\nsome code content\n\n>[!ENDTABS]\n"
    result = normalize_admonitions(text)
    assert (
        "BEGINTABS" not in result and "ENDTABS" not in result and "[!TAB" not in result
    )
    assert "some code content" in result


def test_indented_admonition_inside_a_list_item() -> None:
    text = "1. Step one.\n\n   >[!NOTE]\n   >\n   >Watch out.\n\n2. Step two."
    result = normalize_admonitions(text)
    assert "Note: Watch out." in result
    assert "Step one." in result and "Step two." in result


def test_normalize_body_collapses_blank_runs_left_by_removals() -> None:
    text = "a\n\n![x](y.png)\n\n\n\nb\n"
    result = normalize_body(text)
    assert "\n\n\n" not in result


def test_normalize_document_keeps_title_and_description_only() -> None:
    text = (
        "---\n"
        "title: [!DNL Experience Manager] Assets\n"
        "description: How to use [!UICONTROL Save]\n"
        "feature: Assets\n"
        "---\n"
        "Body text.\n"
    )
    doc = normalize_document(text)
    assert isinstance(doc, NormalizedDocument)
    assert doc.title == "Experience Manager Assets"
    assert doc.description == "How to use Save"
    assert doc.body == "Body text.\n"


def test_normalize_document_without_frontmatter() -> None:
    doc = normalize_document("# Just a heading\n\nBody.\n")
    assert doc.title is None
    assert doc.description is None
    assert doc.body == "# Just a heading\n\nBody.\n"


# --- corpus-wide coverage check -------------------------------------------

_KNOWN_ADMONITION_TYPES = {
    "NOTE",
    "CAUTION",
    "IMPORTANT",
    "TIP",
    "WARNING",
    "PREREQUISITES",
    "MORELIKETHIS",
    "VIDEO",
    "BEGINTABS",
    "ENDTABS",
    "TAB",
}


def test_no_unhandled_admonition_type_in_the_real_corpus() -> None:
    """Guards against a corpus update introducing a type this module ignores.

    Every `>[!TYPE]` marker in the M0-scoped raw corpus (help/assets/** in
    both repos, per data/sources.json) must be one of the types this module
    knows how to handle. Uses the same `_ADMONITION_START` regex the real
    code matches against, not a looser approximation — a looser regex would
    also flag ordinary blockquote text that happens to start with something
    like `[!DNL ...]`, which is a continuation line, not a new admonition.
    """
    files = _scoped_corpus_files()
    if not files:
        pytest.skip("data/raw not present; run scripts/fetch_corpus.py")

    found: set[str] = set()
    for path in files:
        for line in path.read_text(encoding="utf-8", errors="replace").split("\n"):
            match = _ADMONITION_START.match(line)
            if match:
                found.add(match.group("type"))

    unknown = found - _KNOWN_ADMONITION_TYPES
    assert not unknown, f"unhandled admonition types found in corpus: {unknown}"


def test_normalized_corpus_has_no_surviving_admonition_markers() -> None:
    """After normalize_body, no `>[!TYPE]` marker should remain in any file."""
    files = _scoped_corpus_files()
    if not files:
        pytest.skip("data/raw not present; run scripts/fetch_corpus.py")

    for path in files:
        doc = normalize_document(path.read_text(encoding="utf-8", errors="replace"))
        for line in doc.body.split("\n"):
            assert _ADMONITION_START.match(line) is None, f"{path}: {line!r}"
