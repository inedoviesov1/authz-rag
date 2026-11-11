#!/usr/bin/env python3
"""Ask the current index a question; print the top-k chunks. A smoke test.

    docker compose run --rm embed python scripts/query.py "How do I add metadata?" -k 5

Unfiltered M0 retrieval: every principal would see the same results. Do not
read access behaviour into its output.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from authz_rag.retrieval.embedding import (
    SentenceTransformerEmbedder,
    model_dir,
    parse_embedding_config,
)
from authz_rag.retrieval.index import load_current, search

REPO_ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("question")
    parser.add_argument("-k", type=int, default=5)
    args = parser.parse_args()

    sources = json.loads(
        (REPO_ROOT / "data" / "sources.json").read_text(encoding="utf-8")
    )
    config = parse_embedding_config(sources["embedding_model"])
    embedder = SentenceTransformerEmbedder(
        model_dir(REPO_ROOT / "data" / "models", config), config
    )
    index = load_current(REPO_ROOT / "data" / "index")

    query = embedder.embed_queries([args.question])[0]
    for hit in search(index, query, args.k):
        ordinal = hit.chunk_id.rsplit(":", 1)[1]
        print(f"{hit.rank:>2}  {hit.score:.3f}  {hit.path} #{ordinal}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
