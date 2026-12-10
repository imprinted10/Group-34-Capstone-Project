"""Optional reranker: a small cross-encoder re-scores the top candidates against the question.
It reads question + passage together, so 'limitations' can match 'not a panacea'. CPU, ~90 MB."""
import config

_model = []


def load():
    """Load once. Returns None (and the app keeps working without reranking) if it cannot be loaded."""
    if not _model:
        try:
            import torch
            from sentence_transformers import CrossEncoder
            if not torch.cuda.is_available():
                torch.set_num_threads(config.NUM_THREAD)
            _model.append(CrossEncoder(config.RERANK_MODEL, max_length=256))
        except Exception as e:  # missing package, no internet on first download, ...
            print(f"Reranker unavailable ({e}); continuing without it.")
            _model.append(None)
    return _model[0]


def rerank(query, chunks, top_k):
    """Best `top_k` chunks by cross-encoder score. Falls back to the original order if no model."""
    model = load()
    if model is None or len(chunks) <= 1:
        return chunks[:top_k]
    texts = [f"{c['heading']}\n{c['text']}" if c.get("heading") else c["text"] for c in chunks]
    scores = model.predict([(query, t) for t in texts], batch_size=8, show_progress_bar=False)
    order = sorted(range(len(chunks)), key=lambda i: float(scores[i]), reverse=True)
    return [chunks[i] for i in order[:top_k]]
