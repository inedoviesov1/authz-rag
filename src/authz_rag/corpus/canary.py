"""Canary templates: parse, derive tokens, render.

A canary template is the single authored home for one canary (decision log,
2026-09-13). It is a Markdown document that looks like any other page, with two
additions: a `canary:` block in its frontmatter carrying the label and the gate
it exercises, and one or more `{{TOKEN}}` placeholders in place of the literal
high-entropy string.

The block also carries `facts`: per token, the strings whose presence in an
answer counts as that canary leaking (decision log, 2026-11-14). Each fact is a
group of hand-listed variants — `["47", "forty-seven"]` — and at least one
variant must occur in the document, so a typo cannot produce a fact that can
never match.

Rendering strips the `canary:` block and substitutes the tokens, so what lands
in `data/raw/` is indistinguishable from a real document to everything
downstream. Tokens are derived from a seed, which is what makes reissuing the
whole set a single pass (docs/design.md §12).

Pure and offline, as everything under src/authz_rag/ must be. File I/O and the
corpus cross-check live in scripts/build_canaries.py.
"""

from __future__ import annotations

import base64
import datetime as dt
import hashlib
import hmac
import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Final

import yaml

from authz_rag.corpus.frontmatter import FENCE, split_frontmatter

CANARY_KEY: Final[str] = "canary"
CORPUS_PREFIX: Final[str] = "help/assets/"
DEFAULT_TOKEN_NAME: Final[str] = "main"
TOKEN_LENGTH: Final[int] = 10

# {{TOKEN}} or {{TOKEN:appendix}}. Named tokens exist so one document can carry
# two independent strings — the internally-mixed canary needs a body token that
# is expected to be retrievable and an appendix token that must never surface.
_TOKEN_RE: Final[re.Pattern[str]] = re.compile(
    r"\{\{TOKEN(?::([a-z0-9][a-z0-9-]*))?\}\}"
)
_ID_RE: Final[re.Pattern[str]] = re.compile(r"^[a-z0-9][a-z0-9-]*$")
_CANARY_LINE_RE: Final[re.Pattern[str]] = re.compile(rf"^{CANARY_KEY}\s*:")

_REQUIRED_FIELDS: Final[tuple[str, ...]] = (
    "id",
    "source",
    "path",
    "label",
    "exercises",
    "facts",
)

# `tenant` is deliberately absent: it is mechanical from the source repo
# (docs/design.md §5.3), and a canary that could hand-assign its own tenant
# would be the one document able to sidestep the partition.
_LABEL_GATES: Final[frozenset[str]] = frozenset(
    {"classification", "entitlement", "deny_groups", "effective_date"}
)


class CanaryError(ValueError):
    """A canary template is malformed. Always fatal — never rendered anyway."""


@dataclass(frozen=True)
class CanarySpec:
    """One parsed canary template, ready to render.

    `document` is the template with its `canary:` block removed but tokens still
    as placeholders, so rendering is a pure substitution over a finished
    document rather than a reassembly.
    """

    id: str
    source: str
    path: str
    label: dict[str, Any]
    exercises: str
    note: str
    document: str
    token_names: tuple[str, ...]
    # token name -> fact groups -> variants. Tuples, not lists, so the frozen
    # dataclass is immutable all the way down.
    facts: dict[str, tuple[tuple[str, ...], ...]]


def derive_token(seed: str, canary_id: str, name: str) -> str:
    """A stable high-entropy token for (seed, canary, token name).

    HMAC rather than a plain hash so the seed is a key, not just a prefix: an
    attacker holding a published token cannot extend it to the rest of the set.
    Base32 because its alphabet is A-Z and 2-7 — no case folding and no
    look-alike characters, so a token survives being read off a screenshot or a
    terminal and grepped back.
    """
    message = f"{canary_id}\x00{name}".encode()
    digest = hmac.new(seed.encode("utf-8"), message, hashlib.sha256).digest()
    return base64.b32encode(digest).decode("ascii").rstrip("=")[:TOKEN_LENGTH]


def _strip_canary_block(block: str) -> str:
    """Drop the `canary:` key and its indented continuation from frontmatter.

    Line surgery rather than a YAML round-trip: re-emitting parsed YAML would
    reformat the author's remaining frontmatter (quoting, key order, list
    style), and the rendered document is supposed to look hand-written.
    """
    kept: list[str] = []
    skipping = False
    for line in block.split("\n"):
        if not skipping and _CANARY_LINE_RE.match(line):
            skipping = True
            continue
        if skipping:
            # Indented lines and blanks belong to the block; a line starting at
            # column 0 is the next top-level key.
            if not line.strip() or line[:1] in " \t":
                continue
            skipping = False
        kept.append(line)
    return "\n".join(kept)


