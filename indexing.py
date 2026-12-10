"""Stage 2 - per-user storage: ChromaDB (dense) + BM25 (keyword), all on local disk.

Each user gets an isolated folder: data/users/<name>/{uploads, chroma, chunks.json}.
"""
import json
import re
import shutil

import config
import mathtext

_embedder = None


def get_embedder():
    global _embedder
    if _embedder is None:
        import torch
        from sentence_transformers import SentenceTransformer
        # GPU on Colab's T4, plain CPU on a laptop without one
        device = "cuda" if torch.cuda.is_available() else "cpu"
        if device == "cpu":
            torch.set_num_threads(config.NUM_THREAD)  # don't let embedding hog every core
        _embedder = SentenceTransformer(config.EMBED_MODEL, device=device)
    return _embedder


def _tok(text):
    return re.findall(r"[a-z0-9]+", text.lower())


def _embed_text(c):
    text = f"{c['heading']}\n{c['text']}" if c.get("heading") else c["text"]
    return mathtext.expand(text)  # symbol names (integral, sum, alpha ...) make formulas searchable


class UserIndex:
    def __init__(self, username):
        self.root = config.user_dir(username)
        self.upload_dir = self.root / "uploads"
        self.upload_dir.mkdir(parents=True, exist_ok=True)
        self.chunks_path = self.root / "chunks.json"
        self.chunks = {}
        if self.chunks_path.exists():
            self.chunks = json.loads(self.chunks_path.read_text(encoding="utf-8"))
        self._col = None
        self._bm25 = None
        self._bm25_ids = []

    # ---------- storage ----------
    def _collection(self):
        if self._col is None:
            import chromadb
            from chromadb.config import Settings
            client = chromadb.PersistentClient(
                path=str(self.root / "chroma"),
                settings=Settings(anonymized_telemetry=False),  # no data leaves the machine
            )
            self._col = client.get_or_create_collection("docs", metadata={"hnsw:space": "cosine"})
        return self._col

    def _save(self):
        self.chunks_path.write_text(json.dumps(self.chunks), encoding="utf-8")
        self._bm25 = None

    def remove_source(self, source_file):
        ids = [i for i, c in self.chunks.items() if c["source_file"] == source_file]
        if ids:
            self._collection().delete(ids=ids)
            for i in ids:
                del self.chunks[i]
            self._save()

    def add_chunks(self, chunks, batch=None):
        batch = batch or config.EMBED_BATCH
        if not chunks:
            return
        self.remove_source(chunks[0]["source_file"])  # re-upload replaces the old version
        col, emb = self._collection(), get_embedder()
        for s in range(0, len(chunks), batch):
            part = chunks[s:s + batch]
            vecs = emb.encode([_embed_text(c) for c in part], batch_size=batch,
                              normalize_embeddings=True, show_progress_bar=False).tolist()
            col.upsert(
                ids=[c["chunk_id"] for c in part],
                embeddings=vecs,
                documents=[c["text"] for c in part],
                metadatas=[{"source_file": c["source_file"], "page": c["page"],
                            "heading": c["heading"]} for c in part],
            )
        for c in chunks:
            self.chunks[c["chunk_id"]] = c
        self._save()

    # ---------- search ----------
    def _allowed_ids(self, allowed):
        return None if allowed is None else {i for i, c in self.chunks.items() if c["source_file"] in allowed}

    def dense_search(self, query, k, allowed=None):
        if not self.chunks:
            return []
        keep = self._allowed_ids(allowed)
        n = len(self.chunks) if keep is not None else min(k, len(self.chunks))
        q = get_embedder().encode([config.QUERY_PREFIX + mathtext.expand(query)], normalize_embeddings=True).tolist()
        ids = self._collection().query(query_embeddings=q, n_results=n)["ids"][0]
        if keep is not None:
            ids = [i for i in ids if i in keep]
        return ids[:k]

    def bm25_search(self, query, k, allowed=None):
        if not self.chunks:
            return []
        keep = self._allowed_ids(allowed)
        if self._bm25 is None:
            from rank_bm25 import BM25Okapi
            self._bm25_ids = list(self.chunks)
            self._bm25 = BM25Okapi([_tok(_embed_text(self.chunks[i])) for i in self._bm25_ids])
        scores = self._bm25.get_scores(_tok(mathtext.expand(query)))
        order = sorted(range(len(scores)), key=lambda i: -scores[i])
        out = [self._bm25_ids[i] for i in order if scores[i] > 0]
        if keep is not None:
            out = [i for i in out if i in keep]
        return out[:k]

    # ---------- housekeeping ----------
    def sources(self):
        counts = {}
        for c in self.chunks.values():
            counts[c["source_file"]] = counts.get(c["source_file"], 0) + 1
        return counts

    def wipe(self):
        """'Delete my data': removes uploads, vectors, chunks, history and notes. True if the folder is gone."""
        self._col = None
        try:  # release ChromaDB's open file handles first (needed on Windows)
            from chromadb.api.client import SharedSystemClient
            SharedSystemClient.clear_system_cache()
        except Exception:
            pass
        shutil.rmtree(self.root, ignore_errors=True)
        self.chunks = {}
        return not self.root.exists()
