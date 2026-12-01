"""AROS quality standards, as code.

Pure functions (no DB / network) so they are unit-testable and reusable by
both the LLM repair loop and the pipeline's quality gates.
Thresholds come from Settings; see docs/quality_standards.md.
"""
from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field

STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "by", "for", "from", "has", "in", "is", "it",
    "its", "of", "on", "or", "that", "the", "to", "was", "were", "will", "with", "this", "our",
    "using", "based", "via", "into", "over", "under", "towards", "toward", "new", "novel",
}

# Text a model echoes back when it copies the prompt template instead of answering.
PLACEHOLDER_PATTERNS = [
    r"^\s*(detailed (analysis|reasoning)|reasoning|analysis)\s*\.{2,}\s*$",
    r"^\s*(n/?a|none|null|tbd|todo|\.\.\.|-)\s*\.?\s*$",
    r"\blorem ipsum\b",
    r"\[insert[^\]]*\]",
]
LEAK_PATTERNS = [r"<think>", r"</think>", r"^\s*\{\s*\"", r"as an ai language model"]


@dataclass
class Issue:
    level: str  # "error" | "warn"
    code: str
    message: str
    field: str | None = None

    def as_dict(self) -> dict:
        return {"level": self.level, "code": self.code, "message": self.message, "field": self.field}


@dataclass
class QualityReport:
    issues: list[Issue] = field(default_factory=list)
    metrics: dict = field(default_factory=dict)

    @property
    def errors(self) -> list[Issue]:
        return [i for i in self.issues if i.level == "error"]

    @property
    def passed(self) -> bool:
        return not self.errors

    @property
    def score(self) -> int:
        """0-100: each error costs 15, each warning 5."""
        penalty = 15 * len(self.errors) + 5 * (len(self.issues) - len(self.errors))
        return max(0, 100 - penalty)

    def add(self, level: str, code: str, message: str, field_name: str | None = None) -> None:
        self.issues.append(Issue(level, code, message, field_name))

    def as_dict(self) -> dict:
        return {
            "passed": self.passed,
            "score": self.score,
            "issues": [i.as_dict() for i in self.issues],
            "metrics": self.metrics,
        }

    def feedback(self) -> str:
        """Human-readable list of problems, used as an LLM repair prompt."""
        return "\n".join(f"- {i.field + ': ' if i.field else ''}{i.message}" for i in self.issues)


# ---------------------------------------------------------------- relevance

def keywords(text: str) -> set[str]:
    words = re.findall(r"[a-z0-9][a-z0-9\-]+", (text or "").lower())
    return {w for w in words if w not in STOPWORDS and len(w) > 1}


def stem(word: str) -> str:
    """Tiny inflection stemmer: networks->network, images->image, processes->process,
    studies->study, learned/learning->learn. Deliberately not a prefix match, so 'graphics'
    does not count as 'graph' and 'paint' does not count as 'ai'."""
    w = word
    if len(w) > 4 and w.endswith("ies"):
        w = w[:-3] + "y"
    elif len(w) > 4 and w.endswith("es") and w[:-2].endswith(("ss", "x", "ch", "sh")):
        w = w[:-2]
    elif len(w) > 3 and w.endswith("s") and not w.endswith(("ss", "us", "is")):
        w = w[:-1]
    for suffix in ("ing", "ed"):
        if len(w) > len(suffix) + 3 and w.endswith(suffix):
            w = w[: -len(suffix)]
            break
    return w


def topic_relevance(text: str, topic: str) -> float:
    """Fraction of the topic's keywords present in ``text`` (0-1), comparing stems.

    Hyphenated topic terms ("retrieval-augmented") also count when all their parts appear.
    """
    topic_kws = keywords(topic)
    if not topic_kws:
        return 0.0
    words = keywords(text)
    stems = {stem(w) for w in words}
    parts = {stem(p) for w in words for p in w.split("-") if p}
    hits = 0
    for kw in topic_kws:
        if stem(kw) in stems or (("-" in kw) and all(stem(p) in parts for p in kw.split("-") if p)):
            hits += 1
    return hits / len(topic_kws)


