"""时间线单镜原子微调 + 老爆款「锁后段·换前3秒」批量裂变。

吸收 openfilm/openfilm (MIT, L1 声明式时间线原子 Action) 与千川跑量衰退续命逻辑：
锁定母片 lockSec~结尾的核心演示与逼单段，仅替换前 3 秒钩子，批量输出并自动跑投前质检。
"""
from __future__ import annotations

import json
import math
import shutil
import subprocess
import time
import uuid
from pathlib import Path
from typing import Any

from .config import DATA_DIR
from .edit_media import FFMPEG, probe
from .media_runtime import run as run_media
from .store import now_iso, store

REMIX_ROOT = DATA_DIR / "remix_outputs"
FISSION_DIR = REMIX_ROOT / "head_swap"
WIDTH, HEIGHT, FPS, SAMPLE_RATE = 1080, 1920, 30, 44100


def _has_audio(path: Path) -> bool:
    try:
        return any(s.get("codec_type") == "audio" for s in probe(path).get("streams") or [])
    except Exception:
        return False


def _duration(path: Path) -> float:
    try:
        return float(probe(path).get("duration") or 0.0)
    except Exception:
        return 0.0


def _vfilter(start: float = 0.0, end: float | None = None) -> str:
    chain = f"scale={WIDTH}:{HEIGHT}:force_original_aspect_ratio=increase,crop={WIDTH}:{HEIGHT},fps={FPS},setsar=1"
    if start > 0:
        chain += f",trim=start={start:.3f},setpts=PTS-STARTPTS"
    if end is not None:
        chain += f",trim=duration={max(0.1, end):.3f},setpts=PTS-STARTPTS"
    elif start == 0:
        chain += ",setpts=PTS-STARTPTS"
    return chain


def _afilter(start: float = 0.0, end: float | None = None) -> str:
    chain = f"aresample={SAMPLE_RATE},aformat=sample_fmts=fltp:channel_layouts=stereo"
    if start > 0:
        chain += f",atrim=start={start:.3f},asetpts=PTS-STARTPTS"
    if end is not None:
        chain += f",atrim=duration={max(0.1, end):.3f},asetpts=PTS-STARTPTS"
    return chain


def _concat_two(first: Path, second: Path, out: Path, *, first_end: float | None = None, second_start: float = 0.0) -> bool:
    """统一 1080x1920 / 30fps / 44100Hz 拼接两段素材。"""
    if not FFMPEG or not first.is_file() or not second.is_file():
        return False
    out.parent.mkdir(parents=True, exist_ok=True)
    cmd = [FFMPEG, "-y", "-v", "error", "-i", str(first), "-i", str(second)]
    first_has_audio, second_has_audio = _has_audio(first), _has_audio(second)
    a1 = _afilter(0, first_end) if first_has_audio else "aresample=44100,aformat=sample_fmts=fltp:channel_layouts=stereo,atrim=duration=3,asetpts=PTS-STARTPTS"
    a1_idx = 0
    if not first_has_audio:
        cmd += ["-f", "lavfi", "-i", f"anullsrc=r={SAMPLE_RATE}:cl=stereo"]
        a1_idx = 2
    a2 = _afilter(second_start) if second_has_audio else "aresample=44100,aformat=sample_fmts=fltp:channel_layouts=stereo,atrim=duration=10,asetpts=PTS-STARTPTS"
    a2_idx = 1
    if not second_has_audio:
        cmd += ["-f", "lavfi", "-i", f"anullsrc=r={SAMPLE_RATE}:cl=stereo"]
        a2_idx = 2 + (0 if first_has_audio else 1)
    fc = (
        f"[{0}:v]{_vfilter(0, first_end)}[v0];"
        f"[{1}:v]{_vfilter(second_start)}[v1];"
        f"[v0][v1]concat=n=2:v=1:a=0[v];"
        f"[{a1_idx}:a]{a1}[a0];"
        f"[{a2_idx}:a]{a2}[a1];"
        f"[a0][a1]concat=n=2:v=0:a=1[a]"
    )
    cmd += ["-filter_complex", fc, "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-preset", "ultrafast",
            "-crf", "23", "-c:a", "aac", "-b:a", "128k", "-ar", str(SAMPLE_RATE), "-movflags", "+faststart", str(out)]
    try:
        proc = run_media(cmd, capture_output=True, text=True, timeout=240)
    except (OSError, subprocess.SubprocessError):
        return False
    return proc.returncode == 0 and out.is_file()


