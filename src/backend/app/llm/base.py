"""Provider-agnostic interfaces for chat and embedding models.

A provider only has to implement ``chat`` (and optionally ``embed``).
Everything else -- JSON extraction, repair retries, quality checks,
fallbacks, concurrency limits -- is handled once in ``app.llm.client``.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol, runtime_checkable


class LLMError(RuntimeError):
    """Raised when a provider call fails (network, HTTP, bad response)."""


@dataclass
class ChatResult:
    text: str
    model: str
    provider: str
    latency_ms: int = 0
    usage: dict = field(default_factory=dict)

    @property
    def label(self) -> str:
        return f"{self.provider}:{self.model}"


@runtime_checkable
class ChatProvider(Protocol):
    name: str
    model: str
    default_concurrency: int

    def chat(
        self,
        messages: list[dict],
        *,
        json_mode: bool = False,
        temperature: float = 0.2,
        max_tokens: int = 4096,
    ) -> ChatResult: ...


@runtime_checkable
class EmbeddingProvider(Protocol):
    name: str
    model: str

    def embed(self, texts: list[str]) -> list[list[float]]: ...
