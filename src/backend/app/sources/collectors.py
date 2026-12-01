"""Built-in evidence sources. Each ``collect_*`` fetches, ranks by topic relevance,
de-duplicates against what the project already has, and stores rows.

Topic-agnostic by design: nothing here is tuned to a particular research topic.
"""
from __future__ import annotations

import datetime as dt
import logging
import math
import os
import re
from concurrent.futures import ThreadPoolExecutor

import feedparser
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.citation import CitationRecord
from app.models.dataset import Dataset
from app.models.github_repo import GithubRepo
from app.models.paper import Paper
from app.models.patent import Patent
from app.models.trend import TrendSignal
from app.pipeline.quality import is_on_topic_work, keywords, stem, strict_relevance, topic_relevance
from app.sources.http import ARXIV_THROTTLE, SourceError, get_json, request
from app.sources.registry import register_source

log = logging.getLogger("aros.sources")

ARXIV_API = "https://export.arxiv.org/api/query"


def _limit() -> int:
    return get_settings().source_limit


def _norm_title(t: str | None) -> str:
    return " ".join(keywords(t or ""))


def _existing(db: Session, column, project_id) -> set:
    return {v for (v,) in db.query(column).filter(column.class_.project_id == project_id).all() if v}


# ------------------------------------------------------------------ arXiv / OpenAlex helpers

def _arxiv_query(topic: str, op: str = "AND") -> str:
    kws = sorted(keywords(topic))
    return f" {op} ".join(f"all:{k}" for k in kws) or f"all:{topic}"


def arxiv_search(topic: str, limit: int, sort_by: str = "relevance", op: str = "AND") -> list[dict]:
    resp = request("GET", ARXIV_API, throttle=ARXIV_THROTTLE, params={
        "search_query": _arxiv_query(topic, op),
        "max_results": limit,
        "sortBy": sort_by,
        "sortOrder": "descending",
    })
    out = []
    for e in feedparser.parse(resp.content).entries:
        pdf = next((link.href for link in e.get("links", []) if link.get("type") == "application/pdf"), "")
        published = e.get("published_parsed")
        out.append({
            "title": " ".join((e.get("title") or "").split()),
            "authors": ", ".join(a.get("name", "") for a in e.get("authors", [])),
            "abstract": " ".join((e.get("summary") or "").split()),
            "pdf_url": pdf or e.get("id") or "",
            "url": e.get("id") or e.get("link"),
            "year": published.tm_year if published else None,
            "published_at": dt.datetime(*published[:6], tzinfo=dt.timezone.utc) if published else None,
            "source": "arxiv",
        })
    return out


def _openalex_abstract(inv: dict | None) -> str:
    if not inv:
        return ""
    pos = sorted((i, w) for w, idxs in inv.items() for i in idxs)
    return " ".join(w for _, w in pos)


def openalex_any_pdf(work: dict) -> str | None:
    """First PDF across all known copies: the best OA location, then every other location
    (university repositories, Zenodo, preprint servers), since the 'best' is often paywalled."""
    locations = [work.get("best_oa_location") or {}, *(work.get("locations") or []),
                 work.get("primary_location") or {}]
    return next((loc.get("pdf_url") for loc in locations if isinstance(loc, dict) and loc.get("pdf_url")), None)


def openalex_search(topic: str, limit: int) -> list[dict]:
    url = get_settings_url("OPENALEX_URL", "https://api.openalex.org/works")
    data = get_json(url, params={"search": topic, "per_page": limit,
                                 "filter": "has_abstract:true"})
    out = []
    for w in data.get("results", []):
        out.append({
            "title": w.get("title") or w.get("display_name") or "",
            "authors": ", ".join(a.get("author", {}).get("display_name", "")
                                 for a in w.get("authorships", [])[:12]),
            "abstract": _openalex_abstract(w.get("abstract_inverted_index")),
            "pdf_url": openalex_any_pdf(w) or w.get("doi") or w.get("id") or "",
            "url": w.get("doi") or w.get("id"),
            "year": w.get("publication_year"),
            "citation_count": w.get("cited_by_count") or 0,
            "source": "openalex",
        })
    return out


def get_settings_url(env: str, default: str) -> str:
    import os
    return os.getenv(env) or default


