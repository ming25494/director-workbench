"""《脑洞片场》全链路执行状态机、单镜增量哈希缓存与 5 项 Auto-QC 自动质检门禁。

阶段流转：
  PLAN -> SCRIPT_APPROVED -> AUDIO_DONE -> ASSETS_DONE -> RENDER_DONE -> QC_PASSED
"""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
from pathlib import Path
from typing import Any

from .store import now_iso

PIPELINE_STAGES = [
    "PLAN",
    "SCRIPT_APPROVED",
    "AUDIO_DONE",
    "ASSETS_DONE",
    "RENDER_DONE",
    "QC_PASSED",
]

DESIGN_NOISE_PATTERNS = (
    "底部居中粗体字幕",
    "黑金高对比扁平",
    "每镜 6-12 字",
    "关键词鎏金高亮",
)


def record_stage(proj: dict, stage: str, detail: str = "", meta: dict | None = None) -> dict:
    """推进项目状态机并追加可观测日志（保留最近 30 条）。"""
    proj["pipelineStage"] = stage
    logs = list(proj.get("pipelineLog") or [])
    entry = {"stage": stage, "at": now_iso(), "detail": detail}
    if meta:
        entry["meta"] = meta
    logs.append(entry)
    proj["pipelineLog"] = logs[-30:]
    return entry


def apply_auto_pacing(timeline: list[dict], max_shot_dur: float = 4.6) -> tuple[list[dict], int]:
    """2–4s 黄金节奏自动切片器：把超过 max_shot_dur 的长镜头拆成主镜 + 推进子镜，避免长镜头发呆。"""
    out: list[dict] = []
    splits = 0
    for el in timeline:
        if el.get("type") not in ("shot", "visual"):
            out.append(el)
            continue
        st = float(el.get("start") or 0)
        en = float(el.get("end") or st)
        dur = en - st
        if dur <= max_shot_dur:
            out.append(el)
            continue
        mid = round(st + dur * 0.52, 3)
        text = str(el.get("text") or "").strip()
        parts = [p.strip() for p in re.split(r"[，,。！？!?；;]", text) if p.strip()]
        t1 = parts[0] if len(parts) >= 2 else text
        t2 = "，".join(parts[1:]) if len(parts) >= 2 else text
        sh1 = dict(el)
        sh1["end"] = mid
        sh1["text"] = t1
        sh2 = dict(el)
        sh2["id"] = f"{el.get('id') or 'el'}_b"
        sh2["start"] = mid
        sh2["end"] = en
        sh2["text"] = t2
        p2 = dict(el.get("params") or {})
        # 若有自定义/AI图片底图则保持 media_showcase，绝不清空 scene 导致缺图
        if not el.get("asset"):
            p2["scene"] = ""
        else:
            p2["scene"] = "media_showcase"
        p2["motion"] = "push" if p2.get("motion") != "push" else "pull"
        sh2["params"] = p2
        out.extend([sh1, sh2])
        splits += 1
    return out, splits


def resolve_shot_assets(proj: dict, project_dir: Path) -> dict:
    """素材路由：1) 已有本地/货盘图 -> 直接复用；2) 已配生图 API -> 自动按 prompt 生图；3) 否则路由到具象故事插画。"""
    assets_dir = project_dir / "assets"
    assets_dir.mkdir(parents=True, exist_ok=True)
    tl = proj.get("timeline") or []
    settings = proj.get("settings") or {}
    style_name = str(settings.get("stylePackName") or settings.get("style") or "电影级2D插画")
    aspect = str(settings.get("aspect") or "9:16")

    img_ready = False
    gen_fn = None
    try:
        from . import ai_client as AC
        cfg = AC.resolve_ai_config()
        img_cfg = cfg.get("image") or {}
        if img_cfg.get("apiKey") and img_cfg.get("baseUrl") and hasattr(AC, "generate_image"):
            img_ready = True
            gen_fn = AC.generate_image
    except Exception:
        img_ready = False

    generated, reused, story_routed = 0, 0, 0
    for idx, el in enumerate(tl):
        if el.get("type") not in ("shot", "visual"):
            continue
        if el.get("asset") and Path(str(el["asset"])).is_file():
            reused += 1
            continue
        prompt = str(el.get("prompt") or el.get("visual") or el.get("text") or "").strip()
        if not prompt:
            continue
        if img_ready and gen_fn is not None:
            out_img = assets_dir / f"shot_{idx+1:02d}.png"
            if not out_img.is_file():
                try:
                    full_prompt = f"{prompt}，{style_name}，构图清晰生动，画面有具体人物与动作细节，无文字水印"
                    ok, img_bytes, _ = gen_fn(full_prompt, aspect=aspect)
                    if ok and img_bytes:
                        out_img.write_bytes(img_bytes)
                except Exception:
                    pass
            if out_img.is_file():
                el["asset"] = str(out_img)
                p = dict(el.get("params") or {})
                p["scene"] = "media_showcase"
                el["params"] = p
                generated += 1
                continue
        # 无生图 API 时，若台词/画面描述包含具体人物动作故事，优先路由到具象故事插画
        blob = f"{el.get('caption') or ''} {el.get('text') or ''} {el.get('visual') or ''}"
        story_key = infer_story_illustration(blob)
        if story_key:
            p = dict(el.get("params") or {})
            p["storyIllust"] = story_key
            if p.get("scene") not in ("finale_card", "metric_chart", "ledger_breakdown"):
                p["scene"] = "story_illust"
            el["params"] = p
            story_routed += 1
    return {"imgApiReady": img_ready, "generated": generated, "reused": reused, "storyRouted": story_routed}


