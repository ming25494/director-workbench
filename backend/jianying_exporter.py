"""剪映/CapCut 兼容草稿包导出：主视频轨 + 旁白轨 + 闪避 BGM 轨 + 安全区花字轨。

复用既有 backend/jianying_draft.py 的 DraftProject 与 backend/draft_package.py 的 package_draft，
不重写草稿 JSON 结构；吸收 openfilm/openfilm (MIT, L1) 的声明式时间线原子分镜契约。
"""
from __future__ import annotations

import json
import re
import time
import uuid
from pathlib import Path
from typing import Any

from .config import DATA_DIR
from .draft_package import package_draft
from .edit_media import FFMPEG, probe
from .jianying_draft import DraftProject
from .media_runtime import run as run_media
from .store import store

EXPORT_DIR = DATA_DIR / "jianying_exports"
SUBTITLE_Y = -0.38  # 抖音安全区 Y=68%~75%（剪映坐标 -0.38）


def _safe_name(text: str) -> str:
    name = re.sub(r"[^\w\u4e00-\u9fff-]+", "_", str(text or "")).strip("_")
    return name[:40] or "jianying_draft"


def _resolve_output(body: dict) -> tuple[Path | None, dict]:
    """从 batchId+mp4 或 shots 解析主视频与分镜元数据。"""
    batch_id = str(body.get("batchId") or "").strip()
    mp4 = str(body.get("mp4") or "").strip()
    item = {}
    if batch_id and mp4:
        root = (DATA_DIR / "remix_outputs" / batch_id).resolve()
        cand = (root / mp4).resolve()
        if root in cand.parents and cand.is_file():
            batch = store.get_item("remix_batches", batch_id) or {}
            item = next((x for x in (batch.get("items") or []) if isinstance(x, dict) and str(x.get("mp4") or "") == mp4), {})
            return cand, item
    direct = str(body.get("videoPath") or body.get("path") or "").strip()
    if direct:
        cand = Path(direct).expanduser().resolve()
        if cand.is_file():
            return cand, item
    shots = body.get("shots") or []
    if isinstance(shots, list) and shots:
        first = shots[0]
        if isinstance(first, dict):
            p = Path(str(first.get("videoPath") or first.get("path") or "")).expanduser().resolve()
            if p.is_file():
                return p, first
    return None, item


def _extract_reference_audio(video: Path, out_path: Path) -> Path | None:
    if not FFMPEG:
        return None
    try:
        proc = run_media(
            [FFMPEG, "-y", "-v", "error", "-i", str(video), "-vn", "-c:a", "libmp3lame", "-ar", "44100", str(out_path)],
            capture_output=True,
            timeout=90,
        )
        return out_path if proc.returncode == 0 and out_path.is_file() else None
    except (OSError, subprocess.SubprocessError):
        return None


