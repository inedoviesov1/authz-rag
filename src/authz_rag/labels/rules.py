"""Load and validate access/label_rules.yaml.

The rules file is the readable statement of how labels are assigned, so this
loader validates strictly and fails loudly: unknown keys, unknown gate values,
duplicate rule_ids and predicate-less rules are all errors. A silent
fallthrough in the file that assigns access is a security bug, not a
convenience.

Structure is one first-match-wins rule list per gate, each gate independent
(decision log, 2026-08-27). `tenant` is mechanical from the source repo and has
no default: a document whose repo is unmapped must fail the build rather than
be assigned a tenant.

PyYAML is the standard YAML reader; `safe_load` and not `load` because `load`
can construct arbitrary Python objects from a document.

Pure and offline: this module parses text. Reading the file is the caller's job.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from typing import Any, Final

import yaml

from authz_rag.labels.model import (
    CLASSIFICATIONS,
    ENTITLEMENTS,
    TENANTS,
)


class RuleError(ValueError):
    """The rules file is malformed. Always fatal — never fall back to a default."""


_GATE_BLOCKS: Final[tuple[str, ...]] = (
    "tenant",
    "entitlement",
    "classification",
    "deny_groups",
    "effective_date",
)
_RULE_KEYS: Final[frozenset[str]] = frozenset(
    {"rule_id", "value", "match", "basenames", "frontmatter", "tenant"}
)
_PREDICATE_KEYS: Final[frozenset[str]] = frozenset(
    {"match", "basenames", "frontmatter", "tenant"}
)
_LEGAL_VALUES: Final[dict[str, frozenset[str]]] = {
    "entitlement": ENTITLEMENTS,
    "classification": frozenset(CLASSIFICATIONS),
}


def _glob_to_regex(pattern: str) -> re.Pattern[str]:
    """Compile a path glob where `**` crosses `/` and `*` does not.

    `fnmatch` is not usable here: it translates `*` to `.*`, so
    `help/assets/*.md` would also match `help/assets/dynamic-media/video.md`
    and silently over-apply a rule. Path globbing needs the two-star
    distinction, and `PurePath.full_match` only arrived in 3.13.
    """
    out: list[str] = ["^"]
    i = 0
    while i < len(pattern):
        char = pattern[i]
        if char == "*":
            if pattern[i : i + 2] == "**":
                out.append(".*")
                i += 2
                continue
            out.append("[^/]*")
        elif char == "?":
            out.append("[^/]")
        else:
            out.append(re.escape(char))
        i += 1
    out.append("$")
    return re.compile("".join(out))


@dataclass(frozen=True)
class Rule:
    """One first-match-wins rule within a gate's list.

    Predicates are ANDed. A rule with no predicate would match everything and
    shadow every rule after it, so the loader rejects one — that is what the
    gate's `default` is for, and the default carries its own rule_id because a
    default is a decision too.
    """

    rule_id: str
    value: Any
    tenant: str | None = None
    pattern: re.Pattern[str] | None = None
    basenames: frozenset[str] = frozenset()
    frontmatter: tuple[tuple[str, frozenset[str]], ...] = ()


@dataclass(frozen=True)
class GateRules:
    """A gate's ordered rule list plus its default."""

    rules: tuple[Rule, ...]
    default_rule_id: str
    default_value: Any


@dataclass(frozen=True)
class RuleSet:
    """The whole rules file, validated."""

    tenant_map: dict[str, str]
    entitlement: GateRules
    classification: GateRules
    deny_groups: tuple[str, ...]
    effective_date: date | None

    def rule_ids(self) -> tuple[str, ...]:
        """Every rule_id in the file, defaults included, in file order."""
        ids: list[str] = []
        for gate in (self.entitlement, self.classification):
            ids.extend(rule.rule_id for rule in gate.rules)
            ids.append(gate.default_rule_id)
        return tuple(ids)


def _require_mapping(node: Any, where: str) -> dict[str, Any]:
    if not isinstance(node, dict):
        raise RuleError(f"{where}: expected a mapping, got {type(node).__name__}")
    return node


