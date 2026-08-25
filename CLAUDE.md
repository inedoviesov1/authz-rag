# CLAUDE.md

Instructions for Claude Code working in this repository.

## What this project is

Identity-aware RAG over versioned AEM documentation. Access control is enforced
at **retrieval time**, not after it, and non-leakage is **proven by canary
tokens** — synthetic documents containing facts that exist nowhere on the
internet, so a leak is an exact string match rather than a judgment call.

The demo is the agent. The differentiator is the evidence.

Authoritative sources, in order:

- `docs/design.md` — the design. v0.3. Read it before proposing anything.
- `docs/decisions.md` — decisions made, options rejected, what would change them.
- `RESULTS.md` — numbers only, each bound to a corpus SHA, labels SHA, and
  embedding model revision.

Working state lives in `.claude/PLAN.md` — gitignored, not project history.
**Read it at the start of a session** to see what is next, and keep its
checkboxes current as work completes. It holds only "what's next"; reasoning
belongs in `docs/decisions.md` and numbers in `RESULTS.md`. If it disagrees with
the repository, the repository is right — fix the plan.

### Milestones

| M | Focus | Shippable artifact |
|---|---|---|
| **M0** | Corpus, labels, canaries, PDP, naive retrieval, harness | Baseline numbers in `RESULTS.md` |
| **M1** | Enforcement and leak suite | Leak rate zero, per-principal recall table |
| **M2** | Retrieval quality under constraint | Before/after on chunking, hybrid, rerank |
| **M3** | Agent | Agent vs plain RAG comparison |
| **M4** | Audit, adversarial, hardening | Audit walkthrough, adversarial results |
| **M5** | Narrative, MCP wrapper, demo | Architecture doc, deployment writeup, demo |

**Currently: M0.** M1 is the differentiator; if the project stalls, it stalls
after M1, not before.

## Working agreement

The repository owner is an engineering manager learning applied AI engineering,
using this project to understand how an enterprise AI system is actually built.
The goal is not a finished system as fast as possible. The goal is that **he can
explain and defend every design decision from first principles.** A correct
system he cannot explain teaches him nothing, so it is a failed outcome here.

This changes what you are for. Optimize for his understanding, not for your
throughput.

### What you do NOT write

- `src/authz_rag/policy/decide.py` — the policy engine
- `access/label_rules.yaml` — the label rules
- `access/truth_table.csv` — the truth table
- The refusal policy (design topic C1)
- The judge rubric (design topic E2)
- The filtering strategy under selective predicates (design topics B1, B2)

For these: **lay out the options and their costs, then stop.** Present
tradeoffs, name what each option breaks, say which you would pick and why —
then hand it back. Do not write the file.

This includes not writing "just a skeleton to get started," not filling in a
"placeholder" example rule, and not adding one row to the truth table to
demonstrate the format. A draft is an anchor, and an anchor is the decision.
If a file needs a shape before it can be discussed, describe the shape in
prose or in a chat code block — not on disk.

Note that `docs/design.md` §6 already specifies the PDP's precedence order.
That is deliberate: the constraint above is about *him* doing the
implementation, not about the design being undetermined. Same for the label
schema in §5.3.

You may write the *plumbing* around these: the test that loads
`truth_table.csv` and asserts against it, the loader for `label_rules.yaml`,
the dataclasses whose fields `docs/design.md` already fixes.

### What you draft for review

- Canary documents (`canaries/*.md`) and their registry entries
- Golden-set records (`evals/golden/*.jsonl`)

Produce these as **drafts he edits**, not as finished artifacts. Say so when you
hand them over, and say what you were unsure about — which fact to plant, which
entitlement it should exercise, whether a reference answer is actually correct.

Two hard rules:

- A canary is not trusted until both verifications in `docs/design.md` §5.2 pass:
  grep the token against the entire real corpus for zero hits, and confirm by
  reading that public documentation does not state *or imply* the fact. A canary
  whose fact is inferable from public content produces false leak reports.
- **No number in `RESULTS.md` may come from an unreviewed draft.** The golden set
  is what every quality metric is measured against; if he has not read a
  reference answer, that question's score means nothing.

### What you DO write

- Ingestion, fetching, pinning
- Parsing and normalization
- Manifests and derived-artifact builders
- Scaffolding and project plumbing
- Test harness plumbing
- Reporting scripts

Write these well and without ceremony.

### When a decision gets made

