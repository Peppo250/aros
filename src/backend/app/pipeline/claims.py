"""Claim-level support: is each sentence of a dossier backed by what AROS collected?

Sentences fall into three kinds, checked differently:

* **claim**: says something about the field or a paper. Supported when its meaning matches some
  evidence (an abstract/description sentence or a verified quote) above a calibrated embedding
  similarity, or matches the findings it cites (S3-L1 ...), taken one by one or together, since
  a sentence citing four findings usually summarises all four.
* **meta**: describes AROS's own evidence base ("the graph has 78 nodes", "FATE has 6,110
  stars", "S11 was abstract-only"). These cannot be found in any paper, so they are checked
  exactly instead: every number must be one AROS supplied (counts, stars, citations, years).
* **assessment**: AROS's own judgement (novelty score, confidence, what to prioritise, what is
  needed). Not a claim about the literature; judged elsewhere (direction traceability, scores).

Shared by the pipeline (quality gate on fusion/report) and eval/run_eval.py (the metric), so the
standard and its measurement agree. Pure functions: embeddings are passed in.
"""
from __future__ import annotations

import math
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field

FINDING_ID = re.compile(r"\bS\d{1,2}-[WLQ]\d{1,2}\b")
_TOKEN = re.compile(r"[a-z0-9]+")
_ABBREV = re.compile(r"\b(e\.g|i\.e|et al|vs|cf|approx|fig|eq|no)\.", re.I)
_NUMBER = re.compile(r"(?<![\w.])\d{1,3}(?:,\d{3})+(?:\.\d+)?|(?<![\w.])\d+(?:\.\d+)?")

META = re.compile(
    r"\b(knowledge graph|the graph|graph (has|holds|contains|lists)|nodes?\b|relationships\b|"
    r"this (dossier|run|evidence|analysis)|the evidence (base|here|set)|evidence (here|base)|"
    r"(were|was) (collected|read|found|supplied|retrieved)|read in (full|depth)|abstract[- ]only|"
    r"read papers?|the read (set|papers?)|in this run|no patents?|zero patents?|patent nodes?|"
    r"dataset nodes?|trend (items|signals)|\d[\d,]* stars|citation counts?|cited by \d|"
    r"most[- ]connected|average overlap|verified findings?|finding ids?|"
    r"the evidence (has|holds|contains|includes|lacks|shows no))\b", re.I)
ASSESSMENT = re.compile(
    r"\b(novelty (is|score|was)|overall novelty|confidence (is|was|in)|opportunit|recommend|"
    r"we suggest|should\b|is needed|are needed|would be needed|needs? (a|an) |provisional|"
    r"cannot be (claimed|concluded|made|drawn)|not possible|priorit|best (opening|bet)|"
    r"worth (pursuing|testing))", re.I)


def tokens(text: str) -> list[str]:
    return _TOKEN.findall((text or "").lower())


def sentences(text: str) -> list[str]:
    """Sentence split that does not break on e.g. / i.e. / et al.; drops fragments < 6 words."""
    protected = _ABBREV.sub(lambda m: m.group(0)[:-1] + "․", text or "")
    parts = re.split(r"(?<=[.!?])\s+|\n+", protected)
    out = []
    for p in parts:
        p = p.replace("․", ".").strip(" -*•")
        if len(tokens(p)) >= 6:
            out.append(p)
    return out


def numbers(text: str) -> set[str]:
    """Numbers stated in a sentence (finding ids and years-in-ids excluded), normalised."""
    text = FINDING_ID.sub(" ", text or "")
    out = set()
    for m in _NUMBER.findall(text):
        v = m.replace(",", "")
        out.add(v.rstrip("0").rstrip(".") if "." in v else v)
    return out


def fact_numbers(texts: Iterable[str], values: Iterable = ()) -> set[str]:
    """All numbers AROS supplied: from prompt/evidence text and from structured values."""
    out: set[str] = set()
    for t in texts:
        out |= numbers(t)
    for v in values:
        if isinstance(v, bool) or v is None:
            continue
        if isinstance(v, (int, float)):
            out |= numbers(f"{v:.0f}" if float(v).is_integer() else f"{v}")
    return out


def classify(sentence: str) -> str:
    if META.search(sentence):
        return "meta"
    if ASSESSMENT.search(sentence) and not FINDING_ID.search(sentence):
        return "assessment"
    return "claim"


def _unit(v: list[float]) -> list[float]:
    n = math.sqrt(sum(x * x for x in v)) or 1.0
    return [x / n for x in v]


