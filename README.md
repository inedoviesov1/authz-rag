# authz-rag

Identity-aware retrieval over versioned documentation. Enforces access control
at retrieval time, proves it does not leak restricted content, and logs every
decision for audit.

An independent project built over open-source documentation. Not affiliated
with or endorsed by any vendor. See NOTICE for source attribution.

## Status

M0 in progress.

## Layout

- `access/` — the access-control model as readable config: principals, label
  rules, frozen labels, canary registry, truth table.
- `canaries/` — synthetic documents containing facts that exist nowhere else,
  used to prove non-leakage.
- `data/` — pinned corpus sources and derived artifacts. Only `sources.json`
  and the manifest are committed; everything else is reproducible from them.
- `src/authz_rag/` — policy engine, corpus pipeline, retrieval, audit, agent,
  eval harness.
- `evals/` — golden set, leak suite, run outputs.
- `docs/decisions.md` — why each design decision was made, and what would
  change it.
