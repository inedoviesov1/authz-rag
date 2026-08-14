"""Minimal YAML frontmatter parsing for Markdown documents.

Deliberately not a YAML parser. It handles the subset AdobeDocs actually uses —
top-level scalars and simple block lists — and ignores anything nested. That
keeps the corpus pipeline dependency-free until the corpus investigation shows a
real parser is needed, at which point swapping this out is a contained change.

Pure and offline, as everything under src/authz_rag/ must be.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

FENCE = "---"

# A top-level key: unindented, starts with a letter, then word chars / - / _ / .
_KEY_RE = re.compile(r"^([A-Za-z][\w.\-]*)\s*:\s*(.*)$")
# A block-list item at any indentation: "- value"
_ITEM_RE = re.compile(r"^\s*-\s+(.*)$")


@dataclass(frozen=True)
class Frontmatter:
    """Parsed frontmatter block.

    `frozen=True` makes this immutable — closest Java equivalent is a record.
    `field(default_factory=dict)` is required because a bare `= {}` default
    would be created once at class-definition time and shared by every
    instance; the factory builds a fresh dict per instance instead.
    """

    fields: dict[str, str | list[str]] = field(default_factory=dict)
    raw: str = ""

    def get(self, key: str) -> str | None:
        """Return a scalar field, or None if absent or list-valued."""
        value = self.fields.get(key)
        return value if isinstance(value, str) else None

    def __contains__(self, key: str) -> bool:
        return key in self.fields


def _strip_quotes(value: str) -> str:
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        return value[1:-1]
    return value


def _strip_comment(value: str) -> str:
    """Drop a trailing ` # comment`, but only outside quotes."""
    if value[:1] in "\"'":
        return value
    idx = value.find(" #")
    return value[:idx].rstrip() if idx != -1 else value


def parse_block(block: str) -> dict[str, str | list[str]]:
    """Parse the text between the --- fences into a flat field map."""
    fields: dict[str, str | list[str]] = {}
    lines = block.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i]
        i += 1
        if not line.strip() or line.lstrip().startswith("#"):
            continue

        match = _KEY_RE.match(line)
        if match is None:
            continue  # nested mapping, continuation, or malformed — ignore

        key, rest = match.group(1), match.group(2).strip()
        if rest:
            fields[key] = _strip_quotes(_strip_comment(rest))
            continue

        # Empty value: look ahead for a block list. `i` is already past the
        # key line, so this consumes the following "- item" lines.
        items: list[str] = []
        while i < len(lines):
            item = _ITEM_RE.match(lines[i])
            if item is None:
                break
            items.append(_strip_quotes(item.group(1).strip()))
            i += 1
        fields[key] = items if items else ""

    return fields


def split_frontmatter(text: str) -> tuple[Frontmatter | None, str]:
    """Split a document into (frontmatter, body).

    Returns (None, text) when the document has no frontmatter block, so callers
    can distinguish "no frontmatter" from "empty frontmatter".
    """
    text = text.lstrip("﻿")  # strip a UTF-8 BOM if present
    if not text.startswith(FENCE):
        return None, text

    lines = text.split("\n")
    if lines[0].strip() != FENCE:
        return None, text  # e.g. a "---------" horizontal rule on line 1

    for idx in range(1, len(lines)):
        if lines[idx].strip() == FENCE:
            block = "\n".join(lines[1:idx])
            body = "\n".join(lines[idx + 1 :])
            return Frontmatter(fields=parse_block(block), raw=block), body

    return None, text  # unterminated fence — treat the whole file as body


def title_of(text: str) -> str | None:
    """Convenience: the `title` field of a document's frontmatter, if any."""
    fm, _ = split_frontmatter(text)
    return fm.get("title") if fm else None
