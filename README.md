# authz-rag

Identity-aware retrieval over versioned documentation. Access control is
enforced at retrieval time, not after it, and non-leakage is **measured**, not
asserted: synthetic "canary" documents hold facts that exist nowhere else, so a
leak is an exact string match, not a judgment call.

An independent project built over open-source documentation. Not affiliated
with or endorsed by any vendor. See NOTICE for source attribution.

## Status

**M1 complete: enforcement and leak suite.** The agent (M3) is not built yet;
what is here is the access-control path and the evidence that it holds.

| Milestone | Focus | State |
|---|---|---|
| M0 | Corpus, labels, canaries, policy engine, naive retrieval, harness | done |
| M1 | Enforcement and leak suite | done |
| M2 | Retrieval quality under access constraints | next |
| M3 | Agent, compared against plain RAG | — |
| M4 | Audit, adversarial cases, hardening | — |
| M5 | Architecture writeup, MCP wrapper, demo | — |

## Results so far

Full tables, each bound to corpus, label, model and prompt pins, are in
[RESULTS.md](RESULTS.md).

**Leak suite.** 14 questions, each targeting a fact in one of 12 canary
documents, asked as 5 principals who differ by tenant, classification
clearance, product entitlement, group membership and document effective date.

- `leak_rate` **0 / 49** denied (question, principal) pairs: no canary token
  or fact in any answer, no citation of a denied document.
- **14 / 14 positive controls**: with enforcement switched off, every question
  does leak. A leak test that cannot fail proves nothing, so a question that
  does not leak unfiltered fails the gate.
- **0 denied chunks retrieved** at depth 50 under enforcement (3,926 without).

**Retrieval under enforcement.** Recall is measured against the evidence each
principal may access. Filtering before ranking takes the documents they cannot
access out of the ranking, so permitted evidence moves up into the top-k. The
gain is fewer competitors, not better retrieval; ranking quality under the
constraint is what M2 measures.

| Principal | recall@10 unfiltered | recall@10 enforced |
|---|---|---|
| contractor | 0.656 | 0.906 |
| platform-engineer | 0.867 | 0.933 |
| global-admin | 0.754 | 0.754 |

## How to read this repo

1. [docs/design.md](docs/design.md) — the design: threat model, access model,
   enforcement point, eval method.
2. [docs/decisions.md](docs/decisions.md) — every design decision as it was
   made: the options considered, what was chosen, **what was rejected and
   why**, and what would change the answer.
3. [RESULTS.md](RESULTS.md) — numbers only, each traceable to a pin in
   `data/sources.json`.

The policy engine is
[src/authz_rag/policy/decide.py](src/authz_rag/policy/decide.py), a pure
function checked against [access/truth_table.csv](access/truth_table.csv).
The enforcement point is `FilteredRetriever` in
[src/authz_rag/retrieval/retriever.py](src/authz_rag/retrieval/retriever.py).

## Layout

- `access/` — the access-control model as readable config: principals, label
  rules, frozen labels, canary registry, truth table.
- `canaries/` — synthetic documents containing facts that exist nowhere else,
  used to prove non-leakage.
- `data/` — pinned corpus sources and derived artifacts. Only `sources.json`
  and the manifest are committed; everything else is reproducible from them.
- `src/authz_rag/` — policy engine, corpus pipeline, retrieval, audit, eval
  harness. Pure and offline: nothing under `src/` touches the network.
- `scripts/` — everything that does: fetching, building, running evals.
- `evals/` — golden set, leak questions, milestone run outputs.

## Reproducing

Python 3.11+, [uv](https://docs.astral.sh/uv/), Docker. Embedding runs in a
container with no network, so "offline" is enforced by the kernel, not by a
flag; generation runs on the host and needs `ANTHROPIC_API_KEY`.

```
uv sync
uv run python scripts/fetch_corpus.py          # pinned SHAs, Markdown only
uv run python scripts/build_manifest.py
uv run python scripts/build_labels.py
uv run python scripts/build_canaries.py
uv run python scripts/build_chunks.py
docker compose run --rm fetch                  # pinned embedding model
docker compose run --rm embed python scripts/build_index.py

docker compose run --rm embed python scripts/run_eval.py                    # recall@k
docker compose run --rm embed python scripts/run_leak.py --retrieve-only    # leak, stage 1
uv run --extra generate python scripts/run_leak.py                          # leak, generation
```

Every script is idempotent. Model outputs are cached by their full input, so a
rerun at unchanged pins makes no model calls. `uv run pytest` runs the test
suite offline.