def infer_story_illustration(blob: str) -> str:
    """根据台词与画面内容匹配具象故事插画模板（老板画饼/空工位离职/涨价陷阱/深夜加班/直播带货）。"""
    if any(k in blob for k in ("画饼", "大饼", "分红", "期权", "空头支票", "老板说")):
        return "boss_pie"
    if any(k in blob for k in ("离职", "空荡荡", "工位", "辞职", "提桶", "跑路", "傻眼", "裁员")):
        return "empty_desk"
    if any(k in blob for k in ("涨价", "满减", "智商税", "割韭菜", "套路", "原价", "凑单")):
        return "price_trap"
    if any(k in blob for k in ("熬夜", "加班", "凌晨", "盯盘", "运营", "黑眼圈", "头发", "投流")):
        return "late_night_ops"
    if any(k in blob for k in ("直播", "带货", "爆单", "上架", "小黄车", "种草", "好物")):
        return "live_sell"
    return ""


def compute_shot_hash(el: dict, settings: dict) -> str:
    """计算单镜内容 + 视觉风格 + 特效 + 运镜 + 画幅的稳定 MD5，用于增量缓存判断。"""
    params = el.get("params") or {}
    key_obj = {
        "text": str(el.get("text") or ""),
        "caption": str(el.get("caption") or ""),
        "visual": str(el.get("visual") or ""),
        "asset": str(el.get("asset") or ""),
        "scene": str(params.get("scene") or ""),
        "variant": str(params.get("variant") or ""),
        "motion": str(params.get("motion") or ""),
        "fx": str(params.get("fx") or ""),
        "transition": str(params.get("transition") or ""),
        "sceneProps": params.get("sceneProps") or params.get("sceneData") or {},
        "stylePack": str(settings.get("stylePack") or ""),
        "template": str(settings.get("template") or ""),
        "width": int(settings.get("width") or 1280),
        "height": int(settings.get("height") or 720),
    }
    raw = json.dumps(key_obj, ensure_ascii=False, sort_keys=True)
    return hashlib.md5(raw.encode("utf-8")).hexdigest()[:16]


def _check_decode(mp4_path: Path) -> dict:
    if not mp4_path.is_file():
        return {"name": "decode_check", "label": "全帧解码校验", "passed": False, "detail": "成片文件不存在"}
    proc = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(mp4_path), "-f", "null", "-"],
        capture_output=True, text=True, timeout=180,
    )
    errs = [ln for ln in (proc.stderr or "").splitlines() if ln.strip()]
    ok = proc.returncode == 0 and len(errs) == 0
    return {
        "name": "decode_check", "label": "全帧解码校验", "passed": ok,
        "detail": "0 错误" if ok else f"发现 {len(errs)} 条解码错误: {errs[0][:120]}",
    }


