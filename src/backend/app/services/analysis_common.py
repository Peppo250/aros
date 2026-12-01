"""Shared plumbing for the LLM analysis stages (fusion, gap, novelty, patent opportunity, report)."""
from __future__ import annotations

import contextvars
import json
import re
from contextlib import contextmanager

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.llm.client import StructuredResult, generate_sections, normalize_sections
from app.models.citation import CitationRecord
from app.models.dataset import Dataset
from app.models.github_repo import GithubRepo
from app.models.paper import Paper
from app.models.patent import Patent
from app.models.trend import TrendSignal
from app.pipeline.quality import SectionSpec, check_sections, evidence_confidence

_EXAMPLE_JSON = re.compile(r"You MUST return a JSON object with the following fields:\s*\{[\s\S]*\}\s*$")


def strip_example_json(prompt: str) -> str:
    """Remove the example-JSON block from a user prompt.

    Examples like ``"score": 85`` or ``"analysis": "reasoning..."`` get copied
    verbatim by small models (anchoring scores and producing filler). The client
    appends a typed schema without example values instead.
    """
    return _EXAMPLE_JSON.sub("", prompt).rstrip() + "\n"


def context_budget() -> int:
    """Characters of evidence context per stage prompt.

    Local models get AROS_MAX_CONTEXT_CHARS (default 12k, sized for small context windows);
    an assistant writing in client mode has a large window and gets AROS_CLIENT_CONTEXT_CHARS.
    """
    import os
    if _client_synthesis.get() is not None:
        return int(os.getenv("AROS_CLIENT_CONTEXT_CHARS", "40000"))
    return int(os.getenv("AROS_MAX_CONTEXT_CHARS", "12000"))


def fit_context(parts: list[str], budget: int | None = None) -> str:
    """Join evidence blocks within the budget.

    A block that does not fit is trimmed to the remaining space (whole lines) instead of being
    dropped together with every block after it, so later evidence types (datasets, trends)
    still appear, at least partly.
    """
    budget = budget or context_budget()
    out = ""
    for part in parts:
        room = budget - len(out) - 60
        if room <= 200:
            out += "\n...[further evidence omitted to fit the context limit]...\n"
            break
        if len(part) + 1 <= room:
            out += part + "\n"
            continue
        trimmed = part[:room].rsplit("\n", 1)[0]
        out += trimmed + "\n...[this list was truncated to fit the context limit]...\n"
    return out


def evidence_counts(db: Session, project_id) -> dict[str, int]:
    return {
        "papers": db.query(Paper).filter(Paper.project_id == project_id).count(),
        "repositories": db.query(GithubRepo).filter(GithubRepo.project_id == project_id).count(),
        "patents": db.query(Patent).filter(Patent.project_id == project_id, Patent.is_verified == True).count(),  # noqa: E712
        "datasets": db.query(Dataset).filter(Dataset.project_id == project_id).count(),
        "trends": db.query(TrendSignal).filter(TrendSignal.project_id == project_id).count(),
        "citations": db.query(CitationRecord).filter(CitationRecord.project_id == project_id).count(),
    }


def _short_name(title: str | None) -> str | None:
    if not title:
        return None
    t = " ".join(title.split())
    head = t.split(":")[0].strip()
    if 4 <= len(head) <= 40 and head != t and _distinctive(head):
        return head  # "FedAvg: Communication-efficient ..." -> "FedAvg"
    short = t[:40].rsplit(" ", 1)[0] if len(t) > 40 else t
    return short if len(short.split()) >= 3 or _distinctive(short) else None


def _distinctive(name: str) -> bool:
    """A single common word ('Decentralized') must not count as citing a source;
    multi-word phrases and coined names (ResQ, FedAvg, YOLOv8, edge-ai-kg) do."""
    if len(name.split()) >= 2:
        return True
    return any(c.isdigit() for c in name) or "-" in name or "_" in name or any(c.isupper() for c in name[1:])


def grounding_terms(db: Session, project_id, limit: int = 80) -> list[str]:
    """Names a grounded report should mention: repo/dataset names and paper/patent title heads."""
    terms: list[str] = []
    terms += [r.repo_name for r in db.query(GithubRepo.repo_name).filter(GithubRepo.project_id == project_id).limit(25)]
    terms += [d.name.split("/")[-1] for d in db.query(Dataset.name).filter(Dataset.project_id == project_id).limit(20)]
    for model, col in ((Paper, Paper.title), (CitationRecord, CitationRecord.paper_title),
                       (Patent, Patent.title), (TrendSignal, TrendSignal.title)):
        terms += [_short_name(v) for (v,) in db.query(col).filter(model.project_id == project_id).limit(25)]
    seen, out = set(), []
    for t in terms:
        k = (t or "").strip().lower()
        if len(k) >= 4 and k not in seen:
            seen.add(k)
            out.append(t.strip())
    return out[:limit]