def _rank(items: list[dict], topic: str, text_fn, min_rel: float = 0.01) -> list[dict]:
    for it in items:
        it["_relevance"] = topic_relevance(text_fn(it), topic)
    kept = [it for it in items if it["_relevance"] >= min_rel]
    return sorted(kept, key=lambda it: it["_relevance"], reverse=True)


# ------------------------------------------------------------------ papers

def fetch_papers(topic: str, limit: int) -> list[dict]:
    with ThreadPoolExecutor(2) as pool:
        futs = {"arxiv": pool.submit(arxiv_search, topic, limit),
                "openalex": pool.submit(openalex_search, topic, limit)}
        results, errors = [], []
        for name, f in futs.items():
            try:
                results.extend(f.result())
            except SourceError as e:
                errors.append(f"{name}: {e}")
                log.warning("papers/%s failed: %s", name, e)
    if not results and errors:
        raise SourceError("; ".join(errors))
    seen, unique = set(), []
    for p in results:
        key = _norm_title(p["title"])
        if key and key not in seen and p.get("pdf_url"):
            seen.add(key)
            unique.append(p)
    return _rank(unique, topic, lambda p: f"{p['title']} {p['abstract']}")[:limit]


def collect_papers(db: Session, project_id, topic: str) -> dict:
    items = fetch_papers(topic, _limit())
    have_urls = _existing(db, Paper.pdf_url, project_id)
    have_titles = {_norm_title(t) for t in _existing(db, Paper.title, project_id)}
    inserted = 0
    for p in items:
        if p["pdf_url"] in have_urls or _norm_title(p["title"]) in have_titles:
            continue
        db.add(Paper(project_id=project_id, title=p["title"][:1000], authors=p["authors"],
                     abstract=p["abstract"], pdf_url=p["pdf_url"], source=p["source"], year=p["year"]))
        have_urls.add(p["pdf_url"])
        inserted += 1
    db.commit()
    return {"fetched": len(items), "inserted": inserted,
            "avg_relevance": _avg(items), "sources": sorted({p["source"] for p in items})}


def _avg(items: list[dict]) -> float:
    return round(sum(i.get("_relevance", 0) for i in items) / len(items), 3) if items else 0.0


# ------------------------------------------------------------------ GitHub

def fetch_github(topic: str, limit: int) -> list[dict]:
    s = get_settings()
    headers = {"Accept": "application/vnd.github+json"}
    if s.github_token:
        headers["Authorization"] = f"Bearer {s.github_token}"
    query = " ".join(sorted(keywords(topic))) + " in:name,description,readme"
    data = get_json("https://api.github.com/search/repositories", headers=headers,
                    params={"q": query, "per_page": min(limit * 2, 100)})
    repos = [{
        "name": r["name"], "owner": (r.get("owner") or {}).get("login"),
        "description": r.get("description") or "", "stars": r.get("stargazers_count") or 0,
        "language": r.get("language"), "html_url": r["html_url"], "topics": r.get("topics") or [],
    } for r in data.get("items", [])]
    return filter_repos(repos, topic)[:limit]


def filter_repos(repos: list[dict], topic: str) -> list[dict]:
    def text(r: dict) -> str:
        return (f"{r['name'].replace('-', ' ').replace('_', ' ')} {r.get('description') or ''} "
                f"{' '.join(r.get('topics') or [])}")

    kws = sorted(keywords(topic))
    specific = [k for k in kws if stem(k) not in GENERIC_TERMS]
    if len(kws) >= 2:
        # Generic words ("ai", "networks", "models") match thousands of unrelated repos. Keep repos
        # covering at least half of the topic's keywords AND at least half of its specific ones:
        # "graph neural networks" needs "graph", "Edge AI Mesh Networks" needs "edge" or "mesh".
        ranked = _rank(repos, topic, text, min_rel=0.5)
        if specific:
            need = math.ceil(len(specific) / 2)
            ranked = [r for r in ranked
                      if sum(1 for k in specific if topic_relevance(text(r), k) > 0) >= need]
    else:
        ranked = _rank(repos, topic, text)
    # relevance first, popularity as a tie-breaker
    ranked.sort(key=lambda r: r["_relevance"] + 0.05 * math.log10(1 + (r.get("stars") or 0)), reverse=True)
    return ranked


