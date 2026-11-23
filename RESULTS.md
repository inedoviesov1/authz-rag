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
