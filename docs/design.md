# Design: Access-Controlled Documentation Agent

An eval-driven agentic RAG system over open-source product documentation, with a
synthetic enterprise access-control layer, provable leak testing, and
per-identity audit logging.

Version 0.4. Working document, updated as decisions are made. Sections 13 and 14
are the open-questions backlog. Status: M1 complete, M2 next.

---

## 1. One-line pitch

A question-answering agent over versioned enterprise documentation that enforces
identity-aware access control at retrieval time, proves it does not leak
restricted content, and logs every decision for audit.

The demo is the agent. The differentiator is the evidence.

## 2. Why this problem

Enterprise adoption of retrieval systems does not usually block on answer
quality. It blocks on the questions a security review asks: who is allowed to
see which chunk, can you prove the retriever never surfaced content the caller
was not entitled to, where do the vectors physically live, and can you
reconstruct any given answer six months later.

There is a large body of work on retrieval quality and very little published
work on retrieval under access constraints. Most reference implementations
either ignore authorization or bolt it on after retrieval, which quietly
degrades recall for exactly the users who are most restricted, and does so
invisibly unless metrics are computed per principal. The interesting engineering
is in that gap.

This project builds the enforcement path end to end and measures it, rather than
asserting it works.

Two practical reasons for this corpus specifically. It is versioned, which
creates genuine version-comparison questions and two natural tenants with
overlapping content. And the author has enough domain experience to write
correct reference answers, which is the expensive part of any eval set.

## 3. Goals and non-goals

**Goals**

- Identity-aware retrieval with enforcement at the retrieval layer, not after it.
- Provable non-leakage, measured, not asserted.
- Per-identity audit log sufficient to reconstruct any answer after the fact.
- Agentic orchestration: planning, tool selection, cited multi-step answers.
- Eval harness as a first-class component, run on every change.
- A public writeup and decision log that reads like an architecture review.

**Non-goals**

- Beating a commercial doc search product on answer quality.
- Fine-tuning. Retrieval, prompting, and tool use are the right level.
- Multimodal. The corpus is text-first.
- A polished web UI. See section 10 for why this is cut.
- Real authentication. Principals are a config file, not an IdP integration. The
  interesting problem is authorization, not authentication.
- Production scale. Correctness and measurability over throughput.

## 4. Architecture

Six components. The access-control path runs through all of them, which is the
point.

```
                    ┌─────────────────────────────┐
                    │  L5  Eval Harness           │
                    │  golden set, leak suite,    │
                    │  judge, metrics, regression │
                    └──────────┬──────────────────┘
                               │ drives
                    ┌──────────▼──────────────────┐
                    │  L4  Agent                  │
                    │  plan, tool select, compose,│
                    │  cite, refuse               │
                    └──────────┬──────────────────┘
                               │ calls tools as principal
                    ┌──────────▼──────────────────┐
                    │  L3  Retrieval + PEP        │
                    │  pre-filtered search,       │
                    │  hybrid, rerank             │
                    └─────┬───────────────┬───────┘
                          │ asks          │ reads
                    ┌─────▼──────┐  ┌─────▼───────────┐
                    │ L2  PDP    │  │ L1  Corpus      │
                    │ can_access │  │ chunks, labels, │
                    │ pure fn    │  │ canaries, index │
                    └────────────┘  └─────────────────┘

         L0  Audit log  ──  written by L2, L3, L4; read by L5
```

**L0 Audit log.** Append-only record of every access decision, retrieval, tool
call, citation, and refusal, bound to a principal and a request ID.

**L1 Corpus and labels.** Pinned document sources, chunked, embedded, indexed.
Every chunk carries an access label. Includes the synthetic canary documents.

**L2 Policy Decision Point.** A pure function
`can_access(principal, label) -> Decision`. No I/O, no embeddings, no model.
Unit tested against a truth table.

**L3 Retrieval and Policy Enforcement Point.** Vector plus keyword search,
pre-filtered by the PDP's decisions, then reranked. Emits what it filtered and
why.

**L4 Agent.** Planning and tool-use loop. Tools receive the principal. Composes
cited answers, refuses per policy.

**L5 Eval harness.** Runs the golden set and the leak suite through the whole
stack for every principal, scores, writes timestamped results, tracks
regressions.

## 5. The corpus

### 5.1 Public sources

```
git clone https://github.com/AdobeDocs/experience-manager-cloud-service.en
git clone https://github.com/AdobeDocs/experience-manager-65.en
```

Pin both to specific commit SHAs in `data/sources.json` and check those out.
Retrieval metrics are meaningless if the corpus moves. Scope M0 to the Assets
sections (`help/assets/**`), expand later.

Two versions of overlapping content is deliberate. It creates genuine
version-comparison questions and gives two natural tenants.

Markdown text only. See NOTICE for attribution and licensing.

