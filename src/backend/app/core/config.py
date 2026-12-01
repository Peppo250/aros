"""Central, env-driven configuration.

Every tunable lives here so the pipeline is plug-and-play: swap models,
providers, sources and thresholds with environment variables only.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from functools import lru_cache

from dotenv import load_dotenv

load_dotenv()


def _env(name: str, default: str | None = None) -> str | None:
    value = os.getenv(name)
    return value if value not in (None, "") else default


def _int(name: str, default: int) -> int:
    try:
        return int(_env(name, str(default)))
    except ValueError:
        return default


def _float(name: str, default: float) -> float:
    try:
        return float(_env(name, str(default)))
    except ValueError:
        return default


def _list(name: str, default: str) -> list[str]:
    return [s.strip() for s in (_env(name, default) or "").split(",") if s.strip()]


DEFAULT_LLM = "ollama:qwen3:8b"
DEFAULT_EMBEDDINGS = "ollama:nomic-embed-text"
ALL_SOURCES = "papers,github,patents,datasets,trends,citations"


@dataclass(frozen=True)
class RoleConfig:
    """Which service backs one model role, and how to reach it."""

    role: str
    spec: str | None
    api_key: str | None = None
    base_url: str | None = None


ROLE_ENV = {"llm": "AROS_LLM", "fast": "AROS_LLM_FAST", "fallback": "AROS_LLM_FALLBACK",
            "embeddings": "AROS_EMBEDDINGS"}


def role_config(role: str) -> RoleConfig:
    """Resolve a role's spec + credentials from the environment.

    Each role may name its own service: AROS_<ROLE>, AROS_<ROLE>_API_KEY, AROS_<ROLE>_BASE_URL.
    The fast role inherits the main model *and its credentials* when AROS_LLM_FAST is unset.
    Without a role key, providers fall back to their own env (OPENAI_API_KEY, ANTHROPIC_API_KEY, ...).
    """
    prefix = ROLE_ENV[role]
    spec = _env(prefix)
    if role == "fast" and not spec:
        main = role_config("llm")
        return RoleConfig("fast", main.spec, main.api_key, main.base_url)
    if role == "llm" and not spec:
        spec = DEFAULT_LLM
    if role == "embeddings" and not spec:
        spec = DEFAULT_EMBEDDINGS
    return RoleConfig(role, spec, _env(f"{prefix}_API_KEY"), _env(f"{prefix}_BASE_URL"))


@dataclass(frozen=True)
class Settings:
    # --- Models: which service backs each role comes from role_config() (AROS_LLM, AROS_LLM_FAST,
    # AROS_LLM_FALLBACK, AROS_EMBEDDINGS + *_API_KEY / *_BASE_URL); these are generation settings.
    llm_temperature: float = field(default_factory=lambda: _float("AROS_LLM_TEMPERATURE", 0.2))
    llm_max_tokens: int = field(default_factory=lambda: _int("AROS_LLM_MAX_TOKENS", 4096))
    llm_timeout_s: int = field(default_factory=lambda: _int("AROS_LLM_TIMEOUT", 600))
    llm_concurrency: int = field(default_factory=lambda: _int("AROS_LLM_CONCURRENCY", 0))  # 0 = provider default
    llm_num_ctx: int = field(default_factory=lambda: _int("AROS_LLM_NUM_CTX", 8192))  # Ollama context window
    llm_think: bool = field(default_factory=lambda: (_env("AROS_LLM_THINK", "false") or "").lower() == "true")
    provider_plugins: list[str] = field(default_factory=lambda: _list("AROS_PROVIDER_PLUGINS", ""))

    # --- Provider endpoints / keys ---
    ollama_host: str = field(default_factory=lambda: _env("OLLAMA_HOST", "http://localhost:11434"))
    openai_base_url: str = field(default_factory=lambda: _env("OPENAI_BASE_URL", "https://api.openai.com/v1"))
    openai_api_key: str | None = field(default_factory=lambda: _env("OPENAI_API_KEY"))
    anthropic_api_key: str | None = field(default_factory=lambda: _env("ANTHROPIC_API_KEY"))
    anthropic_base_url: str = field(default_factory=lambda: _env("ANTHROPIC_BASE_URL", "https://api.anthropic.com"))
    # Reasoning effort for providers that support it (Claude): low | medium | high | xhigh | max.
    # Set AROS_LLM_EFFORT= (empty) to use the model's own default.
    llm_effort: str | None = field(default_factory=lambda: os.getenv("AROS_LLM_EFFORT", "medium") or None)
    # Server-side refusal fallbacks for Claude: auto (models that support it) | on | off
    anthropic_fallbacks: str = field(default_factory=lambda: (_env("AROS_ANTHROPIC_FALLBACKS", "auto") or "auto").lower())

    # --- Orchestration ---
    orchestrator: str = field(default_factory=lambda: _env("AROS_ORCHESTRATOR", "inprocess"))  # inprocess | n8n
    n8n_webhook_url: str = field(default_factory=lambda: _env("N8N_WEBHOOK_URL", "http://localhost:5678/webhook/research"))
    max_parallel_stages: int = field(default_factory=lambda: _int("AROS_MAX_PARALLEL", 6))
    sources: list[str] = field(default_factory=lambda: _list("AROS_SOURCES", ALL_SOURCES))
    source_limit: int = field(default_factory=lambda: _int("AROS_SOURCE_LIMIT", 25))
    http_timeout_s: int = field(default_factory=lambda: _int("AROS_HTTP_TIMEOUT", 20))
    github_token: str | None = field(default_factory=lambda: _env("GITHUB_TOKEN"))

    # --- Optional stores ---
    # Hosted Qdrant (Qdrant Cloud): set QDRANT_URL (+ QDRANT_API_KEY); otherwise host/port.
    qdrant_url: str | None = field(default_factory=lambda: _env("QDRANT_URL"))
    qdrant_api_key: str | None = field(default_factory=lambda: _env("QDRANT_API_KEY"))
    qdrant_host: str = field(default_factory=lambda: _env("QDRANT_HOST", "localhost"))
    qdrant_port: int = field(default_factory=lambda: _int("QDRANT_PORT", 6333))
    qdrant_collection: str = field(default_factory=lambda: _env("QDRANT_COLLECTION", "research_chunks"))

    # --- Quality standards (see docs/quality_standards.md) ---
    min_evidence_items: int = field(default_factory=lambda: _int("AROS_MIN_EVIDENCE", 8))
    min_relevance_ratio: float = field(default_factory=lambda: _float("AROS_MIN_RELEVANCE", 0.5))
    min_section_chars: int = field(default_factory=lambda: _int("AROS_MIN_SECTION_CHARS", 150))
    min_grounding_refs: int = field(default_factory=lambda: _int("AROS_MIN_GROUNDING", 3))
    llm_repair_attempts: int = field(default_factory=lambda: _int("AROS_LLM_REPAIR_ATTEMPTS", 1))
    # Claim support (app/pipeline/claims.py): fusion/report claims must be backed by the evidence.
    claim_check: bool = field(default_factory=lambda: (_env("AROS_CLAIM_CHECK", "true") or "true").lower() == "true")
    claim_support_threshold: float | None = field(
        default_factory=lambda: float(_env("AROS_CLAIM_SUPPORT_THRESHOLD")) if _env("AROS_CLAIM_SUPPORT_THRESHOLD") else None)
    min_claim_support: float = field(default_factory=lambda: _float("AROS_MIN_CLAIM_SUPPORT", 0.7))


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()


def reset_settings() -> None:
    """Re-read the environment (used by tests)."""
    get_settings.cache_clear()
