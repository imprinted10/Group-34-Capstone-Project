"""Tests that need no heavy dependencies:  python tests/test_offline.py"""
import os
import sys
import tempfile
from pathlib import Path

os.environ["DOCINTEL_DATA"] = tempfile.mkdtemp()
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import config
import ingestion
import privacy
import qa
import retrieval


def test_chunking():
    md = ("# Intro\n\nFirst paragraph about retrieval systems and documents.\n\n"
          "## Methods\n\n" + ("Long method sentence number one. " * 80) + "\n\n"
          "## Results\n\nShort results paragraph that is long enough to keep.")
    chunks = ingestion.chunk_pages([(1, md), (2, "# Page two\n\nText that sits on the second page only.")], "a.pdf")
    assert chunks, "no chunks produced"
    assert all(len(c["text"]) <= config.CHUNK_CHARS + 50 for c in chunks)
    assert {c["page"] for c in chunks} == {1, 2}
    assert any(c["heading"] == "Methods" for c in chunks)
    assert len({c["chunk_id"] for c in chunks}) == len(chunks)


def test_rrf():
    order = retrieval.rrf([["a", "b", "c"], ["b", "d", "a"]])
    assert order[0] in ("a", "b") and set(order) == {"a", "b", "c", "d"}
    assert retrieval.rrf([]) == []


def test_safe_username():
    for bad in ("../x", "a", "bad name"):
        try:
            config.safe_username(bad)
            raise AssertionError(f"{bad!r} should be rejected")
        except ValueError:
            pass


def test_privacy_and_prompt():
    t = privacy.mask_pii("mail me at a.b@uni.edu or 9876543210, id 1234 5678 9012")
    assert "@" not in t and "9876543210" not in t and "1234 5678" not in t
    chunks = [{"chunk_id": "x", "source_file": "p.pdf", "page": 3, "heading": "H", "text": "contact a@b.com"}]
    config.LLM_URL = "https://example.trycloudflare.com"
    assert "a@b.com" not in qa.build_messages("q?", chunks)[1]["content"]  # remote -> masked
    config.LLM_URL = "http://localhost:11434"
    assert "a@b.com" in qa.build_messages("q?", chunks)[1]["content"]      # local -> untouched
    assert "p.pdf" in qa.format_sources(chunks) and "page 3" in qa.format_sources(chunks)


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("PASS", name)


def test_ocr_only_empty_pages(tmp_path):
    """PyMuPDF is stubbed (not needed to test the logic): only empty pages are rendered and OCR'd."""
    import sys
    import types
    import ingestion
    rendered = []

    class Pix:
        def tobytes(self, fmt):
            return b"PNG" * 50

    class Page:
        def __init__(self, n):
            self.n = n

        def get_pixmap(self, dpi):
            rendered.append(self.n)
            return Pix()

    class Doc:
        def __getitem__(self, i):
            return Page(i + 1)

        def close(self):
            pass

    stub = types.ModuleType("pymupdf")
    stub.open = lambda p: Doc()
    sys.modules["pymupdf"] = stub
    try:
        calls = []

        def fake_ocr(png):
            calls.append(1)
            return "text read from the scanned page by OCR"
        good = "This page has a normal text layer with enough characters to count."
        pages = [(1, good), (2, ""), (3, "  "), (4, good)]
        out = ingestion.ocr_empty_pages("x.pdf", pages, ocr=fake_ocr)
        assert rendered == [2, 3] and len(calls) == 2
        assert out[0][1] == good and out[3][1] == good and out[1][1].startswith("text read")
        config.OCR_MAX_PAGES = 1
        rendered.clear()
        ingestion.ocr_empty_pages("x.pdf", pages, ocr=fake_ocr)
        assert rendered == [2]                      # page cap protects a weak laptop
        config.OCR_MAX_PAGES = 30
        config.OCR = False
        assert ingestion.ocr_empty_pages("x.pdf", pages, ocr=fake_ocr) == pages
        config.OCR = True
        assert ingestion.ocr_empty_pages("x.pdf", [(1, good)], ocr=fake_ocr) == [(1, good)]
    finally:
        del sys.modules["pymupdf"]


def test_chat_memory():
    import qa
    h = [{"question": "what is rag", "answer": "RAG retrieves passages [1].", "kind": "ask"},
         {"question": "x", "answer": "I could not find this in the uploaded documents.", "kind": "ask"},
         {"question": "s", "answer": "summary text", "kind": "summary"}]
    assert qa.is_followup("explain it more") and qa.is_followup("limits?") and not qa.is_followup("what is bm25 used for")
    assert qa.search_query("explain it more", h) == "explain it more what is rag"
    assert qa.search_query("what is bm25 used for", h) == "what is bm25 used for"
    assert qa.search_query("explain it more", []) == "explain it more"
    msgs = qa.history_messages(h)
    assert [m["role"] for m in msgs] == ["user", "assistant"] and "what is rag" in msgs[0]["content"]
    assert len(qa.build_messages("q", [{"chunk_id": "a", "source_file": "f", "page": 1, "text": "t" * 30}], history=h)) == 4
    assert len(qa.build_messages("q", [{"chunk_id": "a", "source_file": "f", "page": 1, "text": "t" * 30}])) == 2


def test_clean_markdown():
    import ingestion
    raw = "Intro<sup>1</sup> a<br>b **----- Start of picture text -----**<br>Axis<br>**----- End of picture text -----**<br> end"
    out = ingestion.clean_markdown(raw)
    assert "sup" not in out and "<br>" not in out and "picture text" not in out and "Axis" in out


