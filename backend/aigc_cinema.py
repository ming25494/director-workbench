"""《脑洞片场》电影级 2.5D HTML/SVG/CSS 动画与强拍卡点渲染引擎（Headless Chrome 30fps）。

吸收并通用化自「电商寓言复刻」的 2.5D 电影分镜架构：
- 三层真视差（layer-bg 景深虚化 / layer-mid 矢量角色与道具动画 / layer-fg 确定性粒子）
- 电影级后期：暗角 vignette、胶片颗粒 grain、强拍径向闪白 flash、顶栏 kicker、关键词高亮字幕
- 13 套数据驱动叙事场景（完全读取本项目文本/数字/视觉描述，零硬编码固定故事）
- 兼容 16:9 (1280×720) 与 9:16 (720×1280) 双画幅，原生支持 8 套视觉主题色板
- Node v24 内置 WebSocket + Headless Google Chrome CDP 并行 30fps 逐帧渲染，零额外依赖
"""
from __future__ import annotations

import html
import json
import math
import os
import re
import shutil
import subprocess
import tempfile
import urllib.parse
from pathlib import Path
from typing import Callable

from .config import DATA_DIR

AIGC_DIR = DATA_DIR / "aigc"
BIN_DIR = AIGC_DIR / ".bin"
CHROME_CANDIDATES = [
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
    "/usr/bin/google-chrome",
    "/usr/bin/chromium",
    "/usr/bin/chromium-browser",
]
NODE_CANDIDATES = [
    "/Users/a11/.cc-switch/runtimes/node/current/bin/node",
    shutil.which("node") or "",
    "/opt/homebrew/bin/node",
    "/usr/local/bin/node",
    "/usr/bin/node",
]

SCENE_CATALOG = [
    ("tarot_fan", "悬念牌阵翻牌", "开场 5 张暗金牌扇形展开，卡强拍 3D 翻牌并聚焦主牌"),
    ("council_table", "群像长桌全景", "吊灯书架纵深 + 7 人剪影呼吸/口型同步 + 桌案指标与主角/空椅"),
    ("crowd_pressure", "群情压迫正打", "7 人近景压迫/震惊/狂欢 + 背景大字纹 + 指向手臂动效"),
    ("hero_closeup", "主角孤立反打", "人物半身剪影 + 镜片反光扫过 + 暖冷双轮廓光 + 发光道具"),
    ("metric_chart", "动态数据大屏", "SVG 折线/柱状图实时绘制 + 数字跳动计数器 + 告警徽章"),
    ("redlines_converge", "多方红线汇聚", "5~7 条发光红线卡拍射向中心议题/主角并逐条显影标签"),
    ("stamp_notice", "红头通知盖章", "羊皮纸/公文通知 + 撕裂纹 + 重锤红章过冲砸落与震屏"),
    ("ledger_breakdown", "利润/对比拆解表", "逐行卡拍弹入明细表 + 底部红色结论框脉冲呼吸光环"),
    ("flow_compare", "三段真相链路", "现状 → 损耗/转折 → 结果 三卡片递进动画 + 底部红条定论"),
    ("vote_checks", "多票连勾表决", "5~7 格表决框卡强拍逐格打红勾 + 全票通过落章"),
    ("phone_alert", "手机群聊弹窗", "手机框架 + 群人数跳变 + 聊天气泡弹入 + 红色系统告警"),
    ("snow_walk", "雪夜独行远景", "弯月群山远仓气泡 + 踏雪背影/围巾飘动/发光提灯 + 双层落雪"),
    ("resume_scroll", "投递清单滚动流", "招聘/清单卡片逐条滑入 + 已读状态跳变 + 投递计数递增与高亮徽章"),
    ("topic_split", "正反观点分屏", "左右对撞分屏 + 中线流光分割 + 结论条卡拍落定"),
    ("finale_card", "黑底鎏金落版", "金句淡入 + 流光金线展开 + 对比/公式徽章 + 红印收尾淡出"),
    ("media_showcase", "素材底图运镜", "自定义图片/AI 生图底图 2.5D 推拉 + 粒子氛围 + 电影字幕"),
    ("story_illust", "具象故事插画", "按台词自动绘制老板画饼/空工位离职/涨价陷阱/深夜加班/直播带货等角色动作画面"),
    ("lottie_stage", "成熟 2D 矢量动画", "直接播放 data/aigc/lottie/ 中的专业 AE/Lottie 2D 矢量动画，60fps 精准逐帧同步"),
    ("essay_board", "黑红手绘精装板", "抖音爆款毛概/商业洞察同款：暖米纸张底 + 逐笔画出黑红手绘人物与逻辑图 + 红笔圈重点"),
]

SCENE_KEYS = {k for k, _, _ in SCENE_CATALOG}

# 6 套差异化 2D 渲染画风包（不止换色板：连材质肌理、特效语言、字幕排版、默认转场一起切换）
STYLE_PACKS = {
    "black_gold_fable": {
        "name": "黑金电影风", "themeKey": "black_gold_fable",
        "desc": "暗金光晕 + 胶片暗角 + 余烬粒子 + 衬线鎏金字幕",
        "keywords": ("寓言", "职场", "商业", "深度", "真相", "谎言", "复盘", "洞察", "老板", "裁员"),
        "defaultFx": "spotlight", "defaultTransition": "wipe_glow",
    },
    "editorial_collage": {
        "name": "杂志拼贴风", "themeKey": "editorial_collage",
        "desc": "暖米纸张肌理 + 撕纸毛边 + 荧光笔划重点 + 色块底框字幕",
        "keywords": ("吐槽", "避坑", "锐评", "犀利", "热点", "揭秘", "盘点", "对比", "打工人"),
        "defaultFx": "highlighter", "defaultTransition": "paper_tear",
    },
    "cyber_hud": {
        "name": "赛博 HUD 风", "themeKey": "cyber_neon",
        "desc": "网格底板 + 扫描线 + RGB 故障闪动 + 等宽 HUD 字幕",
        "keywords": ("数据", "干货", "拆解", "算法", "AI", "科技", "ROI", "投流", "千川", "效率"),
        "defaultFx": "scanline", "defaultTransition": "diagonal_slash",
    },
    "minimal_fresh": {
        "name": "明亮极简风", "themeKey": "minimal_grid",
        "desc": "浅色清爽留白 + 毛玻璃信息卡 + 柔光扫过 + 胶囊高亮字幕",
        "keywords": ("种草", "好物", "电商", "带货", "生活", "极简", "清单", "家居", "护肤", "穿搭"),
        "defaultFx": "soft_glow", "defaultTransition": "iris_open",
    },
    "comic_panel": {
        "name": "漫画分镜风", "themeKey": "flat_2d",
        "desc": "网点纸 Halftone + 粗黑描边 + 爆发速度线 + 冲击感大字",
        "keywords": ("反转", "故事", "脑洞", "爽剧", "冲突", "打脸", "悬疑", "戏剧", "搞笑"),
        "defaultFx": "speed_lines", "defaultTransition": "flash_cut",
    },
    "guochao_ink": {
        "name": "国潮水墨风", "themeKey": "ink_wash",
        "desc": "宣纸肌理 + 动态墨迹晕染 + 朱红落印 + 留白雅致字幕",
        "keywords": ("国潮", "水墨", "文化", "情感", "温情", "共鸣", "治愈", "人生", "成长", "茶"),
        "defaultFx": "ink_wash", "defaultTransition": "wipe_glow",
    },
    "handdrawn_essay": {
        "name": "黑红手绘精装风", "themeKey": "minimal_grid",
        "desc": "抖音爆款商业/毛概同款：暖米方格宣纸 + 逐笔手绘黑红人物与逻辑图 + 红笔圈重点",
        "keywords": ("毛概", "矛盾论", "底层逻辑", "本质", "商业思维", "微科普", "手绘", "盲盒"),
        "defaultFx": "none", "defaultTransition": "paper_tear",
    },
}

FX_PRESETS = {
    "none": "无额外特效",
    "speed_lines": "爆发速度线",
    "glitch_rgb": "RGB 轻故障",
    "highlighter": "荧光笔划重点",
    "spotlight": "聚光灯聚焦",
    "halftone_pop": "漫画网点冲击",
    "ink_wash": "水墨晕染",
    "scanline": "HUD 扫描线",
    "soft_glow": "柔光氛围",
}

TRANSITION_PRESETS = {
    "wipe_glow": "柔光扫过",
    "diagonal_slash": "斜切转场",
    "paper_tear": "撕纸切镜",
    "flash_cut": "强拍闪切",
    "iris_open": "光圈展开",
    "wipeleft": "横向划像",
}

CAMERA_PRESETS = {
    "push": "稳步推进",
    "pull": "缓慢拉远",
    "whip_zoom": "急推冲击",
    "split_slam": "对撞震荡",
    "pan": "水平横移",
    "whip": "甩镜切入",
    "pulse": "强拍律动",
    "impact": "重锤震屏",
    "drift": "电影微漂",
}


def select_style_pack(theme: str = "", direction: str = "", explicit: str = "") -> str:
    """根据主题与优化方向自动选择最匹配的 2D 渲染画风包。"""
    if explicit in STYLE_PACKS:
        return explicit
    # 兼容旧 template 名直接映射
    legacy_map = {
        "black_gold_fable": "black_gold_fable",
        "editorial_collage": "editorial_collage",
        "cyber_neon": "cyber_hud",
        "data_viz": "cyber_hud",
        "minimal_grid": "minimal_fresh",
        "flat_2d": "comic_panel",
        "ink_wash": "guochao_ink",
        "retro_film": "black_gold_fable",
    }
    if explicit in legacy_map:
        return legacy_map[explicit]
    blob = f"{theme} {direction}".strip()
    best_key, best_score = "black_gold_fable", 0
    for key, pack in STYLE_PACKS.items():
        score = sum(2 if k in direction else 1 for k in pack["keywords"] if k in blob)
        if score > best_score:
            best_key, best_score = key, score
    return best_key


def infer_shot_fx(el: dict, idx: int, total: int, style_pack: str, scene: str, prev_fx: str = "") -> tuple[str, str, str]:
    """按单镜内容与画风包动态分配 (motion, fx, transition)，确保同片镜头节奏与特效丰富不单一。"""
    params = el.get("params") or {}
    pack = STYLE_PACKS.get(style_pack) or STYLE_PACKS["black_gold_fable"]
    blob = f"{el.get('caption') or ''} {el.get('text') or ''} {el.get('visual') or ''}"

    motion = str(params.get("motion") or "").strip()
    if motion not in CAMERA_PRESETS:
        if idx == 0:
            motion = "whip_zoom"
        elif scene in ("stamp_notice", "ledger_breakdown"):
            motion = "impact"
        elif scene in ("topic_split", "crowd_pressure"):
            motion = "split_slam"
        elif scene in ("snow_walk", "finale_card"):
            motion = "pull"
        elif scene in ("metric_chart", "resume_scroll"):
            motion = "push"
        else:
            motion = ("push", "pan", "drift", "whip", "pulse")[idx % 5]

    fx = str(params.get("fx") or "").strip()
    if fx not in FX_PRESETS:
        if idx == 0 and any(k in blob for k in ("!", "！", "真相", "谎言", "千万", "别再", "难", "爆")):
            fx = "speed_lines" if style_pack in ("comic_panel", "editorial_collage") else "spotlight"
        elif scene in ("metric_chart", "redlines_converge"):
            fx = "scanline" if style_pack == "cyber_hud" else "spotlight"
        elif scene in ("topic_split", "ledger_breakdown"):
            fx = "highlighter" if style_pack in ("editorial_collage", "minimal_fresh") else "halftone_pop"
        elif scene in ("phone_alert", "crowd_pressure"):
            fx = "glitch_rgb" if style_pack in ("cyber_hud", "comic_panel") else "speed_lines"
        elif scene in ("snow_walk", "finale_card"):
            fx = "ink_wash" if style_pack == "guochao_ink" else "soft_glow"
        else:
            fx = pack["defaultFx"]
        # 避免相邻镜重复同一强特效
        if fx == prev_fx and fx not in ("none", "soft_glow"):
            alt_pool = [pack["defaultFx"], "spotlight", "soft_glow", "highlighter", "scanline", "speed_lines"]
            fx = next((a for a in alt_pool if a != prev_fx), "soft_glow")

    trans = str(params.get("transition") or "").strip()
    if trans not in TRANSITION_PRESETS:
        if idx == 0:
            trans = "wipe_glow"
        elif scene in ("stamp_notice", "crowd_pressure"):
            trans = "flash_cut"
        elif scene in ("topic_split", "ledger_breakdown"):
            trans = "paper_tear" if style_pack == "editorial_collage" else "diagonal_slash"
        elif scene == "finale_card":
            trans = "iris_open"
        else:
            trans = pack["defaultTransition"]

    return motion, fx, trans

# 8 套主题的完整电影级视觉皮肤（色板、光晕、纸张底、字体气质、粒子色）
THEME_SKINS = {
    "black_gold_fable": {
        "name": "黑金寓言", "light": False,
        "bg0": "#14100c", "bg1": "#261c12", "bg2": "#3e2c19",
        "ink": "#f5e9d3", "muted": "#d8bb8d",
        "accent": "#f0c164", "accent2": "#e64a3b", "good": "#6ee7a8",
        "cardBg": "linear-gradient(155deg,#332316,#19110c)", "cardBorder": "#d9ab5e",
        "paperBg": "linear-gradient(155deg,#f3e6cb,#d7c097)", "paperInk": "#2c1d10",
        "particle": "#f3c972", "rim": "#f3cb74",
        "font": '"Georgia","Songti SC","STSong","Noto Serif CJK SC","SimSun",serif',
        "flashColor": "rgba(255,212,138,.45)", "flashEdge": "rgba(210,70,45,.18)",
        "grain": 0.075,
    },
    "flat_2d": {
        "name": "2D 扁平卡点", "light": False,
        "bg0": "#090f1d", "bg1": "#111b32", "bg2": "#1c2d4f",
        "ink": "#f8fafc", "muted": "#94a3b8",
        "accent": "#38bdf8", "accent2": "#f43f5e", "good": "#34d399",
        "cardBg": "linear-gradient(155deg,#182644,#0d1527)", "cardBorder": "#38bdf8",
        "paperBg": "linear-gradient(155deg,#f1f5f9,#dbeafe)", "paperInk": "#0f172a",
        "particle": "#7dd3fc", "rim": "#38bdf8",
        "font": '"PingFang SC","Hiragino Sans GB","Helvetica Neue",sans-serif',
        "flashColor": "rgba(125,211,252,.40)", "flashEdge": "rgba(244,63,94,.20)",
        "grain": 0.045,
    },
    "data_viz": {
        "name": "数据可视化", "light": False,
        "bg0": "#050b16", "bg1": "#0a172b", "bg2": "#102847",
        "ink": "#e6f2ff", "muted": "#7aa2c4",
        "accent": "#22d3ee", "accent2": "#f43f5e", "good": "#10b981",
        "cardBg": "linear-gradient(160deg,#0f223d,#081224)", "cardBorder": "#22d3ee",
        "paperBg": "linear-gradient(155deg,#ecfeff,#cffafe)", "paperInk": "#082f49",
        "particle": "#67e8f9", "rim": "#22d3ee",
        "font": '"PingFang SC","SF Pro Display","Helvetica Neue",sans-serif',
        "flashColor": "rgba(34,211,238,.42)", "flashEdge": "rgba(244,63,94,.18)",
        "grain": 0.04,
    },
    "minimal_grid": {
        "name": "极简杂志", "light": True,
        "bg0": "#e7e2d6", "bg1": "#f3f0e8", "bg2": "#faf8f3",
        "ink": "#151412", "muted": "#666055",
        "accent": "#111827", "accent2": "#dc2626", "good": "#059669",
        "cardBg": "linear-gradient(155deg,#ffffff,#f3efe6)", "cardBorder": "#1f2937",
        "paperBg": "linear-gradient(155deg,#fffdf8,#ede6d8)", "paperInk": "#111827",
        "particle": "#b91c1c", "rim": "#1f2937",
        "font": '"PingFang SC","Songti SC","Helvetica Neue",sans-serif',
        "flashColor": "rgba(255,255,255,.55)", "flashEdge": "rgba(220,38,38,.12)",
        "grain": 0.055,
    },
    "cyber_neon": {
        "name": "赛博霓虹", "light": False,
        "bg0": "#05040f", "bg1": "#110826", "bg2": "#240c3f",
        "ink": "#eefaff", "muted": "#9cb8e8",
        "accent": "#00f0ff", "accent2": "#ff2e93", "good": "#4ade80",
        "cardBg": "linear-gradient(155deg,#1b0d38,#09061a)", "cardBorder": "#00f0ff",
        "paperBg": "linear-gradient(155deg,#f0f9ff,#fce7f3)", "paperInk": "#1e1b4b",
        "particle": "#00f0ff", "rim": "#00f0ff",
        "font": '"PingFang SC","SF Pro Display","Helvetica Neue",sans-serif',
        "flashColor": "rgba(0,240,255,.42)", "flashEdge": "rgba(255,46,147,.26)",
        "grain": 0.06,
    },
    "editorial_collage": {
        "name": "杂志拼贴", "light": True,
        "bg0": "#d6c8a5", "bg1": "#ece3cc", "bg2": "#f7f1e1",
        "ink": "#14213d", "muted": "#5c5342",
        "accent": "#1d3557", "accent2": "#e63946", "good": "#2a9d8f",
        "cardBg": "linear-gradient(155deg,#fcf8ee,#e8dcc0)", "cardBorder": "#1d3557",
        "paperBg": "linear-gradient(155deg,#fffbf0,#e9dec3)", "paperInk": "#14213d",
        "particle": "#e63946", "rim": "#1d3557",
        "font": '"Songti SC","PingFang SC","Georgia",serif',
        "flashColor": "rgba(255,248,220,.50)", "flashEdge": "rgba(230,57,70,.16)",
        "grain": 0.075,
    },
    "retro_film": {
        "name": "胶片复古", "light": False,
        "bg0": "#120c09", "bg1": "#261811", "bg2": "#40281b",
        "ink": "#f7ead5", "muted": "#c9a882",
        "accent": "#eab972", "accent2": "#d14938", "good": "#84b587",
        "cardBg": "linear-gradient(155deg,#332117,#18100b)", "cardBorder": "#d9a25f",
        "paperBg": "linear-gradient(155deg,#f4e4c7,#d2b487)", "paperInk": "#2c1b10",
        "particle": "#f0c888", "rim": "#eab972",
        "font": '"Georgia","Songti SC","STSong",serif',
        "flashColor": "rgba(255,216,158,.46)", "flashEdge": "rgba(209,73,56,.20)",
        "grain": 0.095,
    },
    "ink_wash": {
        "name": "国潮水墨", "light": True,
        "bg0": "#d5cfbe", "bg1": "#ebe6d8", "bg2": "#f6f2e9",
        "ink": "#1a1917", "muted": "#5c574e",
        "accent": "#b5342f", "accent2": "#8f1d18", "good": "#3d6b59",
        "cardBg": "linear-gradient(155deg,#faf6ed,#e5dece)", "cardBorder": "#2b2b2b",
        "paperBg": "linear-gradient(155deg,#fbf7ef,#e2dac7)", "paperInk": "#1c1b18",
        "particle": "#b5342f", "rim": "#b5342f",
        "font": '"Songti SC","STSong","Kaiti SC","Georgia",serif',
        "flashColor": "rgba(255,244,230,.52)", "flashEdge": "rgba(181,52,47,.16)",
        "grain": 0.075,
    },
}


def find_chrome() -> str:
    for p in CHROME_CANDIDATES:
        if p and Path(p).is_file():
            return p
    return ""


def find_node() -> str:
    for p in NODE_CANDIDATES:
        if p and Path(p).is_file():
            return p
    return ""


def chrome_engine_available() -> dict:
    chrome = find_chrome()
    node = find_node()
    return {
        "available": bool(chrome and node),
        "chrome": chrome,
        "node": node,
        "scenes": len(SCENE_CATALOG),
        "note": "Headless Chrome CDP 30fps 真 2.5D 动画引擎（三层视差/粒子/强拍震屏/活体曲线/红章过冲/高亮字幕）"
        if (chrome and node) else "未检测到 Chrome 或 Node，自动降级 Swift 静态帧渲染",
    }


def _smart_trim(s: str, max_len: int) -> str:
    """智能截断：不在英文字母/数字中间硬切（避免 ROI→RO、12000→1200、5500→550）。"""
    s = str(s or "").strip()
    if len(s) <= max_len:
        return s
    # 如果截断点正好在 ASCII 字母或数字内部，回退到该 token 起点（或若太短则完整保留该 token）
    if max_len < len(s) and re.match(r"[A-Za-z0-9.\-¥￥/]", s[max_len - 1]) and re.match(r"[A-Za-z0-9.\-¥￥/]", s[max_len]):
        m_end = re.match(r"[A-Za-z0-9.\-¥￥/]+", s[max_len:])
        ext = max_len + len(m_end.group(0)) if m_end else max_len
        if ext <= max_len + 4:
            return s[:ext]
        m_start = re.search(r"[A-Za-z0-9.\-¥￥/]+$", s[:max_len])
        if m_start and m_start.start() >= 2:
            return s[:m_start.start()].rstrip("· ，、：:")
    return s[:max_len]


def _short_phrase(text: str, max_len: int = 10) -> str:
    s = re.sub(r"[“”\"「」『』()（）【】\[\]]+", "", str(text or "")).strip()
    parts = [p.strip() for p in re.split(r"[，。！？；：、｜|/,\n]+", s) if p.strip()]
    pick = parts[0] if parts else s
    return _smart_trim(pick, max_len)


def _extract_phrases(texts: list[str], fallback: list[str], need: int = 5, max_len: int = 8) -> list[str]:
    out: list[str] = []
    seen = set()
    for raw in texts:
        for seg in re.split(r"[，。！？；：、｜|,\n]+", str(raw or "")):
            s = re.sub(r"[\s“”\"「」『』()（）【】\[\]]+", "", seg)
            if 2 <= len(s) <= 24:
                short = _smart_trim(s, max_len)
                if short and short not in seen:
                    seen.add(short)
                    out.append(short)
                    if len(out) >= need:
                        return out
    for fb in fallback:
        if len(out) >= need:
            break
        if fb not in seen:
            seen.add(fb)
            out.append(_smart_trim(fb, max_len))
    return out[:need]


def _extract_number(text: str) -> tuple[float | None, str, str]:
    """从文案里提取最显眼的数字 + 前后缀（如 -¥3.8/单 / 10,000单 / -¥18/h / 99% / 30天）。"""
    s = str(text or "")
    m = re.search(r"([+\-−]?)\s*([¥￥$]?)\s*(\d[\d,]*(?:\.\d+)?)\s*(万单|万|亿|千|单|元|块|天|年|倍|%|小时|分钟|秒|人|次|/h|/单|/天|/月)?", s)
    if not m:
        return None, "", ""
    sign = "-" if m.group(1) in ("-", "−") else (m.group(1) or "")
    cur = m.group(2) or ""
    if cur == "￥":
        cur = "¥"
    raw_num = m.group(3).replace(",", "")
    unit = m.group(4) or ""
    try:
        val = float(raw_num)
    except Exception:
        return None, "", ""
    if sign == "-":
        val = -val
    return val, cur, unit


def _extract_two_numbers(text: str) -> list[tuple[float, str, str]]:
    out = []
    for m in re.finditer(r"([+\-−]?)\s*([¥￥$]?)\s*(\d[\d,]*(?:\.\d+)?)\s*(万单|万|亿|千|单|元|块|天|年|倍|%|小时|分钟|秒|人|次|/h|/单|/天|/月)?", str(text or "")):
        sign = "-" if m.group(1) in ("-", "−") else ""
        cur = "¥" if m.group(2) == "￥" else (m.group(2) or "")
        try:
            v = float(m.group(3).replace(",", ""))
        except Exception:
            continue
        if sign == "-":
            v = -v
        out.append((v, cur, m.group(4) or ""))
    return out


def highlight_caption_html(text: str) -> str:
    """把普通字幕自动转换为带鎏金/绯红关键词高亮的电影字幕 HTML。"""
    raw = str(text or "").strip()
    if not raw:
        return ""
    if "<span" in raw:
        return raw
    s = html.escape(raw)
    # 显式标记支持：!绯红!  *鎏金*
    s = re.sub(r"!([^!]{1,18})!", r'<span class="red">\1</span>', s)
    s = re.sub(r"\*([^*]{1,18})\*", r'<span class="hl">\1</span>', s)
    # 避免重复包裹已生成的 span
    def _wrap_tokens(seg: str) -> str:
        # 1) 数字金额 / 百分比 / 倍率 / 万单
        seg = re.sub(
            r"([+\-−]?[¥￥$]?\d[\d,]*(?:\.\d+)?(?:万单|万|亿|千|单|元|块|%|倍|天|年|小时|分钟|秒|人|次)?)",
            lambda m: f'<span class="{"red" if m.group(1).startswith(("-", "−", "-¥")) else "hl"}">{m.group(1)}</span>',
            seg,
        )
        # 2) 引号重点词
        seg = re.sub(r"(“[^”]{1,12}”|「[^」]{1,12}」)", r'<span class="red">\1</span>', seg)
        # 3) 强冲突/转折关键词
        seg = re.sub(
            r"(真相|亏损|倒贴|暴跌|归零|清零|陷阱|谎言|破防|爆单|翻倍|暴涨|清醒|账本|红线|取消|移出|裁员|失业|内耗|白忙活|负能量|格局太小|坑里|认知失调|核心|关键|反常识|利润|净利|现金流)",
            r'<span class="gold">\1</span>',
            seg,
        )
        return seg
    parts = re.split(r"(<span[^>]*>.*?</span>)", s)
    return "".join(p if p.startswith("<span") else _wrap_tokens(p) for p in parts)


