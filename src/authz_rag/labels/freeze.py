"""Serialize labels to access/labels.jsonl and hash the result.

`labels_sha` is a pin, in the same sense as the corpus commit SHAs: the eval
cache keys depend on it (docs/design.md §11.3), so it has to be a hash of
bytes that are reproducible from the rules and the corpus. Everything here
exists to make the serialization byte-stable — fixed key order, sorted records,
no trailing whitespace, LF endings.

Pure and offline: this module produces text. Writing it is the caller's job.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable
from datetime import date

from authz_rag.labels.model import Label, LabelSource


def serialize(labels: Iterable[Label]) -> str:
    """Render labels as JSON Lines, one record per document.

    `sort_keys=False` is deliberate: `Label.as_record` already fixes the key
    order to match §5.3, and alphabetical order would scramble it into
    something less readable than the design document it mirrors.
    """
    lines = [
        json.dumps(label.as_record(), ensure_ascii=False, sort_keys=False)
        for label in labels
    ]
    return "".join(f"{line}\n" for line in lines)


def parse_labels(text: str) -> tuple[Label, ...]:
    """The inverse of `serialize`: access/labels.jsonl text back into labels."""
    labels: list[Label] = []
    for line in text.splitlines():
        if not line.strip():
            continue
        r = json.loads(line)
        labels.append(
            Label(
                path=r["path"],
                content_sha=r["content_sha"],
                classification=r["classification"],
                entitlement=r["entitlement"],
                tenant=r["tenant"],
                deny_groups=tuple(r["deny_groups"]),
                effective_date=(
                    date.fromisoformat(r["effective_date"])
                    if r["effective_date"]
                    else None
                ),
                # `**` unpacks a dict into keyword arguments:
                # LabelSource(entitlement=..., classification=..., ...).
                label_source=LabelSource(**r["label_source"]),
            )
        )
    return tuple(labels)


def labels_sha(text: str) -> str:
    """sha256 over the serialized file, to record in data/sources.json."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()
