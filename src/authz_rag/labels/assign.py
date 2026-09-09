"""Apply the rules to documents, then hand overrides, then check coverage.

Assignment is a pure function of DocumentFacts, so it is independent of
chunking: labels are document-level and chunks inherit at index time (decision
log, 2026-08-31).

The coverage checks at the bottom are what make the file's fail-open defaults
safe. `assets-base` and `public` are honest fallbacks for a corpus of public
Assets documentation, but only because a rule gap cannot happen silently:
every document must be labelled, every rule_id must match something, and every
path must be inside the scoped corpus. A rule that stops matching is a
build failure, not a quiet re-labelling.

Pure and offline.
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import date
from typing import Any, Final

from authz_rag.labels.model import (
    CLASSIFICATIONS,
    ENTITLEMENTS,
    DocumentFacts,
    Label,
    LabelSource,
)
from authz_rag.labels.rules import GateRules, Rule, RuleSet

CORPUS_PREFIX: Final[str] = "help/assets/"

_OVERRIDE_KEYS: Final[frozenset[str]] = frozenset(
    {"path", "content_sha", "label", "label_source"}
)
_OVERRIDABLE_GATES: Final[frozenset[str]] = frozenset(
    {"classification", "entitlement", "tenant", "deny_groups", "effective_date"}
)


class LabelError(ValueError):
    """Labelling failed a correctness check. Always fatal."""


@dataclass(frozen=True)
class Override:
    """A hand-assigned label from access/overrides.jsonl.

    Partial by design: an override names only the gates it changes, so the
    rules keep deciding the rest and provenance stays honest about which is
    which.
    """

    path: str
    content_sha: str
    gates: dict[str, Any]
    reason: str


def _matches(rule: Rule, facts: DocumentFacts, tenant: str) -> bool:
    """Every predicate on the rule must hold (they are ANDed)."""
    if rule.tenant is not None and rule.tenant != tenant:
        return False
    if rule.pattern is not None and not rule.pattern.match(facts.path):
        return False
    if rule.basenames and facts.basename not in rule.basenames:
        return False
    return all(
        facts.frontmatter_values(key) & accepted for key, accepted in rule.frontmatter
    )


def _decide(gate: GateRules, facts: DocumentFacts, tenant: str) -> tuple[Any, str]:
    """First match wins; the default decides when nothing matches."""
    for rule in gate.rules:
        if _matches(rule, facts, tenant):
            return rule.value, rule.rule_id
    return gate.default_value, gate.default_rule_id


def assign_label(ruleset: RuleSet, facts: DocumentFacts) -> Label:
    """The label one document gets from the rules alone, before overrides."""
    tenant = ruleset.tenant_map.get(facts.repo)
    if tenant is None:
        raise LabelError(
            f"{facts.path}: repo {facts.repo!r} is not in tenant.map — "
            "refusing to assign a tenant by default"
        )

    entitlement, entitlement_id = _decide(ruleset.entitlement, facts, tenant)
    classification, classification_id = _decide(ruleset.classification, facts, tenant)
    return Label(
        path=facts.path,
        content_sha=facts.content_sha,
        classification=classification,
        entitlement=entitlement,
        tenant=tenant,
        deny_groups=ruleset.deny_groups,
        effective_date=ruleset.effective_date,
        label_source=LabelSource(
            entitlement=entitlement_id, classification=classification_id
        ),
    )


def parse_overrides(text: str) -> tuple[Override, ...]:
    """Parse access/overrides.jsonl. Blank lines and `#` comments are skipped."""
    overrides: list[Override] = []
    for number, line in enumerate(text.splitlines(), start=1):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        try:
            record = json.loads(stripped)
        except json.JSONDecodeError as exc:
            raise LabelError(f"overrides.jsonl:{number}: {exc}") from exc

        unknown = set(record) - _OVERRIDE_KEYS
        if unknown:
            raise LabelError(
                f"overrides.jsonl:{number}: unknown key(s) {sorted(unknown)}"
            )
        for required in ("path", "content_sha", "label", "label_source"):
            if required not in record:
                raise LabelError(f"overrides.jsonl:{number}: missing {required}")

        gates = record["label"]
        if not isinstance(gates, dict) or not gates:
            raise LabelError(
                f"overrides.jsonl:{number}: label must be a non-empty object"
            )
        unknown = set(gates) - _OVERRIDABLE_GATES
        if unknown:
            raise LabelError(f"overrides.jsonl:{number}: not a gate: {sorted(unknown)}")

        source = str(record["label_source"])
        if not source.startswith("human:"):
            raise LabelError(
                f"overrides.jsonl:{number}: label_source must start with 'human:' "
                "so hand assignment stays distinguishable from rule assignment"
            )
        overrides.append(
            Override(
                path=str(record["path"]),
                content_sha=str(record["content_sha"]),
                gates=gates,
                reason=source,
            )
        )
    return tuple(overrides)


def _apply_override(label: Label, override: Override) -> Label:
    """Replace the named gates and record `human:<reason>` for each."""
    if override.content_sha != label.content_sha:
        raise LabelError(
            f"{override.path}: override content_sha {override.content_sha[:12]}… does "
            f"not match the manifest's {label.content_sha[:12]}… — the document "
            "changed under a hand-assigned label, so the label is stale"
        )

    changes: dict[str, Any] = {}
    source_changes: dict[str, str] = {}
    for gate, value in override.gates.items():
        if gate == "classification" and value not in CLASSIFICATIONS:
            raise LabelError(f"{override.path}: classification {value!r} is not legal")
        if gate == "entitlement" and value not in ENTITLEMENTS:
            raise LabelError(f"{override.path}: entitlement {value!r} is not legal")
        if gate == "deny_groups":
            value = tuple(str(group) for group in value)
        if gate == "effective_date" and value is not None:
            value = value if isinstance(value, date) else date.fromisoformat(str(value))
        changes[gate] = value
        source_changes[gate] = override.reason

    return replace(
        label,
        **changes,
        label_source=replace(label.label_source, **source_changes),
    )


def assign_all(
    ruleset: RuleSet,
    documents: Iterable[DocumentFacts],
    overrides: Iterable[Override] = (),
) -> tuple[Label, ...]:
    """Label every document, apply overrides, then verify coverage.

    Output is sorted by (tenant, path) so the frozen file is byte-stable: the
    same corpus and rules must always produce the same labels.jsonl, or
    `labels_sha` is meaningless as a pin.
    """
    documents = list(documents)
    if not documents:
        raise LabelError("no documents to label")

    fired: Counter[str] = Counter()
    labels: dict[str, Label] = {}
    for facts in documents:
        if not facts.path.startswith(CORPUS_PREFIX):
            raise LabelError(
                f"{facts.path}: outside {CORPUS_PREFIX} — refusing to give a "
                "non-Assets document an Assets entitlement by default"
            )
        if facts.content_sha in labels:
            raise LabelError(f"{facts.path}: duplicate content_sha in the manifest")
        label = assign_label(ruleset, facts)
        fired[label.label_source.entitlement] += 1
        fired[label.label_source.classification] += 1
        labels[facts.content_sha] = label

    for override in overrides:
        if override.content_sha not in labels:
            raise LabelError(
                f"{override.path}: override content_sha is not in the manifest"
            )
        sha = override.content_sha
        labels[sha] = _apply_override(labels[sha], override)

    if len(labels) != len(documents):
        raise LabelError(f"labelled {len(labels)} of {len(documents)} documents")

    dead = [rid for rid in ruleset.rule_ids() if fired[rid] == 0]
    if dead:
        raise LabelError(
            f"rule(s) matched nothing: {dead} — a rule that never fires is either "
            "stale or wrong, and hides the fact that its documents fell through "
            "to a default"
        )

    return tuple(sorted(labels.values(), key=lambda label: (label.tenant, label.path)))
