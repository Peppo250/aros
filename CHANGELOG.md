# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to Semantic Versioning.

---

## [2.0.0] - 2026-12-01

AROS now reads its key sources in full, knows what works and what does not in existing work, and
steers the user toward research directions traced to those findings. Every stage is held to
measured quality standards, and it runs with any local or hosted model, or with an assistant
writing through MCP.

### Added
- **Deep reading**: the 12 most important sources (canonical works and relevant recent papers) are
  downloaded (arXiv, OpenAlex, Semantic Scholar, Unpaywall, publisher landing pages) and sectioned;
  each yields what works, limitations and open questions, every item with a quote verified against
  the paper. Readers can mark off-topic papers, which are replaced.
- **Research directions** that must address verified limitations / open questions by id, with a
  first experiment and risks, plus questions for the user that decide between them.
- **Foundations via the citation graph**: canonical works keyword search misses (REALM, DPR,
  RETRO), ranked by topic affinity. Held-out recall of key papers 23% → 70%.
- **Claim support check** on the fusion and report stages: claims must match the evidence or the
  findings they cite by meaning; numbers about the evidence base must be ones AROS supplied.
- **Parallel in-process pipeline** (DAG runner) with per-stage status, metrics, quality issues,
  resume, recovery of interrupted runs and a bounded run queue.
- **Model and service agnostic provider layer** (plain HTTP, no vendor SDK): Ollama, Anthropic,
  OpenAI and any OpenAI-compatible API, configured per role with its own key and URL; plugins.
- **Client mode + MCP server**: an assistant (Claude, ChatGPT, any MCP client) can start research
  and write the dossier through AROS's tools, held to the same checks; stdio and streamable HTTP
  with bearer auth.
- **Evaluation harness** (`eval/`): retrieval precision/recall/F2, citation precision, claim-level
  semantic support (calibrated), ROUGE/BLEU against evidence, copy rate, concept coverage,
  deep-read coverage, quote verification, direction traceability, latency; held-out retrieval set.
- **New frontend**: live stage timeline and quality report, sources read with their quoted
  findings, research directions with linked finding ids, report and evidence views, writer-mode
  choice, system status, dark mode, mobile layout.
- Release workflow publishing `aros-backend` and `aros-mcp` images to GitHub Container Registry.

### Changed
- Quality standards are enforced in code (evidence gate, section checks, grounding, originality,
  repair loop, evidence-capped confidence) and documented in `docs/quality_standards.md`.
- Keyword matching uses word stems; datasets and repositories need the topic's specific words.
- `/health` reports configured models per role, optional `?probe=true` checks, and run settings.

### Fixed
- Run deletion left project data behind; JSON `null` findings were missed by SQL `IS NULL`;
  generic highly cited papers were treated as canonical; noisy datasets and repositories.

## [1.1.0] - 2026-06-27

### Added
- **Common LLM Utilities**:
  - `src/backend/app/services/ollama_client.py`: Houses the unified `run_ollama_chat` controller, eliminating duplicate chatbot wrappers.
  - `src/backend/app/services/json_parser.py`: Centralizes the `extract_json_from_text` helper to securely parse JSON objects, lists, and metadata from raw text.
- **Modular Patent Service**:
  - `src/backend/app/services/patent_providers.py`: Segments individual scraping clients (USPTO, Lens, Google Patents, Europe PMC) and includes a local DNS format validation fallback.
  - `src/backend/app/services/patent_scoring.py`: Encapsulates relevance, novelty, priority art, and commercialization metrics.
- **Visuals & Logs**:
  - `docs/assets/`: Embedded visual screenshots illustrating the workspace, project archives, new research setup, and compiled report viewer.
  - `docs/test_results.md`: Integration logs verifying the Europe PMC fallback and Citations duplicate checks.
- **Project Configs**:
  - `.editorconfig`: Codestyle guidelines.
  - `LICENSE`: MIT License.

### Changed
- **Folder Structure Reorganization**:
  - Relocated backend source to `src/backend` and frontend React code to `src/frontend`.
  - Re-routed verification and benchmark scripts into `tests/`.
  - Moved collection scripts to `scripts/create_qdrant_collection.py`.
- **Patent Search Orchestrator**:
  - `src/backend/app/services/patent_search.py`: Refactored to act as a clean coordinator executing imports from `patent_providers.py` and `patent_scoring.py`.
- **Service Simplification**:
  - Refactored `fusion_v2.py`, `report_v1.py`, `novelty.py`, `patent_opportunity.py`, and `research_gap_v2.py` to import common clients, reducing duplicate code.
- **Orchestration Hook**:
  - Updated `orchestrator.py` to trigger n8n's production webhook (`/webhook/research`) rather than test endpoints.
- **Infrastructure Expansion**:
  - Added the Neo4j database service integration container into `docker-compose.yml`.

### Fixed
- **Frontend Dashboard Render Crash**:
  - `src/frontend/src/services/api.js`: Mapped Project schemas returned by the API to fit the UI `Run` properties (solving an `undefined` `run_id` TypeError that caused a black screen crash).
- **ORM Column Conflicts**:
  - `src/backend/app/models/paper.py`: Removed duplicate properties mapping `id` and `local_pdf_path` which were creating silent column collisions in SQLAlchemy.
- **Database Initializations**:
  - `src/backend/app/database/init_db.py`: Cleared obsolete model tables registration.

### Removed
- **Unused Schemas**:
  - Deleted obsolete model definitions `Repository`, `Report`, and `ResearchOpportunity` from `src/backend/app/models/`.
