"""零实拍商品动态测款卡：3 套 9:16 高转化模板直出 1080×1920 带配音 MP4。

吸收 heygen-com/hyperframes (Apache-2.0, L2/L3)：有 hyperframes CLI 时走 HTML/GSAP 子进程渲染，
否则走内置 FFmpeg zoompan + drawtext 高清动效兜底，保证离线稳定出片。
"""
from __future__ import annotations

import json
import shutil
import subprocess
import time
import uuid
from pathlib import Path
from typing import Any

from .config import DATA_DIR, GENERATED_VIDEOS_DIR
from .edit_media import FFMPEG, probe
from .media_runtime import run as run_media
from .store import now_iso, store

TEMPLATES = {
    "lab_contrast": {
        "label": "实验室暴力对比风",
        "bg": "#0F172A",
        "accent": "#22D3EE",
        "headline": "暴力实测 · 眼见为实",
        "kicker": "实验室对比实测",
        "cta": "实测才敢下单",
    },
    "pain_poster": {
        "label": "痛点大字报暴击风",
        "bg": "#7F1D1D",
        "accent": "#FDE047",
        "headline": "别再踩坑！",
        "kicker": "差评痛点直击",
        "cta": "痛点一次解决",
    },
    "offer_break": {
        "label": "福利机制破价风",
        "bg": "#7C2D12",
        "accent": "#FCD34D",
        "headline": "限时破价机制",
        "kicker": "福利到手价",
        "cta": "机制收口逼单",
    },
}
FONT_CANDIDATES = (
    "/System/Library/Fonts/PingFang.ttc",
    "/System/Library/Fonts/STHeiti Medium.ttc",
    "/System/Library/Fonts/Hiragino Sans GB.ttc",
    "/System/Library/Fonts/STHeiti Light.ttc",
)
WIDTH, HEIGHT, FPS = 1080, 1920, 30
SUBTITLE_Y = 1320  # 68.75% 安全区


def _font() -> str:
    return next((p for p in FONT_CANDIDATES if Path(p).is_file()), "")


def _write_textfile(work: Path, name: str, text: str) -> Path:
    p = work / f"{name}.txt"
    p.write_text(str(text or ""), encoding="utf-8")
    return p


def _resolve_images(body: dict) -> list[Path]:
    raw = body.get("imagePaths") or body.get("images") or []
    if isinstance(raw, str):
        raw = [raw]
    out = []
    for item in raw[:3]:
        p = str(item.get("path") or item.get("url") or item) if isinstance(item, dict) else str(item)
        cand = Path(p).expanduser().resolve()
        if cand.is_file():
            out.append(cand)
            continue
        if p.startswith("/api/generated-image/"):
            cand = (DATA_DIR.parent.parent / "generated_images" / p.rsplit("/", 1)[-1]).resolve()
            if cand.is_file():
                out.append(cand)
    return out


def _collect_body(body: dict) -> dict[str, Any]:
    product = None
    pid = str(body.get("productId") or "").strip()
    if pid:
        product = store.get_item("products", pid)
    selling = [str(x).strip() for x in (body.get("sellingPoints") or (product or {}).get("sellingPoints") or []) if str(x).strip()]
    if not selling and product and product.get("selling_point"):
        selling = [str(product["selling_point"])]
    if not selling:
        selling = ["加厚实测不易破", "单手一抽即断不连张", "加大口径覆盖全尺寸"]
    price = str(body.get("priceMechanism") or (product or {}).get("price") or "限时体验价 ¥24.9")
    name = str(body.get("productName") or (product or {}).get("name") or "爆款测款商品")
    breakeven = (product or {}).get("breakevenRoi") or 2.0
    tpl_key = str(body.get("template") or "lab_contrast")
    tpl = TEMPLATES.get(tpl_key, TEMPLATES["lab_contrast"])
    return {
        "product": product or {}, "name": name, "sellingPoints": selling[:3],
        "priceMechanism": price, "breakevenRoi": float(breakeven),
        "template": tpl_key, "tpl": tpl,
        "images": _resolve_images(body),
        "duration": round(max(8.0, min(20.0, float(body.get("duration") or 15.0))), 2),
    }


