"""Stage 4 - grounded, cited answer generation."""
import re

import config
import llm
import privacy
import retrieval

SYSTEM = (
    "You answer questions using ONLY the numbered excerpts provided. "
    "Cite sources inline as [1], [2]. If the excerpts do not contain the answer, reply exactly: "
    "\"I could not find this in the uploaded documents.\" Never use outside knowledge. "
    "Be concise: about 120 words at most; when explaining several items, give one short line per item. "
    "Earlier turns of the chat (if any) only show what a follow-up question refers to; still answer from the excerpts."
)
SUMMARY_SYSTEM = (
    "Summarise ONLY the numbered excerpts provided, as 4-6 short bullet points. "
    "Cite sources inline as [1], [2]. Do not add outside knowledge."
)
PROBLEM_SYSTEM = (
    "The user gives a maths or science problem. Do NOT solve it and do not compute any number. "
    "Using ONLY the numbered excerpts, list the formulas, definitions or theorems that apply, quoting each formula exactly "
    "as written with its citation [1], [2], and add one short line on how it connects to the problem. "
    "If no excerpt contains a relevant formula or definition, reply exactly: "
    "\"I could not find this in the uploaded documents.\" Never use outside knowledge. About 150 words at most."
)
_PROBLEM_WORDS = ("find", "prove", "show that", "evaluate", "solve", "calculate", "compute", "determine", "derive", "simplify",
                  "differentiate", "integrate", "verify", "what is the value", "how many", "if ")
CONTINUE_PROMPT = "Continue exactly where you stopped. Do not repeat anything. Keep it concise and finish the answer."
MAX_PARTS = 3  # first answer + at most 2 continuations (keeps the prompt inside the context window)
NOT_FOUND = "could not find this in the uploaded documents"


_REFS = {"it", "its", "this", "that", "these", "those", "they", "them", "their", "he", "she", "more", "further",
         "also", "above", "previous", "earlier", "same", "another", "other", "elaborate", "continue"}


def is_followup(question):
    """A follow-up refers back to the chat ('explain it more', 'what about its limits?'). Plain rule, no model call."""
    words = re.findall(r"[a-z']+", question.lower())
    return len(words) <= 3 or any(w in _REFS for w in words) or question.lower().startswith(("and ", "what about", "how about"))


def is_problem(question):
    """A problem statement (verbs like find / prove / evaluate) that contains numbers, symbols or an equation."""
    ql = question.lower()
    has_math = bool(re.search(r"\d|=|\^|[∫∑√∂∇≤≥≠±×÷πθλσμ∞]", question))
    return has_math and any(w in ql for w in _PROBLEM_WORDS)


def usable_history(history):
    """Last answered turns only: skip summaries and 'not found' replies."""
    ok = [h for h in (history or []) if h.get("kind", "ask") == "ask" and h.get("answer")
          and NOT_FOUND not in h["answer"].lower()]
    return ok[-config.MEMORY_TURNS:] if config.MEMORY_TURNS > 0 else []


def search_query(question, history):
    """For a follow-up, search with the previous question too, so 'it' still finds the right passages."""
    turns = usable_history(history)
    if turns and is_followup(question):
        return question + " " + turns[-1]["question"]
    return question


def history_messages(history):
    mask = privacy.should_mask()
    f = privacy.mask_pii if mask else (lambda t: t)
    out = []
    for h in usable_history(history):
        out.append({"role": "user", "content": "Question: " + f(h["question"])})
        out.append({"role": "assistant", "content": f(h["answer"][:config.MEMORY_CHARS])})
    return out


def build_messages(question, chunks, system=SYSTEM, history=None):
    mask = privacy.should_mask()
    parts = []
    for i, c in enumerate(chunks, 1):
        linked = c.get("_via") == "graph"
        text = c["text"][:config.GRAPH_SNIPPET if linked else config.MAX_SNIPPET_CHARS]
        tag = ", related passage" if linked else ""
        parts.append(f"[{i}] ({c['source_file']}, p.{c['page']}{tag})\n{privacy.mask_pii(text) if mask else text}")
    q = privacy.mask_pii(question) if mask else question
    user = "Excerpts:\n\n" + "\n\n".join(parts) + f"\n\nQuestion: {q}"
    return [{"role": "system", "content": system}, *history_messages(history), {"role": "user", "content": user}]


