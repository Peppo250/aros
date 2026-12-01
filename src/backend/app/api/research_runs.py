from uuid import UUID

from fastapi import APIRouter
from fastapi import Depends
from fastapi import HTTPException

from sqlalchemy.orm import Session

from app.database.db import get_db
from app.models.research_run import ResearchRun, ResearchRunStage
from app.pipeline.orchestrator import is_active, launch, progress_percent
from app.pipeline.stages import STATUS_KEYS

STAGE_DISPLAY_ORDER = [*list(STATUS_KEYS)[:6], "evidence_gate", "embed", "graph", "fetch_sources", "reading",
                       "fusion", "gap", "directions", "novelty", "patent_opportunity", "report"]
from app.schemas.research_run import (
    ResearchRunCreate,
    ResearchRunUpdate
)

router = APIRouter()

@router.post("/")
def create_run(
    payload: ResearchRunCreate,
    db: Session = Depends(get_db)
):

    run = ResearchRun(
        project_id=payload.project_id,
        status="queued"
    )

    db.add(run)
    db.commit()
    db.refresh(run)

    return run


@router.get("/")
def list_runs(q: str | None = None, status: str | None = None, limit: int = 20,
              db: Session = Depends(get_db)):
    """Recent research runs, newest first. ``q`` filters by topic (case-insensitive substring)."""
    query = db.query(ResearchRun)
    if q:
        query = query.filter(ResearchRun.topic.ilike(f"%{q.strip()}%"))
    if status:
        query = query.filter(ResearchRun.status == status)
    rows = query.order_by(ResearchRun.created_at.desc()).limit(max(1, min(limit, 100))).all()
    states: dict = {}
    if rows:
        for st in db.query(ResearchRunStage.run_id, ResearchRunStage.name, ResearchRunStage.status).filter(
                ResearchRunStage.run_id.in_([r.id for r in rows])):
            states.setdefault(st.run_id, {})[st.name] = st.status
    return [
        {"run_id": str(r.id), "project_id": str(r.project_id), "topic": r.topic, "status": r.status,
         "created_at": r.created_at, "finished_at": r.finished_at, "duration_ms": r.duration_ms,
         "quality": (r.quality or {}).get("grade") if r.quality else None,
         "mode": (r.config or {}).get("mode") or "server", "progress": 100 if r.status == "completed" else progress_percent(states.get(r.id, {}))}
        for r in rows
    ]


PROGRESS_MAP = {
    "queued": 0,
    "papers_completed": 10,
    "github_completed": 20,
    "patents_completed": 30,
    "datasets_completed": 40,
    "trends_completed": 50,
    "citations_completed": 60,
    "graph_completed": 70,
    "fusion_completed": 80,
    "gap_completed": 85,
    "novelty_completed": 90,
    "patent_completed": 95,
    "report_completed": 99,
    "completed": 100,
    "failed": 0
}


def _get_run(db: Session, run_id: UUID) -> ResearchRun:
    run = db.query(ResearchRun).filter(ResearchRun.id == run_id).first()
    if not run:
        raise HTTPException(status_code=404, detail="Run not found")
    return run


def _stage_rows(db: Session, run_id: UUID) -> list[ResearchRunStage]:
    rows = db.query(ResearchRunStage).filter(ResearchRunStage.run_id == run_id).all()
    order = {name: i for i, name in enumerate(STAGE_DISPLAY_ORDER)}
    return sorted(rows, key=lambda r: order.get(r.name, 99))


@router.get("/{run_id}")
def get_run_progress(
    run_id: UUID,
    db: Session = Depends(get_db)
):
    run = _get_run(db, run_id)
    rows = _stage_rows(db, run_id)
    if rows:  # in-process pipeline: real progress from stage states
        progress = 100 if run.status == "completed" else progress_percent({r.name: r.status for r in rows})
    else:     # external (n8n) orchestration: legacy milestone map
        progress = PROGRESS_MAP.get(run.status, 0)
    return {
        "run_id": str(run.id),
        "project_id": str(run.project_id),
        "topic": run.topic,
        "status": run.status,
        "progress": progress,
        "active": is_active(str(run.id)),
        "error": run.error,
        "started_at": run.started_at,
        "finished_at": run.finished_at,
        "duration_ms": run.duration_ms,
        "quality": (run.quality or {}).get("grade") if run.quality else None,
        "stages": [
            {"name": r.name, "status": r.status, "attempts": r.attempts, "duration_ms": r.duration_ms,
             "quality_score": r.quality_score, "error": r.error,
             "summary": {k: v for k, v in (r.output or {}).items()
                         if isinstance(v, (int, float, str)) and k not in ("report_id",)}}
            for r in rows
        ],
    }


@router.get("/{run_id}/quality")
def get_run_quality(run_id: UUID, db: Session = Depends(get_db)):
    """Full quality report: evidence gate metrics, per-stage scores and every issue found."""
    run = _get_run(db, run_id)
    return {
        "run_id": str(run.id),
        "status": run.status,
        "config": run.config,
        "quality": run.quality,
        "stages": [
            {"name": r.name, "status": r.status, "quality_score": r.quality_score,
             "issues": r.issues or [], "output": r.output, "duration_ms": r.duration_ms,
             "started_at": r.started_at, "finished_at": r.finished_at}
            for r in _stage_rows(db, run_id)
        ],
    }


