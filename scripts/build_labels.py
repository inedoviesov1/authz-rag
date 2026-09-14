#!/usr/bin/env python3
"""Freeze access/labels.jsonl from the rules, the manifest, and the corpus.

    .venv/bin/python scripts/build_labels.py

Reads access/label_rules.yaml, data/corpus_manifest.jsonl, the frontmatter of
each raw document, and access/overrides.jsonl. Writes access/labels.jsonl and
records its sha256 as `labels_sha` in data/sources.json.

Idempotent: same corpus SHAs and same rules produce the same bytes, so a
re-run is a no-op and says so. That is what makes `labels_sha` usable as a pin
for the eval cache (docs/design.md §11.3).

This script does the file I/O. Everything it calls in authz_rag.labels is pure,
which is why the rules can be unit tested without a corpus on disk.
"""

from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

from authz_rag.corpus.frontmatter import split_frontmatter
from authz_rag.labels import (
    DocumentFacts,
    LabelError,
    RuleError,
    assign_all,
    labels_sha,
    load_rules,
    parse_overrides,
    serialize,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
RULES_PATH = REPO_ROOT / "access" / "label_rules.yaml"
OVERRIDES_PATH = REPO_ROOT / "access" / "overrides.jsonl"
CANARY_OVERRIDES_PATH = REPO_ROOT / "access" / "canary_overrides.jsonl"
LABELS_PATH = REPO_ROOT / "access" / "labels.jsonl"
MANIFEST_PATH = REPO_ROOT / "data" / "corpus_manifest.jsonl"
SOURCES_PATH = REPO_ROOT / "data" / "sources.json"
RAW_DIR = REPO_ROOT / "data" / "raw"


def _read_if_present(path: Path) -> str:
    """File contents, or empty string when the file does not exist yet."""
    return path.read_text(encoding="utf-8") if path.exists() else ""


def read_documents() -> list[DocumentFacts]:
    """Manifest entries joined to the frontmatter the rules match on."""
    documents: list[DocumentFacts] = []
    for line in MANIFEST_PATH.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        entry = json.loads(line)
        source = RAW_DIR / entry["repo"] / entry["path"]
        if not source.exists():
            raise SystemExit(f"missing {source} — run scripts/fetch_corpus.py first")
        frontmatter, _ = split_frontmatter(source.read_text(encoding="utf-8"))
        documents.append(
            DocumentFacts(
                repo=entry["repo"],
                path=entry["path"],
                content_sha=entry["content_sha"],
                frontmatter=dict(frontmatter.fields) if frontmatter else {},
            )
        )
    return documents


def record_labels_sha(digest: str) -> bool:
    """Write `labels_sha` into data/sources.json. True if it changed."""
    sources = json.loads(SOURCES_PATH.read_text(encoding="utf-8"))
    if sources.get("labels_sha") == digest:
        return False
    sources["labels_sha"] = digest
    SOURCES_PATH.write_text(
        json.dumps(sources, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return True


def main() -> int:
    try:
        ruleset = load_rules(RULES_PATH.read_text(encoding="utf-8"))
        # Two override files, one code path. The hand-written file is authored
        # and reviewed; the canary file is regenerated whenever tokens are
        # reissued, which would otherwise invalidate every content_sha in a
        # file that is supposed to be hand-edited (decision log, 2026-09-13).
        overrides = (
            *parse_overrides(_read_if_present(OVERRIDES_PATH)),
            *parse_overrides(_read_if_present(CANARY_OVERRIDES_PATH)),
        )
        labels = assign_all(ruleset, read_documents(), overrides)
    except (RuleError, LabelError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    text = serialize(labels)
    digest = labels_sha(text)
    unchanged = LABELS_PATH.exists() and LABELS_PATH.read_text(encoding="utf-8") == text
    if not unchanged:
        LABELS_PATH.write_text(text, encoding="utf-8")

    entitlements = Counter((label.tenant, label.entitlement) for label in labels)
    classifications = Counter(label.classification for label in labels)
    hand = sum(
        1
        for label in labels
        if any(
            source.startswith("human:")
            for source in label.label_source.as_dict().values()
        )
    )

    print(
        f"{'unchanged' if unchanged else 'wrote'} {LABELS_PATH.relative_to(REPO_ROOT)}"
        f" · {len(labels)} labels · {hand} hand-overridden"
    )
    for tenant in sorted({label.tenant for label in labels}):
        counts = {
            entitlement: entitlements[(tenant, entitlement)]
            for entitlement in ("assets-base", "dynamic-media", "content-fragments")
        }
        print(f"  {tenant:7} {counts}")
    print(f"  classification {dict(sorted(classifications.items()))}")
    print(
        f"  labels_sha {digest}"
        f"{' (updated in data/sources.json)' if record_labels_sha(digest) else ''}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
