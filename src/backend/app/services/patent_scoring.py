import re
from app.llm.client import generate_json

def validate_patents_batch(patents: list, topic: str, batch_size: int = 12) -> dict:
    """LLM relevance check, in small batches so prompts fit any model's context.

    Returns {patent_number: {"validation_score": 0-10, "reasoning": str}} only for
    patents the model actually scored. Callers fall back to lexical relevance for
    the rest; nothing is auto-approved on failure.
    """
    if not patents:
        return {}
    system_prompt = (
        "You are a patent relevance examiner. For each patent, judge whether it is genuinely about the "
        "research topic's technical field. Score 0-10: >= 6 relevant, < 6 irrelevant or a weak match. "
        "Be strict about homonyms: a patent that shares a word with the topic but belongs to a different "
        "field (e.g. a surgical 'mesh' for a networking topic) is irrelevant. "
        'Return JSON: {"<patent number>": {"validation_score": <0-10>, "reasoning": "<one sentence>"}, ...}'
    )
    def judge(batch: list) -> tuple[list, dict | None]:
        listing = "\n\n".join(
            f"Number: {p.get('patent_number')}\nTitle: {p.get('title')}\n"
            f"Abstract: {(p.get('abstract') or '')[:500]}"
            for p in batch
        )
        try:
            return batch, generate_json(
                [{"role": "system", "content": system_prompt},
                 {"role": "user", "content": f"Topic: {topic}\n\nPatents:\n{listing}"}],
                expect=dict, role="fast", max_tokens=60 * batch_size + 100,
            )
        except Exception as e:  # noqa: BLE001
            print(f"Patent validation batch failed ({e}); lexical fallback will be used for {len(batch)} patents")
            return batch, None

    # Batches are independent: run them concurrently (the LLM client's per-service
    # limit keeps a local GPU serialized, hosted APIs run them in parallel).
    from concurrent.futures import ThreadPoolExecutor

    batches = [patents[i:i + batch_size] for i in range(0, len(patents), batch_size)]
    with ThreadPoolExecutor(max_workers=min(len(batches), 4)) as pool:
        judged = list(pool.map(judge, batches))

    results: dict = {}
    for batch, data in judged:
        if data is None:
            continue
        wanted = {str(p.get("patent_number")) for p in batch}
        for num, info in data.items():
            if str(num) not in wanted:
                continue
            if isinstance(info, (int, float)):
                info = {"validation_score": info}
            if isinstance(info, dict):
                try:
                    score = float(info.get("validation_score", info.get("score")))
                except (TypeError, ValueError):
                    continue
                results[str(num)] = {"validation_score": max(0.0, min(10.0, score)),
                                     "reasoning": str(info.get("reasoning", ""))[:300]}
    return results


def calculate_scores(patents: list, topic: str, queries: list) -> list:
    """
    Calculates relevance, novelty, priority art overlap, and commercial scores for a patent dataset.
    """
    scored_patents = []
    for p in patents:
        abstract = p.get("abstract") or ""
        title = p.get("title") or ""
        
        topic_words = set(re.findall(r'\w+', topic.lower()))
        abstract_words = set(re.findall(r'\w+', abstract.lower() + " " + title.lower()))
        
        stopwords = {"the", "a", "of", "and", "in", "to", "for", "with", "on", "at", "by", "an", "is", "this", "that", "it"}
        topic_words = topic_words - stopwords
        abstract_words = abstract_words - stopwords
        
        intersection = topic_words.intersection(abstract_words)
        union = topic_words.union(abstract_words)
        semantic_sim = len(intersection) / len(union) if union else 0.0
        semantic_sim = min(semantic_sim * 3.0, 1.0)
        
        matched_queries = 0
        for q in queries:
            if q.lower() in abstract.lower() or q.lower() in title.lower():
                matched_queries += 1
        keyword_overlap = matched_queries / len(queries) if queries else 0.0
        
        citations = p.get("citations_count") or 0
        citation_strength = min(citations / 50.0, 1.0)
        
        date_str = p.get("publication_date") or ""
        year_match = re.search(r'\d{4}', date_str)
        if year_match:
            year = int(year_match.group(0))
            if year >= 2024:
                recency = 1.0
            elif year >= 2020:
                recency = 0.8
            elif year >= 2015:
                recency = 0.5
            else:
                recency = 0.2
        else:
            recency = 0.5
            
        assignee_name = str(p.get("assignee") or "").lower()
        tech_leaders = ["google", "apple", "microsoft", "intel", "samsung", "qualcomm", "huawei", "ibm", "cisco", "nvidia", "amazon", "ericsson", "nokia"]
        is_leader = any(leader in assignee_name for leader in tech_leaders)
        assignee_importance = 1.0 if is_leader else 0.5
        
        relevance_score = (
            0.50 * semantic_sim +
            0.20 * keyword_overlap +
            0.15 * citation_strength +
            0.10 * recency +
            0.05 * assignee_importance
        )
        
        prior_art_overlap = min(semantic_sim * 0.7 + keyword_overlap * 0.3, 1.0)
        novelty_contribution = 1.0 - prior_art_overlap
        commercial_impact = (assignee_importance * 0.4) + (citation_strength * 0.4) + (recency * 0.2)
        
        p["relevance_score"] = float(round(relevance_score, 3))
        p["novelty_contribution_score"] = float(round(novelty_contribution, 3))
        p["commercial_impact_score"] = float(round(commercial_impact, 3))
        p["prior_art_overlap_score"] = float(round(prior_art_overlap, 3))
        
        scored_patents.append(p)
        
    return scored_patents
