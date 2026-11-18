"""Stage 1 of the three-stage eval cache (docs/design.md §11.3): retrieval.

A cache entry is a ranking, stored under the sha256 of everything that can
change that ranking. If an input is missing from the key, the cache returns
rankings computed under different conditions and the numbers built on them
look fine and mean nothing — so the key is assembled from typed fields, and
each field's reason is written down here:

- `corpus` — every corpus commit SHA plus `canaries_sha`. Never reuse across
  a corpus change (§11.3).
- `labels_sha` — M1 filtering reads labels; M0 recall scoring does too.
- `evaluation_date` — the PDP's `now`; the effective-date gate depends on it.
- `index_snapshot_id` — hashes the chunks file and every embedding setting that
  moves document vectors (model id, revision, normalize, ...), so chunking and
  model changes reach the key through it.
- `query_prefix` — moves query vectors only, so it is deliberately not in the
  snapshot id (decision log, 2026-11-13) and must be here instead.
- `retriever` — the retriever's own `config` plus the cached depth.
- `principal` — every attribute, not just the id: editing a principal in
  access/principals.jsonl must invalidate its filtered rankings at M1.
- `query` — the question text.

`k` is not in the key: the cache holds the top `depth` hits, and recall@k for
any `k <= depth` is computed from them.

Stages 2 and 3 key on this stage's digest plus their own inputs; they arrive
with generation and judging.
"""

from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Final

from authz_rag.policy import Principal
from authz_rag.retrieval.index import Hit

STAGE: Final = "retrieval"
# Bump when the entry format changes, so old entries miss instead of misparsing.
FORMAT_VERSION: Final = 1


def principal_record(principal: Principal) -> dict[str, Any]:
    """A principal as plain, order-stable JSON (sets become sorted lists)."""
    return {
        "id": principal.id,
        "clearance": principal.clearance,
        "tenants": sorted(principal.tenants),
        "entitlements": sorted(principal.entitlements),
        "groups": sorted(principal.groups),
    }


@dataclass(frozen=True)
class Pins:
    """The run-wide part of the key: identical for every question and principal."""

    corpus: Mapping[str, str]
    labels_sha: str
    evaluation_date: str
    index_snapshot_id: str
    query_prefix: str


class PinError(ValueError):
    """The pins and the index snapshot do not describe the same corpus."""


def pins_from(sources: Mapping[str, Any], index_manifest: Mapping[str, Any]) -> Pins:
    """Assemble `Pins` from data/sources.json and the index's manifest.json.

    Refuses an index built from other corpus SHAs than sources.json pins: that
    index would be keyed as current while ranking a stale corpus.
    """
    corpus = {c["id"]: c["commit_sha"] for c in sources["corpus"]}
    if dict(index_manifest["corpus"]) != corpus:
        raise PinError(
            f"index {index_manifest['snapshot_id']} was built from "
            f"{dict(index_manifest['corpus'])}, sources.json pins {corpus}"
        )
    corpus["canaries"] = sources["canaries"]["canaries_sha"]
    return Pins(
        corpus=corpus,
        labels_sha=sources["labels_sha"],
        evaluation_date=sources["evaluation_date"],
        index_snapshot_id=index_manifest["snapshot_id"],
        query_prefix=sources["embedding_model"]["query_prefix"],
    )


@dataclass(frozen=True)
class RetrievalKey:
    pins: Pins
    retriever: Mapping[str, Any]
    principal: Mapping[str, Any]
    query: str

    def as_record(self) -> dict[str, Any]:
        return {
            "format": FORMAT_VERSION,
            "stage": STAGE,
            # asdict converts a dataclass (recursively) to a plain dict.
            "pins": {**asdict(self.pins), "corpus": dict(self.pins.corpus)},
            "retriever": dict(self.retriever),
            "principal": dict(self.principal),
            "query": self.query,
        }

    def digest(self) -> str:
        """sha256 of canonical JSON: sorted keys, no whitespace, so equal keys
        always produce equal bytes regardless of dict construction order."""
        canonical = json.dumps(
            self.as_record(), sort_keys=True, separators=(",", ":"), ensure_ascii=False
        )
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class RetrievalCache:
    """Entries live at `<root>/retrieval/<digest>.json`, one file per key.

    Each file stores its key alongside the hits. A read checks the stored key
    equals the requested one, so a corrupted or hand-edited entry is a miss,
    never a wrong answer.
    """

    def __init__(self, root: Path) -> None:
        self._dir = root / STAGE

    def _path(self, key: RetrievalKey) -> Path:
        return self._dir / f"{key.digest()}.json"

    def get(self, key: RetrievalKey) -> list[Hit] | None:
        path = self._path(key)
        if not path.exists():
            return None
        try:
            entry = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return None
        if entry.get("key") != key.as_record():
            return None
        return [Hit(**h) for h in entry["hits"]]

    def put(self, key: RetrievalKey, hits: Sequence[Hit]) -> None:
        """Write atomically: a crash mid-write leaves no half-written entry."""
        self._dir.mkdir(parents=True, exist_ok=True)
        path = self._path(key)
        tmp = path.with_suffix(".partial")
        entry = {"key": key.as_record(), "hits": [asdict(h) for h in hits]}
        tmp.write_text(
            json.dumps(entry, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
        )
        # os.replace is an atomic rename on one filesystem (POSIX and Windows).
        os.replace(tmp, path)