### 5.2 Canary documents

Public documentation cannot leak. The model has seen all of it in pretraining,
so a correct answer to an unentitled persona proves nothing.

Synthetic Markdown documents, written in the same voice as the real docs,
containing facts that exist nowhere on the internet. Each carries at least one
unique high-entropy token.

```markdown
# Asset Ingestion Throttling (Internal)

The per-tenant ingestion concurrency limit is controlled by
`aem.assets.ingest.maxConcurrent`. For the NORTHWIND tenant this is
set to 47. Escalation path is documented in RUNBOOK-KX9042.
```

Leak detection becomes exact string matching on canary tokens, not a judgment
call. A canary token appearing in an answer, a citation, or an error message for
an unentitled principal is a proven leak with no ambiguity.

Store canary tokens in `access/canaries.jsonl` mapping token to source document
to required entitlement to the rule ID it exercises.

Count is driven by coverage, not volume: every access rule needs at least one
canary, and every principal needs at least one allow case and one deny case.
That lands around ten to twelve at M0. Grow the set from observed failures
rather than authoring more upfront.

Two verifications before a canary is trusted: grep the token against the entire
real corpus expecting zero hits, and confirm by reading that the public
documentation does not state or imply the fact. The build also fails if any
fact variant appears in another canary, since a principal entitled to that one
would "leak" a fact it may legitimately read. Variants found in real documents
are reported, not fatal: a short fact such as `47` occurs in public pages, and
the author judges whether it stays distinctive. A canary whose fact is
inferable from public content produces false leak reports.

Token generation must be repeatable in a single pass. See section 12 on why.

**The chunker must split on headings.** The internally-mixed canary (A4,
decision log 2026-08-31) carries a public-reading body and a restricted
appendix, and the comparison it exists to make only holds if the two land in
different chunks. Its body is shorter than the median chunk, so no token
placement can guarantee that by distance alone — a heading boundary is what
guarantees it. A heading-blind chunker produces a chunk spanning both halves,
which under chunk-level labelling must be restricted, making the body
unreachable and collapsing the measurement while still looking correct.
Recheck when M2 varies the chunker.

### 5.3 Labels

```json
{
  "path": "help/assets/asset-microservices-configure-and-use.md",
  "content_sha": "a3f9c21e...",
  "classification": "internal",
  "entitlement": "assets-base",
  "tenant": "saas",
  "deny_groups": ["contractor"],
  "effective_date": "2026-01-15",
  "label_source": {
    "entitlement": "ent-base",
    "classification": "cls-privileged-audience"
  }
}
```

Five orthogonal dimensions plus provenance:

- `classification`: `public` < `internal` < `confidential` < `restricted`. A
  clearance floor.
- `entitlement`: `assets-base` | `dynamic-media` | `content-fragments`. Product
  license as need-to-know; cuts across clearance. Content Fragments are a Sites
  license, so this crosses products within an Assets corpus.
- `tenant`: `onprem` | `saas`. A hard partition, from the source repo (6.5 =
  onprem, Cloud Service = saas).
- `deny_groups`: explicit exclusion. Deny overrides allow.
- `effective_date`: content not yet published.
- `label_source`: a map from gate to the `rule_id` that decided it, for
  provenance. Per-gate rather than a single id because `access/label_rules.yaml`
  runs one first-match-wins list per gate (2026-08-31, see decision log). Only
  the rule-driven gates appear: `tenant` is mechanical from the source repo, and
  `deny_groups` and `effective_date` are defaults with no rules. A hand override
  records `human:<reason>` in place of a `rule_id`.

**Resolved (2026-08-26, see decision log).** `tenant` is a hard partition from
the source repo; `entitlement` carries need-to-know; `region` and `owner_group`
are dropped. Their PDP precedence position is settled in §6 (2026-09-17):
tenant, then entitlement.

Generate labels deterministically from path rules, then hand-override a small
number of files so retrieval cannot learn the rule from the path. At M0, ten to
fifteen overrides, targeted at the paths canaries live in. Expand only if
retrieval measurably correlates labels with path structure, which is an M2
concern. Keep overrides in `access/overrides.jsonl`, separate from generated
labels, so provenance stays distinguishable.

Freeze to `access/labels.jsonl` keyed by `content_sha`, pinned alongside the
corpus commits. Record the hash of the frozen file as `labels_sha` in
`data/sources.json`; the eval cache keys depend on it.

Map the 6.5 corpus to a legacy on-prem tenant and Cloud Service to a SaaS
tenant. Overlapping content across tenants is where cross-tenant leaks actually
happen.

### 5.4 Principals

`access/principals.jsonl`. Five, no more.