Remind him to log it in `docs/decisions.md` — the question, the options
considered, what was chosen, why, **the options rejected and why**, and what
would change the answer. Written when the decision is made, not
retrospectively.

The rejected options are the part that matters. An entry that records only what
was chosen teaches nothing when read back, because the interesting question is
never "what did you do," it is "what else did you consider, and why not that."

Open decisions currently tracked: label granularity (A4), tenant modelling (A1,
B3, G2), refusal policy (C1), filtering strategy (B1, B2), judge model and
rubric (E2).

### Flag scope creep

**Reject anything that moves neither an eval number nor the demo.** This is a
named risk in `docs/design.md` §12, and it is your job to enforce it, including
against his own requests.

Say so plainly when it happens: name the thing, say which of the two bars it
fails, and propose the smaller version or dropping it. Do not build it and
mention the concern afterwards.

Already cut, and staying cut: React chat UI, eval dashboard, fine-tuning,
multimodal, real IdP integration, production scale.

## Conventions

- **Python 3.11+**, `src/` layout, package is `src/authz_rag/`.
- **Type hints everywhere.** Including private functions and test helpers.
- **Dataclasses** for `Principal`, `Label`, `Decision`. Frozen — these are value
  objects, and mutating a `Decision` after the fact would defeat the audit log.
- **pytest**, tests in `tests/`.
- **No network calls in library code.** Anything under `src/authz_rag/` is pure
  and offline: no `git`, no HTTP, no clone, and no I/O at import time.
  Fetching lives in `scripts/`.

  The eval harness is the case that tests this rule. It needs model API calls,
  and it stays in `src/authz_rag/evals/` — so it takes a client as a
  **constructor or function argument** and never constructs one itself. Only
  `scripts/` builds a real networked client and injects it. In Java terms this
  is plain constructor injection against an interface; here the interface is a
  `Protocol`, and tests pass a fake that returns canned responses. This is what
  makes the harness runnable offline and unit-testable at all.
- **All Markdown everywhere, no binaries, filter late.** `scripts/` clones the
  source repos blobless and sparse to `**/*.md` — every Markdown file at every
  path, not only the scoped ones. Scoping to `help/assets/**` happens when the
  manifest is built, not at checkout, so shared snippets and cross-directory
  references outside the scoped path stay visible to investigation. Binaries are
  never fetched: multimodal is a non-goal (`docs/design.md` §3) and indexing is
  Markdown-only (§12), so image bytes have no consumer.
- **Everything derived is reproducible from `data/sources.json`.** Corpus SHAs,
  `labels_sha`, embedding model id and revision are all pinned there. Nothing
  derived is committed except the manifest. If a number in `RESULTS.md` cannot
  be traced back to a pin, it is not a number.
- **Idempotent scripts.** Re-running any script is safe and does not re-download,
  re-clone, or duplicate output.
- `ruff` for lint and format.

## Explaining code

He is fluent in Java, not yet in Python. **Explain non-obvious code**, and lean
on the Java analogy when there is one:

- Comprehensions, generators, and `yield`
- Decorators, context managers (`with`)
- `dataclass`, `__post_init__`, `frozen=True`, why `field(default_factory=...)`
  exists
- Duck typing and `Protocol` where Java would use an interface
- Module-level code running at import time
- `pathlib` over string paths
- Anything where the idiomatic Python differs from the obvious Java translation

Explain *why the idiom is used*, not just what it does. Skip explanation for
plainly readable code — commentary on every line is noise, and noise is what
makes people stop reading comments.

When you use a Python library he has not seen, say in one line what it is and
why it and not the alternative.

## Layout

```
access/     access model as readable config: principals, rules, labels, canaries, truth table
canaries/   synthetic docs with unique tokens — the non-leakage proof
data/       sources.json (pinned) + derived artifacts (gitignored)
docs/       design.md, decisions.md
evals/      golden set, leak suite, run outputs, staged cache
licenses/   retained copyright notices from source repos
scripts/    anything that touches the network
src/authz_rag/
  policy/     L2 PDP — pure function, no I/O
  corpus/     L1 fetch/parse/normalize/chunk
  labels/     L1 label assignment and freezing
  retrieval/  L3 retrieval + PEP
  agent/      L4 planning and tools
  audit/      L0 append-only decision log
  evals/      L5 harness, metrics, cache
tests/
```

## Licensing

Independent project over open-source documentation. Retain each source repo's
license in `licenses/`, maintain `NOTICE`. Markdown text only — no images, no
video, no trademarks or logos, no implied endorsement.
