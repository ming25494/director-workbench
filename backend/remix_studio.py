"""本地混剪片段池与异步 FFmpeg 批量出片。"""
from __future__ import annotations
import itertools
import base64
import json
import os
import random
import re
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor, as_completed
from .media_runtime import run as run_process
import sys
import threading
import time
import uuid
import zipfile
from pathlib import Path

from .ai_client import call_llm

from .config import CLOUD_VAULT_DIR, DATA_DIR, GENERATED_IMAGES_DIR, GENERATED_VIDEOS_DIR
from .cloud_vault import QIANCHUAN_DATA_DIR
from .rea_adapter import load_raw_breakdown, resolve_safe_asset
from .store import make_id, now_iso, store

OUT_DIR = DATA_DIR / "remix_outputs"
OUT_DIR.mkdir(parents=True, exist_ok=True)
FFMPEG = next((p for p in ("/Users/a11/b/bin/ffmpeg", shutil.which("ffmpeg")) if p and Path(p).is_file()), "")
JY_ROOT = Path("/Users/a11/.codex/skills/jianying-editor-skill")
SLOT_ORDER = ("hook", "pain", "demo", "contrast", "scene", "cta")
SLOTS = set(SLOT_ORDER)
_CTA_KEYWORDS = ("直播间", "小黄车", "点击下方", "下单", "拍一单", "立即购买", "戳链接", "右上角", "左下角", "抢购", "领券", "福利价")

# 按时长自主决定叙事结构：短片不硬塞满 6 槽（每镜太短、信息不完整），
# 长片把中段卖点/场景/背书充分展开。返回 (槽位序列, 每镜建议秒数, 说明)。
_DURATION_STRUCTURES = (
    (20,  ("hook", "demo", "cta"),                  "短片聚焦：钩子+核心卖点+收束，3 镜讲清一个点"),
    (32,  ("hook", "pain", "demo", "contrast", "cta"), "标准转化：痛点→卖点→对比背书→收束，5 镜"),
    (48,  ("hook", "pain", "demo", "scene", "contrast", "cta"), "完整叙事：痛点→卖点→场景→背书→收束，6 镜"),
    (10**9, ("hook", "pain", "demo", "demo", "scene", "contrast", "cta"), "长片展开：双卖点+场景+背书，7 镜充分展开"),
)


def _structure_for_duration(target: float) -> dict:
    """根据目标时长自主选择镜头结构，避免固定结构导致信息不完整。"""
    try:
        t = float(target)
    except (TypeError, ValueError):
        t = 25.0
    for ceiling, slots, desc in _DURATION_STRUCTURES:
        if t <= ceiling:
            return {"slots": list(slots), "shots": len(slots),
                    "perShotSec": round(t / max(1, len(slots)), 1), "desc": desc}
    slots = _DURATION_STRUCTURES[-1][1]
    return {"slots": list(slots), "shots": len(slots), "perShotSec": round(t / len(slots), 1), "desc": _DURATION_STRUCTURES[-1][2]}


def _force_cta_if_needed(text: str, slot: str) -> str:
    """Any clip mentioning live-room / purchase CTA cues must live in `cta` (always last)."""
    s = str(text or "")
    if any(k in s for k in _CTA_KEYWORDS):
        return "cta"
    return slot if slot in SLOTS else "demo"


def _normalize_picks(picks: list[dict]) -> list[dict]:
    """Enforce single-pass SLOT_ORDER (hook->pain->demo->contrast->scene->cta), CTA-last, no duplicate slots, files, or shot titles."""
    seen: set[str] = set()
    seen_paths: set[str] = set()
    seen_titles: set[str] = set()
    kept: list[tuple[int, dict]] = []
    rank = {s: i for i, s in enumerate(SLOT_ORDER)}
    for c in picks:
        raw_slot = str(c.get("slot") or "demo")
        slot = _force_cta_if_needed(f"{c.get('title') or ''} {c.get('transcript') or ''} {c.get('subtitle') or ''}", raw_slot)
        media_key = str(c.get("mediaPath") or "").strip()
        title_key = str(c.get("title") or "").strip()
        if slot in seen or (media_key and media_key in seen_paths) or (title_key and title_key in seen_titles):
            continue
        seen.add(slot)
        if media_key:
            seen_paths.add(media_key)
        if title_key:
            seen_titles.add(title_key)
        kept.append((rank.get(slot, len(SLOT_ORDER)), dict(c, slot=slot)))
    kept.sort(key=lambda x: x[0])
    return [c for _, c in kept]


def _pause_cut_points(src: Path, total: float) -> list[float]:
    """Detect natural speech pause timestamps for elastic storyboard cutting (no fixed 6s blind cut)."""
    if not FFMPEG or total < 4.0:
        return []
    try:
        proc = run_process(
            [FFMPEG, "-hide_banner", "-i", str(src), "-af", "silencedetect=n=-32dB:d=0.22", "-f", "null", "-"],
            capture_output=True, text=True, timeout=30,
        )
        text = (proc.stderr or "") + "\n" + (proc.stdout or "")
        pts = []
        last = 0.0
        spans = re.findall(r"silence_start:\s*([0-9.]+).*?silence_end:\s*([0-9.]+)", text, re.S)
        for start, end in spans:
            start, end = float(start), float(end)
            if end - start >= 0.22 and end - last >= 2.2 and end < total - 0.5:
                # Put the next clip at resumed speech; keep the pause at the
                # previous clip's tail instead of leading silence in the next.
                pts.append(round(end, 2))
                last = end
        return pts
    except Exception:
        return []


_CUT_CACHE_DIR = DATA_DIR / "media_cache" / "cut_analysis"


def _cut_cache_key(src: Path, total: float) -> str:
    """按文件路径+mtime_ns+size+时长派生缓存键，素材任一变化即失效。"""
    import hashlib
    try:
        st = src.stat()
        identity = f"{src.resolve()}|{st.st_mtime_ns}|{st.st_size}|{round(float(total), 2)}"
    except Exception:
        identity = f"{src}|{total}"
    return hashlib.sha256(identity.encode("utf-8")).hexdigest()[:32]


def _cut_cache_load(key: str) -> list[float] | None:
    """读取切点缓存；命中返回切点 list，未命中/损坏返回 None。"""
    try:
        data = json.loads((_CUT_CACHE_DIR / (key + ".json")).read_text(encoding="utf-8"))
        pts = data.get("cut_points")
        if isinstance(pts, list) and all(isinstance(x, (int, float)) for x in pts):
            return [float(x) for x in pts]
    except Exception:
        pass
    return None


