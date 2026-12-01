"""The AROS research pipeline as a dependency graph.

    papers ─┐
    github ─┤
    patents ┤                      ┌─ embed (optional)
    datasets┼─► evidence_gate ─────┤
    trends ─┤                      └─ graph (optional) ─► fusion ─► gap ─► novelty ─► patent_opportunity ─► report
    citations┘

Collectors run in parallel and are individually optional: one source being
down never fails the run. The evidence gate is the quality standard that
decides whether there is enough on-topic evidence to synthesize anything.
Each stage opens its own DB session (stages run on separate threads).
"""
from __future__ import annotations

from contextlib import contextmanager

from app.core.config import get_settings
from app.database.db import SessionLocal
from app.pipeline.quality import EvidenceSpec, check_evidence
from app.pipeline.runner import GateFailed, SkipStage, Stage
from app.sources.registry import get_source

# Pipeline stage -> legacy status key the UI understands.
STATUS_KEYS = {
    "papers": "papers_completed", "github": "github_completed", "patents": "patents_completed",
    "datasets": "datasets_completed", "trends": "trends_completed", "citations": "citations_completed",
    "graph": "graph_completed", "fusion": "fusion_completed", "gap": "gap_completed",
    "novelty": "novelty_completed", "patent_opportunity": "patent_completed", "report": "report_completed",
}


@contextmanager
def session():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def _collector(name: str, project_id: str, topic: str, use_llm: bool = True):
    def run():
        with session() as db:
            if name == "patents" and not use_llm:  # client-written runs never call a model
                return get_source(name)(db, project_id, topic, llm=False)
            return get_source(name)(db, project_id, topic)
    return run


def _evidence_gate(project_id: str, topic: str):
    def run():
        from app.models.citation import CitationRecord
        from app.models.paper import Paper
        from app.models.trend import TrendSignal
        from app.services.analysis_common import evidence_counts

        s = get_settings()
        with session() as db:
            counts = evidence_counts(db, project_id)
            texts = [f"{t} {a or ''}" for t, a in db.query(Paper.title, Paper.abstract).filter(Paper.project_id == project_id)]
            texts += [t for (t,) in db.query(CitationRecord.paper_title).filter(CitationRecord.project_id == project_id)]
            texts += [f"{t} {d or ''}" for t, d in db.query(TrendSignal.title, TrendSignal.description).filter(TrendSignal.project_id == project_id)]
        enabled = {k: v for k, v in counts.items() if _source_for(k) in s.sources}
        report = check_evidence(enabled, texts, topic,
                                EvidenceSpec(min_total=s.min_evidence_items, min_relevance_ratio=s.min_relevance_ratio))
        if not report.passed:
            raise GateFailed("; ".join(i.message for i in report.errors),
                             issues=[i.as_dict() for i in report.issues], output=report.metrics)
        return {**report.metrics, "_quality": report.as_dict()}
    return run


def _source_for(count_key: str) -> str:
    return {"repositories": "github"}.get(count_key, count_key)


def _embed(project_id: str):
    def run():
        from app.services.vector_store import VectorStoreUnavailable, index_project
        with session() as db:
            try:
                return index_project(db, project_id)
            except VectorStoreUnavailable as e:
                raise SkipStage(str(e)) from e
    return run


def _graph(project_id: str, topic: str):
    def run():
        from app.services.graph_builder import build_graph
        with session() as db:
            result = build_graph(db, project_id, topic)
        if result.get("error"):
            raise SkipStage(result["error"])
        return result
    return run


def _analysis(service_path: str, project_id: str, topic: str):
    module_name, fn_name = service_path.rsplit(".", 1)

    def run():
        import importlib
        fn = getattr(importlib.import_module(module_name), fn_name)
        with session() as db:
            report = fn(db, project_id, topic)
            quality = getattr(report, "aros_quality", None)
            out = {"report_id": str(report.id), "model": getattr(report, "model_used", None),
                   "llm_ms": getattr(report, "generation_time_ms", None)}
        if quality is not None:
            out["quality_metrics"] = quality.metrics
            out["_quality"] = quality.as_dict()
        return out
    return run