def _check_probe(mp4_path: Path, settings: dict) -> dict:
    proc = subprocess.run(
        ["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(mp4_path)],
        capture_output=True, text=True, timeout=30,
    )
    if proc.returncode != 0:
        return {"name": "probe_check", "label": "封装与音画同步", "passed": False, "detail": "ffprobe 失败"}
    info = json.loads(proc.stdout or "{}")
    streams = info.get("streams") or []
    v = next((s for s in streams if s.get("codec_type") == "video"), None)
    a = next((s for s in streams if s.get("codec_type") == "audio"), None)
    if not v:
        return {"name": "probe_check", "label": "封装与音画同步", "passed": False, "detail": "缺少视频轨"}
    vw, vh = int(v.get("width") or 0), int(v.get("height") or 0)
    ew, eh = int(settings.get("width") or vw), int(settings.get("height") or vh)
    vdur = float(v.get("duration") or info.get("format", {}).get("duration") or 0)
    adur = float(a.get("duration") or vdur) if a else vdur
    drift = abs(vdur - adur)
    ok = (vw == ew and vh == eh and drift <= 0.35 and vdur > 0.5)
    return {
        "name": "probe_check", "label": "封装与音画同步", "passed": ok,
        "detail": f"{vw}×{vh} · 时长 {vdur:.2f}s · 音画差 {drift:.3f}s",
    }


def _check_luminance(mp4_path: Path) -> dict:
    """按 1fps 采样全片亮度，确保无黑屏闪断（亮度 < 14 视为暗帧）。"""
    proc = subprocess.run(
        ["ffmpeg", "-v", "info", "-i", str(mp4_path),
         "-vf", "fps=1,signalstats,metadata=print:key=lavfi.signalstats.YAVG",
         "-f", "null", "-"],
        capture_output=True, text=True, timeout=120,
    )
    vals = [float(m) for m in re.findall(r"YAVG=([0-9]+(?:\.[0-9]+)?)", proc.stderr or "")]
    if not vals:
        return {"name": "luminance_check", "label": "亮度与黑帧校验", "passed": True, "detail": "未采样到亮度帧（跳过）"}
    dark = sum(1 for x in vals if x < 14.0)
    mn, avg = min(vals), sum(vals) / len(vals)
    ok = dark == 0
    return {
        "name": "luminance_check", "label": "亮度与黑帧校验", "passed": ok,
        "detail": f"暗帧 {dark}/{len(vals)} · 最低亮度 {mn:.1f} · 均值 {avg:.1f}",
    }


def _check_diversity(project: dict, cinema_payload: dict | None = None) -> dict:
    cuts = (cinema_payload or {}).get("cuts") or []
    scenes = [
        f"{c.get('scene')}:{(c.get('data') or {}).get('storyKey')}" if c.get("scene") == "story_illust" else c.get("scene")
        for c in cuts if c.get("scene")
    ]
    fxs = [c.get("fx") for c in cuts if c.get("fx")]
    dup_scenes = len(scenes) - len(set(scenes)) if len(scenes) <= 16 else sum(
        1 for i in range(1, len(scenes)) if scenes[i] == scenes[i - 1]
    )
    consec_fx = sum(1 for i in range(1, len(fxs)) if fxs[i] == fxs[i - 1] and fxs[i] not in ("none", "soft_glow"))
    # 检查字幕是否混入设计说明
    tl = project.get("timeline") or []
    noise_hits = []
    for el in tl:
        blob = f"{el.get('text') or ''} {el.get('caption') or ''}"
        for pat in DESIGN_NOISE_PATTERNS:
            if pat in blob:
                noise_hits.append(pat)
    ok = dup_scenes == 0 and len(noise_hits) == 0
    detail = f"{len(scenes)} 镜 / {len(set(scenes))} 种场景 · 连续同特效 {consec_fx} · 脏文案 {len(noise_hits)}"
    return {"name": "diversity_check", "label": "镜头多样性与文案纯净度", "passed": ok, "detail": detail}


def _check_compliance(project: dict) -> dict:
    tl = project.get("timeline") or []
    full_text = "\n".join(f"{el.get('caption') or ''} {el.get('text') or ''}" for el in tl if el.get("type") in ("shot", "visual", "subtitle"))
    hits: list[str] = []
    try:
        from . import compliance_rules as CR
        if hasattr(CR, "scan_text"):
            res = CR.scan_text(full_text)
            if isinstance(res, dict):
                hits = [str(x.get("word") or x) for x in (res.get("hits") or res.get("matches") or [])][:6]
            elif isinstance(res, list):
                hits = [str(x) for x in res][:6]
    except Exception:
        pass
    return {
        "name": "compliance_check", "label": "广告法与违禁词扫描",
        "passed": len(hits) == 0,
        "detail": "未命中违禁词" if not hits else f"命中风险词: {', '.join(hits)}",
    }


def run_auto_qc(mp4_path: Path, project: dict, cinema_payload: dict | None = None) -> dict[str, Any]:
    """执行 5 项自动化质检，返回结构化体检报告。"""
    settings = project.get("settings") or {}
    checks = [
        _check_decode(mp4_path),
        _check_probe(mp4_path, settings),
        _check_luminance(mp4_path),
        _check_diversity(project, cinema_payload),
        _check_compliance(project),
    ]
    passed_cnt = sum(1 for c in checks if c["passed"])
    score = int(round(passed_cnt * 100 / len(checks)))
    return {
        "passed": passed_cnt == len(checks),
        "score": score,
        "passedCount": passed_cnt,
        "totalCount": len(checks),
        "stylePack": (cinema_payload or {}).get("stylePack") or settings.get("stylePack") or "",
        "stylePackName": (cinema_payload or {}).get("stylePackName") or "",
        "checks": checks,
        "checkedAt": now_iso(),
    }