# Words too common in ML to identify a topic on their own (compared as stems). A fixed, generic
# list, not tuned to any topic; a topic made only of these falls back to the keyword bar alone.
GENERIC_TERMS = {stem(w) for w in (
    "ai", "artificial", "intelligence", "model", "models", "network", "networks", "neural", "learning",
    "deep", "machine", "system", "systems", "data", "method", "methods", "generation", "generative",
    "based", "large", "using", "approach", "framework", "algorithm", "algorithms", "application",
    "applications", "analysis", "technique", "techniques", "tool", "tools")}


def collect_github(db: Session, project_id, topic: str) -> dict:
    items = fetch_github(topic, _limit())
    have = _existing(db, GithubRepo.html_url, project_id)
    inserted = 0
    for r in items:
        if r["html_url"] in have:
            continue
        db.add(GithubRepo(project_id=project_id, repo_name=r["name"], owner=r["owner"],
                          description=(r["description"] or "")[:2000], stars=r["stars"],
                          language=r["language"], html_url=r["html_url"]))
        inserted += 1
    db.commit()
    return {"fetched": len(items), "inserted": inserted, "avg_relevance": _avg(items)}


# ------------------------------------------------------------------ patents

def _names(value, first_key: str, last_key: str | None = None, org_key: str | None = None) -> str | None:
    """Flatten provider-specific person/org lists or plain strings to 'A, B'."""
    if not value:
        return None
    if isinstance(value, str):
        return value.strip() or None
    names = []
    for v in value if isinstance(value, list) else [value]:
        if isinstance(v, str):
            names.append(v)
        elif isinstance(v, dict):
            if org_key and v.get(org_key):
                names.append(v[org_key])
            else:
                names.append(f"{v.get(first_key, '')} {v.get(last_key, '') if last_key else ''}".strip())
    names = [n for n in names if n]
    return ", ".join(names) or None


def patent_row_fields(p: dict, topic: str) -> dict:
    """Map a provider record to Patent columns.

    Providers normalise to title/abstract/publication_date/assignee/inventor; the
    PatentsView raw keys are accepted too. (The old route read only the raw
    PatentsView keys, so every stored patent lost its title, abstract and date.)
    """
    number = p.get("patent_number") or p.get("patent_id")
    return {
        "title": p.get("title") or p.get("patent_title"),
        "patent_number": number,
        "assignee": _names(p.get("assignees"), "", org_key="assignee_organization") or _names(p.get("assignee"), ""),
        "inventors": _names(p.get("inventors"), "inventor_name_first", "inventor_name_last") or _names(p.get("inventor"), ""),
        "abstract": p.get("abstract") or p.get("patent_abstract"),
        "publication_date": p.get("publication_date") or p.get("patent_date"),
        "source": p.get("source") or "unknown",
        "url": p.get("url") or (f"https://patents.google.com/patent/{number}/en" if number else None),
        "topic": topic,
        "relevance_score": p.get("relevance_score"),
        "novelty_contribution_score": p.get("novelty_contribution_score"),
        "commercial_impact_score": p.get("commercial_impact_score"),
        "prior_art_overlap_score": p.get("prior_art_overlap_score"),
        "validation_score": p.get("validation_score"),
        "jurisdiction": p.get("jurisdiction"),
        "status": p.get("status"),
        "patent_family": p.get("patent_family"),
        "citations_count": p.get("citations_count"),
        "is_verified": bool(p.get("is_verified")),
        "verification_source": p.get("verification_source"),
        "verification_timestamp": p.get("verification_timestamp"),
    }


