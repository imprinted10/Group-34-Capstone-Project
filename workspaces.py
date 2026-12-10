"""Workspaces: one per project/subject. Each has its own folder (documents, index, chats, notes, graph).
The list lives in data/workspaces.json; folders are data/workspaces/<id>. Old per-account folders
(data/users/<name>) are moved in as workspaces on first start."""
import json
import re
import shutil
import threading
import time
import uuid

import config

_LOCK = threading.RLock()
DEFAULT_NAME = "My workspace"


def _path():
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    return config.DATA_DIR / "workspaces.json"


def _load():
    p = _path()
    try:
        data = json.loads(p.read_text(encoding="utf-8")) if p.exists() else []
        return data if isinstance(data, list) else []
    except (ValueError, OSError):
        return []


def _save(items):
    _path().write_text(json.dumps(items, ensure_ascii=False), encoding="utf-8")


def clean_name(name):
    name = re.sub(r"\s+", " ", str(name or "")).strip()[:60]
    if not name:
        raise ValueError("give the workspace a name")
    return name


def _unique(items, name, skip_id=None):
    if any(w["name"].lower() == name.lower() and w["id"] != skip_id for w in items):
        raise ValueError("a workspace with this name already exists")


def _new(items, name):
    ws = {"id": uuid.uuid4().hex[:8], "name": name, "created": time.strftime("%Y-%m-%d")}
    config.user_dir(ws["id"]).mkdir(parents=True, exist_ok=True)
    items.append(ws)
    return ws


def list_all():
    with _LOCK:
        items = _load()
        if not items:
            _new(items, DEFAULT_NAME)
            _save(items)
        return items


def exists(ws_id):
    return any(w["id"] == ws_id for w in list_all())


def get(ws_id):
    return next((w for w in list_all() if w["id"] == ws_id), None)


def create(name):
    with _LOCK:
        items = list_all()
        name = clean_name(name)
        _unique(items, name)
        ws = _new(items, name)
        _save(items)
        return ws


def rename(ws_id, name):
    with _LOCK:
        items = list_all()
        name = clean_name(name)
        _unique(items, name, skip_id=ws_id)
        for w in items:
            if w["id"] == ws_id:
                w["name"] = name
                _save(items)
                return w
        raise ValueError("workspace not found")


def remove(ws_id):
    """Deletes the workspace and everything in it. A fresh empty one appears if it was the last."""
    with _LOCK:
        items = [w for w in list_all() if w["id"] != ws_id]
        try:
            from chromadb.api.client import SharedSystemClient
            SharedSystemClient.clear_system_cache()  # release file handles (Windows)
        except Exception:
            pass
        shutil.rmtree(config.user_dir(ws_id), ignore_errors=True)
        _save(items)
        return list_all()


def migrate_legacy():
    """Move data/users/<name> (old multi-account layout) into workspaces named after the old accounts."""
    old = config.DATA_DIR / "users"
    if not old.is_dir():
        return
    with _LOCK:
        items = _load()
        known = {w["id"] for w in items}
        for d in sorted(old.iterdir()):
            if not d.is_dir() or not re.fullmatch(r"[a-z0-9_-]{3,32}", d.name) or d.name in known:
                continue
            target = config.user_dir(d.name)
            if target.exists():
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(d), str(target))
            items.append({"id": d.name, "name": d.name, "created": time.strftime("%Y-%m-%d")})
        _save(items)
        try:
            old.rmdir()  # only succeeds if empty
        except OSError:
            pass
