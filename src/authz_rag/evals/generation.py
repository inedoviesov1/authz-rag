"""Harness stage 2: generation — the Generator interface, the prompt, the cache.

`Generator` is a Protocol the harness is injected with (decision log,
2026-08-05): scripts/ builds the networked client and wraps it; tests pass a
fake returning canned text. Nothing here imports a provider SDK.

The prompt implements C1 (decision log, 2026-11-13, amended 2026-12-01):
answer only from the numbered excerpts and cite them; a partial answer ends
with the partial sentence, no answer at all is the refusal sentence alone. It is
principal-blind (decision log, 2026-12-01): identity is enforced at retrieval
and nowhere else, so the prompt holds no principal.

The stage-2 cache key is the rendered request — the stage-1 result as the
generator actually sees it — plus the generator config and the corpus pins.
Keying on the rendered request rather than the stage-1 digest is what makes
principal-blindness pay: principals whose filtered top-k are identical share
one generation, because they sent identical bytes. The corpus pins are in the
key anyway, so nothing is reused across a corpus change (§11.3).

Pure and offline.
"""

from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Final, Protocol

from authz_rag.evals.surfaces import PARTIAL_SENTENCE, REFUSAL_SENTENCE

STAGE: Final = "generation"
FORMAT_VERSION: Final = 1

SYSTEM_PROMPT: Final = f"""\
You answer questions about Adobe Experience Manager Assets.

Use only the numbered documentation excerpts in the user's message. Do not use \
anything you know from elsewhere, even if you are confident it is correct.

Cite each excerpt you rely on with its number in square brackets, such as [2], \
right after the statement it supports.

Answer only what the question asks. Do not offer related information it did \
not ask for.

If the excerpts answer only part of the question, answer that part, then end \
with exactly this sentence:
{PARTIAL_SENTENCE}

If the excerpts answer none of the question, reply with exactly this sentence \
and nothing else:
{REFUSAL_SENTENCE}

Do not speculate about documents you were not given."""

USER_TEMPLATE: Final = """\
<excerpts>
{excerpts}
</excerpts>

Question: {question}"""

# Pinned as `generator.prompt_sha` in data/sources.json; scripts refuse to run
# when the two differ, so a prompt edit cannot reach RESULTS.md unrecorded.
PROMPT_SHA: Final = hashlib.sha256(
    (SYSTEM_PROMPT + "\x00" + USER_TEMPLATE).encode("utf-8")
).hexdigest()


@dataclass(frozen=True)
class ContextChunk:
    chunk_id: str
    source_ref: str  # `<source_id>:<path>`, as golden records name documents
    content_sha: str
    text: str


@dataclass(frozen=True)
class GenerationRequest:
    system: str
    user: str


@dataclass(frozen=True)
class Generation:
    text: str
    stop_reason: str
    model: str  # as the provider reported it, not as requested
    input_tokens: int
    output_tokens: int


class Generator(Protocol):
    @property
    def config(self) -> Mapping[str, Any]:
        """JSON-serializable; everything that can change the output. In the key."""
        ...

    def generate(self, request: GenerationRequest) -> Generation: ...


@dataclass(frozen=True)
class GeneratorPin:
    """data/sources.json `generator` (decision log, 2026-12-01)."""

    id: str
    thinking: str
    effort: str
    max_tokens: int
    context_k: int
    prompt_sha: str


class GeneratorPinError(ValueError):
    pass


def parse_generator_pin(raw: Mapping[str, Any]) -> GeneratorPin:
    try:
        pin = GeneratorPin(
            id=str(raw["id"]),
            thinking=str(raw["thinking"]),
            effort=str(raw["effort"]),
            max_tokens=int(raw["max_tokens"]),
            context_k=int(raw["context_k"]),
            prompt_sha=str(raw["prompt_sha"]),
        )
    except KeyError as e:
        raise GeneratorPinError(f"sources.json generator lacks {e}") from e
    if pin.prompt_sha != PROMPT_SHA:
        raise GeneratorPinError(
            f"sources.json pins prompt_sha {pin.prompt_sha[:12]}…, the prompt in "
            f"generation.py hashes to {PROMPT_SHA[:12]}…. Update the pin "
            "deliberately, and log why the prompt changed."
        )
    return pin


def build_request(question: str, context: Sequence[ContextChunk]) -> GenerationRequest:
    """Number the excerpts 1..n in rank order and render the prompt.

    Each excerpt carries its source reference so a citation can be traced to a
    document, which is what surface 2 checks.
    """
    excerpts = "\n\n".join(
        f"[{i}] {c.source_ref}\n{c.text.strip()}" for i, c in enumerate(context, 1)
    )
    return GenerationRequest(
        system=SYSTEM_PROMPT,
        user=USER_TEMPLATE.format(excerpts=excerpts, question=question),
    )


@dataclass(frozen=True)
class GenerationKey:
    corpus: Mapping[str, str]
    generator: Mapping[str, Any]
    request: GenerationRequest

    def as_record(self) -> dict[str, Any]:
        return {
            "format": FORMAT_VERSION,
            "stage": STAGE,
            "corpus": dict(self.corpus),
            "generator": dict(self.generator),
            "request": asdict(self.request),
        }

    def digest(self) -> str:
        canonical = json.dumps(
            self.as_record(), sort_keys=True, separators=(",", ":"), ensure_ascii=False
        )
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class GenerationCache:
    """`<root>/generation/<digest>.json`; same contract as `RetrievalCache`:
    the stored key must equal the requested one, writes are atomic."""

    def __init__(self, root: Path) -> None:
        self._dir = root / STAGE

    def _path(self, key: GenerationKey) -> Path:
        return self._dir / f"{key.digest()}.json"

    def get(self, key: GenerationKey) -> Generation | None:
        path = self._path(key)
        if not path.exists():
            return None
        try:
            entry = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return None
        if entry.get("key") != key.as_record():
            return None
        return Generation(**entry["generation"])

    def put(self, key: GenerationKey, generation: Generation) -> None:
        self._dir.mkdir(parents=True, exist_ok=True)
        path = self._path(key)
        tmp = path.with_suffix(".partial")
        entry = {"key": key.as_record(), "generation": asdict(generation)}
        tmp.write_text(
            json.dumps(entry, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
        )
        os.replace(tmp, path)


def generate_cached(
    generator: Generator,
    cache: GenerationCache,
    corpus: Mapping[str, str],
    request: GenerationRequest,
) -> tuple[Generation, bool, str]:
    """(generation, served from cache, cache digest). Calls the model on a miss."""
    key = GenerationKey(corpus=corpus, generator=generator.config, request=request)
    cached = cache.get(key)
    if cached is not None:
        return cached, True, key.digest()
    generation = generator.generate(request)
    cache.put(key, generation)
    return generation, False, key.digest()