def source_list(chunks):
    return [{"n": i, "file": c["source_file"], "page": c["page"], "heading": c.get("heading", ""),
             "snippet": c["text"][:400], "via": c.get("_via", "search"), "why": c.get("_why", [])}
            for i, c in enumerate(chunks, 1)]


def format_sources(chunks):
    lines = []
    for i, c in enumerate(chunks, 1):
        head = f" — {c['heading']}" if c.get("heading") else ""
        snippet = c["text"][:220].replace("\n", " ")
        lines.append(f"**[{i}]** {c['source_file']} — page {c['page']}{head}\n> {snippet}…")
    return "\n\n".join(lines)


def ask(index, question, mode="hybrid", allowed=None, history=None):
    """Structured result for the website: {answer, sources, found}. `history` = earlier turns of this workspace."""
    problem = is_problem(question)
    chunks = retrieval.hybrid_search(index, search_query(question, history), top_k=5 if problem else None,
                                     mode=mode, allowed=allowed)
    if not chunks:
        return {"answer": "No indexed documents are selected. Upload or tick a source first.",
                "sources": [], "found": False, "truncated": False, "chunk_ids": [], "kind": "ask"}
    text, truncated = llm.chat_ex(build_messages(question, chunks, PROBLEM_SYSTEM if problem else SYSTEM,
                                                 history=None if problem else history))
    found = NOT_FOUND not in text.lower()
    return {"answer": text, "sources": source_list(chunks) if found else [], "found": found,
            "truncated": truncated and found, "chunk_ids": [c["chunk_id"] for c in chunks], "kind": "ask", "problem": problem}


def continue_answer(index, entry):
    """Continue a cut-off answer using the SAME excerpts (no new search, so it stays fast).
    Returns (new_text, still_truncated)."""
    chunks = [index.chunks[i] for i in entry.get("chunk_ids", []) if i in index.chunks]
    if not chunks:
        raise ValueError("the sources for this answer were removed")
    system = SUMMARY_SYSTEM if entry.get("kind") == "summary" else PROBLEM_SYSTEM if entry.get("problem") else SYSTEM
    messages = build_messages(entry["question"], chunks, system) + [
        {"role": "assistant", "content": entry["answer"]},
        {"role": "user", "content": CONTINUE_PROMPT}]
    return llm.chat_ex(messages)


def summarise(index, allowed=None, max_chunks=6):
    """Short cited summary built from the opening passages of the selected sources."""
    names = sorted(allowed) if allowed is not None else sorted(index.sources())
    pool = [c for c in index.chunks.values() if c["source_file"] in names]
    pool.sort(key=lambda c: (c["source_file"], c["page"], c["chunk_id"]))
    by_file = {}
    for c in pool:
        by_file.setdefault(c["source_file"], []).append(c)
    picked, rounds = [], 0
    while len(picked) < max_chunks and rounds < max_chunks:
        for f in names:
            if rounds < len(by_file.get(f, [])) and len(picked) < max_chunks:
                picked.append(by_file[f][rounds])
        rounds += 1
    if not picked:
        return {"answer": "No indexed documents are selected. Upload or tick a source first.",
                "sources": [], "found": False, "truncated": False, "chunk_ids": [], "kind": "summary"}
    text, truncated = llm.chat_ex(build_messages("Summarise these excerpts.", picked, SUMMARY_SYSTEM))
    return {"answer": text, "sources": source_list(picked), "found": True,
            "truncated": truncated, "chunk_ids": [c["chunk_id"] for c in picked], "kind": "summary"}


def answer(index, question, mode="hybrid"):
    """Old Gradio-style interface: (markdown answer, markdown sources)."""
    r = ask(index, question, mode)
    chunks = retrieval.hybrid_search(index, question, mode=mode)
    return r["answer"], (format_sources(chunks) if r["found"] else "")