def _resolve_remix_video(body: dict) -> tuple[Path | None, dict]:
    p = body.get("videoPath")
    if p:
        cand = Path(str(p)).expanduser().resolve()
        if cand.is_file():
            return cand, {}
    batch_id = str(body.get("batchId") or "").strip()
    mp4 = str(body.get("mp4") or body.get("remixId") or "").strip()
    if batch_id and mp4 and "|" not in mp4:
        root = (REMIX_ROOT / batch_id).resolve()
        cand = (root / mp4).resolve()
        if root in cand.parents and cand.is_file():
            batch = store.get_item("remix_batches", batch_id) or {}
            item = next((x for x in (batch.get("items") or []) if isinstance(x, dict) and str(x.get("mp4") or "") == mp4), {})
            return cand, item
    return None, {}


def _shot_bounds(video: Path, shots: list[dict] | None, clip_index: int) -> tuple[float, float] | None:
    dur = _duration(video)
    if isinstance(shots, list) and shots:
        ordered = sorted(shots, key=lambda s: float(s.get("startSec") or s.get("start") or 0))
        if 0 <= clip_index < len(ordered):
            cur = ordered[clip_index]
            s = float(cur.get("startSec") if cur.get("startSec") is not None else cur.get("start") or 0)
            e = float(cur.get("endSec") if cur.get("endSec") is not None else cur.get("end") or (s + float(cur.get("durationSec") or cur.get("duration") or 3)))
            return max(0.0, s), min(dur, max(s + 0.1, e))
    try:
        from .camera_motion_analyzer import _detect_cuts
        cuts = [0.0] + [c for c in _detect_cuts(video) if c < dur - 0.2] + [dur]
        if 0 <= clip_index < len(cuts) - 1:
            return cuts[clip_index], cuts[clip_index + 1]
    except Exception:
        pass
    return None


def replace_clip(body: dict | None = None) -> dict[str, Any]:
    """对时间线单镜执行局部替换素材或改句重配音，局部重合成而非推倒全片。"""
    body = body if isinstance(body, dict) else {}
    video, item = _resolve_remix_video(body)
    if not video:
        return {"ok": False, "error": "未找到可微调的混剪成片"}
    clip_index = max(0, int(body.get("clipIndex") or body.get("shotIndex") or 0))
    bounds = _shot_bounds(video, body.get("shots") or item.get("shots"), clip_index)
    if not bounds:
        return {"ok": False, "error": f"镜头 #{clip_index + 1} 不存在"}
    start, end = bounds
    target_dur = max(0.2, end - start)
    replacement_path = str(body.get("replacementPath") or body.get("candidatePath") or "").strip()
    replacement = Path(replacement_path).expanduser().resolve() if replacement_path else None
    if replacement_path and (not replacement or not replacement.is_file()):
        # 支持从云端库素材 id 解析
        asset = store.get_item("cloud_assets", replacement_path)
        media = str((asset or {}).get("mediaPath") or "")
        if media and Path(media).is_file():
            replacement = Path(media).resolve()
        else:
            return {"ok": False, "error": "候选素材不存在：" + replacement_path}

    voice_info = None
    new_text = str(body.get("newText") or "").strip()
    if new_text:
        from .voice_aligner import synthesize_line
        tid = f"microedit_{int(time.time() * 1000)}_{uuid.uuid4().hex[:4]}"
        voice_info = synthesize_line(
            new_text,
            DATA_DIR / "voice_tracks" / tid / f"clip_{clip_index + 1:03d}.mp3",
            voice=str(body.get("voice") or "zh-CN-XiaoxiaoNeural"),
        )
        target_dur = float(voice_info["clipDurationSec"])

    out_dir = REMIX_ROOT / "_microedit"
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = f"{int(time.time() * 1000)}_{uuid.uuid4().hex[:4]}"
    head = out_dir / f"micro_{stamp}_head.mp4"
    tail = out_dir / f"micro_{stamp}_tail.mp4"
    mid = out_dir / f"micro_{stamp}_mid.mp4"
    out = out_dir / f"micro_{stamp}_patched.mp4"

    ok_head = _cut_segment(video, head, 0.0, start) if start > 0.05 else True
    ok_tail = _cut_segment(video, tail, end, None) if end < _duration(video) - 0.05 else True
    ok_mid = _cut_segment(replacement or video, mid, 0.0, target_dur,
                          with_voice=(voice_info["audioPath"] if voice_info else None))
    if not (ok_head and ok_tail and ok_mid):
        for p in (head, tail, mid, out):
            p.unlink(missing_ok=True)
        return {"ok": False, "error": "局部重合成失败，请检查输入素材编码"}

    parts = [p for p, ok in ((head, ok_head), (mid, True), (tail, ok_tail)) if ok and p.is_file()]
    ok_final = _concat_many(parts, out)
    if voice_info:
        from .voice_aligner import mix_ducking
        mixed = out.with_name(out.stem + "_ducked.mp4")
        if mix_ducking(out, Path(voice_info["audioPath"]), mixed, ducking_db=float(body.get("duckingDb") or -11)):
            out = mixed
    for p in (head, tail, mid):
        p.unlink(missing_ok=True)
    if not ok_final:
        return {"ok": False, "error": "片段拼接失败"}
    from .preflight_qc import run_preflight
    qc = run_preflight({"videoPath": str(out), "hookText": new_text or str(body.get("hookText") or ""), "first3sCuts": 1})
    return {
        "ok": True,
        "clipIndex": clip_index,
        "replacedRange": {"startSec": round(start, 2), "endSec": round(end, 2)},
        "newDurationSec": round(target_dur, 2),
        "replacementUsed": str(replacement) if replacement else "",
        "voice": voice_info,
        "patchedPath": str(out),
        "patchedVideoUrl": f"/api/remix/file/_microedit/{out.name}",
        "deliveryMeta": qc["deliveryMeta"],
        "qcTotalScore": qc["qcTotalScore"],
    }


