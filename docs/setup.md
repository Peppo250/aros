# Setup & Environment Configuration

This document provides in-depth guidelines for setting up the local environment, system tools, databases, and LLM models.

---

## 🛠️ Prerequisites

* **OS**: Linux, macOS, or Windows (10/11)
* **Python**: `3.12.x`
* **Node.js**: `v18` or higher (tested on React 19)
* **Docker**: Docker Desktop or Docker engine with Compose support

---

## 🤖 Models & Providers (plug and play)

AROS does not depend on any model, vendor or SDK. Every model call is plain HTTP through
`app/llm/`, and each **role** is configured independently, so you can mix local and hosted
services freely:

| Role | Used for | Variables |
|---|---|---|
| Text model | all report synthesis | `AROS_LLM`, `AROS_LLM_API_KEY`, `AROS_LLM_BASE_URL` |
| Fast model | query expansion, patent relevance (defaults to the text model) | `AROS_LLM_FAST`, `AROS_LLM_FAST_API_KEY`, `AROS_LLM_FAST_BASE_URL` |
| Fallback | tried automatically if the text/fast model errors | `AROS_LLM_FALLBACK`, `AROS_LLM_FALLBACK_API_KEY`, `AROS_LLM_FALLBACK_BASE_URL` |
| Embeddings | vector search | `AROS_EMBEDDINGS`, `AROS_EMBEDDINGS_API_KEY`, `AROS_EMBEDDINGS_BASE_URL` |

A model is written `<provider>:<model>[@<base_url>]`:

| You run... | Spec | Key |
|---|---|---|
| Ollama, local or remote (any pulled or GGUF model) | `ollama:qwen3:8b`, `ollama:hf.co/bartowski/allura-org_remnant-qwen3-8b-GGUF:Q4_K_M` | none (`OLLAMA_HOST` for a remote box) |
| Anthropic (Claude) | `anthropic:claude-sonnet-5-5` | `ANTHROPIC_API_KEY` |
| OpenAI | `openai:gpt-4.1`, `openai:text-embedding-3-small` | `OPENAI_API_KEY` |
| OpenRouter / Groq / Together | `openrouter:<model>`, `groq:<model>`, `together:<model>` | `OPENROUTER_API_KEY` / `GROQ_API_KEY` / `TOGETHER_API_KEY` |
| Voyage AI (embeddings) | `voyage:voyage-3.5` | `VOYAGE_API_KEY` |
| LM Studio / vLLM / llama.cpp / any OpenAI-compatible server | `lmstudio:<model>`, `vllm:<model>`, or `openai:<model>` + `AROS_LLM_BASE_URL=http://host:port/v1` | optional |

A role's own key (`AROS_<ROLE>_API_KEY`) takes precedence over the provider-wide key, so two
roles can use the same provider type with different accounts or endpoints.

Example: Claude for writing, a local model for small jobs, hosted embeddings:

```ini
AROS_LLM=anthropic:claude-sonnet-5-5
ANTHROPIC_API_KEY=sk-ant-...
AROS_LLM_FAST=ollama:qwen3:4b
AROS_EMBEDDINGS=openai:text-embedding-3-small
AROS_EMBEDDINGS_API_KEY=sk-...
```

Notes:
* Claude: no sampling parameters are sent (current models reject them); `AROS_LLM_EFFORT`
  (default `medium`) trades speed against depth. Server-side refusal fallbacks are on for
  models that support them (`AROS_ANTHROPIC_FALLBACKS=auto|on|off`).
* Anthropic has no embeddings API, so pair Claude with Ollama, OpenAI or Voyage embeddings.
  The vector index adapts to whatever embedding size the model returns.
* Hosted APIs run up to 4 requests at once per service (`AROS_LLM_CONCURRENCY`), so independent
  work such as section repairs and patent-relevance batches runs in parallel. A local
  Ollama runs one request at a time to protect GPU memory.
* `GET /health` lists each role's service (never its key). `GET /health?probe=true` sends
  one tiny request to each model and the embedding service to verify keys and endpoints.

**Your own provider**: write a module that registers it, then point AROS at it:

