"""投前四维质检闸门（离线千川投放决策逻辑层）。

四维：广告合规 compliance / 前3秒钩子 hook3s / 9:16 UI 安全区 safeZone / 库内帧哈希去重 dedup。
只做本地规则、本地 FFmpeg 与本地 JSON 读写；零网络请求，不调用任何千川线上写接口。
"""
from __future__ import annotations

import math
import re
import subprocess
from pathlib import Path
from typing import Any

from .config import DATA_DIR
from .edit_media import FFMPEG, media_path, probe
from .media_runtime import run as run_media
from .store import now_iso, store

THUMBS_DIR = DATA_DIR / "media_thumbs"
MAX_REFERENCE_FRAMES = 80
SAFE_X_MAX = 0.85
SAFE_Y_MAX = 0.78
SAFE_Y_RECOMMEND = "68%~75%"

HOOK_KEYWORDS = (
    "别再", "还在", "为什么", "怎么", "居然", "竟然", "没想到", "相差", "对比", "翻车",
    "踩坑", "避坑", "痛点", "试试", "一招", "3秒", "三秒", "只要", "立省", "到手", "福利",
    "买一送", "亏了", "贵了", "不好用", "太薄", "会破", "漏", "异味", "零", "免费",
)

REPLACEMENTS = {
    "国家级": "品质认证级", "最高级": "高阶", "最高": "更高", "最佳": "更优", "最强": "更强",
    "第一": "领先梯队", "唯一": "少有", "首选": "热门选择", "100%": "高比例", "百分百": "高比例",
    "绝对": "更稳妥", "根治": "改善", "治疗": "护理", "秒杀全网": "价格有优势", "全网最低": "限时惠价",
    "零风险": "低风险", "无风险": "低风险", "永久": "持久", "立竿见影": "较快见效", "彻底": "充分",
}


def _clamp(v: float) -> float:
    return round(max(0.0, min(100.0, float(v))), 1)


def _safe_num(v: Any, default: float = 0.0) -> float:
    try:
        x = float(v)
        return x if math.isfinite(x) else default
    except (TypeError, ValueError):
        return default


