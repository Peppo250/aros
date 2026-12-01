# AROS Quality Standards

Every research run is held to the standards below. They are enforced in code
(`src/backend/app/pipeline/quality.py`), every threshold is configurable through
an environment variable, and the result is recorded per run and exposed at
`GET /research-runs/{run_id}/quality`.

The principle: **AROS would rather stop than make something up.** A thin or
off-topic evidence base produces a failed run with a clear reason, never a
confident-sounding dossier.

---

## 1. Evidence gate (between collection and analysis)

Runs after all collectors finish and before any LLM synthesis.

| Standard | Default | Env var | On failure |
|---|---|---|---|
| Minimum evidence items across all enabled sources | 8 | `AROS_MIN_EVIDENCE` | **Run stops** (`insufficient_evidence`) |
| Share of papers/citations/trends covering ≥ half of the topic's key terms | ≥ 50% | `AROS_MIN_RELEVANCE` | Warning (`low_relevance`) |
| Each enabled source returned something | — | — | Warning (`empty_source`) |

A single source being down (rate limit, outage, missing API key) never fails a
run: collectors are independent and optional. The gate decides whether what
*did* arrive is enough.

## 2. Collection standards (per source)

* **Topic-agnostic ranking.** Every item is scored by how many of the topic's
  key terms it covers (`topic_relevance`), with word-boundary and plural
  handling. Nothing is tuned to a particular topic.
* **Relevance floors.** Datasets need ≥ 34% keyword coverage, citations ≥ 25%,
  trends ≥ 50%. Patents pass a lexical pre-filter, then LLM validation (≥ 6/10).
* **No silent acceptance.** If LLM patent validation fails, patents fall back to
  lexical relevance. They are never accepted by default.
* **De-duplication** by normalized title / URL / patent number, within and
  across runs of the same project.
* **Fallbacks:** Semantic Scholar → OpenAlex; arXiv AND-query → OR-query for
  very specific topics; keyed patent APIs → Google Patents / Europe PMC.
* **Canonical works.** Citations include the topic's most-cited works. Those must cover all
  (≤ 3 keywords) or all-but-one of the topic's keywords in title+abstract, *and* half of them
  in the title. This keeps out massively cited general papers that mention the topic's words
  in passing.

* **Datasets.** A Hugging Face dataset is kept only when its *description* covers the topic
  (all keywords for topics of up to 3 words, all but one for longer), or when its name matches
  strictly, people use it (downloads or likes) and the description at least mentions the topic.
  URLs and repo ids are removed from descriptions first, because auto-generated cards quote their
  own name.
* **Keyword matching** compares word stems (networks→network, images→image, learned→learn), not
  prefixes, so "graphics" does not count as "graph". A hyphenated topic term also counts when its
  parts appear separately.
* **Foundations via the citation graph** (`AROS_FOUNDATIONS`, on by default). Keyword search
  misses a field's canonical papers when they don't use the topic's words (REALM, DPR, RETRO for
  RAG). AROS takes the topic's key papers as seeds, collects the works several of them cite, and
  ranks those by **topic affinity**: the share of a work's citers that are themselves about the
  topic (one grouped OpenAlex query). Generic works (BERT, GPT-4, CLIP) and general benchmarks have
  low affinity. A work is kept when its affinity is at least half the seeds' median, so the bar is
  set by the topic's own key papers rather than a tuned constant; at most 15 are added. Seeds from
  Semantic Scholar are matched to OpenAlex by DOI or exact title. Validated on 5 held-out topics
  whose gold lists were written before the method saw them: recall of key papers 23% → 70%
  (`eval/retrieval_holdout.py`).
* **Repositories.** A GitHub repository must cover at least half of the topic's keywords and at
  least half of its *specific* ones. Words that are too common in ML to identify a topic on their
  own (AI, model, network, neural, learning, generation, ...: a fixed, generic list) don't count as
  specific, so "graph neural networks" needs "graph" and "Edge AI Mesh Networks" needs "edge" or
  "mesh". This removes tutorials, LLM servers and awesome-lists that only share generic words.

## 2b. Deep-reading standards (what works, what doesn't, what is open)

AROS reads its 12 most important sources in full (`AROS_DEEP_READ_N`): the field's most-cited
on-topic works plus the most relevant recent papers.

