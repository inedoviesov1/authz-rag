"""The retrieval interface the eval harness depends on, and M0's implementation.

`Retriever` is what the harness is injected with. M0 passes
`UnfilteredRetriever`, which ignores the principal; M1 passes
`FilteredRetriever`, the policy enforcement point (PEP): it asks the PDP about
every document before searching, and searches only what is allowed (decision
log, 2026-11-24). The harness does not change between the two.

A retriever carries its own `config`: everything about it that can change a
ranking. The stage-1 cache key includes it, so a retriever cannot be swapped
or reconfigured without invalidating cached rankings — the key does not rely
on someone remembering to add a field.

Pure and offline.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any, Protocol

import numpy as np

from authz_rag.labels.model import Label
from authz_rag.policy import AccessFn, Decision, Principal
from authz_rag.retrieval.embedding import Embedder
from authz_rag.retrieval.index import Hit, IndexSnapshot, search


class Retriever(Protocol):
    """Top-`n` chunks for `query`, as `principal` is allowed to see them.

    A `Protocol`, so any object with these two members satisfies it, with no
    `implements` clause — test fakes included.
    """

    @property
    def config(self) -> Mapping[str, Any]:
        """JSON-serializable; part of the stage-1 cache key."""
        ...

    def retrieve(self, principal: Principal, query: str, n: int) -> Sequence[Hit]: ...


class UnfilteredRetriever:
    """M0 naive retrieval: exact search over every chunk, principal ignored.

    Every principal sees the same ranking. That is the baseline M1 is measured
    against, not an access-control behaviour.
    """

    def __init__(self, embedder: Embedder, index: IndexSnapshot) -> None:
        self._embedder = embedder
        self._index = index

    @property
    def config(self) -> Mapping[str, Any]:
        # `@property` exposes a method as a read-only attribute: `r.config`,
        # not `r.config()` — a getter with no setter.
        return {"name": "unfiltered", "search": "exact"}

    def retrieve(self, principal: Principal, query: str, n: int) -> Sequence[Hit]:
        del principal  # unused by design at M0; `del` says so explicitly
        vector = self._embedder.embed_queries([query])[0]
        return search(self._index, vector, n)


@dataclass(frozen=True)
class DocumentDecision:
    """One PDP decision, at the unit it was made on: the document (A4)."""

    content_sha: str
    path: str
    decision: Decision


@dataclass(frozen=True)
class RetrievalAudit:
    """What one filtered retrieval emits (§7): every document decision,
    allowed and denied, with its `rule_id` (decision log, 2026-11-29); how many
    chunks were candidates; and the final top-n with scores.

    Frozen, like `Decision`, so an emitted record cannot be edited afterwards.
    """

    principal_id: str
    query: str
    now: date
    decisions: tuple[DocumentDecision, ...]
    candidates: int
    hits: tuple[Hit, ...]


AuditSink = Callable[[RetrievalAudit], None]


class FilteredRetriever:
    """M1 pre-filter: exact search over the chunks `principal` may access.

    Per call: one `can_access` per document (288, not 3,089 — labels are per
    document), spread to a per-chunk mask, then `search` over the allowed rows
    only. A denied chunk is never a candidate, so nothing downstream of this
    class can see it.

    Fails closed at construction: a chunk whose document has no label is an
    error, not an allow.

    `can_access` is injected rather than imported so tests can pass a toy PDP;
    the real one comes from scripts/. `audit`, when given, receives one
    `RetrievalAudit` per call — the L0 log is a sink, not something the
    retriever writes to disk.
    """

    def __init__(
        self,
        embedder: Embedder,
        index: IndexSnapshot,
        labels: Mapping[str, Label],
        can_access: AccessFn,
        now: date,
        audit: AuditSink | None = None,
    ) -> None:
        documents = sorted(set(index.content_shas))
        unlabelled = [sha for sha in documents if sha not in labels]
        if unlabelled:
            raise ValueError(
                f"{len(unlabelled)} indexed document(s) have no label, "
                f"e.g. {unlabelled[0]}; refusing to guess an access decision"
            )
        self._embedder = embedder
        self._index = index
        self._labels = tuple(labels[sha] for sha in documents)
        self._can_access = can_access
        self._now = now
        self._audit = audit
        # Row i of the index belongs to document `self._row_document[i]`. With
        # it, a per-document bool array becomes a per-chunk mask in one step:
        # `doc_allowed[self._row_document]` picks, for every row, its
        # document's answer — an array lookup, like `rows.map(doc -> allowed[doc])`.
        position = {sha: i for i, sha in enumerate(documents)}
        self._row_document = np.array(
            [position[sha] for sha in index.content_shas], dtype=np.intp
        )

    @property
    def config(self) -> Mapping[str, Any]:
        # `now` changes decisions, so it changes rankings: it is in the cache
        # key. The labels are pinned by `labels_sha` in the key's pins.
        return {"name": "prefilter", "search": "exact", "now": self._now.isoformat()}

    def decide(self, principal: Principal) -> tuple[DocumentDecision, ...]:
        """The PDP's answer for every indexed document, in content_sha order."""
        return tuple(
            DocumentDecision(
                label.content_sha,
                label.path,
                self._can_access(principal, label, self._now),
            )
            for label in self._labels
        )

    def retrieve(self, principal: Principal, query: str, n: int) -> Sequence[Hit]:
        decisions = self.decide(principal)
        doc_allowed = np.array([d.decision.allowed for d in decisions], dtype=np.bool_)
        mask = doc_allowed[self._row_document]
        vector = self._embedder.embed_queries([query])[0]
        hits = search(self._index, vector, n, allowed=mask)
        if self._audit is not None:
            self._audit(
                RetrievalAudit(
                    principal_id=principal.id,
                    query=query,
                    now=self._now,
                    decisions=decisions,
                    candidates=int(mask.sum()),
                    hits=tuple(hits),
                )
            )
        return hits