@router.get("/{run_id}/evidence")
def get_run_evidence(run_id: UUID, db: Session = Depends(get_db)):
    """Everything the run collected plus each analysis stage's latest sections.

    Lets a reader (or the evaluation harness) check every claim against its sources.
    """
    from app.models.fusion_report_v2 import FusionReportV2
    from app.models.novelty_report import NoveltyReport
    from app.models.patent_opportunity import PatentOpportunity
    from app.models.report_v1 import ReportV1
    from app.models.research_gap_v2 import ResearchGapReportV2
    from app.services.evidence import evidence_items

    run = _get_run(db, run_id)
    pid = run.project_id
    items = evidence_items(db, pid)

    stage_reports = {}
    for stage, model in (("fusion", FusionReportV2), ("gap", ResearchGapReportV2), ("novelty", NoveltyReport),
                         ("patent_opportunity", PatentOpportunity), ("report", ReportV1)):
        row = db.query(model).filter(model.project_id == pid).order_by(model.created_at.desc()).first()
        if row is not None:
            stage_reports[stage] = {
                col.name: getattr(row, col.name) for col in model.__table__.columns
                if isinstance(getattr(row, col.name), str) and col.name not in ("full_report", "topic", "model_used")
                and len(getattr(row, col.name)) > 40
            }
    return {"run_id": str(run.id), "project_id": str(pid), "topic": run.topic,
            "items": items, "stage_reports": stage_reports}


@router.get("/{run_id}/readings")
def get_run_readings(run_id: UUID, include_text: bool = False, db: Session = Depends(get_db)):
    """Sources AROS read in full: sections found, and verified findings (what works, what doesn't,
    open questions), plus the research directions traced to them."""
    from app.models.source_reading import ResearchDirections, SourceReading

    run = _get_run(db, run_id)
    rows = db.query(SourceReading).filter(SourceReading.project_id == run.project_id).all()
    rows.sort(key=lambda r: int(r.ref[1:]))
    readings = [{
        "ref": r.ref, "title": r.title, "year": r.year, "source_type": r.source_type, "status": r.status,
        "url": r.url, "pdf_url": r.pdf_url, "text_chars": r.text_chars, "error": r.error,
        "sections_found": sorted((r.sections or {}).keys()), "read_by": r.read_by,
        "findings": r.findings, **({"sections": r.sections} if include_text else {}),
    } for r in rows]
    d = (db.query(ResearchDirections).filter(ResearchDirections.project_id == run.project_id)
         .order_by(ResearchDirections.created_at.desc()).first())
    return {"run_id": str(run.id), "topic": run.topic, "readings": readings,
            "directions": d.directions if d else None,
            "questions_for_user": d.questions_for_user if d else None,
            "directions_quality": d.quality if d else None}


@router.delete("/{run_id}")
def delete_run(run_id: UUID, db: Session = Depends(get_db)):
    """Delete a run and, when no other run uses its project, all the project's data:
    collected evidence, readings, reports, vectors (Qdrant) and graph nodes (Neo4j)."""
    run = _get_run(db, run_id)
    if is_active(str(run.id)):
        raise HTTPException(409, "Run is in progress; wait for it to finish before deleting")
    pid = run.project_id
    db.query(ResearchRunStage).filter(ResearchRunStage.run_id == run.id).delete()
    db.delete(run)
    db.flush()  # the session does not autoflush: make the run's removal visible to the count below
    removed = {"run": str(run_id), "project_data": False}
    if db.query(ResearchRun).filter(ResearchRun.project_id == pid).count() == 0:
        delete_project_data(db, pid)
        removed["project_data"] = True
    db.commit()
    if removed["project_data"]:
        removed["vectors"] = _delete_vectors(str(pid))
        removed["graph"] = _delete_graph(str(pid))
    return removed


def delete_project_data(db: Session, pid) -> None:
    """Remove everything stored for a project (not committed: the caller commits)."""
    from app.models.citation import CitationRecord
    from app.models.dataset import Dataset
    from app.models.document_chunk import DocumentChunk
    from app.models.fusion_report import FusionReport
    from app.models.fusion_report_v2 import FusionReportV2
    from app.models.github_repo import GithubRepo
    from app.models.novelty_report import NoveltyReport
    from app.models.paper import Paper
    from app.models.patent import Patent
    from app.models.patent_opportunity import PatentOpportunity
    from app.models.project import Project
    from app.models.report_v1 import ReportV1
    from app.models.research_gap import ResearchGap
    from app.models.research_gap_v2 import ResearchGapReportV2
    from app.models.source_reading import ResearchDirections, SourceReading
    from app.models.trend import TrendSignal

    paper_ids = [p for (p,) in db.query(Paper.id).filter(Paper.project_id == pid)]
    patent_ids = [p for (p,) in db.query(Patent.id).filter(Patent.project_id == pid)]
    if paper_ids:
        db.query(DocumentChunk).filter(DocumentChunk.paper_id.in_(paper_ids)).delete(synchronize_session=False)
    if patent_ids:
        db.query(DocumentChunk).filter(DocumentChunk.patent_id.in_(patent_ids)).delete(synchronize_session=False)
    for model in (SourceReading, ResearchDirections, ReportV1, PatentOpportunity, NoveltyReport,
                  ResearchGapReportV2, FusionReportV2, ResearchGap, FusionReport, CitationRecord,
                  TrendSignal, Dataset, GithubRepo, Patent, Paper):
        db.query(model).filter(model.project_id == pid).delete(synchronize_session=False)
    project = db.get(Project, pid)
    if project:
        db.delete(project)


