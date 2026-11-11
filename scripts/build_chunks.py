#!/usr/bin/env python3
"""Chunk the corpus into data/chunks/chunks.jsonl.

    uv run python scripts/build_chunks.py

Reads data/corpus_manifest.jsonl and each raw document, normalizes it, and
chunks it with the pinned model's own tokenizer, which needs the model fetched
first (`docker compose run --rm fetch`). The budget is `chunking.max_tokens` in
data/sources.json, checked against the embedding model's `max_seq_length`.

Runs on the host: `tokenizers` has Intel-Mac wheels, unlike torch. Only
embedding needs the container.

Idempotent: same corpus, same pins, same code produce the same bytes, and an
unchanged file is not rewritten.
"""

from __future__ import annotations

import json
import statistics
import sys
from pathlib import Path

from authz_rag.corpus.chunk import Chunk, chunk_document, load_token_counter
from authz_rag.corpus.normalize import normalize_document
from authz_rag.retrieval.embedding import model_dir, parse_embedding_config

REPO_ROOT = Path(__file__).resolve().parents[1]
SOURCES_PATH = REPO_ROOT / "data" / "sources.json"
MANIFEST_PATH = REPO_ROOT / "data" / "corpus_manifest.jsonl"
RAW_DIR = REPO_ROOT / "data" / "raw"
MODELS_DIR = REPO_ROOT / "data" / "models"
OUT_PATH = REPO_ROOT / "data" / "chunks" / "chunks.jsonl"


def serialize(chunk: Chunk) -> str:
    # dataclasses.asdict would turn heading_path into a list anyway; spelling
    # the fields out keeps the on-disk order stable and explicit.
    return json.dumps(
        {
            "chunk_id": chunk.chunk_id,
            "content_sha": chunk.content_sha,
            "path": chunk.path,
            "ordinal": chunk.ordinal,
            "heading_path": list(chunk.heading_path),
            "tokens": chunk.tokens,
            "embed_sha": chunk.embed_sha,
            "text": chunk.text,
            "embed_text": chunk.embed_text,
        },
        ensure_ascii=False,
    )


def main() -> int:
    sources = json.loads(SOURCES_PATH.read_text(encoding="utf-8"))
    embedding = parse_embedding_config(sources["embedding_model"])
    max_tokens = int(sources["chunking"]["max_tokens"])
    if max_tokens > embedding.max_seq_length:
        raise SystemExit(
            f"chunking.max_tokens={max_tokens} exceeds the model's "
            f"max_seq_length={embedding.max_seq_length}: tails would be truncated"
        )

    tokenizer_json = model_dir(MODELS_DIR, embedding) / "tokenizer.json"
    if not tokenizer_json.is_file():
        raise SystemExit(
            f"{tokenizer_json} not found. Run `docker compose run --rm fetch` first."
        )
    count = load_token_counter(tokenizer_json)

    chunks: list[Chunk] = []
    for line in MANIFEST_PATH.read_text(encoding="utf-8").splitlines():
        entry = json.loads(line)
        raw = (RAW_DIR / entry["repo"] / entry["path"]).read_text(encoding="utf-8")
        doc = normalize_document(raw)
        chunks.extend(
            chunk_document(entry["content_sha"], entry["path"], doc, count, max_tokens)
        )

    out = "".join(serialize(c) + "\n" for c in chunks)
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    if OUT_PATH.exists() and OUT_PATH.read_text(encoding="utf-8") == out:
        print(f"{OUT_PATH.relative_to(REPO_ROOT)} unchanged")
    else:
        OUT_PATH.write_text(out, encoding="utf-8")
        print(f"wrote {OUT_PATH.relative_to(REPO_ROOT)}")

    tokens = sorted(c.tokens for c in chunks)
    docs = len({c.content_sha for c in chunks})
    print(
        f"{len(chunks)} chunks from {docs} documents; tokens median "
        f"{statistics.median(tokens):.0f}, p90 {tokens[int(len(tokens) * 0.9)]}, "
        f"max {tokens[-1]} (budget {max_tokens})",
        file=sys.stderr,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
