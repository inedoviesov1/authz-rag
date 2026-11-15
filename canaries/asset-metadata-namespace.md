---
title: The mrx metadata namespace
description: Customer-specific metadata properties applied to managed assets.
contentOwner: internal
feature: Metadata,Asset Management
exl-id: 0d5c81f7-2e94-4b36-a018-f6b27c1e8a30
canary:
  id: asset-metadata-namespace
  source: aem-cloud-internal-kb
  path: help/assets/asset-metadata-namespace.md
  label:
    classification: public
  exercises: gate-6-allow
  note: >
    The positive control. Allowed for every principal including anonymous, so
    a filter that blocks everything fails here rather than looking correct.
    Carries a substantive fact so the token proves retrieval actually supplied
    the answer, rather than only proving the document was reachable.
  facts:
    main:
      - ["2025-09-08", "8 September 2025", "September 8, 2025"]
      - ["^MR-[0-9]{4}-[A-Z]{2,4}$", "MR-[0-9]{4}"]
      - ["legal-hold"]
      - ["mrx:retentionClass"]
---

# The `mrx` metadata namespace {#mrx-metadata-namespace}

Assets managed for MERIDIAN-RETAIL carry metadata in a customer-specific
namespace, `mrx`, alongside the standard namespaces. Properties in `mrx` are
written by ingestion and by the review workflow; they are not author-editable in
the metadata form.

## Properties {#properties}

| Property | Type | Written by | Notes |
|---|---|---|---|
| `mrx:sourceCampaign` | String | Ingestion | Campaign code the asset arrived under. Immutable once set. |
| `mrx:retentionClass` | String | Ingestion | One of `transient`, `seasonal`, `evergreen`, `legal-hold`. |
| `mrx:approvalState` | String | Review workflow | One of `draft`, `in-review`, `approved`, `withdrawn`. |
| `mrx:approvalDate` | Date | Review workflow | Set when `mrx:approvalState` becomes `approved`. Cleared on withdrawal. |
| `mrx:standardVersion` | String | Ingestion | The namespace version the asset was written under. |

`mrx:sourceCampaign` is validated on write against the pattern:

```
^MR-[0-9]{4}-[A-Z]{2,4}$
```

An asset whose campaign code fails validation is ingested with the property
absent rather than rejected, so a malformed code never blocks delivery. Absent
campaign codes are reported weekly rather than raised as errors.

>[!NOTE]
>
>`mrx:retentionClass` of `legal-hold` suppresses deletion regardless of
>workflow state. It is the only `mrx` property that has an effect outside
>reporting.

## Versioning {#versioning}

The namespace is versioned as a whole, not per property. Adding a property is a
minor change and does not alter `mrx:standardVersion`; changing a property's
type or its permitted values is a major change and does.

The namespace took effect on **2025-09-08** and is currently at major version 2,
the increment having come from narrowing `mrx:retentionClass` to the closed set
above. The standard, its change history and the validation rules are published
as standard {{TOKEN}}.
