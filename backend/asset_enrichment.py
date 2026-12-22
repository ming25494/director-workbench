"""Async visual enrichment and first-shot hook classification for media assets."""
from __future__ import annotations

import base64
import json
import re
import shutil
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .config import DATA_DIR
from .media_runtime import run as run_process
from .store import now_iso, store

HOOK_TYPES = ("产品演示", "剧情", "实验对比", "痛点场景", "口播干货", "开箱测评", "福利机制", "混剪快切")
FFMPEG = next((p for p in ("/Users/a11/b/bin/ffmpeg", shutil.which("ffmpeg")) if p and Path(p).is_file()), "")
_POOL = ThreadPoolExecutor(max_workers=2, thread_name_prefix="asset-enrich")
_LOCK = threading.Lock()
_QUEUED: set[str] = set()
_LOW_TITLE = re.compile(r"^(?:v_|vid_|img_|video_|clip_|wx_|douyin_|[0-9a-f-]{8,})", re.I)


def title_is_low_quality(value: str) -> bool:
    title = Path(str(value or "").strip()).stem.strip()
    return not title or title.isdigit() or len(title) < 4 or bool(_LOW_TITLE.match(title))


def infer_hook_type(text: str) -> str:
    value = str(text or "").lower()
    rules = (
        ("福利机制", ("限时", "买一送", "买赠", "优惠", "到手价", "福利", "立减", "下单", "领券")),
        ("实验对比", ("对比", "测试", "实测", "承重", "防水", "密封", "实验", "拉扯", "前后")),
        ("开箱测评", ("开箱", "拆箱", "测评", "种草", "达人上手")),
        ("剧情", ("剧情", "反转", "夫妻", "一家三口", "对话", "冲突", "扮演")),
        ("痛点场景", ("痛点", "异味", "凌乱", "串味", "漏", "尴尬", "烦恼", "失效")),
        ("口播干货", ("口播", "避坑", "科普", "揭秘", "讲解", "你知道吗", "别再")),
        ("产品演示", ("演示", "按压", "开合", "特写", "功能", "卖点", "展示")),
    )
    for category, terms in rules:
        if any(term in value for term in terms):
            return category
    return "混剪快切"


