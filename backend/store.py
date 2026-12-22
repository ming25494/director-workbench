"""原子 JSON 文件持久层（临时文件写入 + os.replace 防损坏）。"""
from __future__ import annotations
import fcntl
import json
import os
import threading
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from .config import DATA_DIR, DEFAULT_SETTINGS

# RLock：写方法持有 _LOCK 时 _file_lock 内部会再次进入，需可重入。
_LOCK = threading.RLock()
_LOCK_FILES: dict[str, Any] = {}


@contextmanager
def _file_lock(name: str):
    """跨进程排他锁，保证 read-modify-write 原子性，避免多进程各自持旧列表整体覆盖。

    调用方已持有进程内 _LOCK；此处再用 flock 做跨进程串行。锁文件与数据文件同目录，
    每个集合复用一个 fd（同一 open file description），配合外层 _LOCK 实现进程内外双重串行。
    """
    with _LOCK:
        lock = _LOCK_FILES.get(name)
        if lock is None:
            DATA_DIR.mkdir(parents=True, exist_ok=True)
            lock = open(DATA_DIR / f".{name}.lock", "a+")
            _LOCK_FILES[name] = lock
    fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
    try:
        yield
    finally:
        fcntl.flock(lock.fileno(), fcntl.LOCK_UN)


def now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def make_id(prefix: str) -> str:
    return f"{prefix}_{time.strftime('%Y%m%d%H%M%S')}_{uuid.uuid4().hex[:6]}"


def _file_path(name: str) -> Path:
    return DATA_DIR / f"{name}.json"


def _read_raw(name: str, default: Any) -> Any:
    path = _file_path(name)
    if not path.is_file():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def _write_atomic(name: str, data: Any) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    path = _file_path(name)
    tmp = path.with_suffix(f".json.tmp.{os.getpid()}.{threading.get_ident()}")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


class JsonStore:
    """线程安全的本地持久化访问层。"""

    def get_settings(self) -> dict:
        with _LOCK:
            saved = _read_raw("settings", {})
            merged = dict(DEFAULT_SETTINGS)
            if isinstance(saved, dict):
                merged.update({k: v for k, v in saved.items() if v is not None})
            return merged

    def save_settings(self, patch: dict) -> dict:
        with _file_lock("settings"):
            current = _read_raw("settings", {})
            if not isinstance(current, dict):
                current = {}
            merged = dict(DEFAULT_SETTINGS)
            merged.update(current)
            for k in DEFAULT_SETTINGS.keys():
                if k in patch:
                    merged[k] = patch[k]
            merged["updatedAt"] = now_iso()
            _write_atomic("settings", merged)
            return merged

    def list_items(self, collection: str) -> list[dict]:
        with _LOCK:
            items = _read_raw(collection, [])
            if not isinstance(items, list):
                return []
            return sorted(items, key=lambda x: str(x.get("updatedAt") or ""), reverse=True)

    def get_item(self, collection: str, item_id: str) -> dict | None:
        with _LOCK:
            items = _read_raw(collection, [])
            if not isinstance(items, list):
                return None
            for it in items:
                if it.get("id") == item_id:
                    return it
            return None

    def upsert_item(self, collection: str, item: dict, prefix: str) -> dict:
        with _file_lock(collection):
            items = _read_raw(collection, [])
            if not isinstance(items, list):
                items = []
            record = dict(item)
            if not record.get("id"):
                record["id"] = make_id(prefix)
                record["createdAt"] = now_iso()
            record["updatedAt"] = now_iso()
            replaced = False
            for idx, existing in enumerate(items):
                if existing.get("id") == record["id"]:
                    record.setdefault("createdAt", existing.get("createdAt") or now_iso())
                    items[idx] = record
                    replaced = True
                    break
            if not replaced:
                items.insert(0, record)
            _write_atomic(collection, items)
            return record

    def delete_item(self, collection: str, item_id: str) -> bool:
        with _file_lock(collection):
            items = _read_raw(collection, [])
            if not isinstance(items, list):
                return False
            new_items = [x for x in items if x.get("id") != item_id]
            if len(new_items) == len(items):
                return False
            _write_atomic(collection, new_items)
            return True

    def get_all_job_meta(self) -> dict[str, dict]:
        with _LOCK:
            raw = _read_raw("job_meta", {})
            return raw if isinstance(raw, dict) else {}

    def set_job_meta(self, job_id: str, patch: dict) -> dict:
        with _file_lock("job_meta"):
            raw = _read_raw("job_meta", {})
            if not isinstance(raw, dict):
                raw = {}
            cur = dict(raw.get(job_id) or {})
            if "displayName" in patch:
                cur["displayName"] = str(patch["displayName"] or "").strip()
            cur["updatedAt"] = now_iso()
            raw[job_id] = cur
            _write_atomic("job_meta", raw)
            return cur

    def delete_job_meta(self, job_id: str) -> None:
        with _file_lock("job_meta"):
            raw = _read_raw("job_meta", {})
            if isinstance(raw, dict) and job_id in raw:
                raw.pop(job_id, None)
                _write_atomic("job_meta", raw)


store = JsonStore()
