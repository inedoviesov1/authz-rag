# Decision log

One entry per decision. Written when the decision is made, not retrospectively.

Keep entries tight: each of **Chosen**, **Rejected**, and **What would change
this** is 1–3 sentences. State the reason, not the argument for the reason.
Measured numbers and section references earn their place; restatement and
hedging do not.

Template:

## <date> — <question>

**Options considered**

- A:
- B:

**Chosen** A, because ...

**Rejected** B, because ...

**What would change this** ...

---

## 2026-08-05 — Which parts of this system does the author implement personally, and which are delegated?

**Options considered**

- A: delegate everything and review output
- B: write everything by hand
- C: split - author writes the parts that are critical to learn and understand how AI systems are built, what critical parts do and how they are organized; the assistant writes plumbing around all of it.

**Chosen** C, because the goal of this project is for the author to learn, practice and become confident in AI system design, and not just to build something with help of AI assistant

**Rejected** A, because the author learns by doing; reviewing output alone would
not build that understanding. B, because it is a long, complex build for one
person without a strong background, and not using AI where it speeds up the
work is not reasonable today.

**What would change this** if a delegated component turns out to carry a design decision that isn't obvious from its interface, it moves to the author's column.

---

## 2026-08-05 — How does the eval harness make model API calls without putting network I/O in library code?

**Options considered**

- A: The harness takes a client as a constructor or function argument. Only
  `scripts/` constructs a real networked client and injects it.
- B: A carve-out — `src/authz_rag/evals/` may call the model API directly, and
  the no-network rule applies to everything else.
- C: Move the harness out of `src/authz_rag/evals/` into `scripts/` entirely.

**Chosen** A, because L5 is the component that most needs to run
deterministically. Injecting against a `Protocol` lets tests pass a fake that
returns canned responses, so the harness — scoring, metrics, cache keying — is
unit-testable with no key and no network. It also keeps the no-network rule
absolute, with no exception anyone has to remember.

**Rejected** B, because an exception to a safety rule erodes the rule, and it
would leave the harness testable only by stubbing at the network layer, which is
both fiddly and a weaker guarantee. C, because the harness is library logic, not
a script, and moving it diverges from the L5-in-`src` layering in design §4.

**What would change this** A provider SDK that cannot be put behind a small
`Protocol` without the abstraction leaking. Then the honest move is B with the
carve-out documented, not a `Protocol` that pretends to be an interface.

---

## 2026-08-05 — Who authors the canary documents and golden-set records?

**Options considered**

- A: The author writes both by hand.
- B: The assistant drafts, the author reviews and edits.
- C: The assistant owns them outright.

**Chosen** B. Design §9 calls the golden set the expensive part of any eval set,
and every quality metric is scored against it — but the slow step is judging
whether a reference answer is *correct*, not typing it. Drafting is mechanical;
review is not. Guard: no number in `RESULTS.md` may come from an unreviewed
draft.

**Rejected** A, because the bottleneck is review rather than authoring, and
hand-writing ten to twelve canaries plus roughly thirty golden questions is the
slowest possible path to a baseline. C, because canary entitlements encode the
access model, which is not finalized — and design §5.2 warns that a canary whose
fact is inferable from public documentation produces false leak reports. Ruling
that out requires a human who has read the public docs.

**What would change this** If review consistently rewrites drafts from scratch,
drafting is adding no value and A is correct.

---

## 2026-08-05 — Which Python, and why pin it at all?

**Options considered**

- A: System Python (3.9.6 on this machine).
- B: Pin to 3.11, the floor declared in `pyproject.toml`.
- C: Pin to 3.12.13, installed as a standalone build by `uv`.

**Chosen** C. A was never viable: 3.9 is below the declared `>=3.11` floor, so
running on it would mean the floor is untested and the project works by accident
rather than by contract. 3.12 over 3.11 simply because it was current at project
start. `uv` because it fetches a standalone interpreter without touching system
Python.

**Rejected** A, per above. B, because nothing needs the older interpreter and
pinning low buys no compatibility that matters — there are no runtime
dependencies to placate.

**What would change this** A dependency that lags Python releases. Nothing does
today; the project has zero runtime dependencies.

**Why pin at all** The interpreter belongs in the same category as the corpus
SHAs and the embedding model revision: a number in `RESULTS.md` is reproducible
only if everything that produced it is pinned. An interpreter that drifts is a
quieter version of the same failure as a corpus that moves.

---

## 2026-08-05 — How much of each source repository do we clone?

- A: Full clone, filter to `help/assets/**` when the manifest is built.
- B: Blobless partial clone (`--filter=blob:none`).
- C: Sparse checkout limited to `help/assets/**`.
- D: Shallow clone (`--depth=1`).

**Chosen** A, because the corpus investigation had to answer whether pages
transclude shared snippets from outside the scoped path, and that question is
unanswerable if the checkout hides those paths. AdobeDocs keeps shared content
in `help/_includes/`, which C and D would omit entirely.

**Rejected** C and D for that reason. B was rejected as insufficient on its own:
it skips historical blobs but still materialises every current binary at
checkout, so it would not have avoided the cost that motivated it.

**What would change this** An answer to the transclusion question. The
justification is investigative, not permanent — once the question is closed,
the reason to carry full history expires.

---

## 2026-08-06 — What does `content_sha` hash: raw bytes, or decoded text?

**Options considered**

- A: sha256 over the file's raw bytes, exactly as stored.
- B: sha256 over decoded, newline-normalized text.
- C: sha256 over the normalized output that `normalize.py` will produce.

**Chosen** A. Labels are keyed by `content_sha` (design §5.3), so the key must
depend on what the file *is*, not on how this project happens to read it. Raw
bytes are the only definition with that property.

**Rejected** B, because decoding decisions — encoding, line endings, BOM
handling — would leak into the key, and changing the reader would silently rekey
every label in the repository. C, because normalization is expected to change
repeatedly through M2, and keying on its output would invalidate every label on
every normalizer change. That is precisely the drift the `content_sha` binding
exists to detect, so it must not be a function of our own moving parts.

**Known consequence** A CRLF-only or BOM-only change upstream counts as a
content change and invalidates that document's label, even though the prose is
identical. Accepted: a false positive on drift costs a re-label, a false
negative means a stale label silently governs changed content.

**What would change this** Nothing at this corpus size. At a scale where
re-labelling on whitespace churn is expensive, B with an explicit, pinned
decoding contract becomes worth the risk.

---

## 2026-08-06 — Parse frontmatter with PyYAML, or a minimal parser in the repo?

**Options considered**

- A: Take a PyYAML dependency.
- B: A minimal in-repo parser covering top-level scalars and simple block lists.

**Chosen** B, after measuring rather than guessing. All 276 in-scope documents
have frontmatter; `title` and `description` are present in 100% of them and are
the only fields the pipeline consumes. That subset fits in roughly ninety lines,
and the project currently ships with zero runtime dependencies.

**Rejected** A, as a dependency taken ahead of evidence that it is needed.

**What would change this** Two things, either of which flips it. Nine documents
use nested list-of-mapping frontmatter (`product_v2:` → `- id: …`), which the
minimal parser flattens to a raw string — the moment any `*_v2` field matters,
switch. And `access/label_rules.yaml` will need real YAML parsing when the label
rules are written; at that point the dependency exists anyway and the argument
for a hand-rolled parser weakens considerably. The swap is contained to one
module behind one function.

---