def _extract_visual_evidence(item: dict) -> tuple[list[dict], list[str], str]:
    from .edit_media import media_path, probe

    source = media_path(item)
    if source.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp"):
        return [{"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(source.read_bytes()).decode("ascii")}}], ["静态图片"], ""
    if not FFMPEG:
        return [], [], "FFmpeg 未安装，未抽取画面"
    media = probe(source)
    duration = float(media.get("duration") or item.get("duration") or 0)
    times = sorted(set(min(max(0.05, duration - 0.08), t) for t in (0.5, 1.5, 2.8, duration * .4, duration * .8) if duration > 0))
    frame_dir = DATA_DIR / "temporary_frames" / ("enrich_" + re.sub(r"[^A-Za-z0-9_-]", "_", str(item.get("id") or "asset")))
    frame_dir.mkdir(parents=True, exist_ok=True)
    parts: list[dict] = []
    labels: list[str] = []
    for i, at in enumerate(times[:5], 1):
        frame = frame_dir / ("frame_%02d.jpg" % i)
        proc = run_process([FFMPEG, "-y", "-ss", "%.3f" % at, "-i", str(source), "-frames:v", "1", "-vf", "scale=768:-2", "-q:v", "6", str(frame)], capture_output=True, text=True, timeout=45)
        if proc.returncode or not frame.is_file():
            continue
        labels.append("首镜 0–3 秒关键帧 %.1fs" % at if at <= 3 else "画面参考 %.1fs" % at)
        parts.append({"type": "text", "text": labels[-1]})
        parts.append({"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(frame.read_bytes()).decode("ascii")}})
    transcript = " ".join(str(item.get(key) or "") for key in ("transcript", "subtitleText", "ocrText", "contentSummary") if item.get(key))[:2500]
    return parts, labels, transcript


def _enrich_sync(asset_id: str) -> tuple[bool, dict | str]:
    item = store.get_item("cloud_assets", asset_id)
    if not item:
        return False, "云端素材不存在"
    try:
        image_parts, frame_labels, transcript = _extract_visual_evidence(item)
    except Exception as exc:
        image_parts, frame_labels, transcript = [], [], ""
        item["enrichmentEvidenceError"] = str(exc)[:240]
    source_name = str(item.get("title") or "")
    first_shot_text = "首镜 0–3 秒证据：" + "、".join(frame_labels[:3]) + "。口播/字幕（如有）：" + (transcript[:900] or "未取得转写文本")
    llm_parts = [{"type": "text", "text": (
        "只根据素材首镜 0–3 秒画面及已提供的真实口播/字幕识别视频类型。videoCategory 必须从这 8 类选：" + "、".join(HOOK_TYPES) + "。"
        "同时给出 firstShotHookType、contentSummary、title（10–30字，格式【首镜类型】主体·卖点/场景）、categoryL2、aiTag、tags。"
        "开头产品操作/卖点特写=产品演示；人物情节=剧情；可见实验=实验对比；生活问题=痛点场景；直视镜头讲解=口播干货；开箱上手=开箱测评；价格促销=福利机制；多画面快切=混剪快切。"
        "不确定时选择混剪快切并在 contentSummary 写明证据不足，不编造口播、产品与资质。返回纯 JSON。\n"
        "现有标题：" + source_name + "\n已有标签：" + str(item.get("topicTag") or "") + "\n" + first_shot_text
    )}]
    llm_parts.extend(image_parts)
    from .ai_client import call_llm, resolve_ai_config

    base, key, model, _ = resolve_ai_config(prefer_text_model=False)
    parsed = None
    if base and key and model and image_parts:
        ok, raw, _meta = call_llm("你是媒资画面识别与首镜类型判定模型，只返回 JSON。", llm_parts, prefer_text_model=False, timeout=75, temperature=0.15, max_tokens=900)
        if ok:
            try:
                cleaned = str(raw).strip().strip(chr(96))
                if cleaned.startswith("json"):
                    cleaned = cleaned[4:].strip()
                parsed = json.loads(cleaned[cleaned.find("{"):cleaned.rfind("}") + 1])
            except Exception:
                parsed = None
    if not isinstance(parsed, dict):
        evidence = " ".join((source_name, str(item.get("topicTag") or ""), transcript))
        hook_type = infer_hook_type(evidence)
        parsed = {"firstShotHookType": hook_type, "videoCategory": hook_type, "categoryL2": item.get("categoryL2") or "未细分", "aiTag": item.get("aiTag") or "待标记", "contentSummary": "本地规则回退；" + (transcript[:100] or "未取得画面模型/语音转写结果"), "title": "【%s】%s" % (hook_type, source_name or "视频素材"), "tags": [hook_type]}
        item["enrichmentMode"] = "local_rule_fallback"
    else:
        item["enrichmentMode"] = "multimodal_model"
    hook_type = str(parsed.get("firstShotHookType") or parsed.get("videoCategory") or "混剪快切")
    if hook_type not in HOOK_TYPES:
        hook_type = infer_hook_type(str(parsed.get("contentSummary") or source_name))
    if item.get("categoryLocked"):
        hook_type = str(item.get("videoCategory") or item.get("firstShotHookType") or hook_type)
    else:
        item["firstShotHookType"] = hook_type
        item["videoCategory"] = hook_type
    if parsed.get("categoryL2") and not item.get("categoryL2Locked"):
        item["categoryL2"] = str(parsed["categoryL2"]).strip()[:80]
    item["contentSummary"] = str(parsed.get("contentSummary") or "").strip()[:500]
    item["hookEvidence"] = {"frames": frame_labels[:5], "transcriptAvailable": bool(transcript), "source": item.get("enrichmentMode")}
    if not item.get("titleLocked") and (title_is_low_quality(source_name) or not source_name):
        candidate = str(parsed.get("title") or "").strip()
        if candidate:
            item["title"] = candidate[:120]
    tags = parsed.get("tags")
    if isinstance(tags, list):
        item["topicTag"] = "、".join(str(x).strip() for x in tags[:6] if str(x).strip())
    if parsed.get("aiTag") in ("纯AI视频", "实拍+AI穿插", "纯实拍", "待标记"):
        item["aiTag"] = parsed["aiTag"]
    item["enrichmentStatus"] = "done"
    item["enrichedAt"] = now_iso()
    item["updatedAt"] = now_iso()
    return True, store.upsert_item("cloud_assets", item, prefix="cv")


def _worker(asset_id: str) -> None:
    try:
        item = store.get_item("cloud_assets", asset_id)
        if not item:
            return
        item.update(enrichmentStatus="running", enrichmentStartedAt=now_iso())
        store.upsert_item("cloud_assets", item, prefix="cv")
        ok, result = _enrich_sync(asset_id)
        if not ok:
            item = store.get_item("cloud_assets", asset_id) or item
            item.update(enrichmentStatus="failed", enrichmentError=str(result)[:500], enrichmentFinishedAt=now_iso())
            store.upsert_item("cloud_assets", item, prefix="cv")
    except Exception as exc:
        item = store.get_item("cloud_assets", asset_id)
        if item:
            item.update(enrichmentStatus="failed", enrichmentError=str(exc)[:500], enrichmentFinishedAt=now_iso())
            store.upsert_item("cloud_assets", item, prefix="cv")
    finally:
        with _LOCK:
            _QUEUED.discard(asset_id)


def auto_enrich_asset(asset_id: str, force_reclassify: bool = False) -> dict:
    item = store.get_item("cloud_assets", asset_id)
    if not item:
        raise ValueError("云端素材不存在")
    if item.get("titleLocked") and item.get("categoryLocked") and not force_reclassify:
        return {"ok": True, "queued": False, "status": "locked", "item": item}
    if force_reclassify and item.get("categoryLocked"):
        return {"ok": True, "queued": False, "status": "category_locked", "item": item}
    with _LOCK:
        if asset_id in _QUEUED:
            return {"ok": True, "queued": False, "status": item.get("enrichmentStatus") or "queued", "item": item}
        _QUEUED.add(asset_id)
        item.update(enrichmentStatus="queued", enrichmentError="")
        saved = store.upsert_item("cloud_assets", item, prefix="cv")
        _POOL.submit(_worker, asset_id)
    return {"ok": True, "queued": True, "status": "queued", "item": saved}


def enqueue_assets(asset_ids: list[str], *, missing_only: bool = True, force_reclassify: bool = False) -> dict:
    queued = skipped = 0
    for asset_id in list(dict.fromkeys(str(x) for x in asset_ids if x)):
        item = store.get_item("cloud_assets", asset_id)
        if not item:
            skipped += 1
            continue
        if missing_only and item.get("titleLocked") and item.get("categoryLocked"):
            skipped += 1
            continue
        result = auto_enrich_asset(asset_id, force_reclassify=force_reclassify)
        queued += int(bool(result.get("queued")))
        skipped += int(not result.get("queued"))
    return {"ok": True, "queued": queued, "skipped": skipped, "total": len(asset_ids)}