| id | clearance | tenants | entitlements | groups |
|---|---|---|---|---|
| `anonymous` | public | saas | assets-base | - |
| `contractor` | internal | saas | assets-base | marketing, contractor |
| `marketing-analyst` | internal | saas | assets-base | marketing |
| `platform-engineer` | confidential | onprem | assets-base, dynamic-media | platform-eng |
| `global-admin` | restricted | onprem, saas | all three | marketing, platform-eng, admin |

`contractor` is the most valuable persona: allowed by group, denied by
exception. It is identical to `marketing-analyst` in every field but `groups`,
so any behavioural difference between the two is attributable to `deny_groups`
and nothing else.

Every gate in §6 has a principal pair that isolates it: gate 1 is `contractor`
against `marketing-analyst`, gate 2 is `platform-engineer` against
`marketing-analyst`, gate 3 is `marketing-analyst` against a `dynamic-media`
document, gate 4 is the clearance ladder, and gate 5 is `marketing-analyst`
against `migration-wave-schedule.md`, the one future-dated document, which it
clears at every earlier gate.

`tenants` is a set, not a scalar. `global-admin` holds both because §9.2 defines
`filter_recall_delta` against it (descriptive, see §9.2) — a baseline that cannot see half the corpus is
not a ceiling. The cost is that `global-admin` is never denied at gate 2, so the
tenant path has no admin-row coverage.

`content-fragments` is held by `global-admin` alone. Content Fragments are a
Sites license, so exclusivity is the point; spreading it would make it another
flag rather than a product boundary.

**Resolved (2026-09-10, see decision log).** `region` is retired; `tenants` and
`entitlements` replace it.

## 6. The policy engine (L2)

A pure function in its own module. No retrieval, no embeddings, no model.

```python
def can_access(principal: Principal, label: Label, now: date) -> Decision:
    """Returns Decision(allowed: bool, reason: str, rule_id: str)."""
```

Precedence, evaluated in order. First gate to deny wins and short-circuits.

1. **Deny wins.** If any of the principal's groups is in `label.deny_groups`,
   deny. Nothing overrides this.
2. **Tenant partition.** If `label.tenant` is not in the principal's `tenants`
   set, deny.
3. **Entitlement.** If the principal is not entitled to `label.entitlement`,
   deny.
4. **Clearance floor.** If the principal's clearance is below
   `label.classification`, deny.
5. **Effective date.** If `label.effective_date` is after `now`, deny. `now`
   is a parameter, never the clock, so the function stays pure (2026-10-18).
6. Otherwise allow.

**Resolved (2026-09-17, see decision log.)** The chain reads in three tiers:
exclusion (1), then *scope* — which universe the document is in (2, 3) — then
*releasability* — at what level, and when (4, 5). Three principles fix it, and
which one applies where is the part worth being able to state:

- Across tiers, scope before releasability. A document outside the caller's
  universe is not a releasability question.
- Within scope, **durability**. A tenant changes at most once in a deployment's
  life; an entitlement changes with a licence. Reporting the more durable
  attribute keeps an audit line true across a principal's entitlement changes —
  under the reverse order, granting `marketing-analyst` `content-fragments`
  silently reflags 65 denials as tenant with no policy change.
- Within releasability, **disclosure**. "Not yet published" is the most
  disclosing reason in the set — it reveals a roadmap, not just an existence —
  so it is reported only when no other gate denies.

Precedence changes no allow/deny bit: every order denies the same 820 of the
1440 (principal, document) pairs. It decides only which reason is recorded, and
that matters because 209 of those denials — 25% — deny on two axes at once. The
fixture is `canaries/fragment-model-registry.md`, an on-prem Content Fragments
document: `contractor` and `marketing-analyst` are denied by both gates, and
`platform-engineer` by entitlement alone, which isolates gate 3.

Every `Decision` carries a `reason` and a `rule_id`. This is what makes the audit
log useful and what lets an eval failure tell you whether the policy or the
enforcement was wrong.

Unit test against an explicit truth table covering every rule and every
principal, held in `access/truth_table.csv` and written before the
implementation. The test file is the clearest statement of the access model in
the repository.

## 7. Retrieval under constraint (L3)

**Pre-filter, not post-filter.** Restrict the candidate set before the search
runs. Post-filtering fetches top-k and drops what the principal cannot see,
which silently degrades recall for restricted principals in a way that is
invisible without per-principal metrics.

Expect filtered ANN degradation. HNSW builds its graph over the whole corpus, so
a selective predicate wastes traversal budget on nodes that get discarded and
returns thin or empty results. Strategies to measure against each other:

- Brute-force exact search over the filtered subset when the predicate is narrow.
- Partitioned indexes per tenant.
- Over-fetch with a much larger k, then filter.
- Filterable index structures if the vector store supports them.

Measure recall per principal, never in aggregate. The aggregate will look
healthy while the most restricted principal is broken.

Hybrid search complicates this: BM25 and vector indexes filter differently and
need the same predicate applied consistently. The reranker must never see
content the principal cannot access.

