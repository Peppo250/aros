"""Retrieval recall on held-out topics, with and without citation-graph foundations.

Calls AROS's collectors directly (no running pipeline, no LLM), so it is cheap enough to run
whenever retrieval changes. Gold: eval/gold/holdout.json (or --gold for another file).

    python eval/retrieval_holdout.py                  # all held-out topics
    python eval/retrieval_holdout.py --gold eval/gold/topics.json
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BACKEND = ROOT.parent / "src" / "backend"
sys.path.insert(0, str(BACKEND))
sys.path.insert(0, str(ROOT))

import metrics as M  # noqa: E402
from run_eval import is_relevant  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--gold", default=str(ROOT / "gold" / "holdout.json"))
    ap.add_argument("--topics", nargs="*")
    ap.add_argument("--out", default=str(ROOT / "results"))
    args = ap.parse_args()

    args.gold = str(Path(args.gold).resolve())
    os.chdir(BACKEND)
    try:
        from dotenv import load_dotenv
        load_dotenv(BACKEND / ".env")
    except ImportError:
        pass
    os.environ["AROS_FOUNDATIONS"] = "false"      # foundations are added below, measured separately
    logging.disable(logging.WARNING)
    from app.sources import collectors as C

    gold = json.loads(Path(args.gold).read_text("utf-8"))["topics"]
    rows = []
    for g in gold:
        if (args.topics and g["id"] not in args.topics) or not g.get("seminal_works"):
            continue
        t0 = time.perf_counter()
        papers = C.fetch_papers(g["topic"], C._limit())
        cits = C.fetch_citations(g["topic"], C._limit())
        base = [{"title": p.get("title") or "", "text": p.get("abstract") or ""} for p in papers]
        base += [{"title": c.get("paper_title") or "", "text": ""} for c in cits]
        found = C.openalex_foundations(cits, g["topic"])
        have = {M.norm_title(b["title"]) for b in base}
        extra = [{"title": f["paper_title"], "text": (f.get("raw_data") or {}).get("abstract") or "",
                  "affinity": (f.get("raw_data") or {}).get("topic_affinity")}
                 for f in found if M.norm_title(f["paper_title"]) not in have]

        def recall(items):
            hit = [w for w in g["seminal_works"] if any(M.title_match(w, i["title"]) for i in items)]
            return hit

        hit0, hit1 = recall(base), recall(base + extra)
        prec0 = sum(is_relevant(i, g) for i in base) / max(1, len(base))
        prec1 = sum(is_relevant(i, g) for i in base + extra) / max(1, len(base + extra))
        row = {"id": g["id"], "topic": g["topic"], "seconds": round(time.perf_counter() - t0, 1),
               "items": len(base), "foundations_added": len(extra),
               "works": len(g["seminal_works"]), "hits_without": len(hit0), "hits_with": len(hit1),
               "recall_without": len(hit0) / len(g["seminal_works"]),
               "recall_with": len(hit1) / len(g["seminal_works"]),
               "precision_without": prec0, "precision_with": prec1,
               "found_by_foundations": [w for w in hit1 if w not in hit0],
               "missed": [w for w in g["seminal_works"] if w not in hit1],
               "foundations": [(e["title"][:80], e["affinity"]) for e in extra]}
        rows.append(row)
        print(f"{g['id']:24s} recall {row['recall_without']:.0%} -> {row['recall_with']:.0%}  "
              f"precision {prec0:.0%} -> {prec1:.0%}  (+{len(extra)} foundations)", flush=True)

    total = sum(r["works"] for r in rows)  # topics without gold works are skipped
    agg = {"recall_without": sum(r["hits_without"] for r in rows) / max(1, total),
           "recall_with": sum(r["hits_with"] for r in rows) / max(1, total),
           "precision_without": sum(r["precision_without"] for r in rows) / max(1, len(rows)),
           "precision_with": sum(r["precision_with"] for r in rows) / max(1, len(rows))}
    out = Path(args.out) / f"holdout-{time.strftime('%Y%m%d-%H%M%S')}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"gold": args.gold, "aggregate": agg, "topics": rows}, indent=1), "utf-8")
    print(json.dumps(agg, indent=1))
    print("->", out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
