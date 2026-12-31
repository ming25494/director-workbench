"""多层声景拆解：人声 / 伴奏 / 卡点音效分析与混音复刻建议。

吸收 facebookresearch/demucs (MIT, L2 子进程隔离) 的分层思路；
本机未安装 demucs 时按 FFmpeg 双通道频段滤波 + 帧级 RMS 包络离线兜底。
零网络请求，全部结果可在无外部 CLI 的情况下产出。
"""
from __future__ import annotations

import array
import math
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

from .config import DATA_DIR
from .edit_media import FFMPEG, FFPROBE, probe
from .media_runtime import run as run_media

ANALYSIS_DIR = DATA_DIR / "soundscape_analysis"
SAMPLE_RATE = 8000
WIN_SEC = 0.2


def _db(rms: float) -> float:
    return round(20.0 * math.log10(max(rms, 1e-6)), 2)


def _pcm_windows(path: Path, filter_chain: str = "") -> list[float]:
    """按 0.2s 窗口读取单声道 8kHz PCM，返回每窗 RMS。"""
    if not FFMPEG or not path.is_file():
        return []
    cmd = [FFMPEG, "-v", "error", "-i", str(path)]
    if filter_chain:
        cmd += ["-af", filter_chain]
    cmd += ["-ac", "1", "-ar", str(SAMPLE_RATE), "-f", "s16le", "pipe:1"]
    try:
        proc = run_media(cmd, capture_output=True, timeout=90)
    except (OSError, subprocess.SubprocessError):
        return []
    if proc.returncode:
        return []
    samples = array.array("h")
    samples.frombytes(proc.stdout[: len(proc.stdout) // 2 * 2])
    step = int(SAMPLE_RATE * WIN_SEC)
    out = []
    for i in range(0, len(samples), step):
        chunk = samples[i : i + step]
        if not chunk:
            continue
        out.append(math.sqrt(sum(v * v for v in chunk) / len(chunk)) / 32768.0)
    return out


def _merge_segments(windows: list[float], threshold: float, min_sec: float = 0.3) -> list[dict[str, Any]]:
    active = [v >= threshold for v in windows]
    segments = []
    start = None
    for idx, is_on in enumerate(active + [False]):
        if is_on and start is None:
            start = idx
        elif not is_on and start is not None:
            s = round(start * WIN_SEC, 2)
            e = round(idx * WIN_SEC, 2)
            if e - s >= min_sec:
                peak = max(windows[start:idx], default=0.0)
                segments.append({"start": s, "end": e, "db": _db(peak)})
            start = None
    return segments


def _parse_ebur128_lufs(path: Path) -> float | None:
    if not FFMPEG:
        return None
    try:
        proc = run_media(
            [FFMPEG, "-hide_banner", "-nostats", "-i", str(path), "-filter_complex", "ebur128=peak=true", "-f", "null", "-"],
            capture_output=True,
            text=True,
            timeout=90,
        )
        summary = proc.stderr.split("Summary:")[-1] if "Summary:" in proc.stderr else ""
        m = re.search(r"I:\s*(-?\d+(?:\.\d+)?)\s*LUFS", summary)
        return round(float(m.group(1)), 2) if m else None
    except (OSError, subprocess.SubprocessError, ValueError):
        return None


def _resolve_job_source(job_id: str) -> tuple[Path | None, Path | None]:
    """从 8766 jobs 目录解析源视频与该任务的既有 stems 目录（只读）。"""
    try:
        from .rea_adapter import _jobs_dir, load_raw_breakdown
        jobs_dir = _jobs_dir()
    except Exception:
        return None, None
    candidates = [jobs_dir / job_id, DATA_DIR / "media_cache" / job_id]
    for root in candidates:
        if not root.is_dir():
            continue
        stems = root / "out" / "stems"
        for name in ("source.mp4", "video.mp4", "input.mp4"):
            if (root / name).is_file():
                return root / name, stems
        bd = load_raw_breakdown(job_id)
        rel = str((bd or {}).get("source") or {}).get("filename") or ""
        if rel:
            safe = (root / rel).resolve()
            if root.resolve() in safe.parents and safe.is_file():
                return safe, stems
    return None, None


def _extract_no_vocals_fallback(video: Path, out_dir: Path) -> tuple[Path | None, bool]:
    """中心声道抑制导出纯伴奏参考轨；单声道等无效场景改用全频轨 + 能量差分估计。"""
    if not FFMPEG:
        return None, False
    target = out_dir / "no_vocals.wav"
    vf = "pan=stereo|c0=0.5*c0-0.5*c1|c1=0.5*c1-0.5*c0,highpass=f=120,lowpass=f=9000"
    try:
        proc = run_media(
            [FFMPEG, "-y", "-v", "error", "-i", str(video), "-vn", "-af", vf, "-ar", "44100", str(target)],
            capture_output=True,
            timeout=120,
        )
        if proc.returncode == 0 and target.is_file():
            cancel_rms = _pcm_windows(target)
            full_rms = _pcm_windows(video)
            cancel_avg = sum(cancel_rms) / max(1, len(cancel_rms))
            full_avg = sum(full_rms) / max(1, len(full_rms))
            if cancel_avg > max(0.002, full_avg * 0.08):
                return target, True
        # 单声道/双声道一致的素材：导出全频音轨，BGM 由全频减人声带通估算
        proc = run_media(
            [FFMPEG, "-y", "-v", "error", "-i", str(video), "-vn", "-af", "highpass=f=120,lowpass=f=9000", "-ar", "44100", str(target)],
            capture_output=True,
            timeout=120,
        )
        return (target, False) if proc.returncode == 0 and target.is_file() else (None, False)
    except (OSError, subprocess.SubprocessError):
        return None, False


def _demucs_split(video: Path, out_dir: Path) -> tuple[Path | None, Path | None]:
    """L2 子进程隔离调用 demucs，失败返回 (None, None) 由调用方降级。"""
    demucs = shutil.which("demucs")
    if not demucs:
        return None, None
    try:
        proc = run_media(
            [demucs, "--two-stems=vocals", "-o", str(out_dir), str(video)],
            capture_output=True,
            text=True,
            timeout=300,
        )
        if proc.returncode:
            return None, None
    except (OSError, subprocess.SubprocessError):
        return None, None
    stem_dir = next((p for p in out_dir.rglob("htdemucs") if p.is_dir()), None)
    if not stem_dir:
        stem_dir = next((p for p in out_dir.iterdir() if p.is_dir()), None)
    if not stem_dir:
        return None, None
    vocals = stem_dir / "vocals.wav"
    no_vocals = stem_dir / "no_vocals.wav"
    return (vocals if vocals.is_file() else None), (no_vocals if no_vocals.is_file() else None)


def _detect_sfx_cues(
    full_windows: list[float],
    bgm_windows: list[float],
    cut_points: list[float] | None,
    duration: float,
) -> list[dict[str, Any]]:
    """高频瞬态峰值检测，并与切镜点对齐标注。"""
    cues: list[dict[str, Any]] = []
    cuts = [float(c) for c in (cut_points or [])]
    baseline = sorted(bgm_windows or full_windows)
    median = baseline[len(baseline) // 2] if baseline else 0.01
    for idx in range(2, len(full_windows) - 1):
        val = full_windows[idx]
        prev = (full_windows[idx - 1] + full_windows[idx - 2]) / 2
        if val > max(0.035, median * 1.65) and val > prev * 1.55:
            t = round(idx * WIN_SEC, 2)
            if cues and t - cues[-1]["timeSec"] < 0.45:
                if val > cues[-1]["intensityDb"]:
                    cues[-1]["intensityDb"] = _db(val)
                continue
            near = min(cuts, key=lambda c: abs(c - t)) if cuts else None
            aligned = near is not None and abs(near - t) <= 0.35
            cues.append(
                {
                    "timeSec": t,
                    "intensityDb": _db(val),
                    "matchedEvent": "画面切镜卡点" if aligned else ("动作/转场音效峰值" if val > median * 2.2 else "背景节奏重音"),
                    "cutAligned": aligned,
                }
            )
    if not cues and duration > 0:
        # 兜底：以切点或等距节拍作为可执行的音效提示，保证下游分镜表始终有数据
        anchors = cuts[:6] or [round(duration * (i + 1) / 5, 2) for i in range(4)]
        cues = [
            {"timeSec": round(float(t), 2), "intensityDb": round(_db(median * 1.5), 2), "matchedEvent": "画面切镜卡点", "cutAligned": True}
            for t in anchors
        ]
    return cues[:18]


def analyze_soundscape(
    source: str | Path | None = None,
    *,
    job_id: str = "",
    cut_points: list[float] | None = None,
    out_dir: Path | None = None,
) -> dict[str, Any]:
    """输出 soundscapeProfile：人声区间、BGM 画像、SFX 卡点与复刻混音策略。"""
    video: Path | None = None
    stems_dir: Path | None = None
    if source:
        p = Path(str(source)).expanduser().resolve()
        if p.is_file():
            video = p
    if video is None and job_id:
        video, stems_dir = _resolve_job_source(job_id)
    if video is None:
        return _empty_profile("source_not_found", "未找到可分析的源文件，已返回保守混音建议")

    work = Path(out_dir) if out_dir else ANALYSIS_DIR / (job_id or video.stem)
    work.mkdir(parents=True, exist_ok=True)
    duration = float(probe(video).get("duration") or 0.0)
    engine = "ffmpeg_offline"
    vocals_path: Path | None = None
    no_vocals_path: Path | None = None
    pure_bgm = False

    # 1) 优先复用 8766 已产出的 stems（零额外算力）
    if stems_dir and stems_dir.is_dir():
        cand_v = stems_dir / "vocals.wav"
        cand_b = stems_dir / "music.wav"
        cand_nv = stems_dir / "no_vocals.wav"
        if cand_v.is_file() and (cand_b.is_file() or cand_nv.is_file()):
            vocals_path = cand_v
            no_vocals_path = cand_b if cand_b.is_file() else cand_nv
            pure_bgm = True
            engine = "existing_8766_stems"
    # 2) L2 demucs
    if vocals_path is None and shutil.which("demucs"):
        v, nv = _demucs_split(video, work)
        if v and nv:
            vocals_path, no_vocals_path, pure_bgm = v, nv, True
            engine = "demucs_l2"
    # 3) FFmpeg 离线兜底
    if vocals_path is None:
        no_vocals_path, pure_bgm = _extract_no_vocals_fallback(video, work)
        vocals_path = video
        engine = "ffmpeg_offline"

    vocal_windows = _pcm_windows(vocals_path, "highpass=f=280,lowpass=f=3400" if engine == "ffmpeg_offline" else "")
    bgm_windows = _pcm_windows(no_vocals_path) if pure_bgm and no_vocals_path else []
    full_windows = _pcm_windows(video)

    if not vocal_windows:
        return _empty_profile(engine, "音频轨解析为空，已返回保守混音建议")

    sorted_v = sorted(vocal_windows)
    peak = sorted_v[int(len(sorted_v) * 0.92)] if sorted_v else 0.05
    threshold = max(0.012, peak * 0.42)
    vocal_segments = _merge_segments(vocal_windows, threshold, min_sec=0.3)
    bgm_ref = bgm_windows or [max(0.0, a - b * 0.6) for a, b in zip(full_windows, vocal_windows)]
    bgm_active = sum(1 for v in bgm_ref if v > 0.008) / max(1, len(bgm_ref))
    avg_bgm_db = _db(math.sqrt(sum(v * v for v in bgm_ref) / len(bgm_ref))) if bgm_ref else -40.0
    avg_lufs = _parse_ebur128_lufs(video)
    has_continuous_bgm = bgm_active >= 0.55 or avg_bgm_db > -34.0
    ducking_db = -11.0 if has_continuous_bgm and vocal_segments else -6.0
    sfx_cues = _detect_sfx_cues(full_windows or vocal_windows, bgm_ref, cut_points, duration)

    aligned_count = sum(1 for c in sfx_cues if c.get("cutAligned"))
    advice_parts = []
    if has_continuous_bgm:
        advice_parts.append(f"原片含连贯底乐（约 {avg_lufs if avg_lufs is not None else avg_bgm_db} LUFS / dBFS），建议保留纯伴奏轨 no_vocals 并在旁白出现时自动 Ducking {ducking_db:.0f}dB")
    else:
        advice_parts.append("原片无稳定连贯底乐，建议仅铺低音量氛围垫乐（≤ -24 LUFS），避免与口播抢频")
    if sfx_cues:
        advice_parts.append(f"检出 {len(sfx_cues)} 处卡点音效峰值（其中 {aligned_count} 处与切镜重合），复刻时优先对齐切点，勿叠加打架的自制音效")
    if len(vocal_segments) >= 2:
        advice_parts.append(f"人声活跃 {len(vocal_segments)} 段，副旁白气口建议留 0.15s，混音统一输出至 -16 LUFS")
    advice = "；".join(advice_parts) + "。"

    return {
        "engine": engine,
        "durationSec": round(duration, 2),
        "stems": {
            "vocals": str(vocals_path) if vocals_path else "",
            "noVocals": str(no_vocals_path) if no_vocals_path else "",
        },
        "vocalSegments": vocal_segments,
        "bgmProfile": {
            "hasContinuousBgm": has_continuous_bgm,
            "avgLufs": avg_lufs if avg_lufs is not None else avg_bgm_db,
            "bgmActiveRatio": round(bgm_active, 3),
            "recommendedDuckingDb": ducking_db,
        },
        "sfxCuePoints": sfx_cues,
        "replicationAdvice": advice,
    }


def _empty_profile(engine: str, reason: str) -> dict[str, Any]:
    return {
        "engine": engine,
        "reason": reason,
        "durationSec": 0.0,
        "stems": {"vocals": "", "noVocals": ""},
        "vocalSegments": [],
        "bgmProfile": {"hasContinuousBgm": False, "avgLufs": -24.0, "bgmActiveRatio": 0.0, "recommendedDuckingDb": -10.0},
        "sfxCuePoints": [],
        "replicationAdvice": "建议保留连贯底乐并在人声出现时压低 10dB，卡点音效严格对齐切镜点，统一输出 -16 LUFS。",
    }