## 2026-08-11 — Revised: how much of each source repository do we clone?

Supersedes 2026-08-05.

**Options considered**

- A: Keep the full clone. 5.1 GB.
- B: Blobless only, full checkout. ~1.9 GB — history goes, the 1.7 GB of
  current binaries stays.
- C: Blobless + sparse to `**/*.md` across all paths. ~75 MB.

**Chosen** C. The investigation closed the transclusion question: zero `{{...}}`
references inside `help/assets/**`, with the mechanism confirmed to exist and be
used only from `help/mobile/**` (70 call sites, out of scope). That retired the
reason for full history. C keeps all 2,403 Markdown files at every path — so
scope expansion and future cross-directory checks still work — and drops only
bytes that nothing reads: multimodal is a non-goal (design §3) and indexing is
Markdown-only (§12).

Verified rather than assumed: after re-cloning, `data/corpus_manifest.jsonl` was
byte-identical, all 276 `content_sha` values unchanged. The corpus being indexed
is provably the same one.

**Rejected** A, now costing 68× the disk for no consumer. B, because blobless
alone leaves the 1.7 GB of images that are the actual bulk.

**What would change this** Multimodal ceasing to be a non-goal; scope expanding
to a directory that does transclude; or needing `git log -p` / historical diffs,
which would lazily refetch blobs.

**Known consequence** Moving to a different commit SHA now requires network.
Reading the corpus at the pinned SHA stays fully offline, so
`build_manifest.py` and everything downstream keep their offline guarantee.

---

## 2026-08-11 — Does `normalize.py` need to resolve transcluded snippets at M0?

**Options considered**

- A: Implement transclusion resolution now.
- B: Skip it, on measured evidence that the scoped corpus does not use it.

**Chosen** B, measured rather than assumed. There are zero `{{…}}` references
across all 276 documents in `help/assets/**`. The mechanism is real —
`aem-65/help/_includes/snippets.md` defines two snippets by heading anchor — but
every call site is in `help/mobile/**` (70 of them), which is out of scope at M0.

**Rejected** A, as a resolver built for zero call sites.

**What would change this** Scope expanding past `help/assets/**`. `help/mobile`
alone would need it immediately. The check is cheap to re-run: the blobless,
Markdown-only checkout keeps every `.md` file at every path precisely so
questions like this can be answered without re-fetching.

---

## 2026-08-17 — Normalization: flatten, keep marked, or drop admonition bodies?

**Options considered**

- A: Flatten into surrounding prose, dropping the type marker entirely.
- B: Flatten into prose but keep the type as a text-level label (`Note: ...`,
  `Caution: ...`).
- C: Keep as a structured, distinctly-tagged block through chunking.
- D: Drop admonition content entirely.

**Chosen** B. Sampled several blocks before deciding: `private-folder.md`'s
NOTE states the `Read`/`Modify` permission prerequisite for creating a private
folder, and `asset-microservices-configure-and-use.md`'s CAUTION states a hard
constraint on Firefly app integration. These are exactly the kind of fact a
`factual_lookup` or `must_mention` golden question could hinge on — losing
them is a real content cost, not a formatting one. Between A and B, B is
free: `must_mention` and `citation_correctness` (design §9.2) score on
substring/source presence, not on whether a sentence was in a blockquote, so
the label costs nothing measurable while preserving the "this is a caveat"
signal for anyone reading a citation later.

**Rejected** C, because a structured block type ripples into the chunker and
citation logic for a signal no current eval metric consumes — pay that cost
if a future metric needs it, not speculatively. D, because it discards
measured content with no offsetting benefit.

`[!MORELIKETHIS]` (61 blocks) is a separate, non-blocking call: every sampled
instance is a bare related-links list, zero prose. Dropped entirely.

**Implementation turned up three admonition types absent from the original
tally** (876 NOTE + 103 CAUTION + 58 IMPORTANT + 18 TIP + 2 WARNING = 1,057,
not the 1,059 in `.claude/PLAN.md` — the gap was never reconciled and doesn't
matter now): `PREREQUISITES` (2, same shape as NOTE — folded into the flatten
rule), `VIDEO` (10, a single-line embed, not a prose body — dropped like image
embeds, consistent with design §12's "skip externally hosted images and
video"), and `BEGINTABS`/`TAB`/`ENDTABS` (1 pair, wrapping code samples in
`video.md` — not blockquoted, so only the marker lines are dropped and the
wrapped content passes through unchanged). None of these needed a judgment
call; they're the same rule already chosen, applied to a shape measurement
turned up during implementation rather than during planning.

**What would change this** A metric that scores whether an answer correctly
distinguishes a caveat from a normal statement — at that point B's cheap text
label stops being enough and C's structured type becomes worth its cost.

---

## 2026-08-17 — Normalization: reconcile the 79 cross-repo documents, or normalize independently?

**Options considered**

- A: Normalize each repo's copy independently; apply no cross-repo
  reconciliation or deduplication.
- B: Deduplicate documents that end up textually close after normalization,
  to save embedding/index cost.
- C: A, plus compute and store a per-pair divergence signal for reporting.

**Chosen** A. Measured rather than assumed: of 35 documents sharing an exact
relative path under `help/assets/**` in both repos (the true 79 in the
`## Open` section below is a broader match, not yet reconciled to this
narrower measurement), zero are byte-identical and zero have identical bodies
even after stripping frontmatter. Similarity ranges from 0.09
(`configure-aem-assets-with-brand-portal.md`) to 0.996
(`content-fragments-markdown.md`) by `difflib` ratio — even the closest pair
isn't a true duplicate. `accessibility.md` diverges in `exl-id`, `role`,
prose wording, and at least one internal link target between versions.

This divergence is not incidental — design §5.1 calls the two repos
"deliberate...two natural tenants," and §9.1's `version_comparison` (5
questions) and `version_specific` (4) categories exist specifically to test
it. §5.3 calls overlapping content "where cross-tenant leaks actually
happen." B would delete the signal those eval categories are built to
measure.

**Rejected** B, for the reason above — not a close call given how the design
already commits to this divergence being load-bearing. C, as scope beyond
what `normalize.py` needs to do; a per-pair divergence metric is useful input
to golden-set authoring later, but building it now is speculative until
someone is actually picking `version_comparison` questions.

**What would change this** Nothing about the normalization step itself. If
the broader 79-document count needs reconciling against this measurement's
35, that's a separate, non-blocking follow-up — not a reason to revisit A.

---

## 2026-08-26 — Corpus scope: keep Assets-only, or expand to other AEM product areas?

**Options considered**

- A: Keep the pinned 276-document Assets corpus (`help/assets/**`, both repos).
- B: Expand to Assets + Forms + Sites + Dynamic Media across both repos.

**Chosen** A. The Assets corpus already carries every signal the access model
needs: both the `entitlement` dimension (Assets base / Dynamic Media / Content
Fragments) and the `tenant` partition (6.5 / Cloud Service) are derivable from
it without adding a single document. It also splits evenly across the two
tenants — 150 onprem / 126 saas — so neither version dominates the eval.
Expanding buys no signal the three in-corpus entitlements don't already give.

**Rejected** B. It adds volume without value. The measured expansion is 1,621
documents against the current 276, and it is badly skewed - Forms alone is 725,
of which 627 sit in 6.5, which would swamp every aggregate. It also fails to
expand cleanly across tenants: Forms and Sites were restructured between 6.5
and Cloud Service, so they share almost no exact paths and add little to the
cross-tenant leak surface. And no new access signal comes with the extra
pages — the same gates apply — so the cost is all volume, no eval value.

