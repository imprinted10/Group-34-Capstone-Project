"""Knowledge-graph tests (pure Python):  python tests/test_graph.py"""
import os
import random
import sys
import tempfile
import time
from pathlib import Path

os.environ["DOCINTEL_DATA"] = tempfile.mkdtemp()
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import graph  # noqa: E402


class FakeIndex:
    def __init__(self, chunks):
        self.root = Path(tempfile.mkdtemp())
        self.chunks = {c["chunk_id"]: c for c in chunks}


def mk(i, f, p, text):
    return {"chunk_id": f"{f}::p{p}::{i}", "source_file": f, "page": p, "heading": "", "text": text}


CHUNKS = [
    mk(0, "a.pdf", 1, "Dense retrieval uses embeddings. Dense retrieval finds passages by meaning."),
    mk(1, "a.pdf", 2, "Hybrid search combines dense retrieval with keyword ranking for better recall."),
    mk(2, "b.pdf", 1, "Hallucination happens when a generator invents facts without source provenance."),
    mk(3, "b.pdf", 2, "Source provenance lets readers trace each claim, reducing hallucination risk."),
    mk(4, "b.pdf", 3, "Keyword ranking such as BM25 rewards exact terms and rare terms."),
]


def test_build_and_cache():
    idx = FakeIndex(CHUNKS)
    g = graph.get_graph(idx)
    assert "dense retrieval" in g["concepts"] and "source provenance" in g["concepts"]
    assert (idx.root / "graph.json").exists()
    assert graph.get_graph(idx)["sig"] == g["sig"]          # served from cache
    idx.chunks["c::p1::9"] = mk(9, "c.pdf", 1, "Brand new passage about dense retrieval and hallucination.")
    assert graph.get_graph(idx)["sig"] != g["sig"]          # rebuilt after a change


def test_viz_and_filter():
    idx = FakeIndex(CHUNKS)
    v = graph.viz(idx)
    ids = {n["id"] for n in v["nodes"]}
    assert "dense retrieval" in ids and v["stats"]["documents"] == 2 and v["stats"]["passages"] == 5
    assert all(e["a"] in ids and e["b"] in ids for e in v["edges"])
    only_b = graph.viz(idx, {"b.pdf"})
    assert only_b["stats"]["documents"] == 1 and "dense retrieval" not in {n["id"] for n in only_b["nodes"]}
    assert graph.viz(idx, set())["nodes"] == []


def test_passages_and_expand():
    idx = FakeIndex(CHUNKS)
    ps = graph.concept_passages(idx, "source provenance")
    assert {p["file"] for p in ps} == {"b.pdf"} and len(ps) == 2
    base = [idx.chunks["b.pdf::p1::2"]]
    extra = graph.expand(idx, base, None, 2)
    assert extra and extra[0]["chunk_id"] == "b.pdf::p2::3" and extra[0]["_via"] == "graph" and extra[0]["_why"]
    assert all(c["chunk_id"] != "b.pdf::p1::2" for c in extra)               # never repeats a retrieved passage
    assert graph.expand(idx, base, {"a.pdf"}, 2) == []                        # respects the source filter
    assert graph.expand(idx, base, None, 0) == []


def test_pdf_export():
    import export
    idx = FakeIndex(CHUNKS)
    pdf = export.build_pdf("alice", [{"text": "A note — with symbols ∈", "origin": "From chat", "ts": "2026-12-05",
                                      "question": "What is dense retrieval?"}],
                           graph.viz(idx, None, 30, 45, True))
    full = graph.viz(idx, None, 30, 45)
    tidy = graph.viz(idx, None, 30, 45, True)
    linked = {x for e in tidy["edges"] for x in (e["a"], e["b"])}
    assert {n["id"] for n in tidy["nodes"]} == linked and len(tidy["nodes"]) <= len(full["nodes"])
    assert pdf[:5] == b"%PDF-" and len(pdf) > 2000
    empty = export.build_pdf("alice", [], graph.viz(FakeIndex([]), None, 25, 40))
    assert empty[:5] == b"%PDF-"
    open(os.environ.get("PDF_OUT", os.devnull), "wb").write(pdf)


def test_performance_large_corpus():
    random.seed(1)
    vocab = [f"term{i}" for i in range(300)] + ["alpha beta", "gamma delta", "retrieval systems", "language models"]
    chunks = [mk(i, f"f{i % 20}.pdf", i // 20 + 1, " ".join(random.choice(vocab) + "x" for _ in range(130))) for i in range(2000)]
    idx = FakeIndex(chunks)
    t0 = time.time()
    g = graph.get_graph(idx)
    build_s = time.time() - t0
    t0 = time.time()
    graph.viz(idx)
    viz_s = time.time() - t0
    t0 = time.time()
    graph.expand(idx, chunks[:3], None, 2)
    exp_s = time.time() - t0
    size_kb = (idx.root / "graph.json").stat().st_size / 1024
    print(f"   2000 passages: build {build_s:.2f}s, viz {viz_s:.2f}s, expand {exp_s:.3f}s, graph.json {size_kb:.0f} KB")
    assert len(g["concepts"]) <= 150 and build_s < 15 and exp_s < 1


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("PASS", name)