def infer_scene_and_variant(el: dict, idx: int, total: int, prev_scene: str = "",
                            project: dict | None = None, used_scenes: set[str] | None = None) -> tuple[str, str]:
    """智能把每一镜映射到最富戏剧张力的 2.5D 动画场景（全片去重，避免镜头雷同）。"""
    params = el.get("params") or {}
    used = used_scenes or set()
    if str(el.get("asset") or "").strip() and Path(str(el["asset"])).is_file():
        return "media_showcase", "pan"
    explicit = str(params.get("scene") or el.get("scene") or "").strip()
    exp_var = str(params.get("variant") or el.get("variant") or "").strip()
    if explicit in SCENE_KEYS:
        return explicit, exp_var or _default_variant(explicit, idx, total, el)

    blob = " ".join([
        str(el.get("text") or ""),
        str(el.get("caption") or ""),
        str(el.get("visual") or ""),
        str(el.get("shotType") or ""),
        str(params.get("tag") or ""),
    ])
    layout = str(params.get("layout") or "")
    art = str(params.get("art") or "")

    candidates: list[tuple[str, str]] = []
    if idx == total - 1 or layout == "end_card" or any(k in blob for k in ("落版", "尾帧", "记住", "关注", "活到最后", "总结")):
        candidates.append(("finale_card", "outro" if idx == total - 1 else "quote1"))
    if idx == 0 and any(k in blob for k in ("如果", "为什么", "假设", "开场", "悬念", "陷阱", "谎言", "第一", "反转", "牌")):
        candidates.append(("tarot_fan", "flip"))
    if any(k in blob for k in ("利润表", "明细", "核算", "账本", "成本", "扣除", "单单", "对比表", "清单明细")):
        candidates.append(("ledger_breakdown", "verdict" if any(k in blob for k in ("倒贴", "亏", "净利", "负数", "-")) else "highlight"))
    if any(k in blob for k in ("通知", "决议", "盖章", "红章", "取消", "定性", "公告", "贴上", "标签", "罚单", "裁决", "合同")):
        candidates.append(("stamp_notice", "relabel" if any(k in blob for k in ("改", "贴", "负能量", "撕")) else "single"))
    if any(k in blob for k in ("投票", "全票", "表决", "赞成", "反对", "打勾", "清单", "通过", "条条", "勾选")):
        candidates.append(("vote_checks", "ticks"))
    if any(k in blob for k in ("简历", "投递", "招聘", "面试", "岗位", "申请", "报名", "排队", "已读不回", "offer")):
        candidates.append(("resume_scroll", "feed"))
    if any(k in blob for k in ("不是", "而是", "其实", "以为", "后来", "看起来", "表面", "反差", "对比", "区别", "根本不")):
        candidates.append(("topic_split", "versus"))
    if any(k in blob for k in ("手机", "群聊", "微信", "弹窗", "移出", "消息", "私信", "评论区", "刷屏", "HR", "已读")):
        candidates.append(("phone_alert", "alert"))
    if any(k in blob for k in ("红线", "指责", "甩锅", "指控", "围攻", "痛点", "箭头", "射向", "全怪", "压力")):
        candidates.append(("redlines_converge", "shoot"))
    drop_hit = any(k in blob for k in ("暴跌", "归零", "清零", "断崖", "见底", "下滑", "崩了", "跳水", "掉到", "降薪", "下降", "降低", "缩水"))
    if drop_hit:
        candidates.append(("metric_chart", "drop"))
    if layout == "chart" or art == "chart" or (not drop_hit and any(k in blob for k in ("增长", "翻倍", "飙升", "起飞", "万单", "数据", "柱状", "折线", "曲线", "ROI", "转化", "流量", "销量", "%", "薪"))):
        candidates.append(("metric_chart", "surge"))
    if any(k in blob for k in ("大雪", "雪夜", "独行", "离开", "退出", "背影", "远去", "深夜", "孤独", "冷清")):
        candidates.append(("snow_walk", "far_sign"))
    if any(k in blob for k in ("本质", "真相", "流向", "公式", "链路", "流程", "变成", "打工", "其实", "拆解", "三步")):
        candidates.append(("flow_compare", "flow"))
    if any(k in blob for k in ("长桌", "会议", "圆桌", "合伙", "团队", "大家", "群体", "沉默", "八个人", "办公室", "面试官")):
        var = "empty_chair" if any(k in blob for k in ("空椅", "离开", "走了")) else ("silence" if "沉默" in blob else ("tense" if any(k in blob for k in ("亏", "冷", "吵", "紧张")) else "normal"))
        candidates.append(("council_table", var))
    if any(k in blob for k in ("众", "围观", "起哄", "欢呼", "庆祝", "愤怒", "骂", "嘲讽", "砸钱", "吼", "压迫", "七个人")):
        var = "cheer" if any(k in blob for k in ("欢呼", "庆祝", "破两万", "起飞")) else ("shock" if any(k in blob for k in ("愣", "哑", "震", "沉默")) else "accuse")
        candidates.append(("crowd_pressure", var))
    if layout == "quote":
        candidates.append(("finale_card", "quote1"))
    if any(k in blob for k in ("特写", "主角", "眼神", "镜片", "冷静", "沉默", "决定", "内心", "觉醒", "阿鸣", "自己")):
        candidates.append(("hero_closeup", "resolve" if any(k in blob for k in ("账", "表", "证据", "反击")) else "calm"))

    # 兜底轮换，保证开场-发展-冲突-数据-落版像真导演编排
    arc_pool = [
        ("tarot_fan", "flip"),
        ("council_table", "normal"),
        ("crowd_pressure", "accuse"),
        ("hero_closeup", "calm"),
        ("metric_chart", "surge"),
        ("stamp_notice", "single"),
        ("ledger_breakdown", "highlight"),
        ("flow_compare", "flow"),
        ("redlines_converge", "shoot"),
        ("phone_alert", "alert"),
        ("vote_checks", "ticks"),
        ("snow_walk", "far_sign"),
        ("resume_scroll", "feed"),
        ("topic_split", "versus"),
        ("finale_card", "outro"),
    ]
    fresh = [x for x in arc_pool if x[0] not in used] or arc_pool
    if candidates:
        for sc, vr in candidates:
            if sc not in used and (sc != prev_scene or (sc in ("metric_chart", "stamp_notice", "finale_card", "council_table") and total >= 5)):
                return sc, vr
        for sc, vr in candidates:
            if sc not in used:
                return sc, vr
        # 候选场景全部用过时，改用尚未出现的场景，绝不复用旧镜头
        pick_sc, pick_vr = fresh[idx % len(fresh)]
        if pick_sc == prev_scene and len(fresh) > 1:
            pick_sc, pick_vr = fresh[(idx + 1) % len(fresh)]
        return pick_sc, pick_vr
    pick_sc, pick_vr = fresh[idx % len(fresh)]
    if pick_sc == prev_scene and len(fresh) > 1:
        pick_sc, pick_vr = fresh[(idx + 1) % len(fresh)]
    return pick_sc, pick_vr


def _default_variant(scene: str, idx: int, total: int, el: dict) -> str:
    txt = f"{el.get('text','')} {el.get('visual','')} {el.get('caption','')}"
    if scene == "finale_card":
        return "outro" if idx == total - 1 else ("quote2" if idx % 2 == 1 else "quote1")
    if scene == "metric_chart":
        return "drop" if any(k in txt for k in ("跌", "亏", "零", "降", "底", "崩", "掉", "下滑", "缩水")) else "surge"
    if scene == "stamp_notice":
        return "relabel" if any(k in txt for k in ("改", "贴", "撕")) else ("double" if "再" in txt else "single")
    if scene == "crowd_pressure":
        return "cheer" if any(k in txt for k in ("庆", "欢", "起飞")) else ("shock" if any(k in txt for k in ("震", "哑")) else "accuse")
    if scene == "council_table":
        return "empty_chair" if "空" in txt else ("silence" if "沉默" in txt else "normal")
    if scene == "hero_closeup":
        return "resolve" if any(k in txt for k in ("表", "账", "证据")) else ("cold_night" if any(k in txt for k in ("雪", "夜", "冷")) else "calm")
    if scene == "tarot_fan":
        return "fan" if idx == 0 and total >= 6 else ("focus" if idx > 1 else "flip")
    if scene == "resume_scroll":
        return "feed"
    if scene == "topic_split":
        return "versus"
    return "default"


def _snap_to_nearest_peak(target: float, peaks: list[list[float]], lo: float, hi: float, tol: float = 0.28) -> float:
    if not peaks:
        return round(max(lo, min(hi, target)), 3)
    cands = [p for p in peaks if lo <= p[0] <= hi and abs(p[0] - target) <= tol]
    if not cands:
        cands = [p for p in peaks if lo <= p[0] <= hi]
    if not cands:
        return round(max(lo, min(hi, target)), 3)
    best = min(cands, key=lambda p: abs(p[0] - target) - 0.012 * min(float(p[1]), 8.0))
    return round(float(best[0]), 3)


def _split_caption_lines(subtitles: list[dict], shots: list[dict], max_chars: int = 18) -> list[list]:
    """构建精准字幕数组 [[start, end, html], ...]，优先用真实 Whisper/audio-first 字幕轨。"""
    lines: list[list] = []
    if subtitles:
        for sb in subtitles:
            st, en = float(sb.get("start") or 0), float(sb.get("end") or 0)
            txt = str(sb.get("text") or "").strip()
            if not txt or en <= st:
                continue
            lines.append([round(st, 3), round(en, 3), highlight_caption_html(txt)])
    else:
        for sh in shots:
            st, en = float(sh.get("start") or 0), float(sh.get("end") or 0)
            txt = str(sh.get("text") or sh.get("caption") or "").strip()
            if not txt or en <= st:
                continue
            # 长口播自动按标点拆成紧凑字幕节拍
            chunks = [c.strip() for c in re.split(r"(?<=[，。！？；])|\s+", txt) if c.strip()]
            if not chunks:
                chunks = [txt]
            total_len = sum(len(c) for c in chunks) or 1
            cur = st
            for c in chunks:
                d = (en - st) * len(c) / total_len
                lines.append([round(cur, 3), round(cur + d, 3), highlight_caption_html(c)])
                cur += d
    return lines


def _cur_phrases(el: dict, need: int = 5, max_len: int = 10) -> list[str]:
    """只从当前镜文案提取短语，杜绝把前几镜/主题句混进画面标签造成镜头雷同。"""
    out: list[str] = []
    seen: set[str] = set()
    for raw in (str(el.get("caption") or ""), str(el.get("text") or ""), str(el.get("visual") or "")):
        for seg in re.split(r"[，。！？；：、｜|/,\n]+", raw):
            s = re.sub(r"[\s“”\"「」『』()（）【】\[\]]+", "", seg)
            s = re.sub(r"([A-Za-z\u4e00-\u9fff])(?=\d)", r"\1 ", s)
            if 2 <= len(s) <= 24:
                sh = _smart_trim(s, max_len)
                if sh and sh not in seen:
                    seen.add(sh)
                    out.append(sh)
                    if len(out) >= need:
                        return out
    return out


def _build_scene_data(scene: str, variant: str, el: dict, project: dict, shot_idx: int, total: int, prev_texts: list[str]) -> dict:
    """为任意主题动态构造该场景的全部文案/数字/标签/列表数据（只取本镜与主题，零复刻残留）。"""
    params = el.get("params") or {}
    custom = params.get("sceneProps") or el.get("sceneProps") or params.get("sceneData") or el.get("sceneData")
    if isinstance(custom, dict) and custom:
        return custom
    pkg = project.get("package") or {}
    idea = str(project.get("idea") or project.get("name") or "脑洞片场")
    direction = str(project.get("direction") or "")
    text = str(el.get("text") or "").strip()
    cap = str(el.get("caption") or "").strip()
    vis = str(el.get("visual") or "").strip()
    title = _short_phrase(cap or text or idea, 12)
    cur = _cur_phrases(el, need=8, max_len=10)
    topic = _cur_phrases({"text": idea, "caption": direction}, need=6, max_len=8)
    pool_texts = cur + topic

    if scene == "tarot_fan":
        short_idea = _short_phrase(idea, 6)
        names = [x for x in _extract_phrases(pool_texts, topic or [title, "关键线索", "核心矛盾", "转折", "结论"], need=8, max_len=7)
                 if short_idea not in x][:5] or [title]
        return {"cards": names, "heroTitle": _short_phrase(cap or title, 6), "heroSub": _short_phrase(idea, 10), "roman": "ARCANA · " + str(shot_idx + 1).zfill(2)}

    if scene == "council_table":
        num, cur_n, unit = _extract_number(f"{cap} {text}")
        label = f"{cur_n}{num:g}{unit}" if num is not None else _short_phrase(cap or text, 8)
        swamps = _extract_phrases(pool_texts, topic or [title, "关键问题", "核心追问"], need=6, max_len=7)
        return {"tableLabel": label, "swampLabels": swamps}

    if scene == "crowd_pressure":
        words = _extract_phrases([cap, vis, text], topic or ["焦点", "冲突", "结论"], need=3, max_len=4)
        banner = _short_phrase(cap or text, 14)
        return {"bgWords": words, "banner": banner}

    if scene == "hero_closeup":
        num, cur_n, unit = _extract_number(f"{cap} {text}")
        prop_sub = f"{cur_n}{num:g}{unit}" if num is not None else _short_phrase(cap or "核心判断", 8)
        return {"propTitle": _short_phrase(text or cap, 6), "propSub": prop_sub,
                "bookLine1": _short_phrase(topic[0] if topic else idea, 3),
                "bookLine2": _short_phrase(topic[1] if len(topic) > 1 else direction or "判断", 3)}

    if scene == "metric_chart":
        nums = _extract_two_numbers(f"{text} {cap}")
        num, cur, unit = _extract_number(f"{cap} {text} {vis}")
        if variant == "drop":
            if len(nums) >= 2:
                v0, c0, u0 = nums[0]
                v1, c1, u1 = nums[1]
                p_cur = c0 or c1 or ""
                from_val, to_val = v0, v1
                fmt_v = lambda v: f"{v:,.0f}" if float(v).is_integer() else f"{v:g}"
                hero_from = f"{p_cur}{fmt_v(v0)}{u0}"
                hero_to = f"{p_cur}{fmt_v(v1)}{u1}"
            else:
                from_val = abs(num) if (num is not None and abs(num) >= 10) else 100000
                to_val = 0
                p_cur = cur or "¥"
                hero_from = f"{p_cur}{from_val:,.0f}"
                hero_to = f"{p_cur}0.00"
            return {
                "title": _short_phrase(idea, 12) + " · 关键指标告警",
                "badge": _short_phrase(cap or "断崖下跌", 8),
                "tags": _extract_phrases([cap, "表象 vs 真实"], ["表面繁荣", "真实见底"], need=2, max_len=8),
                "value": to_val, "fromVal": from_val, "toVal": to_val,
                "fromText": hero_from, "toText": hero_to, "prefix": p_cur, "unit": unit,
                "sub": (text.rstrip("。！") if len(text.rstrip("。！")) <= 24 else _short_phrase(text, 16)), "axis": "警戒零线",
            }
        target_val = abs(num) if num is not None else 10000
        return {
            "title": _short_phrase(idea, 12) + " · 实时战报",
            "badge": _short_phrase(cap or "势头拉满", 8),
            "tags": _extract_phrases([cap, "核心指标"], ["全网热议", "持续飙升"], need=2, max_len=8),
            "value": target_val, "prefix": cur, "unit": unit or "单",
            "sub": _smart_trim(text.rstrip("。！"), 24), "axis": "增长基准线",
        }

    if scene == "redlines_converge":
        pts = _cur_phrases(el, need=7, max_len=10)
        if len(pts) < 7:
            for seg in [p.strip() for p in re.split(r"[，。！？；：、｜|/,\n]+", f"{cap} {text}") if p.strip()]:
                for k in range(0, len(seg), 6):
                    piece = _smart_trim(seg[k:k + 6], 10)
                    if piece and piece not in pts:
                        pts.append(piece)
                    if len(pts) >= 7:
                        break
                if len(pts) >= 7:
                    break
        pts = (pts + [title, "多方压力", "核心诉求"])[:7]
        return {"center": _short_phrase(cur[0] if cur else idea, 6),
                "labels": [f"声音 {chr(65+i)} · {p}" for i, p in enumerate(pts)]}

    if scene == "stamp_notice":
        segs = [p.strip() for p in re.split(r"[，。！？；：、｜|/,\n]+", str(text or cap or "")) if p.strip()]
        numeric = next((p for p in segs if re.search(r"\d", p)), None)
        stamp1 = _smart_trim(numeric or cap or text or "关键决议", 8)
        return {
            "kicker": _short_phrase(idea, 12) + " · 通知",
            "title": _short_phrase(text or cap, 16),
            "body": (text or vis or idea)[:90],
            "foot": _short_phrase(project.get("direction") or "关键决议", 12),
            "stamp1": stamp1,
            "stamp2": _short_phrase(vis or "立刻执行", 6),
        }

    if scene == "ledger_breakdown":
        raw_phrases = _extract_phrases([text, vis, cap, pkg.get("concept") or ""], ["核心投入", "隐性损耗", "执行成本"], need=3, max_len=10)
        phrases = [re.sub(r"([A-Za-z\u4e00-\u9fff])(?=\d)", r"\1 ", p) for p in raw_phrases]
        descs = ["刚性投入 · 持续消耗", "时间与机会成本叠加", "最终净值 · 真实结余"]
        num, cur, unit = _extract_number(f"{cap} {text}")
        loss = f"{'-' if (num is not None and num < 0) else ''}{cur}{abs(num):g}{unit}" if num is not None else _short_phrase(cap or "关键拐点", 8)
        rows = [
            {"item": phrases[0], "desc": descs[0], "delta": "关键变量", "pill": "重点关注", "tone": "warn"},
            {"item": phrases[1], "desc": descs[1], "delta": "刚性支出", "pill": "吞噬利润", "tone": "bad"},
            {"item": phrases[2], "desc": descs[2], "delta": "持续累加", "pill": "直击真相", "tone": "bad"},
        ]
        segs = [p.strip() for p in re.split(r"[，。！？；：、｜|/,\n]+", str(text or cap or "")) if p.strip()]
        verdict = next((p for p in segs if any(k in p for k in ("剩", "净", "结余", "真相", "结果", "代价", "算"))), phrases[2])
        return {
            "title": _short_phrase(idea, 12) + " · 真实拆解表",
            "tag": "关键明细",
            "rows": rows,
            "verdictSub": "综合核算真实结果",
            "verdictText": _smart_trim(verdict, 16),
            "heroNum": loss,
            "heroTag": "核心结论",
        }

    if scene == "flow_compare":
        parts = _extract_phrases(pool_texts, topic or [title, "关键转折", "真实结果"], need=3, max_len=8)
        num, cur_n, unit = _extract_number(f"{cap} {text}")
        end_main = f"{cur_n}{num:g}{unit}" if num is not None else parts[2]
        return {
            "eye": _short_phrase(idea, 12) + " · " + (direction or "本质拆解"),
            "boxes": [
                {"lbl": "第一步 · 起点", "main": parts[0], "sub": "表象与投入"},
                {"lbl": "第二步 · 转折", "main": parts[1], "sub": "隐藏的变量"},
                {"lbl": "第三步 · 结果", "main": end_main, "sub": "真正的代价", "red": True},
            ],
            "verdict": next((p.strip() for p in re.split(r"[，。！？；：、｜|/,\n]+", str(text or cap or ""))
                             if any(k in p for k in ("离职", "结果", "代价", "真相", "不是", "而是", "最后", "其实"))),
                            _short_phrase(cap or text, 18)),
        }

    if scene == "vote_checks":
        voters = _extract_phrases(pool_texts, topic or [f"项 0{i+1}" for i in range(7)], need=7, max_len=7)
        n = 5 if len(voters) < 6 else 7
        return {"title": _short_phrase(cap or text, 18), "items": voters[:n], "tally": f"{n} / {n}　逐 项 确 认"}

    if scene == "phone_alert":
        msgs = _extract_phrases(pool_texts, topic or ["新消息", "系统提醒"], need=2, max_len=20)
        num, _, _ = _extract_number(f"{cap} {text}")
        cnt = int(abs(num)) if num is not None and 2 <= abs(num) <= 999 else 12
        return {
            "group": _short_phrase(idea, 10) + f" ({cnt})",
            "groupAfter": _short_phrase(idea, 10) + f" ({max(1, cnt - 1)})",
            "msg1Sender": "关键角色", "msg1": msgs[0],
            "msg2Sender": "系统通知", "msg2": msgs[1] if len(msgs) > 1 else msgs[0],
            "alert": _short_phrase(cap or text, 14),
        }

    if scene == "snow_walk":
        lantern = _short_phrase(topic[1] if len(topic) > 1 else (topic[0] if topic else idea), 3) or direction[:3]
        far_sign = _short_phrase(cap or cur[0] if cur else idea, 8)
        return {"signEye": _short_phrase(topic[0] if topic else idea, 8) or "远方",
                "signText": far_sign or "热闹表象", "lantern": lantern or "前行"}

    if scene == "finale_card":
        main_title = _short_phrase(cap or idea, 12)
        formula_line = _smart_trim(text.rstrip("。！"), 24) if text else _short_phrase(idea, 22)
        seal_txt = _short_phrase(direction or topic[0] if topic else "结论", 4)
        if seal_txt == main_title:
            seal_txt = "核心判断"
        return {
            "eye": _short_phrase(idea, 12) + " · " + (direction or "结语"),
            "quote": main_title,
            "pillBad": "表象 ×",
            "pillGood": "真相 ✓",
            "formula": formula_line,
            "seal": seal_txt,
            "sub": _short_phrase(idea, 18),
        }

    if scene == "resume_scroll":
        num, _, _ = _extract_number(f"{cap} {text}")
        cnt = f"{abs(num):g}" if num is not None else "—"
        short_idea = _short_phrase(idea, 6)
        items = [x for x in _extract_phrases(pool_texts, topic or [title, "关键条件", "核心诉求"], need=8, max_len=12)
                 if short_idea not in x][:5] or [title]
        return {
            "title": _short_phrase(idea, 12) + " · 投递/清单流",
            "count": cnt,
            "items": items,
            "status": _short_phrase(cur[1] if len(cur) > 1 else (direction or "等待回应"), 10),
            "sub": _smart_trim(text.rstrip("。！"), 26),
        }

    if scene == "topic_split":
        left = _short_phrase(cur[0] if cur else idea, 12)
        right = _short_phrase(cur[1] if len(cur) > 1 else (cur[0] if cur else title), 12)
        return {
            "title": _short_phrase(idea, 12) + " · 正反对照",
            "leftLabel": "他们说的", "left": left,
            "rightLabel": "真实情况", "right": right,
            "verdict": _short_phrase(cur[-1] if cur else cap or text, 18),
        }

    if scene == "story_illust":
        from .aigc_pipeline import infer_story_illustration
        skey = str(params.get("storyIllust") or infer_story_illustration(f"{cap} {text} {vis}") or "boss_pie")
        return {
            "storyKey": skey,
            "title": _short_phrase(cap or title, 12),
            "bubble": _short_phrase(text or cap, 16),
        }

    if scene == "lottie_stage":
        lottie_dir = AIGC_DIR / "lottie"
        chosen = None
        req_name = str(params.get("lottieFile") or "").strip()
        if req_name and (lottie_dir / req_name).is_file():
            chosen = lottie_dir / req_name
        elif lottie_dir.is_dir():
            files = sorted(lottie_dir.glob("*.json"))
            if files:
                chosen = files[shot_idx % len(files)]
        anim_data = None
        if chosen and chosen.is_file():
            try:
                anim_data = json.loads(chosen.read_text(encoding="utf-8"))
            except Exception:
                anim_data = None
        return {
            "lottieName": chosen.name if chosen else "",
            "animData": anim_data,
            "title": _short_phrase(cap or title, 14),
            "sub": _short_phrase(text or cap, 22),
        }

    if scene == "essay_board":
        layout = str(params.get("essayLayout") or ("boxes_hook" if shot_idx == 0 else ("verdict_seal" if shot_idx == total - 1 else ("balance_compare", "funnel_leak", "formula_chalk", "ledger_pile")[shot_idx % 4])))
        return {
            "layout": layout,
            "title": _short_phrase(cap or title, 14),
            "sub": _short_phrase(text or cap, 26),
            "points": _cur_phrases(el, need=4, max_len=10),
        }

    # media_showcase
    asset_url = ""
    asset_path = str(el.get("asset") or "").strip()
    if asset_path and Path(asset_path).is_file():
        asset_url = Path(asset_path).resolve().as_uri()
    return {"assetUrl": asset_url, "title": title, "sub": _short_phrase(text, 24)}


def build_cinema_payload(project: dict, peaks: list[list[float]] | None = None,
                         timeline_override: list[dict] | None = None) -> dict:
    """把项目数据 + STFT 强拍峰编译为完整的 2.5D HTML 舞台 JSON 规格。"""
    settings = project.get("settings") or {}
    aspect = str(settings.get("aspect") or "16:9")
    w, h = (720, 1280) if aspect == "9:16" else (1280, 720)
    if settings.get("width") and settings.get("height"):
        w, h = int(settings["width"]), int(settings["height"])
    fps = int(settings.get("fps") or 30)
    explicit_style = str(settings.get("stylePack") or project.get("stylePack") or "")
    tpl_raw = str(settings.get("template") or project.get("template") or "")
    style_pack_key = select_style_pack(
        str(project.get("idea") or project.get("name") or ""),
        str(project.get("direction") or ""),
        explicit_style,
    )
    style_pack = STYLE_PACKS[style_pack_key]
    tpl_key = style_pack["themeKey"] if not (tpl_raw in THEME_SKINS and tpl_raw != "black_gold_fable" and not explicit_style) else tpl_raw
    skin = dict(THEME_SKINS.get(tpl_key) or THEME_SKINS["black_gold_fable"])
    timeline = timeline_override if timeline_override is not None else (project.get("timeline") or [])
    shots_raw = sorted([e for e in timeline if e.get("type") in ("shot", "visual")], key=lambda e: float(e.get("start") or 0))
    subs_raw = sorted([e for e in timeline if e.get("type") == "subtitle"], key=lambda e: float(e.get("start") or 0))
    if not shots_raw:
        dur_fb = float(settings.get("duration") or 12.0)
        shots_raw = [{"id": "el_01", "type": "shot", "start": 0.0, "end": dur_fb,
                      "text": str(project.get("idea") or project.get("name") or "脑洞片场"),
                      "caption": str(project.get("name") or "脑洞片场"), "params": {}}]
    dur = max(float(settings.get("duration") or 0), max(float(s.get("end") or 0) for s in shots_raw), 1.0)
    peaks = peaks or []

    cuts = []
    event_beats: dict = {}
    prev_scene = ""
    prev_fx = ""
    used_scenes: set[str] = set()
    prev_texts: list[str] = []
    for i, sh in enumerate(shots_raw):
        st = round(float(sh.get("start") or 0), 3)
        en = round(float(sh.get("end") or dur), 3)
        if en <= st:
            continue
        params = sh.get("params") or {}
        scene, variant = infer_scene_and_variant(sh, i, len(shots_raw), prev_scene, project, used_scenes)
        prev_scene = scene
        used_scenes.add(scene)
        motion, fx, trans = infer_shot_fx(sh, i, len(shots_raw), style_pack_key, scene, prev_fx)
        prev_fx = fx
        flash = float(params.get("flash") or 0)
        if flash <= 0 and i > 0:
            if trans in ("flash", "flash_cut") or float(params.get("beatStrength") or 0) >= 3.2:
                flash = 0.14
            elif scene in ("stamp_notice", "ledger_breakdown", "redlines_converge", "vote_checks"):
                flash = 0.10
        sdata = _build_scene_data(scene, variant, sh, project, i, len(shots_raw), prev_texts)
        prev_texts.extend([str(sh.get("caption") or ""), str(sh.get("text") or "")])
        cut_id = i + 1
        d = max(0.3, en - st)
        # 内部动作强拍点吸附到真实 STFT 强拍
        eb: dict = {
            "hit": _snap_to_nearest_peak(st + d * 0.34, peaks, st + 0.08, max(st + 0.12, en - 0.12)),
            "accent": _snap_to_nearest_peak(st + d * 0.58, peaks, st + 0.10, max(st + 0.14, en - 0.10)),
            "seq": [
                _snap_to_nearest_peak(st + d * (0.12 + 0.58 * k / 6.0), peaks, st + 0.05, max(st + 0.08, en - 0.12), tol=0.20)
                for k in range(7)
            ],
            "flips": [
                _snap_to_nearest_peak(st + d * (0.14 + 0.56 * k / 4.0), peaks, st + 0.05, max(st + 0.08, en - 0.15), tol=0.20)
                for k in range(5)
            ],
        }
        event_beats[str(cut_id)] = eb
        cuts.append({
            "id": cut_id, "t": st, "end": en, "dur": round(d, 3),
            "scene": scene, "variant": variant, "motion": motion,
            "fx": fx, "transition": trans, "flash": flash,
            "label": str(sh.get("shotType") or params.get("tag") or scene),
            "kicker": str(project.get("name") or project.get("idea") or "脑洞片场")[:18],
            "data": sdata,
        })

    lines = _split_caption_lines(subs_raw, shots_raw, max_chars=13 if h > w else 18)
    kicker_left = str(project.get("name") or project.get("idea") or "脑洞片场")[:14]
    kicker_right = str(project.get("direction") or style_pack["name"])[:10]
    return {
        "width": w, "height": h, "fps": fps, "duration": round(dur, 3),
        "isPortrait": h > w,
        "template": tpl_key,
        "stylePack": style_pack_key,
        "stylePackName": style_pack["name"],
        "skin": skin,
        "kicker": f"{kicker_left}　|　{kicker_right}",
        "cuts": cuts,
        "lines": lines,
        "eventBeats": event_beats,
        "peaks": [round(float(p[0]), 3) for p in peaks[:320] if isinstance(p, (list, tuple)) and p],
    }


