"""Basic PII masking applied to anything sent to a REMOTE LLM (e.g. Colab).
Regex-only for the MVP; swap in Microsoft Presidio later for names/addresses."""
import os
import re
from urllib.parse import urlparse

import config

_PATTERNS = [
    (re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"), "[EMAIL]"),
    (re.compile(r"(?<!\d)\d{4}\s\d{4}\s\d{4}(?!\d)"), "[ID_NUMBER]"),
    (re.compile(r"(?<!\d)(?:\+\d{1,3}[\s-]?)?\d{10}(?!\d)"), "[PHONE]"),
]


def mask_pii(text):
    for pattern, label in _PATTERNS:
        text = pattern.sub(label, text)
    return text


def should_mask():
    """MASK_PII=1/0 forces it; default 'auto' masks only when the LLM is not on this machine."""
    flag = os.environ.get("MASK_PII", "auto").lower()
    if flag in ("1", "true", "yes"):
        return True
    if flag in ("0", "false", "no"):
        return False
    host = urlparse(config.LLM_URL).hostname or ""
    return host not in ("localhost", "127.0.0.1", "::1")
