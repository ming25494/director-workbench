"""Local Whisper.cpp ASR helper for speech-safe sentence-boundary cutting and Chinese slot classification."""
from __future__ import annotations

import array
import json
import math
import re
import shutil
import tempfile
import wave
from pathlib import Path

from .config import DATA_DIR
from .media_runtime import run as run_process

MODEL_PATH = DATA_DIR / "models" / "ggml-base.bin"
WHISPER_BIN = next((p for p in ("/Users/a11/b/bin/whisper-cli", shutil.which("whisper-cli")) if p and Path(p).is_file()), "")
FFMPEG = next((p for p in ("/Users/a11/b/bin/ffmpeg", shutil.which("ffmpeg")) if p and Path(p).is_file()), "")

PUNCT_PROMPT = "以下是普通话句子，请准确添加标点符号。"
_TERMINAL_PUNCT = set("。？！?!…")
_FILLER_TAIL = set("啊呀哇哦呢嘛吧嗯唉哎")
_WORD_RE = re.compile(r"[\u4e00-\u9fffA-Za-z0-9]+")

_CTA_KW = ("直播间", "小黄车", "点击下方", "下单", "拍一单", "立即购买", "戳链接", "左下角", "右上角", "抢购", "领券", "福利价", "快去拍", "开播", "库存不多", "快来看看")
_HOOK_KW = ("千万别", "别再", "你知道", "注意看", "吓一跳", "后悔没早点", "真的绝了", "到底值不值")
_PAIN_KW = ("发霉", "生锈", "发黑", "容易坏", "麻烦", "难洗", "油腻", "打滑", "烫手", "掉漆", "滋生细菌", "异味")
_CONTRAST_KW = ("普通", "传统", "对比", "以前", "之前", "区别", "比起来", "完胜")
_SCENE_KW = ("厨房", "餐桌", "家里", "吃饭", "火锅", "聚餐", "送礼", "每天", "平时", "一家人")


def is_available() -> bool:
    return bool(WHISPER_BIN and FFMPEG and MODEL_PATH.is_file() and MODEL_PATH.stat().st_size > 1_000_000)


def _norm_text(text: str) -> str:
    return "".join(_WORD_RE.findall(str(text or ""))).lower()


def _is_hallucination_loop(segs: list[dict]) -> bool:
    """Detect repeated Whisper hallucination loops typical of pure-BGM or silent audio."""
    normed = [_norm_text(seg.get("text") or "") for seg in segs]
    normed = [t for t in normed if t]
    if not normed:
        return True
    if len(normed) >= 4 and len(set(normed)) / len(normed) < 0.45:
        return True
    run = 1
    for i in range(1, len(normed)):
        if normed[i] == normed[i - 1]:
            run += 1
            if run >= 3:
                return True
        else:
            run = 1
    return False


def _snap_to_energy_valley(wav_path: Path, target_sec: float, back: float = 0.18, forward: float = 0.18) -> float:
    """Snap a candidate cut timestamp to the nearest quiet 40ms acoustic valley around it."""
    try:
        with wave.open(str(wav_path), "rb") as wf:
            if wf.getnchannels() != 1 or wf.getsampwidth() != 2:
                return target_sec
            sr = wf.getframerate()
            nframes = wf.getnframes()
            win_start = max(0, int((target_sec - back) * sr))
            win_end = min(nframes, int((target_sec + forward) * sr))
            if win_end - win_start < int(0.08 * sr):
                return target_sec
            wf.setpos(win_start)
            raw = wf.readframes(win_end - win_start)
        samples = array.array("h")
        samples.frombytes(raw)
        if not samples:
            return target_sec
        frame = max(1, int(0.02 * sr))
        hop = max(1, int(0.01 * sr))
        energies: list[tuple[float, float]] = []
        for idx in range(0, len(samples) - frame * 2 + 1, hop):
            chunk = samples[idx : idx + frame * 2]
            rms = math.sqrt(sum(v * v for v in chunk) / len(chunk))
            mid_sec = (win_start + idx + frame) / sr
            energies.append((rms, mid_sec))
        if not energies:
            return target_sec
        peak_rms = max(e[0] for e in energies)
        if peak_rms <= 0:
            return target_sec
        # Prefer valleys close to target_sec so a slightly quieter consonant gap
        # further away cannot jump across the first syllable of the next sentence.
        min_rms, min_sec = min(
            energies,
            key=lambda e: e[0] + abs(e[1] - target_sec) * peak_rms * 0.35,
        )
        if min_rms < peak_rms * 0.45:
            return round(min_sec, 2)
    except Exception:
        pass
    return target_sec