def _cos(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b))


@dataclass
class SentenceVerdict:
    section: str
    text: str
    kind: str
    supported: bool | None          # None: not checked (assessment, meta without numbers)
    similarity: float | None = None
    reason: str = ""


@dataclass
class SupportReport:
    verdicts: list[SentenceVerdict] = field(default_factory=list)

    def of(self, kind: str) -> list[SentenceVerdict]:
        return [v for v in self.verdicts if v.kind == kind]

    @property
    def claim_support(self) -> float | None:
        c = self.of("claim")
        return sum(1 for v in c if v.supported) / len(c) if c else None

    @property
    def meta_accuracy(self) -> float | None:
        m = [v for v in self.of("meta") if v.supported is not None]
        return sum(1 for v in m if v.supported) / len(m) if m else None

    def summary(self) -> dict:
        return {"sentences": len(self.verdicts), "claims": len(self.of("claim")),
                "meta": len(self.of("meta")), "assessments": len(self.of("assessment")),
                "claim_support": self.claim_support, "meta_accuracy": self.meta_accuracy,
                "unsupported_claims": [v.text[:200] for v in self.of("claim") if not v.supported][:10],
                "unverified_numbers": [v.reason for v in self.of("meta") if v.supported is False][:10]}


def check_support(sections: dict[str, str], *, pool: list[str], findings: dict[str, str],
                  facts: set[str], embed: Callable[[list[str]], list[list[float]]],
                  threshold: float, pool_vectors: list[list[float]] | None = None) -> SupportReport:
    """Classify and check every sentence of `sections`.

    pool: evidence sentences (abstracts, descriptions, verified quotes). findings: verified
    finding id -> "claim quote" text. facts: numbers AROS supplied. pool_vectors: precomputed
    embeddings of `pool` (optional cache).
    """
    report = SupportReport()
    items = [(sec, s) for sec, text in sections.items() for s in sentences(text)]
    claims = []
    for sec, s in items:
        kind = classify(s)
        if kind == "assessment":
            report.verdicts.append(SentenceVerdict(sec, s, kind, None))
        elif kind == "meta":
            nums = numbers(s)
            bad = sorted(n for n in nums if n not in facts)
            report.verdicts.append(SentenceVerdict(
                sec, s, kind, (not bad) if nums else None,
                reason=f"{', '.join(bad)} not in the evidence AROS supplied: \"{s[:120]}\"" if bad else ""))
        else:
            v = SentenceVerdict(sec, s, kind, False)
            report.verdicts.append(v)
            claims.append(v)
    if not claims or not (pool or findings):
        for v in claims:
            v.supported, v.reason = (False, "no evidence to compare with") if not (pool or findings) else (True, "")
        return report

    texts = [v.text for v in claims]
    cited = [[findings[i] for i in dict.fromkeys(FINDING_ID.findall(t)) if i in findings] for t in texts]
    combos = [" ".join(c) for c in cited if len(c) > 1]
    singles = sorted({f for c in cited for f in c})
    vecs = [_unit(x) for x in embed(texts + singles + combos)] if texts else []
    sent_v = vecs[:len(texts)]
    single_v = dict(zip(singles, vecs[len(texts):len(texts) + len(singles)]))
    combo_v = iter(vecs[len(texts) + len(singles):])
    pool_v = [_unit(x) for x in (pool_vectors if pool_vectors is not None else embed(pool))] if pool else []

    for v, sv, cf in zip(claims, sent_v, cited):
        ids = FINDING_ID.findall(v.text)
        if ids and len(cf) == len(set(ids)) and len(tokens(FINDING_ID.sub(" ", v.text))) < 8:
            # a label plus verified finding ids ("Benchmark rigor: S4-L3 and S15-L2."): the content
            # is the cited findings themselves, which are quote-verified
            v.similarity, v.supported, v.reason = None, True, "citation list"
            continue
        best = max((_cos(sv, p) for p in pool_v), default=0.0)
        via = "evidence"
        for f in cf:
            s = _cos(sv, single_v[f])
            if s > best:
                best, via = s, "cited finding"
        if len(cf) > 1:
            s = _cos(sv, next(combo_v))
            if s > best:
                best, via = s, "cited findings together"
        v.similarity = round(best, 4)
        v.supported = best >= threshold
        v.reason = via if v.supported else f"best match {best:.2f} < {threshold:.2f}"
    return report