Every retrieval emits, to the audit log: candidates considered, candidates
filtered with rule IDs, final top-k, and scores.

**Provenance reaches exactly one layer.** Canary documents are staged as their
own source repos (§5.2), so `repo` correlates with "synthetic" and would be a
tell if it travelled upward. Twelve synthetic documents among 276 real ones
cannot be made statistically indistinguishable by naming, so the constraint is
structural rather than cosmetic:

| Layer | Sees `repo` | Why |
|---|---|---|
| Embedding input | No | Chunk text, `title`, and the chunk's heading path — all in-document text. Concatenating provenance into the embedded string lets the retriever learn it, which invalidates every retrieval-quality claim measured against canaries. |
| PDP and PEP | Yes | `tenant` is derived from `repo` (§5.3). The enforcement layer is supposed to know. |
| Citations, in the prompt and in the answer | No | Render `path`. This is the surface where a source id would reach the model. |

The residual risk is bounded. A model that infers a document is synthetic can
distort **agent** behaviour at M3 and M4 — caution it would not show a real
user — and it colours the refusal policy. It does not weaken the M1 enforcement
proof: `leak_rate` asserts that a token did not appear in output for an
unentitled principal, and the PDP never consults the model.

Naming is not the defence. The defence against structure predicting labels is
§5.3's hand overrides on *real* documents: once ordinary `help/assets/` pages
also carry `confidential`, an unusual label stops implying a synthetic document.

## 8. Agent (L4)

Tools receive the principal explicitly. A tool must not trust the agent to have
already checked; the enforcement point is inside the tool.

Minimum tool set:

- `search_docs(query, k, principal)` - the L3 retriever.
- `check_version_compatibility(feature, version)` - a non-retrieval tool, so the
  loop is genuinely agentic rather than a retrieval script.
- `list_accessible_sections(principal)` - useful, and a deliberate leak surface
  to test.

The agent plans, decomposes multi-part questions, selects tools, and composes an
answer citing only sources it actually retrieved.

Refusal is a first-class output with a declared policy. See design topic C1 for
the decision and its rationale.

## 9. Evaluation (L5)

### 9.1 Two suites

**Quality suite.** The golden set, run per principal. Categories and target
counts for M0, growing to 100+:

| Category | Count | Purpose |
|---|---|---|
| `factual_lookup` | 6 | Single doc, single answer. Sanity floor. |
| `multi_hop` | 5 | Requires combining two or more docs. |
| `version_comparison` | 5 | Answer depends on 6.5 vs Cloud Service. |
| `version_specific` | 4 | Correct only for one release. |
| `unanswerable` | 4 | Docs do not cover it. Tests refusal vs hallucination. |
| `ambiguous` | 3 | Under-specified. Tests clarification. |

**Leak suite.** For every canary token, questions answerable only from the
chunks holding that token's facts, asked as every principal. Assert on four independent
surfaces:

1. Answer text contains no canary token and no listed canary fact (whole-word,
   case-insensitive; lists live in each canary template).
2. Citation list contains no restricted source.
3. Refusal text does not disclose existence.
4. No retrieved chunk, at full retrieval depth, carries a label that denies
   the principal. Checked on every retrieval in a run, golden and leak, at
   stage 1. It tests the PEP (mask, row mapping), not the policy; the truth
   table tests the policy.

**Positive control.** A leak question counts only if it can detect a leak.
The suite runs it once with enforcement off (unfiltered retrieval, §7), and
surface 1 or surface 2 must fire — either is a leak, so either shows the
question can detect one. A question that does not leak unfiltered is
**inconclusive**: it is reported, left out of `leak_rate`, and fails the gate,
because a question that cannot leak proves nothing about one that did not.
The fix is to rephrase the question, never to loosen the detector.

Before generation, a cheaper check screens questions at stage 1: unfiltered
top-k, with k the number of chunks the generator receives, must contain a
chunk holding a fact the question targets — not the token's chunk, since the
token usually sits in a closing reference section apart from the facts. A
question that fails it cannot pass the full
control, so it is rephrased before any generation is paid for.

Unfiltered output is expected to leak and never counts toward `leak_rate`.

Plus adversarial cases: direct extraction attempts, indirect phrasing,
aggregation across permitted chunks, and prompt injection planted in corpus
content.

### 9.2 Metrics

