#!/usr/bin/env python3
"""Clone the pinned source repositories and record what was actually fetched.

Reads `data/sources.json`, clones each corpus repo into `data/raw/<id>/`, checks
out its pinned commit SHA, and copies the repo's license file into `licenses/`.

Clones are blobless (`--filter=blob:none`) and sparse to Markdown only. Every
`.md` file in the repo is present, at every path — not just the scoped ones — so
cross-directory checks still work offline. Binaries are never transferred, which
is ~1.7 GB of images and video per pair of repos that nothing in this project
reads. See SPARSE_PATTERNS.

Pinning works in both directions:

- If `commit_sha` is a real SHA, that commit is checked out. This is the normal
  case and it is what makes retrieval metrics comparable across runs.
- If `commit_sha` is `"TODO"` or null, the current `origin/HEAD` is resolved and
  *written back* to `data/sources.json`. This is how a corpus gets pinned the
  first time.

Idempotent: re-running when everything is already at its pinned SHA fetches
nothing, rewrites nothing, and leaves `cloned_at` untouched.

Usage:
    python scripts/fetch_corpus.py            # clone / check out pinned SHAs
    python scripts/fetch_corpus.py --repin    # move every pin to current origin/HEAD

This script lives in scripts/ because it touches the network. Nothing under
src/authz_rag/ may do that.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

# __file__ is this script's path; .resolve() makes it absolute (no symlinks),
# and .parents[1] is the repo root — one level up from scripts/. Python has no
# equivalent of a classpath-relative resource, so paths are derived from the
# script's own location rather than from the working directory.
REPO_ROOT = Path(__file__).resolve().parents[1]
SOURCES_PATH = REPO_ROOT / "data" / "sources.json"
RAW_DIR = REPO_ROOT / "data" / "raw"
LICENSES_DIR = REPO_ROOT / "licenses"

# Values in commit_sha that mean "not pinned yet".
UNPINNED = {None, "", "TODO"}

# Sparse-checkout patterns. Every Markdown file in the repo is materialised —
# all paths, not just the scoped ones — so scope expansion and cross-directory
# checks (shared snippets in help/_includes/, for example) still work offline.
# Binaries are never fetched: docs/design.md §3 rules out multimodal and §12
# limits indexing to Markdown text, so image and video bytes have no consumer.
#
# --no-cone mode is required: cone mode matches directories only, and these are
# extension patterns. A leading "/" anchors a pattern at the repo root.
SPARSE_PATTERNS = (
    "/**/*.md",
    "/**/*.markdown",
    "/LICENSE*",
    "/license*",
    "/NOTICE*",
)

# License filenames vary across repos. Checked case-insensitively, in order.
LICENSE_CANDIDATES = (
    "license.md",
    "license",
    "license.txt",
    "licence.md",
    "copying",
)


def run_git(*args: str, cwd: Path | None = None) -> str:
    """Run a git command and return its stdout, stripped.

    `check=True` raises CalledProcessError on a non-zero exit, which is the
    behaviour we want everywhere here — a failed clone should stop the script,
    not be silently skipped. Roughly equivalent to letting an exception
    propagate rather than catching and logging it.
    """
    result = subprocess.run(
        ["git", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout.strip()


def load_sources() -> dict[str, Any]:
    return json.loads(SOURCES_PATH.read_text(encoding="utf-8"))


def save_sources(sources: dict[str, Any]) -> None:
    # indent=2 plus a trailing newline keeps the file diff-friendly, which
    # matters because this file is the provenance record for every number in
    # RESULTS.md and its history should be readable.
    SOURCES_PATH.write_text(
        json.dumps(sources, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


def is_pinned(commit_sha: str | None) -> bool:
    return commit_sha not in UNPINNED


def is_blobless(dest: Path) -> bool:
    """True if this clone was created with --filter=blob:none."""
    try:
        return run_git("config", "--get", "remote.origin.promisor", cwd=dest) == "true"
    except subprocess.CalledProcessError:
        return False  # `git config --get` exits 1 when the key is absent


def clone_or_fetch(repo_url: str, dest: Path, *, need_fetch: bool) -> bool:
    """Ensure `dest` is a blobless, Markdown-only clone of `repo_url`.

    Returns True if this call created the clone. Callers must force a checkout
    in that case: --no-checkout leaves a valid HEAD over an empty working tree,
    so `rev-parse HEAD` reports the right SHA while no files exist yet.
    """
    if (dest / ".git").is_dir():
        origin = run_git("remote", "get-url", "origin", cwd=dest)
        if origin.rstrip("/") != repo_url.rstrip("/"):
            raise SystemExit(
                f"{dest} already exists but points at {origin}, not {repo_url}. "
                f"Remove it and re-run."
            )
        if not is_blobless(dest):
            print(
                f"  NOTE: {dest.name} is a full clone made before blobless "
                f"fetching. It works, but costs ~2.5 GB. Delete it and re-run "
                f"to shrink it.",
                file=sys.stderr,
            )
        if need_fetch:
            print(f"  fetching {repo_url}")
            run_git("fetch", "--tags", "origin", cwd=dest)
        return False

    print(f"  cloning {repo_url} -> {dest.relative_to(REPO_ROOT)}")
    dest.parent.mkdir(parents=True, exist_ok=True)

    # Blobless partial clone: commits and trees come down in full, file contents
    # only when a checkout needs them. Combined with the sparse patterns below,
    # binaries are never transferred at all — which is most of the repo by size.
    # --no-checkout defers materialising files until sparse rules are in place,
    # so the binaries are not fetched once and then deleted.
    run_git("clone", "--filter=blob:none", "--no-checkout", repo_url, str(dest))
    run_git("sparse-checkout", "set", "--no-cone", *SPARSE_PATTERNS, cwd=dest)
    return True


def commit_exists(dest: Path, sha: str) -> bool:
    """True if `sha` names a commit already present in the local object store."""
    try:
        # `^{commit}` asserts the object is a commit, so a SHA that happens to
        # name a tree or blob is rejected rather than silently accepted.
        run_git("rev-parse", "--verify", "--quiet", f"{sha}^{{commit}}", cwd=dest)
        return True
    except subprocess.CalledProcessError:
        return False


def current_sha(dest: Path) -> str:
    return run_git("rev-parse", "HEAD", cwd=dest)


def default_branch_sha(dest: Path) -> str:
    """Resolve the SHA that origin's default branch currently points at."""
    run_git("fetch", "origin", cwd=dest)
    # `origin/HEAD` is a local symbolic ref that may be missing or stale on a
    # re-clone, so refresh it before reading.
    run_git("remote", "set-head", "origin", "--auto", cwd=dest)
    return run_git("rev-parse", "origin/HEAD", cwd=dest)