def _cut_cache_save(key: str, pts: list[float]) -> None:
    """写入切点缓存；失败不影响主流程（缓存仅是加速）。"""
    try:
        _CUT_CACHE_DIR.mkdir(parents=True, exist_ok=True)
        tmp = _CUT_CACHE_DIR / (key + ".json.tmp")
        tmp.write_text(json.dumps({"cut_points": pts}, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, _CUT_CACHE_DIR / (key + ".json"))
    except Exception:
        pass


def _speech_safe_cuts(src: Path, total: float) -> list[float]:
    """Return sorted [0.0, ..., total] boundaries that never force mid-sentence cuts.

    1. When Whisper detects real speech: cut only at punctuated sentence ends
       (snapped to the local acoustic energy valley) or real inter-segment gaps >= 0.25s.
       If continuous speech has no confident boundary, keep it as one intact clip.
    2. When audio has no speech (unavailable, silent, or BGM hallucination rejected):
       fall back to acoustic silence pauses (no forced 6s/12s chop).

    ASR/静音检测结果按素材身份缓存，重复混剪同一素材直接命中，跳过昂贵的 Whisper/ffmpeg 分析。
    仅对真实存在的文件缓存；不存在的路径（如测试中的假路径）绕过缓存，避免不同分析结果串味。
    """
    cacheable = src.is_file()
    key = _cut_cache_key(src, total) if cacheable else None
    if key:
        cached = _cut_cache_load(key)
        if cached is not None:
            return cached
    from . import local_asr
    if local_asr.is_available():
        info = local_asr.analyze_speech(src, total)
        if info["has_speech"]:
            pts = sorted(set([0.0] + info["cut_points"] + [total]))
            if key:
                _cut_cache_save(key, pts)
            return pts
    pause_pts = _pause_cut_points(src, total)
    pts = sorted(set([0.0] + pause_pts + [total]))
    if key:
        _cut_cache_save(key, pts)
    return pts
SLOT_LABELS = {"hook": "钩子", "pain": "痛点", "demo": "核心卖点", "scene": "使用场景", "contrast": "对比背书", "cta": "结尾"}
_LOCK = threading.RLock()
_ACTIVE_BATCHES: set[str] = set()
_BATCH_CONTROLS: dict[str, dict] = {}
_PURGED_BATCHES: set[str] = set()


class _BatchStopped(Exception):
    """用户停止了混剪批次。"""


def _upsert_state(batch: str, state: dict) -> None:
    """持久化批次状态；已被停止/清除的批次不再写回，避免记录复活。"""
    with _LOCK:
        if batch in _PURGED_BATCHES:
            return
        store.upsert_item("remix_batches", state, prefix="remix")


def _set_progress(state: dict, value: float, stage: str = "") -> None:
    """写入 0-100 的真实进度并持久化，前端据此渲染进度条。"""
    state["progress"] = round(max(0.0, min(100.0, float(value))), 1)
    if stage:
        state["stage"] = stage
    state["updatedAt"] = now_iso()
    with _LOCK:
        store.upsert_item("remix_batches", state, prefix="remix")


def _batch_control(batch: str) -> dict:
    with _LOCK:
        ctrl = _BATCH_CONTROLS.get(batch)
        if ctrl is None:
            ctrl = {"pause": threading.Event(), "stop": threading.Event()}
            _BATCH_CONTROLS[batch] = ctrl
        return ctrl


def _gate(batch: str) -> None:
    """逐条出片前的检查点：暂停时阻塞等待，停止时抛出 _BatchStopped。"""
    ctrl = _batch_control(batch)
    while True:
        if ctrl["stop"].is_set():
            raise _BatchStopped()
        if not ctrl["pause"].is_set():
            return
        time.sleep(0.2)


def set_batch_control(batch: str, action: str) -> dict:
    """控制一个混剪批次：pause | resume | stop。"""
    if action not in ("pause", "resume", "stop"):
        raise ValueError("不支持的控制动作")
    ctrl = _batch_control(batch)
    if action == "pause":
        ctrl["stop"].clear()
        ctrl["pause"].set()
    elif action == "resume":
        ctrl["pause"].clear()
    else:
        ctrl["pause"].clear()
        ctrl["stop"].set()
    status = {"pause": "paused", "resume": "running", "stop": "stopped"}[action]
    stage = {"pause": "已暂停", "resume": "继续混剪中", "stop": "已停止"}[action]
    with _LOCK:
        rec = store.get_item("remix_batches", batch)
        if rec:
            rec["status"] = status
            rec["stage"] = stage
            rec["updatedAt"] = now_iso()
            rec = store.upsert_item("remix_batches", rec, prefix="remix")
        else:
            rec = None
    purged = None
    if action == "stop":
        # 停止即删除该批次产生的全部素材（worker 收尾会再清理一次，幂等）
        purged = purge_batch(batch)
    return {"ok": True, "batchId": batch, "action": action, "item": None if action == "stop" else rec, "purged": purged}


def batch_control_state(batch: str) -> dict:
    ctrl = _batch_control(batch)
    return {"paused": ctrl["pause"].is_set(), "stopped": ctrl["stop"].is_set()}


def _run_tracked_batch(batch: str, worker, args: tuple) -> None:
    try:
        worker(batch, *args)
    finally:
        with _LOCK:
            _ACTIVE_BATCHES.discard(batch)
            _BATCH_CONTROLS.pop(batch, None)
            _PURGED_BATCHES.discard(batch)


def _start_batch(batch: str, worker, *args) -> None:
    with _LOCK:
        _ACTIVE_BATCHES.add(batch)
    thread = threading.Thread(target=_run_tracked_batch, args=(batch, worker, args), daemon=True)
    try:
        thread.start()
    except Exception:
        with _LOCK:
            _ACTIVE_BATCHES.discard(batch)
        raise


def _ass_time(s: float) -> str:
    cs = int(max(0, s) * 100)
    h, cs = divmod(cs, 360000)
    m, cs = divmod(cs, 6000)
    sec, cs = divmod(cs, 100)
    return f"{h}:{m:02d}:{sec:02d}.{cs:02d}"


def _filter_path(p: Path) -> str:
    """Escape a path for use inside an ffmpeg filter argument."""
    return str(p).replace("\\", "\\\\").replace(":", "\\:").replace("'", "\\'")


def _build_ass(work: Path, subtitles: list[str], durations: list[float], title: str = "") -> Path | None:
    """生成 ASS 字幕：动态高亮字幕 + 可选顶部标题花字条。"""
    lines = [
        "[Script Info]", "ScriptType: v4.00+", "PlayResX: 1080", "PlayResY: 1920", "WrapStyle: 2",
        "", "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        "Style: Sub,&H00FFFFFF,&H000000FF,&H00000000,&H80000000,-1,0,0,0,100,100,2,0,1,3,2,2,40,40,140,1",
        "Style: Title,&H00FFE08C,&H000000FF,&H00000000,&H90000000,-1,0,0,0,100,100,1,0,1,4,3,8,40,40,60,1",
        "", "[Events]", "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    cursor = 0.0
    for text, dur in zip(subtitles or [], durations):
        text = str(text or "").strip().replace("\n", "\\N")
        if text:
            lines.append(f"Dialogue: 0,{_ass_time(cursor)},{_ass_time(cursor + dur)},Sub,,0,0,0,,{{\\fad(120,120)}}{text}")
            if title:
                lines.append(f"Dialogue: 1,{_ass_time(cursor)},{_ass_time(cursor + min(dur, 2.0))},Title,,0,0,0,,{{\\fad(200,200)}}{title}")
        cursor += dur
    if len(lines) <= 10:
        return None
    path = work / "subtitles.ass"
    path.write_text("\n".join(lines), encoding="utf-8-sig")
    return path


def _write_timeline(out: Path, idx: int, segments: list[dict], total: float, title: str = "") -> Path:
    """落盘可编辑 Timeline JSON，供『送入精剪时间轴』直接加载。"""
    data = {
        "version": 1,
        "source": "remix",
        "index": idx,
        "title": title or f"混剪 {idx:03d}",
        "duration": round(total, 3),
        "segments": segments,
    }
    path = out / ("v_%03d_timeline.json" % idx)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return path

def _media_path(value: str) -> Path:
    p = Path(value).expanduser().resolve()
    roots = [CLOUD_VAULT_DIR.resolve(), GENERATED_IMAGES_DIR.resolve(), GENERATED_VIDEOS_DIR.resolve(), OUT_DIR.resolve(), QIANCHUAN_DATA_DIR.resolve()]
    if not any(p == root or root in p.parents for root in roots) or not p.is_file():
        raise ValueError("素材路径不存在或不在媒体库中")
    return p

def list_clips(slot: str = "") -> list[dict]:
    from .storyboard_pool import list_pool
    return list_pool(slot=slot)

def import_job(job_id: str, slot_hint: str = "") -> list[dict]:
    bd = load_raw_breakdown(job_id)
    if not bd: raise ValueError("拆片 breakdown.json 不存在")
    src = bd.get("source") or {}
    video = resolve_safe_asset(job_id, str(src.get("filename") or src.get("file") or ""))
    if not video:
        # rea-video 的 source.path 指向 jobs/<id>/ 根目录，而拆解资产位于 out/。
        jobs_root = Path(str(store.get_settings().get("reaJobsDir") or "")).expanduser().resolve()
        job_root = (jobs_root / job_id).resolve()
        candidate = Path(str(src.get("path") or "")).expanduser().resolve()
        if job_root in candidate.parents and candidate.is_file(): video = candidate
    if not video: raise ValueError("拆片源视频不存在")
    shots = bd.get("shots") or []
    result = []
    for i, shot in enumerate(shots, 1):
        base = shot.get("base") or {}
        start = float(shot.get("start") or base.get("start") or 0)
        end = float(shot.get("end") or base.get("end") or start + float(shot.get("duration") or 1))
        if end <= start: continue
        slot = slot_hint if slot_hint in SLOTS else str(shot.get("remixSlot") or "")
        if slot not in SLOTS: slot = _clip_slot(str(shot.get("title") or ""), i - 1)
        if slot_hint in SLOTS: slot = slot_hint
        if slot not in SLOTS: slot = "demo"
        out = OUT_DIR / "clips" / job_id
        out.mkdir(parents=True, exist_ok=True)
        target = out / ("shot_%03d.mp4" % i)
        cmd = [FFMPEG, "-y", "-ss", str(start), "-i", str(video), "-t", str(end-start), "-an", "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p", str(target)]
        if not FFMPEG: raise RuntimeError("FFmpeg 未安装")
        run = run_process(cmd, capture_output=True, text=True, timeout=180)
        if run.returncode: raise RuntimeError(run.stderr[-1200:])
        result.append(store.upsert_item("remix_clips", {"title": str(shot.get("title") or "%s 镜头 %d" % (job_id, i)), "slot": slot, "mediaPath": str(target), "mediaKind": "video", "duration": round(end-start, 2), "sourceRef": job_id, "sourceFileName": src.get("filename") or video.name, "accountName": "本地拆片", "tags": [], "start": start, "end": end}, prefix="clip"))
    return result

def import_cloud(ids: list[str], slot: str) -> list[dict]:
    if slot and slot not in SLOTS: raise ValueError("无效槽位")
    assets = {x["id"]: x for x in store.list_items("cloud_assets")}
    assets.update({x["id"]: x for x in store.list_items("generations")})
    out = []
    for asset_id in ids:
        a = assets.get(str(asset_id))
        if not a: continue
        url = str(a.get("downloadUrl") or a.get("previewUrl") or a.get("url") or "")
        name = url.rsplit("/", 1)[-1]
        roots = [CLOUD_VAULT_DIR, GENERATED_IMAGES_DIR, GENERATED_VIDEOS_DIR]
        path = next((root / name for root in roots if (root / name).is_file()), None)
        if not path:
            qc = re.fullmatch(r"/api/cloud/qc-media/([\w-]+)/v\.mp4", url)
            if qc:
                candidate = (QIANCHUAN_DATA_DIR / "frames" / qc.group(1) / "v.mp4").resolve()
                if QIANCHUAN_DATA_DIR.resolve() in candidate.parents and candidate.is_file(): path = candidate
        if not path: continue
        kind = a.get("mediaKind") or a.get("kind") or ("image" if path.suffix.lower() in (".png",".jpg",".jpeg",".webp") else "video")
        if kind == "video":
            out.extend(import_cloud_video(str(asset_id), slot))
            continue
        target_slot = slot or _clip_slot(str(a.get("title") or name))
        out.append(store.upsert_item("remix_clips", {"title": a.get("title") or a.get("tag") or name, "slot": target_slot, "mediaPath": str(path), "mediaKind": kind, "duration": float(a.get("duration") or 4), "sourceRef": asset_id, "tags": ["素材库导入"]}, prefix="clip"))
    return out


def _scene_timestamps(path: Path) -> list[float]:
    if not FFMPEG:
        raise RuntimeError("FFmpeg 未安装")
    proc = run_process(
        [FFMPEG, "-hide_banner", "-i", str(path), "-vf", "select='gt(scene,0.28)',showinfo", "-an", "-f", "null", "-"],
        capture_output=True, text=True, timeout=240,
    )
    times = []
    for match in re.finditer(r"pts_time:([0-9.]+).*?scene:\s*([0-9.]+)", proc.stderr):
        try:
            value, score = float(match.group(1)), float(match.group(2))
            if score >= 0.28:
                times.append(value)
        except ValueError:
            continue
    return times


def _clip_slot(title: str, index: int = 0) -> str:
    text = title.lower()
    patterns = [
        ("cta", ("下单", "购买", "点击", "小黄车", "优惠", "领券", "带走", "限时", "立即", "链接")),
        ("contrast", ("对比", "之前", "现在", "效果", "背书", "认证", "实验", "测试")),
        ("pain", ("问题", "痛点", "烦恼", "困扰", "担心", "难", "油污", "异味", "浪费", "旧")),
        ("demo", ("功能", "卖点", "演示", "实测", "展示", "打开", "使用", "产品", "材料")),
        ("scene", ("厨房", "家庭", "办公", "场景", "日常", "旅行", "客厅", "外出")),
        ("hook", ("开场", "钩子", "惊讶", "反转", "居然", "竟然", "注意", "千万")),
    ]
    for slot, words in patterns:
        if any(word in text for word in words):
            return slot
    return ("hook", "pain", "demo", "scene", "contrast", "cta")[index % 6]


def _classify_slots(paths: list[Path], title: str, transcripts: list[str] | None = None, detailed: bool = False) -> dict[int, object]:
    transcripts = transcripts or []
    schema = '{"slots":[{"index":1,"slot":"hook|pain|demo|scene|contrast|cta|other","hookType":"problem|contrast|demo|result|question|offer|none","claim":"本段明确表达","visualEvidence":["可见证据"],"endingType":"收束|承接|未完成|未知","confidence":0.0}]}'
    prompt = ('分析每段的多帧画面和逐字口播，返回纯JSON '+schema+'。定义：hook=开头能独立抓注意的具体反差/问题/结果，不是“第一段”；hookType是预设开场形式：problem问题/损失、contrast前后反差、demo动作演示、result结果证据、question提问、offer明确优惠；没有证据用none。pain=用户困扰及后果；demo=产品动作或实测证据，不能仅凭产品出现判定；scene=使用情境；contrast=有明确前后/对象对照；cta=明确行动指令或购买收口；other=证据不足。只写画面/字幕/口播能支持的证据，不推断看不见的动作。endingType判断本段话语功能，不等同于ASR句子完整。低把握用other和低confidence。标题：'+title)
    parts = [{"type": "text", "text": prompt}]
    for i, path in enumerate(paths, 1):
        parts.append({"type": "text", "text": f"分镜序号 {i}；口播ASR（无则空）: {transcripts[i-1] if i <= len(transcripts) else ''}"})
        duration = _probe_duration(path) or 0.0
        for frame_no, at in enumerate(sorted(set((0.15, max(0.15, duration * 0.5), max(0.15, duration - 0.15)))), 1):
            frame = path.parent / (path.stem + f"_semantic_{frame_no}.jpg")
            proc = run_process([FFMPEG, "-y", "-ss", f"{at:.3f}", "-i", str(path), "-frames:v", "1", "-vf", "scale=512:-2", "-q:v", "8", str(frame)], capture_output=True, text=True, timeout=30)
            if proc.returncode or not frame.is_file(): continue
            parts.append({"type": "text", "text": f"分镜{i}关键帧{frame_no}"})
            parts.append({"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(frame.read_bytes()).decode("ascii")}})
    if len(parts) == 1:
        return {}
    ok, raw, _ = call_llm("你是短视频语义分析师。结合口播和多帧画面判断功能，结论必须有证据。仅返回JSON。", parts, prefer_text_model=False, timeout=90, temperature=0.1, max_tokens=min(5000, 500 + len(paths) * 180))
    if not ok:
        return {}
    try:
        marker = chr(96) * 3
        payload = str(raw).strip().removeprefix(marker + "json").removesuffix(marker).strip()
        parsed = json.loads(payload[payload.find("{"):payload.rfind("}") + 1])
        allowed = SLOTS | {"other"}
        out = {}
        for row in parsed.get("slots", []):
            idx = int(row.get("index") or 0)
            if idx < 1 or idx > len(paths) or row.get("slot") not in allowed: continue
            if detailed:
                hook_type = str(row.get("hookType") or "none")
                if hook_type not in {"problem", "contrast", "demo", "result", "question", "offer", "none"}: hook_type = "none"
                out[idx] = {"slot": row["slot"], "hookType": hook_type, "claim": str(row.get("claim") or ""), "visualEvidence": row.get("visualEvidence") if isinstance(row.get("visualEvidence"), list) else [], "endingType": str(row.get("endingType") or "未知"), "confidence": max(0.0, min(1.0, float(row.get("confidence") or 0.0)))}
            else: out[idx] = row["slot"]
        return out
    except Exception:
        return {}


_HIGHLIGHT_CACHE_DIR = DATA_DIR / "media_cache" / "highlight"

# 口播高光判定：一段口播里"能独立抓人、信息完整、可单独成片"的片段。
# 让 API 看完带时间戳的逐字稿和多帧画面后，挑出高光区间，再交给切镜逻辑裁剪。
_HIGHLIGHT_SCHEMA = ('{"highlights":[{"start":秒,"end":秒,"hookType":'
                     '"problem|contrast|demo|result|question|offer|none",'
                     '"reason":"为何是高光","claim":"本段明确表达"}]}')


def _highlight_cache_key(src: Path, total: float) -> str:
    import hashlib
    try:
        st = src.stat()
        identity = f"{src.resolve()}|{st.st_mtime_ns}|{st.st_size}|{round(float(total),2)}"
    except Exception:
        identity = f"{src}|{total}"
    return hashlib.sha256(identity.encode("utf-8")).hexdigest()[:32]


def _highlight_cache_load(key: str) -> list[dict] | None:
    try:
        data = json.loads((_HIGHLIGHT_CACHE_DIR / (key + ".json")).read_text(encoding="utf-8"))
        hs = data.get("highlights")
        if isinstance(hs, list) and hs:
            return hs
    except Exception:
        pass
    return None


def _highlight_cache_save(key: str, hs: list[dict]) -> None:
    try:
        _HIGHLIGHT_CACHE_DIR.mkdir(parents=True, exist_ok=True)
        tmp = _HIGHLIGHT_CACHE_DIR / (key + ".json.tmp")
        tmp.write_text(json.dumps({"highlights": hs}, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, _HIGHLIGHT_CACHE_DIR / (key + ".json"))
    except Exception:
        pass


def _detect_highlight_windows(src: Path, total: float, segs: list[dict]) -> list[dict] | None:
    """用 API 看带时间戳的逐字稿 + 多帧画面，识别口播高光区间供剪切。

    返回合法区间 [{start, end, hookType, reason, claim}, ...]；API 失败/无口播/
    结果不合法时返回 None，由调用方回退到原句子边界切镜。结果按素材身份缓存。
    """
    if not segs or total <= 0:
        return None
    key = _highlight_cache_key(src, total)
    cached = _highlight_cache_load(key)
    if cached is not None:
        return cached
    # 逐字稿带时间戳，喂给 API 判断哪段是高光
    ts_lines = []
    for s in segs:
        try:
            st = float(s.get("start") or 0); en = float(s.get("end") or 0)
        except (TypeError, ValueError):
            continue
        text = str(s.get("text") or "").strip()
        if text:
            ts_lines.append(f"[{st:.1f}-{en:.1f}s] {text}")
    if not ts_lines:
        return None
    # 抽多帧画面给 API 看（口播也要看是否为真人口播/产品演示/证据画面）
    parts = [{"type": "text", "text": (
        "这是口播类视频。请看完带时间戳的逐字稿和多帧画面，挑出可以独立成片、"
        "信息完整、能抓注意力的高光片段（痛点反差/动作演示/结果证据/提问/优惠均可）。"
        "每段高光必须是逐字稿里连续的一段，start/end 用真实秒数，时长 3–15 秒，"
        "不要截断句子，不要重叠，最多返回 6 段。只返回 JSON：" + _HIGHLIGHT_SCHEMA +
        "。视频总时长 %.1f 秒。" % total)}]
    for line in ts_lines:
        parts.append({"type": "text", "text": line})
    for frame_no, at in enumerate(sorted(set((0.15, total * 0.35, total * 0.65, max(0.15, total - 0.15)))), 1):
        frame = src.parent / (src.stem + f"_hl_{frame_no}.jpg")
        proc = run_process([FFMPEG, "-y", "-ss", f"{at:.3f}", "-i", str(src), "-frames:v", "1", "-vf", "scale=480:-2", "-q:v", "8", str(frame)], capture_output=True, text=True, timeout=30)
        if proc.returncode or not frame.is_file():
            continue
        parts.append({"type": "text", "text": f"画面帧{frame_no} @{at:.1f}s"})
        parts.append({"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(frame.read_bytes()).decode("ascii")}})
        try: frame.unlink()
        except Exception: pass
    ok, raw, _ = call_llm("你是短视频高光剪辑师。严格按逐字稿时间戳挑可独立成片的高光区间，证据不足不挑。仅返回JSON。",
                          parts, prefer_text_model=False, timeout=90, temperature=0.1,
                          max_tokens=min(3000, 600 + len(ts_lines) * 40))
    if not ok:
        return None
    try:
        payload = str(raw).strip()
        marker = chr(96) * 3
        payload = payload.removeprefix(marker + "json").removesuffix(marker).strip()
        data = json.loads(payload[payload.find("{"):payload.rfind("}") + 1])
        hs = data.get("highlights") or []
        valid = []
        seen = set()
        for h in hs:
            if not isinstance(h, dict):
                continue
            try:
                st = float(h.get("start") or 0); en = float(h.get("end") or 0)
            except (TypeError, ValueError):
                continue
            if st < 0 or en > total + 0.5 or en - st < 3 or en - st > 15:
                continue
            sig = (round(st, 1), round(en, 1))
            if sig in seen:
                continue
            seen.add(sig)
            ht = str(h.get("hookType") or "none")
            if ht not in {"problem", "contrast", "demo", "result", "question", "offer", "none"}:
                ht = "none"
            valid.append({"start": round(st, 2), "end": round(en, 2), "hookType": ht,
                          "reason": str(h.get("reason") or "").strip(),
                          "claim": str(h.get("claim") or "").strip()})
        if not valid:
            return None
        valid.sort(key=lambda x: x["start"])
        _highlight_cache_save(key, valid)
        return valid
    except Exception:
        return None


def import_cloud_video(asset_id: str, slot_hint: str = "") -> list[dict]:
    assets = {x["id"]: x for x in store.list_items("cloud_assets")}
    assets.update({x["id"]: x for x in store.list_items("generations")})
    asset = assets.get(str(asset_id))
    if not asset:
        raise ValueError("素材库视频不存在")
    url = str(asset.get("downloadUrl") or asset.get("previewUrl") or "")
    name = url.rsplit("/", 1)[-1]
    candidates = [CLOUD_VAULT_DIR / name, GENERATED_VIDEOS_DIR / name]
    if name:
        candidates.append(GENERATED_IMAGES_DIR / name)
    qc = re.fullmatch(r"/api/cloud/qc-media/([\w-]+)/v\.mp4", url)
    if qc:
        candidates.append(QIANCHUAN_DATA_DIR / "frames" / qc.group(1) / "v.mp4")
    source = next((p.resolve() for p in candidates if p.is_file()), None)
    if not source:
        raise ValueError("该素材没有可读的本地 MP4 文件")
    try:
        ffprobe = next((p for p in ("/Users/a11/b/bin/ffprobe", shutil.which("ffprobe")) if p and Path(p).is_file()), "")
        if not ffprobe: raise RuntimeError("FFprobe 未安装")
        probe = run_process(
            [ffprobe, "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(source)],
            capture_output=True, text=True, timeout=12, check=True,
        )
        total = float(probe.stdout.strip())
    except Exception:
        total = float(asset.get("duration") or 0)
    if total <= 0:
        raise ValueError("无法读取素材时长")
    cuts = _speech_safe_cuts(source, total)
    refined = list(cuts)
    result = []
    title = str(asset.get("title") or source.stem)
    for index, (start, end) in enumerate(zip(refined, refined[1:]), 1):
        if end - start < 0.45:
            continue
        slot = slot_hint if slot_hint in SLOTS else _clip_slot(title, index - 1)
        target_dir = OUT_DIR / "clips" / str(asset_id)
        target_dir.mkdir(parents=True, exist_ok=True)
        target = target_dir / f"scene_{index:03d}.mp4"
        proc = run_process(
            [FFMPEG, "-y", "-ss", f"{start:.3f}", "-i", str(source), "-t", f"{end-start:.3f}", "-map", "0:v:0", "-map", "0:a?", "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", str(target)],
            capture_output=True, text=True, timeout=240,
        )
        if proc.returncode:
            raise RuntimeError(proc.stderr[-1000:])
        result.append(store.upsert_item("remix_clips", {
            "title": f"{title} · 分镜 {index:02d}", "slot": slot, "mediaPath": str(target), "mediaKind": "video",
            "duration": round(end-start, 2), "sourceRef": str(asset_id), "sourceFileName": asset.get("filename") or title, "accountId": asset.get("accountId") or "", "accountName": asset.get("accountName") or ("本地上传" if asset.get("vault")=="local_uploads" else "未归属账户"), "tags": ["自动分镜", "场景切点"], "start": start, "end": end,
        }, prefix="clip"))
    if not slot_hint:
        labels = _classify_slots([Path(item["mediaPath"]) for item in result], title)
        if labels:
            result = [store.upsert_item("remix_clips", dict(item, slot=labels.get(i, item["slot"]), tags=["自动分镜", "画面AI分类"]), prefix="clip") for i, item in enumerate(result, 1)]
    return result

def _srt_time(s: float) -> str:
    ms = int(max(0, s)*1000); h, ms = divmod(ms, 3600000); m, ms = divmod(ms, 60000); sec, ms = divmod(ms,1000)
    return f"{h:02d}:{m:02d}:{sec:02d},{ms:03d}"

def _draft(batch: str, idx: int, picks: list[dict], aspect: str) -> dict:
    return {"id": str(uuid.uuid4()).upper(), "name": f"混剪 {idx:03d}", "canvas": {"width": 1080, "height": 1920} if aspect == "9:16" else {"width":1920,"height":1080}, "tracks": [{"type": "video", "segments": [{"material_id": c["id"], "source": c["mediaPath"], "duration": c["duration"]} for c in picks]}], "materials": [{"id":c["id"],"path":c["mediaPath"]} for c in picks], "batch_id": batch}


def _build_editable_draft(out: Path, idx: int, segment_paths: list[Path], durations: list[float], aspect: str, voice_paths: list[Path] = None, subtitles: list[str] = None) -> Path:
    from .jianying_draft import DraftProject
    width, height = (1080, 1920) if aspect == "9:16" else ((1920, 1080) if aspect == "16:9" else (1080, 1080))
    draft_root = out / ("draft_work_%03d" % idx)
    project = DraftProject("混剪_%03d" % idx, width=width, height=height, drafts_root=str(draft_root), overwrite=True)
    target_start = 0.0
    for path, duration in zip(segment_paths, durations):
        clip_duration = round(max(0.05, float(duration)), 3)
        project.add_clip(
            str(path), 0, "%.3fs" % clip_duration,
            target_start="%.3fs" % target_start, track_name="VideoTrack",
        )
        target_start = round(target_start + clip_duration, 3)
    voice_paths = voice_paths or []
    voice_start = 0.0
    for path, duration in zip(voice_paths, durations):
        clip_duration = round(max(0.05, float(duration)), 3)
        if path is not None and path.is_file():
            project.add_media_safe(
                str(path), start_time="%.3fs" % voice_start,
                duration="%.3fs" % clip_duration, track_name="VoiceTrack",
            )
        voice_start = round(voice_start + clip_duration, 3)
    subtitle_start = 0.0
    for text, duration in zip(subtitles or [], durations):
        clip_duration = round(max(0.05, float(duration)), 3)
        if text:
            project.add_text_simple(text, start_time="%.3fs" % subtitle_start, duration="%.3fs" % clip_duration, track_name="Subtitles")
        subtitle_start = round(subtitle_start + clip_duration, 3)
    saved = project.save()
    draft_dir = Path(str(saved.get("draft_path") or ""))
    if not draft_dir.is_dir():
        raise RuntimeError("剪映草稿保存路径未生成")
    package = out / ("v_%03d_jianying_draft.zip" % idx)
    from .draft_package import package_draft
    package_draft(draft_dir, package)
    # Keep staged originals available for the local draft as well as the ZIP.
    return package

def _audio_mode(payload: dict) -> tuple[bool, bool, bool]:
    """决定混剪音轨模式：是否静音输出、是否用原素材音频、是否用 TTS。

    默认带声音，且直接用原素材音频；显式 muteOutput 时静音，显式关闭原声且开了 TTS 时才回退配音。
    """
    mute_output = payload.get('muteOutput') is True
    use_source_audio = payload.get('useSourceAudio', True) is not False
    use_tts = bool(not use_source_audio and payload.get('useTts') and shutil.which('say'))
    return mute_output, use_source_audio, use_tts


def _render_one(out: Path, idx: int, picks: list[dict], payload: dict) -> dict:
    try:return _render_one_impl(out,idx,picks,payload)
    finally:shutil.rmtree(out/(".work_%03d"%idx),ignore_errors=True)

def _render_one_impl(out: Path, idx: int, picks: list[dict], payload: dict) -> dict:
    # A reviewed semantic sequence must not be silently re-sorted or lose shots.
    if not payload.get("semanticReviewed"):
        picks = _normalize_picks(picks) or picks
    work = out / (".work_%03d" % idx); work.mkdir()
    w,h = (1080,1920) if payload.get("aspect","9:16") == "9:16" else (1920,1080)
    voice_pool=payload.get('voiceoverPool') or []
    script=str(voice_pool[(idx-1)%len(voice_pool)]) if voice_pool else ''
    voice=[x.strip() for x in re.split(r'[。！？；\n]+',script) if x.strip()]
    # 默认直接使用原素材自带的音频与字幕；仅当显式关闭时回退到 TTS 配音。
    mute_output,use_source_audio,use_tts=_audio_mode(payload)
    if use_tts and not voice:raise ValueError('自动配音没有有效文案，请填写口播或让 AI 重新生成带配音的方案')

    # ---- 先按全局音色配置合成 TTS，测出每句真实时长 ----
    from .voice_config import load_voice_profile, synthesize_speech
    voice_profile = load_voice_profile()
    aiffs: list[Path | None] = []
    for n,text in enumerate(voice):
        if use_tts and text:
            aiff=work/("voice_%02d.aiff"%n)
            ok,err=synthesize_speech(text,aiff,voice_profile)
            if not ok: raise RuntimeError(err or "全局 TTS 配音失败")
            aiffs.append(aiff)
        else:
            aiffs.append(None)
    voice_durs=[_probe_duration(a) if a else 0.0 for a in aiffs]

    available=sum(max(.5,float(c.get('duration') or 3)) for c in picks)
    wanted=float(payload.get('targetDuration') or available)
    # 原声模式：每段用源素材的真实时长，不压缩、不拉伸，保证话能说完、气口自然。
    # 目标时长只限制最多取多少段，不再按比例压短某个切片。
    # TTS 模式：口播时长定段长，画面微变速对齐口播。
    durations=[]
    for n,c in enumerate(picks):
        if use_source_audio and not use_tts:
            real=_probe_duration(_media_path(c["mediaPath"])) if c.get("mediaKind")!="image" else 0.0
            real=real or max(.5,float(c.get('duration') or 3))
            durations.append(round(real,3))
        else:
            vd=voice_durs[n] if n < len(voice_durs) else 0.0
            base = (vd + 0.3) if vd > 0 else (wanted*max(.5,float(c.get('duration') or 3))/max(.5,available))
            durations.append(max(.8, min(30, base)))
    effective=sum(durations)
    tolerance=float(payload.get('durationTolerance') or 10)
    if not _duration_within_tolerance(effective,wanted,tolerance):
        raise ValueError('当前语义完整镜头合计 %.1f 秒，超出目标 %.1f 秒 ±%.0f 秒范围；已停止出片，请调整目标时长或素材。'%(effective,wanted,tolerance))
    duration_warning='目标 %.1fs；预计成片 %.1fs（允差 ±%.0fs）'%(wanted,effective,tolerance)

    concat=[]; voice_paths=[]; srt=[]; elapsed=0.0; timeline_segments=[]
    dedup = payload.get("dedupLevel", False)
    for n,c in enumerate(picks):
        src=_media_path(c["mediaPath"]); dur=durations[n]
        seg=work/("seg_%02d.mp4"%n); args=[FFMPEG,"-y"]
        if c.get("mediaKind")=="image": args += ["-loop","1","-t",str(dur)]
        args += ["-i",str(src)]
        scale=random.uniform(1.02,1.06) if dedup in (True,"light","standard") else 1.0
        # 原声模式不做变速、不补静帧：保留完整原声与说话节奏，气口自然衔接
        speed=1.0 if (use_source_audio and not use_tts) else (random.uniform(.95,1.12) if dedup in (True,"light","standard") else 1.0)
        bright=random.uniform(-0.02,0.02) if dedup in (True,"standard") else 0.0
        sat=random.uniform(0.98,1.02) if dedup in (True,"standard") else 1.0
        speed_filter = "" if speed==1.0 else f",setpts=(PTS-STARTPTS)/{speed:.4f}"
        # 原声模式用 atrim 精确截到素材真实时长（略小于 dur 时让画面跟随音频），不补静帧
        vf=f"scale={int(w*scale)}:{int(h*scale)}:force_original_aspect_ratio=increase,crop={w}:{h},eq=brightness={bright:.4f}:saturation={sat:.4f}{speed_filter},fps=30,setsar=1,trim=duration={dur}"
        text=str(voice[n] if n<len(voice) else "").strip()
        aiff_n=aiffs[n] if n < len(aiffs) else None
        vd_n=voice_durs[n] if n < len(voice_durs) else 0.0
        tts=bool(use_tts and text and aiff_n)
        has_source_audio=bool(__import__('backend.edit_media',fromlist=['probe']).probe(src)['hasAudio'])
        if tts:
            af=__import__("backend.edit_media",fromlist=["atempo_chain"]).atempo_chain(max(.01,vd_n)/dur)
            cmd=args+["-i",str(aiff_n),"-t",str(dur),"-vf",vf,"-af",af+f",apad,atrim=duration={dur},loudnorm=I=-14:TP=-1.5:LRA=11","-map","0:v:0","-map","1:a:0","-c:a","aac","-b:a","128k","-c:v","libx264","-preset","veryfast","-pix_fmt","yuv420p","-r","30",str(seg)]
        elif has_source_audio:
            if speed==1.0:
                # 原声：完整保留说话节奏，不变速、不补静音
                af=f"atrim=duration={dur},loudnorm=I=-14:TP=-1.5:LRA=11"
            else:
                af=f"atempo={speed:.6f},apad,atrim=duration={dur},loudnorm=I=-14:TP=-1.5:LRA=11"
            cmd=args+["-t",str(dur),"-vf",vf,"-af",af,"-map","0:v:0","-map","0:a:0","-c:a","aac","-b:a","128k","-c:v","libx264","-preset","veryfast","-pix_fmt","yuv420p","-r","30",str(seg)]
        else:
            cmd=args+["-f","lavfi","-t",str(dur),"-i","anullsrc=r=44100:cl=stereo","-t",str(dur),"-vf",vf,"-map","0:v:0","-map","1:a:0","-c:a","aac","-b:a","128k","-c:v","libx264","-preset","veryfast","-pix_fmt","yuv420p","-r","30",str(seg)]
        r=run_process(cmd,capture_output=True,text=True,timeout=240)
        if r.returncode: raise RuntimeError(r.stderr[-1200:])
        voice_path=None
        if tts or (use_source_audio and has_source_audio):
            # 原声模式：从已按画面变速/响度处理的 seg 中抽出音轨，供最终成片与剪映草稿使用
            voice_path=work/("draft_voice_%02d.wav"%n)
            extracted=run_process([FFMPEG,"-y","-i",str(seg),"-map","0:a:0","-vn","-c:a","pcm_s16le",str(voice_path)],capture_output=True,text=True,timeout=120)
            if extracted.returncode: raise RuntimeError(extracted.stderr[-800:] or "音轨提取失败")
        voice_paths.append(voice_path)
        concat.append(seg)
        if text: srt.extend([str(len(srt)//4+1),f"{_srt_time(elapsed)} --> {_srt_time(elapsed+dur)}",text,""])
        reason=(f"{SLOT_LABELS.get(c.get('slot') or 'demo','镜头')}槽位 · 口播定长 {vd_n:.2f}s → 画面 {speed:.2f}x 对齐"
                if vd_n > 0 else f"{SLOT_LABELS.get(c.get('slot') or 'demo','镜头')}槽位 · 智能混剪 {dur:.2f}s · 变速 {speed:.2f}x")
        timeline_segments.append({
            "slot":c.get("slot") or "demo", "clipId":c.get("id") or "", "mediaPath":str(src),
            "inSec":0.0, "outSec":round(dur,3), "duration":round(dur,3),
            "motion":f"微变速 {speed:.2f}x", "voiceover":text, "subtitle":text,
            "reason":reason,
            "timelineStart":round(elapsed,3),
        })
        elapsed += dur

    # ---- 合并：统一硬切，不做任何转场 ----
    # xfade 在切点会经历半透明叠加，导致画面闪白/卡顿；这里只用 concat 硬切，
    # 并用 setpts=N/FRAME_RATE/TB 重建连续时间戳，避免段间时间戳跳变造成的闪帧。
    mp4=out/("v_%03d.mp4"%idx)
    listing=work/"concat.txt"; listing.write_text("".join("file '%s'\n"%str(p).replace("'","'\\'") for p in concat),encoding="utf-8")
    vr=run_process([FFMPEG,"-y","-f","concat","-safe","0","-i",str(listing),
                    "-vf","fps=30,setpts=N/FRAME_RATE/TB,format=yuv420p",
                    "-c:v","libx264","-preset","veryfast","-pix_fmt","yuv420p","-r","30","-an",str(work/"video_only.mp4")],capture_output=True,text=True,timeout=600)
    if vr.returncode: raise RuntimeError(vr.stderr[-1200:])
    merged=work/"video_only.mp4"

    # ---- ASS 动态高亮字幕 + 顶部标题花字条烧录 ----
    # 原声模式下素材自带字幕，不再二次烧录，避免字幕重叠
    burned=merged
    ass=None if use_source_audio else _build_ass(work, voice, durations, str(payload.get('titleText') or ''))
    if ass:
        try:
            br=run_process([FFMPEG,"-y","-i",str(merged),"-vf",f"ass={_filter_path(ass)}","-c:v","libx264","-preset","veryfast","-pix_fmt","yuv420p","-an",str(work/"burned.mp4")],capture_output=True,text=True,timeout=600)
            if br.returncode==0 and (work/"burned.mp4").is_file(): burned=work/"burned.mp4"
        except Exception:
            burned=merged

    # ---- 音频：口播/原声/音效 + BGM Ducking + -14 LUFS ----
    # 原声模式：相邻段之间做 60ms 交叉淡化，消除切点音量突变，让气口连贯；
    # 画面仍是硬切，不受影响。TTS 模式保持原顺序叠加。
    voice_srcs=[(p,durations[n]) for n,p in enumerate(voice_paths) if p and n < len(durations)]
    amix=work/"voice_mix.wav"
    if voice_srcs:
        AUDIO_XFADE=0.03
        acmd=[FFMPEG,"-y"]
        for p,_ in voice_srcs: acmd += ["-i",str(p)]
        filters=[]; labels=[]; cursor=0.0
        total=len(voice_srcs)
        for i,(p,dur) in enumerate(voice_srcs):
            delay=int(round(cursor*1000))
            if use_source_audio and total>1:
                # 首尾各做 30ms 极短淡入淡出避免爆音，不提前重叠人声
                fi=min(AUDIO_XFADE,dur/4)
                fo=min(AUDIO_XFADE,dur/4)
                filters.append("[%d:a]afade=t=in:st=0:d=%.3f,afade=t=out:st=%.3f:d=%.3f,adelay=%d|%d,apad,atrim=duration=%.3f[v%d]"%(i,fi,max(0,dur-fo),fo,delay,delay,elapsed,i))
            else:
                filters.append("[%d:a]adelay=%d|%d,apad,atrim=duration=%.3f[v%d]"%(i,delay,delay,elapsed,i))
            labels.append("[v%d]"%i)
            cursor+=dur
        filters.append("%samix=inputs=%d:duration=longest:normalize=0[vm]"%("".join(labels),len(labels)))
        acmd += ["-filter_complex",";".join(filters),"-map","[vm]","-ar","48000","-ac","2",str(amix)]
        ar=run_process(acmd,capture_output=True,text=True,timeout=300)
        if ar.returncode: amix=None
    else:
        amix=None

    final_audio=work/"audio.m4a"
    bgm_id=str(payload.get('bgmId') or '')
    bgm_item=None
    if bgm_id:
        for col in ('cloud_assets','generations','post_sources'):
            bgm_item=next((x for x in store.list_items(col) if str(x.get('id'))==bgm_id),None)
            if bgm_item: break
    if amix and amix.is_file():
        acmd=[FFMPEG,"-y","-i",str(amix)]
        bgm_path=None
        if bgm_item:
            try:
                bgm_path=_media_path(str(bgm_item.get('mediaPath') or bgm_item.get('localPath') or ''))
            except Exception:
                bgm_path=None
        if bgm_path:
            acmd += ["-stream_loop","-1","-i",str(bgm_path)]
            expr=("[0:a]asplit=2[vm][vmk];[1:a]volume=0.22,asplit=2[bm][bk];"
                  "[bk][vmk]sidechaincompress=threshold=0.03:ratio=8:attack=20:release=300[bd];"
                  "[vm][bd]amix=inputs=2:duration=first:normalize=0,loudnorm=I=-14:TP=-1.5:LRA=11[aout]")
            acmd += ["-filter_complex",expr,"-map","[aout]"]
        else:
            acmd += ["-af","loudnorm=I=-14:TP=-1.5:LRA=11","-map","0:a"]
        acmd += ["-c:a","aac","-b:a","192k","-t","%.3f"%elapsed,str(final_audio)]
        ar=run_process(acmd,capture_output=True,text=True,timeout=300)
        if ar.returncode: raise RuntimeError(ar.stderr[-900:])
        audio_in=final_audio
    else:
        silence=work/"silence.m4a"
        run_process([FFMPEG,"-y","-f","lavfi","-t","%.3f"%elapsed,"-i","anullsrc=r=48000:cl=stereo","-c:a","aac",str(silence)],capture_output=True,text=True,timeout=120)
        audio_in=silence

    if mute_output:
        # 静音输出：只封装视频流，不带任何音轨
        r=run_process([FFMPEG,"-y","-i",str(burned),"-map","0:v:0","-c:v","copy","-an","-movflags","+faststart",str(mp4)],capture_output=True,text=True,timeout=600)
    else:
        r=run_process([FFMPEG,"-y","-i",str(burned),"-i",str(audio_in),"-map","0:v:0","-map","1:a:0","-c:v","copy","-c:a","aac","-b:a","192k","-shortest","-movflags","+faststart",str(mp4)],capture_output=True,text=True,timeout=600)
    if r.returncode: raise RuntimeError(r.stderr[-1200:])

    srt_path=out/("v_%03d_subtitles.srt"%idx); srt_path.write_text("\n".join(srt),encoding="utf-8")
    timeline_path=_write_timeline(out, idx, timeline_segments, elapsed, str(payload.get('name') or ''))

    draft_video=concat
    draft_voice_paths=[]
    if mute_output:
        # 静音输出：草稿视频段全部去音轨，不放入任何音频轨
        draft_voice_paths=[None]*len(concat)
        draft_video=[]
        for n,segment in enumerate(concat):
            silent=work/("draft_video_%02d.mp4"%n)
            stripped=run_process([FFMPEG,"-y","-i",str(segment),"-map","0:v:0","-c:v","copy","-an",str(silent)],capture_output=True,text=True,timeout=120)
            if stripped.returncode: raise RuntimeError(stripped.stderr[-800:] or "剪映草稿静音视频轨生成失败")
            draft_video.append(silent)
    elif any(path is not None for path in voice_paths):
        draft_voice_paths=voice_paths
        draft_video=[]
        for n,segment in enumerate(concat):
            if voice_paths[n] is None:
                draft_video.append(segment); continue
            silent=work/("draft_video_%02d.mp4"%n)
            stripped=run_process([FFMPEG,"-y","-i",str(segment),"-map","0:v:0","-c:v","copy","-an",str(silent)],capture_output=True,text=True,timeout=120)
            if stripped.returncode: raise RuntimeError(stripped.stderr[-800:] or "剪映草稿静音视频轨生成失败")
            draft_video.append(silent)
    draft=_build_editable_draft(out,idx,draft_video,durations,payload.get("aspect","9:16"),draft_voice_paths,voice)
    shutil.rmtree(work,ignore_errors=True)
    return {"index":idx,"mp4":mp4.name,"srt":srt_path.name,"draft":draft.name,"timeline":timeline_path.name,"duration":round(elapsed,2),"warning":duration_warning}

def _run_batch(batch: str, payload: dict, combinations: list[list[dict]]) -> None:
    out=OUT_DIR/batch; out.mkdir(parents=True,exist_ok=True); state={"id":batch,"name":payload.get("name") or "筷子混剪","status":"running","done":0,"total":len(combinations),"progress":0,"items":[],"createdAt":now_iso()}
    _upsert_state(batch, state)
    stopped=False
    for i,picks in enumerate(combinations,1):
        try:
            _gate(batch)
        except _BatchStopped:
            stopped=True
            break
        try:
            from .compliance_audit import audit as audit_compliance
            voice_pool=payload.get("voiceoverPool") or []
            voice=str(voice_pool[(i-1)%len(voice_pool)]) if voice_pool else ""
            review=audit_compliance({"targetType":"video","category":payload.get("category") or "","productId":payload.get("productId") or "","text":voice,"shots":[{"index":j+1,"text":str(c.get("title") or "")+" "+" ".join(str(t) for t in c.get("tags") or [])} for j,c in enumerate(picks)]})
            if review["counts"]["high"]:
                state.setdefault("errors",[]).append({"index":i,"error":"出片预筛命中高风险内容","compliance":review})
            else:
                _set_progress(state, ((i-1) / max(1, len(combinations))) * 100, f"正在合成成片 {i}/{len(combinations)}…")
                state["items"].append(_render_one(out,i,picks,payload)); state["done"]+=1
                state["progress"] = round((i / max(1, len(combinations))) * 100, 1)
        except Exception as exc: state.setdefault("errors",[]).append({"index":i,"error":str(exc)})
        state["updatedAt"]=now_iso()
        _upsert_state(batch, state)
    state["status"]="stopped" if stopped else ("done" if state["done"]==state["total"] else "partial")
    state["progress"] = 100 if state["status"]=="done" else round((state["done"] / max(1, len(combinations))) * 100, 1)
    if stopped: state["stage"]="已停止"
    _upsert_state(batch, state)
    if state["status"] in ("stopped","failed"):
        purge_batch(batch)

def _dedupe_picks(picks: list[dict], pools: list[list[dict]]) -> list[dict]:
    """一条成片内禁止重复使用同一分镜：重复时从任意槽位池借一个未用过的 clip 替换。"""
    picks = list(picks)
    all_clips = [c for pool in pools for c in pool]
    by_id = {str(c.get("id")): c for c in all_clips if c.get("id")}
    seen = set()
    for si, clip in enumerate(picks):
        cid = str((clip or {}).get("id") or "")
        if cid and cid in seen:
            # 先尝试当前槽位，再回退到全局池，找任意未使用的 clip
            ordered_candidates = list(pools[si]) if si < len(pools) else []
            ordered_candidates += all_clips
            alt = next((c for c in ordered_candidates if str(c.get("id")) not in seen), None)
            if alt is not None:
                picks[si] = alt
                cid = str(alt.get("id") or "")
        if cid:
            seen.add(cid)
    return picks


def _prefer_same_source_picks(picks: list[dict], pools: list[list[dict]]) -> list[dict]:
    """Keep voice timbre naturally consistent by preferring clips from the same source video as the first clip."""
    if not picks or not pools:
        return picks
    primary_src = str(picks[0].get("sourceFileName") or "")
    if not primary_src:
        return picks
    used_ids = {str(c.get("id") or "") for c in picks}
    result = list(picks)
    for idx in range(1, len(result)):
        if str(result[idx].get("sourceFileName") or "") == primary_src:
            continue
        if idx >= len(pools):
            continue
        same = next(
            (c for c in pools[idx] if str(c.get("sourceFileName") or "") == primary_src and str(c.get("id") or "") not in used_ids),
            None,
        )
        if same is not None:
            used_ids.discard(str(result[idx].get("id") or ""))
            result[idx] = same
            used_ids.add(str(same.get("id") or ""))
    return result


def generate(payload: dict) -> dict:
    if not FFMPEG: raise RuntimeError("FFmpeg 未安装")
    order=[s for s in payload.get("slotsOrder") or list(SLOT_ORDER) if s in SLOTS]
    mapping=payload.get("slotClipIds") or {}; pools=[]
    for slot in order:
        ids=mapping.get(slot) or []
        if ids: pools.append([c for c in list_clips(slot) if c["id"] in ids])
    if not pools or any(not p for p in pools): raise ValueError("每个启用槽位至少选择一个片段")
    import math
    count=max(1,min(100,int(payload.get("count") or 5)))
    capacity=math.prod(len(p) for p in pools)
    if capacity<count:raise ValueError(f"不重复的镜头组合只有 {capacity} 条，请增加候选片段或减少产出条数")
    unique=[]
    used_hooks=set()
    hook_pos=order.index('hook') if 'hook' in order else -1
    for value in random.sample(range(capacity),count):
        picks=[]
        for pool in reversed(pools):value,index=divmod(value,len(pool));picks.append(pool[index])
        picks=list(reversed(picks))
        picks=_dedupe_picks(picks, pools)
        picks=_prefer_same_source_picks(picks, pools)
        # 矩阵防重：批量 N 条优先分配不重复的前 3s 钩子首镜
        if hook_pos>=0:
            hook_id=str(picks[hook_pos].get('id') or '')
            if hook_id in used_hooks:
                alt=next((c for c in pools[hook_pos] if str(c.get('id')) not in used_hooks and str(c.get('id')) not in {str(x.get('id')) for j,x in enumerate(picks) if j!=hook_pos}),None)
                if alt is not None: picks[hook_pos]=alt
                hook_id=str(picks[hook_pos].get('id') or '')
            if hook_id: used_hooks.add(hook_id)
        unique.append(picks)
    batch=make_id("remix"); _start_batch(batch, _run_batch, payload, unique[:count])
    return {"ok":True,"batchId":batch,"total":count}

def _directory_clips(
    directory: Path,
    batch: str,
    instruction: str,
    max_clips: int | None = None,
    max_per_video: int | None = None,
    on_progress=None,
    source_priority: dict[str, int] | None = None,
    use_highlight: bool = False,
) -> list[dict]:
    if not FFMPEG: raise RuntimeError("FFmpeg 未安装")
    root=directory.expanduser().resolve()
    if not root.is_dir(): raise ValueError("素材目录不存在或不是文件夹")
    files=sorted(p for p in root.rglob("*") if p.is_file() and p.suffix.lower() in (".mp4",".mov",".mkv",".m4v"))
    if not files: raise ValueError("目录内没有支持的视频")
    clips=[]; scene_root=OUT_DIR/"auto_clips"/batch
    priority = source_priority or {}
    files.sort(key=lambda p: (priority.get(p.stem, 1000000), p.name))
    selected=files[:300]
    for f_idx,src in enumerate(selected):
        if on_progress:
            on_progress(f_idx, len(selected), "正在切镜分析画面 %d/%d…"%(f_idx+1,len(selected)))
        if max_clips and len(clips) >= max_clips:
            break
        total=_probe_duration(src)
        if total <= .5: continue
        # 口播切片：先让 API 看带时间戳逐字稿 + 多帧画面，挑出高光区间再剪切；
        # 非口播 / API 失败 / 无合法高光时回退到句子边界切镜。
        highlight_info: dict[str, dict] = {}
        segments: list[tuple[float, float]] = []
        if use_highlight:
            from . import local_asr as _asr
            try:
                hl_segs = _asr.transcribe_segments(src)
            except Exception:
                hl_segs = []
            highlights = _detect_highlight_windows(src, total, hl_segs) if hl_segs else None
            if highlights:
                segments = [(float(h["start"]), float(h["end"])) for h in highlights]
                highlight_info = {(round(float(h["start"]), 2), round(float(h["end"]), 2)): h for h in highlights}
        if not segments:
            # Prefer verified sentence boundaries (punctuation + acoustic valley) or
            # real silence gaps; never force a scene/6s/12s boundary mid-sentence.
            cuts = _speech_safe_cuts(src, total)
            bounds = list(cuts)
            segments=[(start,end) for start,end in zip(bounds,bounds[1:]) if end-start >= .6]
        if max_per_video and len(segments) > max_per_video:
            # 均匀采样开头、中段、结尾，避免只切到前几秒
            if max_per_video == 1:
                segments = [segments[0]]
            else:
                idxs = sorted({round(i * (len(segments) - 1) / (max_per_video - 1)) for i in range(max_per_video)})
                segments = [segments[i] for i in idxs]
        video_added = 0
        for start,end in segments:
            if max_clips and len(clips) >= max_clips:
                break
            if max_per_video and video_added >= max_per_video:
                break
            target_dir=scene_root/src.stem; target_dir.mkdir(parents=True,exist_ok=True)
            target=target_dir/("%s_%03d.mp4"%(src.stem,len(clips)+1))
            # 批次已被停止/清理：不再写入新素材，立即终止切镜
            with _LOCK:
                if batch in _PURGED_BATCHES:
                    target.unlink(missing_ok=True)
                    return []
            proc=run_process([FFMPEG,"-y","-ss","%.3f"%start,"-i",str(src),"-t","%.3f"%(end-start),"-map","0:v:0","-map","0:a?","-c:v","libx264","-preset","veryfast","-pix_fmt","yuv420p","-c:a","aac","-b:a","128k","-movflags","+faststart",str(target)],capture_output=True,text=True,timeout=240)
            if proc.returncode: continue
            with _LOCK:
                if batch in _PURGED_BATCHES:
                    target.unlink(missing_ok=True)
                    return []
            # 临时候选不写入用户精选的混剪素材库。
            clip={"id":make_id("candidate"),"title":src.stem+" · 镜头 %03d"%len(clips),"slot":"demo","mediaPath":str(target),"mediaKind":"video","duration":round(end-start,2),"sourceRef":"auto:"+batch,"sourceFileName":src.name,"accountName":"千川账户素材" if batch else "本地上传","tags":["自动切片","临时候选"],"start":start,"end":end}
            # 高光切出来的片段带上 API 识别的理由/钩子类型/明确表达，供后续语义编排使用。
            hl = highlight_info.get((round(float(start), 2), round(float(end), 2)))
            if hl:
                clip["highlightReason"] = hl.get("reason") or ""
                clip["hookType"] = hl.get("hookType") or "none"
                clip["claim"] = hl.get("claim") or ""
                clip["tags"] = ["口播高光", "API识别"] + clip["tags"]
            clips.append(clip)
            video_added += 1
    if not clips: raise ValueError("视频均未能切出有效片段")
    # 给切片逐镜抽帧并分类，再让文本模型按用户剪辑思路确定叙事顺序。
    with _LOCK:
        if batch in _PURGED_BATCHES:
            return []
    # ASR each already-cut segment so ordering uses speech semantics, not filenames or role labels alone.
    from . import local_asr
    for c in clips:
        segs = local_asr.transcribe_segments(Path(c["mediaPath"]))
        c["transcript"] = "".join(str(s.get("text") or "").strip() for s in segs).strip()
    labels=_classify_slots([Path(c["mediaPath"]) for c in clips],instruction,[c.get("transcript","") for c in clips],detailed=True)
    for i,c in enumerate(clips,1):
        label=labels.get(i,{"slot":"other","claim":"","visualEvidence":[],"endingType":"未知","confidence":0.0})
        c.update(label if isinstance(label,dict) else {"slot":str(label)})
        c["slot"] = c.get("slot") if c.get("confidence",0) >= 0.55 else "other"
        c["tags"]=["自动切片","多帧+ASR语义分析" if i in labels else "分类待确认"]
    summary=[{"index":i+1,"title":c["title"],"duration":c["duration"],"role":c["slot"],"transcript":c.get("transcript",""),"claim":c.get("claim",""),"visualEvidence":c.get("visualEvidence",[]),"endingType":c.get("endingType","未知"),"confidence":c.get("confidence",0)} for i,c in enumerate(clips)]
    prompt="按语义因果而非槽位顺序编排，优先满足：hook→pain/需求→解决方案→可见或口播证据→场景/对比→明确CTA；不是每条都必须包含全部槽位。输出纯JSON {\"order\":[1,...],\"transitions\":[{\"from\":1,\"to\":2,\"relation\":\"因果/回答/举证/对比/同一主题延续\",\"evidence\":\"引用两段具体内容说明为何接得上\"}],\"endingReason\":\"说明最后一段如何收口；若无CTA需说明为何自然结束\"}。相邻镜头必须有明确语义桥梁；不要为了槽位强行排序。拒绝语义无关拼接。思路："+instruction[:1500]+"\n片段："+json.dumps(summary,ensure_ascii=False)
    ok,raw,_=call_llm("你是懂短视频转化叙事的剪辑导演。钩子是注意力机制而非第一段标签；pain要由解决方案回应；卖点必须有素材证据；结尾要形成行为收口或明确自然结束。不得编造。只返回JSON。",[{"type":"text","text":prompt}],prefer_text_model=True,timeout=90,temperature=.2,max_tokens=2400)
    order=[]; transition_rows=[]; ending_reason=""
    if ok:
        try:
            raw=str(raw); data=json.loads(raw[raw.find("{"):raw.rfind("}")+1]); raw_order=data.get("order",[])
            order=[int(x)-1 for x in raw_order]
            if not order or len(order)!=len(set(order)) or any(x<0 or x>=len(clips) for x in order): order=[]
            transition_rows=data.get("transitions") if isinstance(data.get("transitions"),list) else []
            ending_reason=str(data.get("endingReason") or "").strip()
            if len(order)>1 and (len(transition_rows)!=len(order)-1 or any(not isinstance(x,dict) or not str(x.get("evidence") or "").strip() for x in transition_rows) or not ending_reason): order=[]
        except Exception: order=[]
    if not order:
        # This is only the candidate-pool pre-order. The final per-video plan is
        # independently built and audited later; do not discard all usable clips
        # because this first LLM ordering response was malformed/unavailable.
        order=list(range(len(clips)))
        transition_rows=[]
        ending_reason="候选池按来源顺序保留；最终成片须通过独立语义编排与结尾质检"
    ordered=[clips[i] for i in order]
    for i,c in enumerate(ordered):
        c["transitionEvidence"] = transition_rows[i-1] if i and i-1 < len(transition_rows) else {"relation":"候选池","evidence":"待最终成片方案独立审查" if not transition_rows else ""}
    ordered[-1]["endingReason"] = ending_reason
    # Persist evidence-backed editorial roles. Missing/low-confidence decisions remain explicit, never silently relabeled demo.
    for c in ordered:
        label=labels.get(clips.index(c)+1,{"slot":"other","claim":"","visualEvidence":[],"endingType":"未知","confidence":0.0})
        c.update(label)
        if float(c.get("confidence") or 0) < .55: c["slot"] = "other"
        c["tags"]=["自动切片","多帧+ASR语义分析" if clips.index(c)+1 in labels else "分类待确认"]
    return ordered

def _probe_duration(path: Path) -> float:
    ffprobe=next((p for p in ("/Users/a11/b/bin/ffprobe",shutil.which("ffprobe")) if p and Path(p).is_file()),"")
    if not ffprobe: return 0.0
    try:
        run=run_process([ffprobe,"-v","error","-show_entries","format=duration","-of","default=noprint_wrappers=1:nokey=1",str(path)],capture_output=True,text=True,timeout=15)
        return float(run.stdout.strip()) if run.returncode==0 else 0.0
    except Exception: return 0.0


def _duration_within_tolerance(actual: float, target: float, tolerance: float = 10.0) -> bool:
    return abs(float(actual)-float(target)) <= float(tolerance)


def _review_semantic_plan(picks: list[dict], instruction: str) -> dict:
    """Independent sequence review; missing evidence fails closed before rendering."""
    if not picks or any(not str(c.get("transcript") or "").strip() and not c.get("visualEvidence") for c in picks):
        return {"pass":False,"reason":"台词与画面证据不足"}
    evidence=[{k:c.get(k) for k in ("id","transcript","slot","claim","visualEvidence","endingType")} for c in picks]
    prompt=('独立评估叙事连贯性，勿把事实核验和故事衔接混为一项。返回JSON {"pass":false,"reason":"总评","opening":{"pass":false,"evidence":"是否无需前文可理解并抓注意"},"joins":[{"from":"ID","to":"ID","pass":false,"evidence":"引用前后口播/画面说明语义、主语、产品指向和因果是否可理解"}],"ending":{"pass":false,"evidence":"末段是否完整结束观点或明确CTA，无悬空承接"},"claimCautions":["若效果/参数口播没有素材或产品brief支撑，单独列出；不得因此判定叙事衔接失败"]}。只有存在悬空指代/句子、前后矛盾、主题断裂或结尾未完成时，才将对应衔接判失败。痛点→方案→效果展示→CTA本身是合理因果；外观画面不能证明味道等体验，可列claimCautions，但不能因此否定画面和口播主题连贯。不能补写未出现的台词。要求：'+instruction+'\n顺序：'+json.dumps(evidence,ensure_ascii=False))
    ok,raw,_=call_llm("你是严格的中文口播叙事质检员，只依据台词和可见证据，未知即不通过。",[{"type":"text","text":prompt}],prefer_text_model=True,timeout=90,temperature=.1,max_tokens=2600)
    try:
        raw=str(raw); data=json.loads(raw[raw.find("{"):raw.rfind("}")+1]) if ok else {}
        joins=data.get("joins",[])
        valid=(data.get("pass") is True and data.get("opening",{}).get("pass") is True and data.get("ending",{}).get("pass") is True and str(data.get("ending",{}).get("evidence") or "").strip() and len(joins)==len(picks)-1)
        for i,row in enumerate(joins):
            valid=valid and isinstance(row,dict) and row.get("pass") is True and row.get("from")==picks[i]["id"] and row.get("to")==picks[i+1]["id"] and bool(str(row.get("evidence") or "").strip())
        data["pass"]=bool(valid)
        return data
    except (ValueError,TypeError,AttributeError,IndexError):
        return {"pass":False,"reason":"叙事质检响应无效"}

def _qianchuan_video_asset_ids(account_id: str, assets: list[dict] | None = None) -> list[str]:
    account_id = str(account_id or "").strip()
    if not account_id:
        raise ValueError("请先选择千川素材账户")
    if assets is None:
        from .cloud_vault import list_cloud_assets
        assets = list_cloud_assets(vault="qianchuan", account_id=account_id)
    result = []
    for item in assets:
        if str(item.get("accountId") or account_id) != account_id:
            continue
        if str(item.get("vault") or "qianchuan") != "qianchuan":
            continue
        kind = str(item.get("mediaKind") or item.get("kind") or "").lower()
        if kind in {"image", "photo", "picture", "图片"}:
            continue
        asset_id = str(item.get("id") or "").strip()
        if asset_id and asset_id not in result:
            result.append(asset_id)
    if not result:
        raise ValueError("该千川账户没有可用的视频素材，请先同步该账户素材")
    return result


def generate_directory(payload: dict) -> dict:
    payload = dict(payload or {})
    try:
        target_duration=float(payload.get("targetDuration") or 25)
    except (TypeError,ValueError):
        raise ValueError("成片目标时长必须是 5–180 秒的数字")
    if not 5 <= target_duration <= 180:
        raise ValueError("成片目标时长必须在 5–180 秒之间")
    payload["targetDuration"]=target_duration
    account_id = str(payload.get("qianchuanAccountId") or "").strip()
    if account_id:
        raw_count = payload.get("count", 1)
        try:
            requested_count = int(1 if raw_count in (None, "") else raw_count)
        except (TypeError, ValueError):
            raise ValueError("视频条数请填写 1 到 20 之间的整数")
        if str(raw_count).strip() != str(requested_count) and raw_count not in (None, ""):
            raise ValueError("视频条数请填写 1 到 20 之间的整数")
        if requested_count < 1 or requested_count > 20:
            raise ValueError("视频条数请填写 1 到 20 之间的整数")
        # 开头类型数量：用户指定要几种不同开场形式（1–6），默认 3。
        raw_htc = payload.get("hookTypeCount", 3)
        try:
            hook_type_count = int(1 if raw_htc in (None, "") else raw_htc)
        except (TypeError, ValueError):
            raise ValueError("开头类型数量请填写 1 到 6 之间的整数")
        if hook_type_count < 1 or hook_type_count > 6:
            raise ValueError("开头类型数量请填写 1 到 6 之间的整数")
        payload["hookTypeCount"] = hook_type_count
        # 视频间重合度上限（素材不重复率），默认 0.8，限定 0–1。
        raw_ov = payload.get("maxOverlap", 0.8)
        try:
            max_overlap = float(raw_ov)
        except (TypeError, ValueError):
            raise ValueError("重合度上限必须是 0 到 1 之间的数字")
        if not 0 <= max_overlap <= 1:
            raise ValueError("重合度上限必须是 0 到 1 之间的数字")
        payload["maxOverlap"] = max_overlap
        # 剪辑思路：用户填了就用用户的；否则从爆款模板统计 + 自优化档案自动生成（AI 自我进化）。
        custom_instruction = str(payload.get("instruction") or "").strip()
        payload["assetIds"] = _qianchuan_video_asset_ids(account_id)
        payload["sourceAccountId"] = account_id
        if custom_instruction:
            payload["instruction"] = custom_instruction
            payload["instructionSource"] = "manual"
            payload["instructionEvidence"] = {}
        else:
            auto_instruction, evidence = _auto_instruction(account_id, target_duration)
            payload["instruction"] = auto_instruction
            payload["instructionSource"] = "auto"
            payload["instructionEvidence"] = evidence
        # 开头条数界限：开头类型数不能超过视频条数（1 条视频不可能有 3 种开头）。
        # 超限则收敛到条数并记录 warning，保证每条各用一种开头、不多不少。
        effective_hook_types = min(hook_type_count, requested_count)
        boundary_warning = ""
        if hook_type_count > requested_count:
            boundary_warning = ("开头类型数 %d 超过视频条数 %d，已收敛为 %d（每条至多一种开头）。"
                                % (hook_type_count, requested_count, effective_hook_types))
        payload["hookTypeCount"] = effective_hook_types
        payload["boundaryWarning"] = boundary_warning
        payload["count"] = requested_count
        payload["storageTarget"] = "local"
        payload["accountId"] = ""
    directory=str(payload.get("directory") or "").strip(); instruction=str(payload.get("instruction") or "").strip()
    if (not directory and not payload.get("assetIds")) or not instruction: raise ValueError("请选择素材目录或云库素材，并填写剪辑思路")
    count=max(1,min(20,int(payload.get("count") or 5))); batch=make_id("remix")
    _start_batch(batch, _run_directory_batch, payload)
    return {"ok":True,"batchId":batch,"total":count}

def _extract_title_bucket(title: str) -> str:
    text = str(title or "").strip()
    m = re.match(r"【([^】]+)】", text)
    return m.group(1) if m else text[:6]


def get_learning_profile() -> dict:
    """获取持久化的混剪自优化档案。"""
    rec = store.get_item("remix_learning", "profile")
    base = {
        "id": "profile",
        "batchesCompleted": 0,
        "outputsGenerated": 0,
        "keptCount": 0,
        "deletedCount": 0,
        "sourceScores": {},
        "bucketScores": {},
        "slotScores": {},
        "durationErrorAvg": 0.0,
        "recentLessons": [],
        "updatedAt": now_iso(),
    }
    if not rec:
        return base
    for k, v in base.items():
        if k not in rec or rec[k] is None:
            rec[k] = v
    return rec


def _save_learning_profile(profile: dict) -> dict:
    profile["id"] = "profile"
    profile["updatedAt"] = now_iso()
    profile["recentLessons"] = list(profile.get("recentLessons") or [])[-10:]
    return store.upsert_item("remix_learning", profile, prefix="learn")


def _record_learning_event(
    event: str,
    batch_rec: dict | None = None,
    item: dict | None = None,
    target_duration: float = 0.0,
    actual_duration: float = 0.0,
) -> dict:
    with _LOCK:
        profile = get_learning_profile()
        sources = dict(profile.get("sourceScores") or {})
        buckets = dict(profile.get("bucketScores") or {})
        slots = dict(profile.get("slotScores") or {})
        lessons = list(profile.get("recentLessons") or [])
        meta = list((item or {}).get("clipMeta") or [])

        if event == "completed":
            profile["outputsGenerated"] = int(profile.get("outputsGenerated") or 0) + 1
            if target_duration > 0 and actual_duration > 0:
                err = max(-5.0, min(5.0, float(target_duration) - float(actual_duration)))
                prev = float(profile.get("durationErrorAvg") or 0.0)
                profile["durationErrorAvg"] = round(prev * 0.65 + err * 0.35, 3)
                lessons.append(f"完成出片：实测 {actual_duration:.1f}s / 目标 {target_duration:.1f}s，下次自动补偿 {profile['durationErrorAvg']:+.2f}s")
        elif event == "batch_completed":
            profile["batchesCompleted"] = int(profile.get("batchesCompleted") or 0) + 1
            used_buckets = sorted({str(m.get("bucket") or "") for it in ((batch_rec or {}).get("items") or []) for m in (it.get("clipMeta") or []) if m.get("bucket")})
            if used_buckets:
                lessons.append(f"批次复盘：本次覆盖 {' / '.join(used_buckets[:3])}，已更新素材与时长参数")
        elif event == "kept":
            profile["keptCount"] = int(profile.get("keptCount") or 0) + 1
            for m in meta:
                sid = str(m.get("sourceAssetId") or "").strip()
                b = str(m.get("bucket") or "").strip()
                sl = str(m.get("slot") or "").strip()
                if sid:
                    sources[sid] = round(max(-5.0, min(10.0, float(sources.get(sid) or 0.0) + 1.5)), 2)
                if b:
                    buckets[b] = round(max(-5.0, min(10.0, float(buckets.get(b) or 0.0) + 1.0)), 2)
                if sl:
                    slots[sl] = round(max(-5.0, min(10.0, float(slots.get(sl) or 0.0) + 0.5)), 2)
            lessons.append("已沉淀保留反馈：上调该成片所用素材与结构权重")
        elif event == "deleted":
            profile["deletedCount"] = int(profile.get("deletedCount") or 0) + 1
            for m in meta:
                sid = str(m.get("sourceAssetId") or "").strip()
                b = str(m.get("bucket") or "").strip()
                sl = str(m.get("slot") or "").strip()
                if sid:
                    sources[sid] = round(max(-5.0, min(10.0, float(sources.get(sid) or 0.0) - 1.0)), 2)
                if b:
                    buckets[b] = round(max(-5.0, min(10.0, float(buckets.get(b) or 0.0) - 0.5)), 2)
                if sl:
                    slots[sl] = round(max(-5.0, min(10.0, float(slots.get(sl) or 0.0) - 0.25)), 2)
            lessons.append("已沉淀删除反馈：下调该成片所用素材与结构权重")

        profile["sourceScores"] = sources
        profile["bucketScores"] = buckets
        profile["slotScores"] = slots
        profile["recentLessons"] = lessons[-10:]
        return _save_learning_profile(profile)


def _learning_hint(profile: dict) -> str:
    buckets = profile.get("bucketScores") or {}
    preferred = [k for k, v in sorted(buckets.items(), key=lambda kv: -float(kv[1])) if float(v) > 0][:3]
    avoid = [k for k, v in sorted(buckets.items(), key=lambda kv: float(kv[1])) if float(v) < 0][:2]
    parts = []
    if preferred:
        parts.append("用户历史上更倾向保留：" + "、".join(preferred))
    if avoid:
        parts.append("用户历史上倾向淘汰：" + "、".join(avoid))
    if float(profile.get("durationErrorAvg") or 0.0) > 0.2:
        parts.append(f"注意时长紧凑，避免过多转场损耗（历史补偿 +{float(profile['durationErrorAvg']):.1f}s）")
    return "；".join(parts)


def _auto_instruction(account_id: str = "", target_duration: float = 25.0) -> tuple[str, dict]:
    """从爆款模板统计 + 自优化学习档案自动生成剪辑思路，不依赖人工填入。

    返回 (思路文本, 依据摘要)。数据源：analytics.analytics() 的 Top 模板/类目指数/
    钩子分布，以及 get_learning_profile() 的保留/淘汰偏好、时长补偿、近期教训。
    任何数据源缺失都安全降级，保证总能产出可用思路。
    """
    evidence = {"templates": [], "categories": [], "hookDistribution": {}, "learning": ""}
    parts = []

    # 1) 爆款模板统计：取 Top 脚本框架（有真实消耗、爆款指数高）作为叙事骨架
    try:
        from .analytics import analytics as _analytics
        stats = _analytics(account_id=account_id, period="30d") if account_id else _analytics(period="30d")
        templates = stats.get("templates") or []
        top = [t for t in templates if (t.get("index") is not None or (t.get("costMax") or 0) > 0)][:3]
        frameworks = []
        for t in top:
            formula = str(t.get("formula") or "").strip()
            structure = [s for s in (t.get("structure") or []) if s]
            idx = t.get("index")
            roi_status = str(t.get("roiStatus") or "")
            frameworks.append(formula)
            evidence["templates"].append({"formula": formula, "index": idx, "roiStatus": roi_status, "structure": structure[:6]})
        if frameworks:
            parts.append("参考本账户爆款模板的脚本框架：" + "；".join(frameworks[:3]) + "。")
        # 类目爆款指数：优先用指数最高的钩子类型开场
        cats = stats.get("categoryTemplates") or []
        if cats:
            best = sorted(cats, key=lambda c: (c.get("indexAvg") or 0), reverse=True)[:2]
            names = [str(c.get("category") or "") for c in best if c.get("category")]
            evidence["categories"] = [{"category": c.get("category"), "indexAvg": c.get("indexAvg")} for c in best]
            if names:
                parts.append("开场优先采用爆款指数最高的类型：" + "、".join(names) + "。")
        # 钩子类型分布：用样本占比高的类型做中段主线
        dist = stats.get("distribution") or {}
        if dist:
            evidence["hookDistribution"] = {str(k): int(v) for k, v in list(dist.items())[:8]}
            main = sorted(dist.items(), key=lambda kv: -int(kv[1]))[:2]
            main_names = [str(k) for k, _ in main if k]
            if main_names:
                parts.append("中段主线贴合高频内容类型：" + "、".join(main_names) + "。")
    except Exception:
        pass

    # 2) 自优化学习档案：把模型迭代中沉淀的偏好/教训写进思路
    try:
        profile = get_learning_profile()
        hint = _learning_hint(profile)
        lessons = list(profile.get("recentLessons") or [])[-3:]
        evidence["learning"] = hint
        if hint:
            parts.append(hint + "。")
        if lessons:
            parts.append("历史复盘：" + "；".join(str(x) for x in lessons) + "。")
    except Exception:
        pass

    # 3) 结构纪律（始终保留，保证信息完整 + 差异化 + 不虚构）
    parts.append(
        "开头抓人、中段用可确认的卖点/证据展开、结尾明确收束或 CTA；"
        "每条成片的中段卖点与结尾按本思路分别替换，不雷同；"
        "只使用素材中可确认的信息，不虚构功效、价格、促销或背书。"
    )
    return "".join(parts), evidence


def _select_top_volume_qianchuan_assets(items: list[dict], top_k: int = 10, profile: dict | None = None) -> list[dict]:
    """仅取当前千川账户跑量（qcCost 消耗）最好的前 top_k 条视频；池内按自优化反馈微调顺序。"""
    top_pool = sorted(
        items,
        key=lambda x: (-float(x.get("qcCost") or 0), -float(x.get("qcRoi") or 0), -float(x.get("qcCtr") or 0), str(x.get("id") or "")),
    )[:max(1, int(top_k))]
    source_scores = (profile or {}).get("sourceScores") or {}
    bucket_scores = (profile or {}).get("bucketScores") or {}

    def _pool_score(item: dict) -> float:
        sid = str(item.get("id") or "")
        b = _extract_title_bucket(str(item.get("title") or ""))
        return float(source_scores.get(sid) or 0.0) + float(bucket_scores.get(b) or 0.0)

    if source_scores or bucket_scores:
        return sorted(
            top_pool,
            key=lambda x: (-_pool_score(x), -float(x.get("qcCost") or 0), -float(x.get("qcRoi") or 0), str(x.get("id") or "")),
        )
    return top_pool


def _select_diverse_qianchuan_assets(items: list[dict], max_videos: int = 6, profile: dict | None = None) -> list[dict]:
    """按跑量池 + 自优化反馈权重挑选千川视频（保留兼容封装）。"""
    return _select_top_volume_qianchuan_assets(items, top_k=max_videos, profile=profile)


def _interleave_diverse_clips(clips: list[dict], limit: int, profile: dict | None = None) -> list[dict]:
    """无有效 LLM 方案时，按叙事槽位、自优化权重和来源文件交错挑选多镜头。"""
    narrative_order = ("hook", "pain", "demo", "scene", "contrast", "cta")
    slot_rank = {slot: i for i, slot in enumerate(narrative_order)}
    source_scores = (profile or {}).get("sourceScores") or {}
    slot_scores = (profile or {}).get("slotScores") or {}

    def _key(c: dict):
        sid = Path(str(c.get("sourceFileName") or "")).stem
        sl = str(c.get("slot") or "demo")
        return (
            slot_rank.get(sl, 99),
            -(float(source_scores.get(sid) or 0.0) + float(slot_scores.get(sl) or 0.0)),
            -float(c.get("duration") or 0),
        )

    by_src: dict[str, list[dict]] = {}
    for c in sorted(clips, key=_key):
        by_src.setdefault(str(c.get("sourceFileName") or c.get("id")), []).append(c)
    picked = []
    while len(picked) < limit and any(by_src.values()):
        for key in list(by_src.keys()):
            if by_src[key]:
                picked.append(by_src[key].pop(0))
                if len(picked) >= limit:
                    break
    return picked


def _select_distinct_variant_plans(rows: list[dict], by_id: dict[str, dict], count: int,
                                   top_hook_source_ids: list[str] | None = None,
                                   target_duration: float = 25.0) -> list[list[dict]]:
    """Pick plans with unique Top5 openings and disjoint middle/end material.

    A different ID ordering is not enough: every selected cut must use a disjoint
    set of candidate clips, and the opening sources must be distinct high-spend
    source assets. Invalid/overlapping model plans are rejected rather than rendered.
    """
    allowed_hooks = {str(x) for x in (top_hook_source_ids or [])}
    used_clip_ids: set[str] = set()
    used_hook_sources: set[str] = set()
    used_hook_texts: list[str] = []
    used_clip_texts: list[str] = []
    variants: list[list[dict]] = []
    seen_signatures: set[tuple[str, ...]] = set()
    low, high = max(0.0, float(target_duration) - 10.0), float(target_duration) + 10.0
    from difflib import SequenceMatcher
    def normalized_text(value: object) -> str:
        return re.sub(r"[^0-9a-z一-鿿]+", "", str(value or "").lower())
    def similar(left: str, right: str) -> float:
        if min(len(left), len(right)) < 8:
            return 0.0
        return SequenceMatcher(None, left, right, autojunk=False).ratio()
    for row in rows:
        if len(variants) >= max(1, int(count)) or not isinstance(row, dict):
            continue
        ids = [str(x) for x in row.get("clipIds") or []]
        if len(ids) < 3 or len(ids) != len(set(ids)) or any(x not in by_id for x in ids):
            continue
        signature = tuple(ids)
        if signature in seen_signatures or used_clip_ids.intersection(ids):
            continue
        combo = [by_id[x] for x in ids]
        hook_source = Path(str(combo[0].get("sourceFileName") or "")).stem
        if allowed_hooks and hook_source not in allowed_hooks:
            continue
        if hook_source in used_hook_sources:
            continue
        hook_text=normalized_text(combo[0].get("transcript"))
        if hook_text and any(similar(hook_text, prev)>=.64 for prev in used_hook_texts):
            continue
        candidate_texts=[normalized_text(c.get("transcript")) for c in combo]
        if any(similar(text,prev)>=.82 for text in candidate_texts if text for prev in used_clip_texts):
            continue
        # Avoid repeating the same closing source as well as the same opening.
        duration = sum(max(.5, float(c.get("duration") or 3)) for c in combo)
        if not low <= duration <= high:
            continue
        variants.append(combo)
        seen_signatures.add(signature)
        used_clip_ids.update(ids)
        used_hook_sources.add(hook_source)
        if hook_text: used_hook_texts.append(hook_text)
        used_clip_texts.extend(text for text in candidate_texts if text)
    return variants


def _validated_anchor_plan(row: dict, anchor_id: str, by_id: dict[str, dict],
                           used_ids: set[str], target_duration: float,
                           use_tts: bool = False) -> tuple[list[str], list[dict], str, list[str], list[dict]] | None:
    """Validate a model plan around one locked opening before it can be selected."""
    ids=[str(v) for v in row.get("clipIds") or []]
    joins=row.get("joins") or []
    ending=str(row.get("endingReason") or "").strip()
    voices=row.get("voiceovers") or []
    if len(ids)<3 or ids[0]!=str(anchor_id) or len(ids)!=len(set(ids)) or any(v not in by_id or v in used_ids for v in ids):
        return None
    if len(joins)!=len(ids)-1 or not ending or any(not isinstance(j,dict) or not str(j.get("evidence") or "").strip() or j.get("from")!=ids[i] or j.get("to")!=ids[i+1] for i,j in enumerate(joins)):
        return None
    if use_tts and (not isinstance(voices,list) or len(voices)!=len(ids) or any(not isinstance(v,str) or not v.strip() for v in voices)):
        return None
    combo=[by_id[v] for v in ids]
    duration=sum(max(.5,float(c.get("duration") or 3)) for c in combo)
    if not max(0.0,float(target_duration)-10.0)<=duration<=float(target_duration)+10.0:
        return None
    return ids,joins,ending,voices,combo


def _run_directory_batch(batch: str,payload: dict) -> None:
    out=OUT_DIR/batch; out.mkdir(parents=True,exist_ok=True); count=max(1,min(20,int(payload.get("count") or 5)))
    is_qc_one_click = bool(payload.get("sourceAccountId"))
    try:
        target_duration = max(5.0, min(180.0, float(payload.get("targetDuration") or 25)))
    except (TypeError, ValueError):
        raise ValueError("成片目标时长必须是 5–180 秒的数字")
    profile = get_learning_profile()
    render_target_duration = round(target_duration, 2)
    source_meta_by_id: dict[str, dict] = {}
    state={"id":batch,"name":"千川账户智能混剪" if is_qc_one_click else "全自动筷子混剪","sourceAccountId":str(payload.get("sourceAccountId") or ""),"targetDuration":target_duration,"status":"running","stage":"正在筛选账户视频…","progress":0,"done":0,"total":count,"items":[],"createdAt":now_iso()}
    # 记录本次剪辑思路及其来源/依据，供前端展示 AI 自动生成的思路（爆款统计+学习档案）。
    state["instruction"] = str(payload.get("instruction") or "")
    state["instructionSource"] = str(payload.get("instructionSource") or "manual")
    state["instructionEvidence"] = payload.get("instructionEvidence") or {}
    state["boundaryWarning"] = str(payload.get("boundaryWarning") or "")
    _upsert_state(batch, state)
    input_dir = None
    try:
        directory=Path(str(payload.get("directory") or ""))
        top_hook_source_ids = []
        source_priority = {}
        if payload.get('assetIds'):
            from .edit_media import media_path
            input_dir=out/'inputs'; input_dir.mkdir(exist_ok=True); directory=input_dir
            resolved_items=[]
            for asset_id in list(dict.fromkeys(payload['assetIds'])):
                item=store.get_item('cloud_assets',str(asset_id))
                if not item:
                    if is_qc_one_click: continue
                    raise ValueError('云库素材不存在：'+str(asset_id))
                try:
                    src=media_path(item)
                except Exception:
                    if is_qc_one_click: continue
                    raise
                if not src.is_file() or src.suffix.lower() not in ('.mp4','.mov','.mkv','.m4v','.webm'):
                    continue
                resolved_items.append((item, src))
            if not resolved_items:
                raise ValueError("该千川账户没有可读的本地视频素材，请先同步该账户素材")
            if is_qc_one_click:
                chosen = _select_top_volume_qianchuan_assets([x[0] for x in resolved_items], top_k=10, profile=profile)
                src_by_id = {str(x[0].get("id")): x[1] for x in resolved_items}
                resolved_items = [(item, src_by_id[str(item.get("id"))]) for item in chosen]
                spend_ranked = sorted(resolved_items, key=lambda pair: (-float(pair[0].get("qcCost") or 0), -float(pair[0].get("qcRoi") or 0), str(pair[0].get("id") or "")))
                top_hook_source_ids = [str(item.get("id")) for item, _ in spend_ranked[:5]]
                source_priority = {str(item.get("id")): rank for rank, (item, _) in enumerate(spend_ranked)}
                state["referenceTopCount"] = len(resolved_items)
                state["topHookSourceIds"] = top_hook_source_ids
            else:
                top_hook_source_ids = []
                source_priority = {str(item.get("id")): rank for rank, (item, _) in enumerate(resolved_items)}
            for item, src in resolved_items:
                source_meta_by_id[str(item["id"])] = {
                    "sourceAssetId": str(item["id"]),
                    "title": str(item.get("title") or ""),
                    "bucket": _extract_title_bucket(str(item.get("title") or "")),
                    "qcCost": float(item.get("qcCost") or 0),
                }
                shutil.copy2(src,directory/(str(item["id"])+src.suffix.lower()))
        _set_progress(state, 5, "正在准备素材…")
        # Materialize enough candidates for disjoint variants; visit high-spend
        # sources first and cap each source so one long video cannot fill the pool.
        max_clips = max(24, min(48, round(target_duration / 4) * count * 2 + count * 2)) if is_qc_one_click else None
        max_per_video = 4 if is_qc_one_click else None

        def _clip_progress(done, total_files, label):
            _gate(batch)  # 切镜阶段也响应停止/暂停，避免停止后继续产生素材
            ratio = done / max(1, total_files)
            _set_progress(state, 5 + ratio * 35, label)

        ordered=_directory_clips(directory,batch,str(payload.get("instruction") or ""),max_clips=max_clips,max_per_video=max_per_video,on_progress=_clip_progress,source_priority=source_priority if is_qc_one_click else None,use_highlight=bool(payload.get("useHighlight")))
        default_limit = max(4, min(28, round(target_duration / 4))) if is_qc_one_click else 6
        clip_limit=max(1,min(len(ordered),int(payload.get("clipLimit") or default_limit)))
        by_id={c['id']:c for c in ordered};variants=[];signatures=set();variant_voices={}
        max_variant_candidates=min(count, len(top_hook_source_ids)) if is_qc_one_click else count
        max_variant_candidates=max(1, max_variant_candidates)
        _set_progress(state, 42, "正在智能编排镜头…")
        learn_hint = _learning_hint(profile)
        hook_rows=[c for c in ordered if Path(str(c.get("sourceFileName") or "")).stem in set(top_hook_source_ids)] if is_qc_one_click else list(ordered)
        hook_types=("problem","contrast","demo","result","question","offer")
        archetype_names={"problem":"问题/损失","contrast":"前后反差","demo":"动作演示","result":"结果证据","question":"提问","offer":"优惠/行动","none":"按素材证据选择一种预设形式"}
        variants=[]; accepted=[]; variant_voices={}; plan_attempts=0; planning_diagnostics=[]
        # 开头类型计划：按用户指定的「开头类型数量」从消耗 Top5 素材里挑，
        # 每种开场形式只用一次，避免多条成片开头雷同/完全重复素材。
        hook_type_count=max(1,min(6,int(payload.get("hookTypeCount") or 1))) if is_qc_one_click else 1
        max_overlap=float(payload.get("maxOverlap") or 0.8) if is_qc_one_click else 0.8
        # 候选开头类型顺序：优先素材里实际出现、且来源属于高消耗 Top5 的类型。
        top5_set=set(top_hook_source_ids)
        def _source_of(c): return Path(str(c.get("sourceFileName") or "")).stem
        type_pool={t:[c for c in hook_rows if str(c.get("hookType") or "none")==t and str(c.get("id")) not in {str(x.get("id")) for v in variants for x in v}] for t in hook_types}
        type_pool["none"]=[c for c in hook_rows if str(c.get("hookType") or "none") not in hook_types and str(c.get("id")) not in {str(x.get("id")) for v in variants for x in v}]
        # 排序：来源在 Top5 者优先、再按消耗排名、再按置信度
        def _anchor_rank(c):
            src=_source_of(c); in_top=0 if (not is_qc_one_click or src in top5_set) else 1
            return (in_top, source_priority.get(src, 1000000), -float(c.get("confidence") or 0), float(c.get("start") or 0))
        planned_types=[t for t in hook_types if type_pool.get(t)]
        if not planned_types and type_pool.get("none"): planned_types=["none"]
        planned_types=planned_types[:hook_type_count]
        state["plannedHookTypes"]=planned_types
        state["hookTypeCount"]=len(planned_types)
        state["maxOverlap"]=max_overlap
        # 按时长自主决定结构：短片精简、长片展开，避免固定 6 槽导致信息不完整。
        structure = _structure_for_duration(target_duration)
        state["suggestedStructure"] = structure
        used_hook_types=set()
        for hook_type in planned_types:
            if len(variants)>=count: break
            used_ids={str(c.get("id")) for v in variants for c in v}
            anchors=[c for c in type_pool.get(hook_type,[]) if str(c.get("id")) not in used_ids]
            if not anchors:
                planning_diagnostics.append({"hookType":hook_type,"status":"no_anchor_clip"}); continue
            anchors.sort(key=_anchor_rank)
            anchor=anchors[0]
            hook_source=_source_of(anchor)
            available=[anchor]+[c for c in ordered if c is not anchor and str(c.get("id")) not in used_ids]
            archetype=hook_type if hook_type in hook_types else "none"
            used_hook_types.add(archetype)
            evidence=[{"id":c["id"],"slot":c.get("slot"),"hookType":c.get("hookType","none"),"duration":c.get("duration"),"source":c.get("sourceFileName",""),"transcript":c.get("transcript",""),"claim":c.get("claim",""),"visualEvidence":c.get("visualEvidence",[]),"endingType":c.get("endingType","未知"),"confidence":c.get("confidence",0)} for c in available]
            schema={"plans":[{"clipIds":["..."],"joins":[{"from":"...","to":"...","relation":"因果/回答/举证/对比/延续","evidence":"引用具体台词或可见内容"}],"endingReason":"最后一镜为何收束","voiceovers":[]}]}
            struct_hint=("本片目标 %.0f 秒，结构自选为「%s」：按槽位顺序 [%s] 编排，共 %d 镜，"
                         "每镜约 %.1f 秒；这是按时长优化后的结构，不要硬塞更多槽位导致每镜过短、信息不完整，"
                         "也不要少到讲不清卖点。"%(target_duration,structure["desc"],"→".join(structure["slots"]),structure["shots"],structure["perShotSec"]))
            prompt="只设计1条完整方案，首镜必须精确为 "+str(anchor["id"])+"，不可替换。开场形式："+archetype_names[archetype]+"，必须被口播/画面证据支持。中段按产品信息、画面证据、ASR和时长预算编排：先回应开场，再展示具体卖点/操作证据；不支持的功效不得宣称。结尾必须完整收束或明确CTA，禁止以‘还/所以/然后’等悬空承接句结尾。镜头原始时长合计在 "+str(max(0,target_duration-10))+"–"+str(target_duration+10)+" 秒，禁止裁中段凑时长。只能引用候选ID，不得重复。输出纯JSON："+json.dumps(schema,ensure_ascii=False)+"；joins数量=镜头数-1。思路："+str(payload.get("instruction") or "")+"；"+("历史反馈："+learn_hint+"。" if learn_hint else "")+"\n"+struct_hint+"\n候选："+json.dumps(evidence,ensure_ascii=False)
            # 差异化约束：中段卖点与结尾按剪辑思路分别替换，避免多条成片内容雷同。
            diff_hint=""
            if accepted:
                used_mid=[str(c.get("id")) for v in variants for c in v[1:-1]]
                used_end=[str(v[-1].get("id")) for v in variants]
                diff_hint=("\n【差异化硬性要求】本批已产出 %d 条方案，其开场类型=%s。"
                           "本条中段必须换用不同的卖点/镜头（优先避开这些已用中段镜头：%s），"
                           "结尾也要换用不同的收束镜头（避开已用结尾：%s）。"
                           "禁止与已有方案使用相同镜头组合，重合度上限 %.0f%%。"
                           % (len(variants), "/".join(sorted(used_hook_types)), ",".join(used_mid[:12]), ",".join(used_end), max_overlap*100))
            if is_qc_one_click and hook_type_count>1:
                diff_hint+="\n本批共需 %d 种不同开场形式，本条开场固定为「%s」，与其他条开场类型必须不同。"%(hook_type_count,archetype_names[archetype])
            prompt+=diff_hint
            if payload.get("useTts"): prompt+="\nvoiceovers与clipIds等长，每镜一句，不编造价格/折扣/功效。"
            plan_attempts+=1
            ok,raw,_=call_llm("你是短视频分镜导演。理解产品与实际画面后设计叙事；首镜锁定，镜间关联可核对，结尾落地。只返回JSON。",[{"type":"text","text":prompt}],prefer_text_model=True,timeout=90,max_tokens=3600)
            diag={"hookSource":hook_source,"anchorClipId":str(anchor["id"]),"hookType":archetype,"apiOk":bool(ok),"status":"api_failed"}
            if ok:
                try: rows=json.loads(str(raw)[str(raw).find("{"):str(raw).rfind("}")+1]).get("plans") or []
                except (ValueError,TypeError,AttributeError): rows=[]
                diag["returnedPlans"]=len(rows) if isinstance(rows,list) else 0
                for row in rows if isinstance(rows,list) else []:
                    if not isinstance(row,dict): continue
                    validated=_validated_anchor_plan(row,str(anchor["id"]),by_id,used_ids,target_duration,bool(payload.get("useTts")))
                    if not validated: continue
                    ids,joins,ending,voices,combo=validated
                    distinct=_select_distinct_variant_plans(accepted+[row],by_id,len(variants)+1,top_hook_source_ids if is_qc_one_click else None,target_duration)
                    if len(distinct)<=len(variants): continue
                    accepted.append(row); variants=distinct; signatures.add(tuple(ids)); variant_voices[tuple(ids)]=chr(10).join(str(v).strip() for v in voices)
                    for j,c in enumerate(combo): c["transitionEvidence"]=joins[j-1] if j else {"relation":"开场","evidence":"Top5独立开场锁定："+archetype_names[archetype]}
                    combo[-1]["endingReason"]=ending; diag.update({"status":"accepted","clipIds":ids,"duration":round(sum(max(.5,float(c.get("duration") or 3)) for c in combo),2)}); break
            if diag["status"]!="accepted": diag["status"]="candidate_rejected"
            planning_diagnostics.append(diag)
        state["planningDiagnostics"]=planning_diagnostics
        state['planAttempts']=plan_attempts
        state['candidateClipCount']=len(ordered)
        state['maxVariantCandidates']=max_variant_candidates
        state['selectedUniquePlanCount']=len(variants)
        # 实际视频间重合度：严格不重叠的镜头集，重合度恒为 0；这里显式计算并记录，
        # 供前端/用户核对确实低于设定上限。
        def _pair_overlap(a, b):
            sa={str(c.get("id")) for c in a}; sb={str(c.get("id")) for c in b}
            return len(sa & sb) / max(1, min(len(sa), len(sb)))
        overlaps=[_pair_overlap(variants[i], variants[j]) for i in range(len(variants)) for j in range(i+1, len(variants))]
        state['actualMaxOverlap']=round(max(overlaps), 4) if overlaps else 0.0
        state['usedHookTypes']=sorted(used_hook_types)
        # Keep the voice-over plan corresponding to each accepted row; the
        # selector only filters plans and never manufactures a combination.
        state['planningSource']='AI语义方案' if variants else '失败'
        state['planningWarning']='' if len(variants)>=count else ('只取得 %d/%d 条通过去重约束的方案；不会用重复片段补数。'%(len(variants),count) if variants else 'AI未返回有效语义方案，停止随机/槽位回退')
        if not variants:
            raise ValueError('没有语义完整且落入目标时长 ±10 秒范围的方案（目标 %.1f 秒）；请调整目标时长或补充素材。'%target_duration)
        # Fill missing variants with ordered subsets; never randomly scramble the narrative.
        stopped=False
        # 渲染并发：ffmpeg 是 CPU/IO 密集任务，限 2 路避免争用导致反而变慢。
        # 每条用稳定的 candidate_index+1 作为输出序号，_render_one 内部 .work_%03d
        # 工作目录按 idx 隔离，互不冲突；state 只在主线程按候选顺序写回，保证线程安全。
        render_workers = 2
        render_jobs = []  # (candidate_index, output_index, picks, render_payload, script)
        for candidate_index, picks in enumerate(variants):
            if len(render_jobs) + state["done"] >= count:
                break
            try:
                _gate(batch)
            except _BatchStopped:
                stopped = True
                break
            output_index = candidate_index + 1
            try:
                semantic_review=_review_semantic_plan(picks,str(payload.get("instruction") or ""))
                (out/("candidate_%03d_semantic_review.json"%(candidate_index+1))).write_text(json.dumps({"clips":picks,"review":semantic_review},ensure_ascii=False,indent=2),encoding="utf-8")
                if not semantic_review.get("pass"):
                    raise ValueError("语义衔接/结尾质检未通过："+str(semantic_review.get("reason") or "见semantic_review.json"))
                script=variant_voices.get(tuple(c['id'] for c in picks),'')
                tts_pool=payload.get("voiceoverPool") or ([script] if script else [])
                actual_voice=str(tts_pool[candidate_index % len(tts_pool)]) if tts_pool else ""
                from .compliance_audit import audit as audit_compliance
                review=audit_compliance({"targetType":"video","category":payload.get("category") or "","productId":payload.get("productId") or "","text":actual_voice,"shots":[{"index":j+1,"text":str(c.get("title") or "")+" "+" ".join(str(t) for t in c.get("tags") or [])} for j,c in enumerate(picks)]})
                if review["counts"]["high"]:
                    state.setdefault("errors",[]).append({"index":candidate_index+1,"error":"出片预筛命中高风险内容","compliance":review})
                    state["updatedAt"]=now_iso(); _upsert_state(batch, state)
                    continue
                render_payload={"aspect":"9:16","targetDuration":render_target_duration,"dedupLevel":payload.get("dedupLevel","standard"),"voiceoverPool":payload.get("voiceoverPool") or ([script] if script else []),"useSourceAudio":bool(payload.get("useSourceAudio",True)),"useTts":bool(payload.get("useTts")),"muteOutput":bool(payload.get("muteOutput")),"semanticReviewed":True}
                render_jobs.append((candidate_index, output_index, picks, render_payload, script))
            except Exception as exc:
                state.setdefault("errors",[]).append({"index":candidate_index+1,"error":str(exc)})
            state["updatedAt"]=now_iso(); _upsert_state(batch, state)

        def _render_job(job):
            """在线程内完成单条渲染+时长校验；不触碰共享 state，返回 (item, error)。"""
            candidate_index, output_index, picks, render_payload, script = job
            try:
                item = _render_one(out, output_index, picks, render_payload)
                mp4 = out/item["mp4"]
                actual_dur = _probe_duration(mp4) or float(item.get("duration") or 0.0)
                if not _duration_within_tolerance(actual_dur, target_duration, 10.0):
                    for name in (item.get("mp4"),item.get("srt"),item.get("draft"),item.get("timeline")):
                        if name: (out/str(name)).unlink(missing_ok=True)
                    return None, "实际成片 %.1f 秒，超出目标 %.1f 秒 ±10 秒；该视频未归档"%(actual_dur,target_duration)
                return (item, actual_dur, output_index), None
            except Exception as exc:
                return None, str(exc)

        rendered = {}
        if render_jobs:
            if render_workers > 1 and len(render_jobs) > 1:
                with ThreadPoolExecutor(max_workers=render_workers) as pool:
                    futures = {pool.submit(_render_job, job): job[0] for job in render_jobs}
                    for fut in as_completed(futures):
                        rendered[futures[fut]] = fut.result()
            else:
                for job in render_jobs:
                    rendered[job[0]] = _render_job(job)

        # 按候选顺序串行写回 state，保证 items 顺序稳定、进度与统计一致。
        for candidate_index, output_index, picks, render_payload, script in render_jobs:
            result, error = rendered.get(candidate_index, (None, "渲染任务未返回结果"))
            if error:
                state.setdefault("errors",[]).append({"index":candidate_index+1,"error":error})
                state["updatedAt"]=now_iso(); _upsert_state(batch, state)
                continue
            item, actual_dur, _ = result
            try:
                clip_meta = []
                for c in picks:
                    sid = Path(str(c.get("sourceFileName") or "")).stem
                    sm = source_meta_by_id.get(sid) or {}
                    clip_meta.append({
                        "clipId": c.get("id"),
                        "sourceAssetId": sm.get("sourceAssetId") or sid,
                        "bucket": sm.get("bucket") or _extract_title_bucket(str(c.get("title") or "")),
                        "slot": c.get("slot") or "demo",
                    })
                item["clipIds"]=[c["id"] for c in picks]
                item["clipMeta"]=clip_meta
                item["addedToLocal"]=False
                item["actualDuration"]=round(actual_dur, 2)
                item["targetDuration"]=round(target_duration,2)
                item["durationTolerance"]=10
                state["items"].append(item); state["done"]+=1
                _set_progress(state, 55 + (state["done"] / max(1, count)) * 45, f"已完成成片 {state['done']}/{count}")
                _record_learning_event("completed", batch_rec=state, item=item, target_duration=target_duration, actual_duration=actual_dur)
            except Exception as exc:
                state.setdefault("errors",[]).append({"index":candidate_index+1,"error":str(exc)})
            state["updatedAt"]=now_iso(); _upsert_state(batch, state)
        state["status"]="stopped" if stopped else ("done" if state["done"]==state["total"] else ("failed" if state["done"]==0 else "partial"))
        state["progress"] = 100 if state["status"] == "done" else (0 if state["status"] == "failed" else round(55 + (state["done"] / max(1, count)) * 45, 1))
        state["stage"]="已停止" if stopped else ("已完成" if state["status"]=="done" else ("失败" if state["status"]=="failed" else "部分完成"))
        if state["done"] > 0:
            _record_learning_event("batch_completed", batch_rec=state)
    except Exception as exc:
        state["status"]="failed"; state["stage"]="失败"; state.setdefault("errors",[]).append({"error":str(exc)})
    finally:
        if input_dir and input_dir.exists():
            shutil.rmtree(input_dir, ignore_errors=True)
    state["updatedAt"]=now_iso(); _upsert_state(batch, state)
    if state["status"] in ("stopped","failed"):
        purge_batch(batch)


def purge_batch(batch: str) -> dict:
    """删除停止/失败混剪批次的全部素材：自动切镜片段、输出目录、批次记录。"""
    bid = str(batch or "").strip()
    if not bid:
        return {"ok": False, "removedClips": 0}
    # 标记已清除，并通知 worker 在下一个检查点停下，避免复活记录
    with _LOCK:
        _PURGED_BATCHES.add(bid)
        _batch_control(bid)["stop"].set()
    removed = 0
    auto_root = (OUT_DIR / "auto_clips" / bid).resolve()
    with _LOCK:
        for clip in list(store.list_items("remix_clips")):
            if str(clip.get("sourceRef") or "") != "auto:" + bid:
                continue
            try:
                p = Path(str(clip.get("mediaPath") or "")).resolve()
                if auto_root in p.parents and p.is_file():
                    p.unlink()
            except Exception:
                pass
            if store.delete_item("remix_clips", str(clip.get("id") or "")):
                removed += 1
        store.delete_item("remix_batches", bid)
    for d in (OUT_DIR / bid, OUT_DIR / "auto_clips" / bid):
        shutil.rmtree(d, ignore_errors=True)
    return {"ok": True, "batchId": bid, "removedClips": removed}


def _safe_batch_file(batch_id: str, filename: str) -> Path:
    root = (OUT_DIR / str(batch_id)).resolve()
    target = (root / str(filename)).resolve()
    if root not in target.parents:
        raise ValueError("非法的混剪文件路径")
    return target


def delete_remix_outputs(targets: list[dict]) -> dict:
    """删除选中的混剪成片记录及本地文件，并同步沉淀删除反馈到自优化档案。"""
    if not isinstance(targets, list) or not targets:
        raise ValueError("请先勾选要删除的视频")
    deleted = []
    with _LOCK:
        by_batch: dict[str, set[str]] = {}
        for row in targets:
            bid = str((row or {}).get("batchId") or "").strip()
            mp4 = str((row or {}).get("mp4") or "").strip()
            if bid and mp4:
                by_batch.setdefault(bid, set()).add(mp4)
        for bid, mp4s in by_batch.items():
            rec = store.get_item("remix_batches", bid)
            if not rec:
                continue
            kept_items = []
            removed_items = []
            for it in list(rec.get("items") or []):
                if str(it.get("mp4") or "") in mp4s:
                    removed_items.append(it)
                else:
                    kept_items.append(it)
            for it in removed_items:
                _record_learning_event("deleted", batch_rec=rec, item=it)
                for key in ("mp4", "srt", "draft", "timeline"):
                    fname = str(it.get(key) or "").strip()
                    if not fname:
                        continue
                    try:
                        fpath = _safe_batch_file(bid, fname)
                        if fpath.is_file():
                            fpath.unlink()
                    except Exception:
                        pass
                deleted.append({"batchId": bid, "mp4": str(it.get("mp4") or "")})
            rec["items"] = kept_items
            rec["done"] = len(kept_items)
            rec["total"] = max(len(kept_items), int(rec.get("total") or 0) - len(removed_items))
            rec["updatedAt"] = now_iso()
            if not kept_items and rec.get("status") != "running":
                store.delete_item("remix_batches", bid)
                shutil.rmtree(OUT_DIR / bid, ignore_errors=True)
            else:
                store.upsert_item("remix_batches", rec, prefix="remix")
    return {"ok": True, "deleted": deleted, "learning": get_learning_profile()}


def source_usage() -> dict:
    """汇总混剪成片用到的素材来源，供按素材筛选删除。

    返回 {"sources": [{"id", "title", "count", "buckets"}], "unmapped": n}。
    unmapped 是没有 clipMeta 来源信息的成片数（旧批次/普通拼剪）。
    """
    assets = {str(x.get("id")): x for x in store.list_items("cloud_assets") if x.get("id")}
    usage: dict[str, dict] = {}
    unmapped = 0
    for rec in store.list_items("remix_batches"):
        for it in rec.get("items") or []:
            meta = list(it.get("clipMeta") or [])
            ids = {str(m.get("sourceAssetId") or "").strip() for m in meta if str(m.get("sourceAssetId") or "").strip()}
            if not ids:
                unmapped += 1
                continue
            for sid in ids:
                row = usage.setdefault(sid, {"id": sid, "title": "", "count": 0, "buckets": set()})
                row["count"] += 1
                asset = assets.get(sid) or {}
                row["title"] = str(asset.get("title") or asset.get("tag") or "")
                for m in meta:
                    if str(m.get("sourceAssetId") or "").strip() == sid and m.get("bucket"):
                        row["buckets"].add(str(m.get("bucket")))
    sources = []
    for row in usage.values():
        row["title"] = row["title"] or row["id"]
        row["buckets"] = sorted(row["buckets"])
        sources.append(row)
    sources.sort(key=lambda x: (-x["count"], x["title"]))
    return {"ok": True, "sources": sources, "unmapped": unmapped}


def delete_outputs_by_source(source_ids: list[str]) -> dict:
    """按素材 ID 删除所有引用该素材的混剪成片，复用删除反馈沉淀。"""
    wanted = {str(x).strip() for x in (source_ids or []) if str(x).strip()}
    if not wanted:
        raise ValueError("请先选择要删除的素材")
    targets = []
    for rec in store.list_items("remix_batches"):
        bid = str(rec.get("id") or "")
        for it in rec.get("items") or []:
            used = {str(m.get("sourceAssetId") or "").strip() for m in (it.get("clipMeta") or [])}
            if used & wanted:
                mp4 = str(it.get("mp4") or "").strip()
                if bid and mp4:
                    targets.append({"batchId": bid, "mp4": mp4})
    if not targets:
        return {"ok": True, "deleted": [], "learning": get_learning_profile()}
    return delete_remix_outputs(targets)


def add_outputs_to_local_library(targets: list[dict]) -> dict:
    """将选中的混剪成片加入本地素材库（vault=local_uploads），并沉淀保留反馈。"""
    if not isinstance(targets, list) or not targets:
        raise ValueError("请先勾选要添加到本地素材库的视频")
    from .cloud_vault import archive_generated_asset
    added, already = [], []
    for row in targets:
        bid = str((row or {}).get("batchId") or "").strip()
        mp4_name = str((row or {}).get("mp4") or "").strip()
        if not bid or not mp4_name:
            continue
        rec = store.get_item("remix_batches", bid)
        if not rec:
            continue
        it = next((x for x in (rec.get("items") or []) if str(x.get("mp4") or "") == mp4_name), None)
        if not it:
            continue
        if it.get("addedToLocal") and it.get("cloudAssetId"):
            already.append({"batchId": bid, "mp4": mp4_name, "cloudAssetId": it.get("cloudAssetId")})
            continue
        mp4_path = _safe_batch_file(bid, mp4_name)
        if not mp4_path.is_file():
            raise ValueError(f"找不到本地成片文件：{mp4_name}")
        existing_id = str(it.get("cloudAssetId") or "").strip()
        existing = store.get_item("cloud_assets", existing_id) if existing_id else None
        if existing and existing.get("vault") == "local_uploads":
            saved = existing
        else:
            title = f"千川智能混剪 · {bid[-6:]}_{mp4_path.stem}"
            saved = archive_generated_asset(
                mp4_path,
                title,
                "切片混剪",
                "local",
                "",
                "混剪切片",
                "实拍+AI穿插",
                f"来自千川账户 {rec.get('sourceAccountId') or ''}",
                f"/api/remix/file/{bid}/{mp4_name}",
                f"/api/remix/file/{bid}/{mp4_name}",
                float(it.get("actualDuration") or it.get("duration") or 0),
            )
        it["addedToLocal"] = True
        it["cloudAssetId"] = saved.get("id")
        rec["updatedAt"] = now_iso()
        store.upsert_item("remix_batches", rec, prefix="remix")
        _record_learning_event("kept", batch_rec=rec, item=it)
        added.append({"batchId": bid, "mp4": mp4_name, "cloudAssetId": saved.get("id")})
    return {"ok": True, "added": added, "already": already, "learning": get_learning_profile()}


# 失败/停止的批次保留天数，超期自动归档，避免长期污染 remix_batches.json。
STALE_BATCH_DAYS = 7


def _archive_stale_failed_batches() -> None:
    """归档超过 STALE_BATCH_DAYS 天的失败/停止批次及其产物，仅保留较新的记录。"""
    cutoff = time.time() - STALE_BATCH_DAYS * 86400
    stale_ids = []
    for rec in store.list_items("remix_batches"):
        if str(rec.get("status") or "") not in ("failed", "stopped", "partial"):
            continue
        created = str(rec.get("createdAt") or "")
        try:
            ts = time.mktime(time.strptime(created, "%Y-%m-%dT%H:%M:%S"))
        except (ValueError, TypeError):
            continue
        if ts < cutoff:
            stale_ids.append(str(rec.get("id") or ""))
    for bid in stale_ids:
        if not bid:
            continue
        try:
            purge_batch(bid)
        except Exception:
            store.delete_item("remix_batches", bid)


def batches() -> list[dict]:
    _archive_stale_failed_batches()
    items = store.list_items("remix_batches")
    for item in items:
        batch_id = str(item.get("id") or "")
        if item.get("status") != "running" or not batch_id:
            continue
        with _LOCK:
            active = batch_id in _ACTIVE_BATCHES
        if active:
            continue
        item["status"] = "failed"
        item["stage"] = "任务已中断"
        item.setdefault("errors", []).append({
            "error": "服务进程已退出，后台混剪任务无法继续；请重新发起。",
            "kind": "interrupted",
        })
        saved = store.upsert_item("remix_batches", item, prefix="remix")
        item.update(saved)
        purge_batch(batch_id)
        item["_purged"] = True
    return [x for x in items if not x.get("_purged")]
