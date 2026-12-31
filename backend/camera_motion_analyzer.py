"""切镜节奏与运镜量化：基于 ffprobe + ffmpeg scdet + 首/中/尾帧投影分析。

吸收 clipy-recorder/video-to-markdown (Apache-2.0, L2/L3) 的时间戳关键帧
与结构化五维分镜组装协议；纯本地 FFmpeg，无外部模型依赖。
"""
from __future__ import annotations

import json
import math
import re
import subprocess
from pathlib import Path
from typing import Any

from .audio_stem_analyzer import ANALYSIS_DIR
from .config import DATA_DIR
from .edit_media import FFMPEG, FFPROBE, probe
from .media_runtime import run as run_media

FRAME_W = 128
MAX_SHOTS = 40


def _detect_cuts(video: Path) -> list[float]:
    """ffmpeg scdet 提取真实切镜点（0.1s 精度）。"""
    if not FFMPEG:
        return []
    try:
        proc = run_media(
            [FFMPEG, "-hide_banner", "-i", str(video), "-vf", "scdet=threshold=10", "-an", "-f", "null", "-"],
            capture_output=True,
            text=True,
            timeout=120,
        )
    except (OSError, subprocess.SubprocessError):
        return []
    cuts = []
    for m in re.finditer(r"lavfi\.scd\.time:\s*([\d.]+)", proc.stderr):
        t = round(float(m.group(1)), 1)
        if t > 0.1 and (not cuts or t - cuts[-1] >= 0.25):
            cuts.append(t)
    return cuts