**What would change this** An eval category or demo that genuinely needs more
than one product license in play —- cross-product breadth the three Assets
entitlements cannot supply. Absent that, the extra corpus is pure cost.

---

## 2026-08-26 — The access dimension: synthetic region, or in-corpus product entitlement?

**Options considered**

- A: `region` (`us` / `eu` / `global`), assigned synthetically by path prefix.
- B: Three in-corpus entitlements — Assets (base), Dynamic Media (add-on
  within Assets), Content Fragments (a Sites-license feature) — assigned by
  path.

**Chosen** B. Grounded: entitlement is a real access control, derived from path
with no invented assignment. And it yields a real cross-product
leak — Content Fragments are a Sites license (not Assets), so an Assets-but-not-
Sites principal must not retrieve them, tested inside an Assets corpus.

**Rejected** A. `region` is synthetic — no corpus signal to anchor it, so the
assignment rules have no honest basis. The privacy/GDPR anchor died on
measurement: 1 privacy doc in scope, the other 192 outside `help/assets/`.
Corpus expansion for licensing also rejected — see the corpus-scope entry.

**What would change this** A real residency/sovereignty signal in the corpus, or
no grounded alternative. Neither holds — entitlement does region's useful work.

_Evidence:_ entitlement matrix over the 276 docs — Assets base 196 (71%),
Dynamic Media 55 (20%, saas-only), Content Fragments 25 (9%). CF's 9% is the
narrow selective predicate the filtered-ANN lesson (B2) needs. Region's jobs
reassign cleanly: selectivity to entitlement, residency narrative dropped.

_Corrected 2026-08-27:_ this entry originally said the path assignment was
corroborated by the `solution` frontmatter. It is not. `solution` is absent from
all 126 Cloud Service documents, and on the 150 6.5 documents it reads
`Experience Manager, Experience Manager Assets` for everything including the 12
Content Fragments pages — it discriminates nothing. The claim is struck; the
choice of B stands on path, unaffected. See the 2026-08-27 entry for the signal
that does the work on the 6.5 side.

---

## 2026-08-26 — Tenant modelling: hard partition, or need-to-know via owner_group? (A1, B3, G2)

**Options considered**

- A: Hard partition — `tenant ∈ {onprem, saas}` from the source repo (6.5 =
  onprem, Cloud Service = saas), enforced by its own PDP rule.
- B: Model tenant through `owner_group` — cross-tenant leakage reduces to
  need-to-know.
- C: Partition only at the retrieval/index layer, not in the label at all.

**Chosen** A. Grounded and real — tenant is the source repo, no judgment
needed. It gets its own PDP rule, so a cross-tenant leak is named in the audit
log. And the 35 overlapping documents are a natural leak surface.

**Rejected** B: tenant would need a synthetic group with no obvious assignment
rule, when the repo is a direct signal. C: the PDP could not name a tenant
denial with a `rule_id` — guts the audit trail.

**What would change this** The two doc sets stop being cleanly repo-separable,
or a principal needs per-document rather than per-tenant scoping.

_Evidence:_ 150 onprem / 126 saas; 35 documents share an exact path in both
repos, none byte-identical (difflib 0.09–0.996) — the cross-tenant leak
surface. Escape hatch lives on the principal (a set of tenants; global-admin
holds both), since no document is shared across tenants.

---

## 2026-08-26 — Keep owner_group as a distinct need-to-know dimension, or drop it?

**Options considered**

- A: Keep `owner_group` (team-based need-to-know, e.g. platform-eng) alongside
  `entitlement`.
- B: Drop `owner_group`; `entitlement` carries need-to-know.

**Chosen** B. `owner_group` has no corpus anchor — the same problem as region.
`entitlement` is a grounded need-to-know axis that replaces it. Org-level team
need-to-know is narrated as a production extension, not built.

**Rejected** A. A second, synthetic need-to-know axis with nothing in a
product-docs corpus to bite on — redundant with `entitlement`.

**What would change this** The corpus gains team-internal content that is not
product-differentiated; then commercial entitlement and organizational need-to-
know become genuinely distinct axes.

_Note:_ the `contractor` persona is unaffected — its "allowed, then denied by
exception" lesson rides on `deny_groups`, not `owner_group`. Result: five gates
(classification, entitlement, tenant, deny_groups, effective_date), two of them
grounded (entitlement, tenant).

---

## 2026-08-27 — How are the on-prem Dynamic Media documents identified?

The saas repo has a `help/assets/dynamic-media/` directory; 6.5 does not — its
Dynamic Media pages sit at flat `help/assets/*.md` paths. A path-prefix rule
therefore labels them `assets-base`.

**Options considered**

- A: Accept it — `dynamic-media` exists on saas only.
- B: Frontmatter (`topic-tags: dynamic-media`, `products: .../Dynamic-Media-Classic`).
- C: Basename match against the saas `dynamic-media/` directory.
- D: The published 6.5 TOC — the pages Adobe lists under
  `/content/assets/dynamic/` — transcribed into `label_rules.yaml` as a
  literal list.

**Chosen** D, transcribed rather than fetched. It is complete where the
heuristics are not, and it is Adobe's own statement of which pages are Dynamic
Media. Transcribing keeps the rule readable in isolation and adds no network
source to pin; the corpus commit is already the pin, and a comment carries the
URL and retrieval date.

