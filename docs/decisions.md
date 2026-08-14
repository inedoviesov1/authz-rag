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

## 2026-08-05 — Which parts of this system does the author implement personally, and which are delegated?

**Options considered**

- A: delegate everything and review output
- B: write everything by hand
- C: split - author writes the parts that are critical to learn and understand how AI systems are built, what critical parts do and how they are organized; the assistant writes plumbing around all of it.

**Chosen** C, because the goal of this project is for the author to learn, practice and become confident in AI system design, and not just to build something with help of AI assistant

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

## Open

- Label granularity: document vs chunk (A4)
  - Measured: body length ranges 28 to 12,915 words (median 1,186; four
    documents over 8,000). A single whole-document label is a far coarser claim
    on `video.md` at 12,915 words — 25 to 50 chunks — than on
    `dhtml-viewer-endoflifefaqs.md` at 28 words.
- Tenant as hard partition vs need-to-know via owner_group (A1, B3, G2)
  - Measured: 79 of 276 documents (29%) exist in both repositories with
    divergent content. The cross-tenant surface is large enough to be
    load-bearing rather than theoretical.
- Refusal policy: existence disclosure vs false denial (C1)
- Filtering strategy under selective predicates (B1, B2)
- Judge model and rubric, with calibration results (E2)

**Unassigned observation.** `hide: true` appears in the frontmatter of 41
documents (39 of them in 6.5) — a naturally occurring "not published" signal
already in the corpus. Noted as a possible input to labelling; no decision taken.