def _parse_srt(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    text = path.read_text(encoding="utf-8", errors="replace").strip()
    out = []
    for block in re.split(r"\n\s*\n", text):
        lines = [l.strip() for l in block.splitlines() if l.strip()]
        if len(lines) < 3:
            continue
        m = re.search(r"(\d+):(\d+):(\d+)[,.](\d+)\s*-->\s*(\d+):(\d+):(\d+)[,.](\d+)", lines[1])
        if not m:
            continue
        g = [int(x) for x in m.groups()]
        s = g[0] * 3600 + g[1] * 60 + g[2] + g[3] / 1000.0
        e = g[4] * 3600 + g[5] * 60 + g[6] + g[7] / 1000.0
        out.append({"start": round(s, 3), "end": round(e, 3), "text": " ".join(lines[2:])})
    return out


def _ducking_keyframes(start_us: int, duration_us: int, ducking_db: float, vocal_ranges: list[tuple[float, float]]) -> list[dict]:
    """生成 BGM 轨音量闪避关键帧（人声区间压低 duckingDb，区间外恢复 0dB）。"""
    frames = [{"time_offset": 0, "type": "volume", "value": 0.0}]
    for s, e in vocal_ranges:
        if s * 1e6 < start_us or s * 1e6 > start_us + duration_us:
            continue
        frames.append({"time_offset": max(0, round((s * 1e6 - start_us))), "type": "volume", "value": round(float(ducking_db), 2)})
        frames.append({"time_offset": min(duration_us, round((e * 1e6 - start_us))), "type": "volume", "value": 0.0})
    frames.append({"time_offset": duration_us, "type": "volume", "value": 0.0})
    return frames


def export_draft(body: dict | None = None) -> dict[str, Any]:
    """生成标准草稿目录并打包 .zip，返回可下载 URL 与轨道结构。"""
    body = body if isinstance(body, dict) else {}
    video, item = _resolve_output(body)
    EXPORT_DIR.mkdir(parents=True, exist_ok=True)
    name = _safe_name(body.get("name") or item.get("mp4") or f"draft_{int(time.time())}") + "_" + uuid.uuid4().hex[:6]
    draft_root = EXPORT_DIR / "drafts"
    draft_root.mkdir(parents=True, exist_ok=True)

    ducking_db = float(body.get("duckingDb") or -11.0)
    subtitle_y = float(body.get("subtitleY") or SUBTITLE_Y)
    project = DraftProject(name, 1080, 1920, draft_root, overwrite=True)
    project.ensure_track("video", "主视频轨")
    project.ensure_track("audio", "旁白轨")
    bgm_track = project.ensure_track("audio", "BGM 闪避轨")
    text_track = project.ensure_track("text", "花字字幕轨")
    text_track["extra_info"] = {"safeZoneY": subtitle_y, "recommendedY": "68%~75%"}

    duration = 0.0
    if video:
        duration = float(probe(video).get("duration") or 0.0)
        project.add_clip(video, 0, duration, "0s", "主视频轨")
        bgm_audio = _extract_reference_audio(video, draft_root / name / "materials" / "bgm_ref_source.mp3")
    else:
        bgm_audio = None

    # 旁白轨：优先真实配音，否则用参考音轨作为占位素材，保证轨道完整
    voice_lines = body.get("voiceLines") or []
    voice_refs = []
    if isinstance(voice_lines, list) and voice_lines:
        offset = 0.0
        for idx, vl in enumerate(voice_lines):
            if not isinstance(vl, dict):
                continue
            ap = Path(str(vl.get("audioPath") or "")).expanduser().resolve()
            if not ap.is_file():
                continue
            d = float(vl.get("audioDurationSec") or probe(ap).get("duration") or 2.0)
            seg = project.add_media_safe(ap, f"{offset:.6f}s", d, "旁白轨")
            voice_refs.append({"audioPath": str(ap), "start": offset, "duration": d})
            offset += d
    if not voice_refs and bgm_audio:
        project.add_media_safe(bgm_audio, "0s", min(duration, 30.0), "旁白轨")
    elif not voice_refs and video:
        # 兜底：直接从主视频抽音轨
        dummy = _extract_reference_audio(video, draft_root / name / "materials" / "voice_reference.mp3")
        if dummy:
            project.add_media_safe(dummy, "0s", min(duration, 30.0), "旁白轨")

    # BGM 轨 + 闪避音量关键帧
    vocal_ranges = [(v["start"], v["start"] + v["duration"]) for v in voice_refs]
    if bgm_audio:
        project.add_media_safe(bgm_audio, "0s", min(duration, 30.0), "BGM 闪避轨")
        seg = bgm_track["segments"][0]
        kfs = _ducking_keyframes(seg["target_timerange"]["start"], seg["target_timerange"]["duration"], ducking_db, vocal_ranges)
        if isinstance(project.document.get("keyframes"), list):
            project.document["keyframes"].extend(kfs)
        else:
            project.document.setdefault("keyframes", {})["bgmDucking"] = kfs
        extra = dict(project.document.get("extra_info") or {})
        extra["bgmDuckingKeyframes"] = kfs
        project.document["extra_info"] = extra
        seg["common_keyframes"] = kfs
        seg["keyframe_refs"] = []
        seg["extra_info"] = {"duckingDb": ducking_db, "sidechain": True}

    # 花字字幕轨：SRT / voiceLines / shots 台词，统一安全区 Y=-0.38
    captions = []
    srt = body.get("srtPath") or (item.get("srt") and (DATA_DIR / "remix_outputs" / str(body.get("batchId") or "") / str(item.get("srt"))))
    if srt and Path(srt).is_file():
        captions = _parse_srt(Path(srt))
    if not captions and voice_lines:
        offset = 0.0
        for vl in voice_lines:
            if isinstance(vl, dict) and str(vl.get("text") or "").strip():
                d = float(vl.get("audioDurationSec") or 2.0)
                captions.append({"start": offset, "end": offset + d, "text": str(vl["text"]).strip()})
                offset += d + 0.15
    if not captions and isinstance(body.get("subtitles"), list):
        for s in body["subtitles"]:
            if isinstance(s, dict) and str(s.get("text") or "").strip():
                captions.append({"start": float(s.get("start") or 0.0), "end": float(s.get("end") or duration or 3.0), "text": str(s["text"]).strip()})
    if not captions and body.get("title"):
        captions = [{"start": 0.0, "end": max(1.0, min(duration or 3.0, 3.0)), "text": str(body["title"])}]

    for cap in captions[:60]:
        s = float(cap.get("start") or 0.0)
        e = float(cap.get("end") or (s + 2.0))
        if e <= s:
            continue
        seg = project.add_text_simple(cap["text"], f"{s:.6f}s", f"{e - s:.6f}s", "花字字幕轨")
        seg["transform"] = {"x": 0.0, "y": subtitle_y, "scale_x": 1.0, "scale_y": 1.0, "rotation": 0.0}
        seg["extra_info"] = {"safeZoneY": subtitle_y, "x": 0.0, "y": subtitle_y}

    saved = project.save()
    draft_dir = Path(saved["draft_path"])
    zip_name = f"{name}.zip"
    archive = package_draft(draft_dir, EXPORT_DIR / zip_name)
    content = json.loads((draft_dir / "draft_content.json").read_text(encoding="utf-8"))
    return {
        "ok": True,
        "zipName": zip_name,
        "zipUrl": f"/api/export/jianying-file/{zip_name}",
        "draftPath": str(draft_dir),
        "draftContent": content,
        "tracks": [{"name": t["name"], "type": t["type"], "segments": len(t["segments"])} for t in content["tracks"]],
        "subtitleY": subtitle_y,
        "duckingDb": ducking_db,
        "captionCount": len(captions[:60]),
    }
