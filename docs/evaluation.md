# AROS Evaluation

`eval/run_eval.py` runs real research jobs through the public API (or re-scores finished ones),
computes the metrics below and checks them against `eval/thresholds.json`, which was fixed
before the evaluation runs. Results go to `eval/results/<timestamp>/` (`report.md`,
`metrics.json`, one JSON per run).

```bash
python eval/run_eval.py                                  # start + score all gold topics
python eval/run_eval.py --topics rag gnn --runs 2
python eval/run_eval.py --score <run_id>=<topic_id> ...  # re-score finished runs
```

## Metrics

| Area | Metrics | How |
|---|---|---|
| Retrieval | Precision, Recall, F1, **F2** | Recall: share of each topic's canonical papers found (`eval/gold/topics.json`). Precision: share of retrieved literature judged on-topic by a vocabulary the ranker does not use. F2 weights recall, since discovery is the job. |
| Faithfulness | **ROUGE-1/2/L precision, BLEU-4**, supported-sentence ratio | The report is scored sentence by sentence against the best-matching collected source. There is no human-written gold dossier, so these measure how traceable the text is to sources, not similarity to a reference. |
| Hallucination | Citation precision | Cited finding ids (`S3-L1`) that point at quote-verified findings, plus quoted titles / patent numbers that match a collected item |
| Synthesis | Copy rate, concept coverage | Copy rate: sections with ROUGE-L ≥ 0.8 against an earlier stage. Concept coverage: share of the topic's key concepts the dossier discusses. |
| Deep reading | Full-text coverage, key-section rate, **quote verification**, findings per source | Share of selected sources read in full; share where results / discussion / limitations / future work / conclusion were found; share of findings whose quote was found in the paper |
| Directions | **Traceability**, multi-paper share, questions for the user | Share of directions addressing at least one verified limitation or open question; share combining problems from 2+ papers |
| Quality gates | Stage pass rate, mean score, repair rate | From AROS's own quality checks |
| Performance | p50/p95 run time, per-stage latency, collection overlap | Overlap: slowest collector ÷ wall clock of the collection phase (1.0 = fully parallel) |
| Reliability | Run success rate | Every run must finish |

## Latest results: round 5 (2026-12-01)

Same 5 topics, one Claude Sonnet 5.5 writer per topic through MCP, with every round-4 open item
addressed: foundations ranked by topic affinity, the repository filter, readers able to replace
off-topic papers, and the claim-support check in the pipeline. Run: `eval/results/20261201-165950/`.
**14 / 15 criteria met**; all 5 runs graded *pass* (100).

| Criterion | Round 5 | Round 4 | Target | |
|---|---|---|---|---|
| Run success rate | 100% | 100% | 100% | PASS |
| Retrieval precision | **94.8%** | 84.3% | ≥ 70% | PASS |
| Retrieval recall | **95.8%** (23/24) | 79.2% | ≥ 40% | PASS |
| Retrieval F2 | **0.96** | 0.80 | ≥ 0.45 | PASS |
| Citation precision | 99.6% | 100% | ≥ 90% | PASS |
| Semantic support (claims) | **83.3%** | 80.7%* | ≥ 70% | PASS |
| Evidence-base numbers correct | **100%** | 85.6%* | ≥ 90% | PASS |
| Cross-stage copy rate | 0% | 0% | ≤ 10% | PASS |
| Concept coverage | 93.3% | 90.0% | ≥ 60% | PASS |
| LLM stage pass rate | 100% | 100% | ≥ 80% | PASS |
| p95 run time | 53.7 min | 7.1 min | ≤ 30 min | **FAIL** (see below) |
| Read in full | 81.7% | 83.3% | ≥ 60% | PASS |
| Quote verification | 100% (253/253) | 100% | ≥ 90% | PASS |
| Direction traceability | 100% (34 directions) | 100% | ≥ 90% | PASS |
| Collection overlap | 1.00 | 1.00 | ≥ 0.9 | PASS |

\* Round-4 dossiers re-scored with the final round-5 claim-level metric. Round-2 dossiers under the same metric: 69.5% claim support, 83.0% correct evidence-base numbers.

| Topic | Recall (r4 → r5) | Read in full | Verified findings (W / L / Q) | Off-topic replaced | Claim support |
|---|---|---|---|---|---|
| federated learning | 6/6 → 6/6 | 11/12 | 46 (15 / 18 / 13) | 0 | 70% |
| retrieval-augmented generation | 4/6 → **5/6** | 12/12 | 59 (20 / 28 / 11) | 0 | 89% |
| graph neural networks | 5/6 → **6/6** | 10/12 | 65 (23 / 24 / 18) | **3** | 97% |
| diffusion models | 4/6 → **6/6** | 11/12 | 49 (17 / 24 / 8) | 0 | 81% |
| Edge AI mesh networks | n/a | 5/12 | 34 (12 / 16 / 6) | **1** | 80% |

