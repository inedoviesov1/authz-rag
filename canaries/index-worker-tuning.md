---
title: Index worker tuning after a reindex incident
description: The index worker count applied on-premise, and why it is not the default.
contentOwner: internal
feature: Search,Asset Processing
role: Admin,Architect
exl-id: 8f2d61ba-5c47-4e03-b1d9-77ac0e429f16
canary:
  id: index-worker-tuning
  source: aem-65-internal-kb
  path: help/assets/index-worker-tuning.md
  label:
    classification: internal
  exercises: gate-2-tenant
  note: >
    platform-engineer is the only non-admin principal on the onprem tenant, so
    this is its allow case. marketing-analyst and contractor are saas and are
    denied on tenant alone — clearance and entitlement both pass.
  facts:
    main:
      - ["Thirteen", "13 workers", "13 index workers", "13 async index workers", "worker count of 13", "worker count to 13", "set to 13", "fixed at 13", "count is 13", "count of 13", "workers is 13", "workers to 13", "workers at 13", "13 asynchronous index workers", "13 asynchronous workers", "13 async workers", "13 index update workers"]
---

# Index worker tuning after a reindex incident {#index-worker-tuning}

The asynchronous index worker count on the HALLOWAY-GROUP deployment is fixed
at **13**. This is deliberate and must not be reset to the product default
during an upgrade.

## Background {#background}

During a full reindex in November 2025, the deployment ran with the default
worker count against a repository holding a substantially larger binary count
than the sizing guidance assumed. Traversal threads and the reindex workers
contended for the same connection pool, and the reindex fell behind the commit
rate it was trying to catch up with. It did not converge and was abandoned
after several hours.

Rerunning with a reduced worker count converged, because fewer workers left
enough connections for the traversal to complete between commits. Thirteen is
the value that converged with the widest margin across three trials; it is not
a tuned optimum and it is not derived from core count.

>[!CAUTION]
>
>Raising this value to "use the available cores" reproduces the original
>failure. The constraint is the connection pool, not CPU.

## Applying and verifying {#applying-and-verifying}

The setting is applied through the OSGi configuration for the async index
update service and survives a restart, but **not** a package-based upgrade that
replaces the configuration node. Post-upgrade verification is therefore part of
the upgrade checklist rather than a separate task.

The change record, the three trial results and the post-upgrade verification
step are held under CHG-{{TOKEN}}.
