"""Central settings. Every value can be overridden with an environment variable,
so the same code runs on a laptop (Ollama) or against a Colab-hosted LLM."""
import os
import re
from pathlib import Path

DATA_DIR = Path(os.environ.get("DOCINTEL_DATA", "data"))

# --- embeddings / retrieval ---
EMBED_MODEL = os.environ.get("EMBED_MODEL", "BAAI/bge-small-en-v1.5")
QUERY_PREFIX = "Represent this sentence for searching relevant passages: "
CHUNK_CHARS = 900
CHUNK_OVERLAP = 120
TOP_K_EACH = 20      # candidates taken from dense and from BM25
TOP_K_FINAL = 4      # chunks sent to the LLM
MAX_SNIPPET_CHARS = 900

# --- LLM (Ollama-compatible endpoint: local or a Colab tunnel URL) ---
LLM_URL = os.environ.get("LLM_URL", "http://localhost:11434")
LLM_MODEL = os.environ.get("LLM_MODEL", "qwen2.5:3b")
LLM_API_KEY = os.environ.get("LLM_API_KEY", "")
NUM_CTX = int(os.environ.get("NUM_CTX", "2048"))
MAX_TOKENS = int(os.environ.get("MAX_TOKENS", "300"))

# --- low-resource limits (keep a weak laptop cool) ---
NUM_THREAD = int(os.environ.get("NUM_THREAD", "2"))      # CPU threads for embeddings + LLM
KEEP_ALIVE = os.environ.get("KEEP_ALIVE", "1m")          # unload the LLM from RAM after 1 idle minute
EMBED_BATCH = int(os.environ.get("EMBED_BATCH", "8"))

# --- reranker (re-scores the best candidates; small CPU model) ---
RERANK = os.environ.get("RERANK", "1") == "1"
RERANK_MODEL = os.environ.get("RERANK_MODEL", "cross-encoder/ms-marco-MiniLM-L-6-v2")
RERANK_CANDIDATES = int(os.environ.get("RERANK_CANDIDATES", "20"))   # how many hybrid results get re-scored

# --- chat memory (follow-up questions): last N answered turns, trimmed, no extra LLM call ---
MEMORY_TURNS = int(os.environ.get("MEMORY_TURNS", "2"))
MEMORY_CHARS = int(os.environ.get("MEMORY_CHARS", "350"))

# --- OCR for scanned pages (light: only pages with no text, one page at a time, only at upload) ---
OCR = os.environ.get("OCR", "1") == "1"
OCR_MAX_PAGES = int(os.environ.get("OCR_MAX_PAGES", "30"))   # per file, protects a weak laptop
OCR_DPI = int(os.environ.get("OCR_DPI", "150"))

# --- knowledge graph ---
GRAPH_EXTRA = int(os.environ.get("GRAPH_EXTRA", "2"))              # graph-linked passages added in "graph" mode
GRAPH_SNIPPET = int(os.environ.get("GRAPH_SNIPPET", "600"))        # shorter text for linked passages (keeps the prompt small)
GRAPH_MAX_CONCEPTS = int(os.environ.get("GRAPH_MAX_CONCEPTS", "150"))


def safe_username(name: str) -> str:
    """Only letters, digits, _ and - (prevents path tricks like ../). Lower-cased."""
    if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9_-]{3,32}", name):
        raise ValueError("username must be 3-32 chars: letters, digits, _ or -")
    return name.lower()


def user_dir(workspace_id: str) -> Path:
    """Folder of one workspace (the id is validated, so no path tricks)."""
    return DATA_DIR / "workspaces" / safe_username(workspace_id)