def collect_patents(db: Session, project_id, topic: str, llm: bool = True) -> dict:
    from app.services.patent_search import search_patents

    stats: dict = {}
    results = search_patents(topic, limit=_limit(), stats=stats, use_llm=llm)
    have = _existing(db, Patent.patent_number, project_id)
    inserted = 0
    for p in results:
        fields = patent_row_fields(p, topic)
        if not fields["patent_number"] or fields["patent_number"] in have:
            continue
        raw = {k: (v.isoformat() if isinstance(v, (dt.date, dt.datetime)) else v) for k, v in p.items()}
        db.add(Patent(project_id=project_id, raw_data=raw, **fields))
        have.add(fields["patent_number"])
        inserted += 1
    db.commit()
    out = {"fetched": len(results), "inserted": inserted,
           "sources": sorted({p.get("source") or "?" for p in results}), **stats}
    if not results and not any(isinstance(v, int) and v for v in stats.get("providers", {}).values()):
        out["hint"] = ("no patent provider returned data; keyless scraping is often blocked. "
                       "Set PATENTSVIEW_API_KEY (free) or LENS_API_KEY for reliable patent coverage.")
    return out


# ------------------------------------------------------------------ datasets (Hugging Face)

def _dataset_queries(topic: str) -> list[str]:
    words = topic.split()
    queries = [" ".join(words[:n]) for n in range(len(words), 1, -1)]  # never below 2 words
    kws = sorted(keywords(topic), key=len, reverse=True)
    for i in range(len(kws)):
        for j in range(i + 1, len(kws)):
            queries.append(f"{kws[i]} {kws[j]}")
    if len(kws) == 1 or not queries:
        queries.append(topic)
    return list(dict.fromkeys(queries))[:8]


def fetch_datasets(topic: str, limit: int) -> list[dict]:
    url = get_settings_url("HF_DATASET_API_URL", "https://huggingface.co/api/datasets")
    found: dict[str, dict] = {}
    for q in _dataset_queries(topic):
        try:
            items = get_json(url, params={"search": q, "limit": limit, "full": "true"}, retries=1)
        except SourceError as e:
            log.warning("datasets query %r failed: %s", q, e)
            continue
        for it in items:
            if it.get("id") and it["id"] not in found:
                it["_query"] = q
                found[it["id"]] = it
        if len(found) >= limit * 2:
            break

    return _filter_datasets(list(found.values()), topic)[:limit]


def _clean(text: str | None) -> str:
    return " ".join((text or "").split())


def _filter_datasets(items: list[dict], topic: str) -> list[dict]:
    """Keep datasets that are evidently about the topic and evidently real.

    Hugging Face search matches repository *names*, so it returns empty or auto-generated repos
    whose names contain the topic's words (e.g. "...__federated" repos describing unrelated
    "customer profiles"). A dataset is kept when its description is on-topic, or when its name
    matches strictly AND people actually use it (downloads or likes). Ranked by relevance, then
    usage.
    """
    kept = []
    for it in items:
        card = it.get("cardData") or {}
        desc = _clean(str(it.get("description") or card.get("description") or ""))
        name = it["id"].split("/")[-1].replace("-", " ").replace("_", " ")
        tags = " ".join(t for t in it.get("tags", []) if not t.startswith(("license:", "region:", "format:",
                                                                             "library:", "size_categories:")))
        # Judge the prose, not self-references: auto-generated cards quote their own repo id/URL
        # (".../pwc747__paper__P01__federated_learning"), which would match the topic trivially.
        prose = re.sub(r"https?://\S+|\S+/\S+", " ", desc)
        desc_rel = topic_relevance(prose, topic) if len(prose.strip()) >= 40 else 0.0
        name_rel = topic_relevance(f"{name} {tags}", topic)
        used = (it.get("downloads") or 0) >= 10 or (it.get("likes") or 0) >= 1
        # Name-matched datasets must also be described as on-topic at least in part: a
        # description about something else (auto-generated "Northwind customer" repos named
        # "...federated") contradicts the name.
        n_kw = len(keywords(topic))
        bar = 1.0 if n_kw <= 3 else strict_relevance(topic)
        if desc_rel >= bar or (name_rel >= bar and used and desc_rel > 0):
            it["description"] = desc or None
            it["_relevance"] = max(desc_rel, name_rel)
            it["_usage"] = (it.get("downloads") or 0) + 50 * (it.get("likes") or 0)
            kept.append(it)
    kept.sort(key=lambda d: (round(d["_relevance"], 1), d["_usage"]), reverse=True)
    return kept


def _tag(item: dict, prefix: str) -> str | None:
    return next((t.split(":", 1)[1] for t in item.get("tags", []) if t.startswith(prefix)), None)


