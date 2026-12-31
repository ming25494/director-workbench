"""《脑洞片场》2D 模板与分镜图渲染（纯标准库 + macOS AppKit 独立子进程）。

样式语法吸收 GitHub MIT 项目 phongtnit/remotion-templates 的剪辑语汇（零下载云端直读）：
Ken Burns / Parallax Pan / Whip Pan / Camera Shake / Letterbox / Split Screen /
Chart / Lower Third / Quote Card / End Card / Text Highlight / Film Burn。
ffmpeg 本机未启用 drawtext，服务进程也无 PIL/numpy；中文图形统一由 Swift/AppKit
独立进程按 JSON 规格绘制，视频运动与转场由 ffmpeg 独立进程完成。
"""
from __future__ import annotations

import html
import json
import re
import subprocess
from pathlib import Path

from .config import DATA_DIR

AIGC_DIR = DATA_DIR / "aigc"
BIN_DIR = AIGC_DIR / ".bin"

TEMPLATES = {
    "black_gold_fable": {
        "name": "黑金寓言（高对比鎏金）", "bg": "#08090C", "bg2": "#17130B",
        "accent": "#D4AF37", "secondary": "#8C6A1F", "text": "#F7E7B4", "art": "seal",
    },
    "flat_2d": {
        "name": "2D 扁平卡点（明快拼色）", "bg": "#111827", "bg2": "#1E293B",
        "accent": "#38BDF8", "secondary": "#F472B6", "text": "#F8FAFC", "art": "blocks",
    },
    "data_viz": {
        "name": "数据可视化（柱状/折线）", "bg": "#0A0F1E", "bg2": "#10213A",
        "accent": "#22D3EE", "secondary": "#F43F5E", "text": "#E2E8F0", "art": "chart",
    },
    "minimal_grid": {
        "name": "极简网格（杂志留白）", "bg": "#F5F3EE", "bg2": "#E8E4DA",
        "accent": "#111827", "secondary": "#DC2626", "text": "#111827", "art": "grid",
    },
    "cyber_neon": {
        "name": "赛博霓虹（扫描线/故障感）", "bg": "#060714", "bg2": "#1A0938",
        "accent": "#00F0FF", "secondary": "#FF2E93", "text": "#EAF9FF", "art": "neon",
    },
    "editorial_collage": {
        "name": "杂志拼贴（撕纸/色块）", "bg": "#F0EAD6", "bg2": "#DED3B4",
        "accent": "#E63946", "secondary": "#1D3557", "text": "#14213D", "art": "collage",
    },
    "retro_film": {
        "name": "胶片复古（暗角/颗粒）", "bg": "#1C1410", "bg2": "#3A261B",
        "accent": "#E9B872", "secondary": "#9C6644", "text": "#F7E8D0", "art": "film",
    },
    "ink_wash": {
        "name": "国潮水墨（留白/朱砂）", "bg": "#F4F1E8", "bg2": "#DCD6C4",
        "accent": "#B5342F", "secondary": "#2B2B2B", "text": "#1C1C1C", "art": "ink",
    },
}

# 镜头语法配方：每个镜头在构图/景别/运镜/转场/动效上形成真实剪辑节奏
SHOT_RECIPES = [
    {"layout": "wide",       "art": "halo",    "motion": "push",    "transition": "cut",      "tag": "开场全景"},
    {"layout": "split",      "art": "blocks",  "motion": "whip",    "transition": "slideleft","tag": "正反打分屏"},
    {"layout": "chart",      "art": "chart",   "motion": "pull",    "transition": "wipeleft", "tag": "数据特写"},
    {"layout": "lower_third","art": "grid",    "motion": "pan",     "transition": "cut",      "tag": "人物出镜字幕条"},
    {"layout": "quote",      "art": "seal",    "motion": "pulse",   "transition": "flash",    "tag": "金句重击"},
    {"layout": "split",      "art": "neon",    "motion": "shake",   "transition": "cut",      "tag": "冲突对切"},
    {"layout": "wide",       "art": "wave",    "motion": "drift",   "transition": "fade",     "tag": "情绪缓推"},
    {"layout": "end_card",   "art": "seal",    "motion": "pull",    "transition": "fade",     "tag": "落版定格"},
]

MOTIONS = ["push", "pull", "pan", "whip", "pulse", "shake", "drift"]
TRANSITIONS = ["cut", "fade", "wipeleft", "slideleft", "flash", "iris"]

DEFAULT_GLOBAL = {
    "aspect": "16:9", "width": 1280, "height": 720, "duration": 12.0, "fps": 30,
    "template": "black_gold_fable", "style": "黑金寓言 · 高对比扁平插画",
    "palette": "黑金 + 暗红点缀",
    "bgm": "/Users/a11/orca/projects/电商寓言复刻/separated/htdemucs/bgm_orig/no_vocals.wav",
    "voice": "zh-CN-YunyangNeural", "subtitleStyle": "底部居中 · 描边粗体 · 关键词高亮",
    "narration": "", "duckingDb": -9.0, "duckingFade": 0.18,
}

PACKAGE_FIELDS = [
    ("创意概念", "concept"), ("视觉风格", "visualStyle"), ("角色设定", "characters"),
    ("场景与道具", "scenes"), ("镜头语言", "camera"), ("字幕花字", "captions"),
    ("声音设计", "sound"), ("负面词", "negative"),
]

