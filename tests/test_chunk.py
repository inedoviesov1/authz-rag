"""Tests for the heading-aware chunker.

Most tests use a word counter (`_words`) so budgets are easy to reason about.
The corpus-wide tests at the bottom use the real bge tokenizer and the real
corpus, and skip if either is missing.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from authz_rag.corpus.chunk import (
    Chunk,
    ChunkError,
    chunk_document,
    clean_for_embedding,
    context_line,
    load_token_counter,
    split_blocks,
    split_sections,
)
from authz_rag.corpus.normalize import NormalizedDocument, normalize_document
from authz_rag.retrieval.embedding import model_dir, parse_embedding_config

REPO_ROOT = Path(__file__).resolve().parents[1]
SHA = "c" * 64


def _words(text: str) -> int:
    """Stand-in tokenizer: one token per word, plus 2 for [CLS] and [SEP]."""
    return len(text.split()) + 2


def _chunks(body: str, max_tokens: int = 512, title: str | None = "Doc") -> list[Chunk]:
    doc = NormalizedDocument(title=title, description=None, body=body)
    return chunk_document(SHA, "help/assets/doc.md", doc, _words, max_tokens)


# --- sections --------------------------------------------------------------


def test_splits_on_every_heading_and_tracks_the_path() -> None:
    body = "# Doc\n\nintro\n\n## A\n\na\n\n### A1\n\na1\n\n## B\n\nb\n"
    paths = [s.heading_path for s in split_sections(body)]
    assert paths == [("Doc",), ("Doc", "A"), ("Doc", "A", "A1"), ("Doc", "B")]


def test_heading_only_section_produces_no_chunk() -> None:
    body = "## A\n\n### A1\n\ntext\n"
    assert [s.heading_path for s in split_sections(body)] == [("A", "A1")]


def test_content_before_the_first_heading_is_kept() -> None:
    assert split_sections("preamble\n\n## A\n\na\n")[0].heading_path == ()


def test_hash_inside_fenced_code_is_not_a_heading() -> None:
    body = "## A\n\n```bash\n# a shell comment\necho hi\n```\n"
    sections = split_sections(body)
    assert len(sections) == 1
    assert "# a shell comment" in sections[0].body


def test_anchor_ids_and_links_are_cleaned_from_heading_path() -> None:
    body = "## Use [assets](a.md) here {#use-assets}\n\ntext\n"
    assert split_sections(body)[0].heading_path == ("Use assets here",)


# --- blocks ----------------------------------------------------------------


def test_blocks_paragraph_table_code() -> None:
    text = "para one\nstill one\n\n| a | b |\n| --- | --- |\n| 1 | 2 |\n\n```\nx\n\ny\n```\nafter"
    kinds = [b.kind for b in split_blocks(text)]
    assert kinds == ["paragraph", "table", "code", "paragraph"]


# --- embed text ------------------------------------------------------------


def test_clean_for_embedding() -> None:
    assert clean_for_embedding("See [the guide](x.md#y) {#z}") == "See the guide"


def test_context_drops_h1_that_repeats_title() -> None:
    assert context_line("Doc", ("Doc", "A")) == "Doc > A"
    assert context_line("Doc", ("Other", "A")) == "Doc > Other > A"
    assert context_line(None, ("A",)) == "A"


def test_embed_text_has_context_and_clean_text_but_text_stays_raw() -> None:
    (chunk,) = _chunks("## A\n\nSee [guide](g.md).\n")
    assert chunk.embed_text == "Doc > A\n\nSee guide."
    assert chunk.text == "See [guide](g.md)."
    assert chunk.chunk_id == f"{SHA}:0"


# --- oversized sections ----------------------------------------------------

# With context "Doc > A" (3 words) and 2 special tokens, a piece has room for
# max_tokens - 5 words of body.


def test_paragraphs_are_packed_whole_within_budget() -> None:
    paras = [" ".join(f"p{i}w{j}" for j in range(10)) for i in range(5)]
    chunks = _chunks("## A\n\n" + "\n\n".join(paras) + "\n", max_tokens=30)
    assert all(c.tokens <= 30 for c in chunks)
    assert [c.text.count("\n\n") + 1 for c in chunks] == [2, 2, 1]


def test_oversized_paragraph_splits_at_sentences() -> None:
    sentence = " ".join(["word"] * 9) + "."
    chunks = _chunks("## A\n\n" + " ".join([sentence] * 4) + "\n", max_tokens=25)
    assert all(c.tokens <= 25 for c in chunks)
    assert all(c.text.endswith(".") for c in chunks)


def test_oversized_sentence_falls_back_to_words() -> None:
    chunks = _chunks("## A\n\n" + " ".join(["word"] * 50) + "\n", max_tokens=20)
    assert all(c.tokens <= 20 for c in chunks)
    assert sum(c.text.count("word") for c in chunks) == 50


def test_table_splits_between_rows_and_repeats_header() -> None:
    rows = "\n".join(f"| r{i} | v{i} |" for i in range(10))
    chunks = _chunks(f"## A\n\n| k | v |\n| --- | --- |\n{rows}\n", max_tokens=30)
    assert len(chunks) > 1
    assert all(c.text.startswith("| k | v |\n| --- | --- |\n") for c in chunks)
    assert all(c.tokens <= 30 for c in chunks)


def test_oversized_table_row_still_fits_with_header() -> None:
    """Regression: a row split without counting the header overflowed by ~20."""
    long_row = "| " + " ".join(["cell."] * 40) + " |"
    chunks = _chunks(f"## A\n\n| k | v |\n| --- | --- |\n{long_row}\n", max_tokens=25)
    assert all(c.tokens <= 25 for c in chunks)
    assert all(c.text.startswith("| k | v |") for c in chunks)


def test_code_splits_between_lines_and_rewraps_fences() -> None:
    code = "\n".join(f"line {i} a b" for i in range(20))
    chunks = _chunks(f"## A\n\n```bash\n{code}\n```\n", max_tokens=30)
    assert len(chunks) > 1
    assert all(
        c.text.startswith("```bash\n") and c.text.endswith("\n```") for c in chunks
    )
    assert all(c.tokens <= 30 for c in chunks)


def test_unsplittable_word_raises() -> None:
    with pytest.raises(ChunkError):
        _chunks("## A\n\n" + "x" * 10 + " y\n", max_tokens=4)


def test_ordinals_are_document_wide() -> None:
    chunks = _chunks("## A\n\na\n\n## B\n\nb\n")
    assert [c.ordinal for c in chunks] == [0, 1]
    assert [c.chunk_id for c in chunks] == [f"{SHA}:0", f"{SHA}:1"]


# --- real tokenizer, real corpus -------------------------------------------


@pytest.fixture(scope="module")
def corpus_chunks() -> list[Chunk]:
    sources = json.loads(
        (REPO_ROOT / "data" / "sources.json").read_text(encoding="utf-8")
    )
    config = parse_embedding_config(sources["embedding_model"])
    tokenizer_json = model_dir(REPO_ROOT / "data" / "models", config) / "tokenizer.json"
    if not tokenizer_json.is_file():
        pytest.skip("model not fetched; run `docker compose run --rm fetch`")
    manifest = REPO_ROOT / "data" / "corpus_manifest.jsonl"
    raw_dir = REPO_ROOT / "data" / "raw"
    if not raw_dir.is_dir():
        pytest.skip("corpus not fetched")
    count = load_token_counter(tokenizer_json)
    max_tokens = int(sources["chunking"]["max_tokens"])
    chunks: list[Chunk] = []
    for line in manifest.read_text(encoding="utf-8").splitlines():
        entry = json.loads(line)
        doc = normalize_document(
            (raw_dir / entry["repo"] / entry["path"]).read_text("utf-8")
        )
        chunks.extend(
            chunk_document(entry["content_sha"], entry["path"], doc, count, max_tokens)
        )
    return chunks


def test_real_tokenizer_counts_are_not_capped() -> None:
    """tokenizer.json ships with truncation at 512; the counter must disable it."""
    sources = json.loads(
        (REPO_ROOT / "data" / "sources.json").read_text(encoding="utf-8")
    )
    config = parse_embedding_config(sources["embedding_model"])
    tokenizer_json = model_dir(REPO_ROOT / "data" / "models", config) / "tokenizer.json"
    if not tokenizer_json.is_file():
        pytest.skip("model not fetched")
    assert load_token_counter(tokenizer_json)("word " * 1000) > 1000


def test_every_corpus_chunk_fits_the_budget(corpus_chunks: list[Chunk]) -> None:
    assert max(c.tokens for c in corpus_chunks) <= 512


def test_every_document_produces_chunks(corpus_chunks: list[Chunk]) -> None:
    assert len({c.content_sha for c in corpus_chunks}) == 288


def test_chunk_ids_are_unique(corpus_chunks: list[Chunk]) -> None:
    assert len({c.chunk_id for c in corpus_chunks}) == len(corpus_chunks)


def test_mixed_canary_body_and_appendix_never_share_a_chunk(
    corpus_chunks: list[Chunk],
) -> None:
    """Design §5.2: the A4 comparison collapses if they do."""
    canary = [c for c in corpus_chunks if c.path.endswith("asset-review-workflow.md")]
    assert canary
    for c in canary:
        in_appendix = any(h.startswith("Appendix") for h in c.heading_path)
        if not in_appendix:
            assert "Appendix" not in c.text


def test_embed_text_never_carries_the_repo(corpus_chunks: list[Chunk]) -> None:
    """Design §7: provenance stays out of the embedding input."""
    repos = ("aem-65-internal-kb", "aem-cloud-internal-kb", "internal-kb")
    assert not any(r in c.embed_text for c in corpus_chunks for r in repos)