**Held-out retrieval** (topics whose gold lists were written before AROS ran on them and that were
never used to tune anything: NeRF, contrastive self-supervised learning, speculative decoding,
knowledge distillation, vision transformers; `eval/retrieval_holdout.py`):
recall of key papers **23% → 70%** with foundations, precision 97% → 95%.

What changed and why:

* **Foundations are ranked by topic affinity** (share of a work's citers that are about the topic),
  with the cut-off set relative to the topic's own key papers instead of a fixed k. This replaced
  the round-4 rule whose size had been chosen while looking at the gold set. It found REALM, Neural
  Message Passing, score-based SDEs and classifier-free guidance, and generalises to the held-out
  topics. Seeds from Semantic Scholar are now matched to OpenAlex (before, foundations silently found
  nothing whenever Semantic Scholar answered first). Still missed: Self-RAG (2023), which the
  field's older key papers cannot cite.
* **Precision rose to 94.8%** because foundations no longer admit generic works (BERT, GPT-4,
  CLIP), and repositories must mention the topic's specific words (GNN: 25 → 12 repositories,
  dropping tutorials and LLM servers; Edge AI: 25 → 3).
* **Off-topic papers are replaced.** GNN readers rejected Chipclass, NeuroCoreX and an RVFL
  classifier and read PinSage, Spectral Networks and a GNN review instead; Edge AI's reader
  rejected CNN-Mesh (face landmarks).
* **Claim support is checked while writing.** The check sent back a GNN report with unsupported
  summary lines and a federated-learning report that stated a count AROS had not supplied; both
  were rewritten. Two false positives it raised (bare lists of finding ids, and statements about
  the dossier itself) were fixed in the shared checker.
* **Run time failed because of a bug introduced and fixed in this round.** The claim check embedded
  each run's evidence inside the submit request, and with five runs at once the embedding work
  queued behind itself (fusion p50 846 s, client time-outs, retried submits). It now starts
  embedding in the background when the writing task is handed out and shares one computation per
  run: a stage check takes about 20 s.

**Confirmation run after the fix, on a held-out topic** (*speculative decoding*: not in the tuning
set, gold list written beforehand; `eval/results/20261201-171600/`): grade pass (99.8); **6/6 key
papers found**, precision 100%; 12/12 papers read in full; 63/64 quotes verified; claim support
80.6%; evidence-base numbers 100% correct; **9.5 min end to end** (fusion check 54 s, report 30 s),
within the 30-minute target. The reader rejected a quantum error-correction "speculative window
decoder" paper as off-topic and AROS replaced it with *Blockwise Parallel Decoding*, one of the gold
key papers.

Still open:

* **No patents in any run.** The keyless patent sources returned nothing for all five topics; a
  free `PATENTSVIEW_API_KEY` is needed. The dossiers say patent white space is unverified.
* **Edge AI** stays at 5/12 read in full (IEEE/ACM papers without open copies).
* **Writers may still keep loosely related papers** (RAG kept a multimodal-anonymisation paper,
  diffusion an autoregressive one); the off-topic flag is used only for clear mismatches.

## Earlier results: round 4 (2026-12-01)

Same 5 topics and the same setup as round 2 (one Claude Sonnet 5.5 writer per topic through MCP),
this time with citation-graph foundations on, the stricter dataset filter, stem matching, on-topic
recent papers read first, and an OpenAlex API key. Run: `eval/results/20261201-155028/`.
**13 / 14 criteria met.** All 5 runs graded *pass* (100), and all 35 LLM stages were accepted on
the first attempt.

| Criterion | Round 4 | Round 2 | Target | |
|---|---|---|---|---|
| Run success rate | 100% | 100% | 100% | PASS |
| Retrieval precision | 84.3% | 91.8% | ≥ 70% | PASS |
| Retrieval recall | **79.2%** (19/24) | 62.5% | ≥ 40% | PASS |
| Retrieval F2 | **0.80** | 0.67 | ≥ 0.45 | PASS |
| Citation precision | **100%** | 99.3% | ≥ 90% | PASS |
| Semantic support ratio | **62.9%** | 53.9% | ≥ 70% | **FAIL** |
| Cross-stage copy rate | 0% | 0% | ≤ 10% | PASS |
| Concept coverage | **90.0%** | 86.7% | ≥ 60% | PASS |
| LLM stage pass rate | 100% | 100% | ≥ 80% | PASS |
| p95 run time | 7.1 min | 6.3 min | ≤ 30 min | PASS |
| Read in full | **83.3%** (50/60) | 75% | ≥ 60% | PASS |
| Quote verification | **100%** (263/263) | 98.4% | ≥ 90% | PASS |
| Direction traceability | 100% (36 directions) | 100% | ≥ 90% | PASS |
| Collection overlap | 1.00 | 1.00 | ≥ 0.9 | PASS |

