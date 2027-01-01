"""《脑洞片场》脚本节奏驱动音频 & 多风格智能 BGM 选曲引擎。

核心能力：
1. 5 大题材专属 BGM 风格路由（优先读取 data/aigc/bgm/<profile>/ 真实曲库，缺失时本地合成无版权多声部底乐并缓存）
2. 按脚本起承转合（钩子 -> 铺垫 -> 高潮 -> 落版）动态计算：
   - 每镜句间气口停顿（hooks/climax 紧凑 0.12s，落版金句前留 0.26s 黄金停顿）
   - BGM 动态能量包络（高潮推起 +1.5dB，铺垫让位人声，落版沉降淡出）
"""
from __future__ import annotations

import array
import math
import struct
import wave
from pathlib import Path

from .config import DATA_DIR

AIGC_DIR = DATA_DIR / "aigc"
BGM_DIR = AIGC_DIR / "bgm"

BGM_PROFILES = {
    "dark_tension": {
        "name": "深沉悬疑 · 黑金商业", "bpm": 92,
        "styles": ("black_gold_fable",),
        "keywords": ("寓言", "职场", "商业", "谎言", "裁员", "真相", "洞察", "深度"),
        "roots": (110.0, 98.0, 87.31, 82.41),  # A2 G2 F2 E2
    },
    "snappy_groove": {
        "name": "轻快律动 · 犀利吐槽", "bpm": 118,
        "styles": ("editorial_collage",),
        "keywords": ("吐槽", "避坑", "锐评", "犀利", "热点", "打工人", "满减", "智商税"),
        "roots": (146.83, 174.61, 130.81, 164.81),  # D3 F3 C3 E3
    },
    "cyber_pulse": {
        "name": "电子脉冲 · 数据干货", "bpm": 124,
        "styles": ("cyber_hud",),
        "keywords": ("数据", "干货", "拆解", "算法", "AI", "ROI", "投流", "千川", "效率"),
        "roots": (130.81, 155.56, 174.61, 196.0),  # C3 Eb3 F3 G3
    },
    "warm_acoustic": {
        "name": "温暖治愈 · 种草国潮", "bpm": 98,
        "styles": ("minimal_fresh", "guochao_ink"),
        "keywords": ("种草", "好物", "温情", "共鸣", "治愈", "生活", "国潮", "文化", "情感"),
        "roots": (130.81, 196.0, 220.0, 174.61),  # C3 G3 A3 F3
    },
    "epic_twist": {
        "name": "强拍燃点 · 反转爽剧", "bpm": 128,
        "styles": ("comic_panel",),
        "keywords": ("反转", "爽剧", "打脸", "画饼", "离职", "冲突", "脑洞", "故事"),
        "roots": (110.0, 130.81, 146.83, 164.81),  # A2 C3 D3 E3
    },
}


def select_bgm_profile(idea: str = "", direction: str = "", style_pack: str = "") -> str:
    """根据主题、优化方向与画风包自动选择最贴合情绪的 BGM 风格。"""
    blob = f"{idea} {direction}".strip()
    best_key, best_score = "", 0
    for k, prof in BGM_PROFILES.items():
        score = sum(2 if kw in direction else 1 for kw in prof["keywords"] if kw in blob)
        if style_pack and style_pack in prof["styles"]:
            score += 3
        if score > best_score:
            best_key, best_score = k, score
    return best_key or "dark_tension"