```python
# mypkg/aros_plugin.py
from app.llm.base import ChatResult
from app.llm.registry import register_provider

class MyProvider:
    name, default_concurrency = "mine", 2
    def __init__(self, model, api_key=None): self.model, self.api_key = model, api_key
    def chat(self, messages, *, json_mode=False, temperature=0.2, max_tokens=4096) -> ChatResult: ...
    def embed(self, texts): ...   # optional

register_provider("mine", lambda model, base_url=None, api_key=None: MyProvider(model, api_key))
```

```ini
AROS_PROVIDER_PLUGINS=mypkg.aros_plugin
AROS_LLM=mine:some-model
```

Data sources are pluggable the same way (`app.sources.registry.register_source`) and
can be switched on and off with `AROS_SOURCES=papers,github,patents,datasets,trends,citations`.

### Hosted data services

Every store can be local (docker-compose) or a managed service:

| Service | Local | Hosted |
|---|---|---|
| PostgreSQL (required) | `DATABASE_URL=postgresql://aros:aros123@localhost:5432/aros` | any managed Postgres: `DATABASE_URL=postgresql://user:pass@host/db?sslmode=require` |
| Qdrant (optional) | `QDRANT_HOST` / `QDRANT_PORT` | Qdrant Cloud: `QDRANT_URL=https://<cluster>.cloud.qdrant.io` + `QDRANT_API_KEY` |
| Neo4j (optional) | `NEO4J_URI=bolt://localhost:7687` | Neo4j Aura: `NEO4J_URI=neo4j+s://<id>.databases.neo4j.io` + `NEO4J_USERNAME` / `NEO4J_PASSWORD` |

If you use only hosted services, run just the API (set them in the repo-root `.env`, which docker compose reads): `docker compose --profile app up -d --build --no-deps backend`
(or `uvicorn`) with no local databases at all.

### Local model tips (Ollama)

* Check `ollama ps`. If the PROCESSOR column shows a CPU/GPU split, the model is
  partly on CPU and generation will be several times slower. Options: a smaller
  quant, `AROS_LLM_NUM_CTX=6144`, or start Ollama with `OLLAMA_FLASH_ATTENTION=1
  OLLAMA_KV_CACHE_TYPE=q8_0` to halve context memory.
* `AROS_LLM_NUM_CTX` (default 8192) matters: Ollama's own default context window
  silently truncates AROS's evidence prompts.

---

## ⚙️ Environment Variables

Copy `src/backend/.env.example` to `src/backend/.env`. Only `DATABASE_URL` is required; the example documents every option. Minimal setup:

```ini
# Database Connection
DATABASE_URL=postgresql://aros:aros123@localhost:5432/aros

# Vector DB Settings
QDRANT_HOST=localhost
QDRANT_PORT=6333

# Graph DB Settings
NEO4J_URI=bolt://localhost:7687
NEO4J_USERNAME=neo4j
NEO4J_PASSWORD=password

# APIs and Keys (Optional but recommended for full coverage)
PATENTSVIEW_API_KEY=
LENS_API_KEY=
USPTO_API_KEY=

# Ollama Endpoint (If not running on default localhost:11434)
OLLAMA_HOST=http://localhost:11434
```

---

## 🐳 Docker Services Setup

The root `docker-compose.yml` starts the data services. Qdrant and Neo4j are optional: if either is unreachable, its stage is skipped and the run continues. n8n and Redis only start with `--profile n8n`. If a port is already in use, set `AROS_POSTGRES_PORT`, `AROS_QDRANT_PORT` or `AROS_NEO4J_BOLT_PORT` in the repo-root `.env`.

1. **aros-postgres**: Exposes port `5432` for structured SQL facts.
2. **aros-qdrant**: Exposes port `6333` for vector search and indexing.
3. **aros-neo4j**: Exposes port `7474` (browser admin) and `7687` (bolt connection).
4. **aros-redis**: Exposes port `6379`.
5. **aros-n8n**: Exposes port `5678` for workflow automation.

To run these services in the background:
```bash
docker-compose up -d
```
To view logs:
```bash
docker-compose logs -f
```
