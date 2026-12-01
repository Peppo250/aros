"""Provider wire formats and per-role service configuration (HTTP mocked; no network, no SDKs)."""
import pytest

from app.core.config import reset_settings, role_config
from app.llm import providers, registry
from app.llm.base import LLMError


class FakePost:
    """Stands in for providers._post: records requests, returns scripted responses or raises."""

    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls = []

    def __call__(self, url, payload, headers, timeout, retries=3):
        self.calls.append({"url": url, "payload": payload, "headers": headers or {}})
        r = self.responses.pop(0) if len(self.responses) > 1 else self.responses[0]
        if isinstance(r, Exception):
            raise r
        return r


CLAUDE_OK = {"id": "msg_1", "model": "claude-sonnet-5-5", "stop_reason": "end_turn",
             "content": [{"type": "thinking", "thinking": ""}, {"type": "text", "text": '{"a": 1}'}],
             "usage": {"input_tokens": 10, "output_tokens": 5}}


def _set(monkeypatch, **env):
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    reset_settings()
    registry.clear_cache()


# ---------------------------------------------------------------- Anthropic (plain HTTP)

def test_anthropic_request_shape(monkeypatch):
    _set(monkeypatch, ANTHROPIC_API_KEY="k-main", AROS_LLM_EFFORT="medium")
    fake = FakePost(CLAUDE_OK)
    monkeypatch.setattr(providers, "_post", fake)
    p = registry.get_provider("anthropic:claude-sonnet-5-5")
    r = p.chat([{"role": "system", "content": "sys"}, {"role": "user", "content": "hi"}],
               json_mode=True, temperature=0.7, max_tokens=1000)
    call = fake.calls[0]
    assert call["url"] == "https://api.anthropic.com/v1/messages"
    body, headers = call["payload"], call["headers"]
    assert "temperature" not in body                      # current Claude models reject sampling params
    assert body["output_config"] == {"effort": "medium"}
    assert body["max_tokens"] >= 8000                     # headroom for adaptive thinking
    assert body["system"].startswith("sys") and "JSON" in body["system"]
    assert [m["role"] for m in body["messages"]] == ["user"]
    assert headers["x-api-key"] == "k-main" and headers["anthropic-version"]
    assert headers["anthropic-beta"] == "server-side-fallback-2026-07-01" and body["fallbacks"] == "default"
    assert r.text == '{"a": 1}'                           # thinking blocks ignored
    assert r.usage["prompt_tokens"] == 10


def test_anthropic_fallbacks_only_where_supported(monkeypatch):
    _set(monkeypatch, ANTHROPIC_API_KEY="k")
    fake = FakePost(CLAUDE_OK)
    monkeypatch.setattr(providers, "_post", fake)
    registry.get_provider("anthropic:claude-haiku-5-5").chat([{"role": "user", "content": "x"}])
    assert "fallbacks" not in fake.calls[0]["payload"]
    _set(monkeypatch, AROS_ANTHROPIC_FALLBACKS="off")
    registry.get_provider("anthropic:claude-sonnet-5-5").chat([{"role": "user", "content": "x"}])
    assert "fallbacks" not in fake.calls[1]["payload"]


def test_anthropic_refusal_raises_so_fallback_role_can_run(monkeypatch):
    _set(monkeypatch, ANTHROPIC_API_KEY="k")
    monkeypatch.setattr(providers, "_post", FakePost({**CLAUDE_OK, "stop_reason": "refusal",
                                                      "stop_details": {"category": "cyber"}}))
    with pytest.raises(LLMError, match="refusal"):
        registry.get_provider("anthropic:claude-sonnet-5-5").chat([{"role": "user", "content": "x"}])


