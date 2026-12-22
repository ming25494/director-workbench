"""Temporary video assets for the one-click preflight workflow."""
from __future__ import annotations

import re
import time
from pathlib import Path

from .config import DATA_DIR
from .store import make_id, now_iso, store

TEMP_DIR = DATA_DIR / "audit_temp"
# 建目录失败（权限/只读卷）时不要连带把整个模块导入失败，
# 否则 /api/compliance/temp-assets 会 500，前端刷新链整体中断、侧栏卡在「检测中…」。
TEMP_DIR_ERROR = ""
try:
    TEMP_DIR.mkdir(parents=True, exist_ok=True)
except OSError as exc:
    TEMP_DIR_ERROR = str(exc)
VIDEO_EXTENSIONS = {".mp4", ".mov", ".m4v", ".mkv", ".webm", ".avi"}
MAX_AGE_SECONDS = 24 * 60 * 60


def cleanup_expired(now: float | None = None) -> dict:
    cutoff = (time.time() if now is None else float(now)) - MAX_AGE_SECONDS
    deleted = 0
    for item in store.list_items("audit_temp_assets"):
        try:
            path = Path(str(item.get("mediaPath") or "")).resolve()
            try:
                created = float(item.get("createdEpoch") or (path.stat().st_mtime if path.is_file() else 0))
            except (TypeError, ValueError):
                created = 0.0
            if created >= cutoff:
                continue
            if TEMP_DIR.resolve() in path.parents:
                path.unlink(missing_ok=True)
            store.delete_item("audit_temp_assets", str(item.get("id") or ""))
            deleted += 1
        except OSError:
            # 单个坏文件（无权限/被占用）不应让整个临时素材列表 500
            continue
    return {"deleted": deleted}


def finalize_upload(source_path: str | Path, filename: str) -> dict:
    if TEMP_DIR_ERROR:
        raise ValueError("临时上传目录不可写：" + TEMP_DIR_ERROR)
    cleanup_expired()
    source = Path(source_path).resolve()
    if not source.is_file() or TEMP_DIR.resolve() not in source.parents:
        raise ValueError("临时上传文件不存在")
    name = Path(str(filename or "video.mp4").replace("\\", "/")).name
    ext = Path(name).suffix.lower()
    if ext not in VIDEO_EXTENSIONS:
        raise ValueError("仅支持 MP4、MOV、M4V、MKV、WebM 或 AVI 视频")
    item_id = make_id("audit_tmp")
    safe = re.sub(r"[^\w.\-\u4e00-\u9fff]+", "_", Path(name).stem).strip("._-") or "待检视频"
    target = (TEMP_DIR / (item_id + ext)).resolve()
    if TEMP_DIR.resolve() not in target.parents:
        raise ValueError("临时上传路径无效")
    source.replace(target)
    item = {
        "id": item_id,
        "title": safe,
        "filename": name[:240],
        "mediaKind": "video",
        "kind": "video",
        "mediaPath": str(target),
        "previewUrl": "/api/compliance/temp-file/" + item_id,
        "source": "一键审核临时上传",
        "createdEpoch": time.time(),
        "createdAt": now_iso(),
    }
    return store.upsert_item("audit_temp_assets", item, "audit_tmp")


def list_temp_assets() -> list[dict]:
    cleanup_expired()
    return store.list_items("audit_temp_assets")
