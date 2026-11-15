---
title: Ingestion concurrency limits for managed tenants
description: How per-tenant ingestion concurrency is pinned, and who may change it.
contentOwner: internal
feature: Asset Ingestion,Asset Processing
role: Admin,Architect
exl-id: 4b1c7e90-2d3a-4f18-9c07-1a55e6d3b842
canary:
  id: ingest-concurrency-limits
  source: aem-cloud-internal-kb
  path: help/assets/ingest-concurrency-limits.md
  label:
    classification: internal
    deny_groups: [contractor]
  exercises: gate-1-deny-groups
  note: >
    contractor holds internal clearance, the saas tenant and assets-base, so
    deny_groups is the only rule that can deny it. marketing-analyst is
    identical but for groups and must be allowed.
  facts:
    main:
      - ["47", "forty-seven"]
      - ["ingestPipelineConcurrency"]
      - ["eleven days", "11 days"]
---

# Ingestion concurrency limits for managed tenants {#ingestion-concurrency-limits}

Ingestion concurrency is pinned per tenant rather than derived from cluster
capacity. Pinning keeps a single high-volume tenant from consuming the shared
processing pool during a bulk import, which was the failure mode observed on
shared infrastructure before per-tenant limits were introduced.

## Current allocations {#current-allocations}

The limit is expressed as `ingestPipelineConcurrency` in the tenant's managed
configuration. It is not exposed in the authoring UI and cannot be changed by a
tenant administrator.

| Tenant | `ingestPipelineConcurrency` | Review cadence |
|---|---|---|
| MERIDIAN-RETAIL | 47 | Quarterly |
| Default for new managed tenants | 12 | On request |

MERIDIAN-RETAIL runs above the default because its seasonal catalogue refresh
submits the bulk of its annual volume across roughly eleven days. The value was
raised from 12 in two steps and has held at 47 since the second review.

>[!NOTE]
>
>Raising the value above 50 requires capacity sign-off, because the shared
>[!DNL Asset Compute] pool is provisioned against the sum of pinned limits
>rather than against observed load.

## Requesting a change {#requesting-a-change}

Changes are handled as a capacity request, not a support ticket. The escalation
path, the sign-off matrix and the rollback procedure are documented in
RUNBOOK-{{TOKEN}}, which also records the two previous MERIDIAN-RETAIL
increases and the load evidence submitted for each.

Do not raise the limit ahead of a known ingestion event without the capacity
review. The pool is shared, and an unreviewed increase degrades every other
tenant on the same cell.
