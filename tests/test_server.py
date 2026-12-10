"""End-to-end test of the web API with the heavy ML parts stubbed out (no model downloads):
    python tests/test_server.py
Needs: starlette, uvicorn, python-multipart, reportlab."""
import http.cookiejar
import json
import os
import sys
import tempfile
import threading
import time
import types
import urllib.error
import urllib.request
import uuid
from pathlib import Path

os.environ["DOCINTEL_DATA"] = tempfile.mkdtemp()
# an old multi-account folder that must be migrated into a workspace on start
_old = Path(os.environ["DOCINTEL_DATA"]) / "users" / "oldproj"
_old.mkdir(parents=True)
(_old / "marker.txt").write_text("hi")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# ---- stubs for chromadb / sentence-transformers / rank_bm25 / LLM ----
bm = types.ModuleType("rank_bm25")


class BM25Okapi:
    def __init__(self, docs):
        self.docs = docs

    def get_scores(self, q):
        return [sum(d.count(t) for t in q) for d in self.docs]


bm.BM25Okapi = BM25Okapi
sys.modules["rank_bm25"] = bm

import indexing  # noqa: E402
import llm  # noqa: E402
import qa  # noqa: E402


class FakeVec(list):
    def tolist(self):
        return list(self)


class FakeEmbedder:
    def encode(self, texts, **kw):
        return FakeVec([[0.0] for _ in texts])


class FakeCollection:
    def __init__(self):
        self.ids = []

    def upsert(self, ids, **kw):
        self.ids = list(dict.fromkeys(self.ids + ids))

    def delete(self, ids):
        self.ids = [i for i in self.ids if i not in ids]

    def query(self, query_embeddings, n_results):
        return {"ids": [self.ids[:n_results]]}


_cols = {}
indexing.get_embedder = lambda: FakeEmbedder()
indexing.UserIndex._collection = lambda self: _cols.setdefault(str(self.root), FakeCollection())
SEEN = []


def fake_chat_ex(messages):
    SEEN.append(messages)
    if messages[-1]["content"].startswith("Continue exactly"):
        return "and here is the rest.", False
    q = messages[-1]["content"].split("Question:")[-1].lower()
    if "list" in q:
        return "First half of a long answer [1]", True
    if "retrieval" in q:
        return "Retrieval keeps knowledge outside the model [1].", False
    return "I could not find this in the uploaded documents.", False


llm.chat_ex = fake_chat_ex

import server  # noqa: E402
import uvicorn  # noqa: E402

PORT = 8791
cfg = uvicorn.Config(server.app, host="127.0.0.1", port=PORT, log_level="error")
srv = uvicorn.Server(cfg)
threading.Thread(target=srv.run, daemon=True).start()
for _ in range(50):
    if srv.started:
        break
    time.sleep(0.1)

BASE = f"http://127.0.0.1:{PORT}"
jar = http.cookiejar.CookieJar()
opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))


WS = {"id": None}


def call(method, path, data=None, raw=None, headers=None, op=None):
    h = dict(headers or {})
    if WS["id"] and "X-Workspace" not in h:
        h["X-Workspace"] = WS["id"]
    body = raw
    if data is not None:
        body = json.dumps(data).encode()
        h["Content-Type"] = "application/json"
    req = urllib.request.Request(BASE + path, data=body, method=method, headers=h)
    try:
        r = (op or opener).open(req)
    except urllib.error.HTTPError as e:
        r = e
    payload = r.read()
    ctype = r.headers.get("Content-Type", "")
    return r.status, (json.loads(payload) if "json" in ctype else payload), r.headers


def multipart(filename, content):
    b = uuid.uuid4().hex
    body = (f'--{b}\r\nContent-Disposition: form-data; name="files"; filename="{filename}"\r\n'
            f"Content-Type: text/plain\r\n\r\n").encode() + content + f"\r\n--{b}--\r\n".encode()
    return body, {"Content-Type": f"multipart/form-data; boundary={b}"}


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        sys.exit(1)


anon = urllib.request.build_opener()  # no cookies
st, _, _ = call("GET", "/api/sources", op=anon)
check(st == 400, "workspace required")
st, page, hd = call("GET", "/")
check(st == 200 and b"Documents Intelligence System" in page, "index page served")
check("default-src 'self'" in hd.get("Content-Security-Policy", ""), "security headers set")
st, _, _ = call("GET", "/static/app.js")
check(st == 200, "static files served")

