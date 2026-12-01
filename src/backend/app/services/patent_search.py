import os
import re
import json
import requests
from datetime import datetime, timezone

import logging
import time
from concurrent.futures import ThreadPoolExecutor

from app.llm.client import generate_json
from app.pipeline.quality import keywords, topic_relevance
from app.services.patent_providers import (
    verify_patent_record,
    search_patentsview,
    search_lens,
    search_uspto,
    search_google_patents,
    search_europe_pmc
)
log = logging.getLogger("aros.patents")

from app.services.patent_scoring import (
    validate_patents_batch,
    calculate_scores
)

def generate_expanded_queries_fallback(topic: str) -> list:
    """Topic-agnostic rule-based expansion: full topic, keyword pairs, patent phrasings."""
    kws = sorted(keywords(topic), key=len, reverse=True)
    queries = [topic]
    for i in range(len(kws)):
        for j in range(i + 1, len(kws)):
            queries.append(f"{kws[i]} {kws[j]}")
    for suffix in ("system", "method", "apparatus", "device"):
        queries.append(f"{topic} {suffix}")
    return list(dict.fromkeys(q for q in queries if q.strip()))[:50]


def generate_expanded_queries(topic: str) -> list:
    messages = [
        {"role": "system", "content": (
            "You are a patent search specialist. Generate 15 to 30 short search queries (2-6 words each) "
            "that would retrieve patents about the given research topic: synonyms, the technical vocabulary "
            "patent attorneys use, component technologies and application phrasings. Stay on the topic's "
            "technical field. Return a JSON object: {\"queries\": [\"...\", ...]}"
        )},
        {"role": "user", "content": f"Topic: {topic}"},
    ]
    try:
        queries = [str(q).strip() for q in generate_json(messages, expect=list, role="fast", max_tokens=500) if str(q).strip()]
        if len(queries) >= 5:
            merged = [topic] + queries + generate_expanded_queries_fallback(topic)
            return list(dict.fromkeys(merged))[:50]
    except Exception as e:
        log.warning("LLM query expansion failed (%s); using rule-based expansion", e)
    return generate_expanded_queries_fallback(topic)


def _collect(results: dict, items, label: str) -> None:
    for p in items or []:
        num = p.get("patent_number")
        if num and num not in results:
            results[num] = p


def search_patents(topic: str, limit: int = 20, stats: dict | None = None, use_llm: bool = True):
    """``stats`` (optional) is filled with per-provider counts/errors for observability."""
    stats = stats if stats is not None else {}
    started = time.perf_counter()
    unique_patents: dict = {}
    with ThreadPoolExecutor(max_workers=8) as pool:
        # Keyed providers and LLM query expansion run concurrently.
        # use_llm=False (client-written runs): rule-based expansion and lexical relevance only
        expansion = pool.submit(generate_expanded_queries if use_llm else generate_expanded_queries_fallback, topic)
        tier1 = {name: pool.submit(fn, topic, limit=limit) for name, fn in
                 (("patentsview", search_patentsview), ("lens", search_lens), ("uspto", search_uspto))}
        queries = expansion.result()
        tier3 = {f"google:{q}": pool.submit(search_google_patents, q) for q in queries[:5]}
        tier3["europepmc"] = pool.submit(search_europe_pmc, queries, limit=limit)
        providers = stats.setdefault("providers", {})
        for name, fut in {**tier1, **tier3}.items():
            key = "google" if name.startswith("google:") else name
            try:
                items = fut.result() or []
                _collect(unique_patents, items, name)
                prev = providers.get(key, 0)
                providers[key] = (prev if isinstance(prev, int) else 0) + len(items)
            except Exception as e:
                providers[key] = f"error: {type(e).__name__}"
                log.warning("patent provider %s failed: %s", name, e)
        stats["candidates"] = len(unique_patents)
    log.info("patents: %d candidates from providers in %.1fs", len(unique_patents), time.perf_counter() - started)

    verification_time = datetime.now(timezone.utc)
    verified_results = []
    for p_num, p in unique_patents.items():
        if verify_patent_record(p):
            p["is_verified"] = True
            p["verification_source"] = p["source"]
            p["verification_timestamp"] = verification_time
            verified_results.append(p)
    if not verified_results:
        log.info("no verified patents for %r", topic)
        return []

    # Cheap lexical pre-filter keeps the LLM batch small and on-topic.
    for p in verified_results:
        p["_lex"] = topic_relevance(f"{p.get('title', '')} {p.get('abstract', '')}", topic)
    verified_results.sort(key=lambda p: p["_lex"], reverse=True)
    # clearly off-topic (<1/3 of topic keywords) never reaches the LLM: smaller, faster batches
    candidates = [p for p in verified_results if p["_lex"] >= 0.34][: limit * 2]

    validation = validate_patents_batch(candidates, topic) if use_llm else {}
    validated = []
    for r in candidates:
        info = validation.get(r["patent_number"])
        if info is None:  # LLM unavailable/unparseable for this item: fall back to lexical relevance
            score = round(10 * r["_lex"], 1)
            r["validation_method"] = "lexical"
        else:
            score = float(info.get("validation_score", 0) or 0)
            r["validation_method"] = "llm"
            r["validation_reasoning"] = info.get("reasoning")
        if score >= 6:
            r["validation_score"] = score
            validated.append(r)
    for r in candidates:
        r.pop("_lex", None)

    scored = calculate_scores(validated, topic, queries)
    scored.sort(key=lambda x: x.get("relevance_score", 0.0), reverse=True)
    return scored[:limit]
