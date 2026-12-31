"""配音优先定长 + 词级字幕对齐 + BGM 自动闪避混音。

吸收 harry0703/MoneyPrinterTurbo (MIT, L1「audio_duration 反向决定镜头时长」)
与 rany2/edge-tts / ggml-org/whisper.cpp (L2 子进程隔离)。
edge-tts 未安装或断网时自动回退 macOS say + ffprobe 测长，极端情况生成静音轨兜底。
"""
from __future__ import annotations

import json
import math
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

from .config import DATA_DIR
from .edit_media import FFMPEG, FFPROBE, probe
from .media_runtime import run as run_media

VOICE_DIR = DATA_DIR / "voice_tracks"
DEFAULT_VOICE = "zh-CN-XiaoxiaoNeural"
DEFAULT_FALLBACK_VOICE = "Tingting"
BREATH_SEC = 0.15


def _duration(path: Path) -> float:
    try:
        return round(float(probe(path).get("duration") or 0.0), 3)
    except Exception:
        return 0.0


def _estimate_duration(text: str) -> float:
    n = len(re.sub(r"\s+", "", str(text or "")))
    return round(max(0.6, n / 4.5), 3)


def _make_silent_audio(path: Path, duration: float) -> bool:
    if not FFMPEG:
        return False
    try:
        proc = run_media(
            [FFMPEG, "-y", "-v", "error", "-f", "lavfi", "-i", f"anullsrc=channel_layout=stereo:sample_rate=44100",
             "-t", f"{max(0.3, duration):.3f}", "-c:a", "libmp3lame", str(path)],
            capture_output=True,
            timeout=40,
        )
        return proc.returncode == 0 and path.is_file()
    except (OSError, subprocess.SubprocessError):
        return False


def _srt_time(sec: float) -> str:
    ms = max(0, int(round(sec * 1000)))
    h, rem = divmod(ms, 3600000)
    m, rem = divmod(rem, 60000)
    s, ms = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def _write_srt(text: str, duration: float, path: Path) -> str:
    content = f"1\n{_srt_time(0.0)} --> {_srt_time(duration)}\n{text}\n"
    path.write_text(content, encoding="utf-8")
    return str(path)


def synthesize_line(
    text: str,
    out_path: Path,
    *,
    voice: str = DEFAULT_VOICE,
    rate: str = "+0%",
    fallback_voice: str = DEFAULT_FALLBACK_VOICE,
    fallback_rate: int = 210,
) -> dict[str, Any]:
    """逐句生成配音与 SRT，返回真实 audioDurationSec 与引擎来源。"""
    text = str(text or "").strip()
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    srt_path = out_path.with_suffix(".srt")
    engine = "edge_tts_l2"
    edge = shutil.which("edge-tts")
    ok = False
    if edge and text:
        try:
            proc = run_media(
                [edge, "--voice", voice, "--rate", rate, "--text", text,
                 "--write-media", str(out_path), "--write-subtitles", str(srt_path)],
                capture_output=True,
                text=True,
                timeout=35,
            )
            ok = proc.returncode == 0 and out_path.is_file() and out_path.stat().st_size > 100
        except (OSError, subprocess.SubprocessError):
            ok = False
    if not ok:
        engine = "say_offline"
        say = shutil.which("say")
        aiff = out_path.with_suffix(".aiff")
        if say and text:
            try:
                proc = run_media(
                    [say, "-v", fallback_voice, "-r", str(fallback_rate), "-o", str(aiff), text],
                    capture_output=True,
                    text=True,
                    timeout=60,
                )
                if proc.returncode == 0 and aiff.is_file():
                    conv = run_media(
                        [FFMPEG, "-y", "-v", "error", "-i", str(aiff), "-c:a", "libmp3lame", str(out_path)],
                        capture_output=True,
                        timeout=40,
                    )
                    ok = conv.returncode == 0 and out_path.is_file()
                    if aiff.is_file():
                        aiff.unlink(missing_ok=True)
            except (OSError, subprocess.SubprocessError):
                ok = False
    if not ok:
        engine = "silent_fallback"
        ok = _make_silent_audio(out_path, _estimate_duration(text))
    audio_duration = _duration(out_path) if ok else _estimate_duration(text)
    if not srt_path.is_file():
        _write_srt(text, audio_duration, srt_path)
    return {
        "text": text,
        "audioPath": str(out_path),
        "srtPath": str(srt_path),
        "engine": engine,
        "audioDurationSec": audio_duration,
        "clipDurationSec": round(audio_duration + BREATH_SEC, 3),
        "breathSec": BREATH_SEC,
    }


