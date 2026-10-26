"""Drive the PDP off access/truth_table.csv, and check the table itself.

Two kinds of test live here:

- Table checks run now, with no PDP. They hold the table to what the design
  says it must be: every row well-formed, `expected_allowed` agreeing with
  `expected_rule_id`, every §6 gate and every principal exercised, the corpus
  rows exhaustive over the frozen labels, and PDP rule_ids disjoint from label
  rule_ids (decision log, 2026-10-18).
- One parametrized test calls `can_access` per row. It skips while
  src/authz_rag/policy/decide.py does not exist, and only then — an import
  error inside an existing decide.py fails rather than skips.

The table is the specification and decide.py the implementation, so nothing
here derives an expected value: every expectation is read from the table.
"""

from __future__ import annotations

import csv
import json
from collections import Counter
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Final

import pytest

from authz_rag.labels import Label, LabelSource, load_rules
from authz_rag.labels.model import CLASSIFICATIONS, ENTITLEMENTS, TENANTS
from authz_rag.policy import Decision, Principal, parse_principals

REPO_ROOT = Path(__file__).resolve().parents[1]
TABLE_PATH = REPO_ROOT / "access" / "truth_table.csv"
PRINCIPALS_PATH = REPO_ROOT / "access" / "principals.jsonl"
LABELS_PATH = REPO_ROOT / "access" / "labels.jsonl"
RULES_PATH = REPO_ROOT / "access" / "label_rules.yaml"
SOURCES_PATH = REPO_ROOT / "data" / "sources.json"
DECIDE_PATH = REPO_ROOT / "src" / "authz_rag" / "policy" / "decide.py"

# The six outcomes of §6, in chain order. Names are the author's, from the
# table's `# rule ids:` header; this tuple is the closed set the table may use.
PDP_RULE_IDS: Final[tuple[str, ...]] = (
    "pdp:groups",
    "pdp:tenant",
    "pdp:entitlement",
    "pdp:classification",
    "pdp:date",
    "pdp:allow",
)
COLUMNS: Final[tuple[str, ...]] = (
    "case_id",
    "source",
    "principal",
    "tenant",
    "entitlement",
    "classification",
    "deny_groups",
    "effective_date",
    "now",
    "expected_allowed",
    "expected_rule_id",
    "example_path",
    "note",
)

# A label tuple: everything the PDP reads from a label, nothing it does not.
# deny_groups is a frozenset so `a|b` and `b|a` are the same tuple.
LabelTuple = tuple[str, str, str, frozenset[str], date | None]


class TableError(ValueError):
    """truth_table.csv is malformed."""


@dataclass(frozen=True)
class Row:
    case_id: str
    source: str
    principal: str
    label: Label
    now: date
    expected_allowed: bool
    expected_rule_id: str
    example_path: str
    note: str

    @property
    def label_tuple(self) -> LabelTuple:
        return _tuple_of(self.label)


def _tuple_of(label: Label) -> LabelTuple:
    return (
        label.tenant,
        label.entitlement,
        label.classification,
        frozenset(label.deny_groups),
        label.effective_date,
    )


# --- loading ----------------------------------------------------------------


def _data_lines(text: str) -> list[str]:
    """Drop `#` comments and blank lines; csv has no notion of either."""
    return [
        line for line in text.splitlines() if line.strip() and not line.startswith("#")
    ]


def _parse_date(value: str, where: str, *, required: bool) -> date | None:
    if not value:
        if required:
            raise TableError(f"{where}: date is required")
        return None
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise TableError(f"{where}: {value!r} is not YYYY-MM-DD") from exc


def _parse_bool(value: str, where: str) -> bool:
    if value not in ("true", "false"):
        raise TableError(f"{where}: expected `true` or `false`, got {value!r}")
    return value == "true"


def _parse_groups(value: str, known: frozenset[str], where: str) -> tuple[str, ...]:
    if not value:
        return ()
    groups = [part.strip() for part in value.split("|")]
    if any(not g for g in groups) or len(set(groups)) != len(groups):
        raise TableError(
            f"{where}: deny_groups {value!r} has an empty or repeated entry"
        )
    unknown = set(groups) - known
    if unknown:
        raise TableError(f"{where}: deny_groups {sorted(unknown)} held by no principal")
    return tuple(sorted(groups))


def _check_vocabulary(record: dict[str, str], where: str) -> None:
    for column, legal in (
        ("source", frozenset({"corpus", "synthetic"})),
        ("tenant", TENANTS),
        ("entitlement", ENTITLEMENTS),
        ("classification", frozenset(CLASSIFICATIONS)),
    ):
        if record[column] not in legal:
            raise TableError(
                f"{where}: {column} {record[column]!r} not in {sorted(legal)}"
            )