def _dataset_description(it: dict) -> str | None:
    card = it.get("cardData") or {}
    info = card.get("dataset_info") if isinstance(card.get("dataset_info"), dict) else {}
    return it.get("description") or card.get("description") or info.get("description")


def _dataset_task(it: dict) -> str | None:
    if it.get("pipeline_tag"):
        return it["pipeline_tag"]
    cats = (it.get("cardData") or {}).get("task_categories")
    if isinstance(cats, list) and cats:
        return cats[0]
    if isinstance(cats, str):
        return cats
    return _tag(it, "task_categories:")


def collect_datasets(db: Session, project_id, topic: str) -> dict:
    items = fetch_datasets(topic, _limit())
    have = _existing(db, Dataset.name, project_id)
    inserted = 0
    for it in items:
        name = it["id"]
        if name in have:
            continue
        card = it.get("cardData") or {}
        lic = card.get("license")
        db.add(Dataset(
            project_id=project_id, name=name,
            description=_dataset_description(it),
            task=_dataset_task(it),
            modality=_tag(it, "modality:"),
            license=(lic[0] if isinstance(lic, list) and lic else lic) or _tag(it, "license:"),
            source="Hugging Face", url=f"https://huggingface.co/datasets/{name}", topic=topic,
            search_term=it.get("_query"), raw_data={k: v for k, v in it.items() if k != "_relevance"},
        ))
        inserted += 1
    db.commit()
    return {"fetched": len(items), "inserted": inserted, "avg_relevance": _avg(items)}


# ------------------------------------------------------------------ trends (recent arXiv activity)

def fetch_trends(topic: str, limit: int) -> list[dict]:
    """Most recent submissions on the topic, scored by topic coverage and recency.

    Replaces a scorer that hard-required the words 'edge' and 'ai' in every
    result, which returned nothing for any other topic.
    """
    items = arxiv_search(topic, limit * 2, sort_by="submittedDate", op="AND")
    if len(items) < limit // 2:  # very specific topic: widen to any keyword
        items += arxiv_search(topic, limit * 2, sort_by="submittedDate", op="OR")
    now = dt.datetime.now(dt.timezone.utc)
    seen, out = set(), []
    for it in items:
        key = _norm_title(it["title"])
        if not key or key in seen:
            continue
        seen.add(key)
        rel = topic_relevance(f"{it['title']} {it['abstract']}", topic)
        if rel < 0.5:
            continue
        age_days = (now - it["published_at"]).days if it["published_at"] else 365
        it["relevance_score"] = round(rel * 10, 2)            # 0-10
        it["trend_score"] = round(math.exp(-age_days / 90), 3)  # 1.0 = today, ~0.37 at 3 months
        out.append(it)
    out.sort(key=lambda x: (x["relevance_score"] * x["trend_score"]), reverse=True)
    return out[:limit]


def collect_trends(db: Session, project_id, topic: str) -> dict:
    items = fetch_trends(topic, _limit())
    have = {_norm_title(t) for t in _existing(db, TrendSignal.title, project_id)}
    inserted = 0
    for it in items:
        if _norm_title(it["title"]) in have:
            continue
        db.add(TrendSignal(project_id=project_id, topic=topic, source="arxiv", title=it["title"],
                           description=it["abstract"], url=it["url"], trend_score=it["trend_score"],
                           relevance_score=it["relevance_score"], published_at=it["published_at"],
                           raw_data={"authors": it["authors"], "pdf_url": it["pdf_url"]}))
        inserted += 1
    db.commit()
    return {"fetched": len(items), "inserted": inserted}


# ------------------------------------------------------------------ citations

