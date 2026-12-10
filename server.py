"""Web server for the Documents Intelligence System (Starlette + the static website in ./static).

Run:  python server.py        -> http://127.0.0.1:7860   (local only; never shared publicly)
"""
import os
import re
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlparse

import uvicorn
from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.middleware import Middleware
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import FileResponse, JSONResponse, Response
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

import concepts
import config
import export
import graph
import indexing
import ingestion
import qa
import store
import workspaces

STATIC = Path(__file__).parent / "static"
MAX_UPLOAD = 25 * 1024 * 1024
ALLOWED_EXT = {".pdf", ".txt", ".md"}

WRITE_LOCK = threading.Lock()


# ------------------------------------------------------------------ helpers
def err(message, status=400):
    return JSONResponse({"error": message}, status_code=status)


def unlocked(fn):
    return fn


def authed(fn):
    """Needs an open session AND a valid workspace id in the X-Workspace header (passed to the handler)."""
    async def wrapper(request):
        ws = request.headers.get("x-workspace", "")
        if not workspaces.exists(ws):
            return err("Choose a workspace.", 400)
        return await fn(request, ws)
    return wrapper


async def body(request):
    try:
        data = await request.json()
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def safe_filename(name):
    name = os.path.basename((name or "").replace("\\", "/")).strip()
    name = re.sub(r"[^A-Za-z0-9._ ()\-]", "_", name)[:120]
    if not name or name.startswith("."):
        raise ValueError("invalid file name")
    if Path(name).suffix.lower() not in ALLOWED_EXT:
        raise ValueError("only PDF, TXT and MD files are supported")
    return name


def selected(data):
    s = data.get("sources")
    if s is None:
        return None
    if not isinstance(s, list):
        return set()
    return {x for x in s[:200] if isinstance(x, str)}