def _gray_small(path: Path, size: tuple[int, int] = (9, 8)) -> bytes | None:
    """解码任意图片/视频首帧到 9x8 灰度（用于 dHash）。"""
    if not FFMPEG or not path.is_file():
        return None
    w, h = size
    try:
        proc = run_media(
            [FFMPEG, "-v", "error", "-i", str(path), "-frames:v", "1", "-vf", f"scale={w}:{h},format=gray", "-f", "rawvideo", "pipe:1"],
            capture_output=True,
            timeout=25,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return proc.stdout[: w * h] if proc.returncode == 0 and len(proc.stdout) >= w * h else None


def dhash(gray: bytes, width: int = 9) -> int:
    """64-bit 差分感知哈希。"""
    bits = 0
    for y in range(8):
        row = gray[y * width : (y + 1) * width]
        for x in range(8):
            bits = (bits << 1) | (1 if row[x] > row[x + 1] else 0)
    return bits


def _hamming(a: int, b: int) -> int:
    return bin(a ^ b).count("1")


def _frame_hashes(video: Path, count: int = 5) -> list[int]:
    if not FFMPEG or not video.is_file():
        return []
    try:
        dur = float(probe(video).get("duration") or 0.0)
    except Exception:
        dur = 0.0
    out = []
    for idx in range(count):
        t = dur * (idx + 0.5) / count if dur > 0 else 0.0
        try:
            proc = run_media(
                [FFMPEG, "-v", "error", "-ss", f"{t:.3f}", "-i", str(video), "-frames:v", "1",
                 "-vf", "scale=9:8,format=gray", "-f", "rawvideo", "pipe:1"],
                capture_output=True,
                timeout=25,
            )
        except (OSError, subprocess.SubprocessError):
            continue
        if proc.returncode == 0 and len(proc.stdout) >= 72:
            out.append(dhash(proc.stdout[:72]))
    return out


def _reference_hashes() -> list[int]:
    if not THUMBS_DIR.is_dir():
        return []
    files = sorted(p for p in THUMBS_DIR.iterdir() if p.is_file() and p.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp"))
    if not files:
        return []
    step = max(1, len(files) // MAX_REFERENCE_FRAMES)
    hashes = []
    for p in files[::step][:MAX_REFERENCE_FRAMES]:
        g = _gray_small(p)
        if g:
            hashes.append(dhash(g))
    return hashes


def check_compliance(body: dict) -> dict[str, Any]:
    """复用 compliance_rules / compliance_audit 规则库，不另造极限词表。"""
    from .compliance_audit import audit as audit_compliance
    from .compliance_rules import list_rules

    title = str(body.get("title") or "")
    shots = body.get("shots") if isinstance(body.get("shots"), list) else []
    text = str(body.get("text") or "")
    report = audit_compliance({
        "targetType": "script",
        "title": title,
        "text": text,
        "shots": shots,
        "category": str(body.get("category") or ""),
        "productId": str(body.get("productId") or ""),
    })
    findings = report.get("findings") or []
    # 规则库词条位置扫描：给出精确位置与高转化替换建议
    rules = [r for r in list_rules(store.list_items("compliance_rules")) if r.get("enabled", True)]
    segments = [(title, "标题")]
    if text:
        segments.append((text, "正文"))
    for idx, sh in enumerate(shots):
        if isinstance(sh, dict):
            for field, label in (("voiceover", "口播"), ("subtitle", "字幕"), ("overlay", "花字")):
                val = sh.get(field)
                if val:
                    segments.append((str(val), f"镜头{sh.get('index') or idx + 1}{label}"))
    hits = []
    seen = set()
    for seg_text, loc in segments:
        for rule in rules:
            for term in rule.get("terms") or []:
                term = str(term).strip()
                if len(term) < 2 or (term, loc) in seen:
                    continue
                pos = seg_text.find(term)
                if pos < 0:
                    continue
                seen.add((term, loc))
                replacement = next((v for k, v in REPLACEMENTS.items() if k in term), "更稳妥的表达")
                hits.append({
                    "term": term,
                    "position": pos,
                    "location": loc,
                    "severity": str(rule.get("severity") or "medium"),
                    "replacement": f"{term} → {replacement}",
                    "rule": str(rule.get("title") or rule.get("name") or "广告合规规则"),
                })
    high = sum(1 for f in findings if f.get("severity") == "high") + sum(1 for h in hits if h.get("severity") == "high")
    medium = sum(1 for f in findings if f.get("severity") != "high") + max(0, len(hits) - high)
    score = _clamp(100 - high * 22 - medium * 8)
    return {
        "score": score,
        "pass": high == 0 and score >= 75,
        "highCount": high,
        "mediumCount": medium,
        "hits": hits[:20],
        "findings": findings[:20],
        "suggestions": sorted({h["replacement"] for h in hits})[:10],
        "engine": "compliance_rules+compliance_audit",
    }


def _first3s_cuts(body: dict, video: Path | None) -> int:
    if body.get("first3sCuts") is not None:
        return max(0, int(_safe_num(body.get("first3sCuts"))))
    cuts = []
    shots = body.get("shots") if isinstance(body.get("shots"), list) else []
    for sh in shots:
        if isinstance(sh, dict):
            t = _safe_num(sh.get("start") or sh.get("startSec"))
            if 0 < t <= 3.0:
                cuts.append(t)
    if cuts:
        return len(set(round(c, 1) for c in cuts))
    if video:
        try:
            from .camera_motion_analyzer import _detect_cuts
            return sum(1 for c in _detect_cuts(video) if c <= 3.0)
        except Exception:
            pass
    return 0


def check_hook3s(body: dict, video: Path | None) -> dict[str, Any]:
    first_line = str(body.get("hookText") or body.get("firstLine") or "").strip()
    if not first_line:
        shots = body.get("shots") if isinstance(body.get("shots"), list) else []
        for sh in shots:
            if isinstance(sh, dict):
                first_line = str(sh.get("voiceover") or sh.get("subtitle") or sh.get("overlay") or "").strip()
                if first_line:
                    break
    length = len(first_line)
    cuts = _first3s_cuts(body, video)
    issues = []
    score = 100.0
    if cuts < 1:
        score -= 25
        issues.append("前 3.0s 无切镜或明显视觉动作，建议在 0.8~1.5s 插入强反差首镜")
    if not (6 <= length <= 18):
        score -= 20
        issues.append(f"首句文案 {length} 字，未落在 6~18 字黄金阅读区间")
    has_hook = any(k in first_line for k in HOOK_KEYWORDS)
    if not has_hook:
        score -= 20
        issues.append("首句缺少痛点/反差/利益钩子词（如 别再、居然、对比、立省、到手）")
    return {
        "score": _clamp(score),
        "pass": not issues,
        "first3sCuts": cuts,
        "firstLine": first_line,
        "firstLineLength": length,
        "hasHookKeyword": has_hook,
        "issues": issues,
        "suggestion": "前 3 秒至少 1 次切镜 + 6~18 字痛点反问/反差利益句，例：「别再买薄袋子了，装排骨一提就破？」",
    }


def check_safe_zone(body: dict) -> dict[str, Any]:
    zones = body.get("subtitleZones") or body.get("stickers") or []
    if not zones and isinstance(body.get("shots"), list):
        for sh in body["shots"]:
            if isinstance(sh, dict) and any(k in sh for k in ("x", "y", "subtitleX", "subtitleY")):
                zones.append({
                    "x": sh.get("subtitleX", sh.get("x")),
                    "y": sh.get("subtitleY", sh.get("y")),
                    "text": sh.get("subtitle") or sh.get("overlay") or "",
                })
    violations = []
    for idx, z in enumerate(zones):
        if not isinstance(z, dict):
            continue
        x = _safe_num(z.get("x"), 0.5)
        y = _safe_num(z.get("y"), 0.72)
        if x > 1 or y > 1:  # 像素坐标无法直接判定，按归一化处理
            x, y = x / 1080.0, y / 1920.0
        if x > SAFE_X_MAX or y > SAFE_Y_MAX:
            violations.append({
                "index": idx,
                "text": str(z.get("text") or ""),
                "x": round(x, 3),
                "y": round(y, 3),
                "reason": ("越过右侧头像互动栏 X>85%" if x > SAFE_X_MAX else "") + ("越过底部文案商品卡区 Y>78%" if y > SAFE_Y_MAX else ""),
            })
    score = _clamp(100 - len(violations) * 25)
    return {
        "score": score,
        "pass": not violations,
        "violations": violations,
        "safeBounds": {"xMax": SAFE_X_MAX, "yMax": SAFE_Y_MAX, "recommendedY": SAFE_Y_RECOMMEND},
        "suggestion": f"字幕与核心贴纸统一放到 Y={SAFE_Y_RECOMMEND}、X≤80%，避开右侧互动栏与底部商品卡",
    }


def check_dedup(body: dict, video: Path | None) -> dict[str, Any]:
    hashes = _frame_hashes(video) if video else []
    refs = _reference_hashes()
    if not hashes or not refs:
        return {
            "score": 75.0,
            "pass": True,
            "minHamming": None,
            "dedupScore": 75.0,
            "comparedFrames": len(hashes),
            "referenceFrames": len(refs),
            "suggestion": "未检出可比对的本地缓存帧，按保守通过处理；建议开启微裁边/调速/换首镜进一步拉开指纹",
        }
    best = min(_hamming(h, r) for h in hashes for r in refs)
    dedup_score = _clamp(100 - best / 64.0 * 100)
    high_risk = dedup_score < 65
    return {
        "score": dedup_score,
        "pass": not high_risk,
        "dedupScore": dedup_score,
        "minHamming": best,
        "comparedFrames": len(hashes),
        "referenceFrames": len(refs),
        "highHomogeneityRisk": high_risk,
        "suggestion": "建议开启微裁边/1.03x 调速/换首镜" if high_risk else "画面指纹与库内素材区分度良好",
    }


def _resolve_video(body: dict) -> Path | None:
    p = body.get("videoPath")
    if p:
        cand = Path(str(p)).expanduser().resolve()
        if cand.is_file():
            return cand
    batch_id = str(body.get("batchId") or "").strip()
    mp4 = str(body.get("mp4") or "").strip()
    if batch_id and mp4:
        cand = (DATA_DIR / "remix_outputs" / batch_id / mp4).resolve()
        root = (DATA_DIR / "remix_outputs" / batch_id).resolve()
        if root in cand.parents and cand.is_file():
            return cand
    job_id = str(body.get("jobId") or "").strip()
    if job_id:
        try:
            from .rea_adapter import _jobs_dir
            cand = _jobs_dir() / job_id / "source.mp4"
            if cand.is_file():
                return cand
        except Exception:
            pass
    return None


def run_preflight(body: dict | None = None) -> dict[str, Any]:
    """执行四维投前质检，写入 deliveryMeta 并对接本地模拟投放沙箱。"""
    body = body if isinstance(body, dict) else {}
    video = _resolve_video(body)
    compliance = check_compliance(body)
    hook3s = check_hook3s(body, video)
    safe_zone = check_safe_zone(body)
    dedup = check_dedup(body, video)
    weights = (("compliance", 0.30), ("hook3s", 0.25), ("safeZone", 0.20), ("dedup", 0.25))
    dims = {"compliance": compliance, "hook3s": hook3s, "safeZone": safe_zone, "dedup": dedup}
    total = round(sum(dims[k]["score"] * w for k, w in weights), 1)
    ready = bool(total >= 70 and compliance["pass"] and safe_zone["pass"])
    breakeven = _safe_num(body.get("breakevenRoi"), 0.0) or None
    delivery_meta = {
        "sandbox": True,
        "networkCallsMade": 0,
        "qcTotalScore": total,
        "readyToLaunch": ready,
        "passThreshold": 70,
        "dimensions": {k: {"score": v["score"], "pass": v["pass"]} for k, v in dims.items()},
        "breakevenRoi": breakeven,
        "checkedAt": now_iso(),
        "videoPath": str(video) if video else "",
        "batchId": str(body.get("batchId") or ""),
        "mp4": str(body.get("mp4") or ""),
        "retentionStrategy": "锁后段 · 换前3秒" if body.get("declining") else "按母公式整片投放",
        "simLaunchSupported": True,
        "simLaunchEndpoint": "/api/remix/simulate-qianchuan-upload",
    }
    # 写入质检记录，并把 deliveryMeta 回填到对应混剪成片记录（若存在）
    record = store.upsert_item("delivery_qc", {"deliveryMeta": delivery_meta, "details": dims}, prefix="qc")
    batch_id = delivery_meta["batchId"]
    mp4 = delivery_meta["mp4"]
    if batch_id and mp4:
        batch = store.get_item("remix_batches", batch_id)
        if isinstance(batch, dict) and isinstance(batch.get("items"), list):
            changed = False
            for it in batch["items"]:
                if isinstance(it, dict) and str(it.get("mp4") or "") == mp4:
                    it["deliveryMeta"] = delivery_meta
                    changed = True
            if changed:
                store.upsert_item("remix_batches", batch)
    return {
        "ok": True,
        "qcTotalScore": total,
        "readyToLaunch": ready,
        "deliveryMeta": delivery_meta,
        "compliance": compliance,
        "hook3s": hook3s,
        "safeZone": safe_zone,
        "dedup": dedup,
        "recordId": record.get("id"),
    }