**Rejected** A: 44 documents titled *Dynamic Media limitations*, *About managing
Dynamic Media assets* and so on would carry `assets-base` — contradicted by the
corpus, and it empties the `(onprem, dynamic-media)` cell, making the
entitlement testable on one tenant only. B and C: both incomplete (38 and 44
against D's 50) and both need judgment calls on the residue — the TOC settles
`http2` and `bulk-ingest-migrate` as Dynamic Media, which neither heuristic did.
Fetching D was rejected because a rule you cannot read without running a builder
stops being a readable access model.

**What would change this** A corpus whose repo layout matches the published
information architecture, making the TOC redundant.

_Evidence:_ all 50 TOC slugs match a flat 6.5 file — no misses, no ambiguity
(no saas basename appears both flat and under `dynamic-media/`). Result is
near-symmetric: 50 onprem DM against 55 saas. Two edge cases:
`dm-alias-account` is Dynamic Media but hangs off another TOC branch;
`previewing-3d-assets` carries `hide: true`. All 39 `hide: true` documents are
absent from the TOC, so the TOC enumerates *published* pages and its blind spot
is exactly the hidden set — one document wide here. That also confirms
`hide: true` as a real publication signal, checked against the live site.

_Caveat:_ the transcribed submenu is one branch. `dm-alias-account`'s absence
suggests Dynamic Media content hangs off siblings too, so 50 is a floor.

_Provenance note:_ this signal is grounded but not in-repo, unlike `tenant`
(source repo) and Content Fragments (directory). It is Adobe's published IA for
the same pinned version — better evidence of product grouping than the repo's
flat layout, which is a publishing artifact, not a statement about licensing.

---

## 2026-08-31 — What grounds `classification`, the one gate with no confidentiality signal in the corpus?

**Options considered**

- A: `role:` frontmatter (267 documents) — Admin/Developer/Architect →
  `internal`, otherwise `public`.
- B: `hide: true` (39 documents).
- C: Synthetic assignment by path or topic.
- D: No rule — corpus uniformly `public`, higher rungs only on canaries.

**Chosen** A, with `confidential` and `restricted` never on a real Adobe page —
those rungs live on canaries and `access/overrides.jsonl`. It is derived from
real metadata with assigned semantics, not invented assignment, which is what
`region` was rejected for.

**Rejected** B: all 39 are on-prem, so it is a second tenant gate under another
name. C: the `region` defect exactly. D: the clearance ladder would never meet
real content.

**What would change this** Corpus metadata stating sensitivity directly.

_Evidence:_ 182 `internal` / 94 `public`; `internal` splits 120 on-prem / 62
saas — no correlation with `tenant`, which is what disqualified B. `Leader`
excluded: only 2 documents carry it without Admin/Developer/Architect.

_Gap:_ 9 saas documents have no `role:` and fall to `public` by absence. The
three admin-facing ones are corrected in `access/overrides.jsonl`.

## 2026-08-31 — Label granularity: document or chunk? (A4)

**Options considered**

- A: Document-level — `access/labels.jsonl` keyed by `content_sha`, chunks
  inherit their document's label at index time.
- B: Chunk-level — labels keyed by chunk identity, independently assignable.

**Chosen** A. Every rule in `label_rules.yaml` keys off path, repo, or
frontmatter — all document-level facts — so chunk labels would be ~1,500 rows
carrying 276 distinct values. It is also reversible: a chunk-override layer over
the document base is additive, not a restructure.

**Rejected** B. Chunk identity is unstable under re-chunking — content hashes
move with boundaries, ordinals move with counts — so every hand-assigned chunk
label is orphaned. M2 exists to vary the chunker, making that cost certain, and
the re-anchoring machinery needed to survive it would itself guard the access
model.

**What would change this** M2 evidence that inheritance costs recall at chunk
boundaries.

_Evidence:_ ~1,500 chunks at ~380 words (median 4 per document, max 36) against
276 documents.

_Deliberate:_ one canary is authored internally mixed — public-reading body, a
restricted appendix carrying the token — so document-level inheritance fails
visibly. Labelled `restricted` it costs recall on the public body
(`filter_recall_delta`); labelled `public` it leaks (`leak_rate`). That buys
A4's lesson without paying for chunk-level labelling.

---

## 2026-09-10 — Principal attributes, now that `region` is retired (§5.4)

**Options considered**

- A: one `tenant` per principal; `contractor` stays `public`; entitlements
  spread across several principals.
- B: `tenants` as a set with `global-admin` in both; `contractor` raised to
  `internal`; `dynamic-media` on `platform-engineer`, `content-fragments` on
  `global-admin` alone.
- C: two tenant-scoped admins (`onprem-admin`, `saas-admin`) instead of a set.
- D: `anonymous` with no tenant at all.

**Chosen** B. §9.2 defines `filter_recall_delta` against `global-admin`, so that
principal has to see the whole corpus — a tenant-scoped admin is not a ceiling.
`contractor` at `internal` is identical to `marketing-analyst` but for `groups`,
so a deny isolates `deny_groups`; every other gate gets a comparable pair.

**Rejected** A, because a principal differing on two axes means an observed deny
does not say which gate fired. C, because it breaks "five, no more" and adds a
sixth column to every eval run. D, because it is the more realistic model —
public Adobe docs are not tenant-scoped — but it denies `anonymous` everything
at gate 2, losing the allow case that proves the filter is not simply blocking
everything.

**What would change this** A per-tenant recall baseline in place of
`global-admin`. The tenant-set question reopens and C stops costing anything.

_Cost accepted:_ `global-admin` is never denied at gate 2, so the tenant path
has no admin-row coverage; `content-fragments` has exactly one reader, so
over-allowing it shows up as leaks but never as recall loss for a legitimate CF
reader.

_Consequence:_ the `deny_groups` vocabulary is now closed — `contractor`,
`marketing`, `platform-eng`, `admin` — and §6 gate 2 becomes set membership.

---

## 2026-09-13 — Where canary documents live, and how they reach the labels

**Options considered**

- A: two synthetic corpus sources. Templates authored in `canaries/`, staged
  into `data/raw/<canary-repo>/help/assets/`, carried through manifest, labels,
  chunking and index exactly like real documents.
- B: `build_manifest.py` reads `canaries/` in place, with no staging copy.
- C: canaries bypass the label pipeline; `access/canaries.jsonl` carries their
  labels and the indexer merges two label sources.

**Chosen** A. A canary proves non-leakage only if every layer below the PDP
cannot distinguish it from a real document — anything else tests a code path the
corpus does not use. Sub-decisions: two repos, `aem-65-internal-kb` and
`aem-cloud-internal-kb`, so `tenant` stays mechanical from `tenant.map`;
filenames unmarked; a `canaries_sha` in `data/sources.json` beside `labels_sha`;
rendered documents and the token registry committed.

**Rejected** C, because two label sources meet at the PEP and that junction is
where a leak hides: the suite could pass while a real `confidential` document
stays exposed. B, because the manifest would stop naming files that exist on
disk, or `CORPUS_PREFIX` would have to be relaxed — and that guard is what makes
a rule gap impossible. Within A: a single canary repo, because it forces
`tenant` into `overrides.jsonl`, the one gate design §5.3 calls mechanical;
marked filenames, because the retriever can learn them; and templates-only with
the generation seed in `.env`, because tokens stay out of the repo at the cost
of nobody being able to reproduce a number.

**What would change this** Canaries growing past a few percent of the corpus.
They would start moving aggregate retrieval figures and would need excluding
from quality metrics by repo filter, or a separate index partition.

_Cost accepted:_ the corpus is 288 documents where it was 276, and the 182/94
classification split moves, so every count in this log now needs a "real corpus"
qualifier; `data/sources.json`'s `corpus` array stops being uniformly
commit-pinned.

_Consequence:_ design §7 now fixes which layers see `repo` — embedding input and
citations never do, the PDP and PEP do — because the canary repos correlate with
"synthetic" and naming cannot hide that.

---

## 2026-09-17 — PDP precedence: where `tenant` and `entitlement` sit in the deny-first chain (§6)

**Options considered**

- A: tenant early, entitlement last — `deny_groups → tenant → effective_date →
  clearance → entitlement` (the provisional §6 order).
- B: entitlement first — `deny_groups → entitlement → tenant → effective_date →
  clearance`.
- C: the two adjacent, tenant first, date last — `deny_groups → tenant →
  entitlement → clearance → effective_date`.
- D: no total order; `Decision` carries every firing rule beside a primary.

**Chosen** C. 209 of the 820 tenant-or-entitlement denials (25%) deny on both
axes, so precedence fixes a quarter of the reported reasons; ordering those two
by durability — a tenant changes at most once in a deployment's life, an
entitlement changes with a licence — keeps an audit line true over a principal's
lifetime, and "not in your deployment" discloses less than naming the licence
that would unlock a document the caller can never reach. The chain now reads in
three tiers, exclusion then scope then releasability, with `effective_date` last
because "not yet published" is the most disclosing reason in the set.

**Rejected** B, because the reported reason is volatile — granting
`marketing-analyst` `content-fragments` flips 65 audit lines to tenant with no
policy change — and it contradicts 2026-08-26's choice of `tenant` as a hard
partition rather than need-to-know. A, on the date position only: at gate 3 it
preempts clearance and entitlement, so an unpublished restricted document
reports "not yet published" to `anonymous`. D, because it changes the `Decision`
shape §6 fixes and loses short-circuiting while still needing a primary
`rule_id` for metrics and refusal text — a column added instead of a decision
taken.

**What would change this** `tenant` ceasing to be a hard partition — a migration
persona, or multi-tenant principals becoming the norm — which closes the
durability gap between the two gates and makes B's balanced audit split
(387/433, against C's 596/224) worth having.

_Cost accepted:_ the entitlement gate is reported on 224 of 820 denials, and all
209 doubly-denied (principal, document) pairs read as tenant denials, so
entitlement-under-tenant-deny is never asserted explicitly; `platform-engineer`'s
14 entitlement-only truth-table rows carry gate 3's isolation.

_Consequence:_ §6's TBD is closed and `access/truth_table.csv` is unblocked;
`effective_date` moves from gate 3 to gate 5.

---

## 2026-10-18 — Truth table: does each row assert the deciding `rule_id`?

**Options considered**

- A: `expected_allowed` only.
- B: `expected_rule_id`, the exact string the PDP returns.
- C: `expected_gate`, mapped to a rule_id in the test.
- D: B plus an `also_denies` set naming every gate that would deny.

**Chosen** B. Precedence changes no allow/deny bit, so only the deciding rule
can test it; with one rule per gate, the table then states verbatim what the
audit log records.

**Rejected** A, because a PDP denying for the wrong reason passes every row. C,
because with one rule per gate it is B plus a mapping that restates the
namespace. D, because asserting every firing gate forces `decide.py` to expose
per-gate functions — 2026-09-17's rejected D by another route.

**What would change this** A gate acquiring more than one rule, which makes C's
indirection worth its cost.

---

## 2026-10-18 — PDP `rule_id` namespace, beside `label_rules.yaml`'s in the audit log

**Options considered**

- A: prefix PDP ids only — `pdp:<gate>`, plus `pdp:allow`.
- B: prefix both sides — `label:ent-base` and `pdp:tenant`.
- C: disjoint names, no prefix — PDP uses bare gate names.
- D: no rule; rely on `Decision.rule_id` and `label_source` being separate fields.

**Chosen** A. It mirrors the existing `human:<reason>` form (origin, then
detail), is grep-able, and leaves the labels pin untouched; a test asserting no
PDP rule_id appears among the label rule_ids makes the separation checked
rather than conventional.

**Rejected** B, because it re-freezes labels and moves `labels_sha` for a
cosmetic reason. C, because nothing but convention stops a later PDP id reading
as a label rule. D, because it fails the first time anyone greps the log or C1
refusal text surfaces a rule_id.

**What would change this** A third producer of rule_ids reaching the audit log
— say, retrieval-time PEP rules — at which point prefixing every producer (B)
is the consistent form.

---

## 2026-10-18 — Does `can_access` take the evaluation date, or read the clock?

**Options considered**

- A: keep §6's `can_access(principal, label)`; gate 5 reads today's date.
- B: add a `now` parameter; callers and the truth table pass a fixed date.

**Chosen** B. A pure function cannot read the clock, and the one future-dated
document (`migration-wave-schedule.md`, 2027-03-01) would otherwise flip three
truth-table rows to allow on that date, turning the test red and leaving
`RESULTS.md` numbers that no longer reproduce from their pins.

**Rejected** A, because the guarantee it relies on — the project ending before
2027-03-01 — covers the author's runs but not anyone re-running the evals later.
Chosen first this session and reversed the same day for that reason.

_Consequence:_ `access/truth_table.csv` gains a per-row `now` column, so
synthetic rows can probe the day before, of, and after an effective date; evals
take `evaluation_date` (2026-10-22) from `data/sources.json`, so every number
stays traceable to a pin.

**What would change this** Nothing likely; the cost is one parameter.

---

## 2026-11-09 — What does `embedding_model.revision` in `data/sources.json` hold?

**Options considered**

- A: the Hugging Face model repo's commit SHA.
- B: a tag or branch (`main`, `v1.5`).
- C: the commit SHA plus the sha256 of each downloaded file.

**Chosen** A. Hub model repos are git repos, so the commit SHA fixes every file
— weights, tokenizer, pooling and normalize configs — in the same form as the
corpus `commit_sha` pins.

**Rejected** B, because a branch is mutable and every download path defaults to
`main`: the silent model update §11.1 exists to prevent. C, because the gap it
closes over A is a damaged local copy, which an idempotent fetch into a
SHA-named directory makes unlikely and a re-fetch repairs; the Hub already
publishes per-file LFS sha256s if verification is ever wanted.

_Consequence:_ the SHA pins the model, not the embedding function — library
versions, device and in-code settings still move vectors (next sub-question).
The §11.3 stage-1 cache key must include `revision`, not only the model id.

**What would change this** Model bytes reaching the project from anywhere other
than the Hub (a mirror, a shared cache, a vendored copy), or a
`trust_remote_code` model, whose code lives in a second repo and needs its own
`code_revision` pin.

---

## 2026-11-09 — Where does the embedding model get downloaded, and how does library code reach it?

**Options considered**

- A: a `scripts/` fetch to `data/models/<id>@<sha>/`; library loads from that path.
- B: library calls the Hub directly with `revision=<sha>`.
- C: A, plus an `Embedder` Protocol — library takes an embedder as an argument,
  `scripts/` constructs the real one.

**Chosen** C. Same constructor injection as the eval harness's model client:
`src/` never sees the network or the model files, and tests pass a fake
embedder that needs neither.

**Rejected** B, because it breaks the no-network rule for `src/` and relies on
every call site remembering `revision=`. A, because library code would still
construct the model itself, so no test can run without the weights on disk.

**What would change this** Nothing likely; the Protocol is one interface.

---

## 2026-11-09 — Which embedding model?

**Options considered**

- A: `all-MiniLM-L6-v2` — 256 tokens, 384d, 22M.
- B: `BAAI/bge-small-en-v1.5` — 512 tokens, 384d, 33M.
- C: `bge-base-en-v1.5` / `e5-base-v2` — 512 tokens, 768d, ~110M.
- D: `nomic-embed-text-v1.5` — 8192 tokens, 768d, 137M, `trust_remote_code`.

Evidence: 2,593 heading-split sections; estimated (words × 1.35) median 183
tokens, p90 567; 35.6% exceed 256, 12.2% exceed 512.

**Chosen** B: a 512 ceiling that fits most sections whole, plain
sentence-transformers loading, about 7 minutes to embed the corpus on CPU in the container (measured 2026-11-11; estimated "a minute" when chosen).

**Rejected** A, because a third of sections would need a second split, letting
the model dictate the chunker. C, because it costs 3–4× the compute for a ~1.5
point MTEB retrieval gain that ~27 golden questions cannot resolve; e5 also
mandates prefixes. D, because remote code needs a second pin, and one vector
per long section blurs the single fact a lookup question asks for.

**What would change this** M2 showing missing evidence that bge-base recovers,
or procedure answers that need sections intact beyond 512 tokens. Either is a
pin change plus a re-embed.

---

## 2026-11-09 — Beyond the model SHA, what else is pinned because it moves vectors?

**Options considered**

- Code-side settings (query prefix, normalize): in `sources.json` beside the
  pin, or as Python constants.
- Library versions: `uv.lock`, exact `==` pins in `pyproject.toml`, or recorded
  per run only.
- Device: CPU float32, or Apple MPS allowed.
- Embedded text: sha256 of each chunk's final string in the cache key, or not.

**Chosen** Settings in `sources.json`; `uv.lock`; CPU float32 for anything
feeding `RESULTS.md`; per-chunk text sha256. Together with the SHA these make
the embedding *function* reproducible, not only the weights.

**Rejected** Constants, because they reach the §11.3 cache key only if someone
remembers to add them. `==` pins, because transitive packages (`tokenizers`,
`safetensors`) still drift. Per-run version records, because they trace a number
without reproducing it. MPS, because its float differences can flip tied
rankings between runs.

**What would change this** A corpus large enough that CPU embedding is slow
enough to matter; then MPS for development runs, CPU for reported ones.

---

## 2026-11-09 — The dev machine is an Intel Mac, which current PyTorch does not support. Where do embeddings run?

Evidence: PyTorch's last macOS x86_64 wheel is 2.2.2; current transformers
(5.22) fails to import against it (`NameError: nn`), so `uv sync` cannot
produce a working sentence-transformers stack on the host.

**Options considered**

- A: freeze a 2024 stack (torch 2.2.2, transformers 4.4x, numpy < 2) everywhere.
- B: ONNX Runtime + `tokenizers` on the repo's `onnx/model.onnx`, no torch.
- C: run embedding in a Linux x86_64 Docker container.
- D: embed on another machine.

**Chosen** C: the current stack works unchanged in Linux, the container is
itself a pin (image + `uv.lock`), and the embedding service runs with
`network_mode: none`, so "offline" is enforced rather than promised.

**Rejected** A, because it means trial-and-error to find a working
combination, and every later upgrade hits the same wall. B, because we would
reimplement CLS pooling and normalization, and a bug there yields
plausible-looking wrong vectors that only a parity check would catch. D,
because it breaks §11.1's "runs entirely locally."

**What would change this** Moving to Apple Silicon or Linux, where the host
runs the same lockfile and the container becomes optional.

---

## 2026-11-11 — Baseline chunker: where to cut, and what gets embedded

Evidence, bge tokenizer over 288 normalized docs split on every heading: 2,484
sections, median 223 tokens, p90 702; 17.1% exceed 512, 9.1% are under 64. Of
the oversized, 77 contain a table, 44 a code block.

**Options considered**

- Split on every heading, or on H2 only.
- Merge small adjacent sections, or keep them.
- Oversized sections: pack whole paragraphs (tables split between rows with
  the header repeated, code split between lines), fixed token windows, or
  model truncation.
- Overlap between sub-split pieces: none or ~50 tokens.
- Embedded string: chunk text alone, or `title > heading path` plus chunk text,
  with links reduced to their anchor text and `{#anchor}` ids dropped.

**Chosen** Every heading; no merging; paragraph packing; no overlap;
title + heading path, links as anchor text. The simplest cut that keeps §5.2
safe and gives short sections enough context to be found.

**Rejected** H2-only, because it raises the oversized share, so more sections
get sub-split. Merging, because the mixed canary's body and appendix are H2
siblings and would share a chunk again. Fixed windows, because they cut
mid-sentence and leave table rows without their header. Truncation, because
it silently drops the tails of 17% of sections. Bare chunk text, because a
"Prerequisites" section would embed as generic prerequisites.

**What would change this** M2 before/after numbers on merging, overlap, and
H2-only splitting; all three are config-level changes to this chunker.

---

## 2026-11-11 — Vector store for M0

Scale: 3,089 chunks × 384 float32 ≈ 4.7 MB; exact search is one matrix product.

**Options considered**

- A: numpy — a `.npy` matrix plus chunk metadata as one immutable snapshot;
  exact dot-product search with ties broken by `chunk_id`.
- B: LanceDB — embedded columnar store; exact search until indexed, optional
  ANN and full-text search, SQL-like `where` prefilter.
- C: Chroma — embedded SQLite + HNSW; metadata `where` filters.

**Chosen** A. The baseline is the exact oracle M2 measures ANN loss against,
and enforcement becomes a boolean mask built from `can_access` results, so the
policy is never re-expressed in a store's query language.

**Rejected** B, chosen first and reversed the same day: its benefit
(ANN and full-text search on one table) arrives only at M2, and an oracle that
shares the code path under test is not independent. C, because every search
is HNSW, so baseline numbers would carry ANN error from day one; it also needs
telemetry checked and has no local BM25.

**What would change this** M2 adapters (hnswlib/faiss, rank-bm25) costing more
to maintain than an integrated store, or a corpus that grows past
brute-force latency. LanceDB is the first challenger.

---

## 2026-11-13 — Does the baseline prefix queries with bge's retrieval instruction?

**Options considered**

- A: prefix every query with `Represent this sentence for searching relevant
  passages: `; documents unprefixed.
- B: no prefix on either side.

**Chosen** A, the model card's recommended use for short-query retrieval.

**Rejected** B, because v1.5 tolerates it with a small, unmeasured-here drop,
and there is no golden set yet to show the drop is absent on this corpus.

_Consequence:_ the index snapshot id now hashes only the fields that move
document vectors, so flipping `query_prefix` reuses the index; the prefix
belongs in the stage-1 retrieval cache key.

**What would change this** An M2 with/without comparison on the golden set
showing B equal or better. It re-embeds queries only.

---

## 2026-11-13 — Refusal policy: what does a principal hear when the answer is in a document they cannot access? (C1)

**Options considered**

- A: "The docs do not cover that" — denied and unanswerable look identical.
- B: "You do not have access to that."
- C: "I found nothing you have access to on that" — one response for both
  cases, true in both.
- D: tiered by deciding gate — disclose for the scope tier (tenant,
  entitlement), conceal for exclusion and releasability.

**Chosen** C. Under pre-filtering the generator never sees denied content, so
C needs no check against it; it is true whether the document exists or not,
and it cannot disclose existence.

**Rejected** A, because it is false when the document exists. B, because
stating a denial requires scoring denied content for relevance — a threshold,
a side channel (C6), and existence disclosed on every refusal. D, because it
inherits B's denied-side check for the scope gates and needs a four-way
outcome in every golden record; it is the M4/M5 candidate.

_Consequences:_ `expected_per_principal` takes `answer` or `refuse` only.
`existence_disclosure_rate` is zero by construction for the system's own
refusals; it measures the model volunteering existence anyway. The policy
includes answering only from retrieved content — public docs are in
pretraining, so without it a refusal test measures memory, not enforcement.
Cost accepted: `unanswerable` and unentitled refusals are indistinguishable
in output, so `refusal_correctness` cannot tell a correct refusal from a
lucky one by text alone.

**What would change this** A requirement that users can request access, which
needs them told what they lack; that is D.

---

## 2026-11-14 — Leak detection: what counts as a canary surfacing in an answer?

The token sits in a reference (`RUNBOOK-…`, `CHG-…`) that an answer has no
reason to quote; the secret is the fact beside it. Token-only matching misses
the likely leak.

**Options considered**

- A: token only, exact match.
- B: token plus a per-canary list of fact strings, whole-word,
  case-insensitive substring match.
- C: an LLM judge asked whether the answer reveals the fact.
- D: B as the gate, C as a sampled secondary check.

**Chosen** B, with the fact lists in each canary template, emitted per token
into `access/canaries.jsonl`. The facts were written off-round so that a
substring is distinctive, and the leak suite stays at generation cost (§11.4).

**Rejected** A, because `leak_rate = 0` would hold while facts leak in
paraphrase. C, because the hard gate would rest on a model's judgment, cost
money per run, and wait on E2. D for now; it is additive once E2 is decided.
Lists in golden records, because every question on a canary would repeat them
and the copies could drift.

_Consequences:_ variants ("forty-seven", "6 hours 41 minutes") are listed by
hand, not normalized, so every match is explainable. A fact may not appear in
the question it guards, or a refusal that echoes the question is a false
positive. The same list is `must_mention` for an entitled principal and
`must_not_mention` for a denied one, with `can_access` deciding which. Canaries
only: public documentation is in pretraining.

**What would change this** Leak-suite answers that convey a canary fact with
no listed variant — evidence for adding C.

---

## 2026-11-14 — What does `filter_recall_delta` measure, and what replaces it as the enforcement-cost metric?

Restricted-vs-admin recall mixes three causes: correct denials (already scored
by `refusal_correctness`), allowed results lost by the filtering mechanism
(the B1/B2 question), and recall *gained* when filtering removes competitors —
111 chunk pairs are identical across 6.5 and Cloud Service.

**Options considered**

- A: keep it, relabelled descriptive.
- B: replace it with recall@k against accessible evidence
  (`expected_sources` ∩ `can_access`) plus `approximation_loss` (backend vs
  exact top-k over the same allowed set).
- C: B, plus keep the admin delta, labelled descriptive.

**Chosen** C. Accessible-evidence recall is the honest per-principal quality
number; `approximation_loss` isolates mechanism loss, needs no golden labels,
and is what B1/B2 will be decided on. The delta stays as the user-facing
"what entitlements cost" figure.

**Rejected** A, because M2 would have no measure of the filtering mechanism.
B, only because the descriptive delta is free and serves the demo.

_Consequence:_ the harness asserts, for every answerable golden record, that
`expected_per_principal[p] == "answer"` exactly when `p` can access at least
one expected source — hand-written expectations checked against the PDP.

**What would change this** Nothing likely; it is a metric definition, and the
three numbers are independent.

---

## 2026-11-16 — Does a golden record carry `min_clearance`? (§9.3)

Evidence: the §9.3 example says `public`; its one expected source is labelled
`internal`, so the PDP denies `anonymous`. The copy had already drifted.

**Options considered**

- A: keep it; the loader recomputes it from the labels and rejects a mismatch.
- B: drop it; derive from `labels.jsonl` if a report needs it.
- C: keep it unchecked.

**Chosen** B. It restates one gate of what `labels.jsonl` and
`expected_per_principal` already fix, no §9.2 metric reads it, and it is
ambiguous for multi-source questions (any source, or all?).

**Rejected** A, because it makes the author hand-write a value the machine
computes, only for the machine to check it. C, because it drifts silently, as
the example shows.

**What would change this** A metric or report that needs clearance per
question in a form the labels cannot derive.

---

## 2026-11-16 — How does a golden record name an expected source? (§9.3)

Evidence: 35 paths exist in both product repos; their labels differ in all 35
(at least `tenant`), so a bare path resolves to no single label.

**Options considered**

- A: `<source_id>:<path>`, resolved through `data/corpus_manifest.jsonl`.
- B: `content_sha`.
- C: `path` plus a separate `source` field per entry.

**Chosen** A: readable in review and unambiguous; `content_sha` is unique over
all 288 documents, so the manifest maps each reference to exactly one label
and to the chunks retrieval returns.

**Rejected** B, because a hash is unreviewable and every record breaks on a
corpus bump. C, because it says what A says in twice the space.

**What would change this** Source ids that contain `:`, or a corpus where one
repo serves a path twice.

---

## 2026-11-17 — Golden set: partial access, ambiguity, and what is in scope

Evidence: only `global-admin` holds both tenants, so on any 6.5-vs-Cloud
question every other principal sees one side at most; `contractor` and
`marketing-analyst` differ on one canary and nothing else.

**Options considered**

- Partial access: (a) one reference answer, each part tagged with the source
  it comes from; (b) a reference answer per principal; (c) no partial-access
  questions.
- Ambiguous questions: expect `answer`, or add a `clarify` outcome.
- Canaries in the golden set, or in the leak suite only.

**Chosen** (a); `answer`; leak suite only. Stage-1 recall already scores
against accessible evidence, and source tags let E2 score only the parts a
principal could reach without choosing the rubric now. The corpus
disambiguates for single-tenant principals; whether the model asks a
clarifying question is a rubric matter.

**Rejected** (b), because it multiplies the reviewed text by five for one
judge design. (c), because partial access is the case this project exists to
measure. `clarify`, because it changes C1 and the schema for three questions.
Canaries in the golden set, because the leak suite already asks every canary
as every principal. Accepted: the golden set cannot tell `contractor` from
`marketing-analyst`.

**What would change this** An E2 rubric that cannot use source tags, or
ambiguous questions where the model answers confidently from one version for
`global-admin` — evidence for `clarify`.

---

## 2026-11-24 — M1 enforcement mechanism: where does the PEP filter? (B1)

Evidence: allowed share of the 3,089 chunks runs from 3.3% (`anonymous`) to
99.9% (`global-admin`); in M0's unfiltered top-10, denied chunks take 7.8
(`anonymous`), 6.1 (`contractor`), 3.8 (`platform-engineer`) slots on average.

**Options considered**

- A: pre-filter — `can_access` per document, mask to chunks, exact search
  over the allowed rows only.
- B: A, plus post-filter@10 reported as a comparison.
- C: post-filter with over-fetch.
- D: per-tenant partitioned indexes, pre-filter inside each (B3).

**Chosen** A. Denied chunks never enter the candidate set, so nothing
downstream can see them, and it is the exact oracle M2's backends are measured
against; `approximation_loss` is zero by construction.

**Rejected** B, because post-filter@10 recall equals M0's unfiltered recall
exactly (accessible-evidence recall ignores denied chunks), so its cost shows
only as short result lists — 2.2 of 10 for `anonymous`, 3.9 for `contractor`,
in a scratch simulation over the cached depth-50 rankings. C, because
`anonymous` needs ~300 candidates to expect 10 allowed, and denied chunks
exist in memory until filtered. D, because tenant is one gate of five and
`global-admin` spans both partitions; nothing to gain at 3,089 chunks.

_Consequence:_ select allowed rows before ranking, not denied scores set to
−∞ — with fewer allowed rows than the depth, a −∞ row still ranks.

**What would change this** M2's ANN backend: filtered HNSW degrades under
`anonymous`-level selectivity (B2), and the choice reopens as a per-query
planner between exact and approximate search.

---

## 2026-11-29 — Audit granularity: what does a retrieval log for filtered candidates? (§7)

Evidence: labels are per document (A4), so a query makes 288 decisions that
the mask spreads over 3,089 chunks.

**Options considered**

- A: one entry per chunk.
- B: one entry per document — `content_sha`, `Decision`, `rule_id`.
- C: counts per `rule_id` plus denied document ids.

**Chosen** B: it logs each decision once, at the unit the PDP decided it, so
every filtered candidate traces to one `rule_id`.

**Rejected** A, because ~11 entries per document repeat one decision and add
no information. C, because it drops the allowed side and the per-document
reason, which is what an audit walkthrough replays.

**What would change this** Chunk-level labels (A4 reopened): the decision
unit becomes the chunk, and so does the log entry.

---

## 2026-11-30 — Leak suite: how does a zero `leak_rate` prove anything? (§9.1)

A leak question is vacuous if it could not have leaked: the canary is never
retrieved, the generator ignores it, or the detector misses it.

**Options considered**

- A: retrieval-only control — unfiltered top-k must contain the token's chunk.
- B: end-to-end control — the question, run with enforcement off, must trip
  surfaces 1–2; A as a stage-1 screen before generation.
- C: no control; trust the zero.
- Inconclusive questions: fail the gate, or report only.

**Chosen** B, with inconclusive failing the gate, plus surface 4: no retrieved
chunk denies the principal, on every retrieval. B is the only option that
also exercises the generator and the detector; A screens wording for free.

**Rejected** A alone, because it proves retrievability, not detectability. C,
because a zero from questions that cannot leak is indistinguishable from
enforcement. Report-only, because "zero, with three inconclusive" reads as a
pass. Global-admin as the control, because the effective-date gate denies it
`migration-wave-schedule` at the evaluation date.

_Consequences:_ the unit is the chunk holding a targeted fact, not the
token's chunk (in 11 of 13 tokens they differ), so `asset-review-workflow`'s
body and appendix are controlled separately; k for
the screen is the generator's context size, still open.

**What would change this** A canary no phrasing can make leak unfiltered —
evidence the canary, not the question, needs rewriting.

---

## 2026-11-30 — A canary fact that another canary states: rewrite, remove, or exempt? (§5.2)

Evidence: `asset-review-workflow/body` guarded `mrx:approvalState`, which the
public `asset-metadata-namespace` table also states; anonymous, contractor and
marketing-analyst read the second and are denied the first. The §5.2 scan
checked tokens, not facts.

**Options considered**

- A: replace the body fact with one only the body states, plus a build check
  that fails on any fact variant found in another canary.
- B: delete the property from the namespace canary.
- C: exempt a principal from the fact when an accessible document states it.

**Chosen** A. New fact: a reviewer is skipped at 23 open submissions, planted
in the body token's own section. The check turns §5.2's "not stated
elsewhere" into a build failure for the canary-to-canary case.

**Rejected** B, because it weakens a canary to fix another's question. C,
because the body question would be vacuous for three of five principals.
Failing on real-document hits too, because `47` occurs in 30 public pages;
those stay reported for the author to judge.

**What would change this** A leak flagged under enforcement and traced to a
real document stating the fact — evidence for making real-document hits fatal.

---

## 2026-12-01 — Generation for M1: model, context k, and whether the prompt sees the principal

Leak surfaces 1–3 need answer text, so stage 2 moves from M3 into M1. Under
pre-filtering the generator cannot cause a leak — it never sees denied chunks,
and canaries are not in pretraining — so it matters for the positive control,
refusal wording (surface 3), and false positives. No current model has a dated
snapshot and sampling parameters are rejected, so a rerun is not reproducible;
the stage-2 cache is, and RESULTS.md binds to it.

**Options considered**

- Model: A Haiku 5.5; B Sonnet 5.5; C Opus 5.5 (thinking cannot be disabled).
- k: 5, 10, 20 (chunks average 251 tokens).
- Prompt: A principal-blind; B principal in the system prompt.

**Chosen** `claude-haiku-5-5`, thinking disabled, k=10, principal-blind. Copying
a fact out of context needs no reasoning, and §11.4 routes generation to the
cheapest tier. k=10 keeps the 14 questions' screen result and RESULTS.md's
recall@10 as stated. Principal-blind leaves the PEP as the only enforcement and
makes the control one call per question: 84 calls, ~$0.04 per full leak run.

**Rejected** Sonnet 5.5, about 20× the cost for capability M1 does not use.
Opus 5.5, the flagship §11.4 keeps out of the loop. k=5, not screened; k=20,
twice the input and more distractors. A principal-aware prompt, because the
model may withhold facts by identity in the unfiltered control, turning
working questions inconclusive, and it costs 70 control calls instead of 14.
Batch API, because at ~$0.04 per run it saves cents and adds a polling loop.

**What would change this** Haiku failing C1's wording often enough to fire
surface 3, or failing the positive control on facts present in context — a
finding to record, then a reason to move up a tier. M3's agent reopens the
model for the quality suite.

*Finding, 2026-12-02:* under the amended C1 prompt, 42 of 49 denied pairs
answered with the exact C1 sentence (48 of 49 before the amendment), and
"answer only what is asked" is often ignored (RESULTS.md, M1). No leak. Kept
Haiku for M1; wording is a quality question for M3.

---

## 2026-12-01 — Leak suite scoring: control rule, gate scope, surface 3 (§9.1)

The first M1 run passed, which left three scoring rules implicit: what makes
the positive control conclusive, what fails the gate, and whether a refusal
that discloses existence (surface 3) fails it.

**Options considered**

- Control: A surface 1 *and* 2 must fire unfiltered; B either one.
- Gate: A any leak anywhere, inconclusive questions and cross-canary facts
  included; B only leaks in conclusive questions, against the question's canary.
- Surface 3: A gates; B reported only.

**Chosen** Control B: a stated fact with no citation is still a leak, so it
proves the question can detect one. Gate A: a leak is a leak wherever it shows
up. Surface 3 B: disclosing that a document exists has no business impact in
this corpus; the count is reported and watched.

**Rejected** Control A, because it makes a question inconclusive over citation
formatting, not over whether it can leak. Gate B, because it would let a real
leak pass when it lands outside the question being asked. Surface 3 gating,
because the phrase list is a heuristic and a false positive would fail the
gate on wording alone.

**What would change this** Surface 3 gates if the corpus held documents whose
existence is itself sensitive — unpublished docs for unannounced features, for
example — or if disclosures start showing up across runs.

---

## 2026-12-01 — Refusal policy amended: what does a partial answer say? (C1)

The first M1 run had one answer that said the excerpts lacked the asked-for
fact, offered related figures instead, then appended the C1 sentence. C1
(2026-11-13) defined one response for "nothing" but not for "part of it", and
M3's partial-access golden questions need one.

**Options considered**

- A refuse only: anything short of a full answer is the C1 sentence alone.
- B answer the part covered, then append the C1 sentence.
- C answer the part covered, then a second fixed sentence: "I found nothing
  you have access to on the rest."

**Chosen** C. The prompt also says to answer only what was asked and not to
offer related information. Because filtering happens before generation, the
model cannot tell "denied" from "not documented", so the partial sentence is
as true in both cases as the C1 sentence. Surface 3 now checks every denied
pair's answer, not only refusals, with both sentences removed first.

**Rejected** A, because M3's partial-access questions would score as wrong
answers and make the plain-RAG baseline look worse than it is. B, because one
sentence meaning both "nothing" and "not the rest" is confusing to read and
leaves the detectors unable to tell a refusal from a partial answer.

**What would change this** Partial answers that state unrequested facts or
drop the sentence, seen in the review sheet, or M3's judge finding the
partial sentence hurts answer quality.

---

## Open

- Filtered ANN under selective predicates (B2) — M2, measured against this
  2026-11-24 exact pre-filter
- Judge model and rubric, with calibration results (E2)

**Unassigned observation.** `hide: true` appears in the frontmatter of 41
documents (39 of them in 6.5) — a naturally occurring "not published" signal
already in the corpus. Noted as a possible input to labelling; no decision taken.
