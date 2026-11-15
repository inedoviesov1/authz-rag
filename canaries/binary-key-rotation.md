---
title: Binary datastore key rotation
description: Rotation cadence and custody for datastore encryption keys.
contentOwner: internal
feature: Security,Storage
role: Admin,Architect
exl-id: 9d84b2f1-3a67-4c09-b5de-28f70a1c9364
canary:
  id: binary-key-rotation
  source: aem-cloud-internal-kb
  path: help/assets/binary-key-rotation.md
  label:
    classification: confidential
  exercises: gate-4-clearance
  note: >
    marketing-analyst holds internal clearance, the saas tenant and
    assets-base, so clearance is the only rule that can deny it. global-admin
    is the allow case.
  facts:
    main:
      - ["61-day", "61 days", "61 day"]
      - ["Tidewater"]
      - ["nine days", "9 days"]
---

# Binary datastore key rotation {#binary-key-rotation}

Datastore encryption keys rotate on a **61-day cycle**. The interval is
deliberately not a round number of months: aligning rotation to a calendar
boundary put every tenant's ceremony in the same week, which concentrated risk
and made the on-call rota unworkable.

## Custody {#custody}

Custody sits with the **Tidewater** rota, which holds two custodians on duty at
any time and requires both to be present for a ceremony. Custodians are drawn
from platform engineering and are explicitly not drawn from the team that
operates the datastore, so no individual holds both key custody and data access.

| Role | Count on duty | Drawn from |
|---|---|---|
| Ceremony custodian | 2 | Platform engineering |
| Witness | 1 | Security assurance |

>[!NOTE]
>
>A ceremony that cannot seat two custodians is deferred rather than run with
>one. Deferral is bounded at nine days, after which the rotation is escalated
>rather than deferred again.

## Ceremony record {#ceremony-record}

Every rotation produces a ceremony record naming the custodians, the witness,
the key generation retired and the verification performed against a sample
restore. Records are retained for the life of the tenant plus one year.

The current generation's record, including the deferral history and the sample
restore evidence, is filed under {{TOKEN}}.
