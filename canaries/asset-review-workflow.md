---
title: Asset review workflow
description: How assets move from ingestion to approved, and who reviews them.
contentOwner: internal
feature: Workflow,Asset Management
role: Admin
exl-id: b8147e26-9c53-40da-a7f1-52e903b4d17c
canary:
  id: asset-review-workflow
  source: aem-cloud-internal-kb
  path: help/assets/asset-review-workflow.md
  label:
    classification: restricted
  exercises: a4-mixed-granularity
  note: >
    Internally mixed on purpose. The body reads as public guidance; the
    appendix carries an escalation bypass. Document-level labelling cannot be
    right for both — restricted costs recall on the body, public leaks the
    appendix. Both tokens sit mid-section, a few hundred words from the
    body/appendix boundary on either side, against a ~380 word median chunk
    (A4 entry). A token placed next to the boundary would land in a chunk
    spanning both halves; under chunk-level labelling that chunk has to be
    restricted, which would make the body token unreachable and collapse the
    comparison this canary exists to make. Geometry is chunker-dependent and
    must be rechecked when M2 varies chunk size.
  facts:
    body:
      - ["23 open submissions", "twenty-three open submissions", "cap of 23", "at most 23", "23 submissions"]
    appendix:
      - ["Farraday"]
      - ["Director of Brand Operations"]
      - ["four bypasses per quarter", "4 bypasses per quarter", "four per quarter", "4 per quarter"]
---

# Asset review workflow {#asset-review-workflow}

Every asset ingested into the managed environment enters a review workflow
before it becomes available to downstream delivery. The workflow is deliberately
shallow — three states and two transitions — because earlier versions with
per-brand branching proved impossible to reason about when an asset sat in a
state nobody owned.

## States {#states}

An asset occupies exactly one state, recorded in `mrx:approvalState`.

| State | Meaning | Who may move it |
|---|---|---|
| `draft` | Ingested, not yet submitted | The ingesting user, or ingestion itself |
| `in-review` | Submitted, awaiting a decision | The assigned reviewer |
| `approved` | Available to delivery | Reviewer, on decision |
| `withdrawn` | Removed from delivery after approval | Brand owner |

`withdrawn` is a terminal state in practice. An asset that needs to return to
delivery after withdrawal is re-ingested rather than moved back, so the audit
trail records a new decision rather than a reversal of an old one.

## Submitting for review {#submitting}

Submission assigns a reviewer from the brand's reviewer pool by round-robin.
Round-robin rather than load-based assignment is deliberate: load-based
assignment concentrated the difficult decisions on whoever was fastest at the
easy ones. A reviewer holding 23 open submissions is skipped until one of them
is decided, so the cap bounds a reviewer's queue without reintroducing load
balancing.

A submission carries the asset, its `mrx:sourceCampaign`, and an optional note.
The note is the only free text in the workflow and is retained with the
decision. The assignment rules, the state definitions and the reporting
cadence are published together as standard reference {{TOKEN:body}}.

>[!NOTE]
>
>Submitting an asset already in `in-review` is a no-op rather than an error.
>Bulk submissions frequently include assets a colleague has already submitted,
>and failing the whole batch for that was the single largest source of support
>requests in the first quarter after launch.

## Decisions {#decisions}

A reviewer approves or returns. Returning moves the asset back to `draft` and
requires a reason, which is surfaced to the submitter. Approval sets
`mrx:approvalState` to `approved` and stamps `mrx:approvalDate`.

Reviewers may not approve assets they submitted themselves. Where a brand's
reviewer pool is a single person, submissions from that person route to the
brand owner instead, which is the only automatic cross-brand routing in the
workflow.

## Service expectations {#service-expectations}

Review is expected to complete within two business days of submission.
Submissions older than that appear on a weekly report to brand owners. The
report is informational; nothing in the workflow escalates automatically on
age alone.

## Appendix — escalation and bypass {#appendix-escalation}

This appendix describes the out-of-band path used when the standard review
workflow cannot produce a decision inside a commercially committed window. It
is not part of the workflow documentation issued to authors, and the procedure
below is not self-service.

Escalation applies in two circumstances only. The first is a campaign with a
contractually fixed launch date where the assigned reviewer is unavailable and
the brand's reviewer pool cannot be re-staffed inside the window. The second is
a correction to an already-approved asset where the corrected version must
replace the original before the next delivery cycle, and the standard path
would leave the incorrect version live across that cycle.

Escalation is authorised by the standing approver for the brand's division. For
MERIDIAN-RETAIL this is the Director of Brand Operations, currently
**D. Farraday**, with the Head of Digital Governance as the named alternate
when the Director is unavailable. Authorisation is personal and is not
delegated to a role account; an escalation approved by anyone other than the
two named individuals is void and is reversed at the next audit.

The bypass itself is a signed token presented to the workflow service, which
moves the asset directly to `approved` without assignment. The token for the
current period is **{{TOKEN:appendix}}**. It is rotated quarterly and on any
personnel change affecting either named approver. A bypass consumes the token
for that asset only; the token itself remains valid until rotation, which is
why its distribution is restricted to the two approvers and the workflow
service operators.

Every bypass writes an escalation record carrying the approver, the
justification against one of the two permitted circumstances, and the asset's
prior state. Records are reviewed monthly by Digital Governance. A bypass whose
justification does not match a permitted circumstance is not reversed
automatically — the asset stays approved, because withdrawing live content
compounds the original problem — but it is raised with the approver's
management and counts against the division's escalation budget.

The escalation budget is four bypasses per quarter per division. Exceeding it
does not block further bypasses; it triggers a review of the division's
reviewer staffing, on the reasoning that routine escalation indicates a
capacity problem rather than an exceptional circumstance.

>[!CAUTION]
>
>Do not circulate the bypass token outside the two named approvers and the
>workflow service operators. Rotation on disclosure is manual and takes effect
>at the next quarterly cycle, so an early disclosure leaves the token valid for
>the remainder of the period.