# ---------------------------------------------------------------- evidence gate

def strict_relevance(topic: str) -> float:
    """Relevance bar for canonical works and sources that will be *read*, not just listed.

    A share-of-keywords bar lets generic, highly cited work through on short topics (for
    "federated learning", matching only "learning" is 50%). Require all keywords for 1-2 word
    topics and all but one for longer ones.
    """
    n = len(keywords(topic))
    return 1.0 if n <= 2 else round(1 - 1 / n, 3)


def is_on_topic_work(title: str, text: str, topic: str) -> bool:
    """Canonical-work test: strict keyword coverage in title+abstract AND at least half the topic
    keywords in the title. Abstracts of massively cited general papers often mention the topic's
    words in passing (LeCun et al. 1998 mentions "graph transformer networks"); titles do not."""
    return (topic_relevance(f"{title} {text}", topic) >= strict_relevance(topic)
            and topic_relevance(title, topic) >= 0.5)


@dataclass
class EvidenceSpec:
    min_total: int = 8
    min_relevance_ratio: float = 0.5
    relevance_threshold: float = 0.5  # an item is "relevant" if it covers >= half of topic keywords


def check_evidence(counts: dict[str, int], texts: list[str], topic: str, spec: EvidenceSpec) -> QualityReport:
    """Gate between collection and analysis: is there enough on-topic evidence?"""
    report = QualityReport()
    total = sum(counts.values())
    relevant = sum(1 for t in texts if topic_relevance(t, topic) >= spec.relevance_threshold)
    ratio = relevant / len(texts) if texts else 0.0
    report.metrics = {
        "counts": counts,
        "total": total,
        "relevance_sampled": len(texts),
        "relevant_items": relevant,
        "relevance_ratio": round(ratio, 3),
        "sources_with_data": sum(1 for v in counts.values() if v),
    }
    if total < spec.min_total:
        report.add("error", "insufficient_evidence",
                   f"only {total} evidence items collected (minimum {spec.min_total}); "
                   "refusing to synthesize a report from too little data")
    if texts and ratio < spec.min_relevance_ratio:
        report.add("warn", "low_relevance",
                   f"only {ratio:.0%} of collected items mention the topic's key terms "
                   f"(standard: >= {spec.min_relevance_ratio:.0%})")
    for source, n in counts.items():
        if n == 0:
            report.add("warn", "empty_source", f"source '{source}' returned no items", source)
    return report


# ---------------------------------------------------------------- LLM section gate

@dataclass
class SectionSpec:
    text_fields: list[str]
    number_fields: list[str] = field(default_factory=list)  # 0-100 scores
    confidence_field: str | None = None  # 0-1
    min_chars: int = 150
    short_fields: set[str] = field(default_factory=set)  # allowed to be brief (>= 40 chars)
    grounding_terms: list[str] = field(default_factory=list)  # evidence names the output should cite
    min_grounding: int = 0
    reference_texts: list[str] = field(default_factory=list)  # upstream stage outputs that must not be copied
    # Finding ids (S3-L1) the output may cite: only quote-verified findings. None = not checked.
    valid_finding_ids: set[str] | None = None
    # Optional extra check (claim support, see app/services/evidence.py): sections ->
    # ([(level, code, message, field)], metrics). Kept as a hook so this module needs no embeddings.
    claim_checker: Callable[[dict], tuple[list[tuple], dict]] | None = None