CINEMA_HTML_TEMPLATE = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<title>__TITLE__</title>
<style>
  * { box-sizing: border-box; margin: 0; padding: 0; }
  :root {
    --w: __WIDTH__px;
    --h: __HEIGHT__px;
    --bg0: __BG0__; --bg1: __BG1__; --bg2: __BG2__;
    --ink: __INK__; --muted: __MUTED__;
    --acc: __ACCENT__; --acc2: __ACCENT2__; --good: __GOOD__;
    --card-bg: __CARD_BG__; --card-border: __CARD_BORDER__;
    --paper-bg: __PAPER_BG__; --paper-ink: __PAPER_INK__;
    --rim: __RIM__; --font: __FONT__;
    --flash-c: __FLASH_C__; --flash-e: __FLASH_E__;
    --grain: __GRAIN__;
  }
  html, body {
    width: var(--w); height: var(--h); overflow: hidden;
    background: var(--bg0); font-family: var(--font);
    -webkit-font-smoothing: antialiased;
  }
  #stage {
    position: relative; width: var(--w); height: var(--h); overflow: hidden;
    background: var(--bg0); color: var(--ink);
  }
  .scene-panel {
    position: absolute; inset: 0; width: 100%; height: 100%;
    overflow: hidden; display: none;
  }
  .scene-panel.active { display: block; }
  .layer-bg {
    position: absolute; left: -9%; top: -9%; width: 118%; height: 118%;
    transform-origin: 50% 50%; filter: blur(2.6px); will-change: transform;
  }
  .layer-mid {
    position: absolute; inset: 0; width: 100%; height: 100%;
    transform-origin: 50% 50%; will-change: transform;
    display: flex; align-items: center; justify-content: center;
  }
  .layer-fg {
    position: absolute; left: -5%; top: -5%; width: 110%; height: 110%;
    pointer-events: none; transform-origin: 50% 50%; will-change: transform;
  }
  .layer-bg svg, .layer-fg svg { width: 100%; height: 100%; display: block; }

  /* 全局电影后期 */
  #flash {
    position: absolute; inset: 0; pointer-events: none; z-index: 60; opacity: 0;
    background: radial-gradient(ellipse at 50% 45%, var(--flash-c) 0%, var(--flash-e) 55%, rgba(0,0,0,0) 85%);
  }
  #transWipe {
    position: absolute; inset: 0; pointer-events: none; z-index: 58; opacity: 0;
    background: linear-gradient(90deg, transparent, var(--flash-c) 45%, var(--flash-e) 55%, transparent);
  }
  #vignette {
    position: absolute; inset: 0; pointer-events: none; z-index: 65;
    background:
      radial-gradient(ellipse at 50% 42%, rgba(0,0,0,0) 54%, rgba(0,0,0,.30) 100%),
      linear-gradient(to top, rgba(4,4,6,.45) 0%, rgba(4,4,6,.16) 14%, rgba(4,4,6,0) 28%);
  }
  body.light-theme #vignette {
    background:
      radial-gradient(ellipse at 50% 42%, rgba(0,0,0,0) 58%, rgba(25,20,14,.28) 100%),
      linear-gradient(to top, rgba(16,14,12,.76) 0%, rgba(16,14,12,.32) 14%, rgba(0,0,0,0) 28%);
  }
  #grain {
    position: absolute; inset: 0; pointer-events: none; z-index: 66; opacity: var(--grain);
    background-image: radial-gradient(var(--acc) .65px, transparent .65px);
    background-size: 6px 6px;
  }
  #kicker {
    position: absolute; top: 24px; left: 50%; transform: translateX(-50%);
    font-size: 14px; letter-spacing: 5px; color: var(--acc); opacity: .9; z-index: 70;
    text-shadow: 0 2px 10px rgba(0,0,0,.85); white-space: nowrap;
  }
  body.portrait #kicker { top: 46px; font-size: 16px; letter-spacing: 4px; }
  body.light-theme #kicker { text-shadow: none; font-weight: 700; }

  #caption {
    position: absolute; left: 56px; right: 56px; bottom: 32px;
    text-align: center; font-size: 31px; line-height: 1.42; font-weight: 800;
    letter-spacing: 1.2px; color: #fffaf0; z-index: 75;
    text-shadow: 0 3px 0 #000, 0 0 18px rgba(0,0,0,.95), 0 4px 14px rgba(0,0,0,.9);
  }
  body.portrait #caption {
    left: 40px; right: 40px; bottom: 112px; font-size: 34px; line-height: 1.46;
  }
  #caption .hl   { color: #ffbe5c; }
  #caption .red  { color: #ff5b4d; }
  #caption .gold { color: #f8d67a; }

  /* ======== 1. 塔罗牌阵 ======== */
  #tarotFanLayer {
    position: relative; width: 100%; height: 100%;
    display: flex; align-items: center; justify-content: center; gap: 22px; padding-bottom: 52px;
  }
  body.portrait #tarotFanLayer { gap: 10px; flex-wrap: wrap; padding: 120px 28px 180px; align-content: center; }
  .tarot-card {
    position: relative; width: 176px; height: 274px; border-radius: 13px;
    background: linear-gradient(155deg, #271b11, #120c08 58%, #1e140c);
    border: 2px solid var(--acc);
    box-shadow: 0 22px 54px rgba(0,0,0,.85), inset 0 0 0 7px rgba(240,193,100,.14);
    display: flex; flex-direction: column; align-items: center; justify-content: center;
    transform-origin: center center; overflow: hidden; flex: 0 0 auto;
  }
  body.portrait .tarot-card { width: 122px; height: 196px; }
  .tarot-card::before {
    content: ""; position: absolute; inset: 10px; border: 1px solid rgba(240,193,100,.38); border-radius: 8px;
  }
  .tarot-card .num { position: absolute; top: 14px; left: 16px; font-size: 13px; color: var(--acc); letter-spacing: 2px; }
  .tarot-card .glyph { font-size: 54px; color: var(--acc); opacity: .72; }
  .tarot-card .orn { font-size: 13px; color: var(--acc); letter-spacing: 6px; margin-bottom: 12px; opacity: .88; }
  .tarot-card .ttl { font-size: 20px; font-weight: 800; color: #fff1cc; letter-spacing: 1.5px; text-align: center; padding: 0 12px; line-height: 1.35; word-break: keep-all; }
  body.portrait .tarot-card .ttl { font-size: 19px; }
  .tarot-card .corner { position: absolute; bottom: 12px; right: 14px; font-size: 10px; color: var(--muted); letter-spacing: 1.5px; }
  .tarot-card.highlight {
    border-color: var(--acc2);
    box-shadow: 0 0 60px rgba(235,88,68,.46), 0 26px 65px rgba(0,0,0,.9), inset 0 0 0 8px rgba(255,140,104,.22);
  }
  #tarotHeroWrap { position: absolute; inset: 0; display: none; align-items: center; justify-content: center; padding-bottom: 48px; }
  #tarotHeroCard {
    position: relative; width: 292px; height: 422px; border-radius: 16px;
    background: var(--card-bg); border: 3px solid var(--acc);
    box-shadow: 0 0 95px rgba(240,160,68,.36), 0 32px 80px rgba(0,0,0,.92), inset 0 0 0 10px rgba(242,201,115,.16);
    display: flex; flex-direction: column; align-items: center; justify-content: center; text-align: center; padding: 24px;
  }
  #tarotHeroCard::before { content: ""; position: absolute; inset: 15px; border: 1.5px solid rgba(242,201,115,.48); border-radius: 10px; }
  #tarotHeroCard .h-roman { position: absolute; top: 24px; font-size: 14px; color: var(--acc); letter-spacing: 5px; }
  #tarotHeroCard .h-title { font-size: 40px; font-weight: 900; color: var(--ink); letter-spacing: 5px; margin-top: 12px; }
  #tarotHeroCard .h-rule { width: 126px; height: 2px; background: linear-gradient(90deg,transparent,var(--acc),transparent); margin: 18px 0; }
  #tarotHeroCard .h-sub { font-size: 16px; color: var(--acc2); letter-spacing: 4px; font-weight: 700; }

  /* ======== 5. 动态数据大屏 ======== */
  #profitCard {
    width: 860px; max-width: 90%; background: var(--card-bg);
    border: 2px solid var(--card-border); border-radius: 16px;
    box-shadow: 0 30px 80px rgba(0,0,0,.72), inset 0 0 0 1px rgba(255,255,255,.08);
    padding: 28px 34px; margin-bottom: 42px;
  }
  body.portrait #profitCard { padding: 30px 24px; margin-bottom: 80px; }
  #profitCard .p-head { display: flex; justify-content: space-between; align-items: center; border-bottom: 1px solid rgba(255,255,255,.16); padding-bottom: 14px; gap: 12px; }
  #profitCard .p-title { font-size: 21px; color: var(--acc); letter-spacing: 2px; font-weight: 800; }
  #profitCard .p-badge {
    font-size: 14px; color: #fff; letter-spacing: 2px; font-weight: 800;
    background: rgba(220,48,38,.85); border: 1px solid rgba(255,140,120,.7);
    padding: 5px 14px; border-radius: 99px; white-space: nowrap;
  }
  #profitCard .p-metrics { display: flex; justify-content: space-between; align-items: flex-end; margin-top: 18px; gap: 14px; flex-wrap: wrap; }
  #profitCard .p-tags { display: flex; gap: 8px; flex-wrap: wrap; }
  #profitCard .p-chip {
    font-size: 14px; font-weight: 700; padding: 5px 12px; border-radius: 8px;
    background: rgba(235,72,54,.18); border: 1px solid rgba(255,112,92,.48); color: #ff9c8e;
  }
  #profitCard .p-val { font-size: 56px; font-weight: 900; letter-spacing: 1.5px; line-height: 1.05; text-align: right; }
  body.portrait #profitCard .p-val { font-size: 46px; }
  #profitCard .p-sub { font-size: 14px; color: var(--muted); letter-spacing: 2px; margin-top: 5px; text-align: right; }

  /* ======== 7. 红头通知与重锤盖章 ======== */
  #noticeWrap { position: relative; display: flex; align-items: center; justify-content: center; width: 100%; height: 100%; padding-bottom: 42px; }
  #noticePaper {
    position: relative; width: 740px; max-width: 88%; min-height: 410px;
    background: var(--paper-bg); border: 3px solid var(--acc); border-radius: 8px;
    box-shadow: 0 32px 90px rgba(0,0,0,.78), inset 0 0 40px rgba(105,68,28,.14);
    padding: 36px 46px 64px; color: var(--paper-ink); overflow: hidden;
  }
  body.portrait #noticePaper { padding: 34px 28px 66px; min-height: 460px; }
  #noticePaper .n-kicker { font-size: 14px; letter-spacing: 5px; opacity: .72; text-align: center; font-weight: 700; }
  #noticePaper .n-title { font-size: 31px; font-weight: 900; letter-spacing: 4px; text-align: center; margin: 12px 0 22px; padding-bottom: 14px; border-bottom: 2px solid var(--acc); }
  body.portrait #noticePaper .n-title { font-size: 27px; }
  #noticePaper .n-body { font-size: 21px; line-height: 1.95; }
  #noticePaper .n-foot { position: absolute; bottom: 22px; right: 36px; font-size: 15px; opacity: .72; letter-spacing: 3px; font-weight: 700; }
  #noticeTear { position: absolute; inset: 0; pointer-events: none; display: none; }
  #stampMark {
    position: absolute; left: 52%; top: 61%;
    padding: 13px 32px; border: 7px solid #c62a20; border-radius: 10px;
    color: #d63024; font-size: 46px; font-weight: 900; letter-spacing: 7px;
    background: rgba(160,20,14,.14);
    box-shadow: 0 0 34px rgba(206,42,32,.42), inset 0 0 20px rgba(206,42,32,.2);
    transform-origin: center center; white-space: nowrap; opacity: 0;
  }
  body.portrait #stampMark { font-size: 36px; padding: 10px 22px; letter-spacing: 5px; }
  #stampMark2 {
    position: absolute; left: 60%; top: 64%;
    padding: 9px 22px; border: 5px solid #b81f16; border-radius: 8px;
    color: #c8251a; font-size: 32px; font-weight: 900; letter-spacing: 5px;
    background: rgba(160,22,16,.18); transform-origin: center center; white-space: nowrap; opacity: 0;
  }

  /* ======== 8. 利润/对比拆解表 ======== */
  #ledgerPanel {
    width: 900px; max-width: 92%; background: var(--paper-bg);
    border: 3px solid var(--acc); border-radius: 12px;
    box-shadow: 0 34px 96px rgba(0,0,0,.8), inset 0 0 40px rgba(120,82,36,.12);
    padding: 26px 34px; color: var(--paper-ink); margin-bottom: 44px;
  }
  body.portrait #ledgerPanel { padding: 24px 20px; margin-bottom: 88px; }
  #ledgerPanel .l-head { display: flex; justify-content: space-between; align-items: center; border-bottom: 2px solid var(--acc); padding-bottom: 12px; margin-bottom: 12px; gap: 10px; }
  #ledgerPanel .l-title { font-size: 25px; font-weight: 900; letter-spacing: 2px; }
  body.portrait #ledgerPanel .l-title { font-size: 20px; }
  #ledgerPanel .l-tag { font-size: 13px; color: #fff4e4; background: #a8251a; padding: 5px 12px; border-radius: 5px; font-weight: 700; white-space: nowrap; }
  #ledgerPanel table { width: 100%; border-collapse: collapse; }
  #ledgerPanel th { text-align: left; font-size: 14px; opacity: .72; padding: 6px 8px 10px; border-bottom: 1.5px solid rgba(130,95,45,.45); }
  #ledgerPanel td { padding: 14px 8px; border-bottom: 1px dashed rgba(130,95,45,.4); font-weight: 700; font-size: 18px; }
  body.portrait #ledgerPanel td { font-size: 15px; padding: 12px 6px; }
  #ledgerPanel tr.hi { background: rgba(205,40,28,.16); }
  .pill-bad { background: #b72318; color: #fff6ea; padding: 3px 10px; border-radius: 5px; font-size: 14px; white-space: nowrap; }
  .pill-warn { background: #a85414; color: #fff6ea; padding: 3px 10px; border-radius: 5px; font-size: 14px; white-space: nowrap; }
  #ledgerBottomBox {
    position: relative; margin-top: 16px; padding: 16px 22px;
    background: linear-gradient(135deg, #42120f, #220807);
    border: 2.5px solid #d93529; border-radius: 10px;
    display: flex; justify-content: space-between; align-items: center; gap: 14px; flex-wrap: wrap;
    box-shadow: 0 10px 28px rgba(175,28,20,.30);
  }
  #ledgerBottomBox .lb-sub { font-size: 13px; color: #e2a495; letter-spacing: 2px; margin-bottom: 3px; }
  #ledgerBottomBox .lb-txt { font-size: 21px; font-weight: 900; color: #fff3de; }
  #ledgerLossNum { font-size: 48px; font-weight: 900; color: #ff4f40; text-shadow: 0 0 24px rgba(255,75,61,.55); }
  #ledgerLossTag { font-size: 14px; font-weight: 900; color: #fff; background: #d92d20; padding: 5px 12px; border-radius: 6px; }
  #ledgerFocusRing {
    position: absolute; inset: -6px; border: 4px solid #ff4536; border-radius: 14px;
    box-shadow: 0 0 34px rgba(255,69,54,.65), inset 0 0 20px rgba(255,69,54,.2); pointer-events: none; opacity: 0;
  }

  /* ======== 9. 三段真相链路 ======== */
  #costCard {
    width: 860px; max-width: 92%; padding: 34px 36px; border-radius: 16px;
    background: var(--card-bg); border: 2.5px solid var(--card-border);
    box-shadow: 0 34px 86px rgba(0,0,0,.78); text-align: center; margin-bottom: 42px;
  }
  body.portrait #costCard { padding: 28px 22px; margin-bottom: 84px; }
  #costCard .c-eye { font-size: 15px; color: var(--acc); letter-spacing: 5px; margin-bottom: 24px; font-weight: 700; }
  #costFlow { display: flex; align-items: center; justify-content: space-between; gap: 12px; }
  body.portrait #costFlow { flex-direction: column; }
  .c-box { flex: 1; width: 100%; padding: 20px 14px; border-radius: 12px; background: rgba(255,255,255,.05); border: 1.5px solid rgba(255,255,255,.18); }
  .c-box.red { background: rgba(205,40,30,.18); border-color: rgba(255,90,76,.65); box-shadow: 0 0 28px rgba(230,58,46,.22); }
  .c-box .cb-lbl { font-size: 13px; color: var(--muted); letter-spacing: 2px; margin-bottom: 8px; }
  .c-box .cb-main { font-size: 23px; font-weight: 900; color: var(--ink); letter-spacing: 1px; line-height: 1.3; }
  .c-box.red .cb-main { color: #ff584a; font-size: 28px; }
  .c-box .cb-sub { font-size: 13px; color: var(--muted); margin-top: 8px; }
  .c-arrow { font-size: 28px; color: var(--acc); font-weight: 900; }
  body.portrait .c-arrow { transform: rotate(90deg); font-size: 22px; }
  #costVerdict {
    margin-top: 26px; padding: 14px 24px; border-radius: 10px;
    background: linear-gradient(90deg, rgba(190,34,24,.18), rgba(225,52,38,.42), rgba(190,34,24,.18));
    border: 1.5px solid rgba(255,102,88,.62);
    font-size: 27px; font-weight: 900; color: #ffe5bd; letter-spacing: 3px;
  }

  /* ======== 10. 多票连勾表决 ======== */
  #voteWrap { display: flex; flex-direction: column; align-items: center; justify-content: center; padding: 0 36px 52px; width: 100%; }
  #voteTitle { font-size: 28px; color: var(--acc); letter-spacing: 4px; font-weight: 800; margin-bottom: 38px; text-align: center; }
  #voteRow { display: flex; gap: 20px; align-items: center; justify-content: center; flex-wrap: wrap; max-width: 96%; }
  .v-slot { display: flex; flex-direction: column; align-items: center; gap: 12px; }
  .v-box {
    width: 98px; height: 98px; border-radius: 14px; background: var(--card-bg);
    border: 2.5px solid var(--card-border); box-shadow: 0 18px 40px rgba(0,0,0,.65);
    display: flex; align-items: center; justify-content: center;
  }
  body.portrait .v-box { width: 84px; height: 84px; }
  .v-box.checked { border-color: #f0483a; box-shadow: 0 0 30px rgba(240,72,58,.46); }
  .v-who { font-size: 14px; color: var(--muted); font-weight: 700; text-align: center; max-width: 104px; }
  #voteTally {
    margin-top: 38px; padding: 10px 34px; border: 2px solid #e04235; border-radius: 8px;
    background: rgba(160,24,18,.28); color: #ff7062; font-size: 25px; font-weight: 900; letter-spacing: 6px;
    opacity: 0;
  }

  /* ======== 11. 手机群聊弹窗 ======== */
  #phoneDevice {
    width: 400px; max-width: 84%; min-height: 468px; border-radius: 36px;
    background: linear-gradient(165deg, #211c17, #0d0b09); border: 4px solid var(--acc);
    box-shadow: 0 36px 96px rgba(0,0,0,.85), inset 0 0 0 2px rgba(255,255,255,.08);
    padding: 20px 24px 28px; display: flex; flex-direction: column; margin-bottom: 42px;
  }
  .ph-notch { width: 96px; height: 10px; background: #050505; border-radius: 99px; margin: 0 auto 16px; }
  .ph-head { text-align: center; font-size: 20px; font-weight: 800; color: var(--acc); letter-spacing: 2px; padding-bottom: 14px; border-bottom: 1px solid rgba(255,255,255,.16); }
  .ph-bubble { margin-top: 18px; background: #26201a; border: 1px solid rgba(255,255,255,.14); border-radius: 12px; padding: 13px 16px; }
  .ph-sender { font-size: 12px; color: var(--acc); letter-spacing: 2px; margin-bottom: 5px; font-weight: 700; }
  .ph-text { font-size: 18px; line-height: 1.5; color: #f6ead6; }
  #phoneSysAlert {
    margin-top: 26px; background: linear-gradient(135deg, #621712, #380d0b);
    border: 2.5px solid #f0483a; border-radius: 12px; padding: 16px 14px;
    text-align: center; font-size: 21px; font-weight: 900; color: #ff8c80;
    letter-spacing: 2px; box-shadow: 0 0 36px rgba(240,72,58,.46); opacity: 0;
  }

  /* ======== 13. 黑底鎏金落版 ======== */
  .fin-beat {
    position: absolute; inset: 0; display: none; flex-direction: column;
    align-items: center; justify-content: center; padding: 0 92px 46px; text-align: center;
  }
  body.portrait .fin-beat { padding: 0 46px 110px; }
  .fin-beat.show { display: flex; }
  .fin-eye { font-size: 16px; letter-spacing: 8px; color: var(--acc); margin-bottom: 24px; font-weight: 700; }
  .fin-quote { font-size: 46px; line-height: 1.55; font-weight: 800; color: var(--ink); letter-spacing: 3px; text-shadow: 0 0 38px rgba(240,188,88,.22); }
  body.portrait .fin-quote { font-size: 38px; }
  .fin-rule { width: 0px; height: 2.5px; margin: 28px 0 26px; background: linear-gradient(90deg, transparent, var(--acc), transparent); }
  .fin-pill {
    font-size: 21px; color: var(--ink); letter-spacing: 4px; font-weight: 700;
    border: 1.5px solid var(--acc); padding: 10px 28px; border-radius: 99px; background: rgba(255,255,255,.06);
  }
  .fin-pill .bad { color: #ff6658; }
  .fin-pill .good { color: #6ee7a8; }
  #finOutroTitle { font-size: 56px; font-weight: 900; letter-spacing: 8px; color: var(--acc); margin-bottom: 14px; }
  body.portrait #finOutroTitle { font-size: 44px; letter-spacing: 5px; }
  #finOutroFormula { font-size: 21px; color: var(--ink); letter-spacing: 3px; font-weight: 700; border: 1.5px solid var(--acc); padding: 10px 28px; border-radius: 99px; background: rgba(255,255,255,.06); }
  #finSealBadge {
    margin-top: 30px; padding: 8px 24px; border: 3px solid #d93c30; border-radius: 8px;
    color: #ff6b5c; font-size: 24px; font-weight: 900; letter-spacing: 7px;
    background: rgba(165,24,18,.22); box-shadow: 0 0 28px rgba(217,60,48,.36); opacity: 0;
  }
  #finOutroSub { margin-top: 24px; font-size: 15px; color: var(--muted); letter-spacing: 6px; }

  /* ======== 14. 自定义图片底图 ======== */
  #mediaImg, .media-slide {
    position: absolute; top: -6%; left: -6%; width: 112%; height: 112%;
    object-fit: cover; display: block;
    filter: contrast(1.04) saturate(1.06);
  }
  #mediaTitleBadge {
    position: absolute; top: 76px; left: 48px; padding: 10px 20px; border-radius: 10px;
    background: rgba(10,12,18,.68); border-left: 4px solid var(--acc);
    backdrop-filter: blur(8px); color: #fff; font-size: 24px; font-weight: 800; letter-spacing: 2px;
  }

  /* ======== 15. 投递/清单滚动流 ======== */
  .rs-wrap {
    width: 78%; max-width: 880px; padding: 28px 34px; border-radius: 18px;
    background: var(--card-bg); border: 1.5px solid var(--card-border);
    box-shadow: 0 24px 70px rgba(0,0,0,.45), 0 0 40px rgba(240,193,100,.10);
  }
  .rs-head { display: flex; align-items: center; justify-content: space-between;
    padding-bottom: 14px; border-bottom: 1px solid rgba(255,255,255,.14); }
  .rs-title { font-size: 25px; font-weight: 900; color: var(--ink); letter-spacing: 2px; }
  .rs-count { font-size: 46px; font-weight: 900; color: var(--acc2); line-height: 1;
    text-shadow: 0 0 22px rgba(230,74,59,.42); }
  .rs-list { display: flex; flex-direction: column; gap: 10px; margin-top: 16px; }
  .rs-row { display: flex; align-items: center; gap: 16px; padding: 12px 18px; border-radius: 10px;
    background: rgba(255,255,255,.055); border: 1px solid rgba(255,255,255,.13); }
  .rs-dot { width: 10px; height: 10px; border-radius: 50%; background: var(--acc); flex: none;
    box-shadow: 0 0 12px var(--acc); }
  .rs-item { flex: 1; font-size: 19px; font-weight: 700; color: var(--ink); }
  .rs-tag { font-size: 13px; font-weight: 800; letter-spacing: 1px; color: var(--acc2);
    padding: 4px 10px; border: 1px solid rgba(230,74,59,.55); border-radius: 6px;
    background: rgba(230,74,59,.13); }
  .rs-foot { margin-top: 16px; font-size: 16px; color: var(--muted); letter-spacing: 2px; }

  /* ======== 16. 正反观点分屏 ======== */
  .ts-wrap { width: 82%; max-width: 980px; }
  .ts-cols { display: flex; align-items: stretch; gap: 0; }
  .ts-col { flex: 1; padding: 28px 30px; border-radius: 14px; min-height: 210px; }
  .ts-left { background: rgba(255,255,255,.05); border: 1.5px solid rgba(255,255,255,.18); }
  .ts-right { background: rgba(230,74,59,.13); border: 1.5px solid rgba(230,74,59,.62);
    box-shadow: 0 0 34px rgba(230,74,59,.18); }
  .ts-lbl { font-size: 14px; letter-spacing: 3px; color: var(--muted); margin-bottom: 18px; }
  .ts-main { font-size: 30px; font-weight: 900; line-height: 1.35; color: var(--ink); }
  .ts-right .ts-main { color: #ff7e6e; }
  .ts-div { width: 64px; display: flex; align-items: center; justify-content: center;
    font-size: 32px; font-weight: 900; color: var(--acc); text-shadow: 0 0 18px var(--acc); }
  .ts-verdict { margin-top: 22px; padding: 14px 22px; border-radius: 10px;
    background: linear-gradient(90deg, rgba(240,193,100,.20), rgba(240,193,100,.04));
    border-left: 4px solid var(--acc); font-size: 21px; font-weight: 800;
    color: var(--ink); letter-spacing: 1px; }
  /* ===== 6 套差异化 2D 渲染画风皮肤 & 动态特效层 ===== */
  #fxLayer { position:absolute; inset:0; pointer-events:none; z-index:42; opacity:0; mix-blend-mode:screen; }
  body.light-theme #fxLayer { mix-blend-mode:multiply; }
  #fxLayer.fx-speed_lines {
    background: repeating-conic-gradient(from 0deg at 50% 50%, rgba(255,255,255,.16) 0deg 2deg, transparent 2deg 11deg);
    -webkit-mask-image: radial-gradient(circle at 50% 50%, transparent 32%, #000 78%);
    mask-image: radial-gradient(circle at 50% 50%, transparent 32%, #000 78%);
  }
  #fxLayer.fx-scanline {
    background: repeating-linear-gradient(0deg, rgba(0,240,255,.11) 0 2px, transparent 2px 6px);
  }
  #fxLayer.fx-glitch_rgb {
    background: linear-gradient(90deg, rgba(255,46,147,.16) 0 33%, transparent 33% 66%, rgba(0,240,255,.16) 66% 100%);
  }
  #fxLayer.fx-highlighter {
    background: linear-gradient(12deg, transparent 74%, rgba(250,204,21,.22) 74% 83%, transparent 83%);
  }
  #fxLayer.fx-spotlight {
    background: radial-gradient(ellipse 56% 52% at 50% 44%, rgba(255,232,175,.18), transparent 72%);
  }
  #fxLayer.fx-halftone_pop {
    background-image: radial-gradient(rgba(255,255,255,.18) 1.5px, transparent 1.5px);
    background-size: 14px 14px;
    -webkit-mask-image: radial-gradient(circle at 50% 50%, transparent 42%, #000 92%);
    mask-image: radial-gradient(circle at 50% 50%, transparent 42%, #000 92%);
  }
  #fxLayer.fx-ink_wash {
    background: radial-gradient(circle at 18% 22%, rgba(30,27,24,.16), transparent 44%),
                radial-gradient(circle at 82% 76%, rgba(185,28,28,.12), transparent 40%);
  }
  #fxLayer.fx-soft_glow {
    background: radial-gradient(ellipse 68% 48% at 50% 24%, rgba(255,255,255,.18), transparent 70%);
  }

  /* 画风差异化材质与字幕排版 */
  body.style-editorial_collage #stage::before {
    content:""; position:absolute; inset:0; pointer-events:none; z-index:4; opacity:.22;
    background-image: linear-gradient(rgba(0,0,0,.05) 1px, transparent 1px), linear-gradient(90deg, rgba(0,0,0,.05) 1px, transparent 1px);
    background-size: 36px 36px;
  }
  body.style-editorial_collage #caption {
    background: rgba(254,240,138,.94); color:#18181b; text-shadow:none; padding: 10px 22px;
    border: 3px solid #18181b; box-shadow: 6px 6px 0 #18181b; border-radius: 4px;
  }
  body.style-cyber_hud #stage::before {
    content:""; position:absolute; inset:0; pointer-events:none; z-index:4; opacity:.26;
    background-image: linear-gradient(rgba(0,240,255,.12) 1px, transparent 1px), linear-gradient(90deg, rgba(0,240,255,.12) 1px, transparent 1px);
    background-size: 44px 44px;
  }
  body.style-cyber_hud #caption {
    background: rgba(7,14,32,.84); border: 1.5px solid rgba(0,240,255,.72);
    box-shadow: 0 0 22px rgba(0,240,255,.26); padding: 10px 24px; border-radius: 6px;
    font-family: "SF Mono","Menlo","PingFang SC",monospace; letter-spacing: .04em;
  }
  body.style-minimal_fresh #caption {
    background: rgba(255,255,255,.90); color:#111827; text-shadow:none;
    padding: 10px 26px; border-radius: 999px; border: 1px solid rgba(17,24,39,.12);
    box-shadow: 0 10px 28px rgba(15,23,42,.12);
  }
  body.style-comic_panel #stage::before {
    content:""; position:absolute; inset:0; pointer-events:none; z-index:4; opacity:.14;
    background-image: radial-gradient(#ffffff 1.2px, transparent 1.2px); background-size: 12px 12px;
  }
  body.style-comic_panel #caption {
    background: transparent; color:#ffffff; border:none; box-shadow:none;
    text-shadow: 0 3px 12px rgba(0,0,0,.92), 0 0 2px rgba(0,0,0,1);
    padding: 4px 12px;
  }
  body.style-guochao_ink #caption {
    background: rgba(250,246,238,.90); color:#1f1a17; text-shadow:none;
    border-top: 2px solid #b91c1c; border-bottom: 2px solid #b91c1c;
    padding: 10px 28px; letter-spacing: .08em;
  }
  /* 黑红手绘精装风（毛概/商业洞察爆款同款） */
  body.style-handdrawn_essay #stage {
    background: #f4efe4;
  }
  body.style-handdrawn_essay #stage::before {
    content:""; position:absolute; inset:0; pointer-events:none; z-index:4; opacity:.45;
    background-image:
      linear-gradient(rgba(120,105,85,.10) 1px, transparent 1px),
      linear-gradient(90deg, rgba(120,105,85,.10) 1px, transparent 1px);
    background-size: 32px 32px;
  }
  body.style-handdrawn_essay #vignette {
    background: radial-gradient(ellipse 84% 80% at 50% 48%, transparent 58%, rgba(88,72,52,.22) 100%);
  }
  body.style-handdrawn_essay #kicker {
    color: #574c3f; text-shadow: none; font-weight: 800; letter-spacing: .12em;
  }
  body.style-handdrawn_essay #caption {
    background: rgba(244,239,228,.92); color: #1c1917; text-shadow: none;
    border-bottom: 3px solid #c82822; padding: 6px 20px; border-radius: 2px;
    font-weight: 800;
  }