| Standard | How it is enforced |
|---|---|
| Read the paper, not just the abstract | Tried in order: the open-access PDF from arXiv, OpenAlex (any of a work's copies: publisher, repository, Zenodo) or Semantic Scholar; Unpaywall (only when `UNPAYWALL_EMAIL` is set); the arXiv preprint (title lookup); and the article's landing page, via its `citation_pdf_url` tag or else the article HTML itself. The share read in full is reported per run, and abstract-only sources are labelled with the reason (paywall, bot block, no open copy). |
| Read the right parts | Sections are detected (results, discussion, limitations, future work, conclusion), plus limitation passages found by cue words when headings are missing |
| Every finding is real | Each "works / limitation / open question" item must carry a quote from the paper. AROS checks the quote against the paper's text (verbatim, ignoring whitespace, case, punctuation and PDF ligatures, or ≥ 90% of its 5-word sequences). Unverified items are kept out of every later stage. A batch below 70% verified is rejected with the failing quotes listed. |
| Directions are traceable | Each research direction must address at least one *verified* limitation or open question by id. Directions addressing problems shared by several papers are counted. Unknown ids, non-problem ids, vague rationales and missing first experiments are rejected. |
| Off-topic papers are replaced, not read | The reader can mark a paper that only shares a word with the topic (a facial "mesh" paper for mesh networking) as off-topic with a reason. It is kept out of every later stage and the next-best candidate is downloaded and read instead (at most 3 per run). |
| The user is steered, not lectured | 2-5 questions for the user (goals, data, compute, expertise, timeline) that decide between the directions |

## 3. LLM section standards (fusion, gap, novelty, patent opportunity, report)

Every structured report is validated before it is stored:

| Check | Standard | Severity |
|---|---|---|
| Parseable | Output contains a valid JSON object | error |
| Complete | Every required section present and non-empty | error |
| Not filler | No template echoes (`"reasoning..."`, `N/A`, `[insert ...]`) | error |
| No leakage | No `<think>` blocks or raw JSON inside a section | error |
| Scores in range | 0-100 scores numeric and in range; confidence 0-1 | error / warn |
| Depth | Each section ≥ 150 chars (`AROS_MIN_SECTION_CHARS`); short-form fields ≥ 40 | warn |
| Distinct | No two sections near-identical | error |
| Original | No section copied verbatim from an earlier stage's report | error |
| Grounded | Names ≥ N specific collected items: papers, repos, patents, datasets (`AROS_MIN_GROUNDING`, 3 for fusion; 1-2 downstream) | error if none, warn if fewer |
| **Claims supported** | Fusion and the report's summary, landscape and gaps: ≥ 70% of claims about the field must match the evidence by meaning (an abstract sentence, a verified quote, or the findings the sentence cites, singly or together), at an embedding similarity calibrated on real claim/quote pairs (`AROS_MIN_CLAIM_SUPPORT`, `AROS_CLAIM_SUPPORT_THRESHOLD`) | error, with the unsupported sentences listed |
| **Numbers are real** | Every number stated about the evidence base (counts, stars, citations, graph statistics) must be one AROS supplied in the prompt | error |

**Claim support** (`app/pipeline/claims.py`, shared with the evaluation). Each sentence is
classified: a *claim* about the field or a paper is checked by meaning; a *statement about the
evidence base* ("the graph has 78 nodes", "FATE has 6,110 stars") is checked exactly against the
numbers AROS supplied, which are recorded per stage (`quality_metrics.supplied_numbers`) so anyone
can audit them; AROS's own *assessments* (novelty, confidence, priorities) are not claims about the
literature and are judged by direction traceability instead. The threshold is calibrated for
`nomic-embed-text`; with another embedding model the check is skipped unless
`AROS_CLAIM_SUPPORT_THRESHOLD` is set.

**Repair loop.** If a report fails, the model is shown its own answer together
with the exact list of problems and asked for a corrected version
(`AROS_LLM_REPAIR_ATTEMPTS`, default 1). The best-scoring attempt is kept. If
it still has errors, the stage is marked **degraded** (output kept, issues
recorded) rather than silently passing.

**Prompting rules applied to every model:**
* Stages after fusion receive a digest of the key evidence (top papers, repos,
  patents and datasets, by name) along with the earlier reports. Without it,
  later stages only see earlier LLM summaries and tend to copy or generalise
  instead of citing sources.
* JSON mode is requested from the provider (Ollama grammar, OpenAI
  `response_format`) and parsing still tolerates code fences, chatter and
  trailing commas.
* Example JSON with sample values is stripped from prompts. Small models copy
  example scores such as `85` verbatim.
* List or dict values are rendered as readable markdown, never Python reprs.

**Confidence is capped by evidence.** The stored confidence is
`min(model's self-reported confidence, evidence_confidence)`, where evidence
confidence combines source breadth (how many sources returned data) and depth
(volume per source, saturating at 20). A model cannot claim 0.9 confidence on
three papers.

## 4. Run-level grade

`run.quality.grade` is computed when the run ends:

* **pass**: final report produced, every LLM stage met its standard, mean stage score ≥ 80
* **warn**: report produced, but some stage is degraded or scored < 80
* **fail**: no report (gate stopped the run, or a required stage failed)

Stage score = 100 − 15 × errors − 5 × warnings.

## 5. Reliability & performance standards

| Standard | Implementation |
|---|---|
| Independent work runs concurrently | 6 collectors in parallel; embedding and graph run alongside each other; patent providers and query expansion run concurrently |
| One slow or broken source can't fail the run | Collectors optional, 1 retry with backoff; HTTP 429/5xx retried, honouring `Retry-After` |
| Optional infrastructure | Qdrant / Neo4j unreachable → stage `skipped`, run continues |
| Bounded cost per call | Reports ≤ `AROS_LLM_MAX_TOKENS`; small JSON jobs ≤ 500-800 tokens |
| GPU-friendly | Local Ollama calls serialized per model (`AROS_LLM_CONCURRENCY`); remote APIs default to 4 |
| Resumable | `POST /research-runs/{id}/resume` re-runs only failed/unfinished stages |
| Observable | Per-stage status, attempts, duration, output metrics, quality score and issues in `research_run_stages` |
| Reproducible | Each run stores the models, sources and thresholds it used (`run.config`) |

## 6. Verifying the standards

```bash
# Unit tests: scheduler, quality gates, provider layer, regression tests (no services needed)
DATABASE_URL=sqlite:// python -m pytest tests/unit -q

# End-to-end against a running backend
curl -X POST localhost:8000/research/start -H 'Content-Type: application/json' -d '{"topic":"Edge AI Mesh Networks"}'
curl localhost:8000/research-runs/<run_id>            # live stage progress
curl localhost:8000/research-runs/<run_id>/quality    # full quality report
```
