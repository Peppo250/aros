"""The evidence a run collected, as plain items, and the claim-support check over it.

`evidence_items` backs GET /research-runs/{id}/evidence and the in-pipeline claim check, so a
reader, the evaluation harness and the quality gate all see the same evidence.
"""
from __future__ import annotations

import logging
import threading

from sqlalchemy.orm import Session

from app.core.config import get_settings, role_config
from app.pipeline import claims as CL

log = logging.getLogger(__name__)


def evidence_items(db: Session, project_id) -> list[dict]:
    from app.models.citation import CitationRecord
    from app.models.dataset import Dataset
    from app.models.github_repo import GithubRepo
    from app.models.paper import Paper
    from app.models.patent import Patent
    from app.models.trend import TrendSignal
    from app.services.deep_read import _citation_abstract

    pid = project_id
    items = []
    for p in db.query(Paper).filter(Paper.project_id == pid):
        items.append({"type": "paper", "title": p.title, "text": p.abstract, "url": p.pdf_url, "year": p.year})
    for c in db.query(CitationRecord).filter(CitationRecord.project_id == pid):
        items.append({"type": "citation", "title": c.paper_title, "text": _citation_abstract(c) or None,
                      "url": c.url, "year": c.year, "citation_count": c.citation_count,
                      "source": c.source})
    for r in db.query(GithubRepo).filter(GithubRepo.project_id == pid):
        items.append({"type": "repository", "title": r.repo_name, "text": r.description, "url": r.html_url,
                      "stars": r.stars})
    for pat in db.query(Patent).filter(Patent.project_id == pid, Patent.is_verified == True):  # noqa: E712
        items.append({"type": "patent", "title": pat.title, "text": pat.abstract, "url": pat.url,
                      "id": pat.patent_number})
    for d in db.query(Dataset).filter(Dataset.project_id == pid):
        items.append({"type": "dataset", "title": d.name, "text": d.description, "url": d.url})
    for t in db.query(TrendSignal).filter(TrendSignal.project_id == pid):
        items.append({"type": "trend", "title": t.title, "text": t.description, "url": t.url})
    return items


# Sections that describe the field (checked) vs. advise (not checked: judged by traceability).
DESCRIPTIVE = {
    "fusion": None,  # every section except the ones below
    "report": {"executive_summary", "research_landscape", "research_gaps"},
}
NOT_DESCRIPTIVE = {"fusion": {"research_opportunities"}}

# Threshold calibrated for nomic-embed-text (eval/semantic_calibration.json). Other embedding
# models need their own calibration: set AROS_CLAIM_SUPPORT_THRESHOLD, else the check is skipped.
CALIBRATED = {"ollama:nomic-embed-text": 0.7105}

from collections import OrderedDict
from concurrent.futures import Future, ThreadPoolExecutor

_pool_cache: "OrderedDict[tuple, list[list[float]]]" = OrderedDict()
POOL_CACHE_RUNS = 8  # evidence pools kept (one per concurrent run); each is ~1-2k vectors
_pool_lock = threading.Lock()
_pool_inflight: dict[tuple, Future] = {}
# Embedding a run's evidence pool takes tens of seconds on a local model, so it starts in the
# background as soon as a writing task is handed out, and concurrent requests share one computation.
_pool_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="aros-pool")


def _pool_future(key: tuple, pool: list[str]) -> Future:
    from app.llm.client import embed_texts

    with _pool_lock:
        if key in _pool_cache:
            _pool_cache.move_to_end(key)
            done: Future = Future()
            done.set_result(_pool_cache[key])
            return done
        if key in _pool_inflight:
            return _pool_inflight[key]

        def compute() -> list[list[float]]:
            try:
                vecs = embed_texts(pool, batch_size=128) if pool else []
                with _pool_lock:
                    _pool_cache[key] = vecs
                    while len(_pool_cache) > POOL_CACHE_RUNS:
                        _pool_cache.popitem(last=False)
                return vecs
            finally:
                with _pool_lock:
                    _pool_inflight.pop(key, None)

        fut = _pool_executor.submit(compute)
        _pool_inflight[key] = fut
        return fut


