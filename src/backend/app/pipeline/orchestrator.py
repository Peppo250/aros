"""Runs research pipelines in-process and persists per-stage progress.

Replaces the n8n workflow (which was never committed to the repo, so fresh
clones could not run end to end). n8n is still supported via AROS_ORCHESTRATOR=n8n.
"""
from __future__ import annotations

import datetime as dt
import logging
import threading
from concurrent.futures import ThreadPoolExecutor

from app.core.config import get_settings
from app.database.db import SessionLocal
from app.models.project import Project
from app.models.research_run import ResearchRun, ResearchRunStage
from app.pipeline.runner import OK_STATES, PipelineRunner, StageState
from app.pipeline.stages import STATUS_KEYS, build_stages

log = logging.getLogger("aros.pipeline")

_RUNS = ThreadPoolExecutor(max_workers=2, thread_name_prefix="aros-run")  # concurrent research runs
_active: set[str] = set()
_active_lock = threading.Lock()
_persist_lock = threading.Lock()


def _now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def config_snapshot() -> dict:
    from app.core.config import role_config

    s = get_settings()
    # Specs only: never store keys or (possibly credential-bearing) base URLs in run records.
    return {"llm": role_config("llm").spec, "llm_fast": role_config("fast").spec,
            "llm_fallback": role_config("fallback").spec, "embeddings": role_config("embeddings").spec,
            "effort": s.llm_effort, "sources": s.sources, "source_limit": s.source_limit,
            "standards": {"min_evidence": s.min_evidence_items, "min_relevance": s.min_relevance_ratio,
                          "min_section_chars": s.min_section_chars, "min_grounding": s.min_grounding_refs}}


MODES = ("server", "client")


def run_mode(run: ResearchRun) -> str:
    """server: AROS's own model writes the analysis. client: the connected assistant does."""
    return (run.config or {}).get("mode") or "server"


def create_run(db, topic: str, mode: str = "server") -> ResearchRun:
    if mode not in MODES:
        raise ValueError(f"mode must be one of {MODES}")
    project = Project(title=topic, topic=topic, status="created")
    db.add(project)
    db.commit()
    db.refresh(project)
    run = ResearchRun(project_id=project.id, status="queued", topic=topic,
                      config={**config_snapshot(), "mode": mode})
    db.add(run)
    db.commit()
    db.refresh(run)
    return run


def launch(run_id: str, resume: bool = False) -> bool:
    """Schedule a run in the background. Returns False if it is already running."""
    with _active_lock:
        if run_id in _active:
            return False
        _active.add(run_id)
    _RUNS.submit(_execute_guarded, run_id, resume)
    return True


def is_active(run_id: str) -> bool:
    return run_id in _active


def active_count() -> int:
    """Runs executing or waiting for a slot in this process."""
    return len(_active)


def recover_interrupted() -> int:
    """At startup: runs that were mid-flight when the process died can never finish.

    Mark them failed (with how to continue) instead of leaving them 'running' forever.
    """
    db = SessionLocal()
    try:
        # Includes runs still 'queued' (never started): the queue lives in memory. Runs
        # awaiting client synthesis are idle (nothing in flight), so they are left alone.
        stale = db.query(ResearchRun).filter(
            ResearchRun.status.notin_(["completed", "failed", "awaiting_synthesis"])).all()
        for run in stale:
            run.status = "failed"
            run.error = "interrupted by server restart; POST /research-runs/{id}/resume to continue"
            for row in db.query(ResearchRunStage).filter_by(run_id=run.id, status="running"):
                row.status, row.error = "failed", "interrupted"
        db.commit()
        return len(stale)
    finally:
        db.close()


def _execute_guarded(run_id: str, resume: bool) -> None:
    try:
        execute_run(run_id, resume=resume)
    except Exception:  # noqa: BLE001
        log.exception("run %s crashed", run_id)
        db = SessionLocal()
        try:
            run = db.get(ResearchRun, run_id)
            if run:
                run.status, run.error, run.finished_at = "failed", "orchestrator crashed; see server log", _now()
                db.commit()
        finally:
            db.close()
    finally:
        with _active_lock:
            _active.discard(run_id)


def _milestone(states: dict[str, str]) -> str:
    """Latest UI status key such that every earlier stage present is finished."""
    status = "queued"
    for name, key in STATUS_KEYS.items():
        if name not in states:
            continue
        if states[name] in OK_STATES or states[name] == "failed":
            status = key
        else:
            break
    return status


def progress_percent(states: dict[str, str]) -> int:
    if not states:
        return 0
    finished = sum(1 for v in states.values() if v in OK_STATES or v == "failed")
    return int(100 * finished / len(states))


def _persist(run_id: str, st: StageState, all_states: dict[str, StageState]) -> None:
    with _persist_lock:  # serialize writes for one run; stage threads call this concurrently
        db = SessionLocal()
        try:
            row = db.query(ResearchRunStage).filter_by(run_id=run_id, name=st.name).first()
            if row is None:
                row = ResearchRunStage(run_id=run_id, name=st.name)
                db.add(row)
            row.status = st.status
            row.attempts = st.attempts
            row.error = st.error
            row.output = _jsonable(st.output)
            row.issues = st.issues
            row.quality_score = st.quality_score
            row.duration_ms = st.duration_ms
            if st.status == "running" and row.started_at is None:
                row.started_at = _now()
            if st.status not in ("running", "pending"):
                row.finished_at = _now()
            run = db.get(ResearchRun, run_id)
            if run and run.status not in ("completed", "failed"):
                run.status = _milestone({n: s.status for n, s in all_states.items()})
            db.commit()
        finally:
            db.close()


