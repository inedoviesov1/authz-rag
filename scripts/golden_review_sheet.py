#!/usr/bin/env python3
"""Write a review sheet for the golden set: each reference-answer claim beside
the corpus chunks it should come from.

    uv run python scripts/golden_review_sheet.py            # evals/golden/m0.jsonl
    uv run python scripts/golden_review_sheet.py --golden evals/golden/other.jsonl

Output: evals/tmp/golden_review.md (gitignored). Open it in the editor's
Markdown preview.

Reference answers tag each part with its source, `[source_id:path] claim ...`
(decision log, 2026-11-17). For each tagged part, the sheet shows the chunks of
that document that share the most words with the claim — the same chunks
retrieval can return, so the reviewer checks the answer against what the
system can actually see. `must_mention` phrases are bolded in the excerpts.

Chunk selection is word overlap, not judgment: if the right passage is not
shown, that is itself worth a look — the claim may not be in the document.
"""

from __future__ import annotations

import argparse
import json
import re
from collections import defaultdict
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
MANIFEST_PATH = REPO_ROOT / "data" / "corpus_manifest.jsonl"
CHUNKS_PATH = REPO_ROOT / "data" / "chunks" / "chunks.jsonl"
DEFAULT_GOLDEN = REPO_ROOT / "evals" / "golden" / "m0.jsonl"
OUT_PATH = REPO_ROOT / "evals" / "tmp" / "golden_review.md"

# One or more adjacent tags, e.g. "[aem-65:help/a.md][aem-cloud-service:help/a.md]".
TAGS = re.compile(r"((?:\[[a-z0-9-]+:[^\]\s]+\])+)")
TAG = re.compile(r"\[([a-z0-9-]+:[^\]\s]+)\]")
WORD = re.compile(r"[a-z0-9][a-z0-9:._/-]{3,}")
CHUNKS_PER_CLAIM = 2


def _jsonl(path: Path) -> list[dict[str, Any]]:
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def _words(text: str) -> set[str]:
    return set(WORD.findall(text.lower()))


def split_claims(reference: str) -> list[tuple[list[str], str]]:
    """`[a][b] text1 [c] text2` -> [([a, b], text1), ([c], text2)].
    Untagged leading text is returned with no sources."""
    parts = TAGS.split(reference)
    claims: list[tuple[list[str], str]] = []
    if parts[0].strip():
        claims.append(([], parts[0].strip()))
    # After split with one capture group, tags and texts alternate from index 1.
    for tags, text in zip(parts[1::2], parts[2::2]):
        claims.append((TAG.findall(tags), text.strip()))
    return claims


def _bold(text: str, phrases: list[str]) -> str:
    # Source bold marks UI labels; drop it so only must_mention phrases stand out.
    text = text.replace("**", "")
    for phrase in sorted(phrases, key=len, reverse=True):
        text = re.sub(
            re.escape(phrase), lambda m: f"**{m.group(0)}**", text, flags=re.IGNORECASE
        )
    return text


def _quote(text: str) -> str:
    return "\n".join(f"> {line}" if line.strip() else ">" for line in text.splitlines())


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--golden", type=Path, default=DEFAULT_GOLDEN)
    args = parser.parse_args()

    sha_of = {
        f"{m['repo']}:{m['path']}": m["content_sha"] for m in _jsonl(MANIFEST_PATH)
    }
    chunks_of: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for chunk in _jsonl(CHUNKS_PATH):
        chunks_of[chunk["content_sha"]].append(chunk)
    records = _jsonl(args.golden)

    out: list[str] = [
        f"# Golden set review — {args.golden.name}",
        "",
        (
            "For each record: does every claim say what the excerpt beside it says? "
            "Fix the record in the golden file, then re-run "
            "`uv run python scripts/run_eval.py --check`."
        ),
        "",
        (
            "Excerpts are the indexed chunks sharing the most words with the claim. "
            "If the right passage is missing, the claim may not be in the document."
        ),
        "",
    ]
    for n, r in enumerate(records, start=1):
        answers = [p for p, v in r["expected_per_principal"].items() if v == "answer"]
        out += [
            "---",
            "",
            f"## {n}. `{r['id']}` · {r['category']}",
            "",
            f"**Q:** {r['question']}",
            "",
            f"**Answers:** {', '.join(answers) or 'nobody (all refuse)'}  ",
            f"**must_mention:** {', '.join(r['must_mention']) or '—'}",
            "",
            "- [ ] reviewed",
            "",
        ]
        if not r["expected_sources"]:
            out += [
                f"**Expected:** {r['reference_answer']}",
                "",
                (
                    "_No sources by design. Zero corpus hits for the topic were verified "
                    "on 2026-11-17 within the indexed scope._"
                ),
                "",
            ]
            continue
        for refs, claim in split_claims(r["reference_answer"]):
            out += [
                f"**Claim** ({', '.join(f'`{x}`' for x in refs) or 'untagged'}):",
                "",
                claim,
                "",
            ]
            claim_words = _words(claim)
            for ref in refs:
                sha = sha_of.get(ref)
                if sha is None:
                    out += [f"_`{ref}` is not in the corpus manifest._", ""]
                    continue
                ranked = sorted(
                    chunks_of[sha],
                    key=lambda c: (-len(claim_words & _words(c["text"])), c["ordinal"]),
                )[:CHUNKS_PER_CLAIM]
                for c in ranked:
                    heading = " > ".join(c["heading_path"])
                    out += [
                        f"<sub>`{ref}` · {heading} · chunk {c['ordinal']}</sub>",
                        "",
                        _quote(_bold(c["text"].strip(), r["must_mention"])),
                        "",
                    ]

    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text("\n".join(out) + "\n", encoding="utf-8")
    print(f"{len(records)} records -> {OUT_PATH.relative_to(REPO_ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