def claim_threshold() -> float | None:
    s = get_settings()
    if s.claim_support_threshold is not None:
        return s.claim_support_threshold
    return CALIBRATED.get(role_config("embeddings").spec)


def claim_check_applies(stage: str) -> bool:
    return get_settings().claim_check and stage in DESCRIPTIVE and claim_threshold() is not None


def descriptive_sections(stage: str, sections: dict) -> dict[str, str]:
    if stage not in DESCRIPTIVE:
        return {}
    keep = DESCRIPTIVE[stage]
    skip = NOT_DESCRIPTIVE.get(stage, set())
    return {k: v for k, v in sections.items()
            if isinstance(v, str) and (keep is None or k in keep) and k not in skip}


def make_claim_checker(db: Session, project_id, stage: str, supplied: set[str]):
    """A SectionSpec.claim_checker for this stage, or None when the check does not apply.

    Returns issues as (severity, code, message, field) tuples:
    * error `unsupported_claims` on each section with unsupported claims, when the stage's claim
      support is below AROS_MIN_CLAIM_SUPPORT (the writer must cite or remove them);
    * error `unverified_number` for numbers about the evidence base that AROS never supplied.
    """
    s = get_settings()
    if not claim_check_applies(stage):
        return None
    threshold = claim_threshold()
    from app.llm.client import embed_texts
    from app.services.deep_read import verified_findings

    items = evidence_items(db, project_id)
    pool = [x for i in items for x in CL.sentences(f"{i.get('title') or ''}. {i.get('text') or ''}")]
    vf = [f for _, f in verified_findings(db, project_id)]
    pool += [f["quote"] for f in vf]
    findings = {f["id"]: f"{f['claim']} {f['quote']}" for f in vf}
    from collections import Counter

    from app.models.source_reading import SourceReading
    readings = [r for r in db.query(SourceReading).filter(SourceReading.project_id == project_id)
                if r.status != "off_topic"]
    full = sum(1 for r in readings if r.status == "full_text")
    # Counts the writer can see but that are not spelled out as numbers in the prompt
    # ("12 papers read", "5 abstract-only", per-type item counts): the same facts the eval accepts.
    facts = supplied | CL.fact_numbers([], [
        *(v for i in items for v in (i.get("year"), i.get("citation_count"), i.get("stars"))),
        *Counter(i["type"] for i in items).values(), len(items),
        len(readings), full, len(readings) - full, len(vf),
        *Counter(f["kind"] for f in vf).values()])
    key = (str(project_id), len(pool), hash(tuple(pool[:50])))

    _pool_future(key, pool)  # start embedding now (task handed out); the check waits on it later

    def pool_vectors():
        return _pool_future(key, pool).result()

    def check(sections: dict) -> tuple[list[tuple], dict]:
        target = descriptive_sections(stage, sections)
        if not target:
            return [], {}
        try:
            rep = CL.check_support(target, pool=pool, findings=findings, facts=facts, embed=embed_texts,
                                   threshold=threshold, pool_vectors=pool_vectors())
        except Exception as e:  # noqa: BLE001 - embeddings down: never block a run on the checker
            log.warning("claim check skipped: %s", e)
            return [], {"claim_check": f"skipped: {e}"}
        issues = []
        support = rep.claim_support
        if support is not None and support < s.min_claim_support:
            by_sec: dict[str, list[str]] = {}
            for v in rep.of("claim"):
                if not v.supported:
                    by_sec.setdefault(v.section, []).append(v.text)
            for sec, sents in by_sec.items():
                listed = " | ".join(f'"{x[:160]}"' for x in sents[:6])
                issues.append(("error", "unsupported_claims",
                               f"{len(sents)} sentence(s) are not supported by the evidence or by the findings "
                               f"they cite (stage claim support {support:.0%} < {s.min_claim_support:.0%}). "
                               f"Cite the verified finding ids or paper titles they rest on, rephrase them "
                               f"closer to what the source says, or remove them: {listed}", sec))
        for v in rep.of("meta"):
            if v.supported is False:
                issues.append(("error", "unverified_number",
                               f"number(s) {v.reason} -- use the counts AROS supplied", v.section))
        return issues, {"claim_support": rep.summary()}

    return check