def test_rerank(monkeypatch):
    import sys
    import types
    import rerank
    import retrieval

    class FakeCE:
        def __init__(self, name, max_length=256):
            pass

        def predict(self, pairs, **kw):  # prefers passages that contain the word "panacea"
            return [10.0 if "panacea" in t else 0.0 for _, t in pairs]
    st = types.ModuleType("sentence_transformers")
    st.CrossEncoder = FakeCE
    torch = types.ModuleType("torch")
    torch.cuda = types.SimpleNamespace(is_available=lambda: False)
    torch.set_num_threads = lambda n: None
    monkeypatch.setitem(sys.modules, "sentence_transformers", st)
    monkeypatch.setitem(sys.modules, "torch", torch)
    rerank._model.clear()
    chunks = [{"chunk_id": str(i), "heading": "", "text": "plain passage %d" % i} for i in range(6)]
    chunks[4]["text"] = "RAG is not a panacea"
    out = rerank.rerank("limitations of rag", chunks, 3)
    assert out[0]["chunk_id"] == "4" and len(out) == 3

    # no model available -> original order, no crash
    rerank._model.clear()
    monkeypatch.setitem(sys.modules, "sentence_transformers", None)
    assert [c["chunk_id"] for c in rerank.rerank("q", chunks, 3)] == ["0", "1", "2"]
    rerank._model.clear()

    # retrieval: rerank pulls a low-ranked passage into the top results only when switched on
    full = {c["chunk_id"]: dict(c, source_file="f", page=1) for c in chunks}

    class Idx:
        chunks = full

        def dense_search(self, q, k, allowed=None):
            return [str(i) for i in range(6)]

        def bm25_search(self, q, k, allowed=None):
            return [str(i) for i in range(6)]
    monkeypatch.setitem(sys.modules, "sentence_transformers", st)
    rerank._model.clear()
    plain = retrieval.hybrid_search(Idx(), "limitations", mode="hybrid", rerank=False)
    assert "4" not in [c["chunk_id"] for c in plain]
    boosted = retrieval.hybrid_search(Idx(), "limitations", mode="hybrid+rerank")
    assert boosted[0]["chunk_id"] == "4"
    rerank._model.clear()


def test_parse_pdf_retries_without_builtin_ocr(monkeypatch):
    """pymupdf4llm's own OCR can crash ('NoneType' not iterable); parse_pdf must retry with it switched off."""
    import sys
    import types
    import ingestion
    calls = []

    def to_markdown(path, page_chunks=True, ocr_function=None):
        calls.append(ocr_function)
        if ocr_function is None:
            raise TypeError("'NoneType' object is not iterable")
        assert ocr_function("page") is None
        return [{"text": "Intro<sup>1</sup> text of the first page with enough characters in it."}]
    stub = types.ModuleType("pymupdf4llm")
    stub.to_markdown = to_markdown
    monkeypatch.setitem(sys.modules, "pymupdf4llm", stub)
    monkeypatch.setattr(ingestion, "ocr_empty_pages", lambda path, pages, ocr=None: pages)
    pages = ingestion.parse_pdf("x.pdf")
    assert len(calls) == 2 and calls[0] is None and pages[0][0] == 1 and "<sup>" not in pages[0][1]


def test_math_support():
    import ingestion
    import mathtext
    import qa
    out = ingestion.clean_markdown("x<sup>2</sup> + y<sub>i</sub> = a<sup>n+1</sup>; b<sup>-1</sup> end<br>ok")
    assert "x^2" in out and "y_i" in out and "a^(n+1)" in out and "b^-1" in out and "<" not in out
    assert "integral" in mathtext.names("\u222b f dx") and "alpha" in mathtext.names("\u03b1")
    assert "squared" in mathtext.names("x^2") and mathtext.names("plain words") == ""
    assert mathtext.expand("hello") == "hello"
    # symbol names make a formula findable by words
    import indexing
    assert "integral" in indexing._tok(indexing._embed_text({"heading": "", "text": "\u222b f(x) dx = F(b)-F(a)"}))
    assert qa.is_problem("Find the integral of x^2 from 0 to 3") and qa.is_problem("solve 2x+3=7")
    assert not qa.is_problem("What is RAG?") and not qa.is_problem("explain integration by parts")
    msgs = qa.build_messages("find x if 2x=4", [{"chunk_id": "a", "source_file": "f", "page": 1, "text": "t" * 30}],
                             qa.PROBLEM_SYSTEM)
    assert "Do NOT solve" in msgs[0]["content"]
    # a cut-off problem answer is continued with the problem prompt
    class I:
        chunks = {"a": {"chunk_id": "a", "source_file": "f", "page": 1, "text": "t" * 30}}
    import llm
    seen = []
    llm.chat_ex = lambda m: (seen.append(m) or ("more", False))
    qa.continue_answer(I(), {"question": "q", "answer": "a", "chunk_ids": ["a"], "kind": "ask", "problem": True})
    assert "Do NOT solve" in seen[0][0]["content"]


def test_evaluate_summary():
    import evaluate
    qs = [{"type": "exact", "question": "a", "contains": "x"}, {"type": "broad", "question": "b", "contains": "y"}]
    rows = [{"mode": "m1", "ms": 5.0, "ranks": [1, 0]}, {"mode": "m2", "ms": 9.0, "ranks": [2, 4]}]
    s = evaluate.summarise(rows, qs)
    assert s["all"][0]["hit"] == 0.5 and s["exact"][0]["mrr"] == 1.0 and s["broad"][0]["hit"] == 0.0
    assert abs(s["all"][1]["mrr"] - (0.5 + 0.25) / 2) < 1e-9
    assert "| m1 | 0.50 | 0.50 |" in evaluate.markdown(rows, qs, "RAG", ["a.pdf"])
