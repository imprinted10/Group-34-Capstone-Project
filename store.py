"""Per-user history (questions + answers) and notes, kept as small JSON files in the user's folder."""
import json
import time
import uuid

import config

MAX_HISTORY = 500
MAX_NOTES = 200


def _path(username, name):
    d = config.user_dir(username)
    d.mkdir(parents=True, exist_ok=True)
    return d / name


def _load(username, name):
    p = _path(username, name)
    if not p.exists():
        return []
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return []


def _save(username, name, data):
    _path(username, name).write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def _now():
    return time.strftime("%Y-%m-%d %H:%M:%S")


# ---------- history ----------
def get_history(username):
    return _load(username, "history.json")


def add_history(username, question, answer, sources, mode, **extra):
    items = get_history(username)
    entry = {"id": uuid.uuid4().hex[:12], "ts": _now(), "question": question,
             "answer": answer, "sources": sources, "mode": mode, **extra}
    items.append(entry)
    _save(username, "history.json", items[-MAX_HISTORY:])
    return entry


def get_entry(username, entry_id):
    return next((h for h in get_history(username) if h.get("id") == entry_id), None)


def update_history(username, entry_id, **fields):
    items = get_history(username)
    for h in items:
        if h.get("id") == entry_id:
            h.update(fields)
            _save(username, "history.json", items)
            return h
    return None


# ---------- notes ----------
def get_notes(username):
    return _load(username, "notes.json")


def add_note(username, text, origin, question=""):
    text = (text or "").strip()[:1500]
    if not text:
        raise ValueError("note is empty")
    items = get_notes(username)
    note = {"id": uuid.uuid4().hex[:12], "ts": _now(), "text": text, "origin": (origin or "My note")[:120],
            "question": (question or "").strip()[:500]}
    items.append(note)
    _save(username, "notes.json", items[-MAX_NOTES:])
    return note


def delete_note(username, note_id):
    items = get_notes(username)
    kept = [n for n in items if n.get("id") != note_id]
    _save(username, "notes.json", kept)
    return len(kept) != len(items)