SWIFT_SOURCE = r'''import AppKit
import Foundation

struct FrameSpec: Decodable {
    let out: String
    let template: String
    let bg: String
    let bg2: String
    let accent: String
    let secondary: String
    let text: String
    let art: String
    let layout: String
    let motion: String
    let kicker: String
    let title: String
    let subtitle: String
    let caption: String
    let badge: String
    let lowerThird: String
    let progress: Double
    let bars: [Double]
    let seed: Int
}
struct BatchSpec: Decodable { let width: Int; let height: Int; let frames: [FrameSpec] }

func hexColor(_ s: String, _ alpha: CGFloat = 1.0) -> NSColor {
    let h = s.trimmingCharacters(in: CharacterSet(charactersIn: "#"))
    guard h.count == 6, let v = Int(h, radix: 16) else { return NSColor.black }
    return NSColor(calibratedRed: CGFloat((v >> 16) & 255)/255.0,
                   green: CGFloat((v >> 8) & 255)/255.0,
                   blue: CGFloat(v & 255)/255.0, alpha: alpha)
}

// top 为自上而下的视觉坐标；AppKit 未翻转上下文 draw(in:) 从 rect 左上角起排
func drawText(_ text: String, _ font: NSFont, _ color: NSColor,
              _ x: CGFloat, _ top: CGFloat, _ w: CGFloat, _ h: CGFloat,
              align: NSTextAlignment = .left) {
    let para = NSMutableParagraphStyle()
    para.alignment = align
    para.lineBreakMode = .byCharWrapping
    let attrs: [NSAttributedString.Key: Any] = [.font: font, .foregroundColor: color, .paragraphStyle: para]
    let str = NSAttributedString(string: text, attributes: attrs)
    let sz = str.size()
    str.draw(in: NSRect(x: x, y: h - top - sz.height, width: w, height: sz.height))
}

func textHeight(_ text: String, _ font: NSFont, _ w: CGFloat) -> CGFloat {
    let para = NSMutableParagraphStyle()
    para.alignment = .center
    para.lineBreakMode = .byCharWrapping
    return NSAttributedString(string: text, attributes: [.font: font, .paragraphStyle: para]).size().height
}

func wrap(_ text: String, _ maxChars: Int) -> String {
    let chars = Array(text)
    if chars.count <= maxChars { return text }
    var lines: [String] = []
    var cur: [Character] = []
    for c in chars {
        cur.append(c)
        if cur.count >= maxChars { lines.append(String(cur)); cur = [] }
    }
    if !cur.isEmpty { lines.append(String(cur)) }
    return lines.joined(separator: "\n")
}

func rounded(_ x: CGFloat, _ y: CGFloat, _ w: CGFloat, _ h: CGFloat, _ r: CGFloat, _ color: NSColor) {
    color.setFill()
    NSBezierPath(roundedRect: NSRect(x: x, y: y, width: w, height: h), xRadius: r, yRadius: r).fill()
}

func renderFrame(_ f: FrameSpec, _ w: CGFloat, _ h: CGFloat) -> NSImage {
    let img = NSImage(size: NSSize(width: w, height: h))
    img.lockFocus()
    let bg = hexColor(f.bg), bg2 = hexColor(f.bg2), acc = hexColor(f.accent)
    let sec = hexColor(f.secondary), ink = hexColor(f.text)
    let grad = NSGradient(starting: bg, ending: bg2)
    grad?.draw(in: NSRect(x: 0, y: 0, width: w, height: h), angle: 270)
    let s = CGFloat(max(1, f.seed))
    let prog = CGFloat(min(max(f.progress, 0.0), 1.0))
    let darkTheme = (f.bg.lowercased() == "#f5f3ee" || f.bg.lowercased() == "#f0ead6" || f.bg.lowercased() == "#f4f1e8")
    let pillBg = darkTheme ? NSColor.black.withAlphaComponent(0.80) : NSColor.black.withAlphaComponent(0.68)

    // ---------- 背景图形层（风格语法） ----------
    if f.art == "chart" || f.layout == "chart" {
        for i in 0..<12 {
            NSColor.white.withAlphaComponent(darkTheme ? 0.10 : 0.06).setFill()
            NSRect(x: w * CGFloat(i) / 12.0, y: 0, width: 1, height: h).fill()
        }
        for i in 0..<7 {
            NSColor.white.withAlphaComponent(darkTheme ? 0.10 : 0.06).setFill()
            NSRect(x: 0, y: h * CGFloat(i) / 7.0, width: w, height: 1).fill()
        }
        let bars = f.bars.isEmpty ? [0.32, 0.55, 0.48, 0.78, 0.64, 0.92] : f.bars
        let bw = (w * 0.72) / CGFloat(bars.count)
        for (i, val) in bars.enumerated() {
            let bh = h * 0.30 * CGFloat(min(max(val, 0.05), 1.0))
            let bx = w * 0.14 + CGFloat(i) * bw + bw * 0.16
            let by = h * 0.60
            rounded(bx, by, bw * 0.68, bh, 6, (i == bars.count - 1 ? sec : acc).withAlphaComponent(0.82))
        }
        // 趋势线
        let line = NSBezierPath()
        for (i, val) in bars.enumerated() {
            let px = w * 0.14 + CGFloat(i) * bw + bw * 0.50
            let py = h * 0.60 + h * 0.30 * (1.0 - CGFloat(min(max(val, 0.05), 1.0)))
            if i == 0 { line.move(to: NSPoint(x: px, y: py)) } else { line.line(to: NSPoint(x: px, y: py)) }
        }
        sec.withAlphaComponent(0.95).setStroke()
        line.lineWidth = 4
        line.stroke()
    } else if f.art == "neon" {
        for i in 0..<18 {
            let x = w * CGFloat(i) / 18.0
            NSColor.white.withAlphaComponent(0.05).setFill()
            NSRect(x: x, y: 0, width: 1, height: h).fill()
        }
        acc.withAlphaComponent(0.18).setStroke()
        for i in 0..<4 {
            let r = NSBezierPath(ovalIn: NSRect(x: w * 0.5 - CGFloat(i + 1) * 60,
                                                y: h * 0.5 - CGFloat(i + 1) * 60,
                                                width: CGFloat(i + 1) * 120, height: CGFloat(i + 1) * 120))
            r.lineWidth = 2
            r.stroke()
        }
        sec.withAlphaComponent(0.85).setFill()
        NSRect(x: 0, y: h - 6, width: w * prog, height: 6).fill()
    } else if f.art == "collage" {
        acc.withAlphaComponent(0.90).setFill()
        let p = NSBezierPath()
        p.move(to: NSPoint(x: w * 0.58, y: h * 0.18))
        p.line(to: NSPoint(x: w * 0.92, y: h * 0.24))
        p.line(to: NSPoint(x: w * 0.88, y: h * 0.70))
        p.line(to: NSPoint(x: w * 0.55, y: h * 0.64))
        p.close()
        p.fill()
        sec.withAlphaComponent(0.75).setFill()
        NSBezierPath(ovalIn: NSRect(x: w * 0.06 + (s.truncatingRemainder(dividingBy: 5)) * 9,
                                    y: h * 0.26, width: h * 0.24, height: h * 0.24)).fill()
    } else if f.art == "film" {
        for i in 0..<Int(h / 5) {
            NSColor.black.withAlphaComponent(0.045).setFill()
            NSRect(x: 0, y: CGFloat(i * 5), width: w, height: 1).fill()
        }
        acc.withAlphaComponent(0.12).setFill()
        NSBezierPath(ovalIn: NSRect(x: w * 0.64, y: h * 0.22, width: h * 0.46, height: h * 0.46)).fill()
        NSColor.black.withAlphaComponent(0.42).setFill()
        NSRect(x: 0, y: h - 26, width: w, height: 26).fill()
        NSRect(x: 0, y: 0, width: w, height: 26).fill()
    } else if f.art == "ink" {
        sec.withAlphaComponent(0.10).setFill()
        NSBezierPath(ovalIn: NSRect(x: w * 0.58 + (s.truncatingRemainder(dividingBy: 3)) * 16,
                                    y: h * 0.14, width: h * 0.50, height: h * 0.50)).fill()
        acc.withAlphaComponent(0.65).setFill()
        rounded(w * 0.70, h * 0.22, 62, 62, 8, acc.withAlphaComponent(0.85))
        acc.withAlphaComponent(0.70).setStroke()
        let frame = NSBezierPath(roundedRect: NSRect(x: 40, y: 28, width: w - 80, height: h - 56), xRadius: 4, yRadius: 4)
        frame.lineWidth = 1.5
        frame.stroke()
    } else if f.art == "seal" {
        acc.withAlphaComponent(0.16).setStroke()
        NSBezierPath(ovalIn: NSRect(x: w * 0.62, y: h * 0.20, width: h * 0.50, height: h * 0.50)).stroke()
        acc.withAlphaComponent(0.10).setFill()
        NSBezierPath(ovalIn: NSRect(x: w * 0.66, y: h * 0.24, width: h * 0.42, height: h * 0.42)).fill()
        acc.withAlphaComponent(0.45).setStroke()
        let frame = NSBezierPath(roundedRect: NSRect(x: 34, y: 30, width: w - 68, height: h - 60), xRadius: 6, yRadius: 6)
        frame.lineWidth = 2
        frame.stroke()
        acc.withAlphaComponent(0.85).setFill()
        NSRect(x: 0, y: h - 5, width: w * prog, height: 5).fill()
    } else if f.art == "grid" {
        for i in 0..<16 {
            NSColor.black.withAlphaComponent(0.05).setFill()
            NSRect(x: w * CGFloat(i) / 16.0, y: 0, width: 1, height: h).fill()
        }
        for i in 0..<9 {
            NSColor.black.withAlphaComponent(0.05).setFill()
            NSRect(x: 0, y: h * CGFloat(i) / 9.0, width: w, height: 1).fill()
        }
        acc.withAlphaComponent(0.88).setFill()
        NSRect(x: w * 0.08, y: h * 0.70, width: w * 0.84 * max(prog, 0.08), height: 10).fill()
        sec.withAlphaComponent(0.75).setFill()
        NSBezierPath(ovalIn: NSRect(x: w * 0.74 + (s.truncatingRemainder(dividingBy: 5)) * 8,
                                    y: h * 0.24, width: h * 0.24, height: h * 0.24)).fill()
    } else {
        acc.withAlphaComponent(0.20).setFill()
        rounded(w * 0.56, h * 0.18, w * 0.36, h * 0.34, 24, acc.withAlphaComponent(0.20))
        sec.withAlphaComponent(0.65).setFill()
        NSBezierPath(ovalIn: NSRect(x: w * 0.08 + (s.truncatingRemainder(dividingBy: 4)) * 10,
                                    y: h * 0.36, width: h * 0.22, height: h * 0.22)).fill()
        acc.withAlphaComponent(0.9).setFill()
        NSRect(x: 0, y: 0, width: w * prog, height: 6).fill()
    }

    // ---------- 构图层：分屏 / 下三分之一 / 画中画 / 宽银幕 ----------
    if f.layout == "split" {
        acc.withAlphaComponent(0.90).setFill()
        NSRect(x: w * 0.5 - 3, y: 0, width: 6, height: h).fill()
        sec.withAlphaComponent(0.22).setFill()
        NSRect(x: w * 0.5 + 3, y: 0, width: w * 0.5 - 3, height: h).fill()
        rounded(w * 0.56, h * 0.24, w * 0.36, h * 0.34, 16, acc.withAlphaComponent(0.24))
    }
    if f.layout == "lower_third" || !f.lowerThird.isEmpty {
        let barH: CGFloat = 86
        let barY = h - barH - 118
        acc.withAlphaComponent(0.92).setFill()
        NSRect(x: 0, y: barY, width: 12, height: barH).fill()
        pillBg.setFill()
        NSRect(x: 12, y: barY, width: w * 0.62, height: barH).fill()
        drawText(f.lowerThird.isEmpty ? f.kicker : f.lowerThird,
                 NSFont.systemFont(ofSize: max(18, w * 0.022), weight: .bold),
                 .white, 36, h - barY - barH + 22, w * 0.58, h)
    }
    if f.layout == "end_card" {
        acc.withAlphaComponent(0.55).setStroke()
        let c = NSBezierPath(ovalIn: NSRect(x: w * 0.5 - 120, y: h * 0.5 - 120, width: 240, height: 240))
        c.lineWidth = 2
        c.stroke()
    }
    if f.layout == "quote" {
        drawText("“", NSFont.systemFont(ofSize: 150, weight: .heavy), acc.withAlphaComponent(0.35),
                 48, h * 0.14, 180, h)
    }

    // ---------- 文字层 ----------
    if !f.kicker.isEmpty {
        drawText(f.kicker, NSFont.systemFont(ofSize: max(15, w * 0.014), weight: .semibold),
                 acc, 56, 44, w * 0.65, h)
    }
    if !f.badge.isEmpty {
        drawText(f.badge, NSFont.systemFont(ofSize: max(13, w * 0.011), weight: .bold),
                 ink.withAlphaComponent(0.75), w * 0.66, 44, w * 0.28, h, align: .right)
    }

    let titleSize = max(28, min(w * 0.052, h * 0.092)) * (f.title.count > 20 ? 0.74 : 1.0)
    let titleFont = NSFont.systemFont(ofSize: titleSize, weight: .heavy)
    let titleStr = wrap(f.title, w > h ? 18 : 12)
    let titleTop: CGFloat = (f.layout == "chart" || f.layout == "lower_third") ? h * 0.15 : h * 0.26
    let th = textHeight(titleStr, titleFont, w - 120)
    let titleX: CGFloat = f.layout == "split" ? 56 : 60
    let titleW: CGFloat = f.layout == "split" ? w * 0.42 : w - 120
    drawText(titleStr, titleFont, ink, titleX, titleTop, titleW, h, align: f.layout == "split" ? .left : .center)
    if !f.subtitle.isEmpty {
        let subTop = titleTop + th + 22
        if subTop < h * 0.72 {
            drawText(wrap(f.subtitle, w > h ? 28 : 18),
                     NSFont.systemFont(ofSize: max(16, w * 0.021), weight: .medium),
                     ink.withAlphaComponent(0.82), titleX, subTop, titleW, h,
                     align: f.layout == "split" ? .left : .center)
        }
    }
    if !f.caption.isEmpty {
        let capText = wrap(f.caption, w > h ? 30 : 20)
        let capFont = NSFont.systemFont(ofSize: max(17, w * 0.024), weight: .bold)
        let para = NSMutableParagraphStyle()
        para.alignment = .center
        para.lineBreakMode = .byCharWrapping
        let cs = NSAttributedString(string: capText, attributes: [.font: capFont, .paragraphStyle: para]).size()
        let bw = min(w - 80, cs.width + 56)
        let bh = max(56, cs.height + 26)
        let boxTop = h - bh - 42
        rounded((w - bw)/2, 42, bw, bh, 14, pillBg)
        acc.withAlphaComponent(0.9).setFill()
        NSRect(x: (w - bw)/2 + 12, y: 42 + (bh - 24)/2, width: 4, height: 24).fill()
        drawText(capText, capFont, .white, (w - bw)/2 + 26, boxTop + 12, bw - 44, h)
    }
    img.unlockFocus()
    return img
}

let args = CommandLine.arguments
guard args.count >= 3 else { fputs("usage: aigc_frame_renderer <spec.json> <outdir>\n", stderr); exit(2) }
let data = try Data(contentsOf: URL(fileURLWithPath: args[1]))
let spec = try JSONDecoder().decode(BatchSpec.self, from: data)
try FileManager.default.createDirectory(atPath: args[2], withIntermediateDirectories: true)
for f in spec.frames {
    let image = renderFrame(f, CGFloat(spec.width), CGFloat(spec.height))
    guard let tiff = image.tiffRepresentation,
          let rep = NSBitmapImageRep(data: tiff),
          let png = rep.representation(using: .png, properties: [:]) else {
        fputs("png encode failed\n", stderr); exit(3)
    }
    try png.write(to: URL(fileURLWithPath: f.out))
}
print("OK \(spec.frames.count)")
'''