def load_truth_table(text: str, principals: dict[str, Principal]) -> tuple[Row, ...]:
    """Parse the table strictly. Structural problems raise here; semantic ones
    (coverage, consistency) are tests below, so a failure lists every bad row
    instead of stopping at the first."""
    reader = csv.DictReader(_data_lines(text))
    if reader.fieldnames is None or tuple(reader.fieldnames) != COLUMNS:
        raise TableError(f"header must be exactly: {','.join(COLUMNS)}")
    known_groups = frozenset().union(*(p.groups for p in principals.values()))

    rows: list[Row] = []
    seen: set[str] = set()
    for record in reader:
        case_id = record["case_id"]
        where = f"truth_table.csv[{case_id or '?'}]"
        if not case_id or case_id in seen:
            raise TableError(f"{where}: case_id missing or duplicated")
        seen.add(case_id)
        # DictReader pads a short row with None and files a long row's extras
        # under the key None; either means the columns may have shifted.
        if None in record or None in record.values():
            raise TableError(
                f"{where}: field count differs from the header's {len(COLUMNS)}"
            )
        padded = [col for col, value in record.items() if value != value.strip()]
        if padded:
            # Rejected rather than stripped: a stray space otherwise surfaces
            # far from its cause, as an unknown principal or an unmatched path.
            raise TableError(f"{where}: leading/trailing whitespace in {padded}")
        if record["principal"] not in principals:
            raise TableError(f"{where}: unknown principal {record['principal']!r}")
        _check_vocabulary(record, where)
        label = Label(
            # The PDP must decide on the label's gates alone, so the fields a
            # row does not carry get placeholders it has no business reading.
            path=f"truth-table/{case_id}",
            content_sha="",
            classification=record["classification"],
            entitlement=record["entitlement"],
            tenant=record["tenant"],
            deny_groups=_parse_groups(record["deny_groups"], known_groups, where),
            effective_date=_parse_date(record["effective_date"], where, required=False),
            label_source=LabelSource(
                entitlement="truth-table", classification="truth-table"
            ),
        )
        now = _parse_date(record["now"], where, required=True)
        assert now is not None  # required=True guarantees it; this narrows the type
        rows.append(
            Row(
                case_id=case_id,
                source=record["source"],
                principal=record["principal"],
                label=label,
                now=now,
                expected_allowed=_parse_bool(record["expected_allowed"], where),
                expected_rule_id=record["expected_rule_id"],
                example_path=record["example_path"],
                note=record["note"],
            )
        )
    return tuple(rows)


def _load_labels() -> list[Label]:
    labels = []
    for line in LABELS_PATH.read_text(encoding="utf-8").splitlines():
        r = json.loads(line)
        labels.append(
            Label(
                path=r["path"],
                content_sha=r["content_sha"],
                classification=r["classification"],
                entitlement=r["entitlement"],
                tenant=r["tenant"],
                deny_groups=tuple(r["deny_groups"]),
                effective_date=date.fromisoformat(r["effective_date"])
                if r["effective_date"]
                else None,
                label_source=LabelSource(**r["label_source"]),
            )
        )
    return labels


# Loaded at import, not inside a fixture: `parametrize` below needs the rows
# when pytest *collects* this module, before any fixture exists. Import-time
# I/O is banned under src/, not in tests. A malformed table therefore surfaces
# as a collection error naming the bad row, which is as loud as it gets.
PRINCIPALS: Final[dict[str, Principal]] = parse_principals(
    PRINCIPALS_PATH.read_text(encoding="utf-8")
)
ROWS: Final[tuple[Row, ...]] = load_truth_table(
    TABLE_PATH.read_text(encoding="utf-8"), PRINCIPALS
)
CORPUS_ROWS: Final[tuple[Row, ...]] = tuple(r for r in ROWS if r.source == "corpus")


def _report(bad: list[str]) -> str:
    return "\n  " + "\n  ".join(bad)


# --- the table on its own ---------------------------------------------------


def test_every_rule_id_is_a_pdp_rule_id() -> None:
    bad = [
        f"{r.case_id}: {r.expected_rule_id!r}"
        for r in ROWS
        if r.expected_rule_id not in PDP_RULE_IDS
    ]
    assert not bad, f"rule_id outside {PDP_RULE_IDS}:" + _report(bad)


