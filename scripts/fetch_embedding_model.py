#!/usr/bin/env python3
"""Download the pinned embedding model to `data/models/<org>__<name>@<sha>/`.

Reads `embedding_model` from `data/sources.json` and downloads exactly that
commit of the Hugging Face model repo. `revision` must already be a commit SHA;
this script never resolves `main` (decision log, 2026-11-09).

Only the files the sentence-transformers loader needs are fetched. The repo also
ships `pytorch_model.bin` and `onnx/model.onnx`, duplicate weights in other
formats that nothing here reads; leaving them out means the local directory
holds one copy of the weights, and the loader cannot pick a different format
from the one pinned.

The download goes to a `.partial` sibling and is renamed into place only when
complete, so the SHA-named directory either holds the whole snapshot or does not
exist. A crashed run leaves a `.partial` that the next run overwrites.

Idempotent: if the target directory exists, nothing is fetched.

Usage (inside the container; the host cannot install the embedding stack):
    docker compose run --rm fetch

This script lives in scripts/ because it touches the network. Nothing under
src/authz_rag/ may do that.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

# huggingface_hub is the Hub's official client: downloads by repo id and
# revision, with retries and resumable transfers. The alternative, a git clone of
# the model repo, would pull every weight format through Git LFS.
from huggingface_hub import snapshot_download

from authz_rag.retrieval.embedding import model_dir, parse_embedding_config

REPO_ROOT = Path(__file__).resolve().parents[1]
SOURCES_PATH = REPO_ROOT / "data" / "sources.json"
MODELS_DIR = REPO_ROOT / "data" / "models"

# Weights, tokenizer, and the sentence-transformers module configs (pooling,
# normalize, max_seq_length). README.md is kept for the model's license terms.
ALLOW_PATTERNS = (
    "*.json",
    "model.safetensors",
    "vocab.txt",
    "1_Pooling/*",
    "README.md",
)


def main() -> int:
    sources = json.loads(SOURCES_PATH.read_text(encoding="utf-8"))
    config = parse_embedding_config(sources["embedding_model"])
    target = model_dir(MODELS_DIR, config)

    if target.is_dir():
        print(
            f"{config.id}@{config.revision[:12]} already at {target.relative_to(REPO_ROOT)}"
        )
        return 0

    partial = target.with_name(target.name + ".partial")
    if partial.exists():
        shutil.rmtree(partial)

    print(f"downloading {config.id}@{config.revision[:12]}")
    snapshot_download(
        repo_id=config.id,
        revision=config.revision,
        local_dir=partial,
        allow_patterns=list(ALLOW_PATTERNS),
    )
    # snapshot_download leaves a .cache/ of download metadata inside local_dir.
    # It is bookkeeping, not part of the model; dropping it keeps the directory
    # equal to the files of the pinned commit.
    shutil.rmtree(partial / ".cache", ignore_errors=True)
    partial.rename(target)
    print(f"  -> {target.relative_to(REPO_ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