def _parse_rule(raw: Any, gate: str, index: int) -> Rule:
    where = f"{gate}.rules[{index}]"
    node = _require_mapping(raw, where)

    unknown = set(node) - _RULE_KEYS
    if unknown:
        raise RuleError(f"{where}: unknown key(s) {sorted(unknown)}")
    for required in ("rule_id", "value"):
        if required not in node:
            raise RuleError(f"{where}: missing {required}")
    if not set(node) & _PREDICATE_KEYS:
        raise RuleError(
            f"{where}: no predicate — a rule matching everything would shadow "
            "the rest of the list; use the gate default instead"
        )

    value = node["value"]
    legal = _LEGAL_VALUES[gate]
    if value not in legal:
        raise RuleError(f"{where}: value {value!r} not in {sorted(legal)}")

    tenant = node.get("tenant")
    if tenant is not None and tenant not in TENANTS:
        raise RuleError(f"{where}: tenant {tenant!r} not in {sorted(TENANTS)}")

    basenames = node.get("basenames") or []
    if not isinstance(basenames, list):
        raise RuleError(f"{where}.basenames: expected a list")

    frontmatter_node = _require_mapping(
        node.get("frontmatter") or {}, f"{where}.frontmatter"
    )
    frontmatter: list[tuple[str, frozenset[str]]] = []
    for key, accepted in frontmatter_node.items():
        if not isinstance(accepted, list) or not accepted:
            raise RuleError(f"{where}.frontmatter.{key}: expected a non-empty list")
        frontmatter.append((key, frozenset(str(item) for item in accepted)))

    match = node.get("match")
    return Rule(
        rule_id=str(node["rule_id"]),
        value=value,
        tenant=tenant,
        pattern=_glob_to_regex(str(match)) if match else None,
        basenames=frozenset(str(name) for name in basenames),
        frontmatter=tuple(frontmatter),
    )


def _parse_gate(node: Any, gate: str) -> GateRules:
    block = _require_mapping(node, gate)
    unknown = set(block) - {"rules", "default"}
    if unknown:
        raise RuleError(f"{gate}: unknown key(s) {sorted(unknown)}")

    raw_rules = block.get("rules") or []
    if not isinstance(raw_rules, list):
        raise RuleError(f"{gate}.rules: expected a list")
    rules = tuple(_parse_rule(raw, gate, index) for index, raw in enumerate(raw_rules))

    default = _require_mapping(block.get("default"), f"{gate}.default")
    unknown = set(default) - {"rule_id", "value"}
    if unknown:
        raise RuleError(f"{gate}.default: unknown key(s) {sorted(unknown)}")
    if "rule_id" not in default or "value" not in default:
        raise RuleError(f"{gate}.default: needs both rule_id and value")
    if default["value"] not in _LEGAL_VALUES[gate]:
        raise RuleError(
            f"{gate}.default: value {default['value']!r} not in "
            f"{sorted(_LEGAL_VALUES[gate])}"
        )

    return GateRules(
        rules=rules,
        default_rule_id=str(default["rule_id"]),
        default_value=default["value"],
    )


def _parse_tenant(node: Any) -> dict[str, str]:
    block = _require_mapping(node, "tenant")
    unknown = set(block) - {"from", "map"}
    if unknown:
        raise RuleError(f"tenant: unknown key(s) {sorted(unknown)}")
    if block.get("from") != "repo":
        raise RuleError("tenant.from: only 'repo' is supported")
    mapping = _require_mapping(block.get("map"), "tenant.map")
    if not mapping:
        raise RuleError("tenant.map: empty")
    for repo, tenant in mapping.items():
        if tenant not in TENANTS:
            raise RuleError(f"tenant.map.{repo}: {tenant!r} not in {sorted(TENANTS)}")
    return {str(repo): str(tenant) for repo, tenant in mapping.items()}


def _parse_default_only(node: Any, gate: str) -> Any:
    block = _require_mapping(node, gate)
    unknown = set(block) - {"default"}
    if unknown:
        raise RuleError(f"{gate}: unknown key(s) {sorted(unknown)}")
    if "default" not in block:
        raise RuleError(f"{gate}: missing default")
    return block["default"]


def load_rules(text: str) -> RuleSet:
    """Parse and validate the rules file. Raises RuleError on anything odd."""
    document = yaml.safe_load(text)
    top = _require_mapping(document, "<root>")

    unknown = set(top) - set(_GATE_BLOCKS)
    if unknown:
        raise RuleError(f"<root>: unknown key(s) {sorted(unknown)}")
    missing = set(_GATE_BLOCKS) - set(top)
    if missing:
        raise RuleError(f"<root>: missing gate block(s) {sorted(missing)}")

    deny_groups = _parse_default_only(top["deny_groups"], "deny_groups")
    if deny_groups is None:
        deny_groups = []
    if not isinstance(deny_groups, list):
        raise RuleError("deny_groups.default: expected a list")

    effective_date = _parse_default_only(top["effective_date"], "effective_date")
    if effective_date is not None and not isinstance(effective_date, date):
        raise RuleError(
            "effective_date.default: expected an ISO date or null, got "
            f"{effective_date!r}"
        )

    ruleset = RuleSet(
        tenant_map=_parse_tenant(top["tenant"]),
        entitlement=_parse_gate(top["entitlement"], "entitlement"),
        classification=_parse_gate(top["classification"], "classification"),
        deny_groups=tuple(str(group) for group in deny_groups),
        effective_date=effective_date,
    )

    ids = ruleset.rule_ids()
    duplicates = sorted({rid for rid in ids if ids.count(rid) > 1})
    if duplicates:
        raise RuleError(f"duplicate rule_id(s): {duplicates}")
    return ruleset
