"""Stage 4a - LLM backend. Talks to any Ollama-compatible server:
local (http://localhost:11434) or a Colab tunnel URL. Switch with the LLM_URL env var."""
import requests

import config


def chat_ex(messages):
    """Returns (text, truncated). truncated=True means the reply stopped at the MAX_TOKENS limit."""
    url = config.LLM_URL.rstrip("/") + "/api/chat"
    headers = {"Authorization": f"Bearer {config.LLM_API_KEY}"} if config.LLM_API_KEY else {}
    payload = {
        "model": config.LLM_MODEL,
        "messages": messages,
        "stream": False,
        "keep_alive": config.KEEP_ALIVE,
        "options": {"num_ctx": config.NUM_CTX, "num_predict": config.MAX_TOKENS,
                    "temperature": 0.1, "num_thread": config.NUM_THREAD},
    }
    try:
        r = requests.post(url, json=payload, headers=headers, timeout=300)
        r.raise_for_status()
        data = r.json()
        return data["message"]["content"].strip(), data.get("done_reason") == "length"
    except requests.ConnectionError:
        return f"Cannot reach the LLM server at {config.LLM_URL}. Is Ollama running (and the model pulled)?", False
    except Exception as e:  # keep the UI alive on any backend error
        return f"LLM error: {e}", False


def chat(messages):
    return chat_ex(messages)[0]