</style>
</head>
<body class="__BODY_CLASS__">
<div id="stage">
  <!-- 1. 塔罗牌阵 -->
  <div class="scene-panel" id="sc-tarot_fan">
    <div class="layer-bg"><svg viewBox="0 0 1500 900" preserveAspectRatio="xMidYMid slice">
      <defs><radialGradient id="tg" cx="50%" cy="46%" r="55%"><stop offset="0%" stop-color="__BG2__"/><stop offset="60%" stop-color="__BG1__"/><stop offset="100%" stop-color="__BG0__"/></radialGradient></defs>
      <rect width="1500" height="900" fill="url(#tg)"/>
      <g stroke="__ACCENT__" fill="none" opacity=".24">
        <circle cx="750" cy="440" r="240" stroke-width="1.6"/>
        <circle cx="750" cy="440" r="350" stroke-width="1.2" stroke-dasharray="8 10"/>
        <polygon points="750,80 1053,605 447,605" stroke-width="1.2" opacity=".55"/>
        <polygon points="750,800 1053,275 447,275" stroke-width="1.2" opacity=".55"/>
      </g></svg></div>
    <div class="layer-mid"><div id="tarotFanLayer"></div><div id="tarotHeroWrap"><div id="tarotHeroCard">
      <div class="h-roman" id="thRoman">ARCANA · V</div>
      <svg viewBox="0 0 72 72" width="66" height="66"><circle cx="36" cy="36" r="30" fill="none" stroke="__ACCENT__" stroke-width="2" opacity=".8"/><path d="M18 46 L31 28 L41 37 L54 18" fill="none" stroke="__ACCENT2__" stroke-width="4" stroke-linecap="round"/><polyline points="45,18 54,18 54,27" fill="none" stroke="__ACCENT2__" stroke-width="4" stroke-linecap="round"/></svg>
      <div class="h-title" id="thTitle">关键反转</div><div class="h-rule"></div><div class="h-sub" id="thSub">真相揭晓</div>
    </div></div></div>
    <div class="layer-fg"><svg id="fg-tarot_fan" viewBox="0 0 1400 800" preserveAspectRatio="xMidYMid slice"></svg></div>
  </div>

  <!-- 2. 群像长桌全景 -->
  <div class="scene-panel" id="sc-council_table">
    <div class="layer-bg"><svg viewBox="0 0 1500 900" preserveAspectRatio="xMidYMid slice">
      <defs>
        <linearGradient id="wsWall" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stop-color="__BG0__"/><stop offset="55%" stop-color="__BG2__"/><stop offset="100%" stop-color="__BG0__"/></linearGradient>
        <radialGradient id="wsWarm" cx="50%" cy="38%" r="52%"><stop offset="0%" stop-color="__ACCENT__" stop-opacity=".48"/><stop offset="52%" stop-color="__BG2__" stop-opacity=".18"/><stop offset="100%" stop-color="#000" stop-opacity="0"/></radialGradient>
        <radialGradient id="wsRed" cx="50%" cy="38%" r="52%"><stop offset="0%" stop-color="#d63b2d" stop-opacity=".46"/><stop offset="55%" stop-color="#6b1812" stop-opacity=".16"/><stop offset="100%" stop-color="#000" stop-opacity="0"/></radialGradient>
        <radialGradient id="wsCold" cx="50%" cy="38%" r="52%"><stop offset="0%" stop-color="#7ca4c4" stop-opacity=".38"/><stop offset="55%" stop-color="#243242" stop-opacity=".14"/><stop offset="100%" stop-color="#000" stop-opacity="0"/></radialGradient>
      </defs>
      <rect width="1500" height="900" fill="url(#wsWall)"/>
      <g fill="rgba(0,0,0,.38)" stroke="__ACCENT__" stroke-width="1.3" opacity=".45">
        <rect x="110" y="150" width="290" height="390" rx="4"/><rect x="1100" y="150" width="290" height="390" rx="4"/>
        <line x1="110" y1="260" x2="400" y2="260"/><line x1="110" y1="380" x2="400" y2="380"/>
        <line x1="1100" y1="260" x2="1390" y2="260"/><line x1="1100" y1="380" x2="1390" y2="380"/>
      </g>
      <ellipse id="wsLampHalo" cx="750" cy="360" rx="580" ry="380" fill="url(#wsWarm)"/>
      <g stroke="__ACCENT__" stroke-width="2.2" fill="none"><line x1="750" y1="0" x2="750" y2="148"/><path d="M702 182 Q750 130 798 182 Z" fill="__BG1__"/><ellipse id="wsLampBulb" cx="750" cy="184" rx="46" ry="9" fill="__ACCENT__" opacity=".75"/></g>
    </svg></div>
    <div class="layer-mid"><svg id="mid-table-svg" viewBox="0 0 1280 720" width="100%" height="100%" preserveAspectRatio="xMidYMid meet"></svg></div>
    <div class="layer-fg"><svg id="fg-council_table" viewBox="0 0 1400 800" preserveAspectRatio="xMidYMid slice"></svg></div>
  </div>

  <!-- 3. 群情压迫正打 -->
  <div class="scene-panel" id="sc-crowd_pressure">
    <div class="layer-bg"><svg viewBox="0 0 1500 900" preserveAspectRatio="xMidYMid slice">
      <defs>
        <radialGradient id="crRed" cx="50%" cy="42%" r="58%"><stop offset="0%" stop-color="#5a1b14"/><stop offset="56%" stop-color="#220c09"/><stop offset="100%" stop-color="__BG0__"/></radialGradient>
        <radialGradient id="crCold" cx="50%" cy="42%" r="58%"><stop offset="0%" stop-color="#1e2d3b"/><stop offset="58%" stop-color="#10151c"/><stop offset="100%" stop-color="__BG0__"/></radialGradient>
        <radialGradient id="crCheer" cx="50%" cy="40%" r="58%"><stop offset="0%" stop-color="#6b1d12"/><stop offset="52%" stop-color="#301009"/><stop offset="100%" stop-color="__BG0__"/></radialGradient>
      </defs>
      <rect id="crowdBgFill" width="1500" height="900" fill="url(#crRed)"/>
      <g id="crowdWordBg" fill="#ff5244" opacity=".13" font-size="96" font-weight="900">
        <text id="cw1" x="140" y="275">热议</text><text id="cw2" x="590" y="210">反转</text><text id="cw3" x="1080" y="280">真相</text>
      </g>
    </svg></div>
    <div class="layer-mid"><svg id="mid-crowd-svg" viewBox="0 0 1280 720" width="100%" height="100%" preserveAspectRatio="xMidYMid meet"></svg></div>
    <div class="layer-fg"><svg id="fg-crowd_pressure" viewBox="0 0 1400 800" preserveAspectRatio="xMidYMid slice"></svg></div>
  </div>

  <!-- 4. 主角孤立反打 -->
  <div class="scene-panel" id="sc-hero_closeup">
    <div class="layer-bg"><svg viewBox="0 0 1500 900" preserveAspectRatio="xMidYMid slice">
      <defs>
        <radialGradient id="hbGrad" cx="46%" cy="42%" r="60%"><stop offset="0%" stop-color="__BG2__"/><stop offset="56%" stop-color="__BG1__"/><stop offset="100%" stop-color="__BG0__"/></radialGradient>
        <radialGradient id="hbSnow" cx="50%" cy="40%" r="60%"><stop offset="0%" stop-color="#16263a"/><stop offset="56%" stop-color="#0a1220"/><stop offset="100%" stop-color="#04070e"/></radialGradient>
        <radialGradient id="hbWarm" cx="72%" cy="30%" r="44%"><stop offset="0%" stop-color="__ACCENT__" stop-opacity=".32"/><stop offset="100%" stop-color="#000" stop-opacity="0"/></radialGradient>
        <radialGradient id="hbRed" cx="22%" cy="42%" r="36%"><stop offset="0%" stop-color="__ACCENT2__" stop-opacity=".30"/><stop offset="100%" stop-color="#000" stop-opacity="0"/></radialGradient>
      </defs>
      <rect id="heroBgBase" width="1500" height="900" fill="url(#hbGrad)"/>
      <rect width="1500" height="900" fill="url(#hbWarm)"/>
      <rect id="heroBgRed" width="1500" height="900" fill="url(#hbRed)" opacity="0.5"/>
      <circle cx="290" cy="240" r="56" fill="__ACCENT__" opacity=".12"/>
      <circle cx="1180" cy="220" r="78" fill="__ACCENT__" opacity=".10"/>
      <circle cx="380" cy="540" r="64" fill="#6b9bc0" opacity=".10"/>
    </svg></div>
    <div class="layer-mid"><svg id="mid-hero-svg" viewBox="0 0 1280 720" width="100%" height="100%" preserveAspectRatio="xMidYMid meet"></svg></div>
    <div class="layer-fg"><svg id="fg-hero_closeup" viewBox="0 0 1400 800" preserveAspectRatio="xMidYMid slice"></svg></div>
  </div>

  <!-- 5. 动态数据大屏 -->
  <div class="scene-panel" id="sc-metric_chart">
    <div class="layer-bg"><svg viewBox="0 0 1500 900" preserveAspectRatio="xMidYMid slice">
      <defs><radialGradient id="pzBg" cx="50%" cy="45%" r="55%"><stop offset="0%" stop-color="__BG2__"/><stop offset="60%" stop-color="__BG1__"/><stop offset="100%" stop-color="__BG0__"/></radialGradient></defs>
      <rect width="1500" height="900" fill="url(#pzBg)"/>
      <g stroke="__ACCENT__" stroke-width="1" opacity=".13">
        <line x1="0" y1="220" x2="1500" y2="220"/><line x1="0" y1="380" x2="1500" y2="380"/><line x1="0" y1="540" x2="1500" y2="540"/>
        <line x1="300" y1="0" x2="300" y2="900"/><line x1="600" y1="0" x2="600" y2="900"/><line x1="900" y1="0" x2="900" y2="900"/><line x1="1200" y1="0" x2="1200" y2="900"/>
      </g></svg></div>
    <div class="layer-mid"><div id="profitCard">
      <div class="p-head"><div class="p-title" id="pzTitle">实时数据大屏</div><div class="p-badge" id="pzBadge">告警</div></div>
      <div class="p-metrics"><div class="p-tags" id="pzTags"></div><div><div class="p-val" id="pzVal">0</div><div class="p-sub" id="pzSub"></div></div></div>
      <svg viewBox="0 0 764 236" width="100%" style="margin-top:16px;display:block;">
        <line x1="0" y1="34" x2="764" y2="34" stroke="rgba(255,255,255,.16)" stroke-dasharray="4 6"/>
        <line x1="0" y1="118" x2="764" y2="118" stroke="rgba(255,255,255,.16)" stroke-dasharray="4 6"/>
        <line x1="0" y1="202" x2="764" y2="202" stroke="__ACCENT2__" stroke-width="1.8" opacity=".78"/>
        <text id="pzAxisLabel" x="6" y="224" fill="__MUTED__" font-size="14" letter-spacing="2">基准线</text>
        <path id="pzCurveUp" d="M 14 196 L 145 178 L 280 144 L 415 96 L 555 52 L 742 22" fill="none" stroke="__ACCENT2__" stroke-width="6" stroke-linecap="round" stroke-linejoin="round"/>
        <circle id="pzDotUp" cx="742" cy="22" r="9" fill="__ACCENT2__" stroke="#fff" stroke-width="3" opacity="0"/>
        <path id="pzCurveDrop" d="M 14 68 L 160 58 L 310 52 L 435 60 L 535 200 L 742 202" fill="none" stroke="__ACCENT__" stroke-width="6" stroke-linecap="round" stroke-linejoin="round" style="display:none"/>
        <circle id="pzDotDrop" cx="742" cy="202" r="9" fill="#ff4c3d" stroke="#fff" stroke-width="3" opacity="0"/>
      </svg>
    </div></div>
    <div class="layer-fg"><svg id="fg-metric_chart" viewBox="0 0 1400 800" preserveAspectRatio="xMidYMid slice"></svg></div>
  </div>

  <!-- 6. 多方红线汇聚 -->
  <div class="scene-panel" id="sc-redlines_converge">
    <div class="layer-bg"><svg viewBox="0 0 1500 900" preserveAspectRatio="xMidYMid slice">
      <defs><radialGradient id="rlBg" cx="50%" cy="46%" r="56%"><stop offset="0%" stop-color="#3c110d"/><stop offset="56%" stop-color="#170907"/><stop offset="100%" stop-color="__BG0__"/></radialGradient></defs>
      <rect width="1500" height="900" fill="url(#rlBg)"/>
      <circle cx="750" cy="430" r="300" fill="none" stroke="#c83529" stroke-width="1.5" stroke-dasharray="6 10" opacity=".28"/>
    </svg></div>
    <div class="layer-mid"><svg id="mid-redlines-svg" viewBox="0 0 1280 720" width="100%" height="100%" preserveAspectRatio="xMidYMid meet"></svg></div>
    <div class="layer-fg"><svg id="fg-redlines_converge" viewBox="0 0 1400 800" preserveAspectRatio="xMidYMid slice"></svg></div>
  </div>

  <!-- 7. 红头通知盖章 -->
  <div class="scene-panel" id="sc-stamp_notice">
    <div class="layer-bg"><svg viewBox="0 0 1500 900" preserveAspectRatio="xMidYMid slice">
      <defs><radialGradient id="stBg" cx="50%" cy="44%" r="58%"><stop offset="0%" stop-color="__BG2__"/><stop offset="58%" stop-color="__BG1__"/><stop offset="100%" stop-color="__BG0__"/></radialGradient></defs>
      <rect width="1500" height="900" fill="url(#stBg)"/>
    </svg></div>
    <div class="layer-mid"><div id="noticeWrap">
      <div id="noticePaper">
        <div class="n-kicker" id="noticeKicker"></div>
        <div class="n-title" id="noticeTitle"></div>
        <div class="n-body" id="noticeBody"></div>
        <div class="n-foot" id="noticeFoot"></div>
        <svg id="noticeTear" viewBox="0 0 720 444" width="100%" height="100%"><path d="M38 40 L175 130 L148 168 L348 250 L326 286 L568 375 L682 418" fill="none" stroke="#8e1b13" stroke-width="5" opacity=".78"/></svg>
      </div>
      <div id="stampMark"></div><div id="stampMark2"></div>
    </div></div>
    <div class="layer-fg"><svg id="fg-stamp_notice" viewBox="0 0 1400 800" preserveAspectRatio="xMidYMid slice"></svg></div>
  </div>

  <!-- 8. 利润/对比拆解表 -->
  <div class="scene-panel" id="sc-ledger_breakdown">
    <div class="layer-bg"><svg viewBox="0 0 1500 900" preserveAspectRatio="xMidYMid slice">
      <defs><radialGradient id="ldBg" cx="50%" cy="42%" r="58%"><stop offset="0%" stop-color="__BG2__"/><stop offset="56%" stop-color="__BG1__"/><stop offset="100%" stop-color="__BG0__"/></radialGradient></defs>
      <rect width="1500" height="900" fill="url(#ldBg)"/>
      <ellipse cx="750" cy="400" rx="520" ry="300" fill="__ACCENT__" opacity=".10"/>
    </svg></div>
    <div class="layer-mid"><div id="ledgerPanel">
      <div class="l-head"><div class="l-title" id="ldTitle"></div><div class="l-tag" id="ldTag"></div></div>
      <table><thead><tr><th>核算项目</th><th>经营现状</th><th>变动</th><th>影响</th></tr></thead><tbody id="ldBody"></tbody></table>
      <div id="ledgerBottomBox"><div id="ledgerFocusRing"></div>
        <div><div class="lb-sub" id="ldVSub"></div><div class="lb-txt" id="ldVTxt"></div></div>
        <div style="display:flex;align-items:center;gap:14px;"><div id="ledgerLossNum"></div><div id="ledgerLossTag"></div></div>
      </div>
    </div></div>
    <div class="layer-fg"><svg id="fg-ledger_breakdown" viewBox="0 0 1400 800" preserveAspectRatio="xMidYMid slice"></svg></div>
  </div>

  <!-- 9. 三段真相链路 -->
  <div class="scene-panel" id="sc-flow_compare">
    <div class="layer-bg"><svg viewBox="0 0 1500 900" preserveAspectRatio="xMidYMid slice">
      <defs><radialGradient id="fcBg" cx="50%" cy="44%" r="55%"><stop offset="0%" stop-color="__BG2__"/><stop offset="56%" stop-color="__BG1__"/><stop offset="100%" stop-color="__BG0__"/></radialGradient></defs>
      <rect width="1500" height="900" fill="url(#fcBg)"/>
      <circle cx="750" cy="430" r="320" fill="none" stroke="__ACCENT__" stroke-width="1" opacity=".18"/>
    </svg></div>
    <div class="layer-mid"><div id="costCard"><div class="c-eye" id="fcEye"></div><div id="costFlow"></div><div id="costVerdict"></div></div></div>
    <div class="layer-fg"><svg id="fg-flow_compare" viewBox="0 0 1400 800" preserveAspectRatio="xMidYMid slice"></svg></div>
  </div>

  <!-- 10. 多票连勾表决 -->
  <div class="scene-panel" id="sc-vote_checks">
    <div class="layer-bg"><svg viewBox="0 0 1500 900" preserveAspectRatio="xMidYMid slice">
      <defs><radialGradient id="vtBg" cx="50%" cy="46%" r="56%"><stop offset="0%" stop-color="#3c110d"/><stop offset="56%" stop-color="#160908"/><stop offset="100%" stop-color="__BG0__"/></radialGradient></defs>
      <rect width="1500" height="900" fill="url(#vtBg)"/>
    </svg></div>
    <div class="layer-mid"><div id="voteWrap"><div id="voteTitle"></div><div id="voteRow"></div><div id="voteTally"></div></div></div>
    <div class="layer-fg"><svg id="fg-vote_checks" viewBox="0 0 1400 800" preserveAspectRatio="xMidYMid slice"></svg></div>
  </div>

  <!-- 11. 手机群聊弹窗 -->
  <div class="scene-panel" id="sc-phone_alert">
    <div class="layer-bg"><svg viewBox="0 0 1500 900" preserveAspectRatio="xMidYMid slice">
      <defs><radialGradient id="phBg" cx="50%" cy="44%" r="58%"><stop offset="0%" stop-color="__BG2__"/><stop offset="56%" stop-color="__BG1__"/><stop offset="100%" stop-color="__BG0__"/></radialGradient></defs>
      <rect width="1500" height="900" fill="url(#phBg)"/>
      <circle cx="320" cy="300" r="95" fill="__ACCENT2__" opacity=".12"/>
      <circle cx="1180" cy="480" r="110" fill="__ACCENT__" opacity=".11"/>
    </svg></div>
    <div class="layer-mid"><div id="phoneDevice">
      <div class="ph-notch"></div><div class="ph-head" id="phoneTitle"></div>
      <div class="ph-bubble"><div class="ph-sender" id="phS1"></div><div class="ph-text" id="phM1"></div></div>
      <div class="ph-bubble" id="phoneBubble2"><div class="ph-sender" id="phS2"></div><div class="ph-text" id="phM2"></div></div>
      <div id="phoneSysAlert"></div>
    </div></div>
    <div class="layer-fg"><svg id="fg-phone_alert" viewBox="0 0 1400 800" preserveAspectRatio="xMidYMid slice"></svg></div>
  </div>

  <!-- 12. 雪夜独行 -->
  <div class="scene-panel" id="sc-snow_walk">
    <div class="layer-bg" style="filter:blur(1.4px);"><svg viewBox="0 0 1560 940" preserveAspectRatio="xMidYMid slice">
      <defs>
        <linearGradient id="nightSky" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stop-color="#050811"/><stop offset="55%" stop-color="#0e1626"/><stop offset="100%" stop-color="#1a2436"/></linearGradient>
        <linearGradient id="snowField" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stop-color="#1e2a3d"/><stop offset="48%" stop-color="#141c2b"/><stop offset="100%" stop-color="#090d16"/></linearGradient>
        <radialGradient id="moonHalo" cx="76%" cy="22%" r="24%"><stop offset="0%" stop-color="#d4e4f7" stop-opacity=".28"/><stop offset="100%" stop-color="#000" stop-opacity="0"/></radialGradient>
        <radialGradient id="farHouseGlow" cx="22%" cy="54%" r="14%"><stop offset="0%" stop-color="#ee4b36" stop-opacity=".72"/><stop offset="100%" stop-color="#000" stop-opacity="0"/></radialGradient>
      </defs>
      <rect width="1560" height="540" fill="url(#nightSky)"/>
      <rect width="1560" height="540" fill="url(#moonHalo)"/>
      <circle cx="1185" cy="205" r="24" fill="#dfecfa" opacity=".82"/><circle cx="1194" cy="199" r="22" fill="#09101d"/>
      <g fill="#d9e7fa" opacity=".58"><circle cx="280" cy="170" r="1.6"/><circle cx="430" cy="130" r="1.2"/><circle cx="640" cy="155" r="1.8"/><circle cx="880" cy="120" r="1.4"/><circle cx="1010" cy="165" r="1.2"/><circle cx="1320" cy="145" r="1.6"/></g>
      <path d="M0 535 L220 468 L460 512 L740 455 L1060 506 L1320 462 L1560 510 L1560 560 L0 560 Z" fill="#0b111d"/>
      <g><ellipse cx="345" cy="512" rx="124" ry="54" fill="url(#farHouseGlow)"/><polygon points="295,522 295,484 345,464 395,484 395,522" fill="#140c0c" stroke="#7d3028" stroke-width="1.2"/><rect x="322" y="494" width="16" height="14" fill="#ff5a43" opacity=".88"/><rect x="352" y="494" width="16" height="14" fill="#ff5a43" opacity=".80"/></g>
      <rect x="0" y="520" width="1560" height="420" fill="url(#snowField)"/>
      <polygon points="730,520 830,520 1160,940 400,940" fill="#233147" opacity=".42"/>
      <g id="snowBgFlakes"></g>
    </svg></div>
    <div class="layer-mid"><svg id="mid-snow-svg" viewBox="0 0 1280 720" width="100%" height="100%" preserveAspectRatio="xMidYMid meet">
      <defs><radialGradient id="tagSoftGlow" cx="50%" cy="50%" r="50%"><stop offset="0%" stop-color="#ffd980" stop-opacity=".58"/><stop offset="50%" stop-color="#f2b84b" stop-opacity=".18"/><stop offset="100%" stop-color="#f2b84b" stop-opacity="0"/></radialGradient></defs>
      <g id="snowCheerSign" transform="translate(232,294)">
        <rect x="-106" y="-34" width="212" height="60" rx="10" fill="rgba(76,16,12,.85)" stroke="#ff5c4a" stroke-width="1.8"/>
        <text id="snSignEye" x="0" y="-8" text-anchor="middle" fill="#ff9e8e" font-size="13" letter-spacing="2">远方喧嚣</text>
        <text id="snSignTxt" x="0" y="17" text-anchor="middle" fill="#ff5b4a" font-size="22" font-weight="900" letter-spacing="2">表象热闹</text>
        <line x1="0" y1="26" x2="0" y2="86" stroke="#ff5c4a" stroke-width="1.2" stroke-dasharray="3 4" opacity=".65"/>
      </g>
    </svg></div>
    <div class="layer-fg" style="filter:blur(1.2px);"><svg id="fg-snow_walk" viewBox="0 0 1400 800" preserveAspectRatio="xMidYMid slice"></svg></div>
  </div>

  <!-- 13. 投递/清单滚动流 -->
  <div class="scene-panel" id="sc-resume_scroll">
    <div class="layer-bg"><svg viewBox="0 0 1560 940" preserveAspectRatio="xMidYMid slice">
      <defs><radialGradient id="rsBg" cx="50%" cy="46%" r="62%"><stop offset="0%" stop-color="__BG2__"/><stop offset="60%" stop-color="__BG1__"/><stop offset="100%" stop-color="__BG0__"/></radialGradient></defs>
      <rect width="1560" height="940" fill="url(#rsBg)"/>
      <g opacity=".16" stroke="__ACCENT__" fill="none" stroke-width="1.2">
        <circle cx="780" cy="470" r="270"/><circle cx="780" cy="470" r="390"/>
        <path d="M0 170 H1560 M0 770 H1560"/>
      </g>
    </svg></div>
    <div class="layer-mid"><div class="rs-wrap" id="rsWrap">
      <div class="rs-head"><span class="rs-title" id="rsTitle"></span><span class="rs-count" id="rsCount"></span></div>
      <div class="rs-list" id="rsList"></div>
      <div class="rs-foot" id="rsFoot"></div>
    </div></div>
    <div class="layer-fg"><svg id="fg-resume_scroll" viewBox="0 0 1400 800" preserveAspectRatio="xMidYMid slice"></svg></div>
  </div>

  <!-- 14. 正反观点分屏 -->
  <div class="scene-panel" id="sc-topic_split">
    <div class="layer-bg"><svg viewBox="0 0 1560 940" preserveAspectRatio="xMidYMid slice">
      <defs><radialGradient id="tsBg" cx="50%" cy="46%" r="62%"><stop offset="0%" stop-color="__BG2__"/><stop offset="62%" stop-color="__BG1__"/><stop offset="100%" stop-color="__BG0__"/></radialGradient></defs>
      <rect width="1560" height="940" fill="url(#tsBg)"/>
      <path d="M780 60 L780 880" stroke="__ACCENT__" stroke-width="1" opacity=".16" stroke-dasharray="5 9"/>
    </svg></div>
    <div class="layer-mid"><div class="ts-wrap">
      <div class="ts-cols">
        <div class="ts-col ts-left" id="tsLeftCol"><div class="ts-lbl" id="tsLeftLbl"></div><div class="ts-main" id="tsLeft"></div></div>
        <div class="ts-div" id="tsDiv">VS</div>
        <div class="ts-col ts-right" id="tsRightCol"><div class="ts-lbl" id="tsRightLbl"></div><div class="ts-main" id="tsRight"></div></div>
      </div>
      <div class="ts-verdict" id="tsVerdict"></div>
    </div></div>
    <div class="layer-fg"><svg id="fg-topic_split" viewBox="0 0 1400 800" preserveAspectRatio="xMidYMid slice"></svg></div>
  </div>

  <!-- 15. 黑底鎏金落版 -->
  <div class="scene-panel" id="sc-finale_card">
    <div class="layer-bg"><svg viewBox="0 0 1500 900" preserveAspectRatio="xMidYMid slice">
      <defs><radialGradient id="finBg" cx="50%" cy="48%" r="58%"><stop offset="0%" stop-color="__BG2__"/><stop offset="56%" stop-color="__BG1__"/><stop offset="100%" stop-color="__BG0__"/></radialGradient></defs>
      <rect width="1500" height="900" fill="url(#finBg)"/>
      <circle cx="750" cy="450" r="340" fill="none" stroke="__ACCENT__" stroke-width="1.2" opacity=".18"/>
    </svg></div>
    <div class="layer-mid">
      <div class="fin-beat" id="finBeat1"><div class="fin-eye" id="fb1Eye"></div><div class="fin-quote" id="fb1Quote"></div><div class="fin-rule" id="fb1Rule"></div><div class="fin-pill" id="fb1Pill"></div></div>
      <div class="fin-beat" id="finBeat3"><div class="fin-eye" id="fb3Eye"></div><div id="finOutroTitle"></div><div class="fin-rule" id="fb3Rule"></div><div id="finOutroFormula"></div><div id="finSealBadge"></div><div id="finOutroSub"></div></div>
    </div>
    <div class="layer-fg"><svg id="fg-finale_card" viewBox="0 0 1400 800" preserveAspectRatio="xMidYMid slice"></svg></div>
  </div>

  <!-- 14. 自定义素材底图 -->
  <div class="scene-panel" id="sc-media_showcase">
    <div class="layer-bg" style="background:__BG0__;"></div>
    <div class="layer-mid"><img id="mediaImg" src="" alt=""><div id="mediaTitleBadge"></div></div>
    <div class="layer-fg"><svg id="fg-media_showcase" viewBox="0 0 1400 800" preserveAspectRatio="xMidYMid slice"></svg></div>
  </div>

  <!-- 15. 具象故事插画（老板画饼/空工位离职/涨价陷阱/深夜加班/直播带货） -->
  <div class="scene-panel" id="sc-story_illust">
    <div class="layer-bg" style="background:radial-gradient(ellipse 80% 70% at 50% 42%, __BG2__, __BG0__ 82%);"></div>
    <div class="layer-mid" style="display:flex;align-items:center;justify-content:center;">
      <svg id="storySvg" viewBox="0 0 1200 760" style="width:94%;height:84%;overflow:visible;"></svg>
    </div>
    <div class="layer-fg"><svg id="fg-story_illust" viewBox="0 0 1400 800" preserveAspectRatio="xMidYMid slice"></svg></div>
  </div>

  <!-- 16. 成熟 2D 矢量动画（Lottie / AE 导出素材 60fps 逐帧渲染） -->
  <div class="scene-panel" id="sc-lottie_stage">
    <div class="layer-bg" style="background:radial-gradient(ellipse 80% 70% at 50% 42%, __BG2__, __BG0__ 82%);"></div>
    <div class="layer-mid" style="display:flex;flex-direction:column;align-items:center;justify-content:center;gap:12px;">
      <div id="lottieHost" style="width:74%;height:68%;display:flex;align-items:center;justify-content:center;"></div>
      <div id="lottieTitle" style="font-size:32px;font-weight:900;color:__ACCENT__;text-shadow:0 3px 12px rgba(0,0,0,.6);"></div>
    </div>
    <div class="layer-fg"><svg id="fg-lottie_stage" viewBox="0 0 1400 800" preserveAspectRatio="xMidYMid slice"></svg></div>
  </div>

  <!-- 17. 黑红手绘精装板（毛概/商业洞察爆款同款：逐笔画出 + 红笔圈重点） -->
  <div class="scene-panel" id="sc-essay_board">
    <div class="layer-bg" style="background:radial-gradient(ellipse 85% 75% at 50% 45%, #faf6ed, #ebe2cf 85%);"></div>
    <div class="layer-mid" style="display:flex;align-items:center;justify-content:center;">
      <svg id="essaySvg" viewBox="0 0 1200 720" style="width:94%;height:86%;overflow:visible;"></svg>
    </div>
    <div class="layer-fg"><svg id="fg-essay_board" viewBox="0 0 1400 800" preserveAspectRatio="xMidYMid slice"></svg></div>
  </div>

  <div id="fxLayer"></div>
  <div id="flash"></div>
  <div id="transWipe"></div>
  <div id="vignette"></div>
  <div id="grain"></div>
  <div id="kicker">__KICKER__</div>
  <div id="caption"></div>
