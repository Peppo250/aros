# AROS: Autonomous Research Orchestrator System

[![Tests](https://github.com/Peppo250/aros/actions/workflows/python-tests.yml/badge.svg)](https://github.com/Peppo250/aros/actions/workflows/python-tests.yml)
[![Release](https://img.shields.io/github/v/release/Peppo250/aros)](https://github.com/Peppo250/aros/releases)
[![Python 3.12](https://img.shields.io/badge/Python-3.12-blue.svg)](https://www.python.org/)
[![React 19](https://img.shields.io/badge/React-19-blue.svg)](https://react.dev/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

AROS researches a topic for you. It collects papers, the field's canonical works, code, patents,
datasets and trends, **reads the key papers in full**, and records what works, what does not and what
is still open, each with a quote checked against the paper. From those findings it proposes
**research directions** and asks you the questions that decide between them.

Every claim is traceable: findings carry verified quotes, directions cite the limitations they
address, and the analysis is checked sentence by sentence against the evidence before it is stored.
AROS runs with any local or hosted model, or lets your assistant (Claude, ChatGPT) write the dossier
through its MCP tools, held to the same checks.

![Research directions with the questions that decide between them](docs/images/directions.png)

---

## What you get from a run

For a topic such as *graph neural networks*, in about 10 minutes:

* **Sources read**: 12 key papers (canonical works plus the most relevant recent ones), read in
  full where an open copy exists. For each: what works, limitations and open questions, with the
  authors' own words, e.g. *[S1-L2] GCN "does not naturally support edge features and is limited to
  undirected graphs"*.
* **Research directions**: 4-8 directions, each addressing verified limitations by id, with a
  first experiment and risks, preferring problems several papers share.
* **Questions for you**: goals, data, compute, expertise and timeline questions that decide which
  direction fits.
* **The dossier**: landscape, consensus and contradictions, gaps, novelty, patent white space and
  a report, plus every collected item so any claim can be checked.

| | |
|---|---|
| ![Sources read with verified quotes](docs/images/sources-read.png) | ![Run overview: stage timeline and quality](docs/images/run-overview.png) |
| *Sources read: findings with the quotes they rest on* | *Run overview: every stage, its timing and quality* |
| ![Report with linked finding ids](docs/images/report.png) | ![Starting a run](docs/images/new-research.png) |
| *Report: finding ids link to the source* | *New research: choose who writes* |

---

## Results

Five end-to-end runs (federated learning, retrieval-augmented generation, graph neural networks,
diffusion models, Edge AI mesh networks), each written by Claude Sonnet 5.5 through the MCP tools and
scored by the evaluation harness (`eval/`). All five graded *pass*; 14 of 15 acceptance criteria met.

| What is measured | Result | Target |
|---|---|---|
| Key papers found (retrieval recall, 24 gold canonical works) | **95.8%** | ≥ 40% |
| Collected literature on topic (precision) | **94.8%** | ≥ 70% |
| Retrieval F2 (recall-weighted) | **0.96** | ≥ 0.45 |
| Key papers found on **held-out topics** (never used for tuning) | **70%** (23% without foundations) | - |
| Papers read in full (not just the abstract) | **81.7%** (49/60) | ≥ 60% |
| Finding quotes found verbatim in the paper | **100%** (253/253) | ≥ 90% |
| Research directions traced to verified limitations | **100%** (34 directions) | ≥ 90% |
| Claims supported by the evidence (calibrated semantic match) | **83.3%** | ≥ 70% |
| Numbers about the evidence base that are correct | **100%** | ≥ 90% |
| Named sources that exist in the evidence (citation precision) | **99.6%** | ≥ 90% |
| Text copied between stages | **0%** | ≤ 10% |
| Expected concepts covered | **93.3%** | ≥ 60% |
| Writing stages accepted by the quality checks | **100%** | ≥ 80% |
| p95 run time | 53.7 min ✗ | ≤ 30 min |

The run-time miss came from a bug introduced and fixed during this round (the new claim check
embedded evidence inside each request; with five runs at once it queued). A confirmation run after
the fix, on a **held-out topic** (*speculative decoding*), took **9.5 minutes** end to end, found
**6/6** of its key papers, read 12/12 papers in full and graded *pass*.

How these compare with earlier rounds:

| | Round 2 | Round 4 | **Round 5** |
|---|---|---|---|
| Recall | 62.5% | 79.2% | **95.8%** |
| Precision | 91.8% | 84.3% | **94.8%** |
| Read in full | 75% | 83% | 82% |
| Quote verification | 98.4% | 100% | 100% |
| Claim support (same metric for all rounds) | 69.5% | 80.7% | **83.3%** |

ROUGE and BLEU are also computed, against the collected evidence rather than a reference text
(ROUGE-2 precision 0.096, BLEU 0.171): they show the reports synthesise rather than copy, so they
are reported, not used as pass/fail criteria.

Full method, per-topic numbers and earlier rounds: [docs/evaluation.md](docs/evaluation.md).
Standards and how they are enforced: [docs/quality_standards.md](docs/quality_standards.md).

---

## How it works

```mermaid
graph LR
    subgraph Collect["Collect (parallel)"]
        P[papers]
        C[citations +<br/>foundations]
        G[github]
        PT[patents]
        D[datasets]
        T[trends]
    end
    Collect --> EG{evidence<br/>gate}
    EG --> E[embed]
    EG --> KG[graph]
    EG --> FS[fetch 12<br/>key papers]
    FS --> R[reading:<br/>verified findings]
    R --> F[fusion]
    E --> F
    KG --> F
    F --> GA[gap] --> DI[directions +<br/>questions] --> N[novelty] --> PO[patents] --> RP[report]
```

* **Collection** runs six sources in parallel; any one can fail without failing the run. An
  evidence gate stops runs with too little or off-topic evidence rather than writing around it.
* **Foundations**: canonical works that don't use the topic's words (REALM, DPR, RETRO for RAG)
  are found through the citation graph and ranked by topic affinity.
* **Reading** downloads each key paper (arXiv, OpenAlex, Semantic Scholar, Unpaywall, publisher
  pages), finds its results, limitations and future-work sections, and keeps only findings whose
  quotes are found in the text.
* **Writing**: each analysis stage is checked for completeness, grounding, originality and claim
  support, and sent back with the exact problems when it falls short.

Details: [architecture](docs/architecture.md) · [quality standards](docs/quality_standards.md).

---

## Quick start

Requirements: Docker, Python 3.12, Node 22, and a model (local Ollama or any API key).

```bash
git clone https://github.com/Peppo250/aros.git && cd aros
docker compose up -d                       # Postgres, Qdrant, Neo4j

cd src/backend
python -m venv .venv && .venv/Scripts/activate      # Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env                       # choose models and keys (below)
uvicorn app.main:app --port 8000

cd ../frontend && npm install && npm run dev        # http://localhost:5173
```

### Models and services (plug and play)

Each role takes `provider:model`, with its own key and URL, local or hosted. No vendor SDK is needed.

```bash
AROS_LLM=ollama:qwen3:8b                   # local
AROS_LLM=anthropic:claude-sonnet-5-5       # + ANTHROPIC_API_KEY
AROS_LLM=openai:<model>                    # + OPENAI_API_KEY
AROS_LLM=openrouter:<model>                # any OpenAI-compatible API: groq, together, vllm, lmstudio
AROS_EMBEDDINGS=ollama:nomic-embed-text    # or openai:text-embedding-3-small, voyage:voyage-3.5
```

Optional keys widen coverage: `OPENALEX_API_KEY`, `GITHUB_TOKEN`, `PATENTSVIEW_API_KEY`,
`UNPAYWALL_EMAIL`. Every setting: [docs/setup.md](docs/setup.md).

### Who writes the dossier

* **Server mode**: AROS's configured model writes every stage.
* **Client mode**: your assistant writes it through AROS's MCP tools (`research_topic`,
  `get_synthesis_task`, `submit_synthesis`, ...), so no server-side model key is needed. Same
  quality checks. Set the default with `AROS_DEFAULT_MODE`.

### Use it from Claude or ChatGPT (MCP)

```bash
pip install -r src/mcp/requirements.txt
claude mcp add aros -e AROS_API_URL=http://localhost:8000 -- python /path/to/aros/src/mcp/aros_mcp.py
python src/mcp/aros_mcp.py --transport http --port 8765   # remote (ChatGPT, claude.ai) behind HTTPS
```

Claude Desktop, ChatGPT connectors, auth and tools: [docs/mcp.md](docs/mcp.md).

---

## Deployment

**Docker Compose** (API, MCP server and databases):

```bash
cp src/backend/.env.example src/backend/.env     # models, keys, AROS_API_KEY
docker compose --profile app up -d --build
curl localhost:8000/health
```

**Prebuilt images** are published to GitHub Container Registry on every release:

```bash
docker pull ghcr.io/peppo250/aros-backend:latest
docker pull ghcr.io/peppo250/aros-mcp:latest
```

* **Auth**: set `AROS_API_KEY`; every endpoint except `/`, `/health` and the docs then requires an
  `X-API-Key` header (the frontend reads `VITE_AROS_API_KEY`). The MCP server over HTTP takes
  `AROS_MCP_TOKEN` as a bearer token.
* **Hosted services**: Qdrant Cloud (`QDRANT_URL`, `QDRANT_API_KEY`), Neo4j Aura (`NEO4J_URI`),
  managed Postgres (`DATABASE_URL`). Qdrant and Neo4j are optional; their stages are skipped if
  unreachable.
* **Capacity**: each API container runs 2 research runs at once and queues up to
  `AROS_MAX_QUEUED`; beyond that `/research/start` returns `429`. Interrupted runs can be resumed.
* **Secrets**: `.env` files and virtualenvs never enter the image (checked in CI).

### API

| Endpoint | Returns |
|---|---|
| `POST /research/start` `{"topic", "mode"}` | `run_id`; `mode` is `server` or `client` |
| `GET /research-runs/` | Recent runs with status, mode, progress and grade |
| `GET /research-runs/{id}` | Live status and every stage's status, timing and metrics |
| `GET /research-runs/{id}/readings` | Sources read, verified findings, directions, questions for you |
| `GET /research-runs/{id}/result` | The final dossier |
| `GET /research-runs/{id}/quality` | Grade, evidence gate, per-stage scores and issues |
| `GET /research-runs/{id}/evidence` | Every collected item and each stage's sections |
| `GET` / `POST /research-runs/{id}/synthesis/...` | Client mode: next writing task / submit a stage |
| `POST /research-runs/{id}/resume`, `DELETE /research-runs/{id}` | Resume failed stages / delete a run and its data |
| `GET /health?probe=true` | Configured models per role, service health, run settings |

---

## Evaluation and tests

```bash
DATABASE_URL=sqlite:// python -m pytest tests/unit -q       # unit and regression tests, no services
python eval/run_eval.py                                     # live end-to-end runs, scored
python eval/run_eval.py --score <run_id>=<topic_id> ...     # score finished runs
python eval/retrieval_holdout.py                            # retrieval on held-out topics
```

---

## Project structure

```text
src/backend/app/
  api/          HTTP endpoints (runs, synthesis for client mode, health, ...)
  core/         settings and per-role model configuration
  llm/          provider layer: Ollama, Anthropic, OpenAI-compatible; structured generation + repair
  pipeline/     DAG runner, stages, orchestrator, quality checks, claim support
  sources/      collectors (papers, citations + foundations, github, patents, datasets, trends)
  services/     deep reading, analysis stages, evidence, embeddings, graph
src/frontend/   React 19 + Vite + Tailwind app
src/mcp/        MCP server (stdio and streamable HTTP)
eval/           evaluation harness, gold sets, thresholds, results
tests/unit/     unit and regression tests
docs/           setup, architecture, quality standards, evaluation, MCP
```

## Limitations

* Papers behind paywalls or bot checks with no open copy (common for IEEE/ACM venues) are read
  from the abstract only, and labelled as such. Fields published mostly there (Edge AI mesh
  networks: 5 of 12 read in full) get thinner dossiers.
* Keyless patent sources are often blocked; without a `PATENTSVIEW_API_KEY` patent sections say
  the evidence is missing rather than guessing.
* The claim-support threshold is calibrated for `nomic-embed-text`; other embedding models need
  their own calibration (`eval/calibrate_semantic.py`) or the check is skipped.

## License

[MIT](LICENSE)