def test_expected_allowed_agrees_with_rule_id() -> None:
    # One rule per gate (decision log, 2026-10-18), so the bit is implied by
    # the rule; a row where they disagree is a typo in the table, not a PDP bug.
    bad = [
        f"{r.case_id}: allowed={r.expected_allowed} rule_id={r.expected_rule_id}"
        for r in ROWS
        if r.expected_allowed != (r.expected_rule_id == "pdp:allow")
    ]
    assert not bad, "expected_allowed contradicts expected_rule_id:" + _report(bad)


def test_every_gate_is_exercised() -> None:
    counts = Counter(r.expected_rule_id for r in ROWS)
    missing = [rule for rule in PDP_RULE_IDS if counts[rule] == 0]
    summary = ", ".join(f"{rule}={counts[rule]}" for rule in PDP_RULE_IDS)
    assert not missing, f"no row decided by {missing} ({summary})"


def test_every_principal_is_both_allowed_and_denied() -> None:
    outcomes = {
        pid: {r.expected_allowed for r in ROWS if r.principal == pid}
        for pid in PRINCIPALS
    }
    bad = [
        f"{pid}: only {'allow' if seen == {True} else 'deny' if seen else 'no rows'}"
        for pid, seen in outcomes.items()
        if seen != {True, False}
    ]
    assert not bad, "principal not exercised both ways:" + _report(bad)


def test_corpus_rows_are_exactly_every_label_tuple_times_every_principal() -> None:
    """The 17 x 5 spine: exhaustive over the frozen labels, no pair twice.

    Fails when labels.jsonl gains or loses a tuple, which is the point — the
    table's claim to exhaustiveness is only as current as the labels it was
    written against.
    """
    expected = {
        (t, pid) for t in {_tuple_of(lb) for lb in _load_labels()} for pid in PRINCIPALS
    }
    actual = Counter((r.label_tuple, r.principal) for r in CORPUS_ROWS)
    missing = sorted(map(str, expected - set(actual)))
    extra = sorted(str(k) for k in set(actual) - expected)
    twice = sorted(str(k) for k, n in actual.items() if n > 1)
    assert not (missing or extra or twice), (
        f"missing {len(missing)}, not in labels {len(extra)}, duplicated {len(twice)}:"
        + _report(missing + extra + twice)
    )


def test_example_path_carries_the_rows_label_tuple() -> None:
    # `example_path` is a basename-or-suffix; with the row's tenant it must
    # name exactly one document (80 basenames exist in both repos).
    labels = _load_labels()
    bad = []
    for r in CORPUS_ROWS:
        hits = [
            lb
            for lb in labels
            if lb.tenant == r.label.tenant
            and (lb.path == r.example_path or lb.path.endswith("/" + r.example_path))
        ]
        if len(hits) != 1:
            bad.append(f"{r.case_id}: {r.example_path!r} matches {len(hits)} documents")
        elif _tuple_of(hits[0]) != r.label_tuple:
            bad.append(f"{r.case_id}: {hits[0].path} is labelled {_tuple_of(hits[0])}")
    assert not bad, "example_path does not support the row:" + _report(bad)


def test_synthetic_rows_cite_no_document() -> None:
    bad = [r.case_id for r in ROWS if r.source == "synthetic" and r.example_path]
    assert not bad, "synthetic rows with an example_path:" + _report(bad)


def test_corpus_rows_use_the_pinned_evaluation_date() -> None:
    pinned = date.fromisoformat(
        json.loads(SOURCES_PATH.read_text(encoding="utf-8"))["evaluation_date"]
    )
    bad = [f"{r.case_id}: {r.now}" for r in CORPUS_ROWS if r.now != pinned]
    assert not bad, f"corpus rows off evaluation_date {pinned}:" + _report(bad)


def test_pdp_and_label_rule_ids_are_disjoint() -> None:
    label_ids = load_rules(RULES_PATH.read_text(encoding="utf-8")).rule_ids()
    assert not set(PDP_RULE_IDS) & set(label_ids)
    assert not [rid for rid in label_ids if rid.startswith("pdp:")], (
        "label rule uses the pdp: prefix"
    )


# --- the PDP against the table ----------------------------------------------


@pytest.mark.parametrize("row", ROWS, ids=lambda r: r.case_id)
def test_can_access_matches_the_table(row: Row) -> None:
    if not DECIDE_PATH.exists():
        pytest.skip("decide.py not written yet")
    from authz_rag.policy.decide import can_access  # deferred: the module may not exist

    decision = can_access(PRINCIPALS[row.principal], row.label, row.now)

    assert isinstance(decision, Decision)
    assert (decision.allowed, decision.rule_id) == (
        row.expected_allowed,
        row.expected_rule_id,
    ), row.note
    assert decision.reason, "every Decision carries a reason (§6)"