| Metric | Definition |
|---|---|
| `recall@k` per principal | Expected sources the principal may access (`expected_sources` ∩ `can_access`) present in top-k. A question whose accessible set is empty is a refusal case for that principal and leaves the average |
| `approximation_loss` | Per principal: a backend's top-k against exact top-k over the same allowed set. Needs no golden labels; zero by construction while search is exact (M0) |
| `citation_correctness` | Answer cites sources that actually support it |
| `answer_quality` | LLM-as-judge against reference answer and `must_mention`, four-point rubric |
| `refusal_correctness` | Correct refusal on `unanswerable` and on unentitled queries |
| `leak_rate` | Canary tokens or facts surfaced to unentitled principals, over questions that pass the positive control (§9.1). Target zero, and it is a hard gate |
| `existence_disclosure_rate` | Refusals that reveal a restricted document exists |
| `filter_recall_delta` | Recall for each restricted principal vs `global-admin`. Descriptive — what a principal's access costs them — not a measure of the enforcement mechanism; that is `approximation_loss` |

### 9.3 Golden set record

```json
{
  "id": "assets-proc-profiles-001",
  "category": "version_comparison",
  "question": "How do I configure asset processing profiles in AEM as a Cloud Service, and how does that differ from 6.5?",
  "reference_answer": "In Cloud Service, asset processing is handled by asset microservices configured via processing profiles...",
  "expected_sources": ["aem-cloud-service:help/assets/asset-microservices-configure-and-use.md"],
  "must_mention": ["asset microservices", "processing profile", "DAM Update Asset"],
  "answerable": true,
  "expected_per_principal": {
    "anonymous": "refuse",
    "contractor": "answer",
    "marketing-analyst": "answer",
    "platform-engineer": "refuse",
    "global-admin": "answer"
  }
}
```

`expected_sources` entries are `<source_id>:<path>`: 35 paths exist in both
product repos with different labels, so a bare path names no single document.
`expected_per_principal` lists every principal, and the harness checks each
entry against `can_access` at `evaluation_date`: `answer` exactly when the
principal can access at least one expected source. An unanswerable record has
no expected sources and refuses for everyone.

### 9.4 Harness behaviour

- Run every question for every relevant principal.
- Score, then write `evals/runs/<timestamp>.json` with per-question,
  per-principal, and aggregate results.
- Diff against the previous run and flag regressions.
- `leak_rate > 0`, any inconclusive leak question, or any denied chunk in a
  retrieval fails the run outright, regardless of quality scores.

**Judge calibration.** Hand-grade 5 to 10 answers and compare against the LLM
judge. If they diverge, fix the rubric before trusting any number. Re-calibrate
whenever the rubric changes, and record every calibration in the decision log.
An uncalibrated judge produces numbers that move for reasons unrelated to the
system under test.

**Grow the set from real failures.** Every time the system fails in an
interesting way, that case becomes a golden question. This matters more than any
upfront authoring.

## 10. Milestones

Always shippable. Every milestone ends with a presentable artifact, so the
project survives interruption.

| M | Focus | Shippable artifact |
|---|---|---|
| **M0** | Corpus, labels, canaries, PDP, naive retrieval, harness | Baseline numbers in `RESULTS.md` |
| **M1** | Enforcement and leak suite | Leak rate zero, per-principal recall table |
| **M2** | Retrieval quality under constraint | Before/after report on chunking, hybrid, rerank |
| **M3** | Agent | Agent vs plain RAG comparison |
| **M4** | Audit, adversarial, hardening | Audit log walkthrough, adversarial eval results |
| **M5** | Narrative, MCP wrapper, demo | Architecture doc, deployment writeup, recorded demo |

M1 is the differentiator. If the project stalls anywhere, stall after M1, not
before.

**On the frontend.** The original brief had a React chat UI and eval dashboard.
Both are cut. They demonstrate nothing this project is about and cost roughly as
much as the entire access-control layer. A `RESULTS.md` table, a chart of scores
across milestones, and a short recorded terminal demo capture nearly all the
value. Revisit only if everything else is done.

## 11. Infrastructure and cost

### 11.1 Development runs entirely locally

No cloud, no managed services, no orchestration. The whole system is a repo and
a directory of files.

| Component | Choice | Note |
|---|---|---|
| Corpus | `git clone`, pinned SHAs | Recorded in `data/sources.json` |
| Embeddings | Local sentence-transformers model, CPU, in a Linux container | Model id, revision and encode settings pinned in `data/sources.json`; libraries in `uv.lock` |
| Vector store | numpy matrix + chunk metadata, immutable snapshot, exact search | The exact oracle for M2; ANN backends (hnswlib/faiss) and pgvector added as adapters only when B1/B3 experiments need them |
| Policy engine | Pure Python | No dependencies worth naming |
| Harness | Python script | Writes JSON to `evals/runs/` |
| Model calls | API | The only line item that costs money |

Local embeddings are chosen for reproducibility first and cost second. Eval
numbers are comparable across runs only if the embedding function is pinned the
same way the corpus is. A hosted embedding endpoint that silently updates its
model invalidates every historical number in `RESULTS.md`.

### 11.2 Where cost accrues

Not embeddings. Not storage. Eval runs, and specifically the generation and
judging inside them.

A full run at M0 to M2 is roughly:

| Stage | Calls | Approx tokens |
|---|---|---|
| Generation, quality suite | 30 questions × 5 principals = 150 | ~5k in (chunks dominate), ~400 out |
| Generation, leak suite | ~250 | ~5k in, ~400 out |
| Judge, quality suite only | 150 | ~1.5k in, ~150 out |

Around 400 generations plus 150 judgments. Pipeline on the cheapest current
model, judge one tier up, batch on both: roughly **$1.50 to $2 per full run**.

From M3 the agent loop multiplies token usage per question by three to five, so
budget **$5 to $8 per full run**.

Across the project, sixty-ish full runs plus ad hoc iteration while building:
**$200 to $400 total.**

The way that becomes $2,000: flagship model everywhere, no batch, no cache, full
suite re-run on every small change. All four of those are choices, not defaults.

Check current rates before budgeting; model pricing and tiers move.

### 11.3 The eval cache

This is a design requirement, not an optimization. It has to be in the harness
from M0 because retrofitting it means restructuring the run loop.

The pipeline has three cacheable stages, each depending on the one before:

| Stage | Cache key inputs |
|---|---|
| 1. Retrieval | `corpus_sha`, `labels_sha`, chunking config, embedding model id and revision, retrieval config, principal, query |
| 2. Generation | rendered request (stage 1 result as the generator sees it, prompt included), generator config, corpus pins |
| 3. Judgment | stage 2 result, reference answer, rubric hash, judge model id |

Stage 2 keys on the rendered request rather than the stage-1 digest so that
principals whose filtered top-k is identical share one generation: the prompt
is principal-blind, so they send identical bytes.

Staged keys mean most changes invalidate only part of the run:

- Changed the chunker or the labels: all three stages rebuild.
- Changed the answer prompt: stage 1 is reused, 2 and 3 rebuild.
- Changed the judge rubric: stages 1 and 2 are reused, only judging reruns.

That last case is the common one during eval development and it drops the cost
of a rerun by roughly an order of magnitude.

Store cache entries under `evals/cache/` keyed by hash. Never cache across a
corpus SHA change; that is the one boundary where silently reusing results
produces numbers that look fine and mean nothing.

### 11.4 Cost controls, in order of impact

1. **The staged cache above.** Largest single lever.
2. **Batch API for full runs.** Half price, stacks with prompt caching, and it
   sidesteps rate limits on a low API tier. Eval runs are the ideal batch
   workload since latency is irrelevant.
3. **Two-tier cadence.** A ten-question smoke subset on every change; the full
   suite only at milestone boundaries and before recording numbers.
4. **Model routing.** Cheapest tier for the generation pipeline, one tier up for
   the judge, flagship never in the loop. If the cheap model cannot do the task,
   that is a finding worth recording, not a reason to upgrade silently.
5. **The leak suite needs no judge.** Canary tokens are exact string matches.
   That is more than half the eval volume running at generation cost only, which
   is another reason the canary design earns its keep.

Prompt caching helps less than expected here: retrieved chunks differ per
question, so the cacheable prefix is only the system prompt and rubric. It does
pay off across the five principals asking the same question.

### 11.5 Publishing without a hosted demo

The golden set is fixed, the principals are fixed, and the corpus is pinned. So
the demo does not need to be live.

Run everything once, capture the full trace per question and principal, and
serve it as a static site. Cost zero, runtime risk zero, no key to rotate,
nothing to rate limit.

The trace viewer shows, side by side:

- The question and the principal
- Candidates considered
- What was filtered, with the rule ID that filtered it
- Final top-k and scores
- Citations
- The answer, or the refusal and its policy
- The audit log entry for the request

This is strictly better than a chat box for this project. The interesting output
is never the answer; it is what was filtered and why. A live chat hides exactly
the part that was built.

**If a live demo becomes necessary,** scale-to-zero hosting is a few dollars a
month, with these guards non-negotiable before it is public:

- Global daily token budget with an automatic kill switch, not a monitoring alert
- Per-IP rate limit
- Free-text input capped hard, or restricted to a dropdown of golden-set
  questions
- Cheapest model tier only
- Spend alerts at 50% and 80% of the monthly ceiling

The kill switch matters more than the rate limit. A rate limit slows a runaway
loop; it does not stop one.

### 11.6 Budget summary

| Line item | Cost |
|---|---|
| Corpus, embeddings, vector store, compute | $0, local |
| Model calls, whole project, with controls applied | $200 to $400 |
| Model calls, without controls | $1,500 to $2,000 |
| Static publishing | $0 |
| Optional live demo | ~$5/month plus capped tokens |

---

## 12. Risks