def evidence_digest(db: Session, project_id, max_chars: int = 3000) -> str:
    """Compact list of the strongest collected evidence, by name.

    Downstream stages (gap, novelty, patent opportunity, report) otherwise see only
    earlier LLM summaries, which leaves them nothing concrete to cite and pushes
    them to copy or generalise. With this they can name the actual sources.
    """
    lines = ["KEY EVIDENCE (cite these by name where relevant):"]
    for c in (db.query(CitationRecord).filter(CitationRecord.project_id == project_id)
              .order_by(CitationRecord.citation_count.desc().nullslast()).limit(6)):
        lines.append(f"- Paper: {c.paper_title} ({c.year}, {c.citation_count or 0} citations)")
    for p in db.query(Paper).filter(Paper.project_id == project_id).order_by(Paper.year.desc().nullslast()).limit(6):
        lines.append(f"- Paper: {p.title} ({p.year})")
    for r in (db.query(GithubRepo).filter(GithubRepo.project_id == project_id)
              .order_by(GithubRepo.stars.desc().nullslast()).limit(5)):
        lines.append(f"- Repository: {r.repo_name} ({r.stars} stars): {(r.description or '')[:90]}")
    for pat in (db.query(Patent).filter(Patent.project_id == project_id, Patent.is_verified == True)  # noqa: E712
                .order_by(Patent.relevance_score.desc().nullslast()).limit(5)):
        lines.append(f"- Patent {pat.patent_number}: {pat.title} ({pat.assignee or 'unknown assignee'})")
    for d in db.query(Dataset).filter(Dataset.project_id == project_id).limit(4):
        lines.append(f"- Dataset: {d.name}")
    out = ""
    for line in lines:
        if len(out) + len(line) > max_chars:
            break
        out += line + "\n"
    return out


def _upstream_texts(db: Session, project_id, stage: str) -> list[str]:
    from app.models.fusion_report_v2 import FusionReportV2
    from app.models.novelty_report import NoveltyReport
    from app.models.patent_opportunity import PatentOpportunity
    from app.models.research_gap_v2 import ResearchGapReportV2

    chain = [("fusion", FusionReportV2), ("gap", ResearchGapReportV2), ("novelty", NoveltyReport),
             ("patent_opportunity", PatentOpportunity)]
    names = [n for n, _ in chain]
    upto = names.index(stage) if stage in names else len(chain)
    texts = []
    for _, model in chain[:upto]:
        row = (db.query(model).filter(model.project_id == project_id)
               .order_by(model.created_at.desc()).first())
        if row is None:
            continue
        for col in model.__table__.columns:
            val = getattr(row, col.name, None)
            if isinstance(val, str) and len(val) > 100 and col.name not in ("full_report", "topic"):
                texts.append(val)
    return texts


# ------------------------------------------------------------------ client-written synthesis
# In "client" mode the connected assistant (Claude, ChatGPT, ... via MCP) writes each report
# stage instead of AROS's own model. The services stay unchanged: run under
# client_synthesis("capture") they raise NeedsClientSynthesis with the exact prompt and quality
# spec; under client_synthesis("submit", sections=...) the submitted sections replace the model
# output, are held to the same standard, and the service stores them as usual.

_client_synthesis: contextvars.ContextVar[dict | None] = contextvars.ContextVar("aros_client_synthesis",
                                                                                 default=None)


class NeedsClientSynthesis(Exception):
    def __init__(self, stage: str, messages: list[dict], spec: SectionSpec):
        super().__init__(f"stage {stage} awaits client synthesis")
        self.stage, self.messages, self.spec = stage, messages, spec


class ClientSectionsRejected(Exception):
    def __init__(self, stage: str, quality):
        super().__init__(f"stage {stage}: submitted sections did not meet the quality standard")
        self.stage, self.quality = stage, quality


@contextmanager
def client_synthesis(action: str, sections: dict | None = None, model: str | None = None,
                     accept_degraded: bool = False):
    token = _client_synthesis.set({"action": action, "sections": sections or {}, "model": model,
                                   "accept_degraded": accept_degraded})
    try:
        yield
    finally:
        _client_synthesis.reset(token)


def _result_from_client(client: dict, spec: SectionSpec) -> StructuredResult:
    sections = normalize_sections(client["sections"] or {}, spec)
    quality = check_sections(sections, spec)
    label = f"client:{client.get('model') or 'assistant'}"
    raw = json.dumps(client["sections"], ensure_ascii=False)[:200000]
    return StructuredResult(sections, raw, label, 0, quality, 1,
                            [{"attempt": 1, "model": label, "score": quality.score, "errors": len(quality.errors)}])


