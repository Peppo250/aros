"""Built-in providers. All use plain HTTP (httpx): no vendor SDK is needed to deploy AROS.

- ``ollama``     native Ollama API (/api/chat, /api/embed); local or remote host
- ``openai``     any OpenAI-compatible server: OpenAI, OpenRouter, Groq, Together,
                 vLLM, LM Studio, llama.cpp server, Azure-style proxies, Voyage (embeddings)
- ``anthropic``  Anthropic Messages API (Claude)

Every provider takes an explicit ``base_url`` and ``api_key``, so each role (text model,
fast model, embeddings) can point at its own service; see ``app.llm.registry``.
"""
from __future__ import annotations

import time

import httpx

from app.core.config import get_settings
from app.llm.base import ChatResult, LLMError

RETRY_STATUS = {408, 409, 429, 500, 502, 503, 504, 529}


def _post(url: str, payload: dict, headers: dict | None, timeout: int, retries: int = 3) -> dict:
    """POST JSON with retries on rate limits, overload and transient server/network errors."""
    last = ""
    for attempt in range(retries + 1):
        try:
            resp = httpx.post(url, json=payload, headers=headers or {}, timeout=timeout)
        except httpx.HTTPError as e:
            last = f"{url}: {type(e).__name__}: {e}"
            if attempt < retries and not isinstance(e, httpx.ReadTimeout):
                time.sleep(2 ** attempt)
                continue
            raise LLMError(last) from e
        if resp.status_code in RETRY_STATUS and attempt < retries:
            try:
                wait = float(resp.headers.get("retry-after") or 0)
            except ValueError:
                wait = 0
            time.sleep(min(wait or 2 ** attempt * 1.5, 60))
            last = f"{url}: HTTP {resp.status_code}"
            continue
        if resp.status_code >= 400:
            raise LLMError(f"{url}: HTTP {resp.status_code}: {resp.text[:500]}")
        try:
            return resp.json()
        except ValueError as e:
            raise LLMError(f"{url}: non-JSON response: {resp.text[:200]}") from e
    raise LLMError(last or f"{url}: request failed")


class OllamaProvider:
    name = "ollama"
    default_concurrency = 1  # one local GPU: serialize to avoid thrashing VRAM

    def __init__(self, model: str, base_url: str | None = None, api_key: str | None = None):
        s = get_settings()
        self.model = model
        self.base_url = (base_url or s.ollama_host).rstrip("/")
        # Hosted/proxied Ollama endpoints are often behind a bearer token.
        self.headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}

    def chat(self, messages, *, json_mode=False, temperature=0.2, max_tokens=4096) -> ChatResult:
        s = get_settings()
        payload = {
            "model": self.model,
            "messages": messages,
            "stream": False,
            "options": {
                "temperature": temperature,
                "num_ctx": s.llm_num_ctx,
                "num_predict": max_tokens,
            },
        }
        if json_mode:
            payload["format"] = "json"  # grammar-constrained: works for any GGUF model
        if not s.llm_think:
            payload["think"] = False
        start = time.perf_counter()
        try:
            data = _post(f"{self.base_url}/api/chat", payload, self.headers, s.llm_timeout_s)
        except LLMError as e:
            # Models without a thinking template reject the "think" flag; retry without it.
            if "think" in str(e).lower() and "think" in payload:
                payload.pop("think")
                data = _post(f"{self.base_url}/api/chat", payload, self.headers, s.llm_timeout_s)
            else:
                raise
        msg = data.get("message") or {}
        return ChatResult(
            text=msg.get("content") or "",
            model=self.model,
            provider=self.name,
            latency_ms=int((time.perf_counter() - start) * 1000),
            usage={
                "prompt_tokens": data.get("prompt_eval_count"),
                "completion_tokens": data.get("eval_count"),
            },
        )

    def embed(self, texts: list[str]) -> list[list[float]]:
        s = get_settings()
        data = _post(f"{self.base_url}/api/embed", {"model": self.model, "input": texts}, self.headers,
                     s.llm_timeout_s)
        vectors = data.get("embeddings")
        if not vectors or len(vectors) != len(texts):
            raise LLMError(f"ollama embed returned {len(vectors or [])} vectors for {len(texts)} inputs")
        return vectors


