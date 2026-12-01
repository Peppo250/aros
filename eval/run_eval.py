"""AROS end-to-end evaluation.

Runs real research jobs through the public API, then scores retrieval,
faithfulness, synthesis, quality-gate, performance and reliability metrics and
checks them against eval/thresholds.json.

    python eval/run_eval.py                         # all gold topics, 1 run each
    python eval/run_eval.py --topics rag gnn --runs 2
    python eval/run_eval.py --score run_id=topic_id ... # re-score finished runs, no new runs

Outputs eval/results/<timestamp>/{metrics.json, report.md, runs/<run_id>.json}.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import statistics
import sys
import time
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent))
import metrics as M  # noqa: E402

ROOT = Path(__file__).resolve().parent
LLM_STAGES = ["fusion", "gap", "novelty", "patent_opportunity", "report"]
COLLECTORS = ["papers", "github", "patents", "datasets", "trends", "citations"]
LITERATURE = {"paper", "citation"}


class Api:
    def __init__(self, base: str, key: str | None):
        self.base = base.rstrip("/")
        self.headers = {"X-API-Key": key} if key else {}

    def get(self, path: str):
        r = httpx.get(self.base + path, headers=self.headers, timeout=60)
        r.raise_for_status()
        return r.json()

    def post(self, path: str, body: dict | None = None):
        r = httpx.post(self.base + path, json=body or {}, headers=self.headers, timeout=60)
        r.raise_for_status()
        return r.json()


# ------------------------------------------------------------------ running

def start_and_wait(api: Api, topic: str, timeout_min: float, log) -> tuple[str, float, str]:
    started = time.perf_counter()
    run_id = api.post("/research/start", {"topic": topic})["run_id"]
    log(f"  started {run_id} for {topic!r}")
    last = None
    while True:
        st = api.get(f"/research-runs/{run_id}")
        if st["status"] != last:
            log(f"    {st['status']} ({st['progress']}%)")
            last = st["status"]
        if st["status"] in ("completed", "failed"):
            return run_id, time.perf_counter() - started, st["status"]
        if time.perf_counter() - started > timeout_min * 60:
            return run_id, time.perf_counter() - started, "timeout"
        time.sleep(10)


# ------------------------------------------------------------------ scoring

def _load_claims():
    """The claim checker AROS itself uses (src/backend/app/pipeline/claims.py), loaded by path so
    the eval does not import the backend app."""
    import importlib.util
    path = ROOT.parent / "src" / "backend" / "app" / "pipeline" / "claims.py"
    spec = importlib.util.spec_from_file_location("aros_claims", path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["aros_claims"] = mod
    spec.loader.exec_module(mod)
    return mod


CLAIMS = _load_claims()


def _walk_numbers(obj, out: list) -> list:
    if isinstance(obj, dict):
        for v in obj.values():
            _walk_numbers(v, out)
    elif isinstance(obj, list):
        for v in obj:
            _walk_numbers(v, out)
    elif isinstance(obj, (int, float)) and not isinstance(obj, bool):
        out.append(obj)
    return out


def run_facts(run: dict, items: list[dict], readings: list[dict], verified: list[dict],
              quality: dict | None = None) -> set[str]:
    """Numbers AROS supplied about its evidence base: item metadata, per-type counts, stage
    summaries (graph nodes, coverage, ...), reading counts, and the numbers each writing prompt
    contained (recorded by the pipeline as quality_metrics.supplied_numbers)."""
    from collections import Counter
    vals: list = []
    supplied: set[str] = set()
    for st in (quality or {}).get("stages") or []:
        supplied |= set(((st.get("output") or {}).get("quality_metrics") or {}).get("supplied_numbers") or [])
    for i in items:
        vals += [i.get("year"), i.get("citation_count"), i.get("stars")]
    vals += list(Counter(i["type"] for i in items).values()) + [len(items)]
    for st in run.get("stages") or []:
        _walk_numbers(st.get("summary") or {}, vals)
    full = sum(1 for r in readings if r.get("status") == "full_text")
    vals += [len(readings), full, len(readings) - full, len(verified)]
    vals += list(Counter(f["kind"] for f in verified).values())
    texts = [f"{i.get('title') or ''} {i.get('text') or ''}" for i in items]
    return CLAIMS.fact_numbers(texts, vals) | supplied


def semantic_support(sections: dict[str, str], items: list[dict], verified: list[dict],
                     facts: set[str]) -> dict:
    """Claim-level faithfulness (see app/pipeline/claims.py), threshold from
    eval/semantic_calibration.json. Claims are compared by meaning with the evidence and with the
    findings they cite; statements about the evidence base are checked exactly against the run's
    facts; AROS's own assessments are counted but not scored."""
    cal_path = ROOT / "semantic_calibration.json"
    if not cal_path.exists():
        return {"semantic_support_ratio": None, "semantic_note": "run eval/calibrate_semantic.py first"}
    cal = json.loads(cal_path.read_text("utf-8"))
    pool = [s for i in items for s in M.sentences(f"{i.get('title') or ''}. {i.get('text') or ''}")]
    pool += [f["quote"] for f in verified]
    findings = {f["id"]: f"{f['claim']} {f['quote']}" for f in verified}
    try:
        rep = CLAIMS.check_support(sections, pool=pool, findings=findings, facts=facts,
                                   embed=M.embed, threshold=cal["threshold"])
    except Exception as e:  # noqa: BLE001 - embedding service unavailable
        return {"semantic_support_ratio": None, "semantic_note": f"embedding failed: {e}"}
    sm = rep.summary()
    return {"semantic_support_ratio": sm["claim_support"], "meta_number_accuracy": sm["meta_accuracy"],
            "semantic_threshold": cal["threshold"], "semantic_sentences": sm["sentences"],
            "semantic_claims": sm["claims"], "semantic_meta": sm["meta"],
            "semantic_assessments": sm["assessments"],
            "semantic_supported_via_citation": sum(1 for v in rep.of("claim")
                                                   if v.supported and v.reason.startswith("cited")),
            "unsupported_claim_examples": sm["unsupported_claims"],
            "unverified_number_examples": sm["unverified_numbers"]}


