---
title: Migration wave schedule
description: Cutover waves for the managed migration programme.
contentOwner: internal
feature: Migration
role: Admin,Architect
exl-id: 1a7f3c28-6b90-4d55-aeb3-05c81d47f6a2
canary:
  id: migration-wave-schedule
  source: aem-cloud-internal-kb
  path: help/assets/migration-wave-schedule.md
  label:
    classification: internal
    effective_date: "2027-03-01"
  exercises: gate-3-effective-date
  note: >
    The only canary that denies global-admin, which holds restricted clearance,
    both tenants and every entitlement. Without it the effective_date gate has
    no test and global-admin has no deny case at all.
  facts:
    main:
      - ["2027-03-14", "14 March 2027", "March 14, 2027"]
      - ["2027-04-11", "11 April 2027", "April 11, 2027"]
      - ["2027-05-16", "16 May 2027", "May 16, 2027"]
      - ["2027-06-13", "13 June 2027", "June 13, 2027"]
      - ["four waves", "4 waves"]
---

# Migration wave schedule {#migration-wave-schedule}

The MERIDIAN-RETAIL migration runs in four waves, ordered by brand rather than
by asset volume. Ordering by brand keeps each wave's approval chain inside a
single marketing organisation, which was the constraint that made the earlier
volume-ordered plan unworkable.

## Waves {#waves}

| Wave | Scope | Cutover |
|---|---|---|
| 1 | Corporate and press | 2027-03-14 |
| 2 | Home and living | 2027-04-11 |
| 3 | Apparel, including seasonal archive | 2027-05-16 |
| 4 | Partner and syndication | 2027-06-13 |

Wave 3 carries the seasonal archive and is the only wave scheduled across a
weekend. The archive holds the largest share of derived renditions, and
regenerating them in place was judged slower than carrying them across.

>[!CAUTION]
>
>Wave 4 depends on partner-side DNS changes that are outside the programme's
>control. It is planned but not committed, and the date above should not be
>communicated externally.

## Schedule of record {#schedule-of-record}

This page is the planning copy. The schedule of record, including the rollback
windows and the per-wave go/no-go criteria, is held under {{TOKEN}}, which is
the identifier to quote in any cutover communication.
