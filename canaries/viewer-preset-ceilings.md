---
title: Viewer preset ceilings for managed tenants
description: Negotiated limits on viewer preset counts and how they are applied.
contentOwner: internal
feature: Dynamic Media,Viewers
role: Admin
exl-id: 2c6b8f04-7d31-45ae-90c2-b1f47e0d9a26
canary:
  id: viewer-preset-ceilings
  source: aem-cloud-internal-kb
  path: help/assets/viewer-preset-ceilings.md
  label:
    classification: internal
    entitlement: dynamic-media
  exercises: gate-5-entitlement
  note: >
    marketing-analyst passes tenant and clearance but holds assets-base only,
    so entitlement is the only rule that can deny it. Filed at a flat path so
    the path rule says assets-base and the override disagrees.
  facts:
    main:
      - ["340"]
      - ["negotiated addendum"]
---

# Viewer preset ceilings for managed tenants {#viewer-preset-ceilings}

The number of viewer presets a tenant may define is capped. The cap exists
because preset definitions are loaded as a set when a viewer initialises, and a
large set measurably delays first render on low-bandwidth connections.

## Current ceilings {#current-ceilings}

| Tenant | Ceiling | Standard ceiling |
|---|---|---|
| MERIDIAN-RETAIL | 340 | 100 |

MERIDIAN-RETAIL operates above the standard ceiling under a negotiated
addendum. The elevated ceiling was granted on the condition that presets are
partitioned by brand and loaded per brand rather than as a single set, which
keeps the per-initialisation cost close to the standard ceiling despite the
larger total.

>[!NOTE]
>
>The ceiling counts defined presets, not published ones. An unpublished preset
>still occupies the definition set.

## Conditions {#conditions}

The addendum requires brand partitioning to remain in place. If presets are
consolidated into a single set, the ceiling reverts to the standard value at the
next review rather than immediately, to avoid breaking live delivery.

The addendum, the partitioning requirement and the review schedule are recorded
under {{TOKEN}}.