def _ts(value) -> float | None:
    if not value:
        return None
    try:
        return dt.datetime.fromisoformat(str(value).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def is_relevant(item: dict, gold: dict) -> bool:
    text = " ".join(M.tokens(f"{item.get('title') or ''} {item.get('text') or ''}"))
    padded = f" {text} "
    if f" {' '.join(M.tokens(gold['topic']))} " in padded:
        return True
    hits = sum(1 for t in gold["relevance_terms"] if f" {' '.join(M.tokens(t))} " in padded)
    return hits >= 2


def stage_texts(stage_reports: dict, stage: str) -> dict:
    return {k: v for k, v in (stage_reports.get(stage) or {}).items() if isinstance(v, str)}


def score_run(api: Api, run_id: str, gold: dict, wall_s: float | None) -> dict:
    run = api.get(f"/research-runs/{run_id}")
    quality = api.get(f"/research-runs/{run_id}/quality")
    ev = api.get(f"/research-runs/{run_id}/evidence")
    items = ev["items"]
    reports = ev["stage_reports"]
    stages = {s["name"]: s for s in quality["stages"]}

    # ---- retrieval
    lit = [i for i in items if i["type"] in LITERATURE]
    relevant_all = [i for i in items if is_relevant(i, gold)]
    relevant_lit = [i for i in lit if is_relevant(i, gold)]
    found, missed = [], []
    for w in gold["seminal_works"]:
        (found if any(M.title_match(w, i["title"] or "") for i in lit) else missed).append(w)
    precision_lit = len(relevant_lit) / len(lit) if lit else 0.0
    recall = len(found) / len(gold["seminal_works"]) if gold["seminal_works"] else None
    retrieval = {
        "items": len(items), "by_type": {t: sum(1 for i in items if i["type"] == t) for t in
                                         ("paper", "citation", "repository", "patent", "dataset", "trend")},
        "precision": precision_lit,
        "precision_all_sources": len(relevant_all) / len(items) if items else 0.0,
        "recall": recall,
        "f1": M.f_beta(precision_lit, recall, 1) if recall is not None else None,
        "f2": M.f_beta(precision_lit, recall, 2) if recall is not None else None,
        "seminal_found": found, "seminal_missed": missed,
    }

    # ---- faithfulness (final report + fusion vs evidence)
    evidence_docs = [f"{i.get('title') or ''}. {i.get('text') or ''}" for i in items]
    final = "\n".join(stage_texts(reports, "report").values())
    fusion = "\n".join(stage_texts(reports, "fusion").values())
    all_llm = "\n".join("\n".join(stage_texts(reports, s).values()) for s in LLM_STAGES)
    support = M.support_scores(final, evidence_docs)
    support_fusion = M.support_scores(fusion, evidence_docs)
    cites = M.citation_precision(all_llm, [i.get("title") or "" for i in items],
                                 [i.get("id") or "" for i in items if i["type"] == "patent"])
    faithfulness = {
        "report_rouge1_precision": support["rouge1_precision"],
        "report_rouge2_precision": support["rouge2_precision"],
        "report_rougeL_precision": support["rougeL_precision"],
        "report_bleu": support["bleu"],
        "supported_sentence_ratio": support["supported_sentence_ratio"],
        "fusion_rouge2_precision": support_fusion["rouge2_precision"],
        "fusion_supported_sentence_ratio": support_fusion["supported_sentence_ratio"],
        "citation_precision": cites["precision"], "citations_checked": cites["cited"],
        "unverified_citations": cites["unverified_examples"],
    }

    # ---- synthesis: copy rate between stages, concept coverage
    copies, max_overlaps = 0, []
    checked = 0
    for idx, stage in enumerate(LLM_STAGES[1:], start=1):
        upstream = [t for s in LLM_STAGES[:idx] for t in stage_texts(reports, s).values()]
        for field, text in stage_texts(reports, stage).items():
            if len(M.tokens(text)) < 20 or not upstream:
                continue
            best = max(M.rouge_l(text, u)["f1"] for u in upstream)
            max_overlaps.append(best)
            checked += 1
            if best >= 0.8:
                copies += 1
    coverage = M.concept_coverage(final + "\n" + fusion, gold["key_concepts"])
    synthesis = {"cross_stage_copy_rate": copies / checked if checked else 0.0, "sections_checked": checked,
                 "mean_max_rougeL_to_upstream": statistics.mean(max_overlaps) if max_overlaps else 0.0,
                 "concept_coverage": coverage["recall"], "concepts_hit": coverage["hits"]}

    # ---- quality gates
    llm = [stages[s] for s in LLM_STAGES if s in stages]
    repairs = 0
    for s in llm:
        attempts = ((s.get("output") or {}).get("quality_metrics") or {}).get("attempts") or []
        repairs += 1 if len(attempts) > 1 else 0
    qual = {
        "grade": (quality.get("quality") or {}).get("grade"),
        "score": (quality.get("quality") or {}).get("score"),
        "stage_pass_rate": sum(1 for s in llm if s["status"] == "done") / len(llm) if llm else 0.0,
        "stage_scores": {s["name"]: s["quality_score"] for s in llm},
        "repair_rate": repairs / len(llm) if llm else 0.0,
        "evidence_relevance_ratio": ((quality.get("quality") or {}).get("evidence") or {}).get("relevance_ratio"),
    }

    # ---- performance
    dur = {n: (s.get("duration_ms") or 0) / 1000 for n, s in stages.items()}
    # Wall clock of the collection phase from stage timestamps, counting only collectors that
    # ran in the latest attempt: a resumed run reuses finished collectors, whose timestamps
    # predate the restart and would otherwise inflate the wall clock.
    run_start = _ts(run.get("started_at")) or 0
    fresh = [c for c in COLLECTORS if c in stages and (_ts(stages[c].get("started_at")) or 0) >= run_start - 1]
    coll = [dur[c] for c in fresh if dur.get(c)]
    starts = [_ts(stages[c].get("started_at")) for c in fresh]
    ends = [_ts(stages[c].get("finished_at")) for c in fresh]
    starts, ends = [x for x in starts if x], [x for x in ends if x]
    wall = (max(ends) - min(starts)) if len(starts) >= 2 and ends else None
    perf = {
        "run_minutes": (run.get("duration_ms") or 0) / 60000,
        "wall_minutes_incl_queue": wall_s / 60 if wall_s else None,
        "stage_seconds": dur,
        "collection_wall_s": wall,
        "collection_serial_s": sum(coll),
        "collectors_measured": len(coll),
        # serial / wall: how much faster than running collectors one after another
        "collection_parallel_speedup": sum(coll) / wall if wall else None,
        # slowest / wall: 1.0 means the phase took exactly as long as its slowest
        # collector, i.e. everything else fully overlapped (ideal parallelism).
        # None when fewer than 2 collectors ran in the latest attempt (not measurable).
        "collection_overlap_efficiency": min(1.0, max(coll) / wall) if coll and wall else None,
        "llm_seconds": sum(dur.get(s, 0) for s in LLM_STAGES),
    }
    # ---- deep reading: sources read in full, verified findings, traceable directions
    try:
        rd = api.get(f"/research-runs/{run_id}/readings")
    except httpx.HTTPError:
        rd = {"readings": [], "directions": None, "questions_for_user": None}
    off_topic = [r for r in rd.get("readings") or [] if r.get("status") == "off_topic"]
    # sources the reader rejected as off-topic were replaced; they are reported, not counted as unread
    readings = [r for r in rd.get("readings") or [] if r.get("status") != "off_topic"]
    all_findings = [f for r in readings for f in (r.get("findings") or [])]
    verified = [f for f in all_findings if f.get("verified")]
    full = [r for r in readings if r["status"] == "full_text"]
    key = {"results", "discussion", "limitations", "future_work", "conclusion"}
    dirs = rd.get("directions") or []
    deep = {
        "selected": len(readings), "read_in_full": len(full), "off_topic_replaced": len(off_topic),
        "coverage": len(full) / len(readings) if readings else None,
        "key_sections_rate": (sum(1 for r in full if key & set(r.get("sections_found") or [])) / len(full)
                              if full else None),
        "findings": len(all_findings), "verified_findings": len(verified),
        "quote_verification": len(verified) / len(all_findings) if all_findings else None,
        "verified_per_source": len(verified) / len(readings) if readings else None,
        "by_kind": {k: sum(1 for f in verified if f["kind"] == k) for k in ("works", "limitation", "open_question")},
        "canonical_read_in_full": [w for w in gold["seminal_works"]
                                   if any(M.title_match(w, r.get("title") or "") for r in full)],
    }
    # Semantic support: share of *descriptive* sentences (what the field has / shows) whose meaning
    # matches some evidence (abstract sentences + verified quotes) above the calibrated threshold.
    # Prescriptive sections (plans, strategy, roadmap, next actions, opportunities) are advice, not
    # claims about the evidence; they are judged by direction traceability instead.
    descriptive = {f"fusion.{k}": v for k, v in stage_texts(reports, "fusion").items()
                   if k not in ("research_opportunities",)}
    descriptive.update({f"report.{k}": v for k, v in stage_texts(reports, "report").items()
                        if k in ("executive_summary", "research_landscape", "research_gaps")})
    faithfulness.update(semantic_support(descriptive, items, verified,
                                         run_facts(run, items, readings, verified, quality)))

    # Citation precision over both citation styles: quoted titles / patent numbers, and finding
    # ids (S3-L1) that point at quote-verified findings.
    fid = M.finding_id_citations(all_llm, {f["id"] for f in verified})
    faithfulness["finding_id_citations"] = fid["cited"]
    faithfulness["finding_id_precision"] = fid["precision"]
    faithfulness["invalid_finding_ids"] = fid["invalid_examples"]
    total = cites["cited"] + fid["cited"]
    faithfulness["citations_checked"] = total
    faithfulness["citation_precision"] = ((cites["verified"] + fid["valid"]) / total) if total else None

    problem_ids = {f["id"] for f in verified if f["kind"] in ("limitation", "open_question")}
    traced = [d for d in dirs if set(d.get("addresses") or []) & problem_ids]
    directions = {
        "count": len(dirs),
        "traceability": len(traced) / len(dirs) if dirs else None,
        "multi_source_share": (sum(1 for d in dirs if len(d.get("papers") or []) >= 2) / len(dirs)) if dirs else None,
        "questions_for_user": len(rd.get("questions_for_user") or []),
        "titles": [d.get("title") for d in dirs],
    }

    config = quality.get("config") or {}
    mode = config.get("mode") or "server"
    # In client mode the writer is whoever submitted the stages (recorded per stage).
    writer = ((stages.get("report") or {}).get("output") or {}).get("model") if mode == "client" else config.get("llm")
    if mode == "client":
        # run duration covers collection only; add the writer's time (task handed out -> accepted)
        perf["collection_minutes"] = perf["run_minutes"]
        perf["run_minutes"] = perf["run_minutes"] + perf["llm_seconds"] / 60
    return {"run_id": run_id, "topic_id": gold["id"], "topic": gold["topic"], "status": run["status"],
            "error": run.get("error"), "retrieval": retrieval, "faithfulness": faithfulness,
            "synthesis": synthesis, "quality": qual, "performance": perf,
            "deep_read": deep, "directions": directions,
            "mode": mode, "model": writer}


# ------------------------------------------------------------------ aggregation

def mean(vals):
    v = [x for x in vals if x is not None]
    return statistics.mean(v) if v else None


def aggregate(results: list[dict], attempted: int) -> dict:
    ok = [r for r in results if r["status"] == "completed"]
    g = lambda sect, key: [r[sect][key] for r in ok]  # noqa: E731
    run_minutes = [r["performance"]["run_minutes"] for r in ok]
    stage_names = sorted({n for r in ok for n in r["performance"]["stage_seconds"]})
    per_stage = {n: {"p50_s": M.percentile([r["performance"]["stage_seconds"].get(n) for r in ok], 0.5),
                     "p95_s": M.percentile([r["performance"]["stage_seconds"].get(n) for r in ok], 0.95)}
                 for n in stage_names}
    p, rec = mean(g("retrieval", "precision")), mean(g("retrieval", "recall"))
    dr = [r.get("deep_read") or {} for r in ok]
    dd = [r.get("directions") or {} for r in ok]
    return {
        "deep_read": {"coverage": mean([x.get("coverage") for x in dr]),
                      "key_sections_rate": mean([x.get("key_sections_rate") for x in dr]),
                      "quote_verification": mean([x.get("quote_verification") for x in dr]),
                      "verified_per_source": mean([x.get("verified_per_source") for x in dr]),
                      "read_in_full_total": sum(x.get("read_in_full") or 0 for x in dr),
                      "selected_total": sum(x.get("selected") or 0 for x in dr),
                      "verified_findings_total": sum(x.get("verified_findings") or 0 for x in dr)},
        "directions": {"traceability": mean([x.get("traceability") for x in dd]),
                       "multi_source_share": mean([x.get("multi_source_share") for x in dd]),
                       "mean_count": mean([x.get("count") for x in dd]),
                       "mean_questions_for_user": mean([x.get("questions_for_user") for x in dd])},
        "reliability": {"runs_attempted": attempted, "runs_completed": len(ok),
                        "run_success_rate": len(ok) / attempted if attempted else 0.0,
                        "failures": [{"run_id": r["run_id"], "status": r["status"], "error": r["error"]}
                                     for r in results if r["status"] != "completed"]},
        "retrieval": {"precision": p, "precision_all_sources": mean(g("retrieval", "precision_all_sources")),
                      "recall": rec, "f1": M.f_beta(p, rec, 1) if p is not None and rec is not None else None,
                      "f2": M.f_beta(p, rec, 2) if p is not None and rec is not None else None},
        "faithfulness": {k: mean(g("faithfulness", k)) for k in (
            "report_rouge1_precision", "report_rouge2_precision", "report_rougeL_precision", "report_bleu",
            "supported_sentence_ratio", "fusion_supported_sentence_ratio", "citation_precision",
            "semantic_support_ratio", "meta_number_accuracy")},
        "synthesis": {k: mean(g("synthesis", k)) for k in (
            "cross_stage_copy_rate", "mean_max_rougeL_to_upstream", "concept_coverage")},
        "quality": {"stage_pass_rate": mean(g("quality", "stage_pass_rate")),
                    "mean_score": mean(g("quality", "score")), "repair_rate": mean(g("quality", "repair_rate")),
                    "grades": {gr: sum(1 for r in ok if r["quality"]["grade"] == gr) for gr in ("pass", "warn", "fail")}},
        "performance": {"p50_run_minutes": M.percentile(run_minutes, 0.5),
                        "p95_run_minutes": M.percentile(run_minutes, 0.95),
                        "mean_llm_minutes": (mean([r["performance"]["llm_seconds"] for r in ok]) or 0) / 60,
                        "collection_parallel_speedup": mean(g("performance", "collection_parallel_speedup")),
                        "collection_overlap_efficiency": mean(g("performance", "collection_overlap_efficiency")),
                        "mean_collection_wall_s": mean(g("performance", "collection_wall_s")),
                        "per_stage": per_stage},
    }


def check_thresholds(agg: dict, thresholds: dict) -> list[dict]:
    out = []
    for path, rule in thresholds["criteria"].items():
        sect, key = path.split(".", 1)
        val = (agg.get(sect) or {}).get(key)
        if val is None:
            ok = None
        else:
            ok = val >= rule["target"] if rule["op"] == ">=" else val <= rule["target"]
        out.append({"metric": path, "value": val, "op": rule["op"], "target": rule["target"],
                    "pass": ok, "why": rule["why"]})
    return out


# ------------------------------------------------------------------ report

def fmt(v, pct=False, digits=3):
    if v is None:
        return "n/a"
    if pct:
        return f"{v * 100:.1f}%"
    return f"{v:.{digits}f}" if isinstance(v, float) else str(v)


def write_report(out: Path, agg: dict, results: list[dict], checks: list[dict], meta: dict) -> None:
    L = [f"# AROS evaluation: {meta['timestamp']}", "",
         f"Model: `{meta.get('model')}` · runs: {agg['reliability']['runs_attempted']} · "
         f"API: `{meta['api']}`", "",
         "## Acceptance criteria", "", "| Metric | Value | Target | Result |", "|---|---|---|---|"]
    for c in checks:
        res = "n/a" if c["pass"] is None else ("PASS" if c["pass"] else "**FAIL**")
        pct = not c["metric"].startswith("performance")
        L.append(f"| `{c['metric']}` | {fmt(c['value'], pct=pct and isinstance(c['value'], float))} | "
                 f"{c['op']} {c['target']} | {res} |")
    passed = sum(1 for c in checks if c["pass"])
    L += ["", f"**{passed}/{len(checks)} criteria met.**", "", "## Per-run results", "",
          "| Topic | Status | Grade | P | R | F2 | Cite prec. | ROUGE-2 P | BLEU | Copy rate | Concepts | Minutes |",
          "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in results:
        rt, fa, sy, q, pf = r["retrieval"], r["faithfulness"], r["synthesis"], r["quality"], r["performance"]
        L.append(f"| {r['topic']} | {r['status']} | {q['grade']} | {fmt(rt['precision'], True)} | "
                 f"{fmt(rt['recall'], True)} | {fmt(rt['f2'])} | {fmt(fa['citation_precision'], True)} | "
                 f"{fmt(fa['report_rouge2_precision'])} | {fmt(fa['report_bleu'])} | "
                 f"{fmt(sy['cross_stage_copy_rate'], True)} | {fmt(sy['concept_coverage'], True)} | "
                 f"{pf['run_minutes']:.1f} |")
    L += ["", "## Deep reading and directions", "",
          "| Topic | Read in full | Key sections | Verified findings (W/L/Q) | Quote verification | "
          "Canonical read | Directions | Traceable | Multi-paper | Questions |",
          "|---|---|---|---|---|---|---|---|---|---|"]
    for r in results:
        d, dd = r.get("deep_read") or {}, r.get("directions") or {}
        k = d.get("by_kind") or {}
        L.append(f"| {r['topic']} | {d.get('read_in_full', 0)}/{d.get('selected', 0)} | "
                 f"{fmt(d.get('key_sections_rate'), True)} | {d.get('verified_findings', 0)} "
                 f"({k.get('works', 0)}/{k.get('limitation', 0)}/{k.get('open_question', 0)}) | "
                 f"{fmt(d.get('quote_verification'), True)} | {len(d.get('canonical_read_in_full') or [])} | "
                 f"{dd.get('count', 0)} | {fmt(dd.get('traceability'), True)} | "
                 f"{fmt(dd.get('multi_source_share'), True)} | {dd.get('questions_for_user', 0)} |")
    L += ["", "## Stage latency", "", "| Stage | p50 (s) | p95 (s) |", "|---|---|---|"]
    for n, v in agg["performance"]["per_stage"].items():
        L.append(f"| {n} | {fmt(v['p50_s'], digits=1)} | {fmt(v['p95_s'], digits=1)} |")
    L += ["", "## Retrieval detail", ""]
    for r in results:
        if r["retrieval"]["seminal_found"] or r["retrieval"]["seminal_missed"]:
            L.append(f"- **{r['topic']}**: found {len(r['retrieval']['seminal_found'])}/"
                     f"{len(r['retrieval']['seminal_found']) + len(r['retrieval']['seminal_missed'])} seminal works. "
                     f"Missed: {'; '.join(r['retrieval']['seminal_missed']) or 'none'}")
    unv = [(r["topic"], u) for r in results for u in r["faithfulness"]["unverified_citations"]]
    if unv:
        L += ["", "## Unverified citations (possible hallucinations)", ""]
        L += [f"- {t}: “{u}”" for t, u in unv]
    L += ["", "## How metrics are computed", "",
          "- **Retrieval precision**: share of retrieved papers/citations judged on-topic by the gold relevance vocabulary "
          "(independent of the ranker's topic-keyword score). **Recall**: share of the topic's canonical works found. "
          "F2 weights recall 4x (discovery task).",
          "- **ROUGE / BLEU** are computed *against the collected evidence*, sentence by sentence (best-matching source): "
          "they measure how much of the report is traceable to sources. There is no human-written gold dossier, so these "
          "are faithfulness proxies, not similarity to a reference answer.",
          "- **Citation precision**: quoted titles and patent numbers in the reports that match a collected item.",
          "- **Copy rate**: report sections whose ROUGE-L F1 against any earlier stage's section is ≥ 0.8.",
          "- **Collection overlap efficiency**: slowest collector / measured wall clock of the collection phase "
          "(1.0 = every other collector fully overlapped). **Speedup**: serial sum / wall clock, which is bounded "
          "by the slowest collector's share (Amdahl), so it is reported but not used as a pass/fail criterion.", ""]
    (out / "report.md").write_text("\n".join(L), encoding="utf-8")


# ------------------------------------------------------------------ main

def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--api", default=os.getenv("AROS_API", "http://localhost:8000"))
    ap.add_argument("--api-key", default=os.getenv("AROS_API_KEY"))
    ap.add_argument("--topics", nargs="*", help="topic ids from eval/gold/topics.json (default: all)")
    ap.add_argument("--runs", type=int, default=1, help="runs per topic")
    ap.add_argument("--timeout-min", type=float, default=60)
    ap.add_argument("--score", nargs="*", default=[], help="score existing runs: run_id=topic_id")
    ap.add_argument("--out", default=str(ROOT / "results"))
    args = ap.parse_args()

    api = Api(args.api, args.api_key)
    gold = {t["id"]: t for t in json.loads((ROOT / "gold" / "topics.json").read_text("utf-8"))["topics"]}
    # held-out topics (retrieval gold only) can be scored too; they have no key-concept list
    for t in json.loads((ROOT / "gold" / "holdout.json").read_text("utf-8"))["topics"]:
        gold.setdefault(t["id"], {**t, "key_concepts": t.get("key_concepts", [])})
    thresholds = json.loads((ROOT / "thresholds.json").read_text("utf-8"))
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    out = Path(args.out) / stamp
    (out / "runs").mkdir(parents=True, exist_ok=True)
    logf = (out / "eval.log").open("a", encoding="utf-8")

    def log(msg):
        line = f"{dt.datetime.now():%H:%M:%S} {msg}"
        print(line, flush=True)
        logf.write(line + "\n")
        logf.flush()

    health = api.get("/health")
    log(f"health: {health['status']} {health['checks']}")
    jobs: list[tuple[str, str | None, float | None, str]] = []  # (run_id, topic_id, wall_s, status)
    for pair in args.score:
        rid, tid = pair.split("=")
        jobs.append((rid, tid, None, "existing"))
    if not args.score:
        for tid in args.topics or list(gold):
            for i in range(args.runs):
                log(f"[{tid} #{i + 1}] {gold[tid]['topic']}")
                try:
                    rid, wall, status = start_and_wait(api, gold[tid]["topic"], args.timeout_min, log)
                except httpx.HTTPError as e:
                    log(f"  start failed: {e}")
                    continue
                log(f"  -> {status} in {wall / 60:.1f} min")
                jobs.append((rid, tid, wall, status))

    results = []
    for rid, tid, wall, _ in jobs:
        try:
            res = score_run(api, rid, gold[tid], wall)
        except Exception as e:  # noqa: BLE001
            log(f"scoring {rid} failed: {e}")
            res = {"run_id": rid, "topic_id": tid, "topic": gold[tid]["topic"], "status": "scoring_error",
                   "error": str(e)}
        (out / "runs" / f"{rid}.json").write_text(json.dumps(res, indent=2, default=str), encoding="utf-8")
        results.append(res)
        log(f"scored {rid} ({tid}): {res.get('status')}")

    scored = [r for r in results if "retrieval" in r]
    agg = aggregate(scored, len(jobs))
    checks = check_thresholds(agg, thresholds)
    meta = {"timestamp": stamp, "api": args.api, "model": next((r.get("model") for r in scored), None),
            "topics": sorted({r["topic_id"] for r in results})}
    (out / "metrics.json").write_text(json.dumps({"meta": meta, "aggregate": agg, "criteria": checks,
                                                  "runs": results}, indent=2, default=str), encoding="utf-8")
    write_report(out, agg, scored, checks, meta)
    passed = sum(1 for c in checks if c["pass"])
    log(f"done: {passed}/{len(checks)} criteria met -> {out / 'report.md'}")
    return 0 if all(c["pass"] is not False for c in checks) else 1


if __name__ == "__main__":
    sys.exit(main())
