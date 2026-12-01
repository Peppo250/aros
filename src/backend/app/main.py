from fastapi import FastAPI

from app.api.projects import router
from app.api.research_runs import router as run_router
from app.api.downloads import router as downloads_router
from app.api.extract import router as extract_router
from app.api.patents import router as patent_router
from app.api.datasets import router as dataset_router
from app.api.trends import router as trend_router
from app.api.graph import router as graph_router
from app.api.citations import router as citation_router
from fastapi.middleware.cors import CORSMiddleware
import logging
import os
from contextlib import asynccontextmanager

logging.basicConfig(level=os.getenv("AROS_LOG_LEVEL", "INFO"),
                    format="%(asctime)s %(levelname)s %(name)s: %(message)s")


@asynccontextmanager
async def lifespan(_app):
    from app.database.init_db import init_db
    init_db()  # idempotent: tables + additive migrations, no manual step needed
    from app.pipeline.orchestrator import recover_interrupted
    if n := recover_interrupted():
        logging.getLogger("aros").warning("%d interrupted run(s) marked failed; resume them via /resume", n)
    yield


app = FastAPI(
    title="AROS",
    lifespan=lifespan,
)

_PUBLIC_PATHS = {"/", "/health", "/docs", "/redoc", "/openapi.json"}


@app.middleware("http")
async def api_key_auth(request, call_next):
    """Optional shared-key auth: set AROS_API_KEY to require an X-API-Key header."""
    import hmac
    from fastapi.responses import JSONResponse

    expected = os.getenv("AROS_API_KEY")
    if expected and request.method != "OPTIONS" and request.url.path not in _PUBLIC_PATHS:
        supplied = request.headers.get("x-api-key", "")
        if not hmac.compare_digest(supplied.encode(), expected.encode()):
            return JSONResponse(status_code=401, content={"detail": "missing or invalid X-API-Key"})
    return await call_next(request)


