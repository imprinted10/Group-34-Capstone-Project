# Documents Intelligence System

The Documents Intelligence System helps students and researchers ask questions across their own reading material and check where an answer came from. For example, a student can upload two papers, select both, and ask “How do these papers compare their methods?” The app searches the selected papers and asks a language model to answer from the passages it finds. Numbered sources let the student check the wording in context.

## How a question becomes a cited answer

1. **Upload the reading material.** The web interface sends PDF, plain-text, or Markdown files to the server. The ingestion code splits each file into short passages and keeps the filename, page, and available heading with each one. This lets a passage point back to its source even after the document has been split. See [server.py](../server.py) and [ingestion.py](../ingestion.py).
2. **Make the passages searchable.** Each workspace keeps a keyword index (BM25) and a vector index (ChromaDB). Keyword search helps find an exact term such as an algorithm name. Vector search can find a passage that expresses the same idea in different words. See [indexing.py](../indexing.py).
3. **Find evidence across the selected files.** The search code combines the two ranked lists. For a comparison question like the one above, the app can also bring in passages linked by shared concepts. The graph connects terms that appear together in passages, so readers can inspect what connects two results. See [retrieval.py](../retrieval.py) and [graph.py](../graph.py).
4. **Write an answer the reader can check.** The app numbers the retrieved passages and sends them with the question to an Ollama-compatible model. It asks the model to cite those numbers and to say when the excerpts do not answer the question. Each source entry includes the filename, page, and a short excerpt so the reader can check whether it supports the claim. See [qa.py](../qa.py) and [llm.py](../llm.py).

Readers can also summarize selected material, explore the concept graph, and save notes within a workspace. To see how the project checks search quality, [evaluate.py](../evaluate.py) compares retrieval modes by measuring where passages containing expected phrases rank for a set of [evaluation questions](../eval_questions.json).
