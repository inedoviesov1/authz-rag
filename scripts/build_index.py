#!/usr/bin/env python3
"""Embed data/chunks/chunks.jsonl into an index snapshot under data/index/.

    docker compose run --rm embed python scripts/build_index.py

Runs in the container's `embed` service (no network): it needs torch. Run
`scripts/build_chunks.py` on the host first.

The snapshot id is a hash of everything that determines the document vectors —
the chunks file, the embedding pin minus `query_prefix` (it moves only query
vectors), the batch size — so the same inputs always land
in the same directory. If that directory exists, nothing is embedded and only
`data/index/CURRENT` is pointed at it. That is the idempotency rule, and it is
what makes the id usable in the stage-1 cache key (design §11.3).

Writes go to `<id>.partial/` and are renamed into place; CURRENT is replaced
atomically. A reader never sees half a snapshot.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import time
from pathlib import Path
from typing import Any

import numpy as np

from authz_rag.retrieval.embedding import (
    SentenceTransformerEmbedder,
    document_vector_key,
    model_dir,
    parse_embedding_config,
)
from authz_rag.retrieval.index import (
    CHUNKS_FILE,
    CURRENT_FILE,
    MANIFEST_FILE,
    VECTORS_FILE,
    load_snapshot,
    sha256_file,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
SOURCES_PATH = REPO_ROOT / "data" / "sources.json"
CHUNKS_PATH = REPO_ROOT / "data" / "chunks" / "chunks.jsonl"
MODELS_DIR = REPO_ROOT / "data" / "models"
INDEX_ROOT = REPO_ROOT / "data" / "index"

# Fixed, and recorded in the manifest. Batch composition changes padding, and
# padded batches are not guaranteed bit-identical to other batch shapes.
BATCH_SIZE = 32


def snapshot_id(chunks_sha: str, embedding: dict[str, Any]) -> str:
    key = json.dumps(
        {"chunks_sha256": chunks_sha, "embedding": embedding, "batch_size": BATCH_SIZE},
        sort_keys=True,
    )
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]


def point_current_at(sid: str) -> None:
    tmp = INDEX_ROOT / f"{CURRENT_FILE}.tmp"
    tmp.write_text(sid + "\n", encoding="utf-8")
    # os.replace is atomic on POSIX: readers see the old CURRENT or the new
    # one, never an empty or half-written file.
    os.replace(tmp, INDEX_ROOT / CURRENT_FILE)


def main() -> int:
    sources = json.loads(SOURCES_PATH.read_text(encoding="utf-8"))
    config = parse_embedding_config(sources["embedding_model"])
    embedding_key = document_vector_key(config)
    if not CHUNKS_PATH.is_file():
        raise SystemExit(
            f"{CHUNKS_PATH} not found. Run scripts/build_chunks.py on the host."
        )

    chunks_sha = sha256_file(CHUNKS_PATH)
    sid = snapshot_id(chunks_sha, embedding_key)
    target = INDEX_ROOT / sid
    INDEX_ROOT.mkdir(parents=True, exist_ok=True)

    if target.is_dir():
        load_snapshot(target)  # still verify it before pointing at it
        point_current_at(sid)
        print(f"snapshot {sid} already built; CURRENT -> {sid}")
        return 0

    chunks = [
        json.loads(line)
        for line in CHUNKS_PATH.read_text(encoding="utf-8").splitlines()
    ]
    embedder = SentenceTransformerEmbedder(model_dir(MODELS_DIR, config), config)

    print(f"embedding {len(chunks)} chunks (batch {BATCH_SIZE}, {config.device})")
    started = time.monotonic()
    texts = [c["embed_text"] for c in chunks]
    vectors = np.concatenate(
        [
            embedder.embed_documents(texts[i : i + BATCH_SIZE])
            for i in range(0, len(texts), BATCH_SIZE)
        ]
    )
    print(f"  {time.monotonic() - started:.0f}s")

    partial = target.with_name(sid + ".partial")
    if partial.exists():
        shutil.rmtree(partial)
    partial.mkdir()

    np.save(partial / VECTORS_FILE, vectors, allow_pickle=False)
    (partial / CHUNKS_FILE).write_text(
        "".join(
            json.dumps(
                {
                    "chunk_id": c["chunk_id"],
                    "content_sha": c["content_sha"],
                    "path": c["path"],
                }
            )
            + "\n"
            for c in chunks
        ),
        encoding="utf-8",
    )
    manifest = {
        "snapshot_id": sid,
        "count": int(vectors.shape[0]),
        "dim": int(vectors.shape[1]),
        "vectors_sha256": sha256_file(partial / VECTORS_FILE),
        "chunks_sha256": chunks_sha,
        "batch_size": BATCH_SIZE,
        "embedding": embedding_key,
        "corpus": {e["id"]: e["commit_sha"] for e in sources["corpus"]},
    }
    (partial / MANIFEST_FILE).write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )

    load_snapshot(partial)  # validate before publishing
    partial.rename(target)
    point_current_at(sid)
    print(f"wrote snapshot {sid}; CURRENT -> {sid}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
