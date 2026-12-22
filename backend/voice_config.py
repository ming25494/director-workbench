"""Global voice profile configuration shared by remix_studio and post_studio."""
from __future__ import annotations

import json
import shutil
from pathlib import Path

from .config import DATA_DIR
from .media_runtime import run as run_process

PROFILE_PATH = DATA_DIR / "voice_profile.json"
DEFAULT_PROFILE = {
    "mode": "source",       # "source" (real human audio, default) | "tts" | "clone_hook"
    "voice": "Tingting",    # fallback TTS voice identifier when explicitly enabled
    "rate": 210,            # speaking rate (words per minute for macOS `say`)
    "cloneEndpoint": "",    # optional external voice-cloning TTS API URL
}


def load_voice_profile() -> dict:
    data = dict(DEFAULT_PROFILE)
    if PROFILE_PATH.is_file():
        try:
            saved = json.loads(PROFILE_PATH.read_text(encoding="utf-8"))
            if isinstance(saved, dict):
                for k in DEFAULT_PROFILE:
                    if k in saved and saved[k] not in (None, ""):
                        data[k] = saved[k]
        except Exception:
            pass
    raw_mode = str(data.get("mode") or "source")
    data["mode"] = raw_mode if raw_mode in ("source", "tts", "clone_hook") else "source"
    data["voice"] = str(data.get("voice") or "Tingting").strip()
    try:
        data["rate"] = max(120, min(320, int(data.get("rate") or 210)))
    except Exception:
        data["rate"] = 210
    data["cloneEndpoint"] = str(data.get("cloneEndpoint") or "").strip()
    return data


def save_voice_profile(patch: dict) -> dict:
    profile = load_voice_profile()
    for k in DEFAULT_PROFILE:
        if k in patch:
            profile[k] = patch[k]
    PROFILE_PATH.parent.mkdir(parents=True, exist_ok=True)
    PROFILE_PATH.write_text(json.dumps(profile, ensure_ascii=False, indent=2), encoding="utf-8")
    return load_voice_profile()


def synthesize_speech(text: str, out_aiff: Path, profile: dict | None = None) -> tuple[bool, str]:
    """Synthesize speech using the global voice profile. Returns (ok, error_or_empty)."""
    say = shutil.which("say")
    clean = str(text or "").strip()
    if not say or not clean:
        return False, "TTS 不可用或文本为空"
    cfg = profile or load_voice_profile()
    voice = str(cfg.get("voice") or "Tingting")
    rate = str(int(cfg.get("rate") or 210))
    proc = run_process([say, "-v", voice, "-r", rate, "-o", str(out_aiff), clean], capture_output=True, text=True, timeout=90)
    if proc.returncode:
        return False, (proc.stderr or "")[-300:] or "TTS 合成失败"
    return out_aiff.is_file(), ""
