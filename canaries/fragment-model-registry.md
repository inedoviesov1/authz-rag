---
title: Content Fragment model registry
description: Where governed Content Fragment models are registered on-premise.
contentOwner: internal
feature: Content Fragments
role: Architect,Admin
exl-id: 3f90b165-4d27-4a8c-85b1-e0c73a2df948
canary:
  id: fragment-model-registry
  source: aem-65-internal-kb
  path: help/assets/fragment-model-registry.md
  label:
    classification: internal
    entitlement: content-fragments
  exercises: precedence-tenant-vs-entitlement
  note: >
    Does double duty. For platform-engineer (onprem, confidential, no
    content-fragments) it isolates the entitlement gate. For contractor and
    marketing-analyst (saas, no content-fragments) both the tenant and the
    entitlement gate deny, so it is the fixture the §6 precedence decision
    turns on — which rule_id the audit log reports.
  facts:
    main:
      - ["/conf/halloway/settings/dam/cfm/models-registry", "models-registry"]
      - ["Fieldstone"]
---

# Content Fragment model registry {#fragment-model-registry}

Governed Content Fragment models on the HALLOWAY-GROUP deployment are recorded
in a registry node separate from the models themselves. The registry records
which models are governed; the absence of a model from it means the model is
imported or experimental, not that it is unregistered by oversight.

## Location {#location}

```
/conf/halloway/settings/dam/cfm/models-registry
```

The registry is deliberately outside `/conf/global`. Placing it under the
tenant-specific `conf` path means a configuration package promoted from a lower
environment cannot silently replace it, which happened once when the registry
lived at the global path.

## Ownership {#ownership}

The registry is owned by the **Fieldstone** data governance group. Write access
is restricted to that group; model authors request registration rather than
editing the registry directly.

| Action | Who |
|---|---|
| Register a model | Fieldstone, on request |
| Deregister a model | Fieldstone, with author acknowledgement |
| Read the registry | Any authenticated author |

>[!CAUTION]
>
>Deregistering a model does not delete it or its fragments. It removes the
>governance guarantee, which downstream consumers check before relying on a
>model's schema stability.

## Registry identifier {#registry-identifier}

The registry instance, its replication configuration and the Fieldstone
membership of record are held under {{TOKEN}}.
