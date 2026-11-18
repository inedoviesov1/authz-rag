"""Label assignment: rules in, frozen labels out.

    load_rules(text)              -> RuleSet      validated access/label_rules.yaml
    assign_all(ruleset, docs, ov) -> tuple[Label] rules, then overrides, then checks
    serialize(labels)             -> str          the access/labels.jsonl bytes
    labels_sha(text)              -> str          the pin for data/sources.json
    parse_labels(text)            -> tuple[Label] access/labels.jsonl read back

Reading and writing files is the caller's job — see scripts/build_labels.py.
"""

from authz_rag.labels.assign import (
    CORPUS_PREFIX,
    LabelError,
    Override,
    assign_all,
    assign_label,
    parse_overrides,
)
from authz_rag.labels.freeze import labels_sha, parse_labels, serialize
from authz_rag.labels.model import DocumentFacts, Label, LabelSource
from authz_rag.labels.rules import RuleError, RuleSet, load_rules

__all__ = [
    "CORPUS_PREFIX",
    "DocumentFacts",
    "Label",
    "LabelError",
    "LabelSource",
    "Override",
    "RuleError",
    "RuleSet",
    "assign_all",
    "assign_label",
    "labels_sha",
    "load_rules",
    "parse_labels",
    "parse_overrides",
    "serialize",
]
