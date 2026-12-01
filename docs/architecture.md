# Architecture

How a research run flows through AROS, and where each piece lives in the code.

---

## Pipeline

A run is a dependency graph of stages executed in-process by `PipelineRunner`
(`src/backend/app/pipeline/runner.py`, built in `pipeline/stages.py`). Independent stages run in
parallel on a thread pool; every stage's status, attempts, duration, output metrics and quality
issues are stored in `research_run_stages`, so a run can be watched live and resumed.

```mermaid
graph LR
    subgraph Collect["Collect (parallel)"]
        P[papers<br/>arXiv + OpenAlex]
        C[citations<br/>most-cited + foundations]
        G[github]
        PT[patents]
        D[datasets<br/>Hugging Face]
        T[trends]
    end
    Collect --> EG{evidence gate}
    EG --> E[embed<br/>Qdrant]
    EG --> KG[graph<br/>Neo4j]
    EG --> FS[fetch sources<br/>12 key papers in full]
    FS --> R[reading<br/>works / limitations / open questions<br/>verified quotes]
    E --> F
    KG --> F
    R --> F[fusion]
    F --> GA[gap]
    GA --> DI[directions<br/>+ questions for you]
    DI --> N[novelty]
    N --> PO[patent opportunity]
    PO --> RP[report]
```

| Stage group | What happens | Code |
|---|---|---|
| Collect | Six independent collectors, each optional; a failing source never fails the run | `app/sources/collectors.py`, `app/sources/registry.py` |
| Evidence gate | Stops the run if too little or too off-topic evidence arrived | `app/pipeline/quality.py` (`check_evidence`) |
| Embed / graph | Vector index (Qdrant) and knowledge graph (Neo4j); both optional | `app/services/qdrant_embedder.py`, `graph_builder.py` |
| Fetch sources | Picks the field's canonical works and the most relevant recent papers, downloads and sections them | `app/services/deep_read.py` |
| Reading | Per paper: what works, limitations, open questions, each with a quote verified against the text; off-topic papers are replaced | `deep_read.py` (`apply_findings`, `replace_off_topic`) |
| Fusion → report | Structured analysis stages, each checked (completeness, grounding, originality, claim support) and repaired | `app/services/analysis_common.py`, `app/pipeline/claims.py`, `app/services/evidence.py` |
| Directions | Research directions that must address verified limitations / open questions, plus questions for the user | `deep_read.py` (`validate_directions`) |

## Who writes

* **Server mode**: AROS's own configured text model writes every stage (`app/llm/`: Ollama,
  Anthropic, OpenAI and any OpenAI-compatible API over plain HTTP, per role).
* **Client mode**: collection runs as usual, then the run waits in `awaiting_synthesis` and the
  caller (an assistant through the MCP server in `src/mcp/`, or any HTTP client) writes each stage
  through `/research-runs/{id}/synthesis/next` and `/synthesis/{stage}`. Submissions are held to
  exactly the same quality checks.

## Data

| Store | Holds | Required |
|---|---|---|
| PostgreSQL | Projects, runs and stages, collected items, readings and findings, every stage report | yes |
| Qdrant | Embedded evidence chunks for semantic search / Q&A | no (stage skipped if unreachable) |
| Neo4j | Papers, repositories, patents, datasets and trends linked by shared concepts | no (stage skipped if unreachable) |

## Providers and services

Every model role (`llm`, `fast`, `fallback`, `embeddings`) is a `provider:model[@base_url]` spec with
its own key, local or hosted (`app/core/config.py`, `app/llm/registry.py`). Data services can be
local containers or hosted (Qdrant Cloud, Neo4j Aura, managed Postgres). See [setup](setup.md).

The older n8n-based orchestration is still available (`AROS_ORCHESTRATOR=n8n`, see
[n8n workflows](n8n_workflows.md)); the in-process runner is the default.