| Topic | Read in full | Verified findings (W / L / Q) | Directions | Multi-paper | Recall (r2 → r4) |
|---|---|---|---|---|---|
| federated learning | 12/12 | 60 (17 / 24 / 19) | 7 | 86% | 6/6 → 6/6 |
| retrieval-augmented generation | 11/12 | 58 (23 / 25 / 10) | 7 | 86% | 2/6 → 4/6 |
| graph neural networks | 11/12 | 52 (18 / 18 / 16) | 8 | 63% | 4/6 → 5/6 |
| diffusion models | 11/12 | 59 (20 / 30 / 9) | 7 | 86% | 3/6 → 4/6 |
| Edge AI mesh networks | 5/12 | 34 (15 / 12 / 7) | 7 | 71% | n/a |

What changed and why:

* **Recall** rose because of the foundations step (works the topic's key papers commonly cite,
  ranked by co-citations / log(citations)). It found DPR and RETRO for RAG. *Caveat:* its size
  (k = 10) was chosen while looking at the gold set, so this recall gain is optimistic. Still missed:
  REALM, Self-RAG, Neural Message Passing, score-based SDEs, classifier-free guidance.
* **Precision** dropped 7.5 points. The foundations step adds general background works (for
  example the TTUR/FID paper for diffusion) that the gold vocabulary does not count as on-topic.
* **Semantic support** went up 9 points but is still below target. The remaining unsupported
  sentences are statements about AROS's own evidence base ("zero patents were collected") and
  compressed synthesis across several papers, not invented claims. Every cited finding id and
  every quote verified.
* **Edge AI** improved from 3 to 5 of 12 read in full. The rest are IEEE/ACM papers that block
  automated downloads and have no open copy. This limit is structural.

Problems the writers flagged (open):

* *Homonyms:* for Edge AI, "CNN-Mesh" (a facial-mesh paper) was selected because it matches
  "mesh"; for GNN, two recent papers (NeuroCoreX, Chipclass) are only loosely related.
* *GitHub noise* for multi-word topics: repositories match one or two of the words.
* *Empty sources:* RAG and diffusion got no patents (and RAG no datasets). The dossiers mark
  patent white-space claims as provisional rather than inventing them.

## Earlier results: deep reading (2026-12-01, round 2)

Same 5 topics, assistant-written through MCP (one Claude Sonnet 5.5 agent per topic) with the
deep-reading pipeline: 12 key sources per topic downloaded and sectioned, findings extracted with
verified quotes, and directions traced to them. Run: `eval/results/20261201-143029/`.
**13 / 14 criteria met.**

| Criterion | Result | Target | |
|---|---|---|---|
| Run success rate | 100% (5/5) | 100% | PASS |
| Retrieval precision | 91.8% | ≥ 70% | PASS |
| Retrieval recall | **62.5%** (was 33%) | ≥ 40% | PASS |
| Retrieval F2 | **0.67** (was 0.38) | ≥ 0.45 | PASS |
| Citation precision | **99.3%** (165/166 cited finding ids verified) | ≥ 90% | PASS |
| Supported-sentence ratio | 4.0% | ≥ 30% | FAIL (see below) |
| Cross-stage copy rate | 0% | ≤ 10% | PASS |
| Concept coverage | **86.7%** (was 66.7%) | ≥ 60% | PASS |
| LLM stage pass rate | 100% (35/35 stages accepted first time) | ≥ 80% | PASS |
| p95 run time | 6.3 min (p50 5.0) | ≤ 30 min | PASS |
| **Read in full** | **75%** (45/60 sources) | ≥ 60% | PASS |
| **Quote verification** | **98.4%** (254 verified findings) | ≥ 90% | PASS |
| **Direction traceability** | **100%** (34 directions) | ≥ 90% | PASS |
| Collection overlap | 1.00 | ≥ 0.9 | PASS |

