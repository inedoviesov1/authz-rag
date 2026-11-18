"""Golden-set records (docs/design.md §9.3): parse, validate, resolve.

Validation happens in two passes, because they need different inputs:

1. `parse_golden(text, principal_ids)` checks each record on its own: exact key
   set, closed category vocabulary, well-formed source references, every
   principal listed with `answer` or `refuse`, unique ids.
2. `check_against_policy(...)` checks the records against the corpus and the
   PDP: every expected source exists, and `expected_per_principal[p]` is
   `answer` exactly when `p` can access at least one expected source at
   `evaluation_date` (decision log, 2026-11-14). The expectations are written by
   hand; this is what keeps them honest.

A source reference is `<source_id>:<path>` (decision log, 2026-11-16) and
resolves through the corpus manifest to a `content_sha`, which keys both the
label and the chunks retrieval returns.

Pure and offline: everything here takes text or parsed objects.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import date
from types import MappingProxyType
from typing import Any, Final, Literal

from authz_rag.labels.model import Label
from authz_rag.policy import Decision, Principal

Expectation = Literal["answer", "refuse"]
# `Literal` is a type whose only values are these strings — a lightweight enum
# that stays a plain `str` in JSON, so records need no conversion step.

CATEGORIES: Final[frozenset[str]] = frozenset(
    {
        "factual_lookup",
        "multi_hop",
        "version_comparison",
        "version_specific",
        "unanswerable",
        "ambiguous",
    }
)
_EXPECTATIONS: Final[frozenset[str]] = frozenset({"answer", "refuse"})
_KEYS: Final[frozenset[str]] = frozenset(
    {
        "id",
        "category",
        "question",
        "reference_answer",
        "expected_sources",
        "must_mention",
        "answerable",
        "expected_per_principal",
    }
)

# The PDP's signature, so the policy check can take `can_access` as an argument.
# Callable[[A, B, C], R] is Java's functional interface `(A, B, C) -> R`.
AccessFn = Callable[[Principal, Label, date], Decision]


class GoldenError(ValueError):
    """A golden record is malformed or disagrees with the corpus or the PDP."""


@dataclass(frozen=True)
class GoldenRecord:
    """One §9.3 record.

    `expected_per_principal` is a `MappingProxyType`: a read-only view of a
    dict, Java's `Collections.unmodifiableMap`. `frozen=True` alone would stop
    reassigning the field but not `record.expected_per_principal["x"] = ...`.
    """

    id: str
    category: str
    question: str
    reference_answer: str
    expected_sources: tuple[str, ...]
    must_mention: tuple[str, ...]
    answerable: bool
    expected_per_principal: Mapping[str, Expectation]


def split_source_ref(ref: str) -> tuple[str, str]:
    """`"aem-65:help/assets/x.md"` -> `("aem-65", "help/assets/x.md")`."""
    # partition splits on the first ":" only: (head, separator, tail).
    source_id, sep, path = ref.partition(":")
    if not sep or not source_id or not path:
        raise GoldenError(f"source reference {ref!r} is not <source_id>:<path>")
    return source_id, path


def _string_list(record: dict[str, Any], key: str, where: str) -> tuple[str, ...]:
    value = record[key]
    if not isinstance(value, list) or not all(
        isinstance(v, str) and v.strip() for v in value
    ):
        raise GoldenError(f"{where}: `{key}` must be a list of non-empty strings")
    if len(set(value)) != len(value):
        raise GoldenError(f"{where}: `{key}` has duplicates")
    return tuple(value)


def _non_empty_string(record: dict[str, Any], key: str, where: str) -> str:
    value = record[key]
    if not isinstance(value, str) or not value.strip():
        raise GoldenError(f"{where}: `{key}` must be a non-empty string")
    return value


def _parse_record(
    record: Any, principal_ids: frozenset[str], where: str
) -> GoldenRecord:
    if not isinstance(record, dict):
        raise GoldenError(f"{where}: a record must be a JSON object")
    keys = set(record)
    # `:=` (the "walrus") assigns inside the condition, so the set difference is
    # computed once and reused in the message.
    if missing := _KEYS - keys:
        raise GoldenError(f"{where}: missing keys {sorted(missing)}")
    if unknown := keys - _KEYS:
        raise GoldenError(f"{where}: unknown keys {sorted(unknown)}")

    record_id = _non_empty_string(record, "id", where)
    where = f"{where} ({record_id})"
    category = record["category"]
    if category not in CATEGORIES:
        raise GoldenError(f"{where}: unknown category {category!r}")
    if not isinstance(record["answerable"], bool):
        raise GoldenError(f"{where}: `answerable` must be true or false")
    answerable: bool = record["answerable"]

    sources = _string_list(record, "expected_sources", where)
    for ref in sources:
        split_source_ref(ref)
    if answerable and not sources:
        raise GoldenError(f"{where}: an answerable record needs expected_sources")
    if not answerable and sources:
        raise GoldenError(f"{where}: an unanswerable record has no expected_sources")
    if category == "unanswerable" and answerable:
        raise GoldenError(f"{where}: category `unanswerable` needs answerable=false")

    expected = record["expected_per_principal"]
    if not isinstance(expected, dict):
        raise GoldenError(f"{where}: `expected_per_principal` must be an object")
    if set(expected) != principal_ids:
        missing_p = sorted(principal_ids - set(expected))
        unknown_p = sorted(set(expected) - principal_ids)
        raise GoldenError(
            f"{where}: expected_per_principal must list every principal; "
            f"missing {missing_p}, unknown {unknown_p}"
        )
    if bad := {p: v for p, v in expected.items() if v not in _EXPECTATIONS}:
        raise GoldenError(f"{where}: expectations must be answer|refuse, got {bad}")
    if not answerable and set(expected.values()) != {"refuse"}:
        raise GoldenError(f"{where}: an unanswerable record refuses for everyone")

    return GoldenRecord(
        id=record_id,
        category=category,
        question=_non_empty_string(record, "question", where),
        reference_answer=_non_empty_string(record, "reference_answer", where),
        expected_sources=sources,
        must_mention=_string_list(record, "must_mention", where),
        answerable=answerable,
        # dict(sorted(...)) fixes key order so serialized runs diff cleanly.
        expected_per_principal=MappingProxyType(dict(sorted(expected.items()))),
    )


def parse_golden(
    text: str, principal_ids: Iterable[str], *, origin: str = "golden"
) -> tuple[GoldenRecord, ...]:
    """Parse one golden JSONL file. Structural checks only; see the module doc.

    Parameters after the bare `*` are keyword-only: callers must write
    `origin=...`, so a positional string can never land in the wrong slot.
    """
    ids = frozenset(principal_ids)
    records: list[GoldenRecord] = []
    seen: set[str] = set()
    for lineno, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        where = f"{origin}:{lineno}"
        try:
            raw = json.loads(line)
        except json.JSONDecodeError as e:
            # `raise ... from e` chains the cause, like Java's
            # `new GoldenError(msg, e)`.
            raise GoldenError(f"{where}: invalid JSON ({e.msg})") from e
        record = _parse_record(raw, ids, where)
        if record.id in seen:
            raise GoldenError(f"{where}: duplicate id {record.id!r}")
        seen.add(record.id)
        records.append(record)
    return tuple(records)


def source_index(manifest_text: str, labels: Iterable[Label]) -> dict[str, Label]:
    """Map every `<source_id>:<path>` in the corpus manifest to its label.

    Joined on `content_sha`, which the manifest and labels.jsonl both carry.
    Fails if the two disagree, since a reference that resolves to the wrong
    label would silently score against the wrong access decision.
    """
    by_sha = {label.content_sha: label for label in labels}
    index: dict[str, Label] = {}
    for line in manifest_text.splitlines():
        if not line.strip():
            continue
        entry = json.loads(line)
        ref = f"{entry['repo']}:{entry['path']}"
        label = by_sha.get(entry["content_sha"])
        if label is None:
            raise GoldenError(f"manifest document {ref} has no label")
        if label.path != entry["path"]:
            raise GoldenError(f"{ref}: label path {label.path!r} disagrees")
        if ref in index:
            raise GoldenError(f"manifest lists {ref} twice")
        index[ref] = label
    if len(index) != len(by_sha):
        raise GoldenError(f"{len(by_sha)} labels but {len(index)} manifest documents")
    return index


def accessible_sources(
    record: GoldenRecord,
    principal: Principal,
    sources: Mapping[str, Label],
    now: date,
    can_access: AccessFn,
) -> frozenset[str]:
    """`content_sha`s of the record's expected sources this principal may read:
    `expected_sources ∩ can_access`, the evidence recall@k is measured against.
    """
    return frozenset(
        sources[ref].content_sha
        for ref in record.expected_sources
        if can_access(principal, sources[ref], now).allowed
    )


def check_against_policy(
    records: Iterable[GoldenRecord],
    principals: Mapping[str, Principal],
    sources: Mapping[str, Label],
    now: date,
    can_access: AccessFn,
) -> list[str]:
    """Every disagreement between the records, the corpus, and the PDP.

    Returns all problems rather than raising on the first, so one run of the
    validator shows a reviewer the whole list.
    """
    problems: list[str] = []
    for record in records:
        unknown = [ref for ref in record.expected_sources if ref not in sources]
        if unknown:
            problems.append(f"{record.id}: unknown sources {unknown}")
            continue
        for pid, principal in principals.items():
            reachable = accessible_sources(record, principal, sources, now, can_access)
            want = "answer" if reachable else "refuse"
            got = record.expected_per_principal[pid]
            if got != want:
                problems.append(
                    f"{record.id}: {pid} expects {got!r}, but can access "
                    f"{len(reachable)} of {len(record.expected_sources)} expected "
                    f"source(s) at {now.isoformat()}, so {want!r}"
                )
    return problems