def ensure_renderer() -> Path:
    BIN_DIR.mkdir(parents=True, exist_ok=True)
    src = BIN_DIR / "aigc_frame_renderer.swift"
    exe = BIN_DIR / "aigc_frame_renderer"
    if not src.is_file() or src.read_text(encoding="utf-8") != SWIFT_SOURCE:
        src.write_text(SWIFT_SOURCE, encoding="utf-8")
    if not exe.is_file() or exe.stat().st_mtime < src.stat().st_mtime:
        r = subprocess.run(["/usr/bin/swiftc", "-O", str(src), "-o", str(exe)],
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=180)
        if r.returncode != 0:
            raise RuntimeError("Swift 渲染器编译失败: " + r.stderr.decode("utf-8", errors="ignore")[-1000:])
    return exe


def resolve_template(name: str) -> dict:
    return dict(TEMPLATES.get(name) or TEMPLATES["black_gold_fable"])


def aspect_size(settings: dict) -> tuple[int, int]:
    return (720, 1280) if str(settings.get("aspect") or "16:9") == "9:16" else (1280, 720)


def default_timeline(package: dict, settings: dict, count: int = 6) -> list[dict]:
    """按镜头语法配方生成 varied shots：构图、景别、运镜、转场逐镜切换。"""
    duration = float(settings.get("duration") or 12.0)
    n = max(2, min(24, int(count or 6)))
    step = round(duration / n, 3)
    concept = str(package.get("concept") or "").strip()
    pool = [x.strip() for x in re.split(r"[｜|。；;，,\n]+", concept) if x.strip()]
    pool = pool or [concept or "脑洞片场"]
    elements = []
    for i in range(n):
        recipe = SHOT_RECIPES[i % len(SHOT_RECIPES)]
        start = round(i * step, 3)
        end = round(duration if i == n - 1 else (i + 1) * step, 3)
        text = pool[i % len(pool)][:90]
        cap = pool[i % len(pool)][:48] if i % 2 == 0 else ""
        elements.append({
            "id": f"el_{i + 1:02d}", "type": "shot", "start": start, "end": end,
            "text": text, "caption": cap, "asset": "",
            "template": str(settings.get("template") or "black_gold_fable"),
            "params": {"motion": recipe["motion"], "transition": recipe["transition"],
                       "layout": recipe["layout"], "art": recipe["art"],
                       "tag": recipe["tag"], "seed": i + 1},
        })
    return elements