def _frame_gray(video: Path, t: float) -> bytes | None:
    if not FFMPEG:
        return None
    try:
        proc = run_media(
            [FFMPEG, "-v", "error", "-ss", f"{max(0.0, t):.3f}", "-i", str(video), "-frames:v", "1",
             "-vf", f"scale={FRAME_W}:-2,format=gray", "-f", "rawvideo", "pipe:1"],
            capture_output=True,
            timeout=30,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode:
        return None
    # 统一到 128x228 便于投影
    return proc.stdout[: FRAME_W * 228] or None


def _dims(frame: bytes) -> tuple[int, int]:
    return FRAME_W, max(1, len(frame) // FRAME_W)


def _proj(frame: bytes, axis: str) -> list[float]:
    w, h = _dims(frame)
    if axis == "col":
        return [sum(frame[y * w + x] for y in range(h)) / max(1, h) for x in range(w)]
    return [sum(frame[y * w + x] for x in range(w)) / max(1, w) for y in range(h)]


def _best_shift(a: list[float], b: list[float], max_shift: int = 10) -> tuple[int, float]:
    """在 [-max_shift, max_shift] 内找 b 相对 a 的最佳平移（最小 L1）。"""
    best_s, best_err = 0, float("inf")
    n = min(len(a), len(b))
    for s in range(-max_shift, max_shift + 1):
        err = 0.0
        cnt = 0
        for i in range(max(0, -s), min(n, n - s)):
            err += abs(a[i] - b[i + s])
            cnt += 1
        if cnt:
            err /= cnt
            if err < best_err:
                best_err, best_s = err, s
    return best_s, round(best_err, 2)


def _spread(frame: bytes) -> float:
    """像素亮度相对中心的二阶矩，用于估算主体放大/缩小趋势。"""
    w, h = _dims(frame)
    cx, cy = w / 2.0, h / 2.0
    total = 0.0
    weight = 0.0
    step = 2
    for y in range(0, h, step):
        for x in range(0, w, step):
            v = frame[y * w + x]
            wt = v / 255.0
            total += wt * ((x - cx) ** 2 + (y - cy) ** 2)
            weight += wt
    return math.sqrt(total / max(weight, 1e-6))


def _center_ratio(frame: bytes) -> float:
    """中心 40% 区域梯度和与全图梯度和之比，辅助判断景别与推拉。"""
    w, h = _dims(frame)
    x0, x1 = int(w * 0.3), int(w * 0.7)
    y0, y1 = int(h * 0.3), int(h * 0.7)
    center = edge = 0.0
    for y in range(1, h - 1):
        for x in range(1, w - 1):
            g = abs(frame[y * w + x + 1] - frame[y * w + x - 1]) + abs(frame[(y + 1) * w + x] - frame[(y - 1) * w + x])
            if x0 <= x <= x1 and y0 <= y <= y1:
                center += g
            else:
                edge += g
    return round(center / max(center + edge, 1e-6), 3)


def _classify_scale(frame: bytes, center_ratio: float, hint: str = "") -> str:
    """依据参考分镜提示或中心细节密度判断景别。"""
    hint = str(hint or "").strip()
    for key, label in (
        ("微距", "微距细节"), ("特写", "特写"), ("近景", "近景"), ("中景", "中景"), ("全景", "全景"), ("远景", "全景"),
    ):
        if key in hint:
            return label
    if center_ratio >= 0.58:
        return "特写"
    if center_ratio >= 0.46:
        return "近景"
    if center_ratio >= 0.36:
        return "中景"
    return "全景"


def _classify_motion(zoom_ratio: float, pan_px: int, tilt_px: int, jitter: float, spread_delta: float) -> str:
    if jitter > 9.0 and abs(zoom_ratio - 1.0) < 0.06 and abs(pan_px) < 4 and abs(tilt_px) < 4:
        return "手持微晃"
    if abs(zoom_ratio - 1.0) >= 0.045 and abs(zoom_ratio - 1.0) >= max(abs(pan_px), abs(tilt_px)) / 20.0:
        return "慢推(Zoom-in)" if zoom_ratio > 1.0 else "慢拉(Zoom-out)"
    if abs(pan_px) >= 3 and abs(pan_px) >= abs(tilt_px) * 1.3:
        return "横摇(Pan)"
    if abs(tilt_px) >= 3:
        return "纵移(Tilt)"
    if 0.02 < abs(spread_delta) < 0.045 and (abs(pan_px) >= 2 or abs(tilt_px) >= 2):
        return "2.5D景深推拉"
    return "固定机位"


def _shot_hints(job_id: str) -> list[str]:
    if not job_id:
        return []
    try:
        from .storyboard import build_director_breakdown
        bd = build_director_breakdown(job_id) or {}
        return [str(s.get("cameraNote") or "") + " " + str(s.get("visualDesc") or "") for s in bd.get("shots") or []]
    except Exception:
        return []


def analyze_camera_motion(
    source: str | Path,
    *,
    job_id: str = "",
    cut_points: list[float] | None = None,
) -> dict[str, Any]:
    """返回逐镜量化参数与节奏摘要。"""
    video = Path(str(source)).expanduser().resolve()
    if not video.is_file():
        return {"shots": [], "cutPoints": [], "pacingSummary": {"totalShots": 0, "avgShotSec": 0.0, "first3sCuts": 0, "rhythmTag": "无素材"}}
    info = probe(video)
    duration = float(info.get("duration") or 0.0)
    cuts = sorted(set(float(c) for c in (cut_points if cut_points is not None else _detect_cuts(video)) if 0 < c < duration))
    if len(cuts) > MAX_SHOTS:
        cuts = cuts[:MAX_SHOTS]
    bounds = [0.0] + cuts + [round(duration, 2)]
    hints = _shot_hints(job_id)

    shots: list[dict[str, Any]] = []
    for idx in range(len(bounds) - 1):
        s, e = round(bounds[idx], 1), round(bounds[idx + 1], 1)
        seg = max(0.1, e - s)
        mid = s + seg / 2.0
        f0 = _frame_gray(video, s + min(0.1, seg * 0.15))
        f1 = _frame_gray(video, mid)
        f2 = _frame_gray(video, max(s, e - min(0.15, seg * 0.2)))
        if not (f0 and f1 and f2):
            continue
        pan_a, err_a = _best_shift(_proj(f0, "col"), _proj(f1, "col"))
        pan_b, _ = _best_shift(_proj(f1, "col"), _proj(f2, "col"))
        tilt_a, _ = _best_shift(_proj(f0, "row"), _proj(f1, "row"))
        tilt_b, _ = _best_shift(_proj(f1, "row"), _proj(f2, "row"))
        pan_px = int(round((pan_a + pan_b) / 2.0))
        tilt_px = int(round((tilt_a + tilt_b) / 2.0))
        spread0, spread2 = _spread(f0), _spread(f2)
        zoom_ratio = round(max(0.85, min(1.2, spread2 / max(spread0, 1e-6))), 3)
        spread_delta = round(spread2 - spread0, 3)
        center_ratio = _center_ratio(f1)
        jitter = round(err_a + abs(pan_a - pan_b) * 0.8 + abs(tilt_a - tilt_b) * 0.8, 2)
        motion = _classify_motion(zoom_ratio, pan_px, tilt_px, jitter, spread_delta)
        scale = _classify_scale(f1, center_ratio, hints[idx] if idx < len(hints) else "")
        shots.append({
            "shotIndex": idx + 1,
            "startSec": s,
            "endSec": e,
            "durationSec": round(seg, 1),
            "shotScale": scale,
            "cameraMotion": motion,
            "zoomRatio": zoom_ratio,
            "panPx": pan_px,
            "tiltPx": tilt_px,
            "jitter": jitter,
            "centerDetailRatio": center_ratio,
            "motionPrompt": _motion_prompt(scale, motion, zoom_ratio),
        })

    total_shots = len(shots)
    avg_shot = round(sum(s["durationSec"] for s in shots) / total_shots, 1) if total_shots else 0.0
    first3 = sum(1 for c in cuts if c <= 3.0)
    if avg_shot and avg_shot <= 1.8:
        rhythm = "快切高密（强卡点）"
    elif avg_shot and avg_shot <= 3.2:
        rhythm = "中速卡点（信息密度高）"
    elif avg_shot:
        rhythm = "稳节奏叙事（单镜留存）"
    else:
        rhythm = "无镜头数据"
    return {
        "shots": shots,
        "cutPoints": cuts,
        "pacingSummary": {
            "totalShots": total_shots,
            "avgShotSec": avg_shot,
            "first3sCuts": first3,
            "rhythmTag": rhythm,
        },
    }


def build_five_dim_pack(job_id: str) -> dict[str, Any]:
    """组合声景画像 + 运镜量化 + 反推包台词，产出五维分镜表与诊断卡。"""
    from .audio_stem_analyzer import analyze_soundscape
    from .rea_adapter import _jobs_dir, resolve_safe_asset
    from .reverse_prompt import get_or_build_reverse_pack

    job_id = str(job_id or "").strip()
    pack = get_or_build_reverse_pack(job_id) if job_id else None
    video = _jobs_dir() / job_id / "source.mp4"
    if not video.is_file() and pack:
        for rel in (str(pack.get("displayName") or ""), "source.mp4"):
            found = resolve_safe_asset(job_id, rel)
            if found:
                video = found
                break
    if not video.is_file():
        raise FileNotFoundError(f"未找到拆片任务 {job_id} 的源视频")

    camera = analyze_camera_motion(video, job_id=job_id)
    soundscape = analyze_soundscape(video, job_id=job_id, cut_points=camera["cutPoints"])
    rows = ((pack or {}).get("scriptDetail") or {}).get("rows") or []
    duck = soundscape["bgmProfile"]["recommendedDuckingDb"]
    bgm_has = soundscape["bgmProfile"]["hasContinuousBgm"]
    lufs = soundscape["bgmProfile"]["avgLufs"]
    vocal_segs = soundscape["vocalSegments"]
    sfx_cues = soundscape["sfxCuePoints"]

    five_dim_shots = []
    for shot in camera["shots"]:
        s, e = shot["startSec"], shot["endSec"]
        matched = [r for r in rows if isinstance(r, dict) and float(r.get("start") or 0) < e and float(r.get("end") or 0) > s]
        if not matched:
            matched = [r for r in rows if isinstance(r, dict) and abs(float(r.get("start") or 0) - s) <= 0.6]
        voice = " / ".join(str(r.get("voiceover") or "").strip() for r in matched if str(r.get("voiceover") or "").strip())
        visual = " / ".join(str(r.get("actionDesc") or "").strip() for r in matched if str(r.get("actionDesc") or "").strip())
        overlay = " / ".join(str(r.get("overlay") or "").strip() for r in matched if str(r.get("overlay") or "").strip())
        seg_vocals = [v for v in vocal_segs if float(v.get("start") or 0) < e and float(v.get("end") or 0) > s]
        seg_sfx = [c for c in sfx_cues if s <= float(c.get("timeSec") or 0) <= e]
        sfx_text = "、".join(f"{c['timeSec']:.1f}s {c['matchedEvent']}({c['intensityDb']}dB)" for c in seg_sfx) or "无显著卡点音"
        bgm_text = f"连贯底乐（全片 {lufs} LUFS）" if bgm_has else "无连贯底乐/氛围垫乐"
        vocal_text = f"人声 {seg_vocals[0]['start']:.1f}~{seg_vocals[-1]['end']:.1f}s" if seg_vocals else "无人声"
        if voice:
            voice = f"{voice}（气口停顿 0.15s）"
        five_dim_shots.append({
            "shotIndex": shot["shotIndex"],
            "dimension1Timeline": f"{s:.1f}s – {e:.1f}s（{shot['durationSec']:.1f}s）",
            "dimension2Camera": shot["motionPrompt"],
            "dimension3Subject": visual or overlay or (pack or {}).get("displayName") or "画面主体",
            "dimension4Dialogue": voice or "无口播（留气口）",
            "dimension5Soundscape": {
                "bgm": bgm_text,
                "sfx": sfx_text,
                "duckingDb": duck if seg_vocals else 0.0,
                "vocal": vocal_text if seg_vocals else "无人声",
            },
        })

    pacing = camera["pacingSummary"]
    first3 = pacing["first3sCuts"]
    diagnosis = (
        f"前 3 秒 {first3} 次切镜，{pacing['rhythmTag']}，全片 {pacing['totalShots']} 镜 / 均镜 {pacing['avgShotSec']}s；"
        + soundscape["replicationAdvice"]
    )
    return {
        "ok": True,
        "jobId": job_id,
        "sourceVideo": str(video),
        "soundscapeProfile": soundscape,
        "cameraAnalysis": camera,
        "pacingSummary": pacing,
        "fiveDimShots": five_dim_shots,
        "diagnosis": diagnosis,
    }


def get_or_build_five_dim(job_id: str) -> dict[str, Any]:
    """带本地缓存的五维分析，供拆解反推与爆款升级自动挂载。"""
    cache = ANALYSIS_DIR / "packs" / f"{job_id}.json"
    if cache.is_file():
        try:
            data = json.loads(cache.read_text(encoding="utf-8"))
            if data.get("ok") and data.get("fiveDimShots"):
                return data
        except Exception:
            pass
    data = build_five_dim_pack(job_id)
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return data


def _motion_prompt(scale: str, motion: str, zoom_ratio: float) -> str:
    if motion == "慢推(Zoom-in)":
        return f"{scale} · 缓慢推进，起止缩放 1.00→{zoom_ratio:.2f}x，主体逐步聚焦"
    if motion == "慢拉(Zoom-out)":
        return f"{scale} · 缓慢拉远，起止缩放 1.00→{zoom_ratio:.2f}x，逐步交代环境"
    if motion == "横摇(Pan)":
        return f"{scale} · 水平匀速横摇，保持主体水平居中"
    if motion == "纵移(Tilt)":
        return f"{scale} · 纵向平稳移镜，跟随主体高度"
    if motion == "手持微晃":
        return f"{scale} · 轻微手持呼吸感，幅度控制在 2% 内"
    if motion == "2.5D景深推拉":
        return f"{scale} · 2.5D 景深微推，前景虚化过渡"
    return f"{scale} · 固定机位稳定构图"