def openalex_most_cited(topic: str, limit: int) -> list[dict]:
    """The most-cited works matching the topic: where a field's canonical papers live.

    Relevance-ranked search (Semantic Scholar / OpenAlex default) favours recent, wordy
    matches and misses foundational papers; sorting the topic's matches by citation count
    surfaces them.
    """
    url = get_settings_url("OPENALEX_URL", "https://api.openalex.org/works")
    data = get_json(url, params={"search": topic, "sort": "cited_by_count:desc", "per_page": limit,
                                 "filter": "has_abstract:true"})
    out = []
    for w in data.get("results", []):
        authors = [a.get("author", {}).get("display_name") for a in w.get("authorships", [])[:12]]
        out.append({
            "paper_title": w.get("title") or w.get("display_name") or "",
            "authors": ", ".join(a for a in authors if a) or "Unknown",
            "authors_json": [a for a in authors if a],
            "year": w.get("publication_year"),
            "citation_count": w.get("cited_by_count") or 0,
            "influential_citation_count": 0,
            "url": w.get("doi") or w.get("id"),
            "source": "openalex_most_cited",
            "abstract": _openalex_abstract(w.get("abstract_inverted_index")),
            # kept for deep reading: the abstract and an open-access PDF link if OpenAlex has one
            "raw_data": {"id": w.get("id"), "doi": w.get("doi"),
                         "abstract": _openalex_abstract(w.get("abstract_inverted_index"))[:4000],
                         "oa_pdf_url": openalex_any_pdf(w),
                         "arxiv_url": next((loc.get("landing_page_url") for loc in w.get("locations") or []
                                            if "arxiv.org" in (loc.get("landing_page_url") or "")), None)},
        })
    return out


def fetch_citations(topic: str, limit: int) -> list[dict]:
    """Relevance-ranked citation search merged with the topic's most-cited works."""
    from app.services.citation_search import search_citations

    with ThreadPoolExecutor(2) as pool:
        relevant = pool.submit(search_citations, topic, limit)
        cited = pool.submit(openalex_most_cited, topic, limit)
        items = list(relevant.result() or [])
        try:
            items += cited.result()
        except SourceError as e:
            log.warning("citations/openalex most-cited failed: %s", e)
    seen, unique = set(), []
    for it in items:
        key = _norm_title(it.get("paper_title"))
        if key and key not in seen:
            seen.add(key)
            unique.append(it)
    def text(c: dict) -> str:
        raw = c.get("raw_data") or {}
        abstract = c.get("abstract") or raw.get("abstract") or _openalex_abstract(raw.get("abstract_inverted_index"))
        return f"{c.get('paper_title') or ''} {abstract or ''}"

    # Strict bar: these are ranked by citation count, so a loose keyword match would let generic,
    # massively cited papers (e.g. "...transfer learning..." for "federated learning") take the top.
    ranked = [c for c in _rank(unique, topic, text, min_rel=strict_relevance(topic))
              if is_on_topic_work(c.get("paper_title") or "", text(c), topic)]
    # Keep the field's most influential on-topic work first.
    ranked.sort(key=lambda c: (c.get("citation_count") or 0), reverse=True)
    ranked = ranked[: limit * 2]
    if os.getenv("AROS_FOUNDATIONS", "true").lower() == "true":  # validated on live data
        try:
            have = {_norm_title(c.get("paper_title")) for c in ranked}
            ranked += [f for f in openalex_foundations(ranked, topic)
                       if _norm_title(f["paper_title"]) not in have]
        except SourceError as e:
            log.warning("citations/foundations failed: %s", e)
    return ranked


def _openalex_id(item: dict) -> str | None:
    rid = str((item.get("raw_data") or {}).get("id") or "")
    return rid.rsplit("/", 1)[-1] if rid.startswith("https://openalex.org/W") else None


_DOI_RE = re.compile(r"10\.\d{4,9}/[^\s\"'<>]+", re.I)


def _seed_doi(item: dict) -> str | None:
    raw = item.get("raw_data") or {}
    ext = raw.get("externalIds") or raw.get("external_ids") or {}
    for v in (raw.get("doi"), ext.get("DOI") if isinstance(ext, dict) else None, item.get("url")):
        m = _DOI_RE.search(str(v or ""))
        if m:
            return m.group(0).rstrip(".").lower()
    return None


