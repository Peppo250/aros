"""Provider registry: turns a model spec (plus optional per-role credentials) into a provider.

Spec format::

    <provider>:<model>                     ollama:qwen3:8b
    <provider>:<model>@<base_url>          openai:local-model@http://localhost:1234/v1

Only the first ':' separates provider from model, so model names with colons/tags
work unchanged, e.g. ``ollama:hf.co/bartowski/allura-org_remnant-qwen3-8b-GGUF:Q4_K_M``.

Built-in providers (all plain HTTP, no vendor SDK):
  ollama, openai (any OpenAI-compatible API), anthropic, and the OpenAI-compatible
  aliases openrouter, groq, together, voyage (embeddings), lmstudio, vllm.

Each role (text model, fast model, fallback, embeddings) can point at its own service
with its own key; see ``app.core.config.role_config``.

Plug in your own provider without touching AROS code::

    # mypkg/aros_plugin.py
    from app.llm.registry import register_provider
    register_provider("myllm", lambda model, base_url=None, api_key=None: MyProvider(model, api_key))

    # .env
    AROS_PROVIDER_PLUGINS=mypkg.aros_plugin
    AROS_LLM=myllm:some-model
"""
from __future__ import annotations

import importlib
import os
import re
import threading
from typing import Callable

from app.core.config import get_settings, role_config
from app.llm.base import LLMError
from app.llm.providers import AnthropicProvider, OllamaProvider, OpenAICompatibleProvider

Factory = Callable[..., object]


def _compat(default_url: str, key_env: tuple[str, ...] = (), keyless: bool = False) -> Factory:
    """Factory for an OpenAI-compatible service with its own default URL and key variable."""
    def make(model, base_url=None, api_key=None):
        key = api_key
        if key is None:
            key = "" if keyless else next((os.getenv(k) for k in key_env if os.getenv(k)), None)
        return OpenAICompatibleProvider(model, base_url or default_url, api_key=key)
    return make


_FACTORIES: dict[str, Factory] = {
    "ollama": lambda model, base_url=None, api_key=None: OllamaProvider(model, base_url, api_key),
    "openai": lambda model, base_url=None, api_key=None: OpenAICompatibleProvider(model, base_url, api_key),
    "anthropic": lambda model, base_url=None, api_key=None: AnthropicProvider(model, base_url, api_key),
    # Hosted OpenAI-compatible services, each with its own key variable.
    "openrouter": _compat("https://openrouter.ai/api/v1", ("OPENROUTER_API_KEY", "OPENAI_API_KEY")),
    "groq": _compat("https://api.groq.com/openai/v1", ("GROQ_API_KEY",)),
    "together": _compat("https://api.together.xyz/v1", ("TOGETHER_API_KEY",)),
    "voyage": _compat("https://api.voyageai.com/v1", ("VOYAGE_API_KEY",)),
    # Local OpenAI-compatible servers (no key).
    "lmstudio": _compat("http://localhost:1234/v1", keyless=True),
    "vllm": _compat("http://localhost:8000/v1", keyless=True),
}
_CACHE: dict[tuple, object] = {}
_LOCK = threading.Lock()
_plugins_loaded = False


def register_provider(name: str, factory: Factory) -> None:
    """Register (or override) a provider: ``factory(model, base_url=None, api_key=None)``."""
    with _LOCK:
        _FACTORIES[name.lower()] = factory
        for key in [k for k in _CACHE if k[0].split(":", 1)[0].lower() == name.lower()]:
            _CACHE.pop(key, None)


def available_providers() -> list[str]:
    _load_plugins()
    return sorted(_FACTORIES)


def parse_spec(spec: str) -> tuple[str, str | None, str]:
    """Return (provider, base_url_or_None, model).

    ``openai:my-model@http://localhost:1234/v1`` -> ("openai", "http://localhost:1234/v1", "my-model")
    """
    if not spec or ":" not in spec:
        raise LLMError(f"Invalid model spec {spec!r}; expected '<provider>:<model>[@<base_url>]'")
    base_url = None
    m = re.search(r"@(https?://\S+)$", spec)
    if m:
        base_url = m.group(1)
        spec = spec[: m.start()]
    provider, model = spec.split(":", 1)
    if not provider or not model:
        raise LLMError(f"Invalid model spec {spec!r}; provider and model are required")
    return provider.strip().lower(), base_url, model.strip()


def _load_plugins() -> None:
    global _plugins_loaded
    if _plugins_loaded:
        return
    _plugins_loaded = True
    for module in get_settings().provider_plugins:
        importlib.import_module(module)


def get_provider(spec: str, api_key: str | None = None, base_url: str | None = None):
    """Provider for ``spec``. ``base_url`` overrides an inline ``@url``; both override defaults."""
    _load_plugins()
    cache_key = (spec, api_key, base_url)
    with _LOCK:
        if cache_key in _CACHE:
            return _CACHE[cache_key]
    provider, inline_url, model = parse_spec(spec)
    factory = _FACTORIES.get(provider)
    if factory is None:
        raise LLMError(f"Unknown LLM provider {provider!r}. Available: {', '.join(sorted(_FACTORIES))}")
    url = base_url or inline_url
    try:
        instance = factory(model, base_url=url, api_key=api_key)
    except TypeError:  # plugin factories written as factory(model, base_url=None)
        if api_key:
            raise LLMError(f"provider {provider!r} does not accept an api_key") from None
        instance = factory(model, base_url=url)
    with _LOCK:
        _CACHE[cache_key] = instance
    return instance


def provider_for_role(role: str):
    """Provider configured for a role: llm | fast | fallback | embeddings (None if unset)."""
    rc = role_config(role)
    if not rc.spec:
        return None
    return get_provider(rc.spec, api_key=rc.api_key, base_url=rc.base_url)


def clear_cache() -> None:
    global _plugins_loaded
    with _LOCK:
        _CACHE.clear()
    _plugins_loaded = False