def _parse_full_segments(data: dict) -> list[dict]:
    rows: list[dict] = []
    for seg in data.get("transcription") or []:
        offs = seg.get("offsets") or {}
        start = max(0.0, float(offs.get("from") or 0) / 1000.0)
        end = max(start, float(offs.get("to") or 0) / 1000.0)
        text = str(seg.get("text") or "").strip()
        if not text:
            continue
        tokens: list[dict] = []
        for tk in seg.get("tokens") or []:
            tk_text = str(tk.get("text") or "")
            if tk_text.startswith("[") and tk_text.endswith("]"):
                continue
            tk_offs = tk.get("offsets") or {}
            tk_start = max(start, float(tk_offs.get("from") or 0) / 1000.0)
            tk_end = max(tk_start, float(tk_offs.get("to") or 0) / 1000.0)
            tokens.append({
                "text": tk_text,
                "start": round(tk_start, 3),
                "end": round(tk_end, 3),
                "p": float(tk.get("p") or 0.0),
            })
        rows.append({"start": round(start, 3), "end": round(end, 3), "text": text, "tokens": tokens})
    return rows


def _extract_candidates(segs: list[dict], total: float) -> list[tuple[float, str]]:
    """Extract speech-safe cut candidates from terminal punctuation tokens and real inter-segment gaps."""
    candidates: list[tuple[float, str]] = []
    for s_idx, seg in enumerate(segs):
        toks = seg.get("tokens") or []
        buf = ""
        last_real_idx = -1
        for i in range(len(toks) - 1, -1, -1):
            if toks[i]["text"].strip():
                last_real_idx = i
                break
        for i, tk in enumerate(toks):
            t = tk["text"]
            if any(ch in _TERMINAL_PUNCT for ch in t):
                prob = float(tk.get("p") or 0.0)
                is_seg_end = i == last_real_idx
                norm_buf = _norm_text(buf)
                # Filter flaky low-confidence mid-segment marks and short filler exclamations (e.g. "很多人啊!").
                if prob < (0.12 if is_seg_end else 0.40):
                    buf = ""
                    continue
                if len(norm_buf) <= 4 and norm_buf and norm_buf[-1] in _FILLER_TAIL and prob < 0.65:
                    buf = ""
                    continue
                cut_t = float(tk["end"])
                if 0.5 < cut_t < total - 0.5:
                    candidates.append((round(cut_t, 2), "punct"))
                buf = ""
            else:
                buf += t
        # Fallback for unpunctuated turns: real Whisper-detected silence gap between segments.
        if s_idx + 1 < len(segs):
            gap = float(segs[s_idx + 1]["start"]) - float(seg["end"])
            if gap >= 0.25:
                cut_t = float(segs[s_idx + 1]["start"]) - min(0.08, gap * 0.2)
                if 0.5 < cut_t < total - 0.5:
                    candidates.append((round(cut_t, 2), "gap"))
    candidates.sort(key=lambda x: x[0])
    return candidates


def _select_cut_points(
    candidates: list[tuple[float, str]],
    total: float,
    min_len: float = 2.2,
    snap_fn=None,
) -> list[float]:
    pts: list[float] = []
    last = 0.0
    for raw_t, kind in candidates:
        t = snap_fn(raw_t) if (snap_fn and kind == "punct") else raw_t
        t = round(float(t), 2)
        if t - last >= min_len and t < total - 0.5:
            pts.append(t)
            last = t
    return pts


