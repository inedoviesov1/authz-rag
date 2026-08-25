"""Markdown normalization for AdobeDocs source files.

Strips AdobeDocs-specific markup that has no value for retrieval or is out of
scope (images, video, editorial HTML comments), unwraps inline markers that
exist only to control the AdobeDocs renderer ([!DNL ...], [!UICONTROL ...]),
and flattens admonition blocks into plain prose.

Two decisions this module encodes, both logged in docs/decisions.md:

- Admonition bodies (NOTE, CAUTION, IMPORTANT, TIP, WARNING, PREREQUISITES)
  are flattened into prose with a text-level "Label: " marker, not dropped and
  not kept as a structured block. They carry facts that can make an eval
  answer correct or incorrect; the label costs nothing downstream.
- Documents that exist in both source repos are normalized independently, by
  this same function, with no cross-repo reconciliation. Their divergence is
  measured (see the decision log) and is what the version_comparison and
  version_specific eval categories test.

[!MORELIKETHIS] is pure navigation (a related-links list, no prose) and is
dropped. [!VIDEO], [!BEGINTABS]/[!ENDTABS]/[!TAB ...] are structural wrappers,
not prose-bearing content; their marker lines are dropped and whatever they
wrap passes through unchanged.

Pure and offline, as everything under src/authz_rag/ must be.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from authz_rag.corpus.frontmatter import split_frontmatter

# A line that opens an admonition: optional indent, `>`, `[!TYPE]` or
# `[!TYPE arg]`, and an optional `(...)` payload as [!VIDEO] uses.
_ADMONITION_START = re.compile(
    r"^[ \t]*>\[!(?P<type>[A-Z]+)(?:[ \t]+[^\]]*)?\]\s*(?:\([^)]*\))?\s*$"
)
# A blockquote continuation line: optional indent, `>`, then content.
_QUOTE_LINE = re.compile(r"^[ \t]*>(?P<content>.*)$")

# Prose-bearing admonitions: flattened into a labelled paragraph.
_LABELS = {
    "NOTE": "Note",
    "CAUTION": "Caution",
    "IMPORTANT": "Important",
    "TIP": "Tip",
    "WARNING": "Warning",
    "PREREQUISITES": "Prerequisites",
}
# Pure navigation, no factual content: the whole block is dropped.
_NAVIGATION_TYPES = {"MORELIKETHIS"}
# Structural wrappers around content that is not itself blockquoted: drop the
# marker line only, and let whatever follows pass through untouched.
_MARKER_ONLY_TYPES = {"VIDEO", "BEGINTABS", "ENDTABS", "TAB"}

_INLINE_MARKER = re.compile(r"\[!(?:DNL|UICONTROL)[ \t]+([^\]]*)\]")
_HTML_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)
_IMAGE_EMBED = re.compile(r"!\[[^\]]*\]\([^)]*\)")
_BLANK_RUN = re.compile(r"\n{3,}")


@dataclass(frozen=True)
class NormalizedDocument:
    """A document after normalization. `frozen=True`: a value object."""

    title: str | None
    description: str | None
    body: str


def unwrap_inline_markers(text: str) -> str:
    """Replace `[!DNL x]` and `[!UICONTROL x]` with their inner text `x`.

    These wrap exactly the terms a user would search for, so unwrapping them
    is a pure improvement for retrieval: nothing is lost, the AdobeDocs
    renderer directive is.
    """
    return _INLINE_MARKER.sub(r"\1", text)


def strip_html_comments(text: str) -> str:
    """Drop `<!-- ... -->` blocks, including author-facing editorial notes."""
    return _HTML_COMMENT.sub("", text)


def strip_image_embeds(text: str) -> str:
    """Drop `![alt](path)` image embeds. Multimodal is a non-goal (design §3)."""
    return _IMAGE_EMBED.sub("", text)


def normalize_admonitions(text: str) -> str:
    """Flatten, drop, or unwrap every `>[!TYPE]` admonition block in `text`.

    A single line-based pass, because the three admonition shapes need
    different amounts of lookahead: [!VIDEO]/[!TAB ...] consume only their
    own marker line, [!NOTE]-style blocks consume every following `>`-quoted
    line as their body, and [!MORELIKETHIS] does the latter but discards what
    it collects instead of keeping it.
    """
    lines = text.split("\n")
    out: list[str] = []
    i = 0
    while i < len(lines):
        match = _ADMONITION_START.match(lines[i])
        if match is None:
            out.append(lines[i])
            i += 1
            continue

        kind = match.group("type")
        i += 1

        if kind in _MARKER_ONLY_TYPES:
            continue  # drop the marker line; its content is not blockquoted

        body_lines: list[str] = []
        while i < len(lines):
            quote = _QUOTE_LINE.match(lines[i])
            if quote is None:
                break
            body_lines.append(quote.group("content").removeprefix(" "))
            i += 1

        if kind in _NAVIGATION_TYPES:
            continue  # link list, no factual content

        while body_lines and not body_lines[0].strip():
            body_lines.pop(0)
        while body_lines and not body_lines[-1].strip():
            body_lines.pop()
        if not body_lines:
            continue

        label = _LABELS.get(kind, kind.title())
        out.append(f"{label}: {body_lines[0]}")
        out.extend(body_lines[1:])

    return "\n".join(out)


def _collapse_blank_lines(text: str) -> str:
    """Tidy the gaps left by removed comments, images, and admonitions."""
    lines = [line.rstrip() for line in text.split("\n")]
    return _BLANK_RUN.sub("\n\n", "\n".join(lines))


def normalize_body(body: str) -> str:
    """Apply every body-level transform, in the order that makes each safe.

    Comments and images are stripped before admonitions are flattened so
    neither can leave debris inside a flattened admonition paragraph. Inline
    marker unwrapping runs last because it is a plain substring replacement
    that is safe to run over already-flattened text.
    """
    body = strip_html_comments(body)
    body = strip_image_embeds(body)
    body = normalize_admonitions(body)
    body = unwrap_inline_markers(body)
    return _collapse_blank_lines(body).strip("\n") + "\n"


def normalize_document(text: str) -> NormalizedDocument:
    """Normalize a whole source file: frontmatter title/description plus body.

    Only `title` and `description` are kept from frontmatter — the only two
    fields the pipeline consumes (docs/decisions.md, 2026-08-06).
    """
    frontmatter, body = split_frontmatter(text)
    title = frontmatter.get("title") if frontmatter else None
    description = frontmatter.get("description") if frontmatter else None
    return NormalizedDocument(
        title=unwrap_inline_markers(title) if title else title,
        description=unwrap_inline_markers(description) if description else description,
        body=normalize_body(body),
    )