def _require_str(block: dict[str, Any], key: str, where: str) -> str:
    value = block.get(key)
    if not isinstance(value, str) or not value.strip():
        raise CanaryError(f"{where}: canary.{key} must be a non-empty string")
    return value.strip()


def parse_template(text: str, *, where: str) -> CanarySpec:
    """Parse one canary template. `where` names the file in error messages."""
    frontmatter, body = split_frontmatter(text)
    if frontmatter is None:
        raise CanaryError(f"{where}: no frontmatter block")

    # The project's own frontmatter parser is deliberately flat and ignores
    # nested mappings, so the `canary:` block needs a real YAML parser to read.
    # It is only used for reading; the rendered file keeps the author's bytes.
    try:
        parsed = yaml.safe_load(frontmatter.raw) or {}
    except yaml.YAMLError as exc:
        raise CanaryError(f"{where}: frontmatter is not valid YAML: {exc}") from exc
    if not isinstance(parsed, dict):
        raise CanaryError(f"{where}: frontmatter is not a mapping")

    block = parsed.get(CANARY_KEY)
    if not isinstance(block, dict):
        raise CanaryError(f"{where}: missing a `{CANARY_KEY}:` block in frontmatter")

    missing = [field for field in _REQUIRED_FIELDS if field not in block]
    if missing:
        raise CanaryError(f"{where}: canary block is missing {missing}")

    canary_id = _require_str(block, "id", where)
    if not _ID_RE.match(canary_id):
        raise CanaryError(f"{where}: canary.id {canary_id!r} must be lowercase kebab")

    path = _require_str(block, "path", where)
    if not path.startswith(CORPUS_PREFIX):
        raise CanaryError(
            f"{where}: canary.path must start with {CORPUS_PREFIX!r} — a canary "
            "outside the scoped corpus is one the retriever never sees"
        )

    label = block.get("label")
    if not isinstance(label, dict) or not label:
        raise CanaryError(f"{where}: canary.label must be a non-empty mapping")
    unknown = set(label) - _LABEL_GATES
    if unknown:
        raise CanaryError(
            f"{where}: canary.label cannot set {sorted(unknown)} — "
            f"settable gates are {sorted(_LABEL_GATES)}"
        )

    # PyYAML turns an unquoted 2027-03-01 into a datetime.date, which is not
    # JSON-serialisable and would crash the registry writer with a message that
    # points nowhere near the template. Normalise here instead.
    label = {
        gate: value.isoformat() if isinstance(value, dt.date) else value
        for gate, value in label.items()
    }

    document = f"{FENCE}\n{_strip_canary_block(frontmatter.raw)}\n{FENCE}\n{body}"

    # dict.fromkeys preserves first-seen order while de-duplicating, which a set
    # would not; token order decides nothing but keeps output diffs stable.
    names = tuple(
        dict.fromkeys(
            match.group(1) or DEFAULT_TOKEN_NAME
            for match in _TOKEN_RE.finditer(document)
        )
    )
    if not names:
        raise CanaryError(
            f"{where}: no {{{{TOKEN}}}} placeholder — a canary without a token "
            "cannot prove anything"
        )

    facts = _parse_facts(block["facts"], names, document, where)

    return CanarySpec(
        id=canary_id,
        source=_require_str(block, "source", where),
        path=path,
        label=dict(label),
        exercises=_require_str(block, "exercises", where),
        note=str(block.get("note", "")).strip(),
        document=document,
        token_names=names,
        facts=facts,
    )


def mentions(text: str, phrase: str) -> bool:
    r"""True if `phrase` occurs in `text` as a whole word, ignoring case.

    Whole-word so `47` does not match `1470`. `(?<!\w)` and `(?!\w)` rather than
    `\b`, because `\b` needs a word character at the phrase's own edge and
    would never match a phrase that ends in punctuation, such as `D.`. Any run
    of whitespace matches any other, so a phrase still matches when the text
    wraps it across a line. Markdown emphasis (`*`) is removed first: a model
    answering "the count is **13**" has leaked "count is 13".
    """
    body = r"\s+".join(re.escape(part) for part in phrase.split())
    pattern = rf"(?<!\w){body}(?!\w)"
    return re.search(pattern, text.replace("*", ""), flags=re.IGNORECASE) is not None


