#!/usr/bin/env python3
"""Run the eval harness, stage 1 (retrieval + recall@k), over the golden set.

Validate golden records only — host, no torch needed:

    uv run python scripts/run_eval.py --check

Full stage-1 run — embeds queries, so it runs in the container:

    docker compose run --rm embed python scripts/run_eval.py

Writes evals/runs/<UTC timestamp>.json. Rankings are cached under
evals/cache/retrieval/, so a rerun with unchanged pins embeds nothing.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from datetime import UTC, date, datetime
from pathlib import Path

from authz_rag.evals.cache import RetrievalCache, pins_from
from authz_rag.evals.golden import (
    GoldenRecord,
    check_against_policy,
    parse_golden,
    source_index,
)
from authz_rag.evals.stage1 import DEFAULT_DEPTH, DEFAULT_KS, run_stage1
from authz_rag.labels import labels_sha, parse_labels
from authz_rag.policy import parse_principals
from authz_rag.policy.decide import can_access
from authz_rag.retrieval.index import CURRENT_FILE, load_current, sha256_file

REPO_ROOT = Path(__file__).resolve().parents[1]
SOURCES_PATH = REPO_ROOT / "data" / "sources.json"
MANIFEST_PATH = REPO_ROOT / "data" / "corpus_manifest.jsonl"
CHUNKS_PATH = REPO_ROOT / "data" / "chunks" / "chunks.jsonl"
INDEX_ROOT = REPO_ROOT / "data" / "index"
MODELS_DIR = REPO_ROOT / "data" / "models"
LABELS_PATH = REPO_ROOT / "access" / "labels.jsonl"
PRINCIPALS_PATH = REPO_ROOT / "access" / "principals.jsonl"
GOLDEN_DIR = REPO_ROOT / "evals" / "golden"
CACHE_DIR = REPO_ROOT / "evals" / "cache"
RUNS_DIR = REPO_ROOT / "evals" / "runs"


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument(
        "--golden", type=Path, nargs="*", help="default: evals/golden/*.jsonl"
    )
    parser.add_argument(
        "--check", action="store_true", help="validate records, retrieve nothing"
    )
    parser.add_argument("-k", type=int, nargs="+", default=list(DEFAULT_KS))
    parser.add_argument("--depth", type=int, default=DEFAULT_DEPTH)
    parser.add_argument(
        "--retriever",
        choices=("prefilter", "unfiltered"),
        default="prefilter",
        help="prefilter: the M1 PEP (default); unfiltered: the M0 baseline",
    )
    args = parser.parse_args()

    sources = json.loads(_read(SOURCES_PATH))
    labels_text = _read(LABELS_PATH)
    if labels_sha(labels_text) != sources["labels_sha"]:
        raise SystemExit(
            "access/labels.jsonl does not match labels_sha in sources.json"
        )
    principals = parse_principals(_read(PRINCIPALS_PATH))
    labels = parse_labels(labels_text)
    source_labels = source_index(_read(MANIFEST_PATH), labels)
    now = date.fromisoformat(sources["evaluation_date"])

    files = args.golden or sorted(GOLDEN_DIR.glob("*.jsonl"))
    if not files:
        raise SystemExit(f"no golden files in {GOLDEN_DIR}")
    records: list[GoldenRecord] = []
    for f in files:
        records.extend(parse_golden(_read(f), principals, origin=f.name))
    if problems := check_against_policy(
        records, principals, source_labels, now, can_access
    ):
        print(f"{len(problems)} golden record problem(s):", file=sys.stderr)
        for p in problems:
            print(f"  {p}", file=sys.stderr)
        return 1
    print(f"{len(records)} golden records valid against the PDP at {now}")
    if args.check:
        return 0

    index = load_current(INDEX_ROOT)
    if sha256_file(CHUNKS_PATH) != index.manifest["chunks_sha256"]:
        raise SystemExit(
            f"data/index/{CURRENT_FILE} names a snapshot built from other chunks. "
            "Rebuild the index (scripts/build_index.py) before evaluating."
        )
    pins = pins_from(sources, index.manifest)

    # Deferred: these import torch, which only the container has.
    from authz_rag.retrieval.embedding import (
        SentenceTransformerEmbedder,
        model_dir,
        parse_embedding_config,
    )
    from authz_rag.retrieval.retriever import (
        FilteredRetriever,
        Retriever,
        UnfilteredRetriever,
    )

    config = parse_embedding_config(sources["embedding_model"])
    embedder = SentenceTransformerEmbedder(model_dir(MODELS_DIR, config), config)
    retriever: Retriever
    if args.retriever == "prefilter":
        by_sha = {label.content_sha: label for label in labels}
        retriever = FilteredRetriever(embedder, index, by_sha, can_access, now)
    else:
        retriever = UnfilteredRetriever(embedder, index)
    report = run_stage1(
        records,
        principals,
        source_labels,
        now,
        can_access,
        retriever,
        RetrievalCache(CACHE_DIR),
        pins,
        ks=args.k,
        depth=args.depth,
    )

    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    out = RUNS_DIR / f"{stamp}.json"
    RUNS_DIR.mkdir(parents=True, exist_ok=True)
    run = {
        "stage": 1,
        "pins": {**asdict(pins), "corpus": dict(pins.corpus)},
        "golden_files": [f.name for f in files],
        **asdict(report),
    }
    out.write_text(json.dumps(run, indent=1, default=dict) + "\n", encoding="utf-8")

    print(f"cache: {report.cache_hits} hit, {report.cache_misses} miss")
    # Surface 4 (§9.1, §9.4): under enforcement, any denied chunk fails the run.
    print(f"surface 4: {report.denied_retrieved} denied chunk(s) retrieved")
    for pid, metrics in report.aggregate.items():
        cells = "  ".join(
            f"{name}={m['mean']:.3f} (n={m['n']}, refusals={m['refusal_cases']})"
            if m["mean"] is not None
            else f"{name}=— (refusals={m['refusal_cases']})"
            for name, m in metrics.items()
        )
        print(f"  {pid:<18} {cells}")
    print(f"wrote {out.relative_to(REPO_ROOT)}")
    if args.retriever == "prefilter" and report.denied_retrieved:
        print("FAIL: the PEP returned chunks the PDP denies", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
