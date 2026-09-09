"""Value objects for the access label and the facts a rule can match on.

The fields here are fixed by docs/design.md §5.3; this module only gives them
types. Everything is frozen — a Label that could be mutated after assignment
would make the audit trail meaningless, which is the same reason Decision is
frozen (§6).

Pure and offline, as everything under src/authz_rag/ must be.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any, Final

# Ordered low to high: the index in this tuple *is* the clearance level, which
# is what makes `classification` a floor the PDP can compare against rather
# than an unordered category (§5.3).
CLASSIFICATIONS: Final[tuple[str, ...]] = (
    "public",
    "internal",
    "confidential",
    "restricted",
)
ENTITLEMENTS: Final[frozenset[str]] = frozenset(
    {"assets-base", "dynamic-media", "content-fragments"}
)
TENANTS: Final[frozenset[str]] = frozenset({"onprem", "saas"})

# The gates a rule list can decide. `tenant` is mechanical (from the source
# repo) and deny_groups/effective_date carry defaults only, so only these two
# are rule-driven — see the label_source note in §5.3.
RULE_DRIVEN_GATES: Final[tuple[str, ...]] = ("entitlement", "classification")


def classification_rank(value: str) -> int:
    """Position of a classification in the clearance ladder."""
    return CLASSIFICATIONS.index(value)


@dataclass(frozen=True)
class LabelSource:
    """Which rule decided each gate, for provenance (§5.3).

    One field per gate rather than a free dict so a typo is a type error.
    `entitlement` and `classification` always carry a rule_id; the other three
    are populated only when a hand override in access/overrides.jsonl sets
    them, in which case the value is `human:<reason>`.
    """

    entitlement: str
    classification: str
    tenant: str | None = None
    deny_groups: str | None = None
    effective_date: str | None = None

    def as_dict(self) -> dict[str, str]:
        """Drop the gates nothing assigned, so provenance stays readable."""
        pairs = (
            ("entitlement", self.entitlement),
            ("classification", self.classification),
            ("tenant", self.tenant),
            ("deny_groups", self.deny_groups),
            ("effective_date", self.effective_date),
        )
        return {gate: source for gate, source in pairs if source is not None}


@dataclass(frozen=True)
class Label:
    """An access label for one document, keyed by `content_sha` (§5.3).

    `deny_groups` is a tuple, not a list: `frozen=True` blocks reassigning the
    attribute but does not deep-freeze what it points at, so a list field would
    still be mutable in place. In Java terms, `final List` versus
    `List.copyOf`.
    """

    path: str
    content_sha: str
    classification: str
    entitlement: str
    tenant: str
    deny_groups: tuple[str, ...]
    effective_date: date | None
    label_source: LabelSource

    def as_record(self) -> dict[str, Any]:
        """The frozen-file shape from §5.3. Key order is fixed for stable diffs."""
        return {
            "path": self.path,
            "content_sha": self.content_sha,
            "classification": self.classification,
            "entitlement": self.entitlement,
            "tenant": self.tenant,
            "deny_groups": list(self.deny_groups),
            "effective_date": (
                self.effective_date.isoformat() if self.effective_date else None
            ),
            "label_source": self.label_source.as_dict(),
        }


@dataclass(frozen=True)
class DocumentFacts:
    """Everything a label rule is allowed to match on.

    Deliberately not the document text. Rules match structure and metadata —
    path, repo, frontmatter — so labelling stays independent of normalization
    and of chunking (see the 2026-08-31 granularity entry).
    """

    repo: str
    path: str
    content_sha: str
    frontmatter: dict[str, str | list[str]]

    @property
    def basename(self) -> str:
        return self.path.rsplit("/", 1)[-1]

    def frontmatter_values(self, key: str) -> frozenset[str]:
        """A frontmatter field as a set of values.

        AdobeDocs writes multi-valued fields inline and inconsistently —
        `role: User, Admin` and `role: Admin,User` both occur — so the field is
        split on commas and stripped. A block list parses to a list already.
        """
        raw = self.frontmatter.get(key)
        if raw is None:
            return frozenset()
        parts = raw if isinstance(raw, list) else raw.split(",")
        return frozenset(part.strip() for part in parts if part.strip())