</div>
<script src="__LOTTIE_JS__"></script>
<script>
const DATA = __DATA_JSON__;
const CUTS = DATA.cuts || [];
const LINES = DATA.lines || [];
const EB = DATA.eventBeats || {};
const PEAKS = DATA.peaks || [];
const SKIN = DATA.skin || {};
const SVGNS = "http://www.w3.org/2000/svg";
function el(tag, attrs, parent) {
  const n = document.createElementNS(SVGNS, tag);
  for (const k in attrs) n.setAttribute(k, attrs[k]);
  if (parent) parent.appendChild(n);
  return n;
}
function clamp(v, a, b) { return Math.max(a, Math.min(b, v)); }
function lerp(a, b, p) { return a + (b - a) * p; }
function prog(t, a, b) { return clamp((t - a) / Math.max(0.001, b - a), 0, 1); }
function easeOut(p) { return 1 - Math.pow(1 - p, 3); }
function easeInOut(p) { return p < 0.5 ? 2*p*p : 1 - Math.pow(-2*p+2, 2)/2; }
function outBack(p) { const c = 1.70158; return 1 + (c + 1) * Math.pow(p - 1, 3) + c * Math.pow(p - 1, 2); }
function esc(s) { return String(s || '').replace(/[&<>"']/g, m => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[m])); }

const flashEl = document.getElementById('flash');
const wipeEl = document.getElementById('transWipe');
const fxEl = document.getElementById('fxLayer');
const capEl = document.getElementById('caption');
const kickerEl = document.getElementById('kicker');

const sceneIds = ['tarot_fan','council_table','crowd_pressure','hero_closeup','metric_chart','redlines_converge','stamp_notice','ledger_breakdown','flow_compare','vote_checks','phone_alert','snow_walk','resume_scroll','topic_split','finale_card','media_showcase','story_illust','lottie_stage','essay_board'];
const panels = {};
for (const id of sceneIds) {
  const p = document.getElementById('sc-' + id);
  panels[id] = { root: p, bg: p.querySelector('.layer-bg'), mid: p.querySelector('.layer-mid'), fg: p.querySelector('.layer-fg') };
}

// 确定性前景粒子
const fgParticles = {};
function buildParticles(svgId, count, color, mode) {
  const svg = document.getElementById(svgId);
  if (!svg) return [];
  const arr = [];
  for (let i = 0; i < count; i++) {
    const x = (i * 197 + 53) % 1360 + 20;
    const y = (i * 131 + 29) % 760 + 20;
    const r = mode === 'snow' ? (2.2 + (i % 5) * 1.15) : (1.1 + (i % 4) * 0.7);
    const c = el('circle', { cx: x, cy: y, r: r, fill: color, opacity: 0.25 }, svg);
    arr.push({ c, x, y, r, sp: 0.5 + (i % 7) * 0.25, ph: i * 0.83, mode });
  }
  return arr;
}
for (const id of sceneIds) {
  fgParticles[id] = buildParticles('fg-' + id, id === 'snow_walk' ? 76 : 32,
    id === 'snow_walk' ? '#eef5ff' : (SKIN.particle || '#f3c972'),
    id === 'snow_walk' ? 'snow' : ((id === 'stamp_notice' || id === 'ledger_breakdown' || id === 'phone_alert') ? 'drift' : 'rise'));
}
const bgSnowFlakes = [];
const snowBgG = document.getElementById('snowBgFlakes');
for (let i = 0; i < 60; i++) {
  const x = (i * 211 + 37) % 1540, y = (i * 113 + 19) % 900;
  bgSnowFlakes.push({ c: el('circle', { cx: x, cy: y, r: 1.0 + (i % 3) * 0.5, fill: '#cfe0f7', opacity: 0.45 }, snowBgG), x, y, sp: 0.35 + (i % 5) * 0.14 });
}
function updateParticles(sceneId, shot, t) {
  const list = fgParticles[sceneId] || [];
  const snowOv = (sceneId === 'hero_closeup' && shot.variant === 'cold_night');
  for (const d of list) {
    const m = snowOv ? 'snow' : d.mode;
    if (snowOv) d.c.setAttribute('fill', '#e6f1ff');
    else if (sceneId === 'hero_closeup') d.c.setAttribute('fill', SKIN.particle || '#f3c972');
    if (m === 'snow') {
      d.c.setAttribute('cx', ((d.x - t * (28 * d.sp) + Math.sin(t * 1.4 + d.ph) * 26 + 28000) % 1400).toFixed(1));
      d.c.setAttribute('cy', ((d.y + t * (62 * d.sp)) % 800).toFixed(1));
      d.c.setAttribute('opacity', (0.28 + 0.30 * (0.5 + 0.5 * Math.sin(t * 2 + d.ph))).toFixed(3));
    } else if (m === 'rise') {
      d.c.setAttribute('cx', ((d.x + Math.sin(t * 0.7 * d.sp + d.ph) * 20 + 1400) % 1400).toFixed(1));
      d.c.setAttribute('cy', (800 - ((d.y + t * 24 * d.sp) % 800)).toFixed(1));
      d.c.setAttribute('opacity', (0.14 + 0.20 * (0.5 + 0.5 * Math.sin(t * 1.8 + d.ph))).toFixed(3));
    } else {
      d.c.setAttribute('cx', ((d.x + Math.sin(t * 0.5 * d.sp + d.ph) * 24 + 1400) % 1400).toFixed(1));
      d.c.setAttribute('cy', ((d.y + Math.cos(t * 0.4 * d.sp + d.ph) * 18 + 800) % 800).toFixed(1));
      d.c.setAttribute('opacity', (0.12 + 0.16 * (0.5 + 0.5 * Math.sin(t * 1.5 + d.ph))).toFixed(3));
    }
  }
}

// ===== 1. 塔罗牌 DOM =====
const tarotFanLayer = document.getElementById('tarotFanLayer');
const tarotHeroWrap = document.getElementById('tarotHeroWrap');
const tarotHeroCard = document.getElementById('tarotHeroCard');
const tarotRomans = ['I','II','III','IV','V'];
const tarotCards = [];
for (let i = 0; i < 5; i++) {
  const c = document.createElement('div');
  c.className = 'tarot-card';
  c.innerHTML = `<div class="num">${tarotRomans[i]}</div><div class="glyph">✦</div><div class="orn"></div><div class="ttl"></div><div class="corner">ARCANA</div>`;
  tarotFanLayer.appendChild(c);
  tarotCards.push(c);
}

// ===== 2. 群像长桌 SVG =====
const midTableSvg = document.getElementById('mid-table-svg');
const rimC = SKIN.rim || '#f3cb74';
const wsPeopleSpec = [
  { x: 245, y: 386, s: 0.90, scarf: '#9a3b2f', hat: 0, glass: 0 },
  { x: 372, y: 404, s: 0.94, scarf: '#3b6d6e', hat: 1, glass: 0 },
  { x: 504, y: 416, s: 0.97, scarf: '#785796', hat: 0, glass: 1 },
  { x: 640, y: 422, s: 0.99, scarf: '#b47a2a', hat: 1, glass: 0 },
  { x: 776, y: 416, s: 0.97, scarf: '#487a42', hat: 0, glass: 0 },
  { x: 908, y: 404, s: 0.94, scarf: '#a8475d', hat: 1, glass: 1 },
  { x: 1035, y: 386, s: 0.90, scarf: '#51739a', hat: 0, glass: 0 },
];
function drawSilhouette(parent, p, rim) {
  const g = el('g', {}, parent);
  el('path', { d: 'M-52 0 C-52 -66 -35 -92 0 -92 C35 -92 52 -66 52 0 Z', fill: '#0b0806', stroke: rim, 'stroke-width': 1.9 }, g);
  el('circle', { cx: 0, cy: -124, r: 30, fill: '#0b0806', stroke: rim, 'stroke-width': 1.9 }, g);
  el('path', { d: 'M-27 -98 Q0 -86 27 -98 L24 -79 Q0 -71 -24 -79 Z', fill: p.scarf, stroke: rim, 'stroke-width': 1.1 }, g);
  el('path', { d: 'M12 -82 L24 -46 L10 -46 L3 -80 Z', fill: p.scarf, stroke: rim, 'stroke-width': 0.9 }, g);
  if (p.hat) el('path', { d: 'M-33 -144 Q0 -170 33 -144 Z', fill: '#0b0806', stroke: rim, 'stroke-width': 1.5 }, g);
  if (p.glass) {
    el('circle', { cx: -11, cy: -127, r: 7.8, fill: 'none', stroke: rim, 'stroke-width': 1.7 }, g);
    el('circle', { cx: 11, cy: -127, r: 7.8, fill: 'none', stroke: rim, 'stroke-width': 1.7 }, g);
    el('line', { x1: -3, y1: -127, x2: 3, y2: -127, stroke: rim, 'stroke-width': 1.7 }, g);
  } else {
    el('circle', { cx: -10, cy: -127, r: 2.3, fill: rim }, g);
    el('circle', { cx: 10, cy: -127, r: 2.3, fill: rim }, g);
  }
  el('path', { d: 'M-18 -139 L-4 -137 M4 -137 L18 -139', stroke: rim, 'stroke-width': 1.9, fill: 'none' }, g);
  const mouth = el('path', { d: 'M-7 -112 Q0 -109 7 -112', stroke: rim, 'stroke-width': 1.8, fill: 'none' }, g);
  g.setAttribute('transform', `translate(${p.x},${p.y}) scale(${p.s})`);
  return { g, mouth, p };
}
const wsActors = wsPeopleSpec.map(p => drawSilhouette(midTableSvg, p, rimC));
el('polygon', { points: '205,428 1075,428 1210,568 70,568', fill: '#3d2715', stroke: rimC, 'stroke-width': 2.2 }, midTableSvg);
el('polygon', { points: '70,568 1210,568 1210,720 70,720', fill: '#140d08' }, midTableSvg);
const wsOrdersG = el('g', {}, midTableSvg);
el('rect', { x: 760, y: 452, width: 204, height: 78, rx: 6, fill: '#ebd9b6', stroke: rimC, 'stroke-width': 2, transform: 'rotate(2 862 491)' }, wsOrdersG);
const wsCenterLabel = el('text', { x: 862, y: 500, 'text-anchor': 'middle', fill: '#a92318', 'font-size': 22, 'font-weight': 900, transform: 'rotate(2 862 491)' }, wsOrdersG);
for (let i = 0; i < 4; i++) el('circle', { cx: 342 + i * 26, cy: 494 + (i % 2) * 8, r: 12, fill: '#dca640', stroke: '#f7db8e', 'stroke-width': 2 }, wsOrdersG);
const wsSwampG = el('g', { opacity: 0 }, midTableSvg);
const wsSwampPos = [[220,458,-9],[356,480,7],[476,454,-6],[798,456,6],[926,480,-8],[1046,458,8]];
const wsSwampTexts = wsSwampPos.map(([x,y,rot]) => {
  const g = el('g', { transform: `translate(${x},${y}) rotate(${rot})` }, wsSwampG);
  el('rect', { x: -48, y: -16, width: 96, height: 32, rx: 5, fill: '#5c1713', stroke: '#e84c3d', 'stroke-width': 1.5 }, g);
  return el('text', { x: 0, y: 6, 'text-anchor': 'middle', fill: '#ff8a7c', 'font-size': 15, 'font-weight': 900 }, g);
});
const wsEmptyChair = el('g', { opacity: 0 }, midTableSvg);
el('path', { d: 'M576 590 L588 470 Q640 456 692 470 L704 590 Z', fill: '#120b07', stroke: rimC, 'stroke-width': 2.2 }, wsEmptyChair);
const wsHero = drawSilhouette(midTableSvg, { x: 640, y: 586, s: 1.15, scarf: SKIN.accent || '#ebb85c', hat: 0, glass: 1 }, rimC);

// ===== 3. 群情压迫 MS SVG =====
const midCrowdSvg = document.getElementById('mid-crowd-svg');
const msSpecs = [
  { x: 112, y: 604, s: 1.42, scarf: '#9a3b2f', hat: 0, glass: 0, dir: 1 },
  { x: 288, y: 580, s: 1.50, scarf: '#3b6d6e', hat: 1, glass: 0, dir: 1 },
  { x: 462, y: 562, s: 1.56, scarf: '#785796', hat: 0, glass: 1, dir: 1 },
  { x: 640, y: 552, s: 1.64, scarf: '#b47a2a', hat: 1, glass: 0, dir: 0 },
  { x: 818, y: 562, s: 1.56, scarf: '#487a42', hat: 0, glass: 0, dir: -1 },
  { x: 992, y: 580, s: 1.50, scarf: '#a8475d', hat: 1, glass: 1, dir: -1 },
  { x: 1168, y: 604, s: 1.42, scarf: '#51739a', hat: 0, glass: 0, dir: -1 },
];
const msActors = msSpecs.map((p, idx) => {
  const g = el('g', {}, midCrowdSvg);
  el('path', { d: 'M-64 40 C-64 -76 -42 -114 0 -114 C42 -114 64 -76 64 40 Z', fill: '#090605', stroke: rimC, 'stroke-width': 2.2 }, g);
  el('circle', { cx: 0, cy: -152, r: 36, fill: '#090605', stroke: rimC, 'stroke-width': 2.2 }, g);
  el('path', { d: 'M-34 -120 Q0 -106 34 -120 L30 -96 Q0 -86 -30 -96 Z', fill: p.scarf, stroke: rimC, 'stroke-width': 1.3 }, g);
  if (p.hat) el('path', { d: 'M-40 -176 Q0 -208 40 -176 Z', fill: '#090605', stroke: rimC, 'stroke-width': 1.8 }, g);
  if (p.glass) {
    el('circle', { cx: -13, cy: -156, r: 9.5, fill: 'rgba(255,95,78,.08)', stroke: rimC, 'stroke-width': 2 }, g);
    el('circle', { cx: 13, cy: -156, r: 9.5, fill: 'rgba(255,95,78,.08)', stroke: rimC, 'stroke-width': 2 }, g);
    el('line', { x1: -3.5, y1: -156, x2: 3.5, y2: -156, stroke: rimC, 'stroke-width': 2 }, g);
  }
  el('circle', { cx: -13, cy: -156, r: 3.2, fill: rimC }, g);
  el('circle', { cx: 13, cy: -156, r: 3.2, fill: rimC }, g);
  const brow = el('path', { d: 'M-24 -172 L-5 -165 M5 -165 L24 -172', stroke: rimC, 'stroke-width': 2.6, fill: 'none' }, g);
  const mouth = el('path', { d: 'M-10 -136 Q0 -131 10 -136', stroke: rimC, 'stroke-width': 2.2, fill: 'none' }, g);
  const arm = el('path', { d: p.dir > 0 ? 'M24 -76 Q38 -88 52 -92' : (p.dir < 0 ? 'M-24 -76 Q-38 -88 -52 -92' : 'M0 -74 L0 -100'), stroke: rimC, 'stroke-width': 3.6, 'stroke-linecap': 'round', fill: 'none', opacity: 0 }, g);
  g.setAttribute('transform', `translate(${p.x},${p.y}) scale(${p.s})`);
  return { g, brow, mouth, arm, p, idx };
});
const msCheerBanner = el('g', { opacity: 0, transform: 'translate(640,112)' }, midCrowdSvg);
el('rect', { x: -188, y: -32, width: 376, height: 64, rx: 12, fill: 'rgba(84,18,14,.92)', stroke: '#ff5d4d', 'stroke-width': 2.4 }, msCheerBanner);
const mcbT = el('text', { x: 0, y: 10, 'text-anchor': 'middle', fill: '#ffe2b8', 'font-size': 26, 'font-weight': 900, 'letter-spacing': 4 }, msCheerBanner);

// ===== 4. 主角孤立反打 CU SVG =====
const midHeroSvg = document.getElementById('mid-hero-svg');
const heroPortrait = el('g', { transform: 'translate(640,626)' }, midHeroSvg);
el('path', { d: 'M-215 80 C-205 -118 -135 -196 0 -196 C135 -196 205 -118 215 80 Z', fill: '#0a0807', stroke: rimC, 'stroke-width': 3.2 }, heroPortrait);
el('path', { d: 'M-74 -188 L-18 -56 L0 -92 L18 -56 L74 -188', fill: 'none', stroke: rimC, 'stroke-width': 2, opacity: '.68' }, heroPortrait);
el('path', { d: 'M-98 -204 Q0 -164 98 -204 L88 -144 Q0 -116 -88 -144 Z', fill: SKIN.accent || '#d8a246', stroke: '#fae0a0', 'stroke-width': 2 }, heroPortrait);
el('path', { d: 'M28 -150 L72 -18 L16 -12 L-4 -142 Z', fill: SKIN.accent || '#c99137', stroke: '#f7d88d', 'stroke-width': 1.8 }, heroPortrait);
el('circle', { cx: 0, cy: -292, r: 96, fill: '#0b0907', stroke: rimC, 'stroke-width': 3.2 }, heroPortrait);
el('path', { d: 'M42 -378 A96 96 0 0 1 82 -240', fill: 'none', stroke: '#fff3cf', 'stroke-width': 3.4, opacity: '.72' }, heroPortrait);
const hg = el('g', {}, heroPortrait);
el('circle', { cx: -34, cy: -298, r: 26, fill: 'rgba(246,214,132,.07)', stroke: rimC, 'stroke-width': 3 }, hg);
el('circle', { cx: 34, cy: -298, r: 26, fill: 'rgba(246,214,132,.07)', stroke: rimC, 'stroke-width': 3 }, hg);
el('line', { x1: -8, y1: -298, x2: 8, y2: -298, stroke: rimC, 'stroke-width': 3 }, hg);
const heroGlint = el('g', { opacity: 0.45 }, hg);
el('line', { x1: -48, y1: -310, x2: -24, y2: -286, stroke: '#fff3cf', 'stroke-width': 3.5, 'stroke-linecap': 'round' }, heroGlint);
el('line', { x1: 20, y1: -310, x2: 44, y2: -286, stroke: '#fff3cf', 'stroke-width': 3.5, 'stroke-linecap': 'round' }, heroGlint);
el('circle', { cx: -34, cy: -298, r: 4.5, fill: '#fae0a0' }, heroPortrait);
el('circle', { cx: 34, cy: -298, r: 4.5, fill: '#fae0a0' }, heroPortrait);
el('path', { d: 'M-62 -334 L-12 -330 M12 -330 L62 -334', stroke: rimC, 'stroke-width': 3.2, fill: 'none', 'stroke-linecap': 'round' }, heroPortrait);
el('path', { d: 'M-22 -246 Q0 -243 22 -246', stroke: rimC, 'stroke-width': 2.6, fill: 'none', 'stroke-linecap': 'round' }, heroPortrait);
const heroProp = el('g', { opacity: 0, transform: 'translate(232,-124) rotate(-5)' }, heroPortrait);
el('rect', { x: -94, y: -60, width: 188, height: 120, rx: 10, fill: '#1d140c', stroke: rimC, 'stroke-width': 2.5 }, heroProp);
const hpT1 = el('text', { x: 0, y: -2, 'text-anchor': 'middle', fill: '#ffe6a8', 'font-size': 21, 'font-weight': 900 }, heroProp);
const hpT2 = el('text', { x: 0, y: 32, 'text-anchor': 'middle', fill: '#ff6454', 'font-size': 20, 'font-weight': 900 }, heroProp);

// ===== 6. 红线汇聚 SVG =====
const midRedSvg = document.getElementById('mid-redlines-svg');
const rlOrigins = [
  { x: 115, y: 158, lx: 134, ly: 142, a: 'start' },
  { x: 356, y: 114, lx: 338, ly: 96, a: 'end' },
  { x: 640, y: 106, lx: 662, ly: 111, a: 'start' },
  { x: 924, y: 114, lx: 942, ly: 96, a: 'start' },
  { x: 1165, y: 158, lx: 1146, ly: 142, a: 'end' },
  { x: 132, y: 470, lx: 152, ly: 496, a: 'start' },
  { x: 1148, y: 470, lx: 1128, ly: 496, a: 'end' },
];
const rlItems = rlOrigins.map(o => {
  const ln = el('line', { x1: o.x, y1: o.y, x2: 640, y2: 344, stroke: '#ef3f32', 'stroke-width': 3.5, 'stroke-linecap': 'round', opacity: 0.92, filter: 'drop-shadow(0 0 8px #ff4030)' }, midRedSvg);
  const len = Math.hypot(640 - o.x, 344 - o.y);
  ln.setAttribute('stroke-dasharray', len.toFixed(1));
  ln.setAttribute('stroke-dashoffset', len.toFixed(1));
  const nd = el('g', { opacity: 0 }, midRedSvg);
  el('circle', { cx: o.x, cy: o.y, r: 8, fill: '#ff5244', stroke: '#ffd1ca', 'stroke-width': 2 }, nd);
  const tx = el('text', { x: o.lx, y: o.ly, 'text-anchor': o.a, fill: '#f9bbb2', 'font-size': 16, 'font-weight': 700 }, nd);
  return { ln, len, nd, tx };
});
const rlCenter = el('g', { transform: 'translate(640,344)' }, midRedSvg);
el('circle', { cx: 0, cy: 0, r: 108, fill: '#120b08', stroke: rimC, 'stroke-width': 3.2 }, rlCenter);
el('circle', { cx: 0, cy: 0, r: 96, fill: 'none', stroke: rimC, 'stroke-width': 1.2, opacity: '.4' }, rlCenter);
el('circle', { cx: 0, cy: -34, r: 22, fill: '#070504', stroke: rimC, 'stroke-width': 1.8 }, rlCenter);
el('path', { d: 'M-34 20 C-34 -8 -20 -16 0 -16 C20 -16 34 -8 34 20 Z', fill: '#070504', stroke: rimC, 'stroke-width': 1.8 }, rlCenter);
const rlCenterTxt = el('text', { x: 0, y: 60, 'text-anchor': 'middle', fill: '#ffe39c', 'font-size': 22, 'font-weight': 900 }, rlCenter);

// ===== 12. 雪夜独行 SVG =====
const midSnowSvg = document.getElementById('mid-snow-svg');
const footprints = [];
for (let i = 0; i < 16; i++) footprints.push(el('ellipse', { cx: 640, cy: 560, rx: 7, ry: 3, fill: '#0c1320', opacity: 0 }, midSnowSvg));
const snowWalker = el('g', {}, midSnowSvg);
const walkerGlow = el('ellipse', { cx: 34, cy: 14, rx: 112, ry: 36, fill: 'url(#tagSoftGlow)', opacity: 0.72 }, snowWalker);
el('path', { d: 'M-18 -24 L-22 8 L-8 8 L-5 -24 Z M5 -24 L8 8 L22 8 L18 -24 Z', fill: '#070a12' }, snowWalker);
el('path', { d: 'M-34 -18 L-26 -112 C-26 -128 -14 -136 0 -136 C14 -136 26 -128 26 -112 L38 -18 Q0 -10 -34 -18 Z', fill: '#070a11', stroke: '#9ab7d9', 'stroke-width': 1.8 }, snowWalker);
const snowScarf = el('path', { d: 'M-16 -128 Q0 -122 18 -128 L46 -98 L32 -92 L10 -116 Q-4 -116 -16 -120 Z', fill: SKIN.accent || '#e8b554', stroke: '#ffe29c', 'stroke-width': 1 }, snowWalker);
el('circle', { cx: 0, cy: -158, r: 20, fill: '#070a11', stroke: '#a7c4e4', 'stroke-width': 1.8 }, snowWalker);
const snowLantern = el('g', { transform: 'translate(34,-52)' }, snowWalker);
el('circle', { cx: 0, cy: 18, r: 68, fill: 'url(#tagSoftGlow)', opacity: 0.88 }, snowLantern);
el('line', { x1: -8, y1: -18, x2: 0, y2: -2, stroke: '#f6d27a', 'stroke-width': 1.8 }, snowLantern);
el('rect', { x: -20, y: -2, width: 40, height: 46, rx: 4, fill: '#2a1c0d', stroke: '#ffe194', 'stroke-width': 2 }, snowLantern);
const slt = el('text', { x: 0, y: 26, 'text-anchor': 'middle', fill: '#ffebb0', 'font-size': 13, 'font-weight': 900 }, snowLantern);
const midSnowFlakes = [];
const msG = el('g', {}, midSnowSvg);
for (let i = 0; i < 55; i++) {
  const x = (i * 179 + 41) % 1280, y = (i * 107 + 23) % 720;
  midSnowFlakes.push({ c: el('circle', { cx: x, cy: y, r: 1.6 + (i % 3) * 0.7, fill: '#e6f0ff', opacity: 0.6 }, msG), x, y, sp: 0.55 + (i % 6) * 0.18, ph: i * 0.75 });
}

// ===== 2.5D 镜头视差 + 震屏 =====
function applyCamera25D(panel, shot, t, u, eb) {
  let sc = 1.0, tx = 0, ty = 0;
  if (shot.motion === 'push') { sc = lerp(0.99, 1.075, easeInOut(u)); ty = lerp(4, -5, u); }
  else if (shot.motion === 'whip_zoom') { sc = lerp(1.22, 1.02, easeOut(Math.min(1, u * 2.2))); ty = lerp(-12, 0, easeOut(u)); }
  else if (shot.motion === 'split_slam') {
    sc = lerp(1.06, 1.02, easeOut(u));
    const slam = u < 0.16 ? Math.sin(u * 90) * (1 - u / 0.16) * 8 : 0;
    tx = slam; ty = Math.cos(u * 70) * (u < 0.16 ? 4 : 0);
  }
  else if (shot.motion === 'pull') { sc = lerp(1.10, 0.97, easeInOut(u)); ty = lerp(-8, 7, u); }
  else if (shot.motion === 'pan') { sc = 1.06; tx = lerp(-18, 18, easeInOut(u)); }
  else if (shot.motion === 'whip') { sc = 1.08; tx = lerp(34, -8, easeOut(u)); }
  else if (shot.motion === 'pulse') { sc = 1.03 + 0.03 * Math.sin(t * 7); }
  else if (shot.motion === 'shake') { sc = 1.05; tx = Math.sin(t * 36) * 5; ty = Math.cos(t * 31) * 4; }
  else if (shot.motion === 'impact') {
    sc = lerp(1.00, 1.045, easeOut(u));
    const hitBeat = eb && eb.hit;
    if (hitBeat && t >= hitBeat && t < hitBeat + 0.42) {
      const k = (1 - (t - hitBeat) / 0.42) * 11;
      tx = Math.sin((t - hitBeat) * 98) * k;
      ty = Math.cos((t - hitBeat) * 84) * k;
    }
  } else { sc = lerp(1.00, 1.036, u); tx = Math.sin(u * Math.PI) * 6; }
  // 稳健构图 + 仅在关键高光瞬间（eb.hit）爆发冲击，告别全程乱晃
  const hitT = eb && eb.hit;
  if (hitT && t >= hitT && t < hitT + 0.28) {
    const k = 1 - (t - hitT) / 0.28;
    sc += k * k * 0.022;
  }
  panel.mid.style.transform = `translate(${tx.toFixed(2)}px,${ty.toFixed(2)}px) scale(${sc.toFixed(4)})`;
  panel.bg.style.transform = `translate(${(tx * 0.28).toFixed(2)}px,${(ty * 0.28).toFixed(2)}px) scale(${(1.02 + (sc - 1.0) * 0.30).toFixed(4)})`;
  panel.fg.style.transform = `translate(${(tx * 1.25).toFixed(2)}px,${(ty * 1.25).toFixed(2)}px) scale(${(1.00 + (sc - 1.0) * 1.25).toFixed(4)})`;
}

// ===== 场景渲染器 =====
let lastVoteKey = '';
const renderers = {
  tarot_fan(shot, t, u, eb) {
    const d = shot.data || {};
    const names = d.cards || ['线索一','线索二','线索三','线索四','真相'];
    if (shot.variant === 'focus') {
      tarotFanLayer.style.display = 'none';
      tarotHeroWrap.style.display = 'flex';
      document.getElementById('thRoman').textContent = d.roman || 'ARCANA · V';
      document.getElementById('thTitle').textContent = d.heroTitle || names[4] || '真相';
      document.getElementById('thSub').textContent = d.heroSub || '';
      tarotHeroCard.style.transform = `scale(${lerp(0.88, 1.04, easeOut(u)).toFixed(4)})`;
      return;
    }
    tarotFanLayer.style.display = 'flex';
    tarotHeroWrap.style.display = 'none';
    const flips = (eb && eb.flips) || [];
    const dt = t - shot.t;
    tarotCards.forEach((c, i) => {
      if (shot.variant === 'fan') {
        const p = easeOut(prog(dt, 0.05 + i * 0.14, 0.55 + i * 0.14));
        c.style.opacity = p.toFixed(3);
        c.style.transform = `translateY(${lerp(56, 0, p).toFixed(1)}px) scale(${lerp(0.85, 1.0, p).toFixed(3)})`;
        c.className = 'tarot-card';
        c.querySelector('.glyph').style.display = 'block';
        c.querySelector('.orn').textContent = '';
        c.querySelector('.ttl').textContent = '';
      } else {
        const fStart = flips[i] || (shot.t + 0.12 + i * Math.max(0.18, shot.dur * 0.12));
        const flip = easeInOut(prog(t, fStart, fStart + 0.34));
        const ry = flip <= 0.5 ? flip * 180 : (flip - 1) * 180;
        const face = flip > 0.5;
        const lift = (i === 4 && face) ? -22 * easeOut(prog(t, fStart + 0.2, fStart + 0.5)) : 0;
        c.style.opacity = '1';
        c.style.transform = `translateY(${lift.toFixed(1)}px) perspective(800px) rotateY(${ry.toFixed(1)}deg)`;
        c.className = face ? (i === 4 ? 'tarot-card highlight' : 'tarot-card') : 'tarot-card';
        c.querySelector('.glyph').style.display = face ? 'none' : 'block';
        c.querySelector('.orn').textContent = face ? '✦ ✦ ✦' : '';
        c.querySelector('.ttl').textContent = face ? (names[i] || '') : '';
        c.querySelector('.corner').textContent = face ? `0${i+1}` : 'ARCANA';
      }
    });
  },

  council_table(shot, t, u) {
    const d = shot.data || {}, v = shot.variant;
    const halo = document.getElementById('wsLampHalo'), bulb = document.getElementById('wsLampBulb');
    if (v === 'tense' || v === 'empty_chair') { halo.setAttribute('fill', 'url(#wsRed)'); bulb.setAttribute('fill', '#ef5d4a'); }
    else if (v === 'silence') { halo.setAttribute('fill', 'url(#wsCold)'); bulb.setAttribute('fill', '#98bedc'); }
    else { halo.setAttribute('fill', 'url(#wsWarm)'); bulb.setAttribute('fill', SKIN.accent || '#f3c572'); }
    wsCenterLabel.textContent = d.tableLabel || '核心数据';
    const speaking = LINES.some(([a, b]) => t >= a && t < b);
    wsActors.forEach((a, i) => {
      const lean = v === 'tense' ? (i < 3 ? 12 : (i > 3 ? -12 : 0)) : 0;
      const bob = Math.sin(t * 2.2 + i * 1.1) * 1.4;
      a.g.setAttribute('transform', `translate(${(a.p.x + lean).toFixed(1)},${(a.p.y + bob).toFixed(1)}) scale(${a.p.s})`);
      a.mouth.setAttribute('d', (v === 'normal' && speaking && Math.floor(t * 5 + i) % 2 === 0) ? 'M-8 -112 Q0 -104 8 -112' : 'M-7 -112 Q0 -109 7 -112');
    });
    const sws = d.swampLabels || ['起飞','告警','反转','真相','流量','利润'];
    wsSwampTexts.forEach((tx, i) => { tx.textContent = sws[i % sws.length]; });
    wsSwampG.setAttribute('opacity', v === 'empty_chair' ? lerp(0.55, 1.0, u).toFixed(3) : '0');
    wsEmptyChair.setAttribute('opacity', v === 'empty_chair' ? '1' : '0');
    wsHero.g.setAttribute('opacity', v === 'empty_chair' ? '0' : '1');
    wsOrdersG.setAttribute('opacity', v === 'empty_chair' ? '0.2' : '1');
  },

  crowd_pressure(shot, t, u) {
    const d = shot.data || {}, v = shot.variant;
    const bgFill = document.getElementById('crowdBgFill'), wBg = document.getElementById('crowdWordBg');
    const ws = d.bgWords || ['热议','争议','真相'];
    document.getElementById('cw1').textContent = ws[0] || '';
    document.getElementById('cw2').textContent = ws[1] || '';
    document.getElementById('cw3').textContent = ws[2] || '';
    if (v === 'shock') { bgFill.setAttribute('fill', 'url(#crCold)'); wBg.setAttribute('opacity', '0.03'); }
    else if (v === 'cheer') { bgFill.setAttribute('fill', 'url(#crCheer)'); wBg.setAttribute('opacity', '0.09'); }
    else { bgFill.setAttribute('fill', 'url(#crRed)'); wBg.setAttribute('opacity', '0.13'); }
    msCheerBanner.setAttribute('opacity', v === 'cheer' ? easeOut(prog(u, 0, 0.35)).toFixed(3) : '0');
    mcbT.textContent = d.banner || '全员沸腾';
    const speaking = LINES.some(([a, b]) => t >= a && t < b);
    msActors.forEach((a) => {
      const i = a.idx;
      let dx = 0, dy = 0;
      if (v === 'shock') { dx = -a.p.dir * lerp(0, 10, easeOut(u)); dy = lerp(0, 14, easeOut(u)); }
      else if (v === 'cheer') { dy = -Math.abs(Math.sin(t * 8 + i * 0.9)) * 12; }
      else { dx = a.p.dir * lerp(4, 16, easeOut(u)); dy = Math.sin(t * 7 + i * 1.4) * (speaking ? 3.2 : 1.5); }
      a.g.setAttribute('transform', `translate(${(a.p.x + dx).toFixed(1)},${(a.p.y + dy).toFixed(1)}) scale(${a.p.s})`);
      if (v === 'shock') {
        a.brow.setAttribute('d', 'M-24 -176 Q-14 -184 -5 -174 M5 -174 Q14 -184 24 -176');
        a.mouth.setAttribute('d', 'M-8 -134 A8 8 0 1 0 8 -134 A8 8 0 1 0 -8 -134');
        a.arm.setAttribute('opacity', '0');
      } else if (v === 'cheer') {
        a.brow.setAttribute('d', 'M-22 -174 Q-13 -180 -5 -174 M5 -174 Q13 -180 22 -174');
        a.mouth.setAttribute('d', 'M-13 -138 Q0 -122 13 -138');
        a.arm.setAttribute('opacity', '0');
      } else {
        a.brow.setAttribute('d', 'M-25 -174 L-4 -163 M4 -163 L25 -174');
        a.mouth.setAttribute('d', (speaking && Math.floor(t * 6 + i) % 2 === 0) ? 'M-12 -136 Q0 -122 12 -136' : 'M-11 -136 Q0 -132 11 -136');
        a.arm.setAttribute('opacity', easeOut(prog(u, 0.04 + i * 0.04, 0.3 + i * 0.04)).toFixed(3));
      }
    });
  },

  hero_closeup(shot, t, u) {
    const d = shot.data || {}, v = shot.variant;
    document.getElementById('heroBgBase').setAttribute('fill', v === 'cold_night' ? 'url(#hbSnow)' : 'url(#hbGrad)');
    document.getElementById('heroBgRed').setAttribute('opacity', (v === 'accused' || v === 'cold_night') ? '0.88' : '0.35');
    heroPortrait.setAttribute('transform', `translate(640,${(626 + Math.sin(t * 1.9) * 2.4).toFixed(1)})`);
    heroGlint.setAttribute('opacity', (0.35 + 0.42 * (0.5 + 0.5 * Math.sin(t * 2.6))).toFixed(3));
    const showProp = (v === 'resolve' || v === 'calm') && d.propSub;
    heroProp.setAttribute('opacity', showProp ? easeOut(prog(u, 0.08, 0.42)).toFixed(3) : '0');
    hpT1.textContent = d.propTitle || '';
    hpT2.textContent = d.propSub || '';
  },

  metric_chart(shot, t, u, eb) {
    const d = shot.data || {}, v = shot.variant;
    document.getElementById('pzTitle').textContent = d.title || '数据大屏';
    document.getElementById('pzBadge').textContent = d.badge || '实时监控';
    document.getElementById('pzBadge').style.opacity = (0.72 + 0.28 * Math.sin(t * 9)).toFixed(3);
    document.getElementById('pzTags').innerHTML = (d.tags || []).map(x => `<div class="p-chip">${esc(x)}</div>`).join('');
    document.getElementById('pzSub').textContent = d.sub || '';
    document.getElementById('pzAxisLabel').textContent = d.axis || '基准线';
    const up = document.getElementById('pzCurveUp'), upDot = document.getElementById('pzDotUp');
    const dn = document.getElementById('pzCurveDrop'), dnDot = document.getElementById('pzDotDrop');
    const valEl = document.getElementById('pzVal');
    if (v === 'drop') {
      const dropT = (eb && eb.hit) || (shot.t + shot.dur * 0.42);
      up.style.display = 'none'; upDot.setAttribute('opacity', '0');
      dn.style.display = 'block';
      const postP = easeOut(prog(t, dropT, dropT + 0.48));
      const drawP = t < dropT ? lerp(0.18, 0.56, prog(t, shot.t, dropT)) : lerp(0.56, 1.0, postP);
      dn.setAttribute('stroke-dasharray', 840);
      dn.setAttribute('stroke-dashoffset', (840 * (1 - drawP)).toFixed(1));
      dn.setAttribute('stroke', t >= dropT ? '#ff4a3b' : (SKIN.accent || '#f5cb6e'));
      dnDot.setAttribute('opacity', drawP > 0.88 ? '1' : '0');
      if (t < dropT) {
        valEl.textContent = d.fromText || '+100%';
        valEl.style.color = SKIN.accent || '#f6d27a';
      } else if (d.fromVal != null && d.toVal != null) {
        const curV = lerp(Number(d.fromVal), Number(d.toVal), postP);
        const isDec = !Number.isInteger(Number(d.fromVal)) || !Number.isInteger(Number(d.toVal));
        valEl.textContent = curV === 0 ? (d.toText || '¥0.00')
          : `${d.prefix || ''}${isDec ? curV.toFixed(1) : Math.round(curV).toLocaleString('en-US')}`;
        valEl.style.color = '#ff4d3e';
      } else {
        valEl.textContent = d.toText || '¥0.00';
        valEl.style.color = '#ff4d3e';
      }
    } else {
      up.style.display = 'block'; dn.style.display = 'none'; dnDot.setAttribute('opacity', '0');
      const drawP = easeOut(prog(u, 0.02, 0.78));
      up.setAttribute('stroke-dasharray', 820);
      up.setAttribute('stroke-dashoffset', (820 * (1 - drawP)).toFixed(1));
      upDot.setAttribute('opacity', drawP > 0.88 ? '1' : '0');
      const target = Number(d.value || 10000);
      const curV = target * drawP;
      const fmt = target >= 100 ? Math.round(curV).toLocaleString('en-US') : curV.toFixed(1);
      valEl.textContent = `${d.prefix || ''}${fmt}${d.unit ? ' ' + d.unit : ''}`;
      valEl.style.color = SKIN.accent2 || '#ff5a4a';
    }
  },

  redlines_converge(shot, t, u, eb) {
    const d = shot.data || {};
    rlCenterTxt.textContent = d.center || '核心焦点';
    const seq = (eb && eb.seq) || [];
    const labels = d.labels || [];
    rlItems.forEach((item, i) => {
      const bt = seq[i] || (shot.t + i * Math.max(0.14, shot.dur * 0.1));
      const p = easeOut(prog(t, bt - 0.04, bt + 0.22));
      item.ln.setAttribute('stroke-dashoffset', (item.len * (1 - p)).toFixed(1));
      item.nd.setAttribute('opacity', easeOut(prog(t, bt - 0.06, bt + 0.10)).toFixed(3));
      item.tx.textContent = labels[i] || '';
    });
  },

  stamp_notice(shot, t, u, eb) {
    const d = shot.data || {}, v = shot.variant;
    document.getElementById('noticeKicker').textContent = d.kicker || '';
    document.getElementById('noticeTitle').textContent = d.title || '';
    document.getElementById('noticeBody').innerHTML = highlightInline(d.body || '');
    document.getElementById('noticeFoot').textContent = d.foot || '';
    const tear = document.getElementById('noticeTear');
    tear.style.display = v === 'relabel' ? 'block' : 'none';
    const s1 = document.getElementById('stampMark'), s2 = document.getElementById('stampMark2');
    s1.textContent = d.stamp1 || '定性';
    const hit1 = (eb && eb.hit) || (shot.t + shot.dur * 0.34);
    const p1 = prog(t, hit1 - 0.14, hit1 + 0.14);
    if (t < hit1 - 0.14) s1.style.opacity = '0';
    else {
      const sc = p1 < 0.72 ? lerp(2.7, 0.92, easeOut(p1 / 0.72)) : lerp(0.92, 1.0, (p1 - 0.72) / 0.28);
      s1.style.opacity = Math.min(1, p1 * 2.8).toFixed(3);
      s1.style.transform = `translate(-50%,-50%) rotate(${v === 'relabel' ? 5 : -8}deg) scale(${sc.toFixed(3)})`;
    }
    if (v === 'double') {
      s2.textContent = d.stamp2 || '执行';
      const hit2 = (eb && eb.accent) || (shot.t + shot.dur * 0.62);
      const p2 = prog(t, hit2 - 0.14, hit2 + 0.14);
      s2.style.opacity = t < hit2 - 0.14 ? '0' : Math.min(1, p2 * 2.8).toFixed(3);
      const sc2 = p2 < 0.72 ? lerp(2.6, 0.92, easeOut(p2 / 0.72)) : lerp(0.92, 1.0, (p2 - 0.72) / 0.28);
      s2.style.transform = `translate(-50%,-50%) rotate(6deg) scale(${sc2.toFixed(3)})`;
    } else s2.style.opacity = '0';
  },

  ledger_breakdown(shot, t, u, eb) {
    const d = shot.data || {}, rows = d.rows || [];
    document.getElementById('ldTitle').textContent = d.title || '真实拆解表';
    document.getElementById('ldTag').textContent = d.tag || '明细';
    document.getElementById('ldVSub').textContent = d.verdictSub || '';
    document.getElementById('ldVTxt').textContent = d.verdictText || '';
    document.getElementById('ledgerLossNum').textContent = d.heroNum || '';
    document.getElementById('ledgerLossTag').textContent = d.heroTag || '';
    const tbody = document.getElementById('ldBody');
    const key = shot.id + ':' + rows.length;
    if (tbody.dataset.key !== key) {
      tbody.dataset.key = key;
      tbody.innerHTML = rows.map((r, i) => `<tr id="lr${i}"><td>${esc(r.item)}</td><td>${esc(r.desc)}</td><td style="color:${r.tone==='warn'?'#9c4a10':'#b72318'};font-weight:900">${esc(r.delta)}</td><td><span class="${r.tone==='warn'?'pill-warn':'pill-bad'}">${esc(r.pill)}</span></td></tr>`).join('');
    }
    const seq = (eb && eb.seq) || [];
    rows.forEach((_, i) => {
      const tr = document.getElementById('lr' + i);
      if (!tr) return;
      const bt = seq[i] || (shot.t + 0.08 + i * 0.22);
      tr.style.opacity = shot.variant === 'open' ? easeOut(prog(t, bt - 0.05, bt + 0.25)).toFixed(3) : '1';
      tr.classList.toggle('hi', shot.variant === 'highlight' && Math.min(rows.length - 1, Math.floor(u * rows.length)) === i);
    });
    const hit = (eb && eb.hit) || (shot.t + shot.dur * 0.45);
    const pulse = Math.max(0, 1 - Math.abs(t - hit) / 0.36);
    document.getElementById('ledgerFocusRing').style.opacity = (shot.variant === 'verdict' ? (0.65 + 0.35 * pulse) : 0.32 * pulse).toFixed(3);
    document.getElementById('ledgerLossNum').style.transform = `scale(${(1.0 + 0.14 * pulse).toFixed(3)})`;
    const p = outBack(prog(u, 0, 0.24));
    document.getElementById('ledgerPanel').style.transform = `translateY(${lerp(36, 0, Math.min(1, p)).toFixed(1)}px) scale(${lerp(0.94, 1, Math.min(1, p)).toFixed(3)})`;
  },

  flow_compare(shot, t, u, eb) {
    const d = shot.data || {}, boxes = d.boxes || [];
    document.getElementById('fcEye').textContent = d.eye || '本质拆解';
    const flow = document.getElementById('costFlow');
    if (flow.dataset.key !== String(shot.id)) {
      flow.dataset.key = String(shot.id);
      flow.innerHTML = boxes.map((b, i) => `${i > 0 ? '<div class="c-arrow">→</div>' : ''}<div class="c-box ${b.red?'red':''}" id="cb${i}"><div class="cb-lbl">${esc(b.lbl)}</div><div class="cb-main">${esc(b.main)}</div><div class="cb-sub">${esc(b.sub)}</div></div>`).join('');
    }
    boxes.forEach((_, i) => {
      const b = document.getElementById('cb' + i);
      if (b) b.style.opacity = easeOut(prog(u, i * 0.18, i * 0.18 + 0.28)).toFixed(3);
    });
    const vd = document.getElementById('costVerdict');
    vd.textContent = d.verdict || '';
    const vp = easeOut(prog(t, ((eb && eb.accent) || (shot.t + shot.dur * 0.55)) - 0.10, ((eb && eb.accent) || (shot.t + shot.dur * 0.55)) + 0.24));
    vd.style.opacity = Math.max(0.28, vp).toFixed(3);
    vd.style.transform = `scale(${lerp(0.94, 1.02, vp).toFixed(3)})`;
  },

  vote_checks(shot, t, u, eb) {
    const d = shot.data || {}, items = d.items || ['A','B','C','D','E'];
    document.getElementById('voteTitle').textContent = d.title || '表决确认';
    document.getElementById('voteTally').textContent = d.tally || `${items.length} / ${items.length} 确认`;
    const row = document.getElementById('voteRow');
    const key = shot.id + ':' + items.length;
    if (lastVoteKey !== key) {
      lastVoteKey = key;
      row.innerHTML = items.map((nm, i) => `<div class="v-slot"><div class="v-box" id="vb${i}"><svg viewBox="0 0 80 80" width="70" height="70"><path id="vt${i}" d="M16 42 L33 58 L65 22" fill="none" stroke="#ff4638" stroke-width="9" stroke-linecap="round" stroke-linejoin="round" stroke-dasharray="90" stroke-dashoffset="90"/></svg></div><div class="v-who">${esc(nm)}</div></div>`).join('');
    }
    const seq = (eb && eb.seq) || [];
    items.forEach((_, i) => {
      const bt = seq[i] || (shot.t + i * Math.max(0.14, shot.dur * 0.10));
      const p = easeOut(prog(t, bt, bt + 0.18));
      const tk = document.getElementById('vt' + i), bx = document.getElementById('vb' + i);
      if (tk) tk.setAttribute('stroke-dashoffset', (90 * (1 - p)).toFixed(1));
      if (bx) {
        bx.classList.toggle('checked', p > 0.05);
        bx.style.transform = p > 0.05 ? `scale(${(p < 0.5 ? lerp(1.0, 1.15, p * 2) : lerp(1.15, 1.0, (p - 0.5) * 2)).toFixed(3)})` : 'scale(1)';
      }
    });
    const tp = easeOut(prog(u, 0.72, 0.92));
    const tl = document.getElementById('voteTally');
    tl.style.opacity = tp.toFixed(3);
    tl.style.transform = `scale(${lerp(1.22, 1.0, tp).toFixed(3)})`;
  },

  phone_alert(shot, t, u, eb) {
    const d = shot.data || {}, dt = t - shot.t;
    const kickT = (eb && eb.hit) || (shot.t + shot.dur * 0.42);
    document.getElementById('phoneDevice').style.transform = `translateY(${lerp(34, 0, Math.min(1, outBack(prog(dt, 0, 0.36)))).toFixed(1)}px)`;
    document.getElementById('phoneTitle').textContent = t >= kickT ? (d.groupAfter || d.group) : (d.group || '群聊');
    document.getElementById('phS1').textContent = d.msg1Sender || '消息';
    document.getElementById('phM1').textContent = d.msg1 || '';
    document.getElementById('phS2').textContent = d.msg2Sender || '系统';
    document.getElementById('phM2').textContent = d.msg2 || '';
    document.getElementById('phoneBubble2').style.opacity = easeOut(prog(dt, 0.18, 0.48)).toFixed(3);
    const kp = easeOut(prog(t, kickT, kickT + 0.24));
    const sys = document.getElementById('phoneSysAlert');
    sys.textContent = d.alert || '';
    sys.style.opacity = kp.toFixed(3);
    sys.style.transform = `scale(${lerp(1.16, 1.0, kp).toFixed(3)})`;
  },

  snow_walk(shot, t, u) {
    const d = shot.data || {};
    document.getElementById('snSignEye').textContent = d.signEye || '远方喧嚣';
    document.getElementById('snSignTxt').textContent = d.signText || '';
    slt.textContent = d.lantern || '清醒';
    for (const f of bgSnowFlakes) {
      f.c.setAttribute('cx', ((f.x - t * (16 * f.sp) + 31200) % 1560).toFixed(1));
      f.c.setAttribute('cy', ((f.y + t * (34 * f.sp)) % 940).toFixed(1));
    }
    for (const f of midSnowFlakes) {
      f.c.setAttribute('cx', ((f.x - t * (22 * f.sp) + Math.sin(t + f.ph) * 14 + 25600) % 1280).toFixed(1));
      f.c.setAttribute('cy', ((f.y + t * (48 * f.sp)) % 720).toFixed(1));
    }
    document.getElementById('snowCheerSign').setAttribute('opacity', (0.82 + 0.18 * Math.sin(t * 7)).toFixed(3));
    const wy = lerp(586, 468, u), ws = lerp(1.02, 0.62, u);
    const bob = Math.abs(Math.sin(t * 4.2)) * 3.0;
    snowWalker.setAttribute('transform', `translate(640,${(wy - bob).toFixed(1)}) scale(${ws.toFixed(4)})`);
    const fl = Math.sin(t * 5.2) * 7;
    snowScarf.setAttribute('d', `M-16 -128 Q0 -122 18 -128 L${(48+fl).toFixed(1)} ${(-98-fl*0.5).toFixed(1)} L${(34+fl).toFixed(1)} ${(-90-fl*0.4).toFixed(1)} L10 -116 Q-4 -116 -16 -120 Z`);
    walkerGlow.setAttribute('opacity', (0.64 + 0.16 * Math.sin(t * 2.4)).toFixed(3));
    footprints.forEach((fp, i) => {
      const fy = 626 - i * 14, fx = 640 + (i % 2 === 0 ? -9 : 9) * lerp(1.0, 0.42, i / 16);
      fp.setAttribute('cx', fx.toFixed(1)); fp.setAttribute('cy', fy.toFixed(1));
      fp.setAttribute('rx', lerp(8, 3.2, i / 16).toFixed(1));
      fp.setAttribute('opacity', fy > wy + 12 ? (0.36 * (1 - i / 18)).toFixed(3) : '0');
    });
  },

  finale_card(shot, t, u, eb) {
    const d = shot.data || {}, dt = t - shot.t;
    const isOutro = shot.variant === 'outro';
    document.getElementById('finBeat1').classList.toggle('show', !isOutro);
    document.getElementById('finBeat3').classList.toggle('show', isOutro);
    if (!isOutro) {
      document.getElementById('fb1Eye').textContent = d.eye || '';
      const q = document.getElementById('fb1Quote');
      q.textContent = d.quote || '';
      const qp = easeOut(prog(dt, 0.04, 0.55));
      q.style.opacity = qp.toFixed(3);
      q.style.transform = `translateY(${lerp(18, 0, qp).toFixed(1)}px)`;
      document.getElementById('fb1Rule').style.width = `${(420 * easeInOut(prog(dt, 0.24, 0.85))).toFixed(1)}px`;
      const pill = document.getElementById('fb1Pill');
      pill.innerHTML = `<span class="bad">${esc(d.pillBad || '误区 ×')}</span>　|　<span class="good">${esc(d.pillGood || '清醒 ✓')}</span>`;
      pill.style.opacity = easeOut(prog(u, 0.42, 0.72)).toFixed(3);
    } else {
      const dur = DATA.duration;
      const fade = t > dur - 0.9 ? (1 - prog(t, dur - 0.9, dur)) : 1.0;
      const sealT = (eb && eb.accent) || (shot.t + shot.dur * 0.52);
      document.getElementById('fb3Eye').textContent = d.eye || '';
      document.getElementById('fb3Eye').style.opacity = (easeOut(prog(dt, 0, 0.35)) * fade).toFixed(3);
      document.getElementById('finOutroTitle').textContent = d.quote || d.eye || '';
      document.getElementById('finOutroTitle').style.opacity = (easeOut(prog(dt, 0.04, 0.45)) * fade).toFixed(3);
      document.getElementById('fb3Rule').style.width = `${(360 * easeInOut(prog(dt, 0.2, 0.75))).toFixed(1)}px`;
      document.getElementById('fb3Rule').style.opacity = fade.toFixed(3);
      document.getElementById('finOutroFormula').textContent = d.formula || '';
      document.getElementById('finOutroFormula').style.opacity = (easeOut(prog(u, 0.25, 0.55)) * fade).toFixed(3);
      const seal = document.getElementById('finSealBadge');
      seal.textContent = d.seal || '清醒';
      const sP = prog(t, sealT - 0.08, sealT + 0.16);
      seal.style.opacity = t < sealT - 0.08 ? '0' : (Math.min(1, sP * 1.9) * fade).toFixed(3);
      seal.style.transform = `scale(${lerp(1.55, 1.0, easeOut(sP)).toFixed(3)})`;
      document.getElementById('finOutroSub').textContent = d.sub || '';
      document.getElementById('finOutroSub').style.opacity = (easeOut(prog(u, 0.48, 0.8)) * fade).toFixed(3);
    }
  },

  resume_scroll(shot, t, u, eb) {
    const d = shot.data || {};
    const items = d.items || [];
    document.getElementById('rsTitle').textContent = d.title || '';
    const cntEl = document.getElementById('rsCount');
    const target = Number(d.count || 0);
    cntEl.textContent = target > 0 ? String(Math.round(target * easeOut(prog(t, shot.t, shot.t + shot.dur * 0.55)))) : (d.count || '—');
    const list = document.getElementById('rsList');
    const stamps = ['已投递', '已读', '待回复', '未通过', '已查看', '待定'];
    if (list.dataset.key !== items.join('|')) {
      list.dataset.key = items.join('|');
      list.innerHTML = items.map((it, i) =>
        `<div class="rs-row"><span class="rs-dot"></span><span class="rs-item">${esc(it)}</span><span class="rs-tag">${stamps[i % stamps.length]}</span></div>`).join('');
    }
    const rows = list.querySelectorAll('.rs-row');
    const hit = (eb && eb.hit) || (shot.t + shot.dur * 0.34);
    rows.forEach((r, i) => {
      const p = easeOut(prog(t, shot.t + 0.06 + i * 0.12, shot.t + 0.42 + i * 0.12));
      r.style.opacity = (0.35 + 0.65 * p).toFixed(3);
      r.style.transform = `translateX(${lerp(26, 0, p).toFixed(1)}px)`;
      if (i === Math.min(rows.length - 1, Math.floor(u * rows.length)) && t >= hit) {
        r.style.borderColor = 'var(--acc2)';
      } else r.style.borderColor = 'rgba(255,255,255,.13)';
    });
    document.getElementById('rsFoot').textContent = d.status || '';
  },
  topic_split(shot, t, u, eb) {
    const d = shot.data || {};
    document.getElementById('tsLeftLbl').textContent = d.leftLabel || '他们说的';
    document.getElementById('tsRightLbl').textContent = d.rightLabel || '真实情况';
    document.getElementById('tsLeft').textContent = d.left || '';
    document.getElementById('tsRight').textContent = d.right || '';
    document.getElementById('tsVerdict').textContent = d.verdict || '';
    const hit = (eb && eb.hit) || (shot.t + shot.dur * 0.34);
    const lp = easeOut(prog(t, shot.t + 0.04, shot.t + 0.34));
    const rp = easeOut(prog(t, hit, hit + 0.32));
    document.getElementById('tsLeftCol').style.opacity = (0.4 + 0.6 * lp).toFixed(3);
    document.getElementById('tsLeftCol').style.transform = `translateX(${lerp(-22, 0, lp).toFixed(1)}px)`;
    document.getElementById('tsRightCol').style.opacity = (0.35 + 0.65 * rp).toFixed(3);
    document.getElementById('tsRightCol').style.transform = `translateX(${lerp(22, 0, rp).toFixed(1)}px)`;
    document.getElementById('tsDiv').style.opacity = (0.55 + 0.45 * Math.sin(t * 4)).toFixed(3);
    document.getElementById('tsVerdict').style.opacity = (0.4 + 0.6 * easeOut(prog(t, hit + 0.1, hit + 0.45))).toFixed(3);
  },
  story_illust(shot, t, u) {
    const svg = document.getElementById('storySvg');
    if (!svg) return;
    const d = shot.data || {};
    const skey = d.storyKey || 'boss_pie';
    const title = (d.title || '').replace(/</g, '&lt;');
    const bubble = (d.bubble || '').replace(/</g, '&lt;');
    const bob = Math.sin(t * 4.2) * 5;
    const pulse = 1 + 0.04 * Math.sin(t * 6.0);
    const drawP = Math.min(1, u * 1.5);
    const strokeLen = 560;
    const dashOff = Math.round(strokeLen * (1 - drawP));

    if (skey === 'boss_pie') {
      svg.innerHTML = `
        <defs>
          <radialGradient id="pieGlow" cx="50%" cy="50%" r="50%">
            <stop offset="0%" stop-color="#fde047" stop-opacity="0.95"/>
            <stop offset="70%" stop-color="#f59e0b" stop-opacity="0.85"/>
            <stop offset="100%" stop-color="#d97706" stop-opacity="0.1"/>
          </radialGradient>
        </defs>
        <rect x="340" y="60" width="540" height="350" rx="18" fill="#1e293b" stroke="#f59e0b" stroke-width="8"/>
        <rect x="360" y="80" width="500" height="310" rx="10" fill="#0f172a"/>
        <g transform="translate(610,235) scale(${pulse.toFixed(3)})">
          <circle cx="0" cy="0" r="120" fill="url(#pieGlow)" opacity="0.28"/>
          <circle cx="0" cy="0" r="92" fill="#fbbf24" stroke="#fef08a" stroke-width="7" stroke-dasharray="${strokeLen}" stroke-dashoffset="${dashOff}"/>
          <circle cx="-26" cy="-24" r="7" fill="#b45309"/><circle cx="28" cy="-18" r="6" fill="#b45309"/>
          <circle cx="14" cy="26" r="8" fill="#b45309"/><circle cx="-30" cy="22" r="5" fill="#b45309"/>
          <text x="0" y="8" text-anchor="middle" fill="#451a03" font-size="34" font-weight="900">年底翻倍</text>
          <text x="0" y="42" text-anchor="middle" fill="#78350f" font-size="22" font-weight="700">期权 · 分红</text>
        </g>
        <g transform="translate(910,${(270 + bob).toFixed(1)})">
          <ellipse cx="0" cy="145" rx="76" ry="95" fill="#1e1b4b" stroke="#f8fafc" stroke-width="4"/>
          <polygon points="-14,68 14,68 6,165 -6,165" fill="#ef4444"/>
          <circle cx="0" cy="20" r="46" fill="#fde68a" stroke="#1e293b" stroke-width="4"/>
          <path d="M-24,14 Q-12,4 0,14 M10,14 Q22,4 32,14" stroke="#1e293b" stroke-width="4" fill="none"/>
          <path d="M-16,38 Q2,56 22,36" stroke="#b91c1c" stroke-width="5" fill="none"/>
          <path d="M-55,95 Q-140,40 -195,-15" stroke="#1e1b4b" stroke-width="24" stroke-linecap="round" fill="none"/>
          <circle cx="-198" cy="-18" r="14" fill="#fde68a"/>
          <rect x="-226" y="-28" width="28" height="8" rx="3" fill="#ffffff" transform="rotate(-25 -212 -24)"/>
        </g>
        <g transform="translate(860,72)">
          <rect x="0" y="0" width="280" height="74" rx="18" fill="#fef08a" stroke="#18181b" stroke-width="4"/>
          <text x="140" y="46" text-anchor="middle" fill="#18181b" font-size="24" font-weight="900">明年给你买大奔!</text>
        </g>
        <g transform="translate(210,${(315 - bob * 0.6).toFixed(1)})">
          <rect x="-54" y="68" width="108" height="140" rx="28" fill="#334155" stroke="#94a3b8" stroke-width="4"/>
          <circle cx="0" cy="18" r="42" fill="#fed7aa" stroke="#1e293b" stroke-width="4"/>
          <line x1="-22" y1="-16" x2="-22" y2="2" stroke="#1e293b" stroke-width="4"/>
          <line x1="-10" y1="-18" x2="-10" y2="4" stroke="#1e293b" stroke-width="4"/>
          <line x1="2" y1="-16" x2="2" y2="2" stroke="#1e293b" stroke-width="4"/>
          <circle cx="-14" cy="18" r="4" fill="#1e293b"/><circle cx="14" cy="18" r="4" fill="#1e293b"/>
          <line x1="-14" y1="36" x2="16" y2="36" stroke="#1e293b" stroke-width="4"/>
          <path d="M52,118 Q95,166 138,118 Z" fill="#e2e8f0" stroke="#475569" stroke-width="4"/>
          <text x="95" y="106" text-anchor="middle" fill="#f87171" font-size="22" font-weight="900">空碗</text>
        </g>
        <text x="600" y="660" text-anchor="middle" fill="#fde047" font-size="30" font-weight="900">${title}</text>`;
    } else if (skey === 'empty_desk') {
      const sway = Math.sin(t * 5) * 6;
      svg.innerHTML = `
        <rect x="140" y="340" width="540" height="28" rx="8" fill="#cbd5e1" stroke="#334155" stroke-width="4"/>
        <rect x="180" y="368" width="22" height="190" fill="#64748b"/>
        <rect x="620" y="368" width="22" height="190" fill="#64748b"/>
        <rect x="250" y="175" width="240" height="145" rx="12" fill="#0f172a" stroke="#64748b" stroke-width="6"/>
        <text x="370" y="258" text-anchor="middle" fill="#94a3b8" font-size="26" font-weight="700">已关机 · 无人</text>
        <g transform="translate(520,210) rotate(${sway.toFixed(1)})">
          <rect x="0" y="0" width="138" height="158" rx="8" fill="#fffbeb" stroke="#dc2626" stroke-width="5"/>
          <text x="69" y="54" text-anchor="middle" fill="#dc2626" font-size="26" font-weight="900">离职申请</text>
          <line x1="22" y1="84" x2="116" y2="84" stroke="#94a3b8" stroke-width="4"/>
          <line x1="22" y1="112" x2="96" y2="112" stroke="#94a3b8" stroke-width="4"/>
          <circle cx="96" cy="128" r="18" fill="none" stroke="#dc2626" stroke-width="4"/>
        </g>
        <g transform="translate(910,${(270 + bob).toFixed(1)})">
          <ellipse cx="0" cy="150" rx="76" ry="96" fill="#1e1b4b" stroke="#f8fafc" stroke-width="4"/>
          <circle cx="0" cy="20" r="48" fill="#fde68a" stroke="#1e293b" stroke-width="4"/>
          <circle cx="-16" cy="14" r="11" fill="#fff" stroke="#1e293b" stroke-width="3"/><circle cx="-16" cy="14" r="4" fill="#1e293b"/>
          <circle cx="16" cy="14" r="11" fill="#fff" stroke="#1e293b" stroke-width="3"/><circle cx="16" cy="14" r="4" fill="#1e293b"/>
          <ellipse cx="0" cy="44" rx="14" ry="18" fill="#7f1d1d"/>
          <text x="72" y="-12" fill="#38bdf8" font-size="44" font-weight="900">?!</text>
        </g>
        <text x="600" y="655" text-anchor="middle" fill="#f87171" font-size="32" font-weight="900">${title}</text>`;
    } else {
      const icon = skey === 'price_trap' ? '🏷️ ¥199 → ¥399' : (skey === 'late_night_ops' ? '🌙 02:30 盯盘中' : '📱 直播间爆单');
      svg.innerHTML = `
        <rect x="180" y="110" width="840" height="440" rx="28" fill="rgba(15,23,42,.82)" stroke="__ACCENT__" stroke-width="6"/>
        <text x="600" y="265" text-anchor="middle" fill="__ACCENT__" font-size="64" font-weight="900">${icon}</text>
        <text x="600" y="375" text-anchor="middle" fill="#ffffff" font-size="38" font-weight="900">${title}</text>
        <text x="600" y="450" text-anchor="middle" fill="#cbd5e1" font-size="26">${bubble}</text>`;
    }
  },
  essay_board(shot, t, u) {
    const svg = document.getElementById('essaySvg');
    if (!svg) return;
    const d = shot.data || {};
    const layout = d.layout || 'boxes_hook';
    const title = (d.title || '').replace(/</g, '&lt;');
    const pts = d.points || [];
    const ink = '#1c1917', red = '#c82822', paper = '#fffdf8', muted = '#6b6257';
    // 逐笔画出进度（前 65% 时间把线条画完，后 35% 红笔圈重点稳住阅读）
    const p1 = Math.min(1, u * 1.8);
    const p2 = Math.max(0, Math.min(1, (u - 0.28) * 2.2));
    const dash = (len, p) => `stroke-dasharray="${len}" stroke-dashoffset="${Math.round(len * (1 - p))}"`;
    // 通用手绘火柴人辅助
    const stick = (x, y, pose = 'stand', color = ink) => `
      <g transform="translate(${x},${y})" stroke="${color}" stroke-width="5" stroke-linecap="round" stroke-linejoin="round" fill="none">
        <circle cx="0" cy="-64" r="22" fill="${paper}"/>
        <line x1="0" y1="-42" x2="0" y2="18"/>
        ${pose === 'point'
          ? '<path d="M0,-28 L-28,-6 M0,-28 L38,-38"/>'
          : pose === 'shock'
            ? '<path d="M0,-28 L-30,-48 M0,-28 L30,-48"/>'
            : '<path d="M0,-28 L-26,0 M0,-28 L26,0"/>'}
        <path d="M0,18 L-22,64 M0,18 L22,64"/>
      </g>`;

    if (layout === 'boxes_hook') {
      svg.innerHTML = `
        <text x="600" y="96" text-anchor="middle" fill="${ink}" font-size="44" font-weight="900">${title}</text>
        <path d="M360,114 Q600,124 840,110" stroke="${red}" stroke-width="6" fill="none" stroke-linecap="round" ${dash(500, p2)}/>
        <!-- 3 个手绘立体盲盒 -->
        ${[0, 1, 2].map(k => {
          const bx = 260 + k * 340, by = 320;
          const lbl = ['① 选品盲盒', '② 流量盲盒', '③ 利润盲盒'][k];
          const isHot = k === 2;
          return `<g transform="translate(${bx},${by})">
            <rect x="-105" y="-85" width="210" height="175" rx="10" fill="${paper}" stroke="${isHot ? red : ink}" stroke-width="${isHot ? 6 : 5}" ${dash(800, p1)}/>
            <path d="M-105,-35 L105,-35 M0,-85 L0,90" stroke="${isHot ? red : ink}" stroke-width="4" stroke-dasharray="10 8"/>
            <text x="0" y="18" text-anchor="middle" fill="${isHot ? red : ink}" font-size="56" font-weight="900">?</text>
            <text x="0" y="132" text-anchor="middle" fill="${isHot ? red : ink}" font-size="26" font-weight="800">${lbl}</text>
          </g>`;
        }).join('')}
        ${stick(110, 415, 'point', ink)}
        <!-- 红笔圈出第 3 个终极盲盒 -->
        <ellipse cx="940" cy="322" rx="135" ry="120" fill="none" stroke="${red}" stroke-width="6" stroke-linecap="round" ${dash(820, p2)}/>
        <text x="940" y="500" text-anchor="middle" fill="${red}" font-size="22" font-weight="900" opacity="${p2.toFixed(2)}">↑ 最后一个帮你少亏十万</text>`;
    } else if (layout === 'balance_compare') {
      svg.innerHTML = `
        <text x="600" y="84" text-anchor="middle" fill="${ink}" font-size="40" font-weight="900">${title}</text>
        <!-- 手绘分割中线 -->
        <path d="M600,130 L600,580" stroke="${ink}" stroke-width="4" stroke-dasharray="14 10" ${dash(500, p1)}/>
        <!-- 左侧：你以为的（划红叉） -->
        <rect x="90" y="150" width="440" height="390" rx="14" fill="${paper}" stroke="${ink}" stroke-width="5" ${dash(1700, p1)}/>
        <text x="310" y="210" text-anchor="middle" fill="${muted}" font-size="28" font-weight="800">你以为的</text>
        ${stick(220, 390, 'stand', muted)}
        <rect x="290" y="280" width="190" height="120" rx="10" fill="none" stroke="${muted}" stroke-width="4"/>
        <text x="385" y="348" text-anchor="middle" fill="${muted}" font-size="26" font-weight="800">拍脑袋跟风</text>
        <path d="M160,230 L460,480 M460,230 L160,480" stroke="${red}" stroke-width="9" stroke-linecap="round" ${dash(900, p2)}/>
        <!-- 右侧：实际上的（红笔圈重点） -->
        <rect x="670" y="150" width="440" height="390" rx="14" fill="${paper}" stroke="${red}" stroke-width="6" ${dash(1700, p1)}/>
        <text x="890" y="210" text-anchor="middle" fill="${red}" font-size="30" font-weight="900">实际上的真相</text>
        ${stick(770, 390, 'point', ink)}
        <circle cx="940" cy="340" r="76" fill="none" stroke="${ink}" stroke-width="6" ${dash(500, p1)}/>
        <line x1="994" y1="394" x2="1048" y2="448" stroke="${ink}" stroke-width="10" stroke-linecap="round"/>
        <text x="940" y="348" text-anchor="middle" fill="${red}" font-size="28" font-weight="900">扒差评!</text>`;
    } else if (layout === 'funnel_leak') {
      svg.innerHTML = `
        <text x="600" y="86" text-anchor="middle" fill="${ink}" font-size="40" font-weight="900">${title}</text>
        <!-- 手绘漏斗 -->
        <path d="M260,160 L940,160 L720,410 L720,540 L480,540 L480,410 Z" fill="${paper}" stroke="${ink}" stroke-width="6" stroke-linejoin="round" ${dash(2200, p1)}/>
        <text x="600" y="235" text-anchor="middle" fill="${ink}" font-size="30" font-weight="800">新品上架 · 平台冷启动池</text>
        <line x1="345" y1="285" x2="855" y2="285" stroke="${ink}" stroke-width="3" stroke-dasharray="10 8"/>
        <text x="600" y="355" text-anchor="middle" fill="${red}" font-size="32" font-weight="900">无点击率 · 无转化率 → 截断!</text>
        <text x="600" y="485" text-anchor="middle" fill="${red}" font-size="42" font-weight="900" opacity="${p2.toFixed(2)}">自然曝光: 3</text>
        ${stick(155, 435, 'shock', ink)}
        ${stick(1045, 435, 'point', red)}`;
    } else if (layout === 'formula_chalk') {
      svg.innerHTML = `
        <text x="600" y="90" text-anchor="middle" fill="${ink}" font-size="36" font-weight="900">硬核微科普 · 电商生死线</text>
        <rect x="130" y="135" width="940" height="220" rx="16" fill="${paper}" stroke="${ink}" stroke-width="6" ${dash(2400, p1)}/>
        <text x="600" y="268" text-anchor="middle" fill="${ink}" font-size="60" font-weight="900">保本 ROI = <tspan fill="${red}">1 ÷ 毛利率</tspan></text>
        <!-- 手绘坐标轴 + 亏损红区 -->
        <path d="M180,580 L1020,580 M180,580 L180,395" stroke="${ink}" stroke-width="5" stroke-linecap="round" ${dash(1100, p1)}/>
        <line x1="180" y1="470" x2="1000" y2="470" stroke="${red}" stroke-width="4" stroke-dasharray="12 8" ${dash(900, p2)}/>
        <text x="980" y="456" text-anchor="end" fill="${red}" font-size="24" font-weight="900">毛利40% → 保本线 ROI 2.5</text>
        <path d="M220,425 Q460,445 620,505 T940,555" fill="none" stroke="${red}" stroke-width="8" stroke-linecap="round" ${dash(900, p2)}/>
        <circle cx="760" cy="532" r="14" fill="${red}" opacity="${p2.toFixed(2)}"/>
        <text x="760" y="510" text-anchor="middle" fill="${red}" font-size="24" font-weight="900" opacity="${p2.toFixed(2)}">ROI 2.0 = 卖一单亏一单</text>`;
    } else if (layout === 'ledger_pile') {
      svg.innerHTML = `
        <text x="600" y="84" text-anchor="middle" fill="${ink}" font-size="40" font-weight="900">${title}</text>
        <!-- 左侧手绘堆成山的退货包裹 -->
        <g stroke="${ink}" stroke-width="5" fill="${paper}">
          <rect x="110" y="420" width="150" height="120" rx="6"/>
          <rect x="275" y="420" width="150" height="120" rx="6"/>
          <rect x="190" y="295" width="150" height="120" rx="6"/>
          <rect x="160" y="185" width="130" height="105" rx="6" stroke="${red}" stroke-width="6"/>
          <text x="225" y="248" text-anchor="middle" fill="${red}" stroke="none" font-size="28" font-weight="900">退货 35%</text>
        </g>
        <!-- 右侧手绘账本 -->
        <rect x="500" y="150" width="600" height="410" rx="14" fill="${paper}" stroke="${ink}" stroke-width="6" ${dash(2100, p1)}/>
        <text x="545" y="220" fill="${ink}" font-size="30" font-weight="900">日销流水：¥100,000</text>
        <text x="545" y="285" fill="${red}" font-size="28" font-weight="800">- 退货退款 35%（-¥35,000）</text>
        <text x="545" y="345" fill="${red}" font-size="28" font-weight="800">- 投流付费 + 平台佣金（-¥38,000）</text>
        <text x="545" y="405" fill="${red}" font-size="28" font-weight="800">- 运费险 + 人工仓配（-¥19,000）</text>
        <line x1="540" y1="445" x2="1050" y2="445" stroke="${ink}" stroke-width="4"/>
        <text x="545" y="510" fill="${red}" font-size="36" font-weight="900" opacity="${p2.toFixed(2)}">真正落袋：不如打工!</text>`;
    } else {
      // verdict_seal 落版金句 + 朱红印章
      svg.innerHTML = `
        <rect x="140" y="140" width="920" height="410" rx="16" fill="${paper}" stroke="${ink}" stroke-width="6" ${dash(2700, p1)}/>
        <text x="600" y="280" text-anchor="middle" fill="${ink}" font-size="48" font-weight="900">${title}</text>
        <path d="M280,320 L920,320" stroke="${red}" stroke-width="5" stroke-linecap="round" ${dash(680, p2)}/>
        <text x="600" y="400" text-anchor="middle" fill="${muted}" font-size="30" font-weight="700">算清毛利 · 控住退货 · 测准素材</text>
        <!-- 朱红印章 -->
        <g transform="translate(940,445) rotate(-12)" opacity="${p2.toFixed(2)}">
          <rect x="-58" y="-58" width="116" height="116" rx="10" fill="none" stroke="${red}" stroke-width="7"/>
          <text x="0" y="-6" text-anchor="middle" fill="${red}" font-size="28" font-weight="900">算清</text>
          <text x="0" y="34" text-anchor="middle" fill="${red}" font-size="28" font-weight="900">细账</text>
        </g>`;
    }
  },
  lottie_stage(shot, t, u) {
    const host = document.getElementById('lottieHost');
    const tEl = document.getElementById('lottieTitle');
    if (!host) return;
    const d = shot.data || {};
    if (tEl) tEl.textContent = d.title || '';
    if (!d.animData || typeof window.lottie === 'undefined') return;
    const key = shot.id + ':' + (d.lottieName || 'default');
    if (window._lottieKey !== key) {
      if (window._lottieInst) { try { window._lottieInst.destroy(); } catch {} }
      host.innerHTML = '';
      window._lottieInst = window.lottie.loadAnimation({
        container: host, renderer: 'svg', loop: true, autoplay: false, animationData: d.animData,
      });
      window._lottieKey = key;
    }
    if (window._lottieInst) {
      const totalF = Math.max(1, window._lottieInst.totalFrames || 60);
      const fr = Number((d.animData && d.animData.fr) || 30);
      const f = ((t - shot.t) * fr) % totalF;
      window._lottieInst.goToAndStop(f, true);
    }
  },
  media_showcase(shot) {
    const d = shot.data || {};
    const host = document.getElementById('sc-media_showcase').querySelector('.layer-mid');
    // 预加载缓存池：每张图独立 DOM，彻底消除切图异步加载导致的闪烁与缺图
    if (!window._mediaSlides) {
      window._mediaSlides = {};
      const old = document.getElementById('mediaImg');
      if (old) old.style.display = 'none';
      const seen = new Set();
      for (const c of CUTS) {
        const u = c && c.data && c.data.assetUrl;
        if (u && !seen.has(u)) {
          seen.add(u);
          const im = document.createElement('img');
          im.className = 'media-slide';
          im.src = u;
          im.style.display = 'none';
          host.insertBefore(im, document.getElementById('mediaTitleBadge'));
          window._mediaSlides[u] = im;
        }
      }
    }
    for (const [u, im] of Object.entries(window._mediaSlides)) {
      im.style.display = (u === d.assetUrl) ? 'block' : 'none';
    }
    document.getElementById('mediaTitleBadge').textContent = d.title || '';
  }
};

function highlightInline(s) {
  return esc(s).replace(/([+\-−]?[¥￥$]?\d[\d,]*(?:\.\d+)?(?:万单|万|亿|千|单|元|块|%|倍)?)/g, '<b style="color:#a92318">$1</b>');
}

let lastSceneId = null;
window.renderAt = function(t) {
  let shot = CUTS[0];
  for (let i = 0; i < CUTS.length; i++) {
    if (t >= CUTS[i].t) shot = CUTS[i]; else break;
  }
  const u = clamp((t - shot.t) / Math.max(0.001, shot.end - shot.t), 0, 1);
  if (lastSceneId !== shot.scene) {
    for (const id of sceneIds) panels[id].root.classList.toggle('active', id === shot.scene);
    lastSceneId = shot.scene;
  }
  const eb = EB[String(shot.id)] || {};
  applyCamera25D(panels[shot.scene], shot, t, u, eb);
  updateParticles(shot.scene, shot, t);
  if (renderers[shot.scene]) renderers[shot.scene](shot, t, u, eb);

  const dt = t - shot.t;
  // 动态特效层：平时克制隐藏，仅在切镜入场(0~0.26s)或高光爆点(eb.hit)瞬间爆发
  if (fxEl) {
    const fxName = shot.fx || 'none';
    const hitT = eb && eb.hit;
    const inBurst = dt >= 0 && dt < 0.26 ? (1 - dt / 0.26) : 0;
    const hitBurst = (hitT && t >= hitT && t < hitT + 0.32) ? (1 - (t - hitT) / 0.32) : 0;
    const burst = Math.max(inBurst, hitBurst);
    if (fxName && fxName !== 'none' && burst > 0.02) {
      fxEl.className = 'fx-' + fxName;
      fxEl.style.opacity = (burst * 0.72).toFixed(3);
      fxEl.style.transform = fxName === 'glitch_rgb' ? `translateX(${(Math.sin(t * 48) * 3 * burst).toFixed(1)}px)` : 'none';
    } else {
      fxEl.className = '';
      fxEl.style.opacity = '0';
    }
  }
  // 切镜进入可见度底线：图片底图(media_showcase)保持 1.0 满不透明度防露底闪白
  panels[shot.scene].mid.style.opacity = shot.scene === 'media_showcase'
    ? '1'
    : Math.min(1, 0.55 + 0.45 * prog(dt, 0, 0.14)).toFixed(3);
  const fl = (shot.flash > 0 && dt >= 0 && dt < 0.14) ? (1 - dt / 0.14) * shot.flash : 0;
  flashEl.style.opacity = fl.toFixed(3);
  const tr = shot.transition || 'wipe_glow';
  if ((tr === 'wipeleft' || tr === 'slideleft') && dt < 0.22) {
    const wp = prog(dt, 0, 0.22);
    wipeEl.style.opacity = wp < 1 ? ((1 - wp) * 0.55).toFixed(3) : '0';
    wipeEl.style.transform = `translateX(${lerp(-100, 100, wp).toFixed(1)}%)`;
  } else if (tr === 'diagonal_slash' && shot.id > 1 && dt >= 0 && dt < 0.18) {
    const wp = prog(dt, 0, 0.18);
    wipeEl.style.opacity = ((1 - wp) * 0.62).toFixed(3);
    wipeEl.style.transform = `translateX(${lerp(-110, 110, wp).toFixed(1)}%) skewX(-22deg)`;
  } else if (tr === 'paper_tear' && shot.id > 1 && dt >= 0 && dt < 0.20) {
    const wp = prog(dt, 0, 0.20);
    wipeEl.style.opacity = ((1 - wp) * 0.52).toFixed(3);
    wipeEl.style.transform = `translateY(${lerp(-100, 100, wp).toFixed(1)}%)`;
  } else if (tr === 'iris_open' && shot.id > 1 && dt >= 0 && dt < 0.18) {
    const wp = prog(dt, 0, 0.18);
    wipeEl.style.opacity = ((1 - wp) * 0.42).toFixed(3);
    wipeEl.style.transform = `scale(${lerp(0.6, 1.35, wp).toFixed(2)})`;
  } else if (shot.id > 1 && dt >= 0 && dt < 0.16) {
    // 默认柔光扫过转场，替代硬切黑场
    const wp = prog(dt, 0, 0.16);
    wipeEl.style.opacity = ((1 - wp) * 0.48).toFixed(3);
    wipeEl.style.transform = `translateX(${lerp(-100, 100, wp).toFixed(1)}%)`;
  } else { wipeEl.style.opacity = '0'; }

  kickerEl.style.opacity = shot.scene === 'finale_card' ? '0' : '0.9';

  let curHtml = '', st = 0, ed = 0;
  for (const [a, b, h] of LINES) { if (t >= a && t < b) { curHtml = h; st = a; ed = b; break; } }
  if (curHtml) {
    capEl.innerHTML = curHtml;
    const inP = 0.45 + 0.55 * easeOut(prog(t, st, st + 0.12));
    const outP = t > ed - 0.12 ? (1 - prog(t, ed - 0.12, ed)) : 1;
    capEl.style.opacity = (inP * outP).toFixed(3);
    capEl.style.transform = `translateY(${lerp(8, 0, inP).toFixed(1)}px)`;
  } else { capEl.innerHTML = ''; capEl.style.opacity = '0'; }
};
// Remotion 同款预解码门禁：等全部图片 decode() 完成后再开放截帧，物理根治切换闪白
(async function initReady() {
  const host = document.getElementById('sc-media_showcase')?.querySelector('.layer-mid');
  if (host) {
    window._mediaSlides = {};
    const old = document.getElementById('mediaImg');
    if (old) old.style.display = 'none';
    const seen = new Set();
    const tasks = [];
    for (const c of CUTS) {
      const u = c && c.data && c.data.assetUrl;
      if (u && !seen.has(u)) {
        seen.add(u);
        const im = document.createElement('img');
        im.className = 'media-slide';
        im.src = u;
        im.style.display = 'none';
        host.insertBefore(im, document.getElementById('mediaTitleBadge'));
        window._mediaSlides[u] = im;
        tasks.push(im.decode ? im.decode().catch(() => {}) : Promise.resolve());
      }
    }
    await Promise.all(tasks);
  }
  window.renderAt(0);
  window.DATA_READY = true;
})();
</script>
</body>
</html>"""


def write_cinema_html(payload: dict, out_html: Path) -> Path:
    skin = payload["skin"]
    body_cls = " ".join([
        "portrait" if payload.get("isPortrait") else "landscape",
        "light-theme" if skin.get("light") else "dark-theme",
        f"style-{payload.get('stylePack') or 'black_gold_fable'}",
    ])
    repl = {
        "__TITLE__": html.escape(str(payload.get("kicker") or "脑洞片场 2.5D")),
        "__WIDTH__": str(int(payload["width"])),
        "__HEIGHT__": str(int(payload["height"])),
        "__BG0__": skin["bg0"], "__BG1__": skin["bg1"], "__BG2__": skin["bg2"],
        "__INK__": skin["ink"], "__MUTED__": skin["muted"],
        "__ACCENT__": skin["accent"], "__ACCENT2__": skin["accent2"], "__GOOD__": skin["good"],
        "__CARD_BG__": skin["cardBg"], "__CARD_BORDER__": skin["cardBorder"],
        "__PAPER_BG__": skin["paperBg"], "__PAPER_INK__": skin["paperInk"],
        "__RIM__": skin["rim"], "__FONT__": skin["font"],
        "__FLASH_C__": skin["flashColor"], "__FLASH_E__": skin["flashEdge"],
        "__GRAIN__": str(skin.get("grain", 0.065)),
        "__BODY_CLASS__": body_cls,
        "__KICKER__": html.escape(str(payload.get("kicker") or "")),
        "__LOTTIE_JS__": (BIN_DIR / "lottie.min.js").resolve().as_uri() if (BIN_DIR / "lottie.min.js").is_file() else "",
        "__DATA_JSON__": json.dumps(payload, ensure_ascii=False).replace("</script>", "<\\/script>"),
    }
    doc = CINEMA_HTML_TEMPLATE
    for k, v in repl.items():
        doc = doc.replace(k, v)
    out_html.parent.mkdir(parents=True, exist_ok=True)
    out_html.write_text(doc, encoding="utf-8")
    return out_html


CHROME_RENDER_MJS = r"""import { spawn } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';

const cfgPath = process.argv[2];
if (!cfgPath) { console.error('usage: node chrome_render.mjs <cfg.json>'); process.exit(2); }
const cfg = JSON.parse(fs.readFileSync(cfgPath, 'utf8'));
const { chrome, htmlPath, outDir, width, height, jobs, workers = 3, format = 'png', quality = 92 } = cfg;
fs.mkdirSync(outDir, { recursive: true });
const port = 9400 + Math.floor(Math.random() * 500);
const profileDir = path.join(outDir, '.chrome_profile_' + process.pid);
fs.mkdirSync(profileDir, { recursive: true });
const pageUrl = 'file://' + encodeURI(htmlPath);

const proc = spawn(chrome, [
  '--headless=new', '--disable-gpu', '--no-sandbox', '--hide-scrollbars',
  '--no-first-run', '--disable-extensions', '--mute-audio',
  '--disable-dev-shm-usage',
  `--remote-debugging-port=${port}`,
  `--user-data-dir=${profileDir}`,
  `--window-size=${width},${height}`,
  pageUrl,
], { stdio: 'ignore' });

function makeRpc(ws) {
  let seq = 0;
  const pending = new Map();
  ws.onmessage = (ev) => {
    const msg = JSON.parse(ev.data);
    if (msg.id && pending.has(msg.id)) {
      const { resolve, reject } = pending.get(msg.id);
      pending.delete(msg.id);
      if (msg.error) reject(new Error(JSON.stringify(msg.error)));
      else resolve(msg.result);
    }
  };
  return (method, params = {}) => new Promise((resolve, reject) => {
    const id = ++seq;
    pending.set(id, { resolve, reject });
    ws.send(JSON.stringify({ id, method, params }));
  });
}
async function openWs(url) {
  const ws = new WebSocket(url);
  await new Promise((res, rej) => { ws.onopen = res; ws.onerror = rej; });
  return { ws, call: makeRpc(ws) };
}
async function waitEndpoint() {
  for (let i = 0; i < 90; i++) {
    try {
      const r = await fetch(`http://127.0.0.1:${port}/json/version`);
      const info = await r.json();
      if (info.webSocketDebuggerUrl) return info.webSocketDebuggerUrl;
    } catch {}
    await new Promise(r => setTimeout(r, 150));
  }
  throw new Error('Chrome CDP endpoint not ready');
}
async function getPages() {
  const r = await fetch(`http://127.0.0.1:${port}/json/list`);
  return (await r.json()).filter(x => x.type === 'page' && x.url.includes(path.basename(htmlPath)));
}
async function connect(wsUrl) {
  const { ws, call } = await openWs(wsUrl);
  await call('Page.enable');
  await call('Runtime.enable');
  await call('Emulation.setDeviceMetricsOverride', { width, height, deviceScaleFactor: 1, mobile: false });
  for (let i = 0; i < 80; i++) {
    const res = await call('Runtime.evaluate', { expression: 'window.DATA_READY === true && typeof window.renderAt === "function"' });
    if (res?.result?.value === true) break;
    await new Promise(r => setTimeout(r, 80));
  }
  return { ws, call };
}

try {
  const browserWs = await waitEndpoint();
  const browser = await openWs(browserWs);
  const wCount = Math.max(1, Math.min(4, Number(workers || 3), jobs.length));
  let pages = [];
  for (let i = 0; i < 40; i++) {
    pages = await getPages();
    if (pages.length >= 1) break;
    await new Promise(r => setTimeout(r, 100));
  }
  for (let k = pages.length; k < wCount; k++) {
    await browser.call('Target.createTarget', { url: `${pageUrl}?w=${k}` });
  }
  for (let i = 0; i < 40; i++) {
    pages = await getPages();
    if (pages.length >= wCount) break;
    await new Promise(r => setTimeout(r, 100));
  }
  const clients = await Promise.all(pages.slice(0, wCount).map(p => connect(p.webSocketDebuggerUrl)));
  await new Promise(r => setTimeout(r, 180));

  let next = 0, done = 0;
  const total = jobs.length;
  await Promise.all(clients.map(async (c) => {
    while (true) {
      const idx = next++;
      if (idx >= total) break;
      const { t, name } = jobs[idx];
      await c.call('Runtime.evaluate', { expression: `window.renderAt(${Number(t).toFixed(4)})` });
      const shotOpts = format === 'jpeg' ? { format: 'jpeg', quality, fromSurface: true } : { format: 'png', fromSurface: true };
      const { data } = await c.call('Page.captureScreenshot', shotOpts);
      fs.writeFileSync(path.join(outDir, name), Buffer.from(data, 'base64'));
      done++;
      if (done % 30 === 0 || done === total) {
        console.log(JSON.stringify({ done, total, pct: Math.round(done * 100 / total) }));
      }
    }
  }));
  for (const c of clients) c.ws.close();
  browser.ws.close();
} finally {
  proc.kill('SIGTERM');
  await new Promise(r => setTimeout(r, 180));
  try { fs.rmSync(profileDir, { recursive: true, force: true }); } catch {}
}
process.exit(0);
"""


def _ensure_mjs() -> Path:
    BIN_DIR.mkdir(parents=True, exist_ok=True)
    p = BIN_DIR / "chrome_render.mjs"
    if not p.is_file() or p.read_text(encoding="utf-8") != CHROME_RENDER_MJS:
        p.write_text(CHROME_RENDER_MJS, encoding="utf-8")
    return p


def run_chrome_render(html_path: Path, out_dir: Path, width: int, height: int,
                      jobs: list[dict], workers: int = 3, fmt: str = "png",
                      quality: int = 92, timeout: int = 900,
                      on_progress: Callable[[int, int, int], None] | None = None) -> None:
    chrome = find_chrome()
    node = find_node()
    if not (chrome and node):
        raise RuntimeError("未检测到 Google Chrome 或 Node，无法启动 2.5D 电影级渲染")
    mjs = _ensure_mjs()
    out_dir.mkdir(parents=True, exist_ok=True)
    cfg_path = out_dir / ".chrome_cfg.json"
    cfg_path.write_text(json.dumps({
        "chrome": chrome, "htmlPath": str(html_path.resolve()), "outDir": str(out_dir.resolve()),
        "width": int(width), "height": int(height), "jobs": jobs,
        "workers": int(workers), "format": fmt, "quality": int(quality),
    }, ensure_ascii=False), encoding="utf-8")
    try:
        proc = subprocess.Popen([node, str(mjs), str(cfg_path)],
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        assert proc.stdout is not None
        for line in proc.stdout:
            line = line.strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
                if on_progress and "done" in msg:
                    on_progress(int(msg["done"]), int(msg["total"]), int(msg["pct"]))
            except Exception:
                pass
        rc = proc.wait(timeout=timeout)
        if rc != 0:
            err = (proc.stderr.read() if proc.stderr else "")[-800:]
            raise RuntimeError(f"Chrome 2.5D 渲染失败 (exit={rc}): {err}")
    finally:
        cfg_path.unlink(missing_ok=True)


def render_cinema_storyboard(project: dict, out_dir: Path, indices: list[int] | None = None,
                             peaks: list[list[float]] | None = None) -> list[dict]:
    """用 Chrome 2.5D 引擎渲染每一镜的高光关键帧 PNG（供分镜审片墙与预览区使用）。"""
    payload = build_cinema_payload(project, peaks=peaks)
    out_dir.mkdir(parents=True, exist_ok=True)
    stage_html = write_cinema_html(payload, out_dir / "cinema_stage.html")
    cuts = payload["cuts"]
    target_idxs = [i for i in (indices if indices is not None else range(len(cuts))) if 0 <= i < len(cuts)]
    jobs = []
    for i in target_idxs:
        c = cuts[i]
        # 挑每镜 ~72% 时刻作为关键帧：此时盖章已砸落、折线已绘完、红线已汇聚、打勾已亮起！
        snap_t = round(c["t"] + c["dur"] * 0.72, 3)
        jobs.append({"t": snap_t, "name": f"shot_{i + 1:03d}.png"})
    run_chrome_render(stage_html, out_dir, payload["width"], payload["height"], jobs, workers=min(3, len(jobs) or 1), fmt="png")
    pid = str(project.get("id") or "")
    lines = payload["lines"]
    result = []
    for i in target_idxs:
        c = cuts[i]
        snap_t = c["t"] + c["dur"] * 0.72
        cap_html = next((ln[2] for ln in lines if ln[0] <= snap_t < ln[1]), "")
        cap_plain = re.sub(r"<[^>]+>", "", cap_html)
        p = out_dir / f"shot_{i + 1:03d}.png"
        result.append({
            "index": i + 1, "start": c["t"], "end": c["end"],
            "text": (c.get("data") or {}).get("title") or (c.get("data") or {}).get("heroTitle") or c["label"],
            "caption": cap_plain,
            "scene": c["scene"], "variant": c["variant"],
            "layout": c["scene"], "motion": c["motion"],
            "engine": "chrome-2.5d",
            "path": str(p),
            "url": f"/api/aigc/file/projects/{pid}/storyboard/{p.name}",
        })
    return result