def _active_caption(timeline: list[dict], t0: float, t1: float) -> str:
    mid = (t0 + t1) / 2
    for el in timeline:
        s, e = float(el.get("start") or 0), float(el.get("end") or 0)
        if s <= mid < e:
            if str(el.get("caption") or "").strip():
                return str(el["caption"]).strip()
            if el.get("type") == "subtitle" and str(el.get("text") or "").strip():
                return str(el["text"]).strip()
    return ""


def build_frame_specs(project: dict, slots: list[dict] | None = None, indices: list[int] | None = None) -> tuple[list[dict], int, int]:
    settings = project.get("settings") or DEFAULT_GLOBAL
    package = project.get("package") or {}
    timeline = project.get("timeline") or []
    w, h = aspect_size(settings)
    shots = [e for e in timeline if e.get("type") in ("shot", "visual", "subtitle")] or timeline
    if slots is None:
        src = [e for e in timeline if e.get("type") in ("shot", "visual")] or timeline
        if not src:
            src = default_timeline(package, settings)
        if indices:
            src = [src[i] for i in indices if 0 <= i < len(src)]
        slots = src
    specs = []
    for i, el in enumerate(slots):
        t0, t1 = float(el.get("start") or 0), float(el.get("end") or 0)
        params = el.get("params") or {}
        recipe = SHOT_RECIPES[i % len(SHOT_RECIPES)]
        layout = params.get("layout") or recipe["layout"]
        art = params.get("art") or resolve_template(settings.get("template")).get("art") or recipe["art"]
        sub_tpl = resolve_template(el.get("template") or settings.get("template"))
        cap = str(el.get("caption") or "").strip() or _active_caption(timeline, t0, t1)
        raw_title = str(el.get("text") or "").strip() or str(package.get("concept") or "脑洞片场")
        title = re.split(r"[｜|。；;，,]", raw_title)[0].strip()[:36] or raw_title[:36]
        bars = [round(0.25 + ((i * 7 + j * 13) % 17) / 22.0, 2) for j in range(6)]
        specs.append({
            "out": "",
            "template": el.get("template") or settings.get("template") or "black_gold_fable",
            "bg": sub_tpl["bg"], "bg2": sub_tpl["bg2"], "accent": sub_tpl["accent"],
            "secondary": sub_tpl["secondary"], "text": sub_tpl["text"], "art": art,
            "layout": layout, "motion": params.get("motion") or recipe["motion"],
            "kicker": f"SHOT {i + 1:02d}  ·  {t0:.2f}s - {t1:.2f}s  ·  {params.get('tag') or recipe['tag']}",
            "title": title,
            "subtitle": str(package.get("visualStyle") or settings.get("style") or "")[:42],
            "caption": cap[:60],
            "badge": str(el.get("template") or settings.get("template") or "").upper(),
            "lowerThird": str(el.get("text") or "")[:32] if layout == "lower_third" else "",
            "progress": round((i + 1) / max(1, len(slots)), 3),
            "bars": bars, "seed": i + 1,
        })
    return specs, w, h


