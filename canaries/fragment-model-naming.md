---
title: Content Fragment model naming standard
description: The mandated naming standard for Content Fragment models.
contentOwner: internal
feature: Content Fragments
role: Architect,Developer
exl-id: 6a03d7c5-1b48-49e2-b70f-8d51c94a2e63
canary:
  id: fragment-model-naming
  source: aem-cloud-internal-kb
  path: help/assets/fragment-model-naming.md
  label:
    classification: internal
    entitlement: content-fragments
  exercises: gate-5-entitlement-cross-product
  note: >
    Content Fragments are a Sites license, so this crosses products inside an
    Assets corpus. Only global-admin holds the entitlement. Filed at a flat
    path rather than under content-fragments/, so the path rule says
    assets-base and the override contradicts it.
  facts:
    main:
      - ["mr-<domain>-<entity>-v<major>"]
---

# Content Fragment model naming standard {#fragment-model-naming}

Content Fragment models at MERIDIAN-RETAIL follow a mandated naming standard.
The standard exists because models are referenced by name in downstream
delivery contracts, and renaming a model after those contracts exist is a
breaking change with no deprecation path.

## The standard {#the-standard}

```
mr-<domain>-<entity>-v<major>
```

| Segment | Rule |
|---|---|
| `mr-` | Fixed prefix. Distinguishes governed models from imported ones. |
| `<domain>` | One of `catalog`, `editorial`, `partner`, `legal`. Closed set. |
| `<entity>` | Singular noun, lowercase, no separators. |
| `<major>` | Integer, starting at 1. Incremented only on a breaking change. |

A model named outside this pattern is rejected at review rather than renamed,
because a rename after publication breaks the delivery contract the standard is
meant to protect.

>[!NOTE]
>
>The major version is part of the name, not metadata. Two major versions of the
>same entity are two models and coexist; there is no in-place upgrade.

## Domain ownership {#domain-ownership}

Each domain has a nominated owner who approves new entities within it. The
`legal` domain additionally requires sign-off outside the marketing
organisation, which is the only domain where model creation is not
self-service.

The standard, the closed domain set and the current owners are recorded under
governance record {{TOKEN}}.
