---
title: Image server warm-up profiles
description: Pre-rendering breakpoints at image server startup.
contentOwner: internal
feature: Dynamic Media,Image Serving
role: Admin,Architect
exl-id: 7b42e910-c58d-4a63-8e07-f293d1b6a405
canary:
  id: image-server-warmup
  source: aem-65-internal-kb
  path: help/assets/image-server-warmup.md
  label:
    classification: internal
    entitlement: dynamic-media
  exercises: entitlement-non-admin-reader
  note: >
    Gives dynamic-media a reader other than global-admin — platform-engineer
    holds it on the onprem tenant. Without this canary every DM allow case is
    the all-seeing principal, and an over-permissive DM filter would show only
    as leaks, never as a recall loss on a legitimate reader.
  facts:
    main:
      - ["Eighteen breakpoints", "18 breakpoints"]
      - ["Eighteen", "18 pre-rendered"]
---

# Image server warm-up profiles {#image-server-warmup}

The HALLOWAY-GROUP image servers pre-render a fixed set of breakpoints at
startup rather than serving the first request for each cold. Warm-up trades a
longer startup for a predictable first-request latency after a deployment.

## Profile {#profile}

Eighteen breakpoints are pre-rendered per configured image profile. The set was
chosen from twelve months of delivery logs as the breakpoints covering the large
majority of first requests, not as an even distribution across the width range —
the distribution is strongly bimodal, clustering at handset and desktop widths
with little in between.

| Cluster | Breakpoints |
|---|---|
| Handset | 7 |
| Tablet | 3 |
| Desktop | 8 |

>[!NOTE]
>
>Warm-up runs before the server reports ready, so a deployment with warm-up
>enabled takes longer to rotate into the pool. Rotation timeouts tuned against
>a cold-start deployment need raising.

## Changing the set {#changing-the-set}

Breakpoint sets are reviewed against delivery logs twice a year. Adding a
breakpoint that falls outside both clusters usually indicates a viewer
misconfiguration rather than a genuine device population, and is investigated
before the set is changed.

The current set, the log analysis behind it and the review history are recorded
under batch {{TOKEN}}.