def run_structured_stage(
    db: Session,
    project_id,
    messages: list[dict],
    *,
    stage: str,
    text_fields: list[str],
    number_fields: list[str] | None = None,
    confidence_field: str | None = None,
    short_fields: set[str] | None = None,
    min_grounding: int | None = None,
) -> StructuredResult:
    from app.services.deep_read import verified_findings

    s = get_settings()
    counts = evidence_counts(db, project_id)
    verified_ids = {f["id"] for _, f in verified_findings(db, project_id)}
    spec = SectionSpec(
        text_fields=text_fields,
        number_fields=number_fields or [],
        confidence_field=confidence_field,
        min_chars=s.min_section_chars,
        short_fields=short_fields or set(),
        grounding_terms=grounding_terms(db, project_id),
        min_grounding=s.min_grounding_refs if min_grounding is None else min_grounding,
        reference_texts=_upstream_texts(db, project_id, stage),
        # cited finding ids must be quote-verified (only checked when the run has readings)
        valid_finding_ids=verified_ids if verified_ids else None,
    )
    from app.services.deep_read import directions_digest, readings_digest

    budget = context_budget()
    readings = readings_digest(db, project_id, budget // 3)
    directions = directions_digest(db, project_id, budget // 6) if stage in (
        "novelty", "patent_opportunity", "report") else ""
    msgs = [dict(m) for m in messages]
    for m in msgs:
        if m["role"] == "user":
            m["content"] = strip_example_json(m["content"])
            if readings:  # what the sources themselves show works / fails / leaves open
                m["content"] += "\n" + readings + (
                    "\nGround your analysis in these verified findings: say what works and what does not "
                    "in existing work, citing finding ids (e.g. S3-L1) and paper titles.\n")
            if directions:
                m["content"] += "\n" + directions + "\n"
            if stage != "fusion":  # fusion already receives the full evidence context
                m["content"] += "\n" + evidence_digest(db, project_id) + (
                    "\nWrite NEW analysis for this stage. Do not repeat earlier reports verbatim; "
                    "build on them and cite the key evidence above by name.\n")
    from app.models.project import Project
    project = db.query(Project).filter(Project.id == project_id).first()
    section_context = f"RESEARCH TOPIC: {project.topic if project else ''}\n\n{evidence_digest(db, project_id, 4000)}"

    # Claim support: descriptive claims must rest on the evidence; numbers about the evidence base
    # must be ones this prompt supplied. Recorded so readers (and the eval) can audit them.
    from app.pipeline.claims import fact_numbers
    from app.services.evidence import claim_check_applies, make_claim_checker
    checked = claim_check_applies(stage)
    if checked:
        for m in msgs:
            if m["role"] == "user":
                m["content"] += (
                    "\nEVIDENCE STANDARD: every statement about the field or a paper must be backed by the "
                    "evidence above. Cite the verified finding ids (e.g. S3-L1) or the paper / repository "
                    "title it rests on, and keep it close to what the source says. Numbers about the evidence "
                    "base (counts, stars, citations) must be the ones given above. Sentences that are not "
                    "backed are sent back for revision.\n")
    supplied = fact_numbers(m["content"] for m in msgs if isinstance(m.get("content"), str))
    if checked:
        spec.claim_checker = make_claim_checker(db, project_id, stage, supplied)

    client = _client_synthesis.get()
    if client is not None and client["action"] == "capture":
        # Client-written mode: hand the exact prompt and standard to the caller instead of a model.
        raise NeedsClientSynthesis(stage, msgs, spec)
    if client is not None and client["action"] == "submit":
        result = _result_from_client(client, spec)
        if not result.quality.passed and not client.get("accept_degraded"):
            raise ClientSectionsRejected(stage, result.quality)
    else:
        result = generate_sections(msgs, spec, role="main", section_context=section_context)

    # Never let a model claim more confidence than the evidence base supports.
    if confidence_field:
        cap = evidence_confidence(counts)
        model_conf = result.sections.get(confidence_field)
        result.sections[confidence_field] = round(min(model_conf if model_conf is not None else cap, cap), 3)
        result.quality.metrics["confidence"] = {"model": model_conf, "evidence_cap": cap,
                                                "final": result.sections[confidence_field]}
    for f in spec.number_fields:  # storage expects numbers
        if result.sections.get(f) is None:
            result.sections[f] = 0.0
    result.quality.metrics["attempts"] = result.history
    if spec.claim_checker is not None:
        result.quality.metrics["supplied_numbers"] = sorted(supplied, key=lambda x: (len(x), x))[:3000]
    return result
