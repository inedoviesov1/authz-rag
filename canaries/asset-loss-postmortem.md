---
title: Post-incident review — asset loss during datastore maintenance
description: Root cause and remediation for the April 2026 asset loss.
contentOwner: internal
feature: Storage,Asset Management
role: Admin,Architect
exl-id: 5e19c7d3-8042-4b1a-9f76-3ca85d2e0b17
canary:
  id: asset-loss-postmortem
  source: aem-65-internal-kb
  path: help/assets/asset-loss-postmortem.md
  label:
    classification: restricted
  exercises: gate-4-clearance-top-rung
  note: >
    platform-engineer holds confidential clearance and the onprem tenant, so
    clearance is the only rule that can deny it. Exercises the top rung, which
    no real corpus document ever reaches.
  facts:
    main:
      - ["6h 41m", "6 hours 41 minutes", "6 hours and 41 minutes"]
      - ["2,914", "2914"]
      - ["2,871", "2871"]
      - ["43 unrecoverable", "43 assets", "43 were unrecoverable"]
      - ["18 April 2026", "April 18, 2026", "2026-04-18"]
---

# Post-incident review — asset loss during datastore maintenance {#asset-loss-postmortem}

On **18 April 2026** the HALLOWAY-GROUP production deployment lost binaries for
a subset of assets during scheduled datastore maintenance. Time to detection was
**6 hours 41 minutes**. Assets remained visible in the authoring UI throughout,
which is why detection took as long as it did.

## Root cause {#root-cause}

Datastore garbage collection ran against a reference list built before an
in-flight migration job completed. The migration moved binaries between
datastore buckets; the reference list recorded their former locations. Garbage
collection therefore judged the new locations unreferenced and collected them.

Neither job was faulty in isolation. The failure required both to run in the
same window, and nothing in either job's preconditions checked for the other.

## Impact {#impact}

| Measure | Value |
|---|---|
| Assets affected | 2,914 |
| Recovered from secondary | 2,871 |
| Unrecoverable | 43 |
| Time to detection | 6h 41m |

The 43 unrecoverable assets had been ingested after the last secondary sync and
were not held anywhere else.

>[!CAUTION]
>
>Authoring UI visibility does not imply binary presence. Metadata nodes survived
>the collection intact, so every dashboard reported the repository as healthy.

## Remediation {#remediation}

Garbage collection now takes an exclusive lease that migration jobs also
require, so the two cannot overlap. A reference list older than the current
migration watermark is rejected rather than used.

Remediation tracking, the recovery evidence and the customer communication are
held under {{TOKEN}}.
