#!/usr/bin/env python3
"""Build data/corpus_manifest.jsonl from the cloned, pinned corpus.

One JSON object per in-scope Markdown file:

    {"repo": "aem-65", "path": "help/assets/foo.md",
     "content_sha": "a3f9...", "bytes": 8421, "title": "Foo"}

`content_sha` is sha256 over the file's raw bytes. It is the join key the whole
project hangs off: labels are keyed by it (docs/design.md §5.3), so a document
that changes under a stale label is detectable rather than silently mislabelled.

Scope comes from `scope` in data/sources.json (`help/assets/**` at M0), and is
narrowed to Markdown only — the licensing position in docs/design.md §12 is to
index text and skip images and video.

Output is sorted by (repo, path) so the manifest is byte-stable across runs: the
same corpus SHAs must always produce the same file.

Run with the project venv so `authz_rag` is importable:
    .venv/bin/python scripts/build_manifest.py
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from collections.abc import Iterator
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from authz_rag.corpus.frontmatter import split_frontmatter

REPO_ROOT = Path(__file__).resolve().parents[1]
SOURCES_PATH = REPO_ROOT / "data" / "sources.json"
RAW_DIR = REPO_ROOT / "data" / "raw"
MANIFEST_PATH = REPO_ROOT / "data" / "corpus_manifest.jsonl"

MARKDOWN_SUFFIXES = {".md", ".markdown"}


@dataclass(frozen=True)
class ManifestEntry:
    repo: str
    path: str
    content_sha: str
    bytes: int
    title: str | None


def load_sources() -> dict[str, Any]:
    return json.loads(SOURCES_PATH.read_text(encoding="utf-8"))


def iter_scoped_files(root: Path, patterns: list[str]) -> Iterator[Path]:
    """Yield files under `root` matching any scope pattern, without duplicates.

    Handles the two shapes that appear in sources.json: a directory pattern
    ending in `/**`, and an ordinary glob. `Path.glob("help/assets/**")` yields
    only directories, which is a common trap — hence the explicit rglob branch.

    `yield` makes this a generator: it produces values lazily as the caller
    iterates, rather than building the whole list in memory first. Closest Java
    analogue is returning a lazily-evaluated Stream.
    """
    seen: set[Path] = set()
    for pattern in patterns:
        if pattern.endswith("/**"):
            base = root / pattern[: -len("/**")]
            candidates = base.rglob("*") if base.is_dir() else iter(())
        else:
            candidates = root.glob(pattern)

        for path in candidates:
            if not path.is_file() or path in seen:
                continue
            seen.add(path)
            yield path


def build_entry(repo_id: str, root: Path, path: Path) -> ManifestEntry:
    raw = path.read_bytes()
    # Hash raw bytes, not decoded text. Decoding normalises line endings and
    # encoding quirks, which would make the sha depend on how we read the file
    # rather than on what the file is.
    content_sha = hashlib.sha256(raw).hexdigest()

    # errors="replace" keeps a single bad byte from aborting the run; the sha
    # above is already computed from the true bytes, so provenance is unaffected.
    text = raw.decode("utf-8", errors="replace")
    frontmatter, _ = split_frontmatter(text)
    title = frontmatter.get("title") if frontmatter else None

    return ManifestEntry(
        repo=repo_id,
        path=path.relative_to(root).as_posix(),
        content_sha=content_sha,
        bytes=len(raw),
        title=title,
    )


def collect(sources: dict[str, Any]) -> tuple[list[ManifestEntry], Counter[str]]:
    entries: list[ManifestEntry] = []
    skipped: Counter[str] = Counter()

    # Canary sources are staged, not cloned, so they live under a separate key
    # in sources.json — scripts/fetch_corpus.py would otherwise try to clone
    # them. They are manifested identically to real repos on purpose: a canary
    # that takes a different path through the pipeline proves less (decision
    # log, 2026-09-13).
    canary_sources = sources.get("canaries", {}).get("sources", [])
    canary_ids = {source["id"] for source in canary_sources}
    for source in [*sources["corpus"], *canary_sources]:
        repo_id = source["id"]
        root = RAW_DIR / repo_id
        if not root.is_dir():
            # A canary source with no canaries yet is legitimate — one tenant
            # may have templates before the other does. A missing *corpus* repo
            # is not: the pinned clone is required.
            if repo_id in canary_ids:
                continue
            raise SystemExit(
                f"{root.relative_to(REPO_ROOT)} not found. "
                f"Run scripts/fetch_corpus.py first."
            )

        for path in iter_scoped_files(root, source["scope"]):
            suffix = path.suffix.lower()
            if suffix not in MARKDOWN_SUFFIXES:
                skipped[suffix or "(no extension)"] += 1
                continue
            entries.append(build_entry(repo_id, root, path))

    # Sort so the manifest is reproducible byte for byte. Filesystem walk order
    # is not guaranteed, and an unstable manifest would make every diff noise.
    entries.sort(key=lambda e: (e.repo, e.path))
    return entries, skipped


def write_manifest(entries: list[ManifestEntry]) -> None:
    MANIFEST_PATH.parent.mkdir(parents=True, exist_ok=True)
    with MANIFEST_PATH.open("w", encoding="utf-8") as handle:
        for entry in entries:
            # asdict() turns the dataclass into a plain dict for serialisation.
            handle.write(json.dumps(asdict(entry), ensure_ascii=False) + "\n")


def report(entries: list[ManifestEntry], skipped: Counter[str]) -> None:
    by_repo: Counter[str] = Counter(e.repo for e in entries)
    total_bytes = sum(e.bytes for e in entries)
    untitled = [e for e in entries if not e.title]
    shas: Counter[str] = Counter(e.content_sha for e in entries)
    duplicates = [sha for sha, n in shas.items() if n > 1]

    print(f"wrote {MANIFEST_PATH.relative_to(REPO_ROOT)}")
    for repo_id, count in sorted(by_repo.items()):
        repo_bytes = sum(e.bytes for e in entries if e.repo == repo_id)
        print(f"  {repo_id}: {count} docs, {repo_bytes / 1_048_576:.1f} MiB")
    print(f"  total: {len(entries)} docs, {total_bytes / 1_048_576:.1f} MiB")

    if untitled:
        print(f"  without a frontmatter title: {len(untitled)}")
    if duplicates:
        # Identical content across the two repos is expected and useful: it is
        # exactly where cross-tenant leakage would happen (docs/design.md §5.3).
        print(f"  content_sha values appearing more than once: {len(duplicates)}")
    if skipped:
        summary = ", ".join(f"{ext} {n}" for ext, n in skipped.most_common(8))
        print(f"  skipped non-Markdown files: {sum(skipped.values())} ({summary})")


def main() -> int:
    sources = load_sources()
    unpinned = [
        s["id"] for s in sources["corpus"] if s.get("commit_sha") in (None, "", "TODO")
    ]
    if unpinned:
        raise SystemExit(
            f"unpinned corpus entries: {', '.join(unpinned)}. "
            f"Run scripts/fetch_corpus.py first."
        )

    entries, skipped = collect(sources)
    write_manifest(entries)
    report(entries, skipped)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