def render_frames(project: dict, out_dir: Path, slots: list[dict] | None = None,
                  prefix: str = "shot_", indices: list[int] | None = None) -> list[dict]:
    """通用帧渲染：slots 可为分镜镜头或剪切后的字幕子镜头。"""
    out_dir.mkdir(parents=True, exist_ok=True)
    specs, w, h = build_frame_specs(project, slots, indices)
    if not specs:
        return []
    exe = ensure_renderer()
    spec_path = out_dir / f"{prefix}spec.json"
    for idx, sp in enumerate(specs):
        sp["out"] = str(out_dir / f"{prefix}{idx + 1:03d}.png")
    spec_path.write_text(json.dumps({"width": w, "height": h, "frames": specs}, ensure_ascii=False), encoding="utf-8")
    r = subprocess.run([str(exe), str(spec_path), str(out_dir)],
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=300)
    if r.returncode != 0:
        raise RuntimeError("分镜渲染失败: " + r.stderr.decode("utf-8", errors="ignore")[-1000:])
    pid = str(project.get("id") or "")
    src = slots or [e for e in (project.get("timeline") or []) if e.get("type") in ("shot", "visual")] or []
    result = []
    for idx, sp in enumerate(specs):
        p = Path(sp["out"])
        orig_idx = indices[idx] if indices else idx
        el = src[orig_idx] if orig_idx < len(src) else {}
        result.append({
            "index": orig_idx + 1, "start": float(el.get("start") or 0),
            "end": float(el.get("end") or 0),
            "text": sp["title"], "caption": sp["caption"],
            "layout": sp["layout"], "motion": sp["motion"],
            "path": str(p),
            "url": f"/api/aigc/file/projects/{pid}/storyboard/{p.name}",
        })
    try:
        spec_path.unlink()
    except OSError:
        pass
    return result