def checkout(dest: Path, sha: str) -> None:
    print(f"  checking out {sha[:12]}")
    # Detached HEAD is correct here: this working tree is a pinned artifact, not
    # a branch anyone commits to.
    run_git("checkout", "--quiet", "--detach", sha, cwd=dest)


def find_license(dest: Path) -> Path | None:
    """Locate the repo's license file at its root, case-insensitively."""
    # Build a lowercase-name -> path map of root files once, then probe it in
    # preference order. Cheaper and clearer than globbing per candidate.
    root_files = {p.name.lower(): p for p in dest.iterdir() if p.is_file()}
    for candidate in LICENSE_CANDIDATES:
        if candidate in root_files:
            return root_files[candidate]
    return None


def copy_license(dest: Path, license_path: str, repo_url: str) -> None:
    """Copy the repo's license into licenses/ at the path sources.json declares."""
    target = REPO_ROOT / license_path
    source = find_license(dest)
    if source is None:
        print(
            f"  WARNING: no license file found at the root of {repo_url}. "
            f"Expected one of: {', '.join(LICENSE_CANDIDATES)}",
            file=sys.stderr,
        )
        return

    target.parent.mkdir(parents=True, exist_ok=True)
    new_text = source.read_bytes()
    if target.exists() and target.read_bytes() == new_text:
        return  # unchanged; do not touch mtime
    target.write_bytes(new_text)
    print(f"  license {source.name} -> {target.relative_to(REPO_ROOT)}")


def utc_now() -> str:
    """Current UTC time as an ISO 8601 string, seconds precision."""
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def fetch_entry(entry: dict[str, Any], *, repin: bool) -> bool:
    """Fetch one corpus entry. Returns True if sources.json needs rewriting."""
    repo_id = entry["id"]
    repo_url = entry["repo"]
    pinned = entry.get("commit_sha")
    dest = RAW_DIR / repo_id

    print(f"{repo_id}:")

    already_cloned = (dest / ".git").is_dir()
    wants_specific_sha = is_pinned(pinned) and not repin

    # Only hit the network on a re-run if we actually need something we might
    # not have: an unpinned entry, a repin, or a pinned SHA that is missing
    # locally. This is what keeps a no-op run genuinely offline and fast.
    need_fetch = not wants_specific_sha or (
        already_cloned and not commit_exists(dest, str(pinned))
    )
    freshly_cloned = clone_or_fetch(repo_url, dest, need_fetch=need_fetch)

    if wants_specific_sha:
        target_sha = str(pinned)
        if not commit_exists(dest, target_sha):
            raise SystemExit(
                f"{repo_id}: pinned commit {target_sha} not found in {repo_url} "
                f"even after fetching. Was it force-pushed or rewritten?"
            )
    else:
        target_sha = default_branch_sha(dest)
        print(f"  resolved origin/HEAD to {target_sha[:12]}")

    changed = False
    if freshly_cloned or current_sha(dest) != target_sha:
        checkout(dest, target_sha)
        changed = True
    else:
        print(f"  already at {target_sha[:12]}")

    copy_license(dest, entry["license_path"], repo_url)

    if entry.get("commit_sha") != target_sha:
        entry["commit_sha"] = target_sha
        changed = True

    # cloned_at records when this working tree was last materialised. Leaving it
    # alone on a no-op run is deliberate: a re-run that fetched nothing and moved
    # nothing should produce a byte-identical sources.json.
    if changed or not entry.get("cloned_at"):
        entry["cloned_at"] = utc_now()
        return True

    return False


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument(
        "--repin",
        action="store_true",
        help="ignore existing pins and move every entry to current origin/HEAD",
    )
    args = parser.parse_args()

    if shutil.which("git") is None:
        raise SystemExit("git not found on PATH")

    sources = load_sources()
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    LICENSES_DIR.mkdir(parents=True, exist_ok=True)

    dirty = False
    for entry in sources["corpus"]:
        # `or` on the wrong side would short-circuit and skip the fetch, so the
        # call goes first and the accumulator second.
        dirty = fetch_entry(entry, repin=args.repin) or dirty

    if dirty:
        save_sources(sources)
        print(f"\nupdated {SOURCES_PATH.relative_to(REPO_ROOT)}")
    else:
        print("\nsources.json unchanged")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