def _resolve_openalex_ids(items: list[dict], url: str, want: int) -> list[str]:
    """OpenAlex ids for the given works, looking up DOI or exact title when a work (e.g. from
    Semantic Scholar) has none. Without this, foundations silently found nothing whenever
    Semantic Scholar answered the citation search."""
    def one(item: dict) -> str | None:
        if oid := _openalex_id(item):
            return oid
        try:
            if doi := _seed_doi(item):
                res = get_json(url, params={"filter": f"doi:{doi}", "select": "id", "per_page": 1})
            else:
                title = re.sub(r"[,:|!?]", " ", item.get("paper_title") or "").strip()
                if not title:
                    return None
                res = get_json(url, params={"filter": f"title.search:{title}", "select": "id,title",
                                            "per_page": 5})
                res["results"] = [r for r in res.get("results", [])
                                  if _norm_title(r.get("title")) == _norm_title(item.get("paper_title"))]
        except SourceError:
            return None
        hit = (res.get("results") or [None])[0]
        return str(hit["id"]).rsplit("/", 1)[-1] if hit else None

    with ThreadPoolExecutor(6) as pool:
        ids = list(pool.map(one, items[: want * 2]))
    out = []
    for i in ids:
        if i and i not in out:
            out.append(i)
    return out[:want]


def _topic_query(topic: str) -> str:
    return re.sub(r"[,:|]", " ", topic).strip()


def _topic_citers(url: str, work_id: str, topic: str) -> int:
    """How many works citing `work_id` are about the topic (title/abstract search)."""
    res = get_json(url, params={"filter": f"cites:{work_id},title_and_abstract.search:{_topic_query(topic)}",
                                "select": "id", "per_page": 1})
    return int((res.get("meta") or {}).get("count") or 0)


def _topic_citer_counts(url: str, ids: list[str], topic: str, max_single: int = 10) -> dict[str, int]:
    """On-topic citer counts for many works at once.

    One grouped query returns, for the 200 works most cited by on-topic works, how many on-topic
    works cite each (OpenAlex charges per call, so this replaces ~50 single counts). Works outside
    that top 200 are counted one by one, up to `max_single`; the rest get 0 (they are cited by
    fewer on-topic works than the 200th, so they rank low anyway)."""
    res = get_json(url, params={"filter": f"title_and_abstract.search:{_topic_query(topic)}",
                                "group_by": "referenced_works", "per_page": 200})
    out = {str(g["key"]).rsplit("/", 1)[-1]: int(g.get("count") or 0) for g in res.get("group_by") or []}
    missing = [i for i in ids if i not in out][:max_single]
    if missing:
        with ThreadPoolExecutor(5) as pool:
            for i, n in zip(missing, pool.map(lambda w: _topic_citers(url, w, topic), missing)):
                out[i] = n
    return {i: out.get(i, 0) for i in ids}