def _cut_segment(src: Path, out: Path, start: float, duration: float | None, with_voice: str | None = None) -> bool:
    if not FFMPEG:
        return False
    cmd = [FFMPEG, "-y", "-v", "error", "-i", str(src)]
    if with_voice and Path(with_voice).is_file():
        cmd += ["-i", str(with_voice)]
    fc = [f"[0:v]{_vfilter(start, duration)}[v]"]
    if with_voice and Path(with_voice).is_file():
        fc += [f"[1:a]aresample={SAMPLE_RATE},aformat=sample_fmts=fltp:channel_layouts=stereo,atrim=duration={max(0.1, duration or 3):.3f},asetpts=PTS-STARTPTS[a]"]
    elif _has_audio(src):
        fc += [f"[0:a]{_afilter(start, duration)}[a]"]
    else:
        fc += [f"anullsrc=r={SAMPLE_RATE}:cl=stereo,atrim=duration={max(0.1, duration or 3):.3f},asetpts=PTS-STARTPTS[a]"]
    cmd += ["-filter_complex", ";".join(fc), "-map", "[v]", "-map", "[a]", "-c:v", "libx264",
            "-preset", "ultrafast", "-crf", "23", "-c:a", "aac", "-b:a", "128k", "-ar", str(SAMPLE_RATE), str(out)]
    try:
        proc = run_media(cmd, capture_output=True, text=True, timeout=180)
    except (OSError, subprocess.SubprocessError):
        return False
    return proc.returncode == 0 and out.is_file()