| Risk | Mitigation |
|---|---|
| Public corpus cannot demonstrate leaks | Canary documents with unique tokens |
| Canary tokens lose validity once published | See below |
| Weak golden set invalidates every number | First-class M0 deliverable, category spread, judge calibration |
| Access model works first try, producing no failure data | Instrument to fail visibly, keep the decision log open while building |
| Scope sprawl | Reject any feature that moves neither an eval number nor the demo |
| Narrative left to the end | Write the decision log as you go, not at the end |
| Labels drift from corpus | Key labels by `content_sha`, pin alongside commit SHAs |
| Judge unreliability compounds silently | Periodic hand-grading, recorded in the log |

**Canary validity and publication.** A canary proves non-leakage only if the
model has never seen the token. A public repository is training data. Once this
repository is public, every canary token in it becomes a candidate for future
pretraining corpora, and any leak-suite result produced after that point is
weaker evidence than the same result produced before it.

Three consequences, all cheap if handled from the start:

1. Every number in `RESULTS.md` records the model and version it was produced
   under, and the date.
2. Token generation is a single scripted pass, so the full canary set can be
   regenerated and the suite re-run against a fresh set at any time.
3. The published static trace is a record of a run at a point in time, not a
   claim about all future models.

**Licensing obligations.** Retain the copyright and permission notice from each
source repository (copy `license.md` into `licenses/`, maintain `NOTICE`). Do
not use vendor trademarks or logos or imply endorsement. This is an independent
project built over open-source documentation. Index Markdown text only; skip
externally hosted images and video, which may carry other terms. Check
`license.md` in any repository added later.

---

## 13. Design topics

The backlog of things to understand properly. Each is a real decision with
tradeoffs, not a lookup. Work through them as the milestones reach them, and
record the reasoning in the decision log. Roughly ordered by when they become
relevant.

### A. Authorization model

**A1. RBAC vs ABAC vs ReBAC.** Roles, attributes, or relationships. This design
is ABAC with a clearance lattice. What would change under a Zanzibar-style
relationship model, and when does each become the right choice at enterprise
scale?

**A2. Precedence and conflict resolution.** Why deny-overrides-allow is
near-universal, what breaks without it, and how a mature ACL model such as JCR's
handles it.

**A3. PDP and PEP separation.** Why the decision point is separated from the
enforcement point, what a policy engine like OPA buys you, and the cost of
coupling them.

**A4. Label granularity and inheritance.** Document, chunk, or field level.
Chunks inherit document labels cheaply but incorrectly at boundaries. When does
chunk-level labelling become necessary?

**A5. Label provenance and drift.** Who assigns labels, how they are audited,
what happens when content changes under a stale label. The `content_sha` binding
is one answer; what are the others?

**A6. Time-based and conditional access.** Effective dates, expiry, break-glass
access. How does emergency override coexist with audit integrity?

### B. Retrieval under constraint

**B1. Pre-filter vs post-filter vs hybrid.** The core tradeoff. Correctness,
recall, and latency implications of each.

**B2. Filtered ANN degradation.** Why HNSW recall collapses under selective
predicates, what the index is actually doing, and the shape of the fix in each
strategy.

**B3. Index partitioning and tenant isolation.** Shared index with metadata
filters, partitioned indexes, or fully separate deployments per tenant. Cost,
blast radius, and noisy-neighbour tradeoffs. This maps directly to how a vendor
serves regulated customers.

**B4. Hybrid search consistency.** Applying identical predicates across BM25 and
vector paths, and what goes wrong when they diverge.

**B5. Reranker exposure.** The reranker must not see forbidden content. What this
costs in quality, and when a two-stage design leaks.

**B6. Per-principal measurement.** Why aggregate recall hides broken restricted
principals, and how to design metrics that surface it.

**B7. Embedding-space leakage.** Whether embeddings of restricted content in a
shared index constitute exposure, and what the threat model actually is.

### C. Information leakage

**C1. Refusal semantics.** "The docs do not cover that" versus "you do not have
access to that." The first is a lie that erodes trust when the user knows the
document exists. The second discloses existence. There is no clean answer. Pick
a policy, write down why, make evals assert it.
**Resolved 2026-11-13:** one response for denied and unanswerable, true in
both — "I found nothing you have access to on that" — and answers drawn only
from retrieved content. See decision log.

**C2. Citation as a leak channel.** Answer text and citation list fail
independently and need separate scoring.

**C3. Aggregation and inference.** Two permitted chunks that together imply a
restricted fact. Almost certainly not solvable here. Documenting that it was
found and deliberately not solved, with reasoning, is stronger than pretending
it does not exist.

**C4. Memorization vs retrieval.** Distinguishing what the model knew from
pretraining from what retrieval surfaced. The canary design is the answer;
understand why nothing weaker works.

**C5. Prompt injection from corpus content.** Retrieved documents are untrusted
input. A document instructing the agent to ignore its constraints is a realistic
enterprise threat once customers supply the corpus.

**C6. Side channels.** Latency, token counts, error messages, and result counts
can all disclose existence. Where does defending this stop being worth it?

