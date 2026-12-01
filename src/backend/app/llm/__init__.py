"""Model- and provider-agnostic LLM layer. See app/llm/registry.py for the spec format."""
from app.llm.base import ChatResult, LLMError  # noqa: F401
from app.llm.registry import available_providers, get_provider, register_provider  # noqa: F401