# ------------------------------------------------------------------ security middleware
class Security(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
        if request.method not in ("GET", "HEAD", "OPTIONS"):
            origin = request.headers.get("origin")
            if origin and urlparse(origin).netloc != request.headers.get("host"):
                return err("Cross-origin request blocked.", 403)
        resp = await call_next(request)
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["X-Frame-Options"] = "DENY"
        resp.headers["Referrer-Policy"] = "no-referrer"
        resp.headers["Content-Security-Policy"] = (
            "default-src 'self'; style-src 'self'; script-src 'self'; img-src 'self' data:; "
            "connect-src 'self'; frame-ancestors 'none'")
        if request.url.path.startswith("/api/"):
            resp.headers["Cache-Control"] = "no-store"
        return resp


async def me(request):
    return JSONResponse({"llm": config.LLM_MODEL, "remote_llm": qa.privacy.should_mask()})


# ------------------------------------------------------------------ workspaces
@unlocked
async def ws_list(request):
    out = []
    for w in workspaces.list_all():
        up = config.user_dir(w["id"]) / "uploads"
        out.append(dict(w, docs=sum(1 for f in up.iterdir() if f.is_file()) if up.is_dir() else 0))
    return JSONResponse({"workspaces": out})


@unlocked
async def ws_create(request):
    d = await body(request)
    try:
        return JSONResponse(workspaces.create(d.get("name")))
    except ValueError as e:
        return err(str(e))


@unlocked
async def ws_rename(request):
    d = await body(request)
    try:
        return JSONResponse(workspaces.rename(request.path_params["ws_id"], d.get("name")))
    except ValueError as e:
        return err(str(e))


@unlocked
async def ws_delete(request):
    ws_id = request.path_params["ws_id"]
    if not workspaces.exists(ws_id):
        return err("Workspace not found.", 404)
    with WRITE_LOCK:
        left = await run_in_threadpool(workspaces.remove, ws_id)
    return JSONResponse({"workspaces": left})


# ------------------------------------------------------------------ sources
def _list_sources(user):
    idx = indexing.UserIndex(user)
    pages = {}
    for c in idx.chunks.values():
        pages[c["source_file"]] = max(pages.get(c["source_file"], 0), c["page"])
    return [{"name": n, "chunks": k, "pages": pages.get(n, 0)} for n, k in sorted(idx.sources().items())]


def _process_upload(user, name, content):
    with WRITE_LOCK:
        idx = indexing.UserIndex(user)
        dest = idx.upload_dir / name
        dest.write_bytes(content)
        try:
            chunks = ingestion.ingest_file(dest)
            if not chunks:
                raise ValueError("no readable text found (if this is a scan, install OCR: pip install rapidocr-onnxruntime)")
            idx.add_chunks(chunks)
        except Exception:
            dest.unlink(missing_ok=True)
            raise
        return {"name": name, "chunks": len(chunks)}


@authed
async def sources_list(request, user):
    return JSONResponse({"sources": await run_in_threadpool(_list_sources, user)})


@authed
async def sources_upload(request, user):
    form = await request.form()
    results, errors = [], []
    for f in form.getlist("files"):
        label = getattr(f, "filename", "file")
        try:
            name = safe_filename(label)
            content = await f.read()
            if len(content) > MAX_UPLOAD:
                raise ValueError("file is larger than 25 MB")
            results.append(await run_in_threadpool(_process_upload, user, name, content))
        except Exception as e:
            errors.append({"name": os.path.basename(str(label)), "error": str(e)})
    failed = results == [] and errors
    return JSONResponse({"indexed": results, "errors": errors, **({"error": errors[0]["error"]} if failed else {})},
                        status_code=400 if failed else 200)


@authed
async def sources_delete(request, user):
    try:
        name = safe_filename(request.path_params["name"])
    except ValueError as e:
        return err(str(e))

    def work():
        with WRITE_LOCK:
            idx = indexing.UserIndex(user)
            idx.remove_source(name)
            (idx.upload_dir / name).unlink(missing_ok=True)
    await run_in_threadpool(work)
    return JSONResponse({"ok": True})


# ------------------------------------------------------------------ chat / studio
@authed
async def ask(request, user):
    d = await body(request)
    question = str(d.get("question", "")).strip()[:2000]
    mode = "smart"
    if not question:
        return err("Type a question first.")
    allowed = selected(d)
    idx = indexing.UserIndex(user)
    history = store.get_history(user)[-6:]
    result = await run_in_threadpool(qa.ask, idx, question, mode, allowed, history)
    entry = store.add_history(user, question, result["answer"], result["sources"], mode, parts=1,
                              truncated=result["truncated"], chunk_ids=result["chunk_ids"], kind=result["kind"],
                              problem=result.get("problem", False))
    return JSONResponse(entry)


@authed
async def continue_reply(request, user):
    d = await body(request)
    entry = store.get_entry(user, str(d.get("id", "")))
    if not entry or not entry.get("truncated"):
        return err("Nothing to continue.", 404)
    parts = int(entry.get("parts", 1))
    if parts >= qa.MAX_PARTS:
        return err("This answer is already long. Ask a narrower question (for example, fewer items at once).")
    idx = indexing.UserIndex(user)
    try:
        text, truncated = await run_in_threadpool(qa.continue_answer, idx, entry)
    except ValueError as e:
        return err(str(e))
    joined = entry["answer"].rstrip() + ("" if text[:1] in ".,;:)" else " ") + text.lstrip()
    updated = store.update_history(user, entry["id"], answer=joined, truncated=truncated, parts=parts + 1)
    return JSONResponse(updated)


@authed
async def summary(request, user):
    d = await body(request)
    idx = indexing.UserIndex(user)
    result = await run_in_threadpool(qa.summarise, idx, selected(d))
    entry = store.add_history(user, "Summary of the selected sources", result["answer"], result["sources"], "summary",
                              parts=1, truncated=result["truncated"], chunk_ids=result["chunk_ids"], kind=result["kind"])
    return JSONResponse(entry)


@authed
async def key_concepts(request, user):
    d = await body(request)
    allowed = selected(d)
    idx = indexing.UserIndex(user)
    chunks = [c for c in idx.chunks.values() if allowed is None or c["source_file"] in allowed]
    return JSONResponse({"concepts": concepts.top_concepts(chunks)})


@authed
async def graph_view(request, user):
    d = await body(request)
    idx = indexing.UserIndex(user)
    return JSONResponse(await run_in_threadpool(graph.viz, idx, selected(d)))


@authed
async def graph_concept(request, user):
    d = await body(request)
    name = str(d.get("name", ""))[:80]
    idx = indexing.UserIndex(user)
    passages = await run_in_threadpool(graph.concept_passages, idx, name, selected(d))
    return JSONResponse({"name": name, "passages": passages})


@authed
async def history(request, user):
    return JSONResponse({"history": store.get_history(user)[-50:]})


@authed
async def notes_list(request, user):
    return JSONResponse({"notes": store.get_notes(user)})


@authed
async def notes_add(request, user):
    d = await body(request)
    try:
        note = store.add_note(user, str(d.get("text", "")), str(d.get("origin", "")), str(d.get("question", "")))
    except ValueError as e:
        return err(str(e))
    return JSONResponse(note)


@authed
async def notes_delete(request, user):
    store.delete_note(user, request.path_params["note_id"])
    return JSONResponse({"ok": True})


# ------------------------------------------------------------------ privacy: download / delete my data
@authed
async def export_pdf(request, user):
    idx = indexing.UserIndex(user)
    gdata = await run_in_threadpool(graph.viz, idx, None, 30, 45, True)   # small, connected map for print
    notes = store.get_notes(user)
    history = store.get_history(user)
    for n in notes:  # notes saved before questions were stored: recover the question from the chat history
        if not n.get("question"):
            head = n["text"][:150]
            n["question"] = next((h["question"] for h in history if h.get("answer", "").strip()[:150] == head), "")
    data = await run_in_threadpool(export.build_pdf, workspaces.get(user)["name"], notes, gdata)
    return Response(data, media_type="application/pdf",
                    headers={"Content-Disposition": 'attachment; filename="my-data.pdf"', "Cache-Control": "no-store"})


@authed
async def delete_data(request, user):
    def work():
        with WRITE_LOCK:
            return indexing.UserIndex(user).wipe()
    gone = await run_in_threadpool(work)
    return JSONResponse({"ok": True, "fully_removed": gone})


# ------------------------------------------------------------------ pages
async def index_page(request):
    return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-store"})


@asynccontextmanager
async def lifespan(app):
    workspaces.migrate_legacy()
    workspaces.list_all()
    print("Loading embedding model (first run downloads ~130 MB)...")
    await run_in_threadpool(indexing.get_embedder)
    if config.RERANK:
        print("Loading reranker (first run downloads ~90 MB)...")
        import rerank
        await run_in_threadpool(rerank.load)
    print("Ready.")
    yield


routes = [
    Route("/", index_page),
    Route("/api/me", me),
    Route("/api/workspaces", ws_list),
    Route("/api/workspaces", ws_create, methods=["POST"]),
    Route("/api/workspaces/{ws_id}", ws_rename, methods=["PATCH"]),
    Route("/api/workspaces/{ws_id}", ws_delete, methods=["DELETE"]),
    Route("/api/sources", sources_list),
    Route("/api/sources", sources_upload, methods=["POST"]),
    Route("/api/sources/{name}", sources_delete, methods=["DELETE"]),
    Route("/api/ask", ask, methods=["POST"]),
    Route("/api/continue", continue_reply, methods=["POST"]),
    Route("/api/summary", summary, methods=["POST"]),
    Route("/api/concepts", key_concepts, methods=["POST"]),
    Route("/api/graph", graph_view, methods=["POST"]),
    Route("/api/graph/concept", graph_concept, methods=["POST"]),
    Route("/api/history", history),
    Route("/api/notes", notes_list),
    Route("/api/notes", notes_add, methods=["POST"]),
    Route("/api/notes/{note_id}", notes_delete, methods=["DELETE"]),
    Route("/api/export.pdf", export_pdf),
    Route("/api/data", delete_data, methods=["DELETE"]),
    Mount("/static", StaticFiles(directory=str(STATIC)), name="static"),
]

app = Starlette(routes=routes, middleware=[Middleware(Security)], lifespan=lifespan)

if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=int(os.environ.get("PORT", "7860")), log_level="warning")
