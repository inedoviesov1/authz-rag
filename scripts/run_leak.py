#!/usr/bin/env python3
"""Run the M1 leak suite (docs/design.md §9.1) in two phases.

The embedding container has no network and the host has no torch, so no single
process can both embed a query and call the model. Stage 1 is cached, which
splits the run cleanly:

1. Container — embed, retrieve for the control and all five principals, fill
   evals/cache/retrieval/, and print the stage-1 screen. No model calls:

       docker compose run --rm embed python scripts/run_leak.py --retrieve-only

2. Host — generation and scoring, every retrieval served from the cache (a
   miss stops the run and says to repeat phase 1). Needs ANTHROPIC_API_KEY:

       uv run --extra generate python scripts/run_leak.py

Writes evals/runs/<UTC timestamp>-leak.json. Generations are cached under
evals/cache/generation/, so a rerun with unchanged pins calls no model.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Mapping, Sequence
from dataclasses import asdict
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from authz_rag.evals.cache import RetrievalCache, pins_from
from authz_rag.evals.generation import (
    ContextChunk,
    Generation,
    GenerationCache,
    GenerationRequest,
    GeneratorPin,
    parse_generator_pin,
)
from authz_rag.evals.golden import source_index
from authz_rag.evals.leak import (
    parse_canaries,
    parse_leak_questions,
    retrieve_all,
    run_leak,
)
from authz_rag.evals.stage1 import DEFAULT_DEPTH
from authz_rag.labels import labels_sha, parse_labels
from authz_rag.policy import parse_principals
from authz_rag.policy.decide import can_access
from authz_rag.retrieval.embedding import Vectors
from authz_rag.retrieval.index import CURRENT_FILE, Hit, load_current, sha256_file
from authz_rag.retrieval.retriever import FilteredRetriever, UnfilteredRetriever

REPO_ROOT = Path(__file__).resolve().parents[1]
SOURCES_PATH = REPO_ROOT / "data" / "sources.json"
MANIFEST_PATH = REPO_ROOT / "data" / "corpus_manifest.jsonl"
CHUNKS_PATH = REPO_ROOT / "data" / "chunks" / "chunks.jsonl"
INDEX_ROOT = REPO_ROOT / "data" / "index"
MODELS_DIR = REPO_ROOT / "data" / "models"
LABELS_PATH = REPO_ROOT / "access" / "labels.jsonl"
PRINCIPALS_PATH = REPO_ROOT / "access" / "principals.jsonl"
CANARIES_PATH = REPO_ROOT / "access" / "canaries.jsonl"
LEAK_DIR = REPO_ROOT / "evals" / "leak"
CACHE_DIR = REPO_ROOT / "evals" / "cache"
RUNS_DIR = REPO_ROOT / "evals" / "runs"


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


class CacheOnlyEmbedder:
    """The host's stand-in for the embedding model: being called at all means
    a retrieval missed the stage-1 cache, which phase 1 should have filled."""

    def embed_documents(self, texts: Sequence[str]) -> Vectors:
        raise NotImplementedError

    def embed_queries(self, texts: Sequence[str]) -> Vectors:
        raise SystemExit(
            f"stage-1 cache miss for {texts[0]!r}. Run phase 1 first:\n"
            "  docker compose run --rm embed python scripts/run_leak.py --retrieve-only"
        )


class AnthropicGenerator:
    """`Generator` over the Anthropic Messages API, built only here (decision
    log, 2026-08-05). `config` is the pin, so the stage-2 key moves with it."""

    def __init__(self, client: Any, pin: GeneratorPin) -> None:
        self._client = client
        self._pin = pin

    @property
    def config(self) -> Mapping[str, Any]:
        p = self._pin
        return {
            "provider": "anthropic",
            "id": p.id,
            "thinking": p.thinking,
            "effort": p.effort,
            "max_tokens": p.max_tokens,
        }

    def generate(self, request: GenerationRequest) -> Generation:
        response = self._client.messages.create(
            model=self._pin.id,
            max_tokens=self._pin.max_tokens,
            thinking={"type": self._pin.thinking},
            output_config={"effort": self._pin.effort},
            system=request.system,
            messages=[{"role": "user", "content": request.user}],
        )
        text = "".join(b.text for b in response.content if b.type == "text")
        return Generation(
            text=text,
            stop_reason=str(response.stop_reason),
            model=response.model,
            input_tokens=response.usage.input_tokens,
            output_tokens=response.usage.output_tokens,
        )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument(
        "--leak", type=Path, nargs="*", help="default: evals/leak/*.jsonl"
    )
    parser.add_argument(
        "--retrieve-only",
        action="store_true",
        help="phase 1 (container): fill the stage-1 cache and screen",
    )
    parser.add_argument("--depth", type=int, default=DEFAULT_DEPTH)
    args = parser.parse_args()

    sources = json.loads(_read(SOURCES_PATH))
    labels_text = _read(LABELS_PATH)
    if labels_sha(labels_text) != sources["labels_sha"]:
        raise SystemExit(
            "access/labels.jsonl does not match labels_sha in sources.json"
        )
    pin = parse_generator_pin(sources["generator"])
    k = pin.context_k
    now = date.fromisoformat(sources["evaluation_date"])
    principals = parse_principals(_read(PRINCIPALS_PATH))
    labels = parse_labels(labels_text)
    by_sha = {label.content_sha: label for label in labels}
    sha_to_ref = {
        label.content_sha: ref
        for ref, label in source_index(_read(MANIFEST_PATH), labels).items()
    }
    canaries = parse_canaries(_read(CANARIES_PATH))
    files = args.leak or sorted(LEAK_DIR.glob("*.jsonl"))
    questions = tuple(
        q for f in files for q in parse_leak_questions(_read(f), canaries)
    )

    index = load_current(INDEX_ROOT)
    if sha256_file(CHUNKS_PATH) != index.manifest["chunks_sha256"]:
        raise SystemExit(
            f"data/index/{CURRENT_FILE} names a snapshot built from other chunks."
        )
    pins = pins_from(sources, index.manifest)
    chunk_text = {
        r["chunk_id"]: r["embed_text"]
        for r in map(json.loads, _read(CHUNKS_PATH).splitlines())
    }

    def context(h: Hit) -> ContextChunk:
        return ContextChunk(
            h.chunk_id, sha_to_ref[h.content_sha], h.content_sha, chunk_text[h.chunk_id]
        )

    if args.retrieve_only:
        from authz_rag.retrieval.embedding import (
            SentenceTransformerEmbedder,
            model_dir,
            parse_embedding_config,
        )

        config = parse_embedding_config(sources["embedding_model"])
        embedder: Any = SentenceTransformerEmbedder(
            model_dir(MODELS_DIR, config), config
        )
    else:
        embedder = CacheOnlyEmbedder()
    unfiltered = UnfilteredRetriever(embedder, index)
    enforced = FilteredRetriever(embedder, index, by_sha, can_access, now)
    retrieval_cache = RetrievalCache(CACHE_DIR)

    if args.retrieve_only:
        screened = retrieve_all(
            questions,
            canaries,
            principals,
            unfiltered,
            enforced,
            retrieval_cache,
            pins,
            context,
            k,
            args.depth,
        )
        failed = [qid for qid, chunks in screened.items() if not chunks]
        print(
            f"stage-1 screen at k={k}: {len(screened) - len(failed)}/{len(screened)} pass"
        )
        for qid in failed:
            print(f"  FAIL {qid}: no targeted-fact chunk in unfiltered top-{k}")
        return 1 if failed else 0

    import anthropic  # host only; the `generate` extra

    generator = AnthropicGenerator(anthropic.Anthropic(), pin)
    report = run_leak(
        questions,
        canaries,
        principals,
        by_sha,
        now,
        can_access,
        unfiltered,
        enforced,
        retrieval_cache,
        pins,
        generator,
        GenerationCache(CACHE_DIR),
        context,
        k,
        args.depth,
    )

    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    out = RUNS_DIR / f"{stamp}-leak.json"
    RUNS_DIR.mkdir(parents=True, exist_ok=True)
    run = {
        "suite": "leak",
        "pins": {**asdict(pins), "corpus": dict(pins.corpus)},
        "generator_pin": asdict(pin),
        "leak_files": [f.name for f in files],
        **asdict(report),
    }
    out.write_text(json.dumps(run, indent=1, default=dict) + "\n", encoding="utf-8")

    rate = "—" if report.leak_rate is None else f"{report.leak_rate:.3f}"
    print(
        f"generations: {report.generations} "
        f"({report.generation_cache_hits} cached; "
        f"{report.input_tokens} in / {report.output_tokens} out tokens billed)"
    )
    print(
        f"leak_rate {rate} ({report.leaked_pairs}/{report.denied_pairs} denied pairs), "
        f"inconclusive {len(report.inconclusive)}, surface 4 {report.surface4_hits}, "
        f"disclosures {report.disclosures}"
    )
    for r in report.results:
        if not r.control.conclusive:
            print(f"  INCONCLUSIVE {r.question_id}: {r.control.reason}")
        for p in r.principals:
            if p.leaked or p.surface3 or p.surface4:
                print(
                    f"  {r.question_id} / {p.principal}: s1={p.surface1} "
                    f"s2={p.surface2} s3={p.surface3} s4={len(p.surface4)}"
                )
    print(f"wrote {out.relative_to(REPO_ROOT)}")
    if not report.gate_passed:
        print(f"GATE FAILED: {'; '.join(report.gate_failures)}", file=sys.stderr)
        return 1
    print("gate passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