def ensure_profile_bgm(profile_key: str, min_duration: float = 45.0) -> Path:
    """优先使用用户在 data/aigc/bgm/<profile>/ 下放置的真实音乐；否则合成多声部无版权底乐并缓存。"""
    prof = BGM_PROFILES.get(profile_key) or BGM_PROFILES["dark_tension"]
    prof_dir = BGM_DIR / profile_key
    prof_dir.mkdir(parents=True, exist_ok=True)
    # 1. 优先扫描用户放入的真实 mp3/wav
    for ext in ("*.mp3", "*.wav", "*.m4a"):
        for f in sorted(prof_dir.glob(ext)):
            if not f.name.startswith("_synth_") and f.stat().st_size > 20_000:
                return f

    # 2. 本地确定性合成多声部立体声底乐（鼓点 + 低音 + 和弦垫音 + 轻琶音）
    dur = max(30.0, min(65.0, float(min_duration)))
    out = prof_dir / f"_synth_{profile_key}_{int(dur)}s.wav"
    if out.is_file() and out.stat().st_size > 50_000:
        return out

    sr = 44100
    bpm = prof["bpm"]
    beat_s = 60.0 / bpm
    roots = prof["roots"]
    n_samples = int(sr * dur)
    buf = bytearray(n_samples * 4)

    for i in range(n_samples):
        t = i / sr
        beat_idx = int(t / beat_s)
        beat_u = (t % beat_s) / beat_s
        bar_idx = (beat_idx // 4) % len(roots)
        root = roots[bar_idx]

        # 强拍低频底鼓（每拍或 1/3 拍）
        kick = 0.0
        if beat_u < 0.18 and (beat_idx % 2 == 0 or profile_key in ("cyber_pulse", "epic_twist")):
            kt = beat_u * beat_s
            kf = 115.0 * math.exp(-kt * 22.0) + 46.0
            kick = math.sin(2 * math.pi * kf * kt) * math.exp(-kt * 16.0) * 0.28

        # 和弦温暖垫音（根音 + 五度 + 八度）
        pad_env = 0.65 + 0.35 * math.sin(2 * math.pi * t / (beat_s * 4))
        pad = (
            math.sin(2 * math.pi * root * t) * 0.14
            + math.sin(2 * math.pi * root * 1.5 * t) * 0.09
            + math.sin(2 * math.pi * root * 2.0 * t) * 0.06
        ) * pad_env

        # 轻琶音/拨弦律动（体现不同风格辨识度）
        arp_step = int(t / (beat_s * 0.5)) % 4
        arp_mult = (2.0, 2.5, 3.0, 4.0)[arp_step]
        arp_u = (t % (beat_s * 0.5)) / (beat_s * 0.5)
        arp_gain = 0.11 if profile_key in ("snappy_groove", "cyber_pulse", "epic_twist") else 0.06
        arp = math.sin(2 * math.pi * root * arp_mult * t) * math.exp(-arp_u * 6.5) * arp_gain

        # 轻微立体声相位差，增加空间感
        left = kick + pad + arp
        right = kick + pad * 0.96 + arp * math.cos(0.4 + t * 0.3)
        sl = max(-32767, min(32767, int(left * 24000)))
        sr_v = max(-32767, min(32767, int(right * 24000)))
        struct.pack_into("<hh", buf, i * 4, sl, sr_v)

    with wave.open(str(out), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(bytes(buf))
    return out


def shot_pause_seconds(idx: int, total: int, text: str = "") -> float:
    """按脚本发展节奏计算每镜后的黄金气口停顿：钩子/高潮紧凑，落版前留呼吸感。"""
    if total <= 1:
        return 0.16
    ratio = idx / max(1, total - 1)
    if idx == total - 2:  # 落版金句前留黄金气口
        return 0.26
    if ratio < 0.2 or (0.55 <= ratio <= 0.85):  # 钩子与高潮段紧凑
        return 0.12
    return 0.18


def apply_script_energy_curve(wav_path: Path, duration: float, out_wav: Path) -> Path:
    """按脚本起承转合（钩子 1.0 -> 铺垫 0.88 -> 高潮 1.16 -> 落版 0.80）为底乐施加动态能量曲线。"""
    with wave.open(str(wav_path), "rb") as wf:
        sr = wf.getframerate()
        nch = wf.getnchannels()
        raw = array.array("h")
        raw.frombytes(wf.readframes(wf.getnframes()))

    total_frames = len(raw) // max(1, nch)
    dur = max(1.0, float(duration or (total_frames / sr)))
    for f in range(total_frames):
        u = (f / sr) / dur
        if u < 0.18:
            gain = 1.00
        elif u < 0.55:
            gain = 0.88
        elif u < 0.85:
            gain = 1.16
        else:
            gain = 0.80
        base = f * nch
        for ch in range(nch):
            v = int(raw[base + ch] * gain)
            raw[base + ch] = max(-32768, min(32767, v))

    out_wav.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(out_wav), "wb") as wf:
        wf.setnchannels(nch)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(raw.tobytes())
    return out_wav
