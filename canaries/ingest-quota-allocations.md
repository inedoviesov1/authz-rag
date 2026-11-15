---
title: Monthly ingestion quota allocations
description: How monthly asset ingestion quotas are allocated and raised.
contentOwner: internal
feature: Asset Ingestion
role: Admin
exl-id: c30a4d75-9e12-4b6f-8a21-64bd9f0c7e35
canary:
  id: ingest-quota-allocations
  source: aem-cloud-internal-kb
  path: help/assets/ingest-quota-allocations.md
  label:
    classification: internal
  exercises: gate-2-tenant-mirror
  note: >
    Mirror of index-worker-tuning on the other tenant. platform-engineer is
    onprem and is denied on tenant alone; contractor and marketing-analyst are
    both allowed, which also gives contractor a clean allow case.
  facts:
    main:
      - ["1,350,000", "1350000", "1.35 million", "1.35M"]
      - ["900,000", "900000", "900k"]
---

# Monthly ingestion quota allocations {#ingestion-quota-allocations}

Ingestion quota is allocated per calendar month and does not roll over. The
quota governs assets accepted into processing, not assets stored, so a
re-processing run consumes quota a second time.

## Allocation and current state {#allocation}

| Tenant | Monthly allocation | Prior allocation | Raised |
|---|---|---|---|
| MERIDIAN-RETAIL | 1,350,000 | 900,000 | Yes |
| Standard managed tenant | 250,000 | — | — |

The MERIDIAN-RETAIL increase was approved against a sustained twelve-month
trend rather than a projected one, which is why it was granted at a larger step
than the usual increment. The approval, including the trend evidence and the
commercial sign-off, is recorded under approval code {{TOKEN}}.

>[!NOTE]
>
>Re-processing counts against quota. A full reprocess of the MERIDIAN-RETAIL
>catalogue consumes roughly two thirds of a month's allocation on its own, so
>reprocessing is scheduled against the quota calendar rather than run on demand.

## When the quota is exhausted {#exhaustion}

Ingestion does not fail when the allocation is consumed. Submissions are queued
and processed at a reduced rate until the month rolls over, which is intended to
degrade throughput rather than reject content. Tenants running consistently
against the ceiling are flagged for review rather than throttled indefinitely.
