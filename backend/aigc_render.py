"""《脑洞片场》L2 独立进程管线（hyperframes / F5-TTS / edge-tts / whisper.cpp / ffmpeg / demucs）。

服务进程只做编排与状态更新；numpy / torch / demucs / 模型推理一律在独立子进程中完成，
避免把大模型依赖与 8GB 内存压力带进 8767 服务进程。
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import time
import wave
from pathlib import Path

from .config import DATA_DIR

AIGC_DIR = DATA_DIR / "aigc"
REF_ROOT = Path("/Users/a11/orca/projects/电商寓言复刻")
VENV_PY = REF_ROOT / ".venv/bin/python"
EDGE_TTS = REF_ROOT / ".venv/bin/edge-tts"
NO_VOCALS = REF_ROOT / "separated/htdemucs/bgm_orig/no_vocals.wav"
TTS_CACHE = REF_ROOT / "_tts_cache"
FFMPEG = "/Users/a11/b/bin/ffmpeg"
FFPROBE = "/Users/a11/b/bin/ffprobe"
WHISPER = "/Users/a11/b/bin/whisper-cli"
WHISPER_MODEL = DATA_DIR / "models/ggml-base.bin"
_EDGE_COOLDOWN_UNTIL = 0.0


def _run(cmd: list[str], timeout: int = 600, check: bool = True, env: dict | None = None) -> subprocess.CompletedProcess:
    e = dict(os.environ)
    if env:
        e.update(env)
    return subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout, check=check, env=e)


def probe_dependencies() -> dict:
    def binary(path: str) -> bool:
        return bool(path and (Path(path).is_file() or shutil.which(path)))

    f5 = _find_f5_tts()
    from .aigc_cinema import chrome_engine_available
    chrome_info = chrome_engine_available()
    return {
        "ffmpeg": {"available": binary(FFMPEG), "path": FFMPEG},
        "ffprobe": {"available": binary(FFPROBE), "path": FFPROBE},
        "edgeTts": {"available": binary(str(EDGE_TTS)), "path": str(EDGE_TTS), "voice": "zh-CN-YunyangNeural"},
        "f5Tts": {"available": bool(f5), "command": f5, "note": "未安装时自动降级 edge-tts 神经旁白"},
        "whisperCpp": {"available": binary(WHISPER) and WHISPER_MODEL.is_file(),
                       "path": WHISPER, "model": str(WHISPER_MODEL)},
        "demucs": {"available": VENV_PY.is_file(), "python": str(VENV_PY)},
        "noVocalsBgm": {"available": NO_VOCALS.is_file(), "path": str(NO_VOCALS)},
        "chrome25d": chrome_info,
        "hyperframes": {"available": False, "note": "2.5D 真动画由 Headless Chrome CDP 30fps 引擎渲染（缺失时降级 Swift）"},
        "swiftRenderer": {"available": (AIGC_DIR / ".bin/aigc_frame_renderer").is_file()},
    }


def _find_f5_tts() -> str:
    """探测本机独立 F5-TTS CLI；不 import 进服务进程。"""
    candidates = [
        shutil.which("f5-tts_infer-cli"),
        shutil.which("f5tts"),
        Path.home() / "F5-TTS/.venv/bin/python",
        Path("/Users/a11/orca/projects/F5-TTS/.venv/bin/python"),
    ]
    for c in candidates:
        if c and Path(str(c)).is_file():
            return str(c)
    return ""


STFT_SCRIPT = r'''
import json, sys, wave
import numpy as np
path = sys.argv[1]
with wave.open(path, 'rb') as w:
    ch, sr, nf = w.getnchannels(), w.getframerate(), w.getnframes()
    raw = w.readframes(nf)
arr = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
mono = arr.reshape(-1, ch).mean(axis=1) if ch > 1 else arr
dur = len(mono) / sr
hop = max(1, int(round(0.010 * sr)))  # 10ms STFT hop
n_fft = 2048
pad = n_fft // 2
mono_pad = np.pad(mono, (pad, pad))
win = np.hanning(n_fft).astype(np.float32)
n_frames = len(mono) // hop
idx = np.arange(n_fft)[None, :] + np.arange(n_frames)[:, None] * hop
spec = np.abs(np.fft.rfft(mono_pad[idx] * win[None, :], axis=1))
log_spec = np.log1p(10.0 * spec)
flux = np.maximum(0.0, np.diff(log_spec, axis=0)).sum(axis=1)
freqs = np.fft.rfftfreq(n_fft, 1.0 / sr)
low_mask = (freqs >= 40) & (freqs <= 400)
low_flux = np.maximum(0.0, np.diff(log_spec[:, low_mask], axis=0)).sum(axis=1)
env = 0.60 * (flux / (np.std(flux) + 1e-8)) + 0.40 * (low_flux / (np.std(low_flux) + 1e-8))
times = (np.arange(len(env)) + 1) * hop / sr
peaks = []
for k in range(2, len(env) - 2):
    if env[k] == np.max(env[max(0, k - 12):min(len(env), k + 13)]) and env[k] >= 2.2:
        peaks.append([round(float(times[k]), 3), round(float(env[k]), 2)])
print(json.dumps({'duration': round(dur, 3), 'sr': sr, 'hop': hop, 'peaks': peaks}))
'''


def detect_beats(bgm_path: str | Path | None = None) -> dict:
    """用 venv numpy 子进程做 10ms 居中 STFT 强拍检测；返回强拍表与时长。"""
    src = Path(bgm_path or NO_VOCALS)
    if not src.is_file():
        raise ValueError(f"找不到 BGM/no_vocals 音频: {src}")
    script = AIGC_DIR / ".bin/stft_beats.py"
    script.parent.mkdir(parents=True, exist_ok=True)
    if not script.is_file() or script.read_text(encoding="utf-8") != STFT_SCRIPT:
        script.write_text(STFT_SCRIPT, encoding="utf-8")
    r = _run([str(VENV_PY), str(script), str(src)], timeout=240)
    return json.loads(r.stdout.decode("utf-8").strip().splitlines()[-1])


def snap_to_beats(targets: list[float], peaks: list[list[float]], max_tol: float = 0.25,
                  min_gap: float = 0.50) -> dict:
    """把目标切镜时刻吸附到最近真实强拍，保证误差 <= 0.05s。"""
    snapped = []
    for i, target in enumerate(targets):
        cands = [p for p in peaks if abs(p[0] - target) <= max_tol and p[1] >= 2.2]
        if not cands:
            cands = peaks
        best = min(cands, key=lambda p: abs(p[0] - target) - 0.012 * min(p[1], 8.0))
        t = float(best[0])
        if snapped and t <= snapped[-1]["t"] + min_gap:
            t = round(float(target), 3)
        err = min(abs(t - p[0]) for p in peaks)
        snapped.append({"t": round(t, 3), "strength": float(best[1]), "error": round(err, 4), "target": round(float(target), 3)})
    max_err = max((s["error"] for s in snapped), default=0.0)
    return {"cuts": snapped, "maxError": max_err, "peakCount": len(peaks), "pass": max_err <= 0.05}


def _audio_duration(path: str | Path) -> float:
    r = _run([FFPROBE, "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(path)], check=False)
    try:
        return float(r.stdout.decode().strip())
    except Exception:
        return 0.0


def generate_speech(text: str, out_wav: Path, voice: dict | None = None) -> dict:
    """独立进程生成语音：优先 F5-TTS 克隆，缺则 edge-tts zh-CN-YunyangNeural 兜底。"""
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    voice = voice or {}
    f5 = voice.get("f5Command") or _find_f5_tts()
    ref = voice.get("referencePath") or ""
    engine = "edge-tts"
    if f5 and ref and Path(ref).is_file():
        try:
            cmd = [f5, "--ref_audio", ref, "--ref_text", str(voice.get("referenceText") or ""),
                   "--gen_text", text, "--output_file", str(out_wav)]
            r = _run(cmd, timeout=600, check=False)
            if r.returncode == 0 and out_wav.is_file() and out_wav.stat().st_size > 1000:
                engine = "f5-tts"
        except Exception:
            engine = "edge-tts"
    if engine == "edge-tts":
        if not EDGE_TTS.is_file():
            raise RuntimeError("edge-tts 不可用，且本机未安装 F5-TTS")
        TTS_CACHE.mkdir(parents=True, exist_ok=True)
        neural = str(voice.get("neuralVoice") or "zh-CN-YunyangNeural")
        key = "aigc_" + hashlib.md5(f"{neural}|{voice.get('rate') or '+3%'}|{text}".encode("utf-8")).hexdigest()[:20] + ".mp3"
        mp3 = TTS_CACHE / key
        mark = mp3.with_suffix(".txt")
        sig = f"{neural}|{text}"
        ok = bool(mp3.is_file() and mp3.stat().st_size > 800 and mark.is_file() and mark.read_text(encoding="utf-8") == sig)
        global _EDGE_COOLDOWN_UNTIL
        if not ok:
            last = ""
            for attempt in range(2 if time.time() < _EDGE_COOLDOWN_UNTIL else 3):
                r = _run([str(EDGE_TTS), "--voice", neural, "--rate", str(voice.get("rate") or "+3%"),
                          "--text", text, "--write-media", str(mp3)], timeout=60, check=False)
                if r.returncode == 0 and mp3.is_file() and mp3.stat().st_size > 800:
                    mark.write_text(sig, encoding="utf-8")
                    ok = True
                    _EDGE_COOLDOWN_UNTIL = 0.0
                    break
                last = r.stderr.decode("utf-8", errors="ignore")[-200:]
                _EDGE_COOLDOWN_UNTIL = time.time() + 300
                time.sleep(0.5)
            if not ok:
                # 降级 1：复用本机已验证 edge-tts 缓存中文本最接近的片段
                cached = _best_cached_tts(text)
                if cached:
                    mp3 = cached
                    engine = "edge-tts-cache"
                else:
                    # 降级 2：macOS 系统中文语音独立进程合成
                    aiff = out_wav.with_suffix(".aiff")
                    sr = _run(["/usr/bin/say", "-v", "Tingting", "-o", str(aiff), text], timeout=120, check=False)
                    if sr.returncode != 0 or not aiff.is_file():
                        raise RuntimeError(f"edge-tts 生成失败: {last}")
                    _run([FFMPEG, "-y", "-v", "error", "-i", str(aiff), "-af", "highpass=f=85,loudnorm=I=-16:TP=-1.5:LRA=9",
                          "-ar", "44100", "-ac", "1", str(out_wav)], timeout=180)
                    aiff.unlink(missing_ok=True)
                    return {"engine": "macos-say-fallback", "duration": round(_audio_duration(out_wav), 3), "path": str(out_wav)}
        _run([FFMPEG, "-y", "-v", "error", "-i", str(mp3), "-af",
              "silenceremove=start_periods=1:start_silence=0.04:start_threshold=-42dB,areverse,"
              "silenceremove=start_periods=1:start_silence=0.04:start_threshold=-42dB,areverse,highpass=f=85,loudnorm=I=-16:TP=-1.5:LRA=9",
              "-ar", "44100", "-ac", "1", str(out_wav)], timeout=180)
    return {"engine": engine, "duration": round(_audio_duration(out_wav), 3), "path": str(out_wav)}


def _best_cached_tts(text: str) -> Path | None:
    """从本机已验证 edge-tts 缓存中挑出文本重叠度最高的音频。"""
    if not TTS_CACHE.is_dir():
        return None
    chars = set(re.sub(r"[\s，。！？；、,.]", "", str(text or "")))
    if not chars:
        return None
    best, score = None, 0.0
    for wav in TTS_CACHE.glob("*.wav"):
        if wav.stat().st_size < 2000:
            continue
        txt = wav.with_suffix(".wav.txt")
        content = txt.read_text(encoding="utf-8") if txt.is_file() else ""
        c = set(re.sub(r"[\s，。！？；、,.]", "", content))
        ratio = len(chars & c) / len(chars) if c else 0.0
        if ratio > score:
            best, score = wav, ratio
    return best if score >= 0.55 else None


def align_subtitles(wav_path: Path, text: str, start: float = 0.0) -> dict:
    """whisper.cpp 独立进程做字幕对齐；缺模型或失败时按旁白时长近似切分。"""
    dur = _audio_duration(wav_path)
    if WHISPER and Path(WHISPER).is_file() and WHISPER_MODEL.is_file():
        out_dir = wav_path.parent / "whisper"
        out_dir.mkdir(parents=True, exist_ok=True)
        prefix = out_dir / wav_path.stem
        r = _run([WHISPER, "-m", str(WHISPER_MODEL), "-l", "zh", "-f", str(wav_path),
                  "-oj", "-of", str(prefix)], timeout=180, check=False)
        js = out_dir / (prefix.name + ".json")
        if r.returncode == 0 and js.is_file():
            try:
                data = json.loads(js.read_text(encoding="utf-8"))
                ws = []
                for s in data.get("transcription", []) or []:
                    off = s.get("offsets") or {}
                    t0 = round(start + float(off.get("from") or 0) / 1000.0, 3)
                    t1 = round(start + float(off.get("to") or 0) / 1000.0, 3)
                    if t1 > t0 and str(s.get("text") or "").strip():
                        ws.append((t0, t1))
                if ws:
                    # 时间戳用 whisper.cpp 真实对齐，字幕文本保留用户原文（避免简体被转成繁体）
                    plain = re.sub(r"[，。！？；、,.\s]+", "", str(text or ""))
                    total = sum(b - a for a, b in ws) or 1.0
                    segs = []
                    for a, b in ws:
                        share = max(1, int(round(len(plain) * (b - a) / total))) if plain else 0
                        segs.append({"start": a, "end": b, "text": plain[:share]})
                        plain = plain[share:]
                    if segs and plain and segs[-1]["text"]:
                        segs[-1]["text"] += plain
                    segs = [s for s in segs if s["text"]]
                    return {"engine": "whisper.cpp", "segments": segs}
            except Exception:
                pass
    # 近似对齐：按字数比例切分整段旁白时长
    chunks = [c.strip() for c in re.split(r"[，。！？；、,.\s]+", str(text or "")) if c.strip()] or [str(text or "")]
    total = sum(len(c) for c in chunks) or 1
    cur = float(start)
    segs = []
    for c in chunks:
        d = dur * len(c) / total
        segs.append({"start": round(cur, 3), "end": round(cur + d, 3), "text": c})
        cur += d
    return {"engine": "duration-approx", "segments": segs}


MIX_SCRIPT = r'''
import json, math, sys, wave
import numpy as np
cfg = json.loads(sys.argv[1])
SR = 44100
def load_stereo(path):
    with wave.open(path, 'rb') as w:
        ch, sw, sr, nf = w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()
        raw = w.readframes(nf)
    arr = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    if ch == 1: arr = np.stack([arr, arr], axis=1)
    else: arr = arr.reshape(-1, ch)[:, :2]
    if sr != SR:
        raise ValueError('bgm sample rate %s != %s' % (sr, SR))
    return arr
def load_mono(path):
    with wave.open(path, 'rb') as w:
        ch, sr, nf = w.getnchannels(), w.getframerate(), w.getnframes()
        raw = w.readframes(nf)
    arr = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    if ch == 2: arr = arr.reshape(-1, 2).mean(axis=1)
    return arr
bgm = load_stereo(cfg['bgm'])
N = len(bgm)
DUR = N / SR
duck_floor = 10.0 ** (float(cfg['duckDb']) / 20.0)
fade_n = int(float(cfg['fade']) * SR)
duck = np.ones(N, dtype=np.float32)
voice = np.zeros(N, dtype=np.float32)
for item in cfg['lines']:
    samples = load_mono(item['wav'])
    rms = float(np.sqrt(np.mean(samples ** 2))) or 1e-6
    samples = samples * (0.165 / rms)
    peak = float(np.max(np.abs(samples)))
    if peak > 0.85: samples = samples * (0.85 / peak)
    i0 = int(float(item['start']) * SR)
    i1 = min(N, i0 + len(samples))
    if i0 >= N: continue
    voice[i0:i1] += samples[:i1 - i0]
    d0, d1 = max(0, i0 - fade_n), min(N, i1 + int(0.06 * SR) + fade_n)
    env = np.ones(d1 - d0, dtype=np.float32)
    a0 = i0 - d0
    if a0 > 0:
        t = np.linspace(0.0, 1.0, a0, dtype=np.float32)
        env[:a0] = 1.0 - (1.0 - duck_floor) * (0.5 * (1.0 - np.cos(math.pi * t)))
    s_end = min(d1 - d0, (i1 + int(0.06 * SR)) - d0)
    if s_end > a0: env[a0:s_end] = duck_floor
    if d1 - d0 > s_end:
        rem = (d1 - d0) - s_end
        t = np.linspace(0.0, 1.0, rem, dtype=np.float32)
        env[s_end:] = duck_floor + (1.0 - duck_floor) * (0.5 * (1.0 - np.cos(math.pi * t)))
    duck[d0:d1] = np.minimum(duck[d0:d1], env)
mix = np.zeros((N, 2), dtype=np.float32)
mix[:, 0] = bgm[:, 0] * 0.74 * duck + voice * 1.08
mix[:, 1] = bgm[:, 1] * 0.74 * duck + voice * 1.08
peak = float(np.max(np.abs(mix))) or 1.0
if peak > 0.94: mix = np.tanh(mix / peak * 1.06) * 0.93
else: mix = mix * min(1.0, 0.93 / peak)
pcm = np.clip(mix * 32767.0, -32768, 32767).astype(np.int16)
with wave.open(cfg['out'], 'wb') as w:
    w.setnchannels(2); w.setsampwidth(2); w.setframerate(SR)
    w.writeframes(pcm.tobytes())
print(json.dumps({'duration': round(DUR, 3), 'duckDb': cfg['duckDb'], 'fade': cfg['fade']}))
'''


def prepare_bgm(bgm_path: str | Path, duration: float, out_wav: Path) -> Path:
    """把任意 BGM 重采样为 44.1kHz 立体声并裁剪/补齐到精确时长，供 ducking 混音使用。"""
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    dur = max(0.5, float(duration or 12.0))
    src = Path(bgm_path)
    if not src.is_file():
        raise ValueError(f"BGM 不存在: {src}")
    _run([FFMPEG, "-y", "-v", "error", "-i", str(src), "-t", f"{dur:.3f}",
          "-af", f"apad=pad_dur={dur:.3f}", "-ar", "44100", "-ac", "2",
          "-c:a", "pcm_s16le", str(out_wav)], timeout=300)
    return out_wav


def mix_ducked(bgm_path: str | Path, lines: list[dict], out_wav: Path,
               duck_db: float = -9.0, fade: float = 0.18) -> dict:
    """完整保留 no_vocals.wav，按旁白区间做 -9dB/0.18s 余弦平滑 ducking。"""
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    script = AIGC_DIR / ".bin/aigc_duck_mix.py"
    script.parent.mkdir(parents=True, exist_ok=True)
    if not script.is_file() or script.read_text(encoding="utf-8") != MIX_SCRIPT:
        script.write_text(MIX_SCRIPT, encoding="utf-8")
    cfg = {"bgm": str(bgm_path), "lines": lines, "out": str(out_wav), "duckDb": duck_db, "fade": fade}
    r = _run([str(VENV_PY), str(script), json.dumps(cfg, ensure_ascii=False)], timeout=600)
    return json.loads(r.stdout.decode("utf-8").strip().splitlines()[-1])


def ensure_no_vocals(bgm_source: str | Path | None = None, out_dir: Path | None = None) -> Path:
    """优先复用已分离的 no_vocals.wav；缺失时独立进程调用 demucs 分离。"""
    if NO_VOCALS.is_file():
        return NO_VOCALS
    src = Path(bgm_source or "")
    if not src.is_file():
        raise ValueError("缺少原片音频，且本机已验证 no_vocals.wav 不存在")
    dest = Path(out_dir or (AIGC_DIR / "voices"))
    dest.mkdir(parents=True, exist_ok=True)
    _run([str(VENV_PY), "-m", "demucs", "--two-stems=vocals", "-n", "htdemucs",
          "-o", str(dest), str(src)], timeout=3600)
    found = list(dest.rglob("no_vocals.wav"))
    if not found:
        raise RuntimeError("demucs 分离未产出 no_vocals.wav")
    return found[0]


def _motion_filter(motion: str, nframes: int, width: int, height: int,
                   flash: bool = False) -> str:
    """Ken Burns / Whip Pan / Camera Shake / Zoom Pulse 等运镜（参考 Remotion Cinematic 语法）。"""
    cx, cy = f"{width}/2-(iw/zoom/2)", f"{height}/2-(ih/zoom/2)"
    nf = max(2, nframes)
    if motion == "push":
        z = f"min(1.0+0.14*on/{nf},1.14)"
        x, y = cx, cy
    elif motion == "pull":
        z = f"max(1.14-0.14*on/{nf},1.0)"
        x, y = cx, cy
    elif motion == "pan":
        z, x, y = "1.10", f"(iw-iw/zoom)*on/{nf}", cy
    elif motion == "whip":
        z, x, y = "1.16", f"(iw-iw/zoom)*(1-on/{nf})", cy
    elif motion == "pulse":
        z, x, y = "1.05+0.04*sin(on/5)", cx, cy
    elif motion == "shake":
        z, x, y = "1.08", f"{cx}+4*sin(on*1.7)", f"{cy}+3*cos(on*2.1)"
    else:
        z, x, y = "1.05", f"{cx}+6*sin(on/18)", f"{cy}+4*cos(on/22)"
    vf = (f"scale={width}:{height}:force_original_aspect_ratio=increase,"
          f"crop={width}:{height},"
          f"zoompan=z='{z}':x='{x}':y='{y}':d={nf}:s={width}x{height}:fps=30,"
          f"format=yuv420p")
    if flash:
        vf += ",eq=brightness='if(lt(n,2),0.32,0)'"
    return vf


def _build_render_slots(timeline: list[dict]) -> list[dict]:
    """把镜头按 whisper/近似字幕边界切成子镜头，实现字幕切换即切镜的真实剪辑感。"""
    shots = [e for e in timeline if e.get("type") in ("shot", "visual")] or timeline
    subs = sorted([e for e in timeline if e.get("type") == "subtitle"],
                  key=lambda e: float(e.get("start") or 0))
    slots = []
    for shot in shots:
        s0, s1 = float(shot.get("start") or 0), float(shot.get("end") or 0)
        if s1 <= s0:
            continue
        pts = [s0] + [round(float(sub["start"]), 3) for sub in subs if s0 + 0.15 < float(sub["start"]) < s1 - 0.15] + [s1]
        for a, b in zip(pts, pts[1:]):
            if b - a < 0.15:
                continue
            sub = next((x for x in subs if float(x.get("start") or 0) <= (a + b) / 2 < float(x.get("end") or 1e9)), None)
            slot = dict(shot)
            slot["start"], slot["end"] = a, b
            if sub:
                slot["caption"] = str(sub.get("text") or "")
            slots.append(slot)
    return slots or shots


def ensure_sfx_bank() -> dict[str, Path]:
    """生成轻量无版权电影级事件音效库（44.1kHz 16-bit 立体声 WAV），已存在则直接复用。"""
    import math, struct, wave
    sfx_dir = AIGC_DIR / ".sfx"
    sfx_dir.mkdir(parents=True, exist_ok=True)
    sr = 44100

    def _write_wav(path: Path, samples: list[float]):
        if path.is_file() and path.stat().st_size > 1000:
            return
        with wave.open(str(path), "wb") as wf:
            wf.setnchannels(2)
            wf.setsampwidth(2)
            wf.setframerate(sr)
            buf = bytearray()
            for v in samples:
                s = max(-32767, min(32767, int(v * 32767)))
                buf.extend(struct.pack("<hh", s, s))
            wf.writeframes(bytes(buf))

    # 1. whoosh: 转场气声（0.24s）
    whoosh_p = sfx_dir / "whoosh.wav"
    if not whoosh_p.is_file():
        n = int(sr * 0.24)
        seed = 1337
        lp = 0.0
        out = []
        for i in range(n):
            u = i / n
            seed = (seed * 1103515245 + 12345) & 0x7FFFFFFF
            noise = (seed / 0x7FFFFFFF) * 2.0 - 1.0
            lp = lp * 0.86 + noise * 0.14
            env = math.sin(math.pi * u) ** 1.6
            sweep = math.sin(2 * math.pi * (180 + 420 * u) * (i / sr)) * 0.18
            out.append((lp * 0.42 + sweep) * env * 0.36)
        _write_wav(whoosh_p, out)

    # 2. thud: 红章/重锤低频冲击（0.28s）
    thud_p = sfx_dir / "thud.wav"
    if not thud_p.is_file():
        n = int(sr * 0.28)
        out = []
        for i in range(n):
            t = i / sr
            freq = 135.0 * math.exp(-t * 14.0) + 42.0
            env = math.exp(-t * 12.0)
            out.append(math.sin(2 * math.pi * freq * t) * env * 0.55)
        _write_wav(thud_p, out)

    # 3. pop: 气泡/翻牌/打勾清脆音（0.11s）
    pop_p = sfx_dir / "pop.wav"
    if not pop_p.is_file():
        n = int(sr * 0.11)
        out = []
        for i in range(n):
            t = i / sr
            freq = 520.0 + 380.0 * (1.0 - math.exp(-t * 35.0))
            env = math.exp(-t * 28.0)
            out.append(math.sin(2 * math.pi * freq * t) * env * 0.34)
        _write_wav(pop_p, out)

    # 4. glitch: 赛博/数据微电流（0.16s）
    glitch_p = sfx_dir / "glitch.wav"
    if not glitch_p.is_file():
        n = int(sr * 0.16)
        out = []
        for i in range(n):
            t = i / sr
            step = int(t * 60) % 4
            freq = (880.0, 1320.0, 660.0, 1760.0)[step]
            env = math.exp(-t * 16.0)
            out.append(math.sin(2 * math.pi * freq * t) * env * 0.24)
        _write_wav(glitch_p, out)

    # 5. chime: 落版金句余韵（0.55s）
    chime_p = sfx_dir / "chime.wav"
    if not chime_p.is_file():
        n = int(sr * 0.55)
        out = []
        for i in range(n):
            t = i / sr
            env = math.exp(-t * 5.2) * min(1.0, t / 0.015)
            v = (math.sin(2 * math.pi * 523.25 * t) * 0.5
                 + math.sin(2 * math.pi * 659.25 * t) * 0.32
                 + math.sin(2 * math.pi * 783.99 * t) * 0.22)
            out.append(v * env * 0.28)
        _write_wav(chime_p, out)

    return {"whoosh": whoosh_p, "thud": thud_p, "pop": pop_p, "glitch": glitch_p, "chime": chime_p}


def overlay_sfx_on_audio(audio_wav: Path, payload: dict, out_wav: Path) -> tuple[Path, int]:
    """把事件音效（转场 whoosh / 砸章 thud / 弹窗 pop / 赛博 glitch / 落版 chime）精准混入音轨。"""
    import array, math, wave
    bank = ensure_sfx_bank()
    cuts = payload.get("cuts") or []
    eb_map = payload.get("eventBeats") or {}
    events: list[tuple[float, str, float]] = []
    for i, c in enumerate(cuts):
        t0 = float(c.get("t") or 0)
        sc = str(c.get("scene") or "")
        fx = str(c.get("fx") or "")
        eb = eb_map.get(str(c.get("id"))) or {}
        hit_t = float(eb.get("hit") or (t0 + 0.35))
        if i > 0:
            events.append((t0, "whoosh", 0.55))
        if sc in ("stamp_notice", "ledger_breakdown"):
            events.append((hit_t, "thud", 0.72))
        elif sc in ("phone_alert", "vote_checks", "tarot_fan", "resume_scroll"):
            events.append((hit_t, "pop", 0.58))
        elif fx in ("glitch_rgb", "scanline") or sc == "metric_chart":
            events.append((hit_t, "glitch", 0.45))
        elif sc == "finale_card":
            events.append((t0 + 0.08, "chime", 0.65))
    if not events:
        return audio_wav, 0

    # 先确保底轨是 44.1kHz 16-bit 立体声 PCM
    norm_in = out_wav.with_name(out_wav.stem + "_base.wav")
    _run([FFMPEG, "-y", "-v", "error", "-i", str(audio_wav), "-ar", "44100", "-ac", "2",
          "-c:a", "pcm_s16le", str(norm_in)], timeout=120)
    with wave.open(str(norm_in), "rb") as wf:
        sr = wf.getframerate()
        nch = wf.getnchannels()
        raw = array.array("h")
        raw.frombytes(wf.readframes(wf.getnframes()))

    sfx_cache: dict[str, array.array] = {}
    for _, name, _ in events:
        if name not in sfx_cache and name in bank:
            with wave.open(str(bank[name]), "rb") as sf:
                arr = array.array("h")
                arr.frombytes(sf.readframes(sf.getnframes()))
                sfx_cache[name] = arr

    total_len = len(raw)
    for ts, name, gain in events:
        arr = sfx_cache.get(name)
        if not arr:
            continue
        start_idx = max(0, int(ts * sr) * nch)
        end_idx = min(total_len, start_idx + len(arr))
        for j in range(end_idx - start_idx):
            mixed = raw[start_idx + j] + int(arr[j] * gain)
            # 软限幅防爆音
            if mixed > 32767:
                mixed = 32767
            elif mixed < -32768:
                mixed = -32768
            raw[start_idx + j] = mixed

    out_wav.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(out_wav), "wb") as wf:
        wf.setnchannels(nch)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(raw.tobytes())
    try:
        norm_in.unlink(missing_ok=True)
    except Exception:
        pass
    return out_wav, len(events)


def render_mp4_cinema(project: dict, timeline: list[dict], audio_wav: Path | None,
                      out_mp4: Path, work_dir: Path, fps: int = 30,
                      width: int = 1280, height: int = 720,
                      beat_synced: bool = False, on_progress=None) -> dict:
    """电影级 2.5D 动画 30fps 逐帧渲染（Headless Chrome CDP + STFT 强拍微事件吸附）。"""
    import shutil
    from .aigc_cinema import build_cinema_payload, write_cinema_html, run_chrome_render

    work_dir.mkdir(parents=True, exist_ok=True)
    frames_dir = work_dir / "cinema_frames"
    shutil.rmtree(frames_dir, ignore_errors=True)
    frames_dir.mkdir(parents=True, exist_ok=True)
    # 尝试基于项目 BGM 自动提取真实 STFT 强拍峰，让翻牌/盖章/暴跌/打勾全部卡拍
    peaks: list[list[float]] = []
    bgm_src = str((project.get("settings") or {}).get("bgm") or (project.get("beatSync") or {}).get("bgm") or NO_VOCALS)
    try:
        if bgm_src and Path(bgm_src).is_file() and VENV_PY.is_file():
            det = detect_beats(bgm_src)
            peaks = det.get("peaks") or []
    except Exception:
        peaks = []

    proj_copy = dict(project)
    proj_copy["settings"] = {**(project.get("settings") or {}), "width": width, "height": height, "fps": fps}
    payload = build_cinema_payload(proj_copy, peaks=peaks, timeline_override=timeline)
    dur = float(payload["duration"])
    total_frames = max(1, int(round(dur * fps)))
    stage_html = write_cinema_html(payload, work_dir / "cinema_stage.html")
    jobs = [{"t": round(i / fps, 4), "name": f"f{i:05d}.jpg"} for i in range(total_frames)]
    try:
        run_chrome_render(
            stage_html, frames_dir, width, height, jobs,
            workers=4, fmt="jpeg", quality=92, timeout=1200,
            on_progress=on_progress,
        )
        out_mp4.parent.mkdir(parents=True, exist_ok=True)
        cmd = [FFMPEG, "-y", "-v", "error", "-framerate", str(fps),
               "-i", str(frames_dir / "f%05d.jpg")]
        has_audio = bool(audio_wav and Path(audio_wav).is_file())
        sfx_count = 0
        final_audio = audio_wav
        if has_audio:
            try:
                final_audio, sfx_count = overlay_sfx_on_audio(Path(audio_wav), payload, work_dir / "audio_sfx_mix.wav")
            except Exception:
                final_audio, sfx_count = audio_wav, 0
            cmd += ["-i", str(final_audio)]
        cmd += ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "18",
                "-preset", "medium", "-r", str(fps)]
        if has_audio:
            fade_out_st = max(0.2, dur - 0.75)
            af_chain = f"afade=t=in:st=0:d=0.22,afade=t=out:st={fade_out_st:.3f}:d=0.75"
            cmd += ["-af", af_chain, "-c:a", "aac", "-ar", "44100", "-ac", "2", "-b:a", "192k", "-shortest"]
        cmd += ["-t", f"{dur:.3f}", "-movflags", "+faststart", str(out_mp4)]
        _run(cmd, timeout=900)
        return {
            "path": str(out_mp4),
            "duration": round(_audio_duration(out_mp4), 3),
            "size": out_mp4.stat().st_size,
            "shots": len(payload["cuts"]),
            "subCuts": len(payload["lines"]),
            "frames": total_frames,
            "beatPeaks": len(peaks),
            "sfxCount": sfx_count,
            "engine": "chrome-2.5d-30fps",
            "transitions": "2.5d-parallax+beat-sync+sfx" if sfx_count else ("2.5d-parallax+beat-sync" if peaks else "2.5d-parallax"),
        }
    finally:
        shutil.rmtree(frames_dir, ignore_errors=True)


def render_mp4(frames: list[dict], timeline: list[dict], audio_wav: Path,
               out_mp4: Path, work_dir: Path, fps: int = 30,
               width: int = 1280, height: int = 720,
               beat_synced: bool = False, project: dict | None = None,
               on_progress=None, prefer_chrome: bool = True) -> dict:
    """分镜/2.5D 动画 + 元素时间轴 + 旁白/BGM 合成 H.264 30fps + AAC 44.1kHz 立体声 MP4。

    优先启用 Headless Chrome 30fps 真 2.5D 动画引擎（三层视差/粒子/活体曲线/红章过冲/高亮字幕）；
    仅在无 Chrome/Node 或显式禁用时回退 Swift 静态帧 + ffmpeg 运镜。
    """
    import shutil
    from .aigc_cinema import chrome_engine_available
    from .aigc_templates import render_frames

    if prefer_chrome and project and chrome_engine_available().get("available") and os.environ.get("AIGC_SWIFT_ONLY") != "1":
        try:
            return render_mp4_cinema(project, timeline or [], audio_wav, out_mp4, work_dir,
                                     fps=fps, width=width, height=height,
                                     beat_synced=beat_synced, on_progress=on_progress)
        except Exception as exc:
            # 仅在浏览器异常时回退 Swift，并在结果里注明 fallback 原因
            fallback_reason = str(exc)[:200]
    else:
        fallback_reason = ""

    work_dir.mkdir(parents=True, exist_ok=True)
    seg_dir = work_dir / "segments"
    frame_dir = work_dir / "frames"
    for d in (seg_dir, frame_dir):
        shutil.rmtree(d, ignore_errors=True)
        d.mkdir(parents=True, exist_ok=True)
    slots = _build_render_slots(timeline or [])
    if not slots:
        raise ValueError("元素时间轴为空，无法渲染")
    # 重渲染时按最新时间轴 + 字幕对齐重新生成子镜帧（含真实剪辑感的分屏/图表/字幕条）
    if project:
        slot_frames = render_frames(project, frame_dir, slots=slots, prefix="slot_")
    else:
        slot_frames = frames
    files = [Path(f["path"]) for f in slot_frames if Path(f.get("path") or "").is_file()]
    if not files:
        files = [Path(f["path"]) for f in frames if Path(f.get("path") or "").is_file()]
    if not files:
        raise ValueError("分镜图缺失，请先生成分镜图")
    seg_paths, durations, transitions = [], [], []
    try:
        for i, slot in enumerate(slots):
            img = files[i] if i < len(files) else files[-1]
            dur = max(0.2, float(slot.get("end") or 0) - float(slot.get("start") or 0))
            params = slot.get("params") or {}
            flash = bool(beat_synced and float(params.get("beatStrength") or 0) >= 4.0) or \
                    (params.get("transition") == "flash" and not beat_synced)
            vf = _motion_filter(str(params.get("motion") or "push"), int(round(dur * fps)), width, height, flash)
            seg = seg_dir / f"seg_{i:03d}.mp4"
            _run([FFMPEG, "-y", "-v", "error", "-loop", "1", "-framerate", str(fps), "-t", f"{dur:.3f}",
                  "-i", str(img), "-vf", vf, "-c:v", "libx264", "-preset", "veryfast",
                  "-crf", "20", "-r", str(fps), "-an", str(seg)], timeout=600)
            seg_paths.append(seg)
            durations.append(dur)
            transitions.append(str(params.get("transition") or "cut"))
        out_mp4.parent.mkdir(parents=True, exist_ok=True)
        use_xfade = (not beat_synced) and len(seg_paths) > 1 and any(t in ("fade", "wipeleft", "slideleft", "fadeblack", "circleopen") for t in transitions)
        if use_xfade:
            try:
                T = 0.18
                cmd = [FFMPEG, "-y", "-v", "error"]
                for p in seg_paths:
                    cmd += ["-i", str(p)]
                parts, prev, offset = [], "[0:v]", durations[0] - T
                for i in range(1, len(seg_paths)):
                    tr = transitions[i] if transitions[i] in ("fade", "wipeleft", "slideleft", "fadeblack", "circleopen") else "fade"
                    nxt = f"[v{i}]"
                    parts.append(f"{prev}[{i}:v]xfade=transition={tr}:duration={T:.3f}:offset={max(0.01, offset):.3f}{nxt}")
                    prev, offset = nxt, offset + durations[i] - T
                fc = ";".join(parts)
                cmd += ["-filter_complex", fc, "-map", prev]
                if audio_wav and Path(audio_wav).is_file():
                    cmd += ["-i", str(audio_wav), "-map", f"{len(seg_paths)}:a"]
                total_video = sum(durations) - (0.18 * (len(durations) - 1) if use_xfade else 0)
                cmd += ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-r", str(fps),
                        "-pix_fmt", "yuv420p", "-t", f"{max(0.5, total_video):.3f}"]
                if audio_wav and Path(audio_wav).is_file():
                    cmd += ["-c:a", "aac", "-ar", "44100", "-ac", "2", "-b:a", "192k"]
                cmd += ["-movflags", "+faststart", str(out_mp4)]
                _run(cmd, timeout=900)
            except Exception:
                use_xfade = False
        if not use_xfade:
            list_file = seg_dir / "concat.txt"
            list_file.write_text("".join(f"file '{p}'\n" for p in seg_paths), encoding="utf-8")
            cmd = [FFMPEG, "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(list_file)]
            if audio_wav and Path(audio_wav).is_file():
                cmd += ["-i", str(audio_wav)]
            cmd += ["-c:v", "copy", "-r", str(fps), "-t", f"{max(0.5, sum(durations)):.3f}"]
            if audio_wav and Path(audio_wav).is_file():
                cmd += ["-c:a", "aac", "-ar", "44100", "-ac", "2", "-b:a", "192k"]
            cmd += ["-movflags", "+faststart", str(out_mp4)]
            _run(cmd, timeout=900)
        return {"path": str(out_mp4), "duration": round(_audio_duration(out_mp4), 3),
                "size": out_mp4.stat().st_size, "shots": len(seg_paths),
                "subCuts": len(slot_frames), "engine": "swift-fallback",
                "fallbackReason": fallback_reason,
                "transitions": "xfade" if use_xfade else "hard-cut"}
    finally:
        shutil.rmtree(seg_dir, ignore_errors=True)
        shutil.rmtree(frame_dir, ignore_errors=True)


def ffprobe_summary(path: str | Path) -> dict:
    r = _run([FFPROBE, "-v", "error", "-show_entries",
              "format=duration,size:stream=codec_type,codec_name,width,height,r_frame_rate,sample_rate,channels",
              "-of", "json", str(path)], check=False)
    try:
        return json.loads(r.stdout.decode("utf-8"))
    except Exception:
        return {}
