"""Stage 3 - hybrid retrieval: dense + BM25 merged with Reciprocal Rank Fusion (RRF).
`mode` lets you benchmark dense-only vs bm25-only vs hybrid for the evaluation chapter.
`allowed` (set of file names) restricts search to the sources the user ticked."""
import config


def rrf(rank_lists, k=60):
    scores = {}
    for lst in rank_lists:
        for rank, cid in enumerate(lst):
            scores[cid] = scores.get(cid, 0.0) + 1.0 / (k + rank + 1)
    return sorted(scores, key=scores.get, reverse=True)


_BROAD = ("compare", "comparison", "difference", "differences", "relate", "relation", "relationship", "overall",
          "summary", "summarise", "summarize", "overview", "explain", "why", "how does", "connect", "contrast")


def is_broad(query):
    """Broad questions (compare / relate / overview) benefit from graph-linked passages; short factual ones do not."""
    q = query.lower()
    return any(w in q for w in _BROAD)


def hybrid_search(index, query, top_k=None, mode="hybrid", allowed=None, rerank=None):
    top_k = top_k or config.TOP_K_FINAL
    if allowed is not None:
        allowed = set(allowed)
        if not allowed:
            return []
    use_rerank = config.RERANK if rerank is None else rerank
    if mode.endswith("+rerank"):  # for the evaluation: "hybrid+rerank"
        mode, use_rerank = mode[:-7], True
    if mode == "smart":  # the only mode the app uses: hybrid, plus graph-linked passages for broad questions
        mode = "graph" if is_broad(query) else "hybrid"
    use_graph = mode == "graph"
    if use_graph:  # best hybrid passages first, then a few passages linked to them through shared concepts
        mode = "hybrid"
        top_k = max(1, top_k - config.GRAPH_EXTRA)
    lists = []
    if mode in ("hybrid", "dense"):
        lists.append(index.dense_search(query, config.TOP_K_EACH, allowed))
    if mode in ("hybrid", "bm25"):
        lists.append(index.bm25_search(query, config.TOP_K_EACH, allowed))
    if use_rerank and mode in ("hybrid", "dense", "bm25"):
        ids = rrf(lists)[:max(config.RERANK_CANDIDATES, top_k)]
        import rerank as _rr
        base = _rr.rerank(query, [index.chunks[i] for i in ids if i in index.chunks], top_k)
    else:
        ids = rrf(lists)[:top_k]
        base = [index.chunks[i] for i in ids if i in index.chunks]
    if use_graph:
        import graph
        base += graph.expand(index, base, allowed, config.GRAPH_EXTRA)
    return base
