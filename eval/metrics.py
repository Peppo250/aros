"""Evaluation metrics for AROS (dependency-free, deterministic).

ROUGE-N / ROUGE-L follow Lin (2004); BLEU follows Papineni et al. (2002) with
add-one smoothing on higher-order n-gram precisions (Lin & Och 2004, "BLEU+1"),
which is the usual choice for sentence-level scores.

All text metrics lowercase and tokenize on alphanumeric runs.
"""
from __future__ import annotations

import math
import re
from collections import Counter

STOP = {
    "a", "an", "and", "are", "as", "at", "be", "by", "for", "from", "has", "in", "is", "it", "its", "of",
    "on", "or", "that", "the", "to", "was", "were", "will", "with", "this", "these", "those", "which",
}


def tokens(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", (text or "").lower())


def ngrams(toks: list[str], n: int) -> Counter:
    return Counter(tuple(toks[i:i + n]) for i in range(len(toks) - n + 1))


# ------------------------------------------------------------------ classification-style

def prf(tp: int, fp: int, fn: int, beta: float = 1.0) -> dict:
    """Precision, recall and F-beta. F2 (beta=2) weights recall 4x as much as precision."""
    p = tp / (tp + fp) if tp + fp else 0.0
    r = tp / (tp + fn) if tp + fn else 0.0
    b2 = beta * beta
    f = (1 + b2) * p * r / (b2 * p + r) if (b2 * p + r) else 0.0
    return {"precision": p, "recall": r, f"f{beta:g}": f}


def f_beta(p: float, r: float, beta: float) -> float:
    b2 = beta * beta
    return (1 + b2) * p * r / (b2 * p + r) if (b2 * p + r) else 0.0


# ------------------------------------------------------------------ ROUGE

def rouge_n(candidate: str, reference: str, n: int = 1) -> dict:
    c, r = ngrams(tokens(candidate), n), ngrams(tokens(reference), n)
    overlap = sum((c & r).values())
    p = overlap / sum(c.values()) if c else 0.0
    rec = overlap / sum(r.values()) if r else 0.0
    f = 2 * p * rec / (p + rec) if p + rec else 0.0
    return {"precision": p, "recall": rec, "f1": f}


def _lcs_len(a: list[str], b: list[str]) -> int:
    if not a or not b:
        return 0
    prev = [0] * (len(b) + 1)
    for x in a:
        cur = [0]
        for j, y in enumerate(b, 1):
            cur.append(prev[j - 1] + 1 if x == y else max(prev[j], cur[j - 1]))
        prev = cur
    return prev[-1]


def rouge_l(candidate: str, reference: str) -> dict:
    c, r = tokens(candidate), tokens(reference)
    lcs = _lcs_len(c, r)
    p = lcs / len(c) if c else 0.0
    rec = lcs / len(r) if r else 0.0
    f = 2 * p * rec / (p + rec) if p + rec else 0.0
    return {"precision": p, "recall": rec, "f1": f}


# ------------------------------------------------------------------ BLEU

def bleu(candidate: str, references: list[str], max_n: int = 4, smooth: bool = True) -> float:
    cand = tokens(candidate)
    if not cand:
        return 0.0
    refs = [tokens(r) for r in references if r]
    if not refs:
        return 0.0
    log_p = 0.0
    for n in range(1, max_n + 1):
        c = ngrams(cand, n)
        max_ref: Counter = Counter()
        for r in refs:
            max_ref |= ngrams(r, n)
        clipped = sum(min(cnt, max_ref[g]) for g, cnt in c.items())
        total = max(sum(c.values()), 0)
        if smooth and n > 1:
            p_n = (clipped + 1) / (total + 1)
        else:
            p_n = clipped / total if total else 0.0
        if p_n == 0:
            return 0.0
        log_p += math.log(p_n) / max_n
    # brevity penalty against the closest reference length
    ref_len = min((len(r) for r in refs), key=lambda L: (abs(L - len(cand)), L))
    bp = 1.0 if len(cand) > ref_len else math.exp(1 - ref_len / len(cand))
    return bp * math.exp(log_p)


# ------------------------------------------------------------------ grounding / support

def sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?])\s+|\n+", text or "")
    return [p.strip(" -*•") for p in parts if len(tokens(p)) >= 6]