def openalex_foundations(on_topic: list[dict], topic: str | None = None, k: int = 15,
                         seeds_max: int = 12) -> list[dict]:
    """A field's foundational works found through its citation graph (co-citation).

    Keyword search cannot find canonical papers that don't use the topic's words (for RAG:
    REALM, DPR, RETRO). They are, however, what the field's key papers keep citing. Take the
    top on-topic works as seeds and keep works cited by several of them.

    Ranking (when `topic` is given): *topic affinity*, the share of a candidate's citers that
    are themselves about the topic. Generic works (BERT, GPT-4, CLIP) and general benchmarks
    have low affinity; a field's foundations have high affinity. A candidate is kept when its
    affinity is at least half the seeds' median affinity: the bar is set by the topic's own key
    papers, not by a tuned constant. Kept works are ordered by affinity x log(on-topic citers)
    and capped at `k`. Without a topic, or if the affinity counts fail, the older ranking
    co-citations / log10(total citations) is used.
    """
    url = get_settings_url("OPENALEX_URL", "https://api.openalex.org/works")
    seeds = _resolve_openalex_ids(on_topic, url, seeds_max)
    if len(seeds) < 3:
        return []
    refs = get_json(url, params={"filter": "openalex:" + "|".join(seeds),
                                 "select": "id,referenced_works,cited_by_count", "per_page": 50})
    counts: dict[str, int] = {}
    seed_cited: dict[str, int] = {}
    for w in refs.get("results", []):
        seed_cited[str(w.get("id")).rsplit("/", 1)[-1]] = w.get("cited_by_count") or 0
        for r in w.get("referenced_works") or []:
            counts[r] = counts.get(r, 0) + 1
    min_co = max(3, math.ceil(0.25 * len(seeds)))
    cands = [w.rsplit("/", 1)[-1] for w, n in sorted(counts.items(), key=lambda x: -x[1]) if n >= min_co][:40]
    if not cands:
        return []
    meta = get_json(url, params={"filter": "openalex:" + "|".join(cands), "per_page": 50,
                                 "select": "id,title,publication_year,cited_by_count,doi,authorships,"
                                           "abstract_inverted_index,best_oa_location,locations"})
    works = [w for w in meta.get("results", []) if w.get("title")]

    affinity: dict[str, float] = {}
    on_topic_citers: dict[str, int] = {}
    bar = None
    if topic:
        try:
            ids = [str(w["id"]).rsplit("/", 1)[-1] for w in works]
            seed_ids = [s for s in seeds if seed_cited.get(s)]
            # seeds first: they set the bar, so they get the single-count budget if needed
            got = _topic_citer_counts(url, seed_ids + ids, topic)
            ons = [got[i] for i in ids + seed_ids]
            for w, i, on in zip(works, ids, ons):
                on_topic_citers[i] = on
                affinity[i] = on / max(1, w.get("cited_by_count") or 0)
            seed_aff = sorted(on / max(1, seed_cited[s]) for s, on in zip(seed_ids, ons[len(ids):]))
            if seed_aff:
                bar = 0.5 * seed_aff[len(seed_aff) // 2]
        except SourceError as e:
            log.warning("foundations: affinity counts failed (%s); using co-citation ranking", e)
            affinity, bar = {}, None

    scored, seen = [], set()
    for w in works:
        wid = str(w["id"]).rsplit("/", 1)[-1]
        co = counts.get(w.get("id"), 0)
        if bar is not None:
            a = affinity.get(wid, 0.0)
            if a < bar:
                continue
            score = a * math.log10(on_topic_citers.get(wid, 0) + 1)
        else:
            a, score = None, co / math.log10((w.get("cited_by_count") or 0) + 10)
        authors = [x.get("author", {}).get("display_name") for x in (w.get("authorships") or [])[:12]]
        scored.append((score, {
            "paper_title": w.get("title") or "", "authors": ", ".join(x for x in authors if x) or "Unknown",
            "authors_json": [x for x in authors if x], "year": w.get("publication_year"),
            "citation_count": w.get("cited_by_count") or 0, "influential_citation_count": 0,
            "url": w.get("doi") or w.get("id"), "source": "openalex_foundations",
            "raw_data": {"id": w.get("id"), "doi": w.get("doi"), "co_citations": co, "seeds": len(seeds),
                         "rank_score": round(score, 3),
                         "topic_affinity": round(a, 3) if a is not None else None,
                         "affinity_bar": round(bar, 3) if bar is not None else None,
                         "abstract": _openalex_abstract(w.get("abstract_inverted_index"))[:4000],
                         "oa_pdf_url": openalex_any_pdf(w)},
        }))
    scored.sort(key=lambda x: -x[0])
    out = []
    for _, item in scored:
        key = _norm_title(item["paper_title"])   # OpenAlex holds duplicate records of some works
        if key not in seen:
            seen.add(key)
            out.append(item)
    return out[: k if bar is not None else min(k, 10)]


def collect_citations(db: Session, project_id, topic: str) -> dict:
    items = fetch_citations(topic, _limit())
    have = {_norm_title(t) for t in _existing(db, CitationRecord.paper_title, project_id)}
    inserted = 0
    for it in items:
        title = it.get("paper_title")
        if not title or _norm_title(title) in have:
            continue
        db.add(CitationRecord(project_id=project_id, topic=topic, paper_title=title,
                              authors=it.get("authors"), authors_json=it.get("authors_json"),
                              year=it.get("year"), citation_count=it.get("citation_count"),
                              influential_citation_count=it.get("influential_citation_count"),
                              source=it.get("source"), url=it.get("url"), raw_data=it.get("raw_data")))
        have.add(_norm_title(title))
        inserted += 1
    db.commit()
    return {"fetched": len(items), "inserted": inserted,
            "sources": sorted({i.get("source") or "?" for i in items})}


for _name, _fn in {
    "papers": collect_papers, "github": collect_github, "patents": collect_patents,
    "datasets": collect_datasets, "trends": collect_trends, "citations": collect_citations,
}.items():
    register_source(_name, _fn)