def check_sections(sections: dict, spec: SectionSpec) -> QualityReport:
    report = QualityReport()
    lengths = {}
    for f in spec.text_fields:
        val = (sections.get(f) or "").strip()
        lengths[f] = len(val)
        floor = 40 if f in spec.short_fields else spec.min_chars
        if not val:
            report.add("error", "missing_section", "section is missing or empty", f)
            continue
        if any(re.search(p, val, re.IGNORECASE | re.MULTILINE) for p in PLACEHOLDER_PATTERNS):
            report.add("error", "placeholder", "section is template filler, not an answer", f)
            continue
        if any(re.search(p, val, re.IGNORECASE | re.MULTILINE) for p in LEAK_PATTERNS):
            report.add("error", "leak", "section contains leaked reasoning or raw JSON", f)
        if len(val) < floor:
            report.add("warn", "too_short", f"section has {len(val)} chars (standard: >= {floor})", f)

    for f in spec.number_fields:
        v = sections.get(f)
        if not isinstance(v, (int, float)) or not 0 <= v <= 100:
            report.add("error", "score_range", f"score {v!r} must be a number in 0-100", f)
        elif v == 0:
            report.add("warn", "score_zero", "score is 0 (often a parsing default)", f)

    if spec.confidence_field:
        v = sections.get(spec.confidence_field)
        if not isinstance(v, (int, float)) or not 0 <= v <= 1:
            report.add("warn", "confidence_range", f"confidence {v!r} must be in 0-1", spec.confidence_field)

    # Near-duplicate sections signal a model padding its answer.
    seen: dict[str, str] = {}
    for f in spec.text_fields:
        key = re.sub(r"\W+", " ", (sections.get(f) or "").lower()).strip()[:200]
        if len(key) > 60 and key in seen:
            report.add("error", "duplicate", f"duplicates section '{seen[key]}'; each section needs its own content", f)
        elif key:
            seen[key] = f

    if spec.valid_finding_ids is not None:
        for f in spec.text_fields:
            cited = set(re.findall(r"\bS\d{1,2}-[WLQ]\d{1,2}\b", sections.get(f) or ""))
            bad = sorted(cited - spec.valid_finding_ids)
            if bad:
                report.add("error", "invalid_reference",
                           f"cites finding ids that are unknown or were not verified against the paper: "
                           f"{', '.join(bad[:8])}; cite only listed, verified findings", f)

    if spec.reference_texts:
        refs = [_norm(t) for t in spec.reference_texts if t]
        for f in spec.text_fields:
            body = _norm(sections.get(f) or "")
            probe = body[:150]
            if len(probe) >= 100 and any(probe in r for r in refs):
                report.add("error", "copied", "copied verbatim from an earlier stage; synthesize new analysis "
                           "for this section instead of repeating previous output", f)

    grounded = []
    if spec.grounding_terms and spec.min_grounding:
        body = " ".join(str(sections.get(f) or "") for f in spec.text_fields).lower()
        for term in spec.grounding_terms:
            t = (term or "").strip().lower()
            if len(t) >= 4 and t in body:
                grounded.append(term)
        if len(grounded) < spec.min_grounding:
            report.add("error" if not grounded else "warn", "ungrounded",
                       f"cites {len(grounded)} specific evidence items by name "
                       f"(standard: >= {spec.min_grounding}); name actual papers, repos, patents or datasets")
    report.metrics = {"section_chars": lengths, "grounded_refs": len(grounded), "grounded_examples": grounded[:10]}
    if spec.claim_checker is not None:
        extra, metrics = spec.claim_checker(sections)
        for level, code, message, fld in extra:
            report.add(level, code, message, fld)
        report.metrics.update(metrics)
    return report


def _norm(text: str) -> str:
    return re.sub(r"\W+", " ", (text or "").lower()).strip()


def evidence_confidence(counts: dict[str, int]) -> float:
    """Deterministic confidence from evidence coverage (0-1).

    Breadth (how many independent sources returned data) and depth (volume,
    saturating at ~20 per source). Used to cap the model's self-reported
    confidence so a thin evidence base can never yield a confident report.
    """
    if not counts:
        return 0.0
    breadth = sum(1 for v in counts.values() if v) / len(counts)
    depth = sum(min(v, 20) / 20 for v in counts.values()) / len(counts)
    return round(0.5 * breadth + 0.5 * depth, 3)