st, r, _ = call("GET", "/api/me")
check(st == 200 and "llm" in r, "no login needed")

st, r, _ = call("GET", "/api/workspaces")
check(all("docs" in w for w in r["workspaces"]), "workspace list has source counts")
names = [w["name"] for w in r["workspaces"]]
check("oldproj" in names, "old account folder migrated into a workspace")
old_id = next(w["id"] for w in r["workspaces"] if w["name"] == "oldproj")
check((Path(os.environ["DOCINTEL_DATA"]) / "workspaces" / old_id / "marker.txt").exists(), "migrated files kept")
st, r, _ = call("GET", "/api/sources")
check(st == 400, "workspace header required")
st, r, _ = call("GET", "/api/sources", headers={"X-Workspace": "../x"})
check(st == 400, "bad workspace id rejected")
st, r, _ = call("POST", "/api/workspaces", {"name": "  "})
check(st == 400, "empty workspace name rejected")
st, r, _ = call("POST", "/api/workspaces", {"name": "Biology"})
check(st == 200 and r["name"] == "Biology", "create workspace")
WS["id"] = r["id"]
bio_id = r["id"]
st, r, _ = call("POST", "/api/workspaces", {"name": "biology"})
check(st == 400, "duplicate workspace name rejected")
st, r, _ = call("PATCH", "/api/workspaces/" + bio_id, {"name": "Biology 101"})
check(st == 200 and r["name"] == "Biology 101", "rename workspace")

text = b"# Retrieval basics\n\nRetrieval keeps knowledge outside the model so it can be updated and cited. Contact me at a@b.com."
body, hdr = multipart("notes one.txt", text)
st, r, _ = call("POST", "/api/sources", raw=body, headers=hdr)
check(st == 200 and r["indexed"][0]["name"] == "notes one.txt", "upload + index txt")
body, hdr = multipart("evil.exe", b"x")
st, r, _ = call("POST", "/api/sources", raw=body, headers=hdr)
check(st == 400 and r["errors"] and "PDF, TXT" in r["error"], "bad file type rejected, with a readable message")
body, hdr = multipart("../../escape.txt", b"hello world this is long enough to be a chunk")
st, r, _ = call("POST", "/api/sources", raw=body, headers=hdr)
check(st == 200 and r["indexed"][0]["name"] == "escape.txt", "path traversal in file name neutralised")
st, r, _ = call("GET", "/api/sources")
names = [s["name"] for s in r["sources"]]
check(names == ["escape.txt", "notes one.txt"], "sources listed")

st, r, _ = call("POST", "/api/ask", {"question": "why retrieval?", "sources": ["notes one.txt"]})
check(st == 200 and r["sources"] and r["sources"][0]["file"] == "notes one.txt", "ask returns cited sources")
st, r, _ = call("POST", "/api/ask", {"question": "who won the world cup?", "sources": ["notes one.txt"]})
check(r["sources"] == [] and "could not find" in r["answer"], "not-found answer hides sources")
st, r, _ = call("POST", "/api/ask", {"question": "why retrieval?", "sources": []})
check("No indexed documents" in r["answer"], "no sources selected handled")
st, r, _ = call("POST", "/api/ask", {"question": "  "})
check(st == 400, "empty question rejected")
st, r, _ = call("POST", "/api/summary", {"sources": ["notes one.txt"]})
check(st == 200 and r["question"].startswith("Summary"), "summary works")
st, r, _ = call("POST", "/api/concepts", {"sources": ["notes one.txt"]})
check(isinstance(r["concepts"], list) and r["concepts"], "key concepts returned")

st, r, _ = call("GET", "/api/history")
check(len(r["history"]) == 4, "history saved")
st, r, _ = call("POST", "/api/ask", {"question": "list the retrieval terms", "sources": ["notes one.txt"]})
check(r["truncated"] is True and r["parts"] == 1, "cut-off answer is flagged")
eid = r["id"]
st, r, _ = call("POST", "/api/continue", {"id": eid})
check(st == 200 and r["answer"].endswith("and here is the rest.") and r["truncated"] is False and r["parts"] == 2,
      "continue appends the rest without a new search")
