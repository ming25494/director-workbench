"""On-demand thumbnails for media pickers; cloud library playback remains unchanged."""
from __future__ import annotations
import hashlib
import os
import threading
from pathlib import Path
from .config import DATA_DIR
from .edit_media import media_path
from .media_runtime import run as run_media
from .post_studio import FFMPEG, _probe
from .store import store

THUMB_DIR = DATA_DIR / "media_thumbs"
THUMB_DIR.mkdir(parents=True, exist_ok=True)
COLLECTIONS = ("cloud_assets", "generations", "post_sources", "remix_clips", "hot_radar")

def thumbnail(item_id: str) -> Path:
    item = next((row for collection in COLLECTIONS for row in store.list_items(collection) if str(row.get("id")) == item_id), None)
    if not item:
        raise FileNotFoundError("素材不存在")
    source = media_path(item)
    if (item.get("mediaKind") or item.get("kind")) == "image":
        return source
    if not FFMPEG:
        raise RuntimeError("FFmpeg 不可用")
    stat = source.stat()
    key = hashlib.sha256((str(source.resolve()) + "|" + str(stat.st_size) + "|" + str(stat.st_mtime_ns)).encode()).hexdigest()
    target = THUMB_DIR / (key + ".jpg")
    if target.is_file() and target.stat().st_size:
        return target
    duration = _probe(source)
    seek = max(0.0, min(duration * 0.18, max(0.0, duration - 0.1)))
    temp = target.with_name(target.stem + ".tmp." + str(os.getpid()) + "." + str(threading.get_ident()) + ".jpg")
    try:
        result = run_media([FFMPEG, "-y", "-v", "error", "-ss", "%.3f" % seek, "-i", str(source), "-frames:v", "1", "-vf", "scale=288:192:force_original_aspect_ratio=increase,crop=288:192", "-q:v", "5", str(temp)], capture_output=True, text=True, timeout=45)
        if result.returncode or not temp.is_file() or not temp.stat().st_size:
            raise RuntimeError((result.stderr or "FFmpeg 未生成缩略图")[-500:])
        os.replace(temp, target)
        return target
    finally:
        temp.unlink(missing_ok=True)