def test_anthropic_missing_key_is_clear(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    reset_settings()
    with pytest.raises(LLMError, match="ANTHROPIC_API_KEY"):
        registry.get_provider("anthropic:claude-sonnet-5-5")


# ---------------------------------------------------------------- OpenAI-compatible adaptation

def test_openai_drops_rejected_params_and_remembers(monkeypatch):
    ok = {"choices": [{"message": {"content": "{}"}}], "model": "m"}
    fake = FakePost(LLMError("x: HTTP 400: Unsupported parameter 'temperature'"),
                    LLMError("x: HTTP 400: use 'max_completion_tokens' instead"), ok)
    monkeypatch.setattr(providers, "_post", fake)
    p = providers.OpenAICompatibleProvider("m", "https://api.example/v1", api_key="k")
    p.chat([{"role": "user", "content": "x"}], json_mode=True)
    final = fake.calls[-1]["payload"]
    assert "temperature" not in final and "max_completion_tokens" in final and "max_tokens" not in final
    p.chat([{"role": "user", "content": "y"}])
    assert len(fake.calls) == 4  # learned: no extra round-trips


def test_post_retries_rate_limits(monkeypatch):
    import httpx

    class Resp:
        def __init__(self, code, body=None):
            self.status_code, self._body, self.headers, self.text = code, body or {}, {"retry-after": "0"}, ""

        def json(self):
            return self._body

    seq = [Resp(429), Resp(529), Resp(200, {"ok": True})]
    monkeypatch.setattr(httpx, "post", lambda *a, **k: seq.pop(0))
    monkeypatch.setattr(providers.time, "sleep", lambda s: None)
    assert providers._post("https://x", {}, {}, 5) == {"ok": True}


# ---------------------------------------------------------------- per-role services

def test_each_role_gets_its_own_service_and_key(monkeypatch):
    _set(monkeypatch,
         AROS_LLM="anthropic:claude-sonnet-5-5", AROS_LLM_API_KEY="k-text",
         AROS_LLM_FAST="ollama:qwen3:4b", AROS_LLM_FAST_BASE_URL="http://gpu-box:11434",
         AROS_EMBEDDINGS="openai:text-embedding-3-small", AROS_EMBEDDINGS_API_KEY="k-emb",
         OPENAI_API_KEY="k-generic")
    text = registry.provider_for_role("llm")
    fast = registry.provider_for_role("fast")
    emb = registry.provider_for_role("embeddings")
    assert (text.name, text.api_key) == ("anthropic", "k-text")
    assert (fast.name, fast.base_url) == ("ollama", "http://gpu-box:11434")
    assert (emb.name, emb.api_key) == ("openai", "k-emb")   # role key beats provider-wide key


def test_fast_role_inherits_main_service_when_unset(monkeypatch):
    _set(monkeypatch, AROS_LLM="openai:gpt-x", AROS_LLM_API_KEY="k1", AROS_LLM_BASE_URL="https://proxy/v1")
    monkeypatch.delenv("AROS_LLM_FAST", raising=False)
    rc = role_config("fast")
    assert (rc.spec, rc.api_key, rc.base_url) == ("openai:gpt-x", "k1", "https://proxy/v1")


def test_hosted_aliases_use_their_own_keys(monkeypatch):
    _set(monkeypatch, GROQ_API_KEY="g", VOYAGE_API_KEY="v")
    assert registry.get_provider("groq:llama").api_key == "g"
    assert registry.get_provider("voyage:voyage-3").base_url == "https://api.voyageai.com/v1"
    assert registry.get_provider("lmstudio:any").api_key == ""


def test_anthropic_cannot_be_the_embedding_service(monkeypatch):
    from app.llm.client import embed_texts
    _set(monkeypatch, AROS_EMBEDDINGS="anthropic:claude-sonnet-5-5", ANTHROPIC_API_KEY="k")
    with pytest.raises(LLMError, match="embeddings"):
        embed_texts(["x"])


def test_health_reports_roles_without_leaking_keys(monkeypatch):
    from fastapi.testclient import TestClient
    from app.main import app
    _set(monkeypatch, AROS_LLM="anthropic:claude-sonnet-5-5", AROS_LLM_API_KEY="sk-secret-123",
         AROS_EMBEDDINGS="ollama:nomic-embed-text")
    monkeypatch.delenv("AROS_API_KEY", raising=False)
    body = TestClient(app).get("/health").json()
    assert body["models"]["llm"]["spec"] == "anthropic:claude-sonnet-5-5"
    assert body["models"]["llm"]["api_key_set"] is True
    assert "sk-secret-123" not in str(body)