def _run_whisper_full(media_path: Path, wav_path: Path, prefix: Path, language: str = "zh", timeout: int = 120) -> list[dict]:
    p = run_process(
        [FFMPEG, "-y", "-i", str(media_path), "-vn", "-ar", "16000", "-ac", "1", "-c:a", "pcm_s16le", str(wav_path)],
        capture_output=True, text=True, timeout=60,
    )
    if p.returncode or not wav_path.is_file():
        return []
    w = run_process(
        [
            WHISPER_BIN, "-m", str(MODEL_PATH), "-l", language, "-sns",
            "--prompt", PUNCT_PROMPT, "-ojf", "-of", str(prefix), "-np", str(wav_path),
        ],
        capture_output=True, text=True, timeout=timeout,
    )
    json_path = Path(str(prefix) + ".json")
    if w.returncode or not json_path.is_file():
        return []
    data = json.loads(json_path.read_text(encoding="utf-8", errors="replace"))
    return _parse_full_segments(data)


def analyze_speech(media_path: Path, total: float, language: str = "zh", min_len: float = 2.2, timeout: int = 120) -> dict:
    """Analyze speech and return sentence-safe cut points without blindly cutting mid-sentence.

    Returns:
      {
        "has_speech": bool,       # False if unavailable, silent, or BGM hallucination loop
        "hallucinated": bool,
        "cut_points": list[float],
        "segments": list[dict],   # stripped of token arrays
      }
    """
    empty = {"has_speech": False, "hallucinated": False, "cut_points": [], "segments": []}
    if not is_available() or not Path(media_path).is_file() or total <= 0.5:
        return empty
    with tempfile.TemporaryDirectory(prefix="asr_") as tmp:
        wav = Path(tmp) / "audio16k.wav"
        prefix = Path(tmp) / "out"
        segs = _run_whisper_full(Path(media_path), wav, prefix, language=language, timeout=timeout)
        if not segs:
            return empty
        if _is_hallucination_loop(segs):
            return {"has_speech": False, "hallucinated": True, "cut_points": [], "segments": []}
        candidates = _extract_candidates(segs, total)
        cut_points = _select_cut_points(
            candidates,
            total,
            min_len=min_len,
            snap_fn=lambda t: _snap_to_energy_valley(wav, t),
        )
        slim = [{"start": s["start"], "end": s["end"], "text": s["text"]} for s in segs]
        return {"has_speech": True, "hallucinated": False, "cut_points": cut_points, "segments": slim}


def transcribe_segments(media_path: Path, language: str = "zh", timeout: int = 120) -> list[dict]:
    """Return [{'start': sec, 'end': sec, 'text': str}, ...] using local whisper-cli."""
    if not is_available() or not Path(media_path).is_file():
        return []
    with tempfile.TemporaryDirectory(prefix="asr_") as tmp:
        wav = Path(tmp) / "audio16k.wav"
        prefix = Path(tmp) / "out"
        segs = _run_whisper_full(Path(media_path), wav, prefix, language=language, timeout=timeout)
        if not segs or _is_hallucination_loop(segs):
            return []
        return [{"start": s["start"], "end": s["end"], "text": s["text"]} for s in segs]


def sentence_cut_points(media_path: Path, total: float, min_len: float = 2.2) -> list[float]:
    """Return natural sentence-end timestamps from local ASR so cuts never split a spoken sentence."""
    return analyze_speech(media_path, total, min_len=min_len)["cut_points"]


def classify_slot_by_text(text: str, default: str = "demo") -> str:
    s = str(text or "")
    if any(k in s for k in _CTA_KW):
        return "cta"
    if any(k in s for k in _HOOK_KW):
        return "hook"
    if any(k in s for k in _PAIN_KW):
        return "pain"
    if any(k in s for k in _CONTRAST_KW):
        return "contrast"
    if any(k in s for k in _SCENE_KW):
        return "scene"
    return default