app.add_middleware(
    CORSMiddleware,
    allow_origins=os.getenv("AROS_CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173").split(","),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(
    extract_router,
    prefix="/extract",
    tags=["Extraction"]
)

app.include_router(
    downloads_router,
    prefix="/downloads",
    tags=["Downloads"]
)
app.include_router(
    run_router,
    prefix="/research-runs",
    tags=["Research Runs"]
)

from app.api.synthesis import router as synthesis_router  # noqa: E402

app.include_router(
    synthesis_router,
    prefix="/research-runs",
    tags=["Client Synthesis"]
)

app.include_router(
    router,
    prefix="/projects",
    tags=["Projects"]
)

from app.api.research import router as research_router

app.include_router(
    research_router,
    prefix="/research",
    tags=["Research"]
)

@app.get("/")
def root():
    return {
        "status": "running"
    }


@app.get("/health")
def health(probe: bool = False):
    """Which models/services this deployment is wired to and whether each is reachable.

    ``?probe=true`` also sends one tiny request to every configured model and the embedding
    service (verifies keys/endpoints; costs a few tokens on paid APIs).
    """
    import time as _time
    from urllib.parse import urlparse

    from app.core.config import get_settings, role_config
    from app.llm.registry import available_providers, provider_for_role
    from app.sources.registry import available_sources

    s = get_settings()
    checks = {}
    try:
        from sqlalchemy import text
        from app.database.db import engine
        with engine.connect() as c:
            c.execute(text("SELECT 1"))
        checks["database"] = "ok"
    except Exception as e:  # noqa: BLE001
        checks["database"] = f"error: {e}"
    try:
        from app.services.vector_store import ping
        ping()
        checks["vector_store"] = "ok"
    except Exception as e:  # noqa: BLE001
        checks["vector_store"] = f"unavailable (optional): {e}"
    try:
        from app.services.graph_builder import Neo4jClient
        gc = Neo4jClient()
        checks["graph_store"] = "ok" if gc.check_health().get("status") in ("ok", "healthy", "connected") else str(gc.check_health())
        gc.close()
    except Exception as e:  # noqa: BLE001
        checks["graph_store"] = f"unavailable (optional): {e}"
    models = {}
    for role in ("llm", "fast", "fallback", "embeddings"):
        rc = role_config(role)
        if not rc.spec:
            continue
        info = {"spec": rc.spec, "api_key_set": bool(rc.api_key),  # never echo key values
                "base_url": f"{urlparse(rc.base_url).scheme}://{urlparse(rc.base_url).netloc}" if rc.base_url else None}
        try:
            provider = provider_for_role(role)
            info["status"] = "configured"
            info["endpoint"] = getattr(provider, "base_url", None)
            if probe:
                t0 = _time.perf_counter()
                if role == "embeddings":
                    info["dimensions"] = len(provider.embed(["ping"])[0])
                else:
                    provider.chat([{"role": "user", "content": "Reply with the word OK."}], max_tokens=16)
                info["status"] = "ok"
                info["latency_ms"] = int((_time.perf_counter() - t0) * 1000)
        except Exception as e:  # noqa: BLE001
            info["status"] = f"error: {str(e)[:300]}"
        models[role] = info
    default_mode = os.getenv("AROS_DEFAULT_MODE", "server")
    llm_ok = not str(models.get("llm", {}).get("status", "")).startswith("error")
    # In client mode the connected assistant writes the analysis, so the server's own text model is
    # optional: a missing key only disables server-mode runs.
    required_ok = checks["database"] == "ok" and (llm_ok or default_mode == "client")
    return {
        "status": "ok" if required_ok else "degraded",
        **({} if llm_ok else {"note": "the server text model is not usable: server-mode runs will fail at "
                                      "the writing stages; client-mode runs (assistant writes via MCP) work"}),
        "orchestrator": s.orchestrator,
        "checks": checks,
        "models": models,
        "providers": available_providers(),
        "sources": {"enabled": s.sources, "available": available_sources()},
        "settings": {  # non-secret run settings, so a UI can show what a run will do
            "default_mode": default_mode,
            "max_queued": int(os.getenv("AROS_MAX_QUEUED", "10")),
            "deep_read_n": int(os.getenv("AROS_DEEP_READ_N", "12")),
            "foundations": os.getenv("AROS_FOUNDATIONS", "true").lower() == "true",
            "claim_check": s.claim_check,
            "min_claim_support": s.min_claim_support,
        },
    }

from app.api.papers import router as paper_router

app.include_router(
    paper_router,
    prefix="/papers",
    tags=["Papers"]
)

from app.api.arxiv import router as arxiv_router

app.include_router(
    arxiv_router,
    prefix="/arxiv",
    tags=["arxiv"]
)

from app.api.embed import (
    router as embed_router
)

app.include_router(
    embed_router,
    prefix="/embed",
    tags=["Embedding"]
)

from app.api.search import (
    router as search_router
)

app.include_router(
    search_router,
    prefix="/search",
    tags=["Search"]
)

from app.api.qa import (
    router as qa_router
)

app.include_router(
    qa_router,
    prefix="/ask",
    tags=["QA"]
)

from app.api.research_gap import (
    router as gap_router
)

app.include_router(
    gap_router,
    prefix="/research-gap",
    tags=["Research Gap"]
)

from app.api.github import (
    router as github_router
)

app.include_router(
    github_router,
    prefix="/github",
    tags=["GitHub"]
)

from app.api.fusion import (
    router as fusion_router
)
from app.api.fusion_v2 import (
    router as fusion_v2_router
)
from app.api.research_gap_v2 import (
    router as gap_v2_router
)
from app.api.novelty import (
    router as novelty_router
)
from app.api.patent_opportunity import (
    router as patent_op_router
)
from app.api.report_v1 import (
    router as report_v1_router
)

app.include_router(
    fusion_router,
    prefix="/fusion",
    tags=["Fusion"]
)

app.include_router(
    fusion_v2_router,
    prefix="/fusion-v2",
    tags=["Fusion V2"]
)

app.include_router(
    gap_v2_router,
    prefix="/research-gap-v2",
    tags=["Research Gap V2"]
)

app.include_router(
    novelty_router,
    prefix="/novelty",
    tags=["Novelty"]
)

app.include_router(
    patent_op_router,
    prefix="/patent-opportunity",
    tags=["Patent Opportunity"]
)

app.include_router(
    report_v1_router,
    prefix="/report-v1",
    tags=["Report V1"]
)

app.include_router(
    patent_router,
    prefix="/patents",
    tags=["Patents"]
)

app.include_router(
    dataset_router,
    prefix="/datasets",
    tags=["Datasets"]
)

app.include_router(
    trend_router,
    prefix="/trends",
    tags=["Trends"]
)

app.include_router(
    graph_router,
    prefix="/graph",
    tags=["Graph"]
)

app.include_router(
    citation_router,
    prefix="/citations",
    tags=["Citations"]
)