st, r, _ = call("POST", "/api/continue", {"id": eid})
check(st == 404, "nothing to continue once the answer is complete")
st, r, _ = call("POST", "/api/continue", {"id": "nope"})
check(st == 404, "unknown answer id handled")

st, r, _ = call("POST", "/api/graph", {"sources": ["notes one.txt"]})
check(st == 200 and r["stats"]["passages"] >= 1 and "nodes" in r and "edges" in r, "graph viewer data")
st, r, _ = call("POST", "/api/graph/concept", {"name": "retrieval", "sources": ["notes one.txt"]})
check(st == 200 and "passages" in r, "graph concept passages")
st, r, _ = call("POST", "/api/ask", {"question": "compare retrieval and training", "sources": ["notes one.txt"]})
check(st == 200 and r["mode"] == "smart" and r["sources"], "smart search answers broad questions with sources")

# chat memory: a follow-up carries the previous answered turn into the prompt
call("POST", "/api/ask", {"question": "what is retrieval", "sources": ["notes one.txt"]})
st, r, _ = call("POST", "/api/ask", {"question": "explain it more", "sources": ["notes one.txt"]})
last = SEEN[-1]
check(st == 200 and len(last) == 6 and last[3]["content"] == "Question: what is retrieval"
      and last[4]["role"] == "assistant", "follow-up sends the last 2 answered turns")
call("POST", "/api/ask", {"question": "something else entirely about training", "sources": ["notes one.txt"]})
check(SEEN[-1][1]["content"].startswith("Question:"), "history is still sent for new questions (last answered turns)")
st, r, _ = call("POST", "/api/ask", {"question": "Find the retrieval value if 2x = 4", "sources": ["notes one.txt"]})
check(st == 200 and "Do NOT solve" in SEEN[-1][0]["content"] and len(SEEN[-1]) == 2, "problem questions get the formula-finder prompt")

st, r, _ = call("POST", "/api/notes", {"text": "Remember this", "origin": "My note"})
check(st == 200, "note saved")
st, r, _ = call("GET", "/api/notes")
check(len(r["notes"]) == 1, "notes listed")

st, pdf, hd = call("GET", "/api/export.pdf")
check(st == 200 and pdf[:5] == b"%PDF-" and "attachment" in hd["Content-Disposition"], "PDF export works")

# another workspace cannot see this one's data
st, r, _ = call("POST", "/api/workspaces", {"name": "Chemistry"})
chem = r["id"]
st, r, _ = call("GET", "/api/sources", headers={"X-Workspace": chem})
check(r["sources"] == [], "workspaces are isolated (sources)")
st, r, _ = call("GET", "/api/history", headers={"X-Workspace": chem})
check(r["history"] == [], "workspaces are isolated (history)")
st, r, _ = call("GET", "/api/notes", headers={"X-Workspace": chem})
check(r["notes"] == [], "workspaces are isolated (notes)")

st, r, _ = call("POST", "/api/ask", {"question": "x"}, headers={"Origin": "http://evil.example"})
check(st == 403, "cross-origin POST blocked")

st, r, _ = call("DELETE", "/api/sources/escape.txt")
st, r, _ = call("GET", "/api/sources")
check([s["name"] for s in r["sources"]] == ["notes one.txt"], "remove one source")

st, r, _ = call("DELETE", "/api/data")
check(st == 200 and r["fully_removed"], "delete my data")
st, r, _ = call("GET", "/api/sources")
check(r["sources"] == [], "sources empty after deletion")
st, r, _ = call("GET", "/api/history")
check(r["history"] == [], "history empty after deletion")

st, r, _ = call("GET", "/api/workspaces")
check(any(w["id"] == bio_id for w in r["workspaces"]), "workspace kept after deleting its data")
st, r, _ = call("DELETE", "/api/workspaces/" + chem)
check(st == 200 and all(w["id"] != chem for w in r["workspaces"]), "delete workspace")
st, r, _ = call("GET", "/api/sources", headers={"X-Workspace": chem})
check(st == 400, "deleted workspace is gone")

print("ALL SERVER TESTS PASSED")
