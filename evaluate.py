"""Compare the search modes on your own test questions (no LLM needed, so it is fast and light).

    python evaluate.py "My workspace" eval_questions.json

eval_questions.json = [{"question": "...", "contains": "a phrase that appears in the correct passage"}, ...]
Metrics: Hit@4 = share of questions whose correct passage is in the top 4 results;
         MRR = average of 1/rank of the correct passage (1 = always first, 0 = never found).
"""
import csv
import json
import sys
import time

import retrieval
import indexing
import workspaces

MODES = ["dense", "bm25", "hybrid", "hybrid+rerank", "graph", "smart"]


def rank_of(chunks, phrases):
    """1-based rank of the first result containing any phrase (case-insensitive), or 0."""
    phrases = [p.lower() for p in ([phrases] if isinstance(phrases, str) else phrases)]
    for i, c in enumerate(chunks, 1):
        text = c["text"].lower()
        if any(p in text for p in phrases):
            return i
    return 0


def evaluate(index, questions, modes=MODES, search=retrieval.hybrid_search):
    rows = []
    for mode in modes:
        ranks, t0 = [], time.perf_counter()
        for q in questions:
            ranks.append(rank_of(search(index, q["question"], mode=mode, rerank=None if mode == "smart" else False), q["contains"]))
        ms = (time.perf_counter() - t0) / max(len(questions), 1) * 1000
        n = max(len(ranks), 1)
        rows.append({"mode": mode, "hit@4": sum(1 for r in ranks if r) / n,
                     "mrr": sum(1 / r for r in ranks if r) / n, "ms": ms, "ranks": ranks})
    return rows


def summarise(rows, questions):
    """Per question type (exact / paraphrase / broad) and overall: Hit@4 and MRR for every mode."""
    types = ["all"] + sorted({q.get("type", "other") for q in questions})
    out = {}
    for t in types:
        idx = [i for i, q in enumerate(questions) if t == "all" or q.get("type", "other") == t]
        out[t] = [{"mode": r["mode"], "n": len(idx),
                   "hit": sum(1 for i in idx if r["ranks"][i]) / max(len(idx), 1),
                   "mrr": sum(1 / r["ranks"][i] for i in idx if r["ranks"][i]) / max(len(idx), 1)} for r in rows]
    return out


def markdown(rows, questions, ws_name, sources):
    lines = [f"# Retrieval evaluation - workspace '{ws_name}'", "",
             f"{len(questions)} questions over {len(sources)} documents. Hit@4 = correct passage in the top 4; MRR = mean 1/rank.", ""]
    for t, part in summarise(rows, questions).items():
        lines += [f"## {t} questions (n={part[0]['n']})", "", "| mode | Hit@4 | MRR |", "|---|---|---|"]
        lines += [f"| {p['mode']} | {p['hit']:.2f} | {p['mrr']:.2f} |" for p in part] + [""]
    lines += ["## Speed", "", "| mode | ms per question |", "|---|---|"]
    lines += [f"| {r['mode']} | {r['ms']:.0f} |" for r in rows]
    return "\n".join(lines) + "\n"


def main():
    if len(sys.argv) < 3:
        sys.exit('usage: python evaluate.py "<workspace name>" eval_questions.json')
    ws = next((w for w in workspaces.list_all() if w["name"].lower() == sys.argv[1].lower() or w["id"] == sys.argv[1]), None)
    if not ws:
        sys.exit("workspace not found. Available: " + ", ".join(w["name"] for w in workspaces.list_all()))
    questions = json.load(open(sys.argv[2], encoding="utf-8"))
    index = indexing.UserIndex(ws["id"])
    rows = evaluate(index, questions)
    print(f"\nWorkspace: {ws['name']}   questions: {len(questions)}   sources: {len(index.sources())}\n")
    for t, part in summarise(rows, questions).items():
        print(f"--- {t} (n={part[0]['n']}) ---")
        print(f"{'mode':<14} {'Hit@4':>7} {'MRR':>7}")
        for p in part:
            print(f"{p['mode']:<14} {p['hit']:>7.2f} {p['mrr']:>7.2f}")
        print()
    print("speed (ms/question): " + ", ".join(f"{r['mode']} {r['ms']:.0f}" for r in rows))
    open("eval_report.md", "w", encoding="utf-8").write(markdown(rows, questions, ws["name"], index.sources()))
    print("\nQuestions missed by every mode (check the question or the 'contains' phrase):")
    missed = [q["question"] for i, q in enumerate(questions) if all(r["ranks"][i] == 0 for r in rows)]
    print("\n".join("  - " + m for m in missed) or "  none")
    with open("eval_results.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["question"] + [r["mode"] + "_rank" for r in rows])
        for i, q in enumerate(questions):
            w.writerow([q["question"]] + [r["ranks"][i] for r in rows])
    print("\nSaved eval_results.csv (rank per question, 0 = not in the top 4) and eval_report.md (tables for your report).")


if __name__ == "__main__":
    main()
