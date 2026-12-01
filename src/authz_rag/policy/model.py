"""Value objects the PDP takes and returns: `Principal` in, `Decision` out.

Fields are fixed by docs/design.md — §5.4 for `Principal`, §6 for `Decision`.
`Label` lives in authz_rag.labels.model, where it is assigned. The policy
itself, `can_access`, is authored separately in decide.py; nothing here decides
anything.

Pure and offline: `parse_principals` takes text. Reading the file is the
caller's job.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from typing import Any, Final

from authz_rag.labels.model import CLASSIFICATIONS, ENTITLEMENTS, TENANTS, Label

_PRINCIPAL_KEYS: Final[frozenset[str]] = frozenset(
    {"id", "clearance", "tenants", "entitlements", "groups"}
)


class PrincipalError(ValueError):
    """access/principals.jsonl is malformed."""


@dataclass(frozen=True)
class Principal:
    """A caller, as §5.4 defines it.

    The set-valued fields are `frozenset`, not `list`, for the same reason
    `Label.deny_groups` is a tuple: `frozen=True` stops reassignment but not
    in-place mutation of a mutable field. They are sets rather than tuples
    because every PDP question about them is membership, and order means
    nothing.
    """

    id: str
    clearance: str
    tenants: frozenset[str]
    entitlements: frozenset[str]
    groups: frozenset[str]


@dataclass(frozen=True)
class Decision:
    """What `can_access` returns (§6). Frozen so an audit record cannot be
    edited after the fact.

    `rule_id` is always set, allows included (`pdp:allow`), and always carries
    the `pdp:` prefix that keeps it apart from label rule_ids in the audit log
    (decision log, 2026-10-18).
    """

    allowed: bool
    reason: str
    rule_id: str


# The PDP's signature, so callers take `can_access` as an argument rather than
# importing it. Callable[[A, B, C], R] is Java's functional interface
# `(A, B, C) -> R`.
AccessFn = Callable[[Principal, Label, date], Decision]


def _string_set(record: dict[str, Any], key: str, where: str) -> frozenset[str]:
    value = record[key]
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise PrincipalError(f"{where}: `{key}` must be a list of strings")
    if len(set(value)) != len(value):
        raise PrincipalError(f"{where}: `{key}` has duplicates")
    return frozenset(value)


def parse_principals(text: str) -> dict[str, Principal]:
    """Parse principals.jsonl into a map keyed by id. Strict: unknown keys,
    missing keys and values outside the label vocabulary are errors."""
    principals: dict[str, Principal] = {}
    for lineno, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        where = f"principals.jsonl:{lineno}"
        record = json.loads(line)
        if set(record) != _PRINCIPAL_KEYS:
            raise PrincipalError(
                f"{where}: keys must be exactly {sorted(_PRINCIPAL_KEYS)}"
            )
        principal = Principal(
            id=record["id"],
            clearance=record["clearance"],
            tenants=_string_set(record, "tenants", where),
            entitlements=_string_set(record, "entitlements", where),
            groups=_string_set(record, "groups", where),
        )
        if principal.clearance not in CLASSIFICATIONS:
            raise PrincipalError(f"{where}: unknown clearance {principal.clearance!r}")
        if not principal.tenants or not principal.tenants <= TENANTS:
            raise PrincipalError(
                f"{where}: tenants must be a non-empty subset of {sorted(TENANTS)}"
            )
        if not principal.entitlements <= ENTITLEMENTS:
            raise PrincipalError(
                f"{where}: unknown entitlement in {sorted(principal.entitlements)}"
            )
        if principal.id in principals:
            raise PrincipalError(f"{where}: duplicate id {principal.id!r}")
        principals[principal.id] = principal
    return principals