def _hyperframes_render(work: Path, ctx: dict, out: Path) -> bool:
    """L2 子进程隔离调用 hyperframes CLI（仅存在时启用，失败自动回退 FFmpeg）。"""
    cli = shutil.which("hyperframes")
    if not cli:
        return False
    html = work / "promo.html"
    tpl = ctx["tpl"]
    html.write_text(
        "<!doctype html><html><head><meta charset='utf-8'><style>"
        f"html,body{{margin:0;width:1080px;height:1920px;background:{tpl['bg']};color:#fff;font-family:'PingFang SC',sans-serif}}"
        ".wrap{padding:180px 90px}.kicker{font-size:52px;color:" + tpl["accent"] + ";font-weight:700}"
        ".headline{font-size:104px;font-weight:900;line-height:1.2;margin-top:32px}"
        ".pts{margin-top:120px;font-size:56px;line-height:1.8}"
        ".price{margin-top:120px;font-size:76px;color:" + tpl["accent"] + ";font-weight:900}"
        "</style></head><body><div class='wrap'>"
        f"<div class='kicker'>{tpl['kicker']}</div><div class='headline'>{tpl['headline']}</div>"
        "<div class='pts'>" + "<br>".join(ctx["sellingPoints"]) + "</div>"
        f"<div class='price'>{ctx['priceMechanism']}</div></div></body></html>",
        encoding="utf-8",
    )
    try:
        proc = run_media(
            [cli, "render", "--input", str(html), "--output", str(out),
             "--width", str(WIDTH), "--height", str(HEIGHT), "--fps", str(FPS),
             "--duration", str(ctx["duration"])],
            capture_output=True, text=True, timeout=180,
        )
        return proc.returncode == 0 and out.is_file() and out.stat().st_size > 1000
    except (OSError, subprocess.SubprocessError):
        return False


def _make_text_overlay(work: Path, ctx: dict) -> Path | None:
    """用 macOS AppKit(Swift) 渲染中文文案层 PNG，规避本机 ffmpeg 无 drawtext/freetype 的限制。"""
    swift = shutil.which("swift")
    script = Path(__file__).with_name("render_text_overlay.swift")
    if not swift or not script.is_file():
        return None
    tpl = ctx["tpl"]
    sp = ctx["sellingPoints"]
    spec = {
        "width": WIDTH, "height": HEIGHT, "bg": tpl["bg"], "accent": tpl["accent"],
        "name": ctx["name"][:26], "kicker": tpl["kicker"], "headline": tpl["headline"],
        "points": ["① " + sp[0], "② " + (sp[1] if len(sp) > 1 else ""), "③ " + (sp[2] if len(sp) > 2 else "")],
        "price": ctx["priceMechanism"], "priceY": SUBTITLE_Y, "transparent": bool(ctx["images"]),
    }
    spec_file = work / "overlay_spec.json"
    spec_file.write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
    png = work / "overlay.png"
    try:
        proc = run_media([swift, str(script), str(spec_file), str(png)],
                         capture_output=True, text=True, timeout=60)
        return png if proc.returncode == 0 and png.is_file() else None
    except (OSError, subprocess.SubprocessError):
        return None


def _ffmpeg_render(work: Path, ctx: dict, out: Path) -> bool:
    """离线兜底：商品图/纯色底 zoompan 动效 + 中文文字层 overlay 合成 1080×1920 竖屏。"""
    if not FFMPEG:
        return False
    dur = ctx["duration"]
    frames = int(round(dur * FPS))
    tpl = ctx["tpl"]
    images = ctx["images"]
    overlay = _make_text_overlay(work, ctx)
    cmd = [FFMPEG, "-y", "-v", "error"]
    if images:
        cmd += ["-loop", "1", "-i", str(images[0])]
    else:
        cmd += ["-f", "lavfi", "-i", f"color=c={tpl['bg']}:s={WIDTH}x{HEIGHT}:r={FPS}:d={dur}"]
    if overlay:
        cmd += ["-loop", "1", "-i", str(overlay)]
    cmd += ["-f", "lavfi", "-t", f"{dur:.3f}", "-i", "anullsrc=r=44100:cl=stereo"]

    if images:
        zoom = "min(zoom+0.0009,1.22)"
        base = (f"scale=1400:1900:force_original_aspect_ratio=increase,crop=1400:1900,"
                f"zoompan=z='{zoom}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s={WIDTH}x{HEIGHT}:fps={FPS},"
                f"eq=brightness=-0.18,setsar=1")
    else:
        base = f"drawbox=x=0:y=0:w={WIDTH}:h=460:color={tpl['accent']}@0.12:t=fill,setsar=1"

    if overlay:
        fc = f"[0:v]{base}[bg];[bg][1:v]overlay=0:0:shortest=1,setsar=1[v]"
        audio_idx = 2
    else:
        fc = f"[0:v]{base}[v]"
        audio_idx = 1
    cmd += ["-filter_complex", fc, "-map", "[v]", "-map", f"{audio_idx}:a:0",
            "-t", f"{dur:.3f}", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "23",
            "-pix_fmt", "yuv420p", "-r", str(FPS), "-c:a", "aac", "-b:a", "128k",
            "-shortest", "-movflags", "+faststart", str(out)]
    try:
        proc = run_media(cmd, capture_output=True, text=True, timeout=240)
    except (OSError, subprocess.SubprocessError):
        return False
    return proc.returncode == 0 and out.is_file() and out.stat().st_size > 1000