| Topic | Read in full | Verified findings (works / limitations / open) | Directions | Multi-paper | Recall |
|---|---|---|---|---|---|
| federated learning | 11/12 | 51 (16 / 22 / 13) | 7 | 71% | 6/6 |
| retrieval-augmented generation | 11/12 | 62 (19 / 32 / 11) | 7 | 71% | 2/6 |
| graph neural networks | 9/12 | 58 (19 / 23 / 16) | 6 | 83% | 4/6 |
| diffusion models | 11/12 | 53 (18 / 26 / 9) | 7 | 71% | 3/6 |
| Edge AI mesh networks | 3/12 | 30 (14 / 12 / 4) | 7 | 100% | n/a |

What a dossier now contains (from the GNN run): limitations in the authors' own words, e.g.
*[S1-L2] GCN "does not naturally support edge features and is limited to undirected graphs"*;
directions built on them, e.g. *D1 Depth-aware full-graph vs mini-batch GNN training*, which
addresses S3-L1, S3-L2, S1-L1 and S11-Q1, builds on S11-W1 and S11-W2, and comes with a concrete
first experiment and risks; and questions that steer the user (goal, compute, data, timeline).

### Findings from this round (fixed unless noted)

* **Edge AI is only 25% read in full.** Its key sources are recent IEEE/ACM papers that refuse
  automated downloads (HTTP 418/403) and have no arXiv preprint. AROS labels them abstract-only.
  This is a real coverage limit for non-arXiv fields.
* A report cited `S10-L1`, a finding AROS had *rejected* because its quote was not in the paper.
  Reports now fail the quality check when they cite unknown or unverified finding ids, and the
  section is repaired.
* Generic, massively cited papers (T5, *Foundation Models*, LeCun 1998) were selected as
  "canonical" because they mention the topic's words in passing. Canonical works now need the
  topic's keywords in the title as well.
* arXiv downloads timed out on a slow link, and DALL·E 2 is over 30 MB. Downloads now use longer
  timeouts with a retry and a 60 MB cap. Diffusion went from 50% to 92% read in full.
* "Not yet read" was stored as JSON null, which an SQL `IS NULL` query misses, so one run's reading
  stage closed empty. The query was fixed and the run reopened before any writing.
* Writers flagged loosely related recent papers being read (a spiking-network FPGA emulator for
  GNN). Clearly on-topic papers are now read first. **Not yet re-measured.**
* Writers flagged noisy dataset evidence (Hugging Face returns unrelated datasets for some
  topics). **Open**; the dossiers already say so.
* **Supported-sentence ratio fell to 4%.** The reports now synthesize across 254 verified
  findings rather than echoing abstracts, so few sentences reuse a source's word pairs. Faithfulness
  is now enforced by quote verification (98.4%) and cited-id precision (99.3%) instead. This
  lexical metric should be replaced by a semantic one (NLI or an LLM judge).

### Round 3: open items (2026-12-01)

| Item | Status | Evidence |
|---|---|---|
| Noisy datasets | **Fixed** | A dataset now needs an on-topic description, or a strict name match plus real usage and a description that mentions the topic. Self-referencing repo ids are ignored. Federated learning: 11 → 3 genuine datasets (Northwind junk gone). GNN: 8 → 2. Diffusion: 15 → 8. |
| Keyword matcher too loose | **Fixed** | Stem matching replaces prefix matching ("graphics" ≠ "graph"); hyphenated terms match their parts |
| Edge AI read in full: 25% | **Improved, partly structural** | The landing-page `citation_pdf_url` / HTML article fallback, all OpenAlex copies, and optional Unpaywall: 3 → 4 of 12 on the same sources. The rest are IEEE/ACM (HTTP 418/403), JavaScript bot checks (202), or have no open copy anywhere. |
| RAG recall 2/6 | **Fixed (round 4)** | Citation-graph foundations (co-citation, ranked by specificity), now on by default (`AROS_FOUNDATIONS`). Measured in round 4: RAG 2 → 4 of 6, overall recall 62.5% → 79.2%. |
| On-topic recent papers read first; final batch counts | **Fixed (round 4)** | Measured in round 4: read in full 75% → 83%; the final reading batch reports verified quote counts. Some loosely related papers still get through (see round 4). |
| Lexical supported-sentence metric | **Replaced; still below target** | New metric: semantic support with `nomic-embed-text`, threshold 0.71 calibrated on 254 claim/quote pairs vs other-topic evidence (AUC 0.93, TPR 0.79, TNR 0.98; `eval/semantic_calibration.json`). Scoped to descriptive sections (plans and roadmaps are advice, judged by direction traceability), with citation-level attribution. Round-2 dossiers: **53.9%** (target 70%, **FAIL**). The remaining unsupported sentences are mostly statements about AROS's own evidence base ("the graph has 100 nodes", "zero patents") and compressed synthesis, not fabricated claims. |
| Leftover runs | **Fixed** | New `DELETE /research-runs/{id}` (run, project data, vectors, graph nodes). Removed 8 stale runs and their data. Found and fixed a bug: deletion skipped project data because the session does not autoflush. |
| Keyless OpenAlex quota | **Fixed** | `OPENALEX_API_KEY` is supported everywhere OpenAlex is called; round 4 ran with a key. |

