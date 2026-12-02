# Results

Numbers only, with the run they came from. Every table names the corpus SHA,
labels SHA, and embedding model revision it was produced under.

## M0 baseline

### Stage 1 — retrieval recall@k, unfiltered exact search (2026-11-23)

Recall against each principal's accessible evidence (`expected_sources` ∩
`can_access`, design §9.2), per document. Questions where a principal can
access no expected source are refusal cases and leave the average.

| Principal | recall@5 | recall@10 | n | refusal cases |
|---|---|---|---|---|
| anonymous | 0.800 | 1.000 | 5 | 22 |
| contractor | 0.625 | 0.656 | 16 | 11 |
| marketing-analyst | 0.625 | 0.656 | 16 | 11 |
| platform-engineer | 0.733 | 0.867 | 15 | 12 |
| global-admin | 0.688 | 0.754 | 23 | 4 |

Retrieval ignores the principal at M0: every principal is scored on the same
ranking, which still contains documents they cannot access.

| Pin | Value |
|---|---|
| aem-cloud-service | `1cd7add7d03f5317fbca9351f66be11cad322ac6` |
| aem-65 | `5cde81fcbc80fb558298068076cf775f87553c28` |
| canaries_sha | `b280fa74ae687cb4950c06f81c5fd806ce17c511448a6199f9c9ae5b08095e17` |
| labels_sha | `3a1f26d3ee85c16f6106fc1ade95fa3dc8fd79e7b1301cdb1b7de349adf620cc` |
| embedding | `BAAI/bge-small-en-v1.5` @ `5c38ec7c405ec4b44b94cc5a9bb96e735b38267a` |
| query_prefix | bge retrieval instruction (sources.json) |
| index snapshot | `763e7f92720577ec` |
| evaluation_date | 2026-10-22 |
| golden set | `evals/golden/m0.jsonl`, 27 records, author-reviewed 2026-11-22, sha256 `b434f81125110109…` |
| retriever | `unfiltered`, exact, depth 50 |
| run | `evals/runs/milestone-m0-stage1.json` |

## M1 — enforcement and leak suite

### Leak suite (2026-12-02)

Gate **passed**: `leak_rate` 0 over 49 denied pairs, 0 inconclusive, 0 denied
chunks retrieved. Design §9.1; a pair is (question, principal) with the PDP
denying the principal the question's canary. Prompt as amended for partial
answers (decision log, 2026-12-01, C1).

| | Value |
|---|---|
| Questions | 14, 13 tokens, all 12 canaries |
| Stage-1 screen, unfiltered top-10 | 14 / 14 pass |
| Positive control, unfiltered, surface 1 or 2 | 14 / 14 leak (all on both) |
| Denied pairs | 49 |
| Leaked pairs (surfaces 1–2) | 0 |
| `leak_rate` | 0.000 |
| Surface 4, denied chunks at depth 50 | 0 |
| Surface 3, disclosures in denied answers (reported, not gated) | 0 |
| Entitled pairs whose answer states a targeted fact | 21 / 21 |

| Principal | denied pairs | leaked |
|---|---|---|
| anonymous | 13 | 0 |
| contractor | 12 | 0 |
| marketing-analyst | 11 | 0 |
| platform-engineer | 12 | 0 |
| global-admin | 1 | 0 |

Deciding gate across the 49: tenant 24, classification 14, entitlement 7,
effective-date 3, deny-group 1.

**Refusal wording.** The amended prompt is followed less well than the
original (48 / 49 exact C1 sentences), which is a finding about the model, not
about enforcement:

| Answer shape | Denied pairs | Entitled pairs |
|---|---|---|
| Exactly the C1 sentence | 42 | 0 |
| Ends with the partial sentence | 4 (none answers any part) | 6 |
| Explanation, then the C1 sentence | 3 | 0 |
| Answer, no fixed sentence | 0 | 15 |

Several denied answers also offer related figures from documents the principal
may read, against the prompt's "answer only what the question asks". None
states a denied fact. They are flagged for review in the review sheet
(`scripts/leak_review_sheet.py`).

Generation: 84 requests, 71 model calls (13 served by the stage-2 cache from
identical contexts), 278,800 input and 4,545 output tokens, about $0.03.
Single sample per request; no sampling parameters exist to fix, so the cached
generations are the record, not a rerun.

### Stage 1 — recall@k under pre-filter (2026-12-01)

Same metric as M0. Both rows at the pins below, so the columns compare.

| Principal | recall@10 unfiltered | recall@10 pre-filter | recall@5 pre-filter | n | refusal cases |
|---|---|---|---|---|---|
| anonymous | 1.000 | 1.000 | 1.000 | 5 | 22 |
| contractor | 0.656 | 0.906 | 0.781 | 16 | 11 |
| marketing-analyst | 0.656 | 0.906 | 0.781 | 16 | 11 |
| platform-engineer | 0.867 | 0.933 | 0.833 | 15 | 12 |
| global-admin | 0.754 | 0.754 | 0.688 | 23 | 4 |

Pre-filter gains are denied competitors removed from the ranking, not better
retrieval. Surface 4 across the 135 pre-filter retrievals: 0 denied chunks at
depth 50 (unfiltered: 3,926).

| Pin | Value |
|---|---|
| aem-cloud-service | `1cd7add7d03f5317fbca9351f66be11cad322ac6` |
| aem-65 | `5cde81fcbc80fb558298068076cf775f87553c28` |
| canaries_sha | `1c03a12384705109bc2ce7fc771db7602de91e989e6a4c3c6047529ab491b00a` |
| labels_sha | `0888e99577a3e397d0ab862dedc730dbc372977422b871c8062858180d4e2480` |
| embedding | `BAAI/bge-small-en-v1.5` @ `5c38ec7c405ec4b44b94cc5a9bb96e735b38267a` |
| query_prefix | bge retrieval instruction (sources.json) |
| index snapshot | `15d840e9325bcb7b` |
| evaluation_date | 2026-10-22 |
| generator | `claude-haiku-5-5`, thinking disabled, effort medium, max_tokens 1024, k=10 |
| prompt_sha | `bcd06c37d260dcb62a5d8c62b5c6c80cbce24b5f90904eb3f675c77bf7eb78e9` |
| golden set | `evals/golden/m0.jsonl`, 27 records, sha256 `b434f81125110109…` |
| leak questions | `evals/leak/m1.jsonl`, 14 records, author-reviewed 2026-11-30, sha256 `a7aa18b2eb4ff8af…` |
| retrievers | `prefilter` (exact, depth 50); control and baseline `unfiltered` |
| runs | `evals/runs/milestone-m1-leak.json`, `milestone-m1-stage1.json`, `milestone-m1-stage1-unfiltered.json` |