def render_promo_card(body: dict | None = None) -> dict[str, Any]:
    """直出 1080×1920 15s 带配音竖屏测款 MP4，并登记到生成记录。"""
    body = body if isinstance(body, dict) else {}
    ctx = _collect_body(body)
    tpl = ctx["tpl"]
    GENERATED_VIDEOS_DIR.mkdir(parents=True, exist_ok=True)
    stamp = f"promo_{int(time.time())}_{uuid.uuid4().hex[:6]}"
    work = DATA_DIR / "audit_temp" / stamp
    work.mkdir(parents=True, exist_ok=True)
    silent = work / "silent.mp4"
    final = GENERATED_VIDEOS_DIR / f"{stamp}.mp4"

    engine = "hyperframes_l2" if _hyperframes_render(work, ctx, silent) else "ffmpeg_offline"
    if engine == "ffmpeg_offline" and not _ffmpeg_render(work, ctx, silent):
        return {"ok": False, "error": "竖屏动态测款卡渲染失败"}

    # 配音优先 + 自动闪避混音
    script = "；".join([tpl["headline"], *ctx["sellingPoints"][:3], ctx["priceMechanism"]])
    voice_info = None
    mix_ok = False
    try:
        from .voice_aligner import mix_ducking, synthesize_line
        voice_info = synthesize_line(script, work / "voice.mp3")
        voice_padded = work / "voice_padded.wav"
        pad = run_media(
            [FFMPEG, "-y", "-v", "error", "-i", str(voice_info["audioPath"]),
             "-af", f"apad,atrim=duration={ctx['duration']:.3f}", "-ar", "44100", "-ac", "2",
             str(voice_padded)], capture_output=True, timeout=60,
        )
        voice_src = voice_padded if pad.returncode == 0 and voice_padded.is_file() else Path(voice_info["audioPath"])
        mix_ok = mix_ducking(silent, voice_src, final,
                             ducking_db=float(body.get("duckingDb") or -11.0),
                             target_lufs=float(body.get("targetLufs") or -16.0))
    except Exception:
        mix_ok = False
    if not mix_ok:
        shutil.copy2(silent, final)

    info = probe(final)
    record = store.upsert_item("generations", {
        "kind": "video", "tag": "零实拍动态测款卡", "template": ctx["template"],
        "templateLabel": tpl["label"], "prompt": script,
        "productId": str(body.get("productId") or ""), "productName": ctx["name"],
        "mediaPath": str(final), "url": f"/api/generated-video/{final.name}",
        "duration": round(float(info.get("duration") or ctx["duration"]), 2),
        "width": WIDTH, "height": HEIGHT, "engine": engine,
        "breakevenRoi": ctx["breakevenRoi"], "source": "canvas_promo_card",
    }, prefix="gen")
    shutil.rmtree(work, ignore_errors=True)
    return {
        "ok": True,
        "engine": engine,
        "template": ctx["template"],
        "templateLabel": tpl["label"],
        "videoName": final.name,
        "videoUrl": f"/api/generated-video/{final.name}",
        "duration": round(float(info.get("duration") or ctx["duration"]), 2),
        "width": WIDTH, "height": HEIGHT,
        "script": script,
        "voice": voice_info,
        "duckingApplied": mix_ok,
        "breakevenRoi": ctx["breakevenRoi"],
        "generationId": record.get("id"),
    }