class OpenAICompatibleProvider:
    name = "openai"
    default_concurrency = 4

    def __init__(self, model: str, base_url: str | None = None, api_key: str | None = None):
        s = get_settings()
        self.model = model
        self.base_url = (base_url or s.openai_base_url).rstrip("/")
        self.api_key = api_key if api_key is not None else s.openai_api_key
        self._json_mode_supported = True
        self._omit_temperature = False
        self._max_tokens_key = "max_tokens"

    def _headers(self) -> dict:
        return {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}

    def _payload(self, messages, json_mode, temperature, max_tokens) -> dict:
        payload = {"model": self.model, "messages": messages, self._max_tokens_key: max_tokens}
        if not self._omit_temperature and temperature is not None:
            payload["temperature"] = temperature
        if json_mode and self._json_mode_supported:
            payload["response_format"] = {"type": "json_object"}
        return payload

    def _adapt(self, error: str) -> bool:
        """Learn from a 400 which optional parameter this server rejects. True if adapted."""
        e = error.lower()
        if "http 400" not in e and "http 422" not in e:
            return False
        if "temperature" in e and not self._omit_temperature:
            self._omit_temperature = True  # reasoning models accept only the default
            return True
        if "max_completion_tokens" in e and self._max_tokens_key == "max_tokens":
            self._max_tokens_key = "max_completion_tokens"
            return True
        if self._json_mode_supported and ("response_format" in e or "json" in e):
            self._json_mode_supported = False  # the client still parses/repairs JSON
            return True
        return False

    def chat(self, messages, *, json_mode=False, temperature=0.2, max_tokens=4096) -> ChatResult:
        s = get_settings()
        start = time.perf_counter()
        for _ in range(4):  # each retry drops one optional parameter the server rejected
            try:
                data = _post(f"{self.base_url}/chat/completions",
                             self._payload(messages, json_mode, temperature, max_tokens),
                             self._headers(), s.llm_timeout_s)
                break
            except LLMError as e:
                if not self._adapt(str(e)):
                    raise
        else:
            raise LLMError(f"{self.base_url}: request rejected after adapting parameters")
        try:
            text = data["choices"][0]["message"]["content"] or ""
        except (KeyError, IndexError, TypeError) as e:
            raise LLMError(f"unexpected chat response shape: {str(data)[:300]}") from e
        return ChatResult(
            text=text,
            model=data.get("model") or self.model,
            provider=self.name,
            latency_ms=int((time.perf_counter() - start) * 1000),
            usage=data.get("usage") or {},
        )

    def embed(self, texts: list[str]) -> list[list[float]]:
        s = get_settings()
        data = _post(f"{self.base_url}/embeddings", {"model": self.model, "input": texts}, self._headers(),
                     s.llm_timeout_s)
        items = sorted(data.get("data") or [], key=lambda d: d.get("index", 0))
        if len(items) != len(texts):
            raise LLMError(f"embeddings returned {len(items)} vectors for {len(texts)} inputs")
        return [d["embedding"] for d in items]


class AnthropicProvider:
    """Claude via the Messages API over plain HTTP.

    Current Claude models reject sampling parameters (temperature/top_p), so none are
    sent; ``AROS_LLM_EFFORT`` (output_config.effort) is the speed/quality control.
    Adaptive thinking counts against max_tokens, so the visible-output budget gets headroom.
    """

    name = "anthropic"
    default_concurrency = 4
    API_VERSION = "2023-06-01"
    # Models that accept server-side refusal fallbacks with "fallbacks": "default".
    FALLBACK_MODELS = {"claude-fable-5-2", "claude-fable-5-1", "claude-opus-5-5", "claude-opus-5", "claude-sonnet-5-5"}
    FALLBACK_BETA = "server-side-fallback-2026-07-01"

    def __init__(self, model: str, base_url: str | None = None, api_key: str | None = None):
        s = get_settings()
        self.model = model
        self.base_url = (base_url or s.anthropic_base_url).rstrip("/")
        self.api_key = api_key or s.anthropic_api_key
        if not self.api_key:
            raise LLMError("no Anthropic API key: set ANTHROPIC_API_KEY (or AROS_LLM_API_KEY for this role)")

    def _use_fallbacks(self) -> bool:
        mode = get_settings().anthropic_fallbacks
        if mode == "off":
            return False
        return mode == "on" or self.model in self.FALLBACK_MODELS

    def chat(self, messages, *, json_mode=False, temperature=None, max_tokens=4096) -> ChatResult:
        s = get_settings()
        system = "\n\n".join(m["content"] for m in messages if m["role"] == "system")
        convo = [{"role": m["role"], "content": m["content"]} for m in messages if m["role"] != "system"]
        if json_mode:
            system += "\n\nRespond with a single JSON object and nothing else: no prose, no code fences."
        payload = {
            "model": self.model,
            "max_tokens": max(8000, min(16000, max_tokens * 4)),
            "messages": convo,
        }
        if system.strip():
            payload["system"] = system.strip()
        if s.llm_effort:
            payload["output_config"] = {"effort": s.llm_effort}
        headers = {"x-api-key": self.api_key, "anthropic-version": self.API_VERSION,
                   "content-type": "application/json"}
        if self._use_fallbacks():
            # On a safety decline the API re-runs the request on a fallback model it picks.
            headers["anthropic-beta"] = self.FALLBACK_BETA
            payload["fallbacks"] = "default"
        start = time.perf_counter()
        data = _post(f"{self.base_url}/v1/messages", payload, headers, s.llm_timeout_s)
        if data.get("stop_reason") == "refusal":
            category = (data.get("stop_details") or {}).get("category")
            raise LLMError(f"anthropic refusal (category={category})")
        text = "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
        usage = data.get("usage") or {}
        return ChatResult(
            text=text,
            model=data.get("model") or self.model,
            provider=self.name,
            latency_ms=int((time.perf_counter() - start) * 1000),
            usage={"prompt_tokens": usage.get("input_tokens"), "completion_tokens": usage.get("output_tokens"),
                   "stop_reason": data.get("stop_reason"), "request_id": data.get("id")},
        )
