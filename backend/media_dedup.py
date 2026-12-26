"""本地 FFmpeg 视频多维去重（视觉/音频/元数据/MD5）与去水印（delogo / 裁边）模块。"""
from __future__ import annotations

import hashlib
import random
import shutil
import uuid
from pathlib import Path
from typing import Any

from .config import DATA_DIR
from .edit_media import FFMPEG, media_path, probe
from .media_runtime import run as run_media
from .store import now_iso

MEDIA_TOOLS_DIR = DATA_DIR / "media_tools"
MEDIA_TOOLS_DIR.mkdir(parents=True, exist_ok=True)

# 常见平台水印预设区域（归一化比例：x, y, w, h ∈ [0, 1]）
WATERMARK_PRESETS: dict[str, dict[str, Any]] = {
    "none": {"name": "不去水印", "regions": []},
    "douyin": {
        "name": "抖音水印（左上 + 右下角）",
        "regions": [
            {"x": 0.02, "y": 0.02, "w": 0.28, "h": 0.08},
            {"x": 0.68, "y": 0.88, "w": 0.30, "h": 0.09},
        ],
    },
    "xiaohongshu": {
        "name": "小红书水印（右下角）",
        "regions": [{"x": 0.66, "y": 0.90, "w": 0.32, "h": 0.08}],
    },
    "kuaishou": {
        "name": "快手水印（左上 + 右下角）",
        "regions": [
            {"x": 0.02, "y": 0.02, "w": 0.30, "h": 0.08},
            {"x": 0.66, "y": 0.89, "w": 0.32, "h": 0.09},
        ],
    },
    "top_right": {
        "name": "右上角台标/水印",
        "regions": [{"x": 0.70, "y": 0.02, "w": 0.28, "h": 0.08}],
    },
    "bottom_bar": {
        "name": "底部水印 / 字幕条",
        "regions": [{"x": 0.05, "y": 0.86, "w": 0.90, "h": 0.12}],
    },
}


def _file_md5(path: Path) -> str:
    h = hashlib.md5()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _clamp_box(x: int, y: int, w: int, h: int, width: int, height: int) -> tuple[int, int, int, int] | None:
    # delogo 要求区域完全在画面内且四周至少留 2px 边界
    x = max(2, min(width - 10, int(x)))
    y = max(2, min(height - 10, int(y)))
    w = max(4, min(width - x - 2, int(w)))
    h = max(4, min(height - y - 2, int(h)))
    if w < 4 or h < 4:
        return None
    return x, y, w, h


def _resolve_regions(preset: str, custom_regions: list[dict] | None, width: int, height: int) -> list[tuple[int, int, int, int]]:
    raw: list[dict] = []
    if preset and preset in WATERMARK_PRESETS:
        raw.extend(WATERMARK_PRESETS[preset]["regions"])
    for r in custom_regions or []:
        if isinstance(r, dict):
            raw.append(r)
    boxes: list[tuple[int, int, int, int]] = []
    for r in raw:
        try:
            rx = float(r.get("x", 0))
            ry = float(r.get("y", 0))
            rw = float(r.get("w", 0))
            rh = float(r.get("h", 0))
        except (TypeError, ValueError):
            continue
        if rw <= 0 or rh <= 0:
            continue
        # 支持 0~1 比例或 0~100 百分比
        if rx > 1 or ry > 1 or rw > 1 or rh > 1:
            rx, ry, rw, rh = rx / 100.0, ry / 100.0, rw / 100.0, rh / 100.0
        box = _clamp_box(round(rx * width), round(ry * height), round(rw * width), round(rh * height), width, height)
        if box:
            boxes.append(box)
    return boxes


