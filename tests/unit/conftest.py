import os
import sys
from pathlib import Path

# Unit tests never touch real services.
os.environ.setdefault("DATABASE_URL", "sqlite://")
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src" / "backend"))

import pytest  # noqa: E402

from app.core.config import reset_settings  # noqa: E402
from app.llm import registry  # noqa: E402


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for k in list(os.environ):
        if k.startswith("AROS_"):
            monkeypatch.delenv(k, raising=False)
    reset_settings()
    registry.clear_cache()
    import app.llm.client as client
    client._SEMAPHORES.clear()
    yield
    reset_settings()
    registry.clear_cache()


class ScriptedProvider:
    """A fake model that returns scripted replies, registered like any plugin."""

    name = "scripted"
    default_concurrency = 4

    def __init__(self, model, replies):
        self.model = model
        self.replies = list(replies)
        self.calls = []

    def chat(self, messages, *, json_mode=False, temperature=0.2, max_tokens=4096):
        from app.llm.base import ChatResult
        self.calls.append({"messages": messages, "json_mode": json_mode})
        text = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        return ChatResult(text=text, model=self.model, provider=self.name, latency_ms=5)

    def embed(self, texts):
        return [[float(len(t)), 1.0, 0.0] for t in texts]


@pytest.fixture
def scripted(monkeypatch):
    """Usage: provider = scripted(["reply1", "reply2"]) -> AROS_LLM points at it."""
    def make(replies, spec="scripted:test-model"):
        instance = ScriptedProvider(spec.split(":", 1)[1], replies)
        registry.register_provider("scripted", lambda model, base_url=None: instance)
        monkeypatch.setenv("AROS_LLM", spec)
        monkeypatch.setenv("AROS_EMBEDDINGS", spec)
        reset_settings()
        return instance
    return make