def support_scores(report_text: str, evidence_docs: list[str]) -> dict:
    """How much of the report is lexically supported by the collected evidence.

    For every report sentence, take the best ROUGE-1 / ROUGE-2 precision and BLEU
    against any single evidence document; average over sentences. High values mean
    the report's content words and phrases come from the sources (faithfulness
    proxy); near-zero means content not traceable to any source.
    """
    docs = [d for d in evidence_docs if d and len(tokens(d)) >= 5]
    sents = sentences(report_text)
    if not sents or not docs:
        return {"rouge1_precision": 0.0, "rouge2_precision": 0.0, "rougeL_precision": 0.0,
                "bleu": 0.0, "supported_sentence_ratio": 0.0, "sentences": len(sents)}
    doc_tokens = [tokens(d) for d in docs]
    doc_uni = [set(t) - STOP for t in doc_tokens]
    r1s, r2s, rls, bleus, supported = [], [], [], [], 0
    for s in sents:
        st = tokens(s)
        content = set(st) - STOP
        # shortlist the 5 docs with most content-word overlap, then score exactly
        ranked = sorted(range(len(docs)), key=lambda i: len(content & doc_uni[i]), reverse=True)[:5]
        best_r1 = max(rouge_n(s, docs[i], 1)["precision"] for i in ranked)
        best_r2 = max(rouge_n(s, docs[i], 2)["precision"] for i in ranked)
        best_rl = max(_lcs_len(st, doc_tokens[i][:600]) / len(st) for i in ranked)
        r1s.append(best_r1)
        r2s.append(best_r2)
        rls.append(best_rl)
        # References are *sentences* of the best-matching sources: BLEU's brevity
        # penalty assumes references of comparable length, and scoring a 25-token
        # sentence against 200-token abstracts would multiply it by ~e^-7.
        ref_sents = [x for i in ranked for x in sentences(docs[i])] or [docs[i] for i in ranked]
        bleus.append(bleu(s, ref_sents))
        if best_r2 >= 0.2:  # at least a fifth of its bigrams appear in one source
            supported += 1
    n = len(sents)
    return {"rouge1_precision": sum(r1s) / n, "rouge2_precision": sum(r2s) / n,
            "rougeL_precision": sum(rls) / n, "bleu": sum(bleus) / n,
            "supported_sentence_ratio": supported / n, "sentences": n}


# ------------------------------------------------------------------ title matching / citations

def norm_title(t: str) -> str:
    return " ".join(tokens(t))


def title_match(a: str, b: str, threshold: float = 0.8) -> bool:
    """Fuzzy title equality: containment or token-Jaccard >= threshold."""
    na, nb = norm_title(a), norm_title(b)
    if not na or not nb:
        return False
    if len(na) >= 15 and (na in nb or nb in na):
        return True
    ta, tb = set(na.split()), set(nb.split())
    return len(ta & tb) / len(ta | tb) >= threshold


# A quote must open at a word boundary (start, space or bracket) and close before
# whitespace/punctuation, so apostrophes ("the field's ... like 'X'") are not read as quotes.
QUOTED = re.compile(r"(?:^|(?<=[\s(\[]))[\"“'‘]([^\"”'’\n]{12,200}?)[\"”'’](?=[\s,.;:!?)\]]|$)")
PATENT_NO = re.compile(r"\b(?:US|EP|WO|CN|JP|KR|DE)\s?\d{5,}[A-Z]?\d?\b")


def extract_citations(text: str) -> dict:
    """Things a report presents as specific sources: quoted titles and patent numbers."""
    # Titles are capitalized; an all-lowercase quoted phrase ("diffusion for image generation")
    # is a term being quoted, not a source being cited.
    quoted = [q.strip() for q in QUOTED.findall(text or "")
              if len(tokens(q)) >= 3 and any(ch.isupper() for ch in q)]
    patents = sorted(set(p.replace(" ", "") for p in PATENT_NO.findall(text or "")))
    return {"titles": list(dict.fromkeys(quoted)), "patent_numbers": patents}