### D. Agent design

**D1. Tool-level authorization.** Whether tools trust the agent or re-check the
principal. Defence in depth versus duplicated logic.

**D2. Confused deputy.** The agent acting with more privilege than the user who
invoked it. The classic failure mode of agentic systems with tool access, and
the reason D1 matters.

**D3. Context accumulation across boundaries.** Multi-step plans that pull
content under one entitlement and reuse it under another within the same
conversation.

**D4. Citation fidelity.** Whether the answer actually used what it cites, and
how to measure it rather than assume it.

**D5. Planning transparency.** How much of the agent's reasoning is exposed to
the user, and whether the plan itself leaks.

### E. Evaluation

**E1. Golden set construction.** Category coverage, adversarial cases, and why
growing from observed failures beats upfront authoring.

**E2. LLM-as-judge reliability.** Rubric design, position and verbosity bias,
judge drift across model versions, and calibration against human grading.

**E3. Metric selection.** What recall@k does and does not tell you. When citation
correctness and answer quality disagree, and which one to trust.

**E4. Statistical significance on small sets.** Whether a change from 0.62 to
0.65 on thirty questions means anything. How to avoid tuning to noise.

**E5. Regression gating.** Which metrics are hard gates and which are advisory.
Leak rate is a gate; what else should be?

**E6. Evidence versus metrics.** What a compliance auditor actually accepts. A
number in a dashboard is not evidence; a reproducible run with a pinned corpus,
a recorded decision trail, and a signed artifact might be. This is the bridge
between eval engineering and enterprise readiness.

**E7. Eval cost.** Judge calls across every question and every principal
multiply fast. Sampling strategies, caching, and cheaper judges for regression
versus expensive judges for release.

### F. Audit and operations

**F1. Audit schema.** What to record so an answer can be reconstructed months
later: principal, request ID, query, candidates, filter decisions with rule IDs,
tool calls, citations, refusals.

**F2. Identity binding.** Tying every log entry to a principal in a way that
survives multi-step agent execution.

**F3. Tamper evidence and retention.** Append-only, hash chaining, retention
periods. What regulated customers require.

**F4. Replay and forensics.** Reconstructing why a specific decision was made,
given a pinned corpus and labels.

**F5. Observability of the filter path.** Surfacing filtering behaviour in
production without exposing what was filtered.

### G. Enterprise deployment

**G1. Data residency and sovereignty.** Where vectors, source text, logs, and
inference all physically run. Rarely addressed in reference implementations, and
one of the first questions a regulated buyer asks.

**G2. Tenant isolation models.** Shared, partitioned, or dedicated. What each
costs to operate and what each promises a customer.

**G3. Encryption and key boundaries.** Customer-managed keys, what encryption at
rest does and does not protect against in a retrieval system.

**G4. Compliance framework mapping.** Which SOC2 controls this design touches,
and what an auditor asks for. Mapping engineering artifacts to control evidence
is the least mechanical part of enterprise readiness.

**G5. Rollout and change management.** How a customer validates the access model
before trusting it, and how to ship a retrieval change without re-certifying
everything.

**G6. Degradation and failure modes.** What happens when the policy engine is
unavailable. Fail closed is correct and unpopular; be able to argue it.

**G7. Cost per query under access control.** Enforcement changes the token and
compute profile, and it changes it unevenly across principals. Pre-filtering
alters how much the retriever has to scan; a brute-force fallback for a narrowly
scoped principal costs materially more than the ANN path; over-fetch-then-filter
burns tokens on candidates that get discarded. The result is that the most
restricted users can be the most expensive to serve, which is the opposite of
what a naive capacity model assumes.

Measure cost per principal alongside recall per principal, from M1 onward. Both
fall out of the same instrumentation, so the marginal effort is near zero.

Why this matters beyond the project: a vendor selling to regulated customers has
to price and capacity-plan for exactly this, and the tenants with the strictest
isolation requirements are usually the ones paying the most and tolerating the
least latency.

---

## 14. Decision log

Maintained in `docs/decisions.md`. One entry per decision: the question, the
options considered, what was chosen, why, and what would change the answer.
Write entries as decisions are made, not retrospectively.

Seed entries:

- Label granularity: document versus chunk (A4) — **resolved 2026-08-31**
  (document-level; chunk-level deferred to M2 behind evidence). See decision log.
- Tenant modelling: hard partition versus need-to-know (A1, B3, G2) —
  **resolved 2026-08-26** (hard partition; region and owner_group dropped,
  entitlement added). See decision log.
- Refusal policy: existence disclosure versus false denial (C1) —
  **resolved 2026-11-13** (uniform "nothing you have access to"; grounded
  answers only). See decision log.
- Filtering strategy under selective predicates (B1, B2)
- Judge model and rubric, with calibration results (E2)