def _jsonable(obj):
    if isinstance(obj, dict):
        return {str(k): _jsonable(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple, set)):
        return [_jsonable(v) for v in obj]
    if isinstance(obj, (str, int, float, bool)) or obj is None:
        return obj
    return str(obj)


def aggregate_quality(states: dict[str, StageState]) -> dict:
    from app.pipeline.stages import LLM_STAGES as llm_stages  # incl. reading + directions
    scores = [states[n].quality_score for n in llm_stages if n in states and states[n].quality_score is not None]
    gate = states.get("evidence_gate")
    issues = {n: st.issues for n, st in states.items() if st.issues}
    report_ok = states.get("report") and states["report"].status in ("done", "degraded")
    avg = round(sum(scores) / len(scores), 1) if scores else 0.0
    if not report_ok:
        grade = "fail"
    elif all(states[n].status == "done" for n in llm_stages if n in states) and avg >= 80:
        grade = "pass"
    else:
        grade = "warn"
    return {
        "grade": grade,
        "score": avg,
        "evidence": gate.output if gate else None,
        "stage_scores": {n: states[n].quality_score for n in llm_stages if n in states},
        "degraded_stages": [n for n, st in states.items() if st.status == "degraded"],
        "skipped_stages": [n for n, st in states.items() if st.status == "skipped"],
        "failed_stages": [n for n, st in states.items() if st.status == "failed"],
        "issues": issues,
    }


def _await_client(run_id: str, states: dict[str, StageState], started: dt.datetime) -> dict:
    """Client mode: collection is done; hand the analysis stages to the connected assistant."""
    from app.pipeline.stages import LLM_STAGES

    gate_ok = states.get("evidence_gate") and states["evidence_gate"].status in ("done", "degraded")
    db = SessionLocal()
    try:
        run = db.get(ResearchRun, run_id)
        run.duration_ms = int((_now() - started).total_seconds() * 1000)
        if not gate_ok:
            run.status, run.finished_at = "failed", _now()
            gate = states.get("evidence_gate")
            run.error = f"evidence_gate: {gate.error if gate else 'did not run'}"
            run.quality = _jsonable(aggregate_quality(states))
        else:
            run.status = "awaiting_synthesis"
            for name in LLM_STAGES:
                if not db.query(ResearchRunStage).filter_by(run_id=run_id, name=name).first():
                    db.add(ResearchRunStage(run_id=run_id, name=name, status="awaiting_client"))
        db.commit()
        log.info("run %s: collection finished, %s", run_id, run.status)
        return {"status": run.status}
    finally:
        db.close()


def finalize_from_rows(db, run_id: str) -> dict:
    """Recompute grade/status from stored stage rows (used when the client submits the last stage)."""
    states = _load_completed(db, run_id)
    quality = aggregate_quality(states)
    run = db.get(ResearchRun, run_id)
    run.quality = _jsonable(quality)
    run.finished_at = _now()
    if run.started_at:  # client mode: total wall time, including the assistant's writing
        run.duration_ms = int((run.finished_at - run.started_at).total_seconds() * 1000)
    run.status = "completed" if states.get("report") and states["report"].status in ("done", "degraded") \
        else run.status
    if run.status == "completed":
        project = db.get(Project, run.project_id)
        if project:
            project.status = "completed"
    return quality


def _load_completed(db, run_id: str) -> dict[str, StageState]:
    out = {}
    for row in db.query(ResearchRunStage).filter_by(run_id=run_id):
        out[row.name] = StageState(name=row.name, status=row.status, attempts=row.attempts or 0,
                                   output=row.output or {}, issues=row.issues or [],
                                   quality_score=row.quality_score, error=row.error)
    return out


def execute_run(run_id: str, resume: bool = False) -> dict:
    db = SessionLocal()
    try:
        run = db.get(ResearchRun, run_id)
        if run is None:
            raise ValueError(f"run {run_id} not found")
        project = db.get(Project, run.project_id)
        topic = run.topic or project.topic
        project_id = str(run.project_id)
        completed = _load_completed(db, run_id) if resume else {}
        mode = run_mode(run)
        run.status, run.error, run.started_at, run.finished_at = "queued", None, _now(), None
        run.config = {**config_snapshot(), "mode": mode}
        db.commit()
    finally:
        db.close()

    started = dt.datetime.now(dt.timezone.utc)
    stages = build_stages(project_id, topic, mode)
    runner = PipelineRunner(stages, max_workers=get_settings().max_parallel_stages, completed=completed)
    runner.on_update = lambda st: _persist(run_id, st, runner.states)
    for st in runner.states.values():  # create rows up front so the UI can show the full plan
        if st.status == "pending":
            _persist(run_id, st, runner.states)
    log.info("run %s: starting %d stages for %r (%s mode)", run_id, len(stages), topic, mode)
    states = runner.run()
    if mode == "client":
        return _await_client(run_id, states, started)

    quality = aggregate_quality(states)
    db = SessionLocal()
    try:
        run = db.get(ResearchRun, run_id)
        finished = _now()
        run.finished_at = finished
        run.duration_ms = int((finished - started).total_seconds() * 1000)
        run.quality = _jsonable(quality)
        if states["report"].status in ("done", "degraded"):
            run.status = "completed"
            project = db.get(Project, run.project_id)
            if project:
                project.status = "completed"
        else:
            run.status = "failed"
            first = next((st for st in states.values() if st.status == "failed"), None)
            run.error = f"{first.name}: {first.error}" if first else "report stage did not run"
        db.commit()
        log.info("run %s finished: %s in %.1fs (quality %s %.0f)", run_id, run.status,
                 run.duration_ms / 1000, quality["grade"], quality["score"])
        return {"status": run.status, "quality": quality}
    finally:
        db.close()