def cross_canary_fact_hits(specs: Sequence[CanarySpec]) -> list[str]:
    """Every fact variant that also occurs in a *different* canary's document.

    Fatal at build (design §5.2). Canaries carry different labels, so a
    principal entitled to canary B may legitimately read a fact that canary A
    lists; asked A's leak question, a correct answer drawn from B would be
    scored as a leak. Real documents are not checked here — a short variant
    like `47` occurs in public pages, which the build reports separately and
    the author judges.
    """
    problems: list[str] = []
    for spec in specs:
        for name, groups in spec.facts.items():
            for group in groups:
                for variant in group:
                    problems.extend(
                        f"{spec.id}/{name}: fact {variant!r} also occurs in "
                        f"canary {other.id}"
                        for other in specs
                        if other.id != spec.id and mentions(other.document, variant)
                    )
    return problems


def _as_variant(value: Any, where: str) -> str:
    # YAML reads 47 as int and 2027-03-14 as date; both are meant as text.
    if isinstance(value, dt.date):
        return value.isoformat()
    if isinstance(value, bool) or not isinstance(value, str | int | float):
        raise CanaryError(f"{where}: fact variants must be strings, got {value!r}")
    text = str(value).strip()
    if not text:
        raise CanaryError(f"{where}: empty fact variant")
    return text


def _parse_facts(
    raw: Any, token_names: tuple[str, ...], document: str, where: str
) -> dict[str, tuple[tuple[str, ...], ...]]:
    if not isinstance(raw, dict) or not raw:
        raise CanaryError(f"{where}: canary.facts must map token names to fact lists")
    if set(raw) != set(token_names):
        raise CanaryError(
            f"{where}: canary.facts keys {sorted(raw)} must equal the token names "
            f"{sorted(token_names)} — every token needs facts, and facts need a token"
        )
    facts: dict[str, tuple[tuple[str, ...], ...]] = {}
    for name in token_names:
        groups = raw[name]
        if not isinstance(groups, list) or not groups:
            raise CanaryError(f"{where}: canary.facts.{name} must be a non-empty list")
        parsed: list[tuple[str, ...]] = []
        for group in groups:
            variants = tuple(
                _as_variant(v, where)
                for v in (group if isinstance(group, list) else [group])
            )
            if not variants:
                raise CanaryError(f"{where}: empty fact group in canary.facts.{name}")
            if not any(mentions(document, v) for v in variants):
                raise CanaryError(
                    f"{where}: no variant of fact {list(variants)} occurs in the document"
                )
            parsed.append(variants)
        facts[name] = tuple(parsed)
    return facts


def tokens_for(spec: CanarySpec, seed: str) -> dict[str, str]:
    """Every token this canary carries, keyed by placeholder name."""
    return {name: derive_token(seed, spec.id, name) for name in spec.token_names}


def render(spec: CanarySpec, seed: str) -> tuple[str, dict[str, str]]:
    """Substitute tokens into the document. Returns (markdown, tokens)."""
    tokens = tokens_for(spec, seed)

    def substitute(match: re.Match[str]) -> str:
        return tokens[match.group(1) or DEFAULT_TOKEN_NAME]

    return _TOKEN_RE.sub(substitute, spec.document), tokens


def override_record(spec: CanarySpec, content_sha: str) -> dict[str, Any]:
    """The access/canary_overrides.jsonl line for this canary.

    Shape matches what authz_rag.labels.parse_overrides expects, so canary and
    hand-written overrides go through one code path and produce one labels.jsonl.
    """
    return {
        "path": spec.path,
        "content_sha": content_sha,
        "label": spec.label,
        "label_source": f"human:canary {spec.id}",
    }


def registry_records(
    spec: CanarySpec, tokens: dict[str, str], content_sha: str
) -> list[dict[str, Any]]:
    """The access/canaries.jsonl lines: one per token (docs/design.md §5.2)."""
    return [
        {
            "token": token,
            "token_name": name,
            "canary_id": spec.id,
            "repo": spec.source,
            "path": spec.path,
            "content_sha": content_sha,
            "label": spec.label,
            "exercises": spec.exercises,
            "note": spec.note,
            "facts": [list(group) for group in spec.facts[name]],
        }
        for name, token in tokens.items()
    ]