def citation_precision(report_text: str, evidence_titles: list[str], evidence_ids: list[str]) -> dict:
    cites = extract_citations(report_text)
    ids = {i.replace(" ", "").upper() for i in evidence_ids if i}
    verified, unverified = [], []
    for t in cites["titles"]:
        (verified if any(title_match(t, e, 0.6) or norm_title(t) in norm_title(e)
                         for e in evidence_titles) else unverified).append(t)
    for p in cites["patent_numbers"]:
        (verified if p.upper() in ids or any(p.upper() in i for i in ids) else unverified).append(p)
    total = len(verified) + len(unverified)
    return {"cited": total, "verified": len(verified),
            "precision": (len(verified) / total) if total else None,
            "unverified_examples": unverified[:10]}


# ------------------------------------------------------------------ semantic support (embeddings)

def embed(texts: list[str], batch: int = 64) -> list[list[float]]:
    """Embeddings from a local Ollama model (EVAL_EMBED_URL / EVAL_EMBED_MODEL)."""
    import os

    import httpx
    url = os.getenv("EVAL_EMBED_URL", "http://localhost:11434/api/embed")
    model = os.getenv("EVAL_EMBED_MODEL", "nomic-embed-text")
    out: list[list[float]] = []
    for i in range(0, len(texts), batch):
        r = httpx.post(url, json={"model": model, "input": texts[i:i + batch]}, timeout=300)
        r.raise_for_status()
        out.extend(r.json()["embeddings"])
    return out


def _unit(v: list[float]) -> list[float]:
    n = math.sqrt(sum(x * x for x in v)) or 1.0
    return [x / n for x in v]


def max_similarities(queries: list[list[float]], pool: list[list[float]]) -> list[float]:
    """For each query vector, the highest cosine similarity to any pool vector."""
    pool_u = [_unit(p) for p in pool]
    out = []
    for q in queries:
        qu = _unit(q)
        out.append(max((sum(a * b for a, b in zip(qu, p)) for p in pool_u), default=0.0))
    return out


def best_threshold(pos: list[float], neg: list[float]) -> dict:
    """Threshold maximising balanced accuracy, with the ROC AUC, for calibration pairs."""
    pairs = sorted([(s, 1) for s in pos] + [(s, 0) for s in neg])
    best = {"threshold": 0.5, "balanced_accuracy": 0.0}
    for t in sorted({s for s, _ in pairs}):
        tpr = sum(1 for s in pos if s >= t) / len(pos)
        tnr = sum(1 for s in neg if s < t) / len(neg)
        if (tpr + tnr) / 2 > best["balanced_accuracy"]:
            best = {"threshold": round(t, 4), "balanced_accuracy": round((tpr + tnr) / 2, 4),
                    "tpr": round(tpr, 4), "tnr": round(tnr, 4)}
    auc = sum((1.0 if p > n else 0.5 if p == n else 0.0) for p in pos for n in neg) / (len(pos) * len(neg))
    return {**best, "auc": round(auc, 4), "positives": len(pos), "negatives": len(neg)}


FINDING_ID = re.compile(r"\bS\d{1,2}-[WLQ]\d{1,2}\b")


def finding_id_citations(text: str, valid_ids: set[str]) -> dict:
    """Finding ids (e.g. S3-L1) cited in a report must refer to verified findings.

    AROS findings carry verbatim quotes checked against the paper, so a valid id is a
    citation that is traceable to the source text; an unknown id is a fabricated reference.
    """
    cited = set(FINDING_ID.findall(text or ""))
    valid = cited & valid_ids
    return {"cited": len(cited), "valid": len(valid),
            "precision": (len(valid) / len(cited)) if cited else None,
            "invalid_examples": sorted(cited - valid_ids)[:10]}


def concept_coverage(text: str, concepts: list[str]) -> dict:
    """Share of gold key concepts the report mentions (any listed alias counts)."""
    low = " " + " ".join(tokens(text)) + " "
    hit = []
    for c in concepts:
        aliases = [a.strip() for a in c.split("|")]
        if any(f" {' '.join(tokens(a))} " in low for a in aliases):
            hit.append(aliases[0])
    return {"covered": len(hit), "total": len(concepts),
            "recall": len(hit) / len(concepts) if concepts else None, "hits": hit}


def percentile(values: list[float], q: float) -> float | None:
    v = sorted(x for x in values if x is not None)
    if not v:
        return None
    k = (len(v) - 1) * q
    f, c = math.floor(k), math.ceil(k)
    return v[f] if f == c else v[f] + (v[c] - v[f]) * (k - f)