## Earlier results: 2026-12-01 round 1, assistant-written (Claude Sonnet 5.5 via MCP)

5 topics (federated learning, retrieval-augmented generation, graph neural networks, diffusion
models, Edge AI mesh networks). Each was started through the MCP server with
`writer="assistant"`; one Sonnet agent per topic wrote the five stages through
`get_synthesis_task` / `submit_synthesis`. Run: `eval/results/20261201-134925/`.

| Criterion | Result | Target | |
|---|---|---|---|
| Run success rate | 100% (5/5) | 100% | PASS |
| Retrieval precision | 92.0% | ≥ 70% | PASS |
| Retrieval recall | 33.3% | ≥ 40% | FAIL (fixed, see below) |
| Retrieval F2 | 0.38 | ≥ 0.45 | FAIL (fixed, see below) |
| Citation precision | 100% (18/18 quoted titles verified) | ≥ 90% | PASS |
| Supported-sentence ratio | 12.3% | ≥ 30% | FAIL (see below) |
| Cross-stage copy rate | 0% | ≤ 10% | PASS |
| Concept coverage | 66.7% | ≥ 60% | PASS |
| LLM stage pass rate | 100% (25/25 stages accepted first time, mean score 99.8) | ≥ 80% | PASS |
| p95 run time | 9.6 min (p50 2.9 min) | ≤ 30 min | PASS |
| Collection overlap | 1.00 (6 collectors in ~11 s) | ≥ 0.9 | PASS |

Other measurements: report ROUGE-1 precision 0.44, ROUGE-2 0.09, ROUGE-L 0.34, BLEU 0.17;
quality grades 5 × pass; repair rate 0%.

### Earlier baseline: AROS writing with a local 8B model (Remnant / Qwen3-8B, before the fixes)

| | Local 8B model | Sonnet via MCP |
|---|---|---|
| Run time | 20–25 min per topic | 2.5–11 min |
| Copy rate between stages | 59% before the fixes, 2.6% after | 0% |
| Stages accepted without repair | ~20% | 100% |
| Grade | pass/warn | 5 × pass |

### Reading the failures

* **Recall (33%).** Canonical papers such as McMahan et al.'s FedAvg paper and *Graph Attention
  Networks* were missed. Semantic Scholar rate-limits keyless use, and the OpenAlex fallback ranks
  by text match, not influence. **Fixed after this run:** citations now also pull the topic's
  most-cited works from OpenAlex. Measured on the retrieval step alone, recall went from **8/24
  to 15/24 (62.5%)**: federated learning 3→6/6, GNN 2→4/6, diffusion 1→3/6. RAG stayed at
  2/6, because its canonical papers (REALM, DPR, RETRO) don't use the topic's words, which is a
  limit of keyword retrieval. The dossiers above were built before the fix, so re-run the
  evaluation to see the end-to-end effect.
* **Supported-sentence ratio (12%).** Sonnet writes analysis in its own words. A sentence counts
  as "supported" only when a fifth of its word pairs appear verbatim in one source, which rewards
  copying: the local 8B model scored 39% largely by paraphrasing abstracts closely. Citation
  precision (100%) and grounding checks are the better hallucination guards here. A semantic
  faithfulness check (NLI or an LLM judge) is the right next step for this metric. The threshold
  was left as set.
* **Overlap.** This first scored at 0.49. That was a measurement artifact: three runs were
  resumed after server restarts and reused collectors with older timestamps. The harness now
  measures only the latest attempt's collectors. Uninterrupted runs were at 1.00 from the start.

### Issues the evaluation found in AROS itself (all fixed)

* Evidence context was cut at 12,000 characters by dropping whole blocks, so datasets and trends
  never reached the writer. It now trims the overflowing block instead, and assistant-written
  runs get 40,000 characters (`AROS_CLIENT_CONTEXT_CHARS`).
* `resume` left the stale "failed" status visible until the run got a slot. It now shows `queued`
  immediately.
* A writer placed `confidence` outside `sections` and it was silently ignored. The task
  instructions now say every field goes inside `sections`.
