"""Stage 5 - knowledge graph: documents -> passages -> concepts, concepts linked when they share passages.

Light by design: no ML model, no database. The graph is built from the passages already indexed, only when the
set of passages changes (a hash decides), and cached as graph.json in the user's folder. Co-occurrence edges are
derived on demand, so nothing big is stored. `to_networkx()` exports the same graph for reports/analysis.
"""
import hashlib
import json
import math
from collections import Counter
from itertools import combinations

import config
from concepts import _STOP, _words

PER_PASSAGE = 8  # a passage links to at most this many concepts (keeps pair counts small)


def _terms(text):
    w = _words(text)
    uni = {x for x in w if x not in _STOP and len(x) > 3}
    bi = {f"{a} {b}" for a, b in zip(w, w[1:]) if a not in _STOP and b not in _STOP and len(a) > 2 and len(b) > 2}
    return uni, bi


GRAPH_VERSION = "v4"  # bump when the concept filter changes so cached graphs are rebuilt


def signature(chunks):
    raw = GRAPH_VERSION + "|" + "|".join(sorted(f"{c['chunk_id']}:{len(c['text'])}" for c in chunks))
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()


def build(chunks):
    n = len(chunks)
    terms = {c["chunk_id"]: _terms(c["text"]) for c in chunks}
    df_uni, df_bi = Counter(), Counter()
    for uni, bi in terms.values():
        df_uni.update(uni)
        df_bi.update(bi)
    min_df = 2 if n >= 4 else 1
    max_df = max(3, int(0.4 * n))        # drop terms that appear in almost every passage
    cap = config.GRAPH_MAX_CONCEPTS
    bigrams = [t for t, k in df_bi.most_common() if min_df <= k <= max_df][: int(cap * 0.6)]
    in_big = {w for b in bigrams for w in b.split()}
    singles = [t for t, k in df_uni.most_common() if min_df <= k <= max_df and t not in in_big][: cap - len(bigrams)]
    concepts = set(bigrams) | set(singles)
    df = {t: (df_bi[t] if " " in t else df_uni[t]) for t in concepts}

    concept_chunks = {t: [] for t in concepts}
    chunk_concepts = {}
    for cid, (uni, bi) in terms.items():
        found = sorted((t for t in (uni | bi) if t in concepts), key=lambda t: (-df[t], t))[:PER_PASSAGE]
        chunk_concepts[cid] = found
        for t in found:
            concept_chunks[t].append(cid)
    return {"sig": signature(chunks),
            "concepts": {t: v for t, v in concept_chunks.items() if v},
            "chunk_concepts": chunk_concepts}


def get_graph(index):
    """Load the cached graph, rebuilding it only if the indexed passages changed."""
    chunks = list(index.chunks.values())
    path = index.root / "graph.json"
    sig = signature(chunks)
    if path.exists():
        try:
            g = json.loads(path.read_text(encoding="utf-8"))
            if g.get("sig") == sig:
                return g
        except (ValueError, OSError):
            pass
    g = build(chunks)
    index.root.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(g), encoding="utf-8")
    tmp.replace(path)
    return g


def _keep(index, allowed):
    return {cid for cid, c in index.chunks.items() if allowed is None or c["source_file"] in allowed}


def _pairs(g, keep):
    w = Counter()
    for cid, names in g["chunk_concepts"].items():
        if cid in keep:
            for a, b in combinations(sorted(names), 2):
                w[(a, b)] += 1
    return w


def viz(index, allowed=None, max_nodes=40, max_edges=120, connected_only=False):
    """Small concept map (top concepts and their strongest links). connected_only drops concepts with no
    visible link, which keeps printed pictures tidy."""
    g = get_graph(index)
    keep = _keep(index, allowed)
    counts = Counter()
    for cid in keep:
        counts.update(g["chunk_concepts"].get(cid, []))
    top = [t for t, _ in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:max_nodes]]
    topset = set(top)
    pairs = _pairs(g, keep)
    edges = sorted(((a, b, w) for (a, b), w in pairs.items() if a in topset and b in topset),
                   key=lambda e: (-e[2], e[0], e[1]))[:max_edges]
    if connected_only:
        linked = {x for a, b, _ in edges for x in (a, b)}
        top = [t for t in top if t in linked]
    return {"nodes": [{"id": t, "count": counts[t]} for t in top],
            "edges": [{"a": a, "b": b, "w": w} for a, b, w in edges],
            "stats": {"documents": len({index.chunks[c]["source_file"] for c in keep}),
                      "passages": len(keep), "concepts": len(counts), "links": len(pairs)}}


def concept_passages(index, name, allowed=None, limit=6):
    g = get_graph(index)
    keep = _keep(index, allowed)
    cids = [c for c in g["concepts"].get(name, []) if c in keep]
    cids.sort(key=lambda c: (index.chunks[c]["source_file"], index.chunks[c]["page"], c))
    return [{"file": index.chunks[c]["source_file"], "page": index.chunks[c]["page"],
             "heading": index.chunks[c].get("heading", ""), "snippet": index.chunks[c]["text"][:300]}
            for c in cids[:limit]]


def expand(index, base_chunks, allowed=None, n=2):
    """Passages NOT already retrieved that share the most concepts with the retrieved ones."""
    if n <= 0 or not base_chunks:
        return []
    g = get_graph(index)
    keep = _keep(index, allowed)
    base_ids = {c["chunk_id"] for c in base_chunks}
    weight = Counter()
    for c in base_chunks:
        weight.update(g["chunk_concepts"].get(c["chunk_id"], []))
    score, why = Counter(), {}
    for t, wt in weight.items():
        members = g["concepts"].get(t, [])
        idf = 1.0 / (1.0 + math.log(max(len(members), 1)))   # rarer shared concepts count more
        for cid in members:
            if cid in keep and cid not in base_ids:
                score[cid] += wt * idf
                why.setdefault(cid, []).append(t)
    best = sorted(score, key=lambda c: (-score[c], c))[:n]
    out = []
    for cid in best:
        c = dict(index.chunks[cid])
        c["_via"] = "graph"
        c["_why"] = why[cid][:3]
        out.append(c)
    return out


def to_networkx(index, allowed=None):
    """Optional export (needs `pip install networkx`) for analysis or the report; not used by the app."""
    import networkx as nx
    g = get_graph(index)
    keep = _keep(index, allowed)
    G = nx.Graph()
    for cid in keep:
        c = index.chunks[cid]
        G.add_node(c["source_file"], kind="document")
        G.add_node(cid, kind="chunk", page=c["page"])
        G.add_edge(c["source_file"], cid, relation="contains_chunk")
        for t in g["chunk_concepts"].get(cid, []):
            G.add_node(t, kind="concept")
            G.add_edge(cid, t, relation="mentions")
    for (a, b), w in _pairs(g, keep).items():
        G.add_edge(a, b, relation="co_occurs", weight=w)
    return G