def render_storyboard_frames(project: dict, out_dir: Path, indices: list[int] | None = None) -> list[dict]:
    return render_frames(project, out_dir, slots=None, prefix="shot_", indices=indices)


def storyboard_wall_html(project: dict, frames: list[dict]) -> str:
    pid = html.escape(str(project.get("id") or ""))
    name = html.escape(str(project.get("name") or "脑洞片场"))
    settings = project.get("settings") or {}
    aspect = str(settings.get("aspect") or "16:9")
    tpl_key = str(settings.get("template") or "black_gold_fable")
    tpl_info = TEMPLATES.get(tpl_key) or TEMPLATES["black_gold_fable"]
    tpl_name = html.escape(str(tpl_info.get("name") or tpl_key))
    duration = float(settings.get("duration") or (frames[-1].get("end") if frames else 0) or 0)
    beat = project.get("beatSync") or {}
    beat_badge = ""
    if beat:
        err = float(beat.get("maxCutError") or 0)
        beat_badge = f'<span class="pill ok">强拍吸附 · 最大误差 {err:.2f}s</span>'
    ratio_css = "9 / 16" if aspect == "9:16" else "16 / 9"
    grid_min = "220px" if aspect == "9:16" else "310px"
    cards = []
    for f in frames:
        idx = int(f.get("index") or 0)
        url = html.escape(f.get("url") or "")
        st = float(f.get("start") or 0)
        en = float(f.get("end") or 0)
        layout = html.escape(str(f.get("layout") or "wide"))
        motion = html.escape(str(f.get("motion") or "push"))
        text = html.escape(str(f.get("text") or ""))
        cap = html.escape(str(f.get("caption") or ""))
        cards.append(
            f'<article class="shot-card" data-idx="{idx}" data-url="{url}" data-time="{st:.2f}s - {en:.2f}s" '
            f'data-text="{text}" data-cap="{cap}">'
            f'<div class="thumb-wrap" onclick="openLightbox(this.parentElement)">'
            f'<img src="{url}" alt="SHOT {idx:02d}" loading="lazy">'
            f'<span class="shot-num">#{idx:02d}</span>'
            f'<span class="shot-tc">{st:.2f}s – {en:.2f}s</span>'
            f'<span class="shot-zoom">🔍 放大审片</span>'
            f'</div>'
            f'<div class="shot-body">'
            f'<div class="shot-tags"><span class="tag">{layout}</span><span class="tag">{motion}</span><span class="tag dur">{max(0.0, en - st):.2f}s</span></div>'
            f'<p class="shot-text">{text or "—"}</p>'
            + (f'<p class="shot-cap">「{cap}」</p>' if cap else '')
            + '</div></article>'
        )
    empty_html = '<div class="empty">当前项目尚无分镜图，请先在脑洞片场生成分镜。</div>'
    return f"""<!doctype html>
<html lang="zh-CN" data-wall-theme="dark">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'%3E%3Crect width='32' height='32' rx='8' fill='%232563eb'/%3E%3C/svg%3E">
<title>分镜审片墙 · {name}</title>
<style>
  :root {{
    --w-bg: #0b1120; --w-surface: #131c2e; --w-surface-2: #1b273d; --w-border: #25344d;
    --w-text: #f1f5f9; --w-muted: #94a3b8; --w-accent: #3b82f6; --w-gold: #f5c542;
    --w-cap: #93c5fd; --w-ok-bg: rgba(16,185,129,.16); --w-ok: #34d399;
  }}
  html[data-wall-theme="light"] {{
    --w-bg: #f4f6f9; --w-surface: #ffffff; --w-surface-2: #f8fafc; --w-border: #e2e8f0;
    --w-text: #0f172a; --w-muted: #64748b; --w-accent: #2563eb; --w-gold: #b45309;
    --w-cap: #1d4ed8; --w-ok-bg: #ecfdf5; --w-ok: #059669;
  }}
  * {{ box-sizing: border-box; }}
  body {{ margin: 0; background: var(--w-bg); color: var(--w-text); font: 13.5px/1.55 -apple-system,BlinkMacSystemFont,"PingFang SC","Helvetica Neue",sans-serif; }}
  .topbar {{ position: sticky; top: 0; z-index: 20; backdrop-filter: blur(12px); background: color-mix(in srgb, var(--w-surface) 88%, transparent); border-bottom: 1px solid var(--w-border); padding: 14px 24px; display: flex; align-items: center; justify-content: space-between; gap: 16px; flex-wrap: wrap; }}
  .title-box h1 {{ margin: 0; font-size: 18px; font-weight: 700; display: flex; align-items: center; gap: 8px; }}
  .meta-row {{ display: flex; align-items: center; gap: 8px; flex-wrap: wrap; margin-top: 5px; font-size: 12px; color: var(--w-muted); }}
  .pill {{ display: inline-flex; align-items: center; gap: 4px; padding: 2px 9px; border-radius: 999px; background: var(--w-surface-2); border: 1px solid var(--w-border); color: var(--w-text); font-size: 11.5px; font-weight: 600; }}
  .pill.ok {{ background: var(--w-ok-bg); color: var(--w-ok); border-color: transparent; }}
  .actions {{ display: flex; align-items: center; gap: 8px; }}
  .btn {{ height: 32px; padding: 0 12px; border-radius: 8px; border: 1px solid var(--w-border); background: var(--w-surface-2); color: var(--w-text); font-size: 12px; font-weight: 600; cursor: pointer; text-decoration: none; display: inline-flex; align-items: center; gap: 5px; }}
  .btn:hover {{ border-color: var(--w-accent); }}
  .wrap {{ max-width: 1520px; margin: 0 auto; padding: 22px 24px 48px; }}
  .grid {{ display: grid; grid-template-columns: repeat(auto-fill, minmax({grid_min}, 1fr)); gap: 16px; }}
  .shot-card {{ background: var(--w-surface); border: 1px solid var(--w-border); border-radius: 12px; overflow: hidden; display: flex; flex-direction: column; transition: transform .16s ease, border-color .16s ease, box-shadow .16s ease; }}
  .shot-card:hover {{ transform: translateY(-2px); border-color: var(--w-accent); box-shadow: 0 12px 28px rgba(0,0,0,.22); }}
  .thumb-wrap {{ position: relative; aspect-ratio: {ratio_css}; background: #05070d; overflow: hidden; cursor: zoom-in; }}
  .thumb-wrap img {{ width: 100%; height: 100%; object-fit: cover; display: block; transition: transform .25s ease; }}
  .shot-card:hover .thumb-wrap img {{ transform: scale(1.02); }}
  .shot-num {{ position: absolute; top: 9px; left: 9px; padding: 2px 8px; border-radius: 6px; background: rgba(15,23,42,.82); color: #fff; font-size: 11.5px; font-weight: 700; letter-spacing: .04em; backdrop-filter: blur(6px); }}
  .shot-tc {{ position: absolute; top: 9px; right: 9px; padding: 2px 8px; border-radius: 6px; background: rgba(15,23,42,.76); color: #e2e8f0; font-size: 11px; font-variant-numeric: tabular-nums; backdrop-filter: blur(6px); }}
  .shot-zoom {{ position: absolute; right: 9px; bottom: 9px; padding: 4px 9px; border-radius: 7px; background: rgba(37,99,235,.9); color: #fff; font-size: 11px; font-weight: 600; opacity: 0; transition: opacity .15s; }}
  .thumb-wrap:hover .shot-zoom {{ opacity: 1; }}
  .shot-body {{ padding: 12px 14px 14px; display: flex; flex-direction: column; gap: 7px; flex: 1; }}
  .shot-tags {{ display: flex; gap: 6px; flex-wrap: wrap; }}
  .tag {{ font-size: 11px; padding: 1px 7px; border-radius: 5px; background: var(--w-surface-2); border: 1px solid var(--w-border); color: var(--w-muted); }}
  .tag.dur {{ margin-left: auto; color: var(--w-gold); font-variant-numeric: tabular-nums; }}
  .shot-text {{ margin: 0; font-size: 13px; color: var(--w-text); line-height: 1.5; }}
  .shot-cap {{ margin: 0; font-size: 12px; color: var(--w-cap); padding: 5px 8px; border-radius: 6px; background: var(--w-surface-2); }}
  .empty {{ padding: 48px; text-align: center; color: var(--w-muted); border: 1px dashed var(--w-border); border-radius: 12px; }}
  .lb {{ position: fixed; inset: 0; z-index: 60; background: rgba(5,8,18,.88); backdrop-filter: blur(8px); display: none; align-items: center; justify-content: center; padding: 24px; }}
  .lb.open {{ display: flex; }}
  .lb-inner {{ max-width: 1100px; width: 100%; background: var(--w-surface); border: 1px solid var(--w-border); border-radius: 14px; overflow: hidden; box-shadow: 0 24px 60px rgba(0,0,0,.5); }}
  .lb-head {{ display: flex; align-items: center; justify-content: space-between; padding: 12px 16px; border-bottom: 1px solid var(--w-border); }}
  .lb-media {{ background: #000; display: flex; align-items: center; justify-content: center; max-height: 68vh; }}
  .lb-media img {{ max-width: 100%; max-height: 68vh; object-fit: contain; display: block; }}
  .lb-foot {{ padding: 12px 16px; border-top: 1px solid var(--w-border); display: flex; justify-content: space-between; align-items: center; gap: 12px; flex-wrap: wrap; }}
</style>
</head>
<body>
  <header class="topbar">
    <div class="title-box">
      <h1>🎬 分镜审片墙 · {name}</h1>
      <div class="meta-row">
        <span class="pill">{html.escape(aspect)}</span>
        <span class="pill">{tpl_name}</span>
        <span class="pill">共 {len(frames)} 镜 · {duration:.1f}s</span>
        {beat_badge}
        <span>项目 ID: {pid}</span>
      </div>
    </div>
    <div class="actions">
      <button class="btn" id="themeBtn" onclick="toggleWallTheme()">☀️ 切亮色画册</button>
      <a class="btn" href="/" target="_self">← 返回工作台</a>
    </div>
  </header>
  <main class="wrap">
    {f'<div class="grid">{"".join(cards)}</div>' if cards else empty_html}
  </main>
  <div class="lb" id="lb" onclick="if(event.target===this)closeLightbox()">
    <div class="lb-inner">
      <div class="lb-head">
        <strong id="lbTitle">SHOT</strong>
        <div class="actions">
          <button class="btn" onclick="stepLightbox(-1)">← 上一镜</button>
          <button class="btn" onclick="stepLightbox(1)">下一镜 →</button>
          <a class="btn" id="lbRaw" href="#" target="_blank">打开原图 ↗</a>
          <button class="btn" onclick="closeLightbox()">✕ 关闭</button>
        </div>
      </div>
      <div class="lb-media"><img id="lbImg" src="" alt=""></div>
      <div class="lb-foot"><div id="lbDesc"></div><span class="pill" id="lbTime"></span></div>
    </div>
  </div>
  <script>
    const cards = [...document.querySelectorAll('.shot-card')];
    let cur = 0;
    function toggleWallTheme() {{
      const root = document.documentElement;
      const next = root.getAttribute('data-wall-theme') === 'dark' ? 'light' : 'dark';
      root.setAttribute('data-wall-theme', next);
      document.getElementById('themeBtn').textContent = next === 'dark' ? '☀️ 切亮色画册' : '🌙 切暗色审片室';
    }}
    function showLb(i) {{
      if (!cards.length) return;
      cur = (i + cards.length) % cards.length;
      const c = cards[cur];
      document.getElementById('lbTitle').textContent = 'SHOT #' + String(c.dataset.idx).padStart(2,'0');
      document.getElementById('lbImg').src = c.dataset.url;
      document.getElementById('lbRaw').href = c.dataset.url;
      document.getElementById('lbTime').textContent = c.dataset.time;
      document.getElementById('lbDesc').textContent = c.dataset.text + (c.dataset.cap ? '  ｜  ' + c.dataset.cap : '');
      document.getElementById('lb').classList.add('open');
    }}
    function openLightbox(el) {{ showLb(cards.indexOf(el)); }}
    function stepLightbox(d) {{ showLb(cur + d); }}
    function closeLightbox() {{ document.getElementById('lb').classList.remove('open'); }}
    document.addEventListener('keydown', e => {{
      if (!document.getElementById('lb').classList.contains('open')) return;
      if (e.key === 'Escape') closeLightbox();
      if (e.key === 'ArrowLeft') stepLightbox(-1);
      if (e.key === 'ArrowRight') stepLightbox(1);
    }});
  </script>
</body>
</html>"""
