"""Calibrate the semantic-support threshold, independently of the reports being scored.

Positives: each verified finding's claim (the reader's own words) vs that finding's verified
quote, i.e. a paraphrase of real evidence. Negatives: the same claims vs the evidence of a
*different* topic's run, which is unsupported by construction. The threshold that best separates
the two (balanced accuracy) is written to eval/semantic_calibration.json and used by run_eval.

    python eval/calibrate_semantic.py <run_id> <run_id> ...   (2+ runs on different topics)
"""
from __future__ import annotations

import json
import os
import random
import sys
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent))
import metrics as M  # noqa: E402

API = os.getenv("AROS_API", "http://localhost:8000")
OUT = Path(__file__).resolve().parent / "semantic_calibration.json"


def readings(run_id: str) -> dict:
    return httpx.get(f"{API}/research-runs/{run_id}/readings", timeout=60).json()


def evidence_texts(run_id: str) -> list[str]:
    ev = httpx.get(f"{API}/research-runs/{run_id}/evidence", timeout=60).json()
    texts = []
    for i in ev["items"]:
        texts += M.sentences(f"{i.get('title') or ''}. {i.get('text') or ''}")
    rd = readings(run_id)
    texts += [f["quote"] for r in rd["readings"] for f in (r["findings"] or []) if f.get("verified")]
    return texts


def main() -> None:
    runs = sys.argv[1:]
    if len(runs) < 2:
        sys.exit("give at least two run ids on different topics")
    random.seed(7)
    claims, quotes, pools = {}, {}, {}
    for r in runs:
        fs = [f for x in readings(r)["readings"] for f in (x["findings"] or []) if f.get("verified")]
        claims[r] = [f["claim"] for f in fs]
        quotes[r] = [f["quote"] for f in fs]
        pools[r] = evidence_texts(r)
    pos, neg = [], []
    for i, r in enumerate(runs):
        other = runs[(i + 1) % len(runs)]
        c_vec = M.embed(claims[r])
        q_vec = M.embed(quotes[r])
        # positive: claim vs its own quote (pairwise cosine)
        for cv, qv in zip(c_vec, q_vec):
            pos.append(M.max_similarities([cv], [qv])[0])
        # negative: claim vs the best match anywhere in another topic's evidence
        neg += M.max_similarities(c_vec, M.embed(pools[other]))
        print(f"{r}: {len(c_vec)} claims, other-topic pool {len(pools[other])}", flush=True)
    cal = M.best_threshold(pos, neg)
    cal.update({"model": os.getenv("EVAL_EMBED_MODEL", "nomic-embed-text"), "runs": runs,
                "pos_mean": round(sum(pos) / len(pos), 4), "neg_mean": round(sum(neg) / len(neg), 4)})
    OUT.write_text(json.dumps(cal, indent=2), encoding="utf-8")
    print(json.dumps(cal, indent=2))


if __name__ == "__main__":
    main()
