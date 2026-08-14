#!/usr/bin/env bash
# Scaffold for authz-rag. Run from the empty repo root.
# Idempotent: safe to re-run, never overwrites existing files.

# Historical: bootstrapped this repo on 2026-07-29. Kept as a record of the
# initial layout. The repository itself is now the source of truth — re-running
# this is a no-op, since it never overwrites existing files.

set -euo pipefail

PKG="authz_rag"

# --- directories -------------------------------------------------------------
mkdir -p src/$PKG/{policy,corpus,labels,retrieval,audit,agent,evals}
mkdir -p access canaries
mkdir -p data/{raw,normalized,index}
mkdir -p evals/{golden,leak,runs,cache}
mkdir -p tests scripts docs

# --- python package markers --------------------------------------------------
for d in src/$PKG src/$PKG/*/; do
  [ -f "$d/__init__.py" ] || touch "$d/__init__.py"
done

# --- keep gitignored dirs present locally ------------------------------------
for d in data/raw data/normalized data/index evals/runs evals/cache; do
  [ -f "$d/.gitkeep" ] || touch "$d/.gitkeep"
done

w() { # write file only if absent
  [ -f "$1" ] && { echo "skip $1"; return; }
  cat > "$1"
  echo "wrote $1"
}

# --- gitignore ---------------------------------------------------------------
w .gitignore <<'EOF'
# derived corpus artifacts: reproducible from data/sources.json
data/raw/
data/normalized/
data/index/
!**/.gitkeep

# eval cache is never shared
evals/cache/

# eval runs: commit milestone runs deliberately, ignore ad hoc ones
evals/runs/*
!evals/runs/.gitkeep
!evals/runs/milestone-*.json

# python
__pycache__/
*.py[cod]
.venv/
venv/
*.egg-info/
.pytest_cache/
.ruff_cache/

# secrets
.env
.env.*

# os / editor
.DS_Store
.idea/
.vscode/
EOF

# --- pyproject ---------------------------------------------------------------
w pyproject.toml <<'EOF'
[project]
name = "authz-rag"
version = "0.1.0"
description = "Identity-aware retrieval over versioned documentation, with provable non-leakage."
requires-python = ">=3.11"
dependencies = []

[project.optional-dependencies]
dev = ["pytest", "ruff"]

[build-system]
requires = ["hatchling"]
build-backend = "hatchling.build"

[tool.hatch.build.targets.wheel]
packages = ["src/authz_rag"]

[tool.pytest.ini_options]
testpaths = ["tests"]
EOF

# --- data/sources.json -------------------------------------------------------
w data/sources.json <<'EOF'
{
  "corpus": [
    {
      "id": "aem-cloud-service",
      "tenant": "TODO",
      "repo": "https://github.com/AdobeDocs/experience-manager-cloud-service.en",
      "commit_sha": "TODO",
      "cloned_at": null,
      "scope": ["help/assets/**"],
      "license_path": "licenses/experience-manager-cloud-service.en-LICENSE.md"
    },
    {
      "id": "aem-65",
      "tenant": "TODO",
      "repo": "https://github.com/AdobeDocs/experience-manager-65.en",
      "commit_sha": "TODO",
      "cloned_at": null,
      "scope": ["help/assets/**"],
      "license_path": "licenses/experience-manager-65.en-LICENSE.md"
    }
  ],
  "labels_sha": null,
  "embedding_model": {
    "id": "TODO",
    "revision": "TODO"
  }
}
EOF

# --- access/ placeholders ----------------------------------------------------
w access/principals.jsonl <<'EOF'
{"id":"anonymous","clearance":"public","groups":[],"region":"global"}
{"id":"contractor","clearance":"public","groups":["marketing","contractor"],"region":"global"}
{"id":"eu-marketing-analyst","clearance":"internal","groups":["marketing"],"region":"eu"}
{"id":"us-platform-engineer","clearance":"confidential","groups":["platform-eng"],"region":"us"}
{"id":"global-admin","clearance":"restricted","groups":["marketing","platform-eng","admin"],"region":"global"}
EOF

w access/truth_table.csv <<'EOF'
# One row per (principal, label fixture). Fill by hand before writing the PDP.
# expected_rule_id must name the rule that decides, not just the outcome.
case_id,principal,classification,owner_group,region,deny_groups,effective_date,expected_allowed,expected_rule_id,note
EOF

w access/label_rules.yaml <<'EOF'
# Deterministic path-prefix rules. First match wins; last rule is the default.
# rule_id values land in labels.jsonl as label_source, and in audit log entries.
rules: []
#  - rule_id: assets-admin-internal
#    match: "help/assets/admin/**"
#    label:
#      classification: internal
#      owner_group: platform-eng
#      region: global
#      deny_groups: []
default:
  rule_id: default-public
  label:
    classification: public
    owner_group: null
    region: global
    deny_groups: []
EOF

w access/overrides.jsonl <<'EOF'
# Hand-assigned labels. Kept separate from generated output for provenance.
# {"path":"...","content_sha":"...","label":{...},"label_source":"human:<reason>"}
EOF

w access/canaries.jsonl <<'EOF'
# {"token":"...","doc":"canaries/....md","required":{"clearance":"...","owner_group":"...","region":"..."},"tests_rule_id":"..."}
EOF

# --- docs --------------------------------------------------------------------
w docs/decisions.md <<'EOF'
# Decision log

One entry per decision. Written when the decision is made, not retrospectively.

Template:

## <date> — <question>

**Options considered**

- A:
- B:

**Chosen** A, because ...

**Rejected** B, because ...

**What would change this** ...

---

## Open

- Label granularity: document vs chunk (A4)
- Tenant as hard partition vs need-to-know via owner_group (A1, B3, G2)
- Refusal policy: existence disclosure vs false denial (C1)
- Filtering strategy under selective predicates (B1, B2)
- Judge model and rubric, with calibration results (E2)
EOF

w RESULTS.md <<'EOF'
# Results

Numbers only, with the run they came from. Every table names the corpus SHA,
labels SHA, and embedding model revision it was produced under.

## M0 baseline

Pending.
EOF

w README.md <<'EOF'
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
EOF

mkdir -p licenses
w NOTICE <<'EOF'
This project indexes documentation from the following sources. Their copyright
and permission notices are retained in licenses/.

- AdobeDocs/experience-manager-cloud-service.en
- AdobeDocs/experience-manager-65.en

Markdown text only. No trademarks or logos are used. No endorsement implied.
EOF

echo
echo "Done. Next: git init, then fill data/sources.json commit SHAs."