def _concat_many(parts: list[Path], out: Path) -> bool:
    if not parts or not FFMPEG:
        return False
    lst = out.with_suffix(".concat.txt")
    lst.write_text("".join(f"file '{str(p)}'\n" for p in parts), encoding="utf-8")
    try:
        proc = run_media(
            [FFMPEG, "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(lst),
             "-c:v", "libx264", "-preset", "ultrafast", "-crf", "23", "-c:a", "aac", "-b:a", "128k",
             "-ar", str(SAMPLE_RATE), "-movflags", "+faststart", str(out)],
            capture_output=True,
            text=True,
            timeout=240,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    lst.unlink(missing_ok=True)
    return proc.returncode == 0 and out.is_file()


def _collect_hook_candidates(body: dict, lock_sec: float) -> list[dict[str, Any]]:
    """从显式 hooks 或本地爆点库/热点库自动匹配前 3 秒钩子片段。"""
    hooks = body.get("hooks") or []
    out = []
    for h in hooks:
        if not isinstance(h, dict):
            continue
        p = h.get("path") or h.get("videoPath") or ""
        if p and Path(str(p)).is_file():
            out.append({"path": str(Path(str(p)).resolve()), "category": str(h.get("category") or "痛点反问"), "text": str(h.get("text") or "")})
    if out:
        return out[:5]
    # 自动匹配：从云端库/热点库已缓存本地素材中取不同首镜类型的代表片段
    seen_types = set()
    for item in store.list_items("cloud_assets") + store.list_items("hot_radar"):
        if not isinstance(item, dict):
            continue
        media = str(item.get("mediaPath") or "")
        if not media or not Path(media).is_file() or Path(media).suffix.lower() not in (".mp4", ".mov"):
            continue
        cat = str(item.get("firstShotHookType") or item.get("videoCategory") or "热点钩子")
        if cat in seen_types:
            continue
        seen_types.add(cat)
        out.append({"path": str(Path(media).resolve()), "category": cat, "text": str(item.get("title") or "")})
        if len(out) >= 4:
            break
    if not out:
        # 兜底：使用拆片任务池中已有源视频的多个片段作为候选钩子
        jobs_dir = DATA_DIR.parent.parent / "rea-video-web" / "jobs"
        if jobs_dir.is_dir():
            for p in sorted(jobs_dir.glob("*/source.mp4"))[:4]:
                out.append({"path": str(p), "category": "热点快切", "text": p.parent.name})
    return out[:5]


def head_swap_fission(body: dict | None = None) -> dict[str, Any]:
    """锁后段·换前3秒批量裂变：3~5 条新片，每条自动运行投前质检并标注钩子类别。"""
    body = body if isinstance(body, dict) else {}
    mother, item = _resolve_remix_video(body)
    if not mother:
        return {"ok": False, "error": "未找到高转化母片"}
    lock_sec = round(max(1.0, min(5.0, float(body.get("lockSec") or 3.0))), 2)
    dur = _duration(mother)
    if dur <= lock_sec + 0.5:
        return {"ok": False, "error": f"母片时长 {dur:.1f}s 不足以锁定后段 {lock_sec}s"}
    hooks = _collect_hook_candidates(body, lock_sec)
    if not hooks:
        return {"ok": False, "error": "没有可用的前 3 秒钩子片段"}
    stamp = f"{int(time.time())}_{uuid.uuid4().hex[:4]}"
    out_dir = FISSION_DIR / stamp
    out_dir.mkdir(parents=True, exist_ok=True)
    variants = []
    for idx, hook in enumerate(hooks[:5], 1):
        out = out_dir / f"head_swap_{idx:02d}.mp4"
        ok = _concat_two(Path(hook["path"]), mother, out, first_end=lock_sec, second_start=lock_sec)
        if not ok:
            continue
        from .preflight_qc import run_preflight
        qc = run_preflight({
            "videoPath": str(out),
            "hookText": hook.get("text") or "",
            "first3sCuts": 1,
            "title": hook.get("category", "换头钩子"),
        })
        variants.append({
            "index": idx,
            "name": out.name,
            "mp4": out.name,
            "videoUrl": f"/api/export/fission-file/{stamp}/{out.name}",
            "path": str(out),
            "hookCategory": hook.get("category") or "换头钩子",
            "hookSource": hook.get("path"),
            "lockSec": lock_sec,
            "qcTotalScore": qc["qcTotalScore"],
            "readyToLaunch": qc["readyToLaunch"],
            "deliveryMeta": qc["deliveryMeta"],
        })
    record = store.upsert_item("head_swap_fissions", {
        "motherPath": str(mother), "lockSec": lock_sec, "variants": variants, "createdAt": now_iso(),
    }, prefix="fiss")
    return {
        "ok": bool(variants),
        "fissionId": record.get("id"),
        "motherVideo": str(mother),
        "lockSec": lock_sec,
        "strategy": f"锁死 {lock_sec:.1f}s~结尾核心演示与逼单段，仅替换前 {lock_sec:.1f}s 钩子",
        "variantCount": len(variants),
        "variants": variants,
    }