def plan_voice_locked_timing(
    lines: list[str],
    *,
    task_id: str = "",
    voice: str = DEFAULT_VOICE,
    rate: str = "+0%",
    fallback_voice: str = DEFAULT_FALLBACK_VOICE,
    fallback_rate: int = 210,
    breath: float = BREATH_SEC,
) -> dict[str, Any]:
    """逐句配音，以真实 audioDurationSec + 气口反向决定对应分镜裁剪长度。"""
    import time
    tid = task_id or f"voice_{int(time.time() * 1000)}"
    out_dir = VOICE_DIR / tid
    out_dir.mkdir(parents=True, exist_ok=True)
    items = []
    for idx, line in enumerate(lines or [], 1):
        info = synthesize_line(
            line,
            out_dir / f"line_{idx:03d}.mp3",
            voice=voice,
            rate=rate,
            fallback_voice=fallback_voice,
            fallback_rate=fallback_rate,
        )
        info["index"] = idx
        info["clipDurationSec"] = round(info["audioDurationSec"] + breath, 3)
        items.append(info)
    total = round(sum(i["clipDurationSec"] for i in items), 3)
    return {
        "ok": True,
        "taskId": tid,
        "voice": voice,
        "engine": items[-1]["engine"] if items else "no_lines",
        "breathSec": breath,
        "totalDurationSec": total,
        "lines": items,
        "shotDurations": [i["clipDurationSec"] for i in items],
        "srtCombined": _combine_srt(items),
    }


def _combine_srt(items: list[dict]) -> str:
    blocks = []
    offset = 0.0
    for i, item in enumerate(items, 1):
        dur = float(item.get("audioDurationSec") or 0.0)
        blocks.append(f"{i}\n{_srt_time(offset)} --> {_srt_time(offset + dur)}\n{item.get('text', '')}\n")
        offset += float(item.get("clipDurationSec") or dur + BREATH_SEC)
    return "\n".join(blocks)


def concat_clips_by_durations(
    clips: list[str | Path],
    durations: list[float],
    out_path: Path,
    *,
    width: int = 1080,
    height: int = 1920,
    fps: int = 30,
) -> bool:
    """按定长列表裁剪并拼接镜头切片（统一 9:16 / 30fps / 44100Hz）。"""
    clips = [Path(str(p)).expanduser().resolve() for p in clips if p and Path(str(p)).is_file()]
    if not clips or not FFMPEG:
        return False
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_list = out_path.with_suffix(".concat.txt")
    seg_files = []
    for idx, clip in enumerate(clips):
        want = max(0.2, float(durations[idx] if idx < len(durations) else 3.0))
        seg = out_path.parent / f"{out_path.stem}_seg_{idx:03d}.mp4"
        try:
            proc = run_media(
                [FFMPEG, "-y", "-v", "error", "-i", str(clip), "-t", f"{want:.3f}",
                 "-vf", f"scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height},fps={fps}",
                 "-ar", "44100", "-ac", "2", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "24",
                 "-c:a", "aac", "-b:a", "128k", str(seg)],
                capture_output=True,
                timeout=120,
            )
        except (OSError, subprocess.SubprocessError):
            return False
        if proc.returncode != 0 or not seg.is_file():
            return False
        seg_files.append(seg)
    tmp_list.write_text("".join(f"file '{str(p)}'\n" for p in seg_files), encoding="utf-8")
    try:
        proc = run_media(
            [FFMPEG, "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(tmp_list),
             "-c", "copy", "-movflags", "+faststart", str(out_path)],
            capture_output=True,
            timeout=120,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    for seg in seg_files:
        seg.unlink(missing_ok=True)
    tmp_list.unlink(missing_ok=True)
    return proc.returncode == 0 and out_path.is_file()


def mix_ducking(
    video_path: Path,
    voice_path: Path | None,
    out_path: Path,
    *,
    ducking_db: float = -11.0,
    target_lufs: float = -16.0,
) -> bool:
    """旁白 + BGM 自动闪避混音，统一响度至 -16 LUFS。"""
    video_path = Path(video_path)
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    if not FFMPEG or not video_path.is_file():
        return False
    cmd = [FFMPEG, "-y", "-v", "error", "-i", str(video_path)]
    if voice_path and Path(voice_path).is_file():
        cmd += ["-i", str(voice_path)]
        gain = 10 ** (ducking_db / 20.0)
        # 用旁白作为 sidechain 触发，压低伴奏
        fc = (
            f"[0:a]volume={gain:.3f}[bgm];"
            f"[1:a]asplit=2[vo][sc];"
            f"[bgm][sc]sidechaincompress=threshold=0.02:ratio=5:attack=20:release=250[ducked];"
            f"[vo][ducked]amix=inputs=2:duration=first:normalize=0,loudnorm=I={target_lufs}:TP=-1.5:LRA=11[a]"
        )
    else:
        fc = f"[0:a]loudnorm=I={target_lufs}:TP=-1.5:LRA=11[a]"
    cmd += ["-filter_complex", fc, "-map", "0:v:0", "-map", "[a]", "-c:v", "copy", "-c:a", "aac", "-b:a", "160k", "-shortest", str(out_path)]
    try:
        proc = run_media(cmd, capture_output=True, text=True, timeout=180)
    except (OSError, subprocess.SubprocessError):
        return False
    if proc.returncode == 0 and out_path.is_file():
        return True
    # 兜底：不做 sidechain，仅统一响度
    try:
        proc = run_media(
            [FFMPEG, "-y", "-v", "error", "-i", str(video_path), "-af", f"loudnorm=I={target_lufs}:TP=-1.5:LRA=11",
             "-c:v", "copy", "-c:a", "aac", str(out_path)],
            capture_output=True,
            timeout=120,
        )
        return proc.returncode == 0 and out_path.is_file()
    except (OSError, subprocess.SubprocessError):
        return False
