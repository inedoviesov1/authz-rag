"""Heading-aware chunking of normalized documents.

The baseline chunker (decision log, 2026-11-11):

1. Split on every Markdown heading. A heading-only section — one immediately
   followed by a subheading — produces no chunk; its text survives in the
   subheading's `heading_path`. `#` lines inside fenced code are not headings.
2. Never merge sections. The mixed canary's body and appendix are H2 siblings,
   and design §5.2 requires them in different chunks.
3. A section whose embedded string exceeds `max_tokens` is packed from whole
   blocks: paragraphs, tables, fenced code. A block too big on its own is split
   at its natural seams — table rows (header repeated on every piece), code
   lines (fences re-opened on every piece), sentences, then words.
4. No overlap between pieces.

Each chunk carries two strings. `text` is the normalized Markdown, for prompts
and citations. `embed_text` is what the embedder sees: `title > heading path`,
then the text with links reduced to their anchor text and `{#anchor}` ids
dropped. It never contains `repo` (design §7, provenance reaches one layer).
`embed_sha` hashes `embed_text`, so the stage-1 cache key (§11.3) moves when any
change here moves the embedded bytes, whether or not a config value changed.

Token counts come from an injected `TokenCounter`, a plain function. Tests pass
a word counter; `scripts/build_chunks.py` passes the model's own tokenizer from
`load_token_counter`, so the budget is measured in the units the model
truncates in.

Pure and offline: `load_token_counter` reads a local file, nothing more.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Final, Literal

from authz_rag.corpus.normalize import NormalizedDocument

# `Callable[[str], int]` is a function type: takes a str, returns an int. Java
# would declare a single-method interface (ToIntFunction<String>); Python
# passes the function itself, so a lambda or a bound method both qualify.
TokenCounter = Callable[[str], int]

_HEADING: Final = re.compile(r"^(#{1,6})[ \t]+(.+?)[ \t]*$")
_FENCE: Final = re.compile(r"^[ \t]*(```|~~~)")
_TABLE_ROW: Final = re.compile(r"^[ \t]*\|")
_TABLE_SEPARATOR: Final = re.compile(r"^[ \t]*\|?[ \t]*:?-{3,}")
_ANCHOR: Final = re.compile(r"[ \t]*\{#[^}]*\}")
# Not preceded by `!`: image embeds are already stripped by normalization, and
# this must not turn one that slipped through into its alt text.
_LINK: Final = re.compile(r"(?<!!)\[([^\]]*)\]\([^)]*\)")
_SENTENCE_BREAK: Final = re.compile(r"(?<=[.!?])\s+")

BlockKind = Literal["paragraph", "table", "code"]


class ChunkError(ValueError):
    """A piece of text cannot be made to fit the token budget."""


@dataclass(frozen=True)
class Chunk:
    """One retrieval unit. Inherits its access label through `content_sha`
    (document-level labels, decision log 2026-08-31).

    `embed_sha` is not an identity. The same section often appears verbatim in
    both the 6.5 and the Cloud Service repo — 111 such pairs at the 2026-11-11
    pins — giving two chunks with equal `embed_sha` and different tenants.
    Anything keyed by `embed_sha` alone collapses them into one label, so the
    index keys by `chunk_id`. Caching a *vector* by `embed_sha` is fine.
    """

    chunk_id: str
    content_sha: str
    path: str
    ordinal: int
    heading_path: tuple[str, ...]
    text: str
    embed_text: str
    embed_sha: str
    tokens: int


@dataclass(frozen=True)
class _Section:
    heading_path: tuple[str, ...]
    body: str


@dataclass(frozen=True)
class _Block:
    kind: BlockKind
    lines: tuple[str, ...]

    @property
    def text(self) -> str:
        return "\n".join(self.lines)


def clean_for_embedding(text: str) -> str:
    """Links to their anchor text, `{#anchor}` ids removed."""
    return _ANCHOR.sub("", _LINK.sub(r"\1", text))


def load_token_counter(tokenizer_json: Path) -> TokenCounter:
    """The model's own tokenizer as a `TokenCounter`.

    `tokenizers` is Hugging Face's Rust tokenizer library, the same code
    sentence-transformers runs internally, so counts here are the counts the
    model truncates at. Imported here rather than at module top so tests that
    use a fake counter do not need it.

    Counts include the [CLS] and [SEP] the model adds. `tokenizer.json` ships
    with truncation enabled at 512, which would cap every count at 512 and make
    an oversized section look like it fits; `no_truncation()` turns that off.
    """
    from tokenizers import Tokenizer

    tokenizer = Tokenizer.from_file(str(tokenizer_json))
    tokenizer.no_truncation()
    tokenizer.no_padding()
    return lambda text: len(tokenizer.encode(text).ids)


def split_sections(body: str) -> list[_Section]:
    """Cut a normalized body at every heading, tracking the heading path."""
    sections: list[_Section] = []
    # (level, heading text) for each open heading, outermost first. A new
    # heading pops everything at its own level or deeper, which is what makes
    # `## B` after `### A1` a sibling of `## A`, not a child of `### A1`.
    stack: list[tuple[int, str]] = []
    lines: list[str] = []
    fence: str | None = None

    def flush() -> None:
        text = "\n".join(lines).strip("\n")
        if text.strip():
            sections.append(_Section(tuple(h for _, h in stack), text))
        lines.clear()

    for line in body.split("\n"):
        if fence is None and (m := _FENCE.match(line)):
            fence = m.group(1)
        elif fence is not None and line.strip().startswith(fence):
            fence = None
        elif fence is None and (m := _HEADING.match(line)):
            flush()
            level = len(m.group(1))
            while stack and stack[-1][0] >= level:
                stack.pop()
            stack.append((level, clean_for_embedding(m.group(2)).strip()))
            continue  # the heading lives in heading_path, not in the body
        lines.append(line)
    flush()
    return sections


def split_blocks(text: str) -> list[_Block]:
    """Group a section body into paragraphs, tables, and fenced code blocks.

    A fenced block is one block even across blank lines; a table is a run of
    `|` lines. Blank lines separate everything else.
    """
    blocks: list[_Block] = []
    current: list[str] = []
    kind: BlockKind = "paragraph"
    fence: str | None = None

    def flush() -> None:
        if any(line.strip() for line in current):
            blocks.append(_Block(kind, tuple(current)))
        current.clear()

    for line in text.split("\n"):
        if fence is not None:
            current.append(line)
            if line.strip().startswith(fence):
                fence = None
                flush()
            continue
        if m := _FENCE.match(line):
            flush()
            kind, fence = "code", m.group(1)
            current.append(line)
            continue
        is_row = bool(_TABLE_ROW.match(line))
        if current and (is_row != (kind == "table")):
            flush()
        if not line.strip():
            flush()
            continue
        kind = "table" if is_row else "paragraph"
        current.append(line)
    flush()
    return blocks


def _pack(
    units: list[str],
    sep: str,
    fits: Callable[[str], bool],
    oversize: Callable[[str], list[str]],
) -> list[str]:
    """Greedily join `units` with `sep` into the fewest pieces that fit.

    A unit that does not fit even alone is handed to `oversize`, which must
    return pieces that each fit.
    """
    pieces: list[str] = []
    current: list[str] = []
    for unit in units:
        if not fits(unit):
            if current:
                pieces.append(sep.join(current))
                current = []
            pieces.extend(oversize(unit))
        elif current and not fits(sep.join([*current, unit])):
            pieces.append(sep.join(current))
            current = [unit]
        else:
            current.append(unit)
    if current:
        pieces.append(sep.join(current))
    return pieces


def _split_words(text: str, fits: Callable[[str], bool]) -> list[str]:
    def unsplittable(word: str) -> list[str]:
        raise ChunkError(f"a single word exceeds the token budget: {word[:60]!r}")

    return _pack(text.split(), " ", fits, unsplittable)


def _split_prose(text: str, fits: Callable[[str], bool]) -> list[str]:
    sentences = _SENTENCE_BREAK.split(text)
    return _pack(sentences, " ", fits, lambda s: _split_words(s, fits))


def _split_block(block: _Block, fits: Callable[[str], bool]) -> list[str]:
    """Split one block into pieces that each fit, at its natural seams."""
    if fits(block.text):
        return [block.text]

    if block.kind == "table":
        lines = list(block.lines)
        n_header = 2 if len(lines) > 1 and _TABLE_SEPARATOR.match(lines[1]) else 1
        header = "\n".join(lines[:n_header])

        def table_fits(rows: str) -> bool:
            return fits(f"{header}\n{rows}")

        # An oversized row is split against table_fits, not fits: every piece
        # gets the header prepended below, so it must fit with the header.
        rows = _pack(
            lines[n_header:], "\n", table_fits, lambda r: _split_prose(r, table_fits)
        )
        return [f"{header}\n{r}" for r in rows]

    if block.kind == "code":
        lines = list(block.lines)
        opening = lines[0]
        marker = opening.strip()[:3]  # ``` or ~~~; split_blocks opened on it
        closed = len(lines) > 1 and lines[-1].strip().startswith(marker)
        closing = lines[-1] if closed else marker
        inner = lines[1:-1] if closed else lines[1:]

        def code_fits(body: str) -> bool:
            return fits(f"{opening}\n{body}\n{closing}")

        bodies = _pack(inner, "\n", code_fits, lambda ln: _split_words(ln, code_fits))
        return [f"{opening}\n{b}\n{closing}" for b in bodies]

    return _split_prose(block.text, fits)


def context_line(title: str | None, heading_path: tuple[str, ...]) -> str:
    """`Title > H2 > H3`. The H1 usually repeats the title; it is dropped then."""
    parts = list(heading_path)
    clean_title = clean_for_embedding(title).strip() if title else None
    if clean_title and parts and parts[0] == clean_title:
        parts = parts[1:]
    if clean_title:
        parts.insert(0, clean_title)
    return " > ".join(parts)


def _embed_text(context: str, text: str) -> str:
    body = clean_for_embedding(text)
    return f"{context}\n\n{body}" if context else body


def _section_pieces(
    section: _Section, context: str, count: TokenCounter, max_tokens: int
) -> Iterator[str]:
    def fits(text: str) -> bool:
        return count(_embed_text(context, text)) <= max_tokens

    if fits(section.body):
        yield section.body
        return
    if not fits(""):
        raise ChunkError(
            f"heading context alone exceeds {max_tokens} tokens: {context[:80]!r}"
        )
    # `yield from` hands each item of an iterable to our caller in turn, the
    # way a Java method might return a lazy Stream rather than building a List.
    units = [u for b in split_blocks(section.body) for u in _split_block(b, fits)]
    yield from _pack(units, "\n\n", fits, lambda u: [u])


def chunk_document(
    content_sha: str,
    path: str,
    doc: NormalizedDocument,
    count: TokenCounter,
    max_tokens: int,
) -> list[Chunk]:
    """All chunks of one document, in document order."""
    chunks: list[Chunk] = []
    for section in split_sections(doc.body):
        context = context_line(doc.title, section.heading_path)
        for text in _section_pieces(section, context, count, max_tokens):
            embed_text = _embed_text(context, text)
            ordinal = len(chunks)
            chunks.append(
                Chunk(
                    chunk_id=f"{content_sha}:{ordinal}",
                    content_sha=content_sha,
                    path=path,
                    ordinal=ordinal,
                    heading_path=section.heading_path,
                    text=text,
                    embed_text=embed_text,
                    embed_sha=hashlib.sha256(embed_text.encode("utf-8")).hexdigest(),
                    tokens=count(embed_text),
                )
            )
    return chunks