def _delete_vectors(project_id: str) -> str:
    try:
        from qdrant_client.models import FieldCondition, Filter, FilterSelector, MatchValue
        from app.services.vector_store import client
        flt = Filter(must=[FieldCondition(key="project_id", match=MatchValue(value=project_id))])
        for col in client().get_collections().collections:
            client().delete(collection_name=col.name, points_selector=FilterSelector(filter=flt))
        return "deleted"
    except Exception as e:  # noqa: BLE001 - optional store
        return f"skipped: {type(e).__name__}"


def _delete_graph(project_id: str) -> str:
    try:
        from app.services.graph_builder import Neo4jClient
        c = Neo4jClient()
        with c.driver.session() as s:
            s.run("MATCH (n {project_id: $pid}) DETACH DELETE n", pid=project_id)
        c.close()
        return "deleted"
    except Exception as e:  # noqa: BLE001 - optional store
        return f"skipped: {type(e).__name__}"


@router.post("/{run_id}/resume")
def resume_run(run_id: UUID, db: Session = Depends(get_db)):
    """Re-run a failed or interrupted run; stages that already succeeded are reused."""
    run = _get_run(db, run_id)
    if is_active(str(run.id)):
        raise HTTPException(status_code=409, detail="Run is already in progress")
    if run.status in ("completed", "awaiting_synthesis"):
        raise HTTPException(status_code=409, detail=f"Run is {run.status}; nothing to resume")
    # Mark it queued now: it may wait for a free slot, and pollers must not see the stale failure.
    run.status, run.error = "queued", None
    db.commit()
    launch(str(run.id), resume=True)
    return {"run_id": str(run.id), "status": "queued", "resumed": True}


@router.get("/{run_id}/result")
def get_run_result(
    run_id: UUID,
    db: Session = Depends(get_db)
):
    from app.models.report_v1 import ReportV1
    
    run = (
        db.query(ResearchRun)
        .filter(ResearchRun.id == run_id)
        .first()
    )

    if not run:
        raise HTTPException(
            status_code=404,
            detail="Run not found"
        )

    report = (
        db.query(ReportV1)
        .filter(ReportV1.project_id == run.project_id)
        .order_by(ReportV1.created_at.desc())
        .first()
    )

    if not report:
        raise HTTPException(
            status_code=404,
            detail="Report dossier result not found for this research run"
        )

    from app.models.source_reading import ResearchDirections, SourceReading
    directions = (db.query(ResearchDirections).filter(ResearchDirections.project_id == run.project_id)
                  .order_by(ResearchDirections.created_at.desc()).first())
    source_rows = db.query(SourceReading).filter(SourceReading.project_id == run.project_id).all()
    source_rows.sort(key=lambda r: int(r.ref[1:]))
    sources_read = [{"ref": r.ref, "title": r.title, "year": r.year, "status": r.status,
                     "url": r.pdf_url or r.url,
                     "findings": [f for f in (r.findings or []) if f.get("verified")]} for r in source_rows]

    return {
        "report_id": str(report.id),
        "project_id": str(report.project_id),
        "topic": report.topic,
        "sources_read": sources_read,
        "research_directions": directions.directions if directions else [],
        "questions_for_user": directions.questions_for_user if directions else [],
        "created_at": report.created_at,
        "confidence_score": report.confidence_score,
        "sections": {
            "executive_summary": report.executive_summary,
            "research_landscape": report.research_landscape,
            "research_gaps": report.research_gaps,
            "novelty_assessment": report.novelty_assessment,
            "patent_opportunities": report.patent_opportunities,
            "ieee_publication_plan": report.ieee_publication_plan,
            "patent_filing_plan": report.patent_filing_plan,
            "commercialization_strategy": report.commercialization_strategy,
            "research_roadmap": report.research_roadmap,
            "next_actions": report.next_actions
        },
        "supporting_evidence": report.supporting_evidence,
        "metadata": {
            "model_used": report.model_used,
            "generation_time_ms": report.generation_time_ms
        },
        "quality": run.quality
    }

@router.patch("/{run_id}")
def update_run(
    run_id: UUID,
    payload: ResearchRunUpdate,
    db: Session = Depends(get_db)
):
    run = (
        db.query(ResearchRun)
        .filter(ResearchRun.id == run_id)
        .first()
    )

    if not run:
        raise HTTPException(
            status_code=404,
            detail="Run not found"
        )

    run.status = payload.status
    db.commit()

    return run