def process_video(
    source_path: Path,
    *,
    dedup_level: str = "standard",
    copies: int = 1,
    mirror: bool = False,
    watermark_preset: str = "none",
    watermark_mode: str = "delogo",
    custom_regions: list[dict] | None = None,
    title_prefix: str = "",
) -> dict:
    """对输入视频执行多维去重与去水印，输出 1..N 个不同视觉/音频/MD5 指纹的新视频。"""
    if not FFMPEG:
        raise RuntimeError("本机未检测到 FFmpeg，无法执行去重与去水印处理")
    src = Path(source_path).expanduser().resolve()
    if not src.is_file():
        raise ValueError(f"找不到源视频文件：{src.name}")

    info = probe(src)
    width = int(info.get("width") or 720)
    height = int(info.get("height") or 1280)
    duration = float(info.get("duration") or 0)
    has_audio = bool(info.get("hasAudio", True))
    src_md5 = _file_md5(src)

    level = str(dedup_level or "standard").strip().lower()
    if level not in ("off", "light", "standard", "strong"):
        level = "standard"
    count = max(1, min(10, int(copies or 1)))
    wm_mode = "crop" if str(watermark_mode or "").strip().lower() == "crop" else "delogo"
    boxes = _resolve_regions(str(watermark_preset or "none"), custom_regions, width, height)

    # 参数幅度配置（轻度/标准/强力）
    cfg = {
        "off": {"crop": (0.0, 0.0), "speed": (1.0, 1.0), "bright": (0.0, 0.0), "sat": (1.0, 1.0), "trim": 0.0},
        "light": {"crop": (0.015, 0.025), "speed": (1.008, 1.018), "bright": (-0.015, 0.015), "sat": (0.98, 1.03), "trim": 0.08},
        "standard": {"crop": (0.025, 0.045), "speed": (1.015, 1.032), "bright": (-0.025, 0.025), "sat": (0.96, 1.06), "trim": 0.15},
        "strong": {"crop": (0.045, 0.075), "speed": (1.025, 1.055), "bright": (-0.04, 0.04), "sat": (0.93, 1.10), "trim": 0.25},
    }[level]

    outputs: list[dict] = []
    base_stem = (title_prefix or src.stem)[:40]

    for idx in range(1, count + 1):
        rng = random.Random(f"{uuid.uuid4().hex}:{idx}")
        vf: list[str] = []
        af: list[str] = []
        applied: list[str] = []

        # 1) 去水印
        if boxes:
            if wm_mode == "crop":
                # 裁边去水印：若水印在顶部或底部，裁切边缘并缩放回原尺寸
                top_cut = max((y + h for x, y, w, h in boxes if y < height * 0.25), default=0)
                bot_cut = max((height - y for x, y, w, h in boxes if y + h > height * 0.75), default=0)
                top_cut = min(int(height * 0.18), top_cut)
                bot_cut = min(int(height * 0.18), bot_cut)
                new_h = max(64, height - top_cut - bot_cut)
                vf.append(f"crop={width}:{new_h}:0:{top_cut}")
                vf.append(f"scale={width}:{height}:flags=lanczos")
                applied.append(f"裁边去水印(上{top_cut}px/下{bot_cut}px)")
            else:
                for bx, by, bw, bh in boxes:
                    vf.append(f"delogo=x={bx}:y={by}:w={bw}:h={bh}:show=0")
                applied.append(f"delogo去水印({len(boxes)}处)")

        # 2) 多维去重（视觉 + 音频 + 首尾微裁）
        if level != "off":
            crop_ratio = rng.uniform(*cfg["crop"])
            if crop_ratio > 0:
                cw = max(64, int(width * (1.0 - crop_ratio)) // 2 * 2)
                ch = max(64, int(height * (1.0 - crop_ratio)) // 2 * 2)
                cx = rng.randint(0, max(0, width - cw))
                cy = rng.randint(0, max(0, height - ch))
                vf.append(f"crop={cw}:{ch}:{cx}:{cy}")
                vf.append(f"scale={width}:{height}:flags=lanczos")
                applied.append(f"微裁缩放({round(crop_ratio * 100, 1)}%)")
            bright = round(rng.uniform(*cfg["bright"]), 3)
            sat = round(rng.uniform(*cfg["sat"]), 3)
            vf.append(f"eq=brightness={bright}:saturation={sat}")
            applied.append(f"色彩微调(亮度{bright:+.3f}/饱和{sat:.2f})")
            if mirror:
                vf.append("hflip")
                applied.append("水平镜像")
            speed = round(rng.uniform(*cfg["speed"]), 4)
            if abs(speed - 1.0) > 0.001:
                vf.append(f"setpts={round(1.0 / speed, 5)}*PTS")
                if has_audio:
                    af.append(f"atempo={speed}")
                applied.append(f"微变速({speed:.3f}x)")

        # 保证宽高偶数
        vf.append("scale=trunc(iw/2)*2:trunc(ih/2)*2")

        out_name = f"mt_{uuid.uuid4().hex[:10]}_v{idx}.mp4"
        out_path = MEDIA_TOOLS_DIR / out_name
        cmd = [FFMPEG, "-y", "-v", "error"]
        trim_s = round(rng.uniform(0.0, cfg["trim"]), 3) if (level != "off" and duration > 3.0) else 0.0
        if trim_s > 0:
            cmd.extend(["-ss", f"{trim_s:.3f}"])
            applied.append(f"片头微裁({trim_s:.2f}s)")
        cmd.extend(["-i", str(src)])
        if trim_s > 0 and duration > trim_s + 1.5:
            cmd.extend(["-t", f"{duration - trim_s - min(0.15, trim_s):.3f}"])
        cmd.extend(["-vf", ",".join(vf)])
        if af and has_audio:
            cmd.extend(["-af", ",".join(af)])
        # 清除旧元数据 + 注入唯一指纹标识，确保文件 MD5 每次唯一
        unique_tag = uuid.uuid4().hex
        cmd.extend([
            "-map_metadata", "-1",
            "-metadata", f"comment=dw_dedup_{unique_tag}",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "22", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "128k",
            "-movflags", "+faststart",
            str(out_path),
        ])
        proc = run_media(cmd, capture_output=True, text=True, timeout=300)
        if proc.returncode != 0 or not out_path.is_file():
            raise RuntimeError(f"FFmpeg 处理失败：{(proc.stderr or '')[-300:]}")
        new_md5 = _file_md5(out_path)
        out_info = probe(out_path)
        outputs.append({
            "filename": out_name,
            "title": f"{base_stem} · 去重版#{idx}" if count > 1 else f"{base_stem} · 已处理",
            "url": f"/api/media-tools/file/{out_name}",
            "path": str(out_path),
            "duration": round(float(out_info.get("duration") or 0), 2),
            "sizeMB": round(out_path.stat().st_size / 1048576, 2),
            "sourceMd5": src_md5,
            "newMd5": new_md5,
            "md5Changed": new_md5 != src_md5,
            "applied": applied,
            "createdAt": now_iso(),
        })

    return {
        "ok": True,
        "sourceMd5": src_md5,
        "count": len(outputs),
        "items": outputs,
    }


def extract_preview_frame(source_path: Path) -> str:
    """提取视频首帧（~0.5s）返回 base64 data URL，供前端可视化鼠标框选水印区域。"""
    import base64
    import tempfile
    if not FFMPEG:
        raise RuntimeError("本机未检测到 FFmpeg")
    src = Path(source_path).expanduser().resolve()
    if not src.is_file():
        raise ValueError(f"找不到源视频文件：{src.name}")
    info = probe(src)
    dur = float(info.get("duration") or 0)
    at = min(0.5, max(0.0, dur * 0.1)) if dur > 0 else 0.0
    with tempfile.TemporaryDirectory(prefix="mt_frame_") as tmp:
        out_jpg = Path(tmp) / "frame.jpg"
        proc = run_media(
            [FFMPEG, "-y", "-v", "error", "-ss", f"{at:.3f}", "-i", str(src), "-frames:v", "1", "-vf", "scale=540:-2", "-q:v", "5", str(out_jpg)],
            capture_output=True, text=True, timeout=30,
        )
        if proc.returncode != 0 or not out_jpg.is_file():
            raise RuntimeError("提取预览帧失败")
        b64 = base64.b64encode(out_jpg.read_bytes()).decode("ascii")
        return f"data:image/jpeg;base64,{b64}"


def save_output_to_local_library(filename: str, title: str = "") -> dict:
    """将去重/去水印后的成品一键保存到本地上传库（local_uploads）。"""
    safe_name = Path(str(filename or "")).name
    src = (MEDIA_TOOLS_DIR / safe_name).resolve()
    if MEDIA_TOOLS_DIR.resolve() not in src.parents or not src.is_file():
        raise ValueError("找不到该处理成品文件")
    from .cloud_vault import save_uploaded_asset
    raw = src.read_bytes()
    saved = save_uploaded_asset(f"{title or src.stem}.mp4", raw, video_category="混剪快切", ai_tag="纯实拍")
    return saved