def _fetch_sources(project_id: str, topic: str):
    def run():
        from app.services.deep_read import fetch_sources
        with session() as db:
            out = fetch_sources(db, project_id, topic)
        if not out["selected"]:
            raise SkipStage("no sources to read")
        return out
    return run


def _reading(project_id: str, topic: str):
    def run():
        from app.services.deep_read import MIN_VERIFICATION, generate_readings_server
        with session() as db:
            out = generate_readings_server(db, project_id, topic)
        rate = out.get("verification_rate", 0.0)
        passed = out.get("items", 0) > 0 and rate >= MIN_VERIFICATION
        issues = [] if passed else [{"level": "error", "code": "unverified_quotes", "field": None,
                                     "message": f"only {rate:.0%} of findings were verified against the papers"}]
        return {**out, "_quality": {"passed": passed, "score": round(rate * 100, 1), "issues": issues}}
    return run


def _directions(project_id: str, topic: str):
    def run():
        from app.services.deep_read import generate_directions_server
        with session() as db:
            out = generate_directions_server(db, project_id, topic)
        problems = out.get("problems") or []
        issues = [{"level": "error", "code": "directions", "field": None, "message": p} for p in problems]
        return {**out, "_quality": {"passed": not problems, "score": max(0, 100 - 15 * len(problems)),
                                    "issues": issues}}
    return run


def build_stages(project_id: str, topic: str, mode: str = "server") -> list[Stage]:
    s = get_settings()
    sources = [name for name in s.sources]
    client = mode == "client"
    stages = [Stage(name, _collector(name, project_id, topic, use_llm=not client), optional=True, retries=1)
              for name in sources]
    stages += [
        Stage("evidence_gate", _evidence_gate(project_id, topic), deps=list(sources)),
        Stage("embed", _embed(project_id), deps=["evidence_gate"], optional=True),
        Stage("graph", _graph(project_id, topic), deps=["evidence_gate"], optional=True),
        # Deep reading: download and section the most important sources (no model involved).
        Stage("fetch_sources", _fetch_sources(project_id, topic), deps=["evidence_gate"], optional=True),
    ]
    if client:
        # The connected assistant writes reading + analysis stages via /research-runs/{id}/synthesis.
        return stages
    stages += [
        Stage("reading", _reading(project_id, topic), deps=["fetch_sources"], optional=True),
        Stage("fusion", _analysis("app.services.fusion_v2.generate_fusion_report_v2", project_id, topic),
              deps=["evidence_gate", "graph", "reading"], retries=1),
        Stage("gap", _analysis("app.services.research_gap_v2.generate_research_gap_v2", project_id, topic),
              deps=["fusion"], retries=1),
        Stage("directions", _directions(project_id, topic), deps=["gap"], optional=True),
        Stage("novelty", _analysis("app.services.novelty.generate_novelty_report", project_id, topic),
              deps=["gap", "directions"], retries=1),
        Stage("patent_opportunity", _analysis("app.services.patent_opportunity.generate_patent_opportunity", project_id, topic),
              deps=["novelty"], retries=1),
        Stage("report", _analysis("app.services.report_v1.generate_report_v1", project_id, topic),
              deps=["patent_opportunity"], retries=1),
    ]
    return stages


STAGE_ORDER = [*STATUS_KEYS.keys()]
LLM_STAGES = ["reading", "fusion", "gap", "directions", "novelty", "patent_opportunity", "report"]
# Stages whose output is a free-form structured report (SectionSpec-checked).
REPORT_STAGES = ["fusion", "gap", "novelty", "patent_opportunity", "report"]
SYNTHESIS_SERVICES = {
    "fusion": "app.services.fusion_v2.generate_fusion_report_v2",
    "gap": "app.services.research_gap_v2.generate_research_gap_v2",
    "novelty": "app.services.novelty.generate_novelty_report",
    "patent_opportunity": "app.services.patent_opportunity.generate_patent_opportunity",
    "report": "app.services.report_v1.generate_report_v1",
}
