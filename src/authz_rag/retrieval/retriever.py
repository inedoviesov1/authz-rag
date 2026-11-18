"""The retrieval interface the eval harness depends on, and M0's implementation.

`Retriever` is what the harness is injected with. M0 passes
`UnfilteredRetriever`, which ignores the principal; M1 passes one that enforces
access at retrieval time (design topics B1/B2, not decided here). The harness
does not change between the two.

A retriever carries its own `config`: everything about it that can change a
ranking. The stage-1 cache key includes it, so a retriever cannot be swapped
or reconfigured without invalidating cached rankings — the key does not rely
on someone remembering to add a field.

Pure and offline.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, Protocol

from authz_rag.policy import Principal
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
