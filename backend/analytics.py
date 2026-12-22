"""真实素材聚合统计；缺失指标保持 null，视频类型统一按首镜钩子分类。"""
from __future__ import annotations

import datetime
import time

from .config import DATA_DIR
from .hot_radar import number
from .store import store

CACHE_ROOTS = (DATA_DIR / "media_cache", DATA_DIR / "temporary_frames")
HOOK_TYPES = ("产品演示", "剧情", "实验对比", "痛点场景", "口播干货", "开箱测评", "福利机制", "混剪快切")


def cache_size() -> int:
    return sum(p.stat().st_size for root in CACHE_ROOTS if root.is_dir() for p in root.rglob("*") if p.is_file() and not p.is_symlink())


def clean_cache() -> dict:
    removed = total = 0
    for root in CACHE_ROOTS:
        if not root.is_dir():
            continue
        for path in root.rglob("*"):
            if path.is_file() and not path.is_symlink() and time.time() - path.stat().st_mtime > 86400:
                total += path.stat().st_size
                path.unlink()
                removed += 1
    return {"ok": True, "removed": removed, "freedMB": round(total / 1048576, 2), "message": "仅清理超过 24 小时的媒体下载缓存/临时帧；原始素材、成片、草稿及 JSON 保留。"}


def _first_shot_type(item: dict, viral: dict) -> str:
    explicit = str(item.get("firstShotHookType") or item.get("videoCategory") or viral.get("firstShotHookType") or "").strip()
    aliases = {
        "功能演示": "产品演示", "产品演示": "产品演示", "开箱展示": "开箱测评", "开箱测评": "开箱测评",
        "情景剧情": "剧情", "剧情反转": "剧情", "剧情": "剧情", "痛点对比": "实验对比", "实验测评": "实验对比",
        "实验对比": "实验对比", "真人口播": "口播干货", "干货科普": "口播干货", "口播干货": "口播干货",
        "混剪切片": "混剪快切", "混剪快切": "混剪快切", "福利机制": "福利机制", "痛点场景": "痛点场景",
    }
    if explicit in HOOK_TYPES:
        return explicit
    if explicit in aliases:
        return aliases[explicit]
    shots = item.get("shots") or item.get("shotPrompts") or []
    first = shots[0] if shots and isinstance(shots[0], dict) else {}
    text = " ".join(str(value or "") for value in (
        item.get("title"), item.get("topicTag"), item.get("contentSummary"), viral.get("hookMechanism"),
        first.get("title"), first.get("description"), first.get("role"), first.get("subtitle"), first.get("voiceover"),
    )).lower()
    rules = (
        ("福利机制", ("限时", "买一送", "买赠", "优惠", "券", "到手价", "福利", "立减", "下单")),
        ("实验对比", ("对比", "测试", "实测", "承重", "防水", "密封", "实验", "拉扯", "前后")),
        ("开箱测评", ("开箱", "拆箱", "测评", "种草", "达人上手")),
        ("剧情", ("剧情", "反转", "一家三口", "夫妻", "对话", "冲突", "扮演")),
        ("痛点场景", ("痛点", "异味", "凌乱", "串味", "漏", "尴尬", "烦恼", "失效")),
        ("口播干货", ("口播", "避坑", "科普", "揭秘", "讲解", "你知道吗", "别再")),
        ("产品演示", ("演示", "按压", "开合", "特写", "功能", "卖点", "展示")),
    )
    for hook_type, terms in rules:
        if any(term in text for term in terms):
            return hook_type
    return "混剪快切"


def _date_matches(item: dict, period: str, today: datetime.date) -> bool:
    if period == "all":
        return True
    explicit = str(item.get("period") or "")
    if explicit:
        return explicit == period
    stamp = str(item.get("observedAt") or item.get("createdAt") or item.get("updatedAt") or "")[:10]
    try:
        date = datetime.date.fromisoformat(stamp)
    except ValueError:
        return True  # archived items without dates remain visible and are counted as period-unknown
    days = 7 if period == "7d" else 30
    return today - datetime.timedelta(days=days - 1) <= date <= today


def analytics(category: str = "", period: str = "30d", account_id: str = "", ai_tag: str = "") -> dict:
    today = datetime.date.today()
    datasets = (
        ("cloud", store.list_items("cloud_assets")),
        ("radar", store.list_items("hot_radar")),
        ("reverse", store.list_items("reverse_packs")),
        ("templates", store.list_items("templates")),
    )
    groups: dict[tuple[str, str], dict] = {}
    refs: dict[tuple[str, str], dict] = {}
    seen: set[str] = set()
    source_breakdown = {name: 0 for name, _ in datasets}

    for source_name, rows in datasets:
        for item in rows:
            if account_id and str(item.get("accountId") or "") != str(account_id):
                continue
            if ai_tag and str(item.get("aiTag") or "") != str(ai_tag):
                continue
            if not _date_matches(item, period, today):
                continue
            viral = item.get("viralAnalysis") or {}
            hook_type = _first_shot_type(item, viral)
            if category and category != "全部" and category not in (hook_type, str(item.get("categoryL2") or item.get("subcategory") or "")):
                continue
            raw_formula = str(item.get("reusableFormula") or viral.get("reusableFormula") or item.get("formula") or item.get("name") or "").strip()
            framework = str(item.get("framework") or item.get("formatTag") or item.get("hookType") or item.get("themeCategory") or "首镜钩子")
            formula = raw_formula or (str(item.get("categoryL2") or item.get("subcategory") or item.get("productName") or hook_type) + " · " + framework)
            identity = str(item.get("assetId") or item.get("sourceKey") or item.get("id") or "")
            if not identity:
                identity = "%s:%s:%s" % (source_name, hook_type, formula)
            if identity in seen:
                continue
            seen.add(identity)
            source_breakdown[source_name] += 1
            key = (hook_type, formula)
            row = groups.setdefault(key, {"category": hook_type, "formula": formula, "n": 0, "cost": [], "roi": [], "p3": [], "p5": [], "s": 0, "graded": 0, "periodKnown": 0})
            refs.setdefault(key, item)
            row["n"] += 1
            row["periodKnown"] += int(bool(item.get("period") or item.get("createdAt") or item.get("observedAt")))
            for dest, field in (("cost", "qcCost"), ("roi", "qcRoi"), ("p3", "qcPlay3s"), ("p5", "qcPlay5s")):
                value = number(item.get(field))
                if value is not None:
                    row[dest].append(value)
            grade = str(item.get("grade") or viral.get("grade") or "").upper()
            if grade:
                row["graded"] += 1
                row["s"] += int(grade.startswith("S"))

    category_max: dict[str, float] = {}
    for row in groups.values():
        if row["cost"]:
            category_max[row["category"]] = max(category_max.get(row["category"], 0), sum(row["cost"]) / len(row["cost"]))
    total = sum(row["n"] for row in groups.values())
    result_rows = []
    mean = lambda values: round(sum(values) / len(values), 3) if values else None
    for key, row in groups.items():
        cost, roi, p3, p5 = (mean(row[k]) for k in ("cost", "roi", "p3", "p5"))
        ret = [x * 100 if 0 <= x <= 1 else x for x in (p3, p5) if x is not None]
        components = {
            "cost": (100 * cost / category_max[row["category"]] if cost is not None and category_max.get(row["category"], 0) else None, .3),
            "roi": (max(0, min(100, roi / 5 * 100)) if roi is not None else None, .3),
            "retention": (max(0, min(100, sum(ret) / len(ret))) if ret else None, .2),
            "frequencyAndS": (min(100, row["n"] / max(1, total) * 100 + (row["s"] / row["graded"] * 50 if row["graded"] else 0)), .2),
        }
        valid = [(value, weight) for value, weight in components.values() if value is not None]
        score = round(sum(value * weight for value, weight in valid) / sum(weight for _, weight in valid), 1) if valid else None
        result_rows.append({"category": row["category"], "formula": row["formula"], "samples": row["n"], "sampleShare": round(row["n"] / max(1, total) * 100, 1), "costAvg": cost, "costMax": max(row["cost"]) if row["cost"] else None, "roiAvg": roi, "roi2Share": round(sum(v >= 2 for v in row["roi"]) / len(row["roi"]) * 100, 1) if row["roi"] else None, "play3sAvg": p3, "play5sAvg": p5, "index": score, "components": {k: v for k, (v, _) in components.items()}, "periodKnownSamples": row["periodKnown"]})

    for row in result_rows:
        ref = refs[(row["category"], row["formula"])]
        row["sourceJobId"] = ref.get("jobId") or ref.get("sourceJobId") or ""
        row["categoryL2"] = ref.get("categoryL2") or ref.get("subcategory") or "未细分"
        shots = ref.get("shots") or ref.get("shotPrompts") or []
        row["structure"] = [str(s.get("role") or s.get("purpose") or s.get("description") or "") for s in shots if isinstance(s, dict) and (s.get("role") or s.get("purpose") or s.get("description"))]
        row["sourceAssetId"] = ref.get("id") if ref.get("previewUrl") else ""
    result_rows.sort(key=lambda x: (x["index"] is not None, x["index"] or 0, x["samples"]), reverse=True)
    # 爆款模板消耗论证：只取有真实消耗且排名前 3 的素材模板，并结合保本 ROI 判断达标/待优化
    breakeven_roi = float(store.get_settings().get("breakevenRoi") or 2.0)
    with_cost = [r for r in result_rows if (r.get("costMax") or 0) > 0]
    with_cost.sort(key=lambda x: (x.get("costMax") or 0, x.get("index") or 0), reverse=True)
    result_rows = with_cost[:3]
    for r in result_rows:
        roi_val = r.get("roiAvg")
        r["breakevenRoi"] = breakeven_roi
        if roi_val is None:
            r["roiStatus"] = "待补充ROI"
        elif roi_val >= breakeven_roi:
            r["roiStatus"] = "达标爆款"
        elif roi_val >= breakeven_roi * 0.8:
            r["roiStatus"] = "接近保本（可微调）"
        else:
            r["roiStatus"] = "待优化（低于保本80%）"

    cloud = [x for x in store.list_items("cloud_assets") if (not account_id or str(x.get("accountId") or "") == str(account_id)) and (not ai_tag or str(x.get("aiTag") or "") == str(ai_tag))]
    distribution: dict[str, int] = {}
    category_metrics: dict[str, dict] = {}
    for item in cloud:
        key = _first_shot_type(item, item.get("viralAnalysis") or {})
        distribution[key] = distribution.get(key, 0) + 1
        row = category_metrics.setdefault(key, {"samples": 0, "roiMeasured": 0, "roi2": 0})
        row["samples"] += 1
        roi = number(item.get("qcRoi"))
        if roi is not None:
            row["roiMeasured"] += 1
            row["roi2"] += int(roi >= 2)
    for row in category_metrics.values():
        row["roi2Share"] = round(row["roi2"] / row["roiMeasured"] * 100, 1) if row["roiMeasured"] else None
    cloud_roi = [number(x.get("qcRoi")) for x in cloud if number(x.get("qcRoi")) is not None]
    cloud_p3 = [number(x.get("qcPlay3s")) for x in cloud if number(x.get("qcPlay3s")) is not None]
    cloud_p5 = [number(x.get("qcPlay5s")) for x in cloud if number(x.get("qcPlay5s")) is not None]
    trend = []
    for delta in range(13, -1, -1):
        date = today - datetime.timedelta(days=delta)
        rows_day = [x for x in cloud if str(x.get("createdAt") or "")[:10] == date.isoformat()]
        roi_day = [number(x.get("qcRoi")) for x in rows_day if number(x.get("qcRoi")) is not None]
        cost_day = [number(x.get("qcCost")) for x in rows_day if number(x.get("qcCost")) is not None]
        trend.append({"date": date.isoformat(), "samples": len(rows_day), "roiAvg": mean(roi_day), "cost": round(sum(cost_day), 3) if cost_day else None, "indexAvg": mean([number(x.get("viralIndex") or x.get("index")) for x in rows_day if number(x.get("viralIndex") or x.get("index")) is not None])})
    passed = {"通过", "过审", "已通过", "已过审"}
    reviewed = [x for x in cloud if x.get("reviewStatus") in passed | {"返工", "需返工"}]
    creatives = store.list_items("creative_projects")
    counts = {"cloudAssets": len(cloud), "templates": len(result_rows), "creatives": len(creatives), "products": len(store.list_items("products")), "reviewed": len(reviewed), "approvalRate": round(sum(x.get("reviewStatus") in passed for x in reviewed) / len(reviewed) * 100, 1) if reviewed else None, "roiAvg": mean(cloud_roi), "play3sAvg": mean(cloud_p3), "play5sAvg": mean(cloud_p5), "highIndexTemplates": sum(1 for x in result_rows if x.get("index") is not None and x["index"] >= 80), "allSources": total}
    by_category: dict[str, dict] = {}
    for row in result_rows:
        bucket = by_category.setdefault(row["category"], {"category": row["category"], "samples": 0, "indices": [], "roi": []})
        bucket["samples"] += row["samples"]
        if row["index"] is not None:
            bucket["indices"].extend([row["index"]] * row["samples"])
        if row["roiAvg"] is not None:
            bucket["roi"].extend([row["roiAvg"]] * row["samples"])
    category_templates = [{"category": x["category"], "samples": x["samples"], "indexAvg": mean(x["indices"]), "roiAvg": mean(x["roi"])} for x in by_category.values()]
    category_templates.sort(key=lambda x: x["indexAvg"] or 0, reverse=True)
    return {"ok": True, "categoryTemplates": category_templates, "counts": counts, "sourceBreakdown": source_breakdown, "distribution": distribution, "categoryMetrics": category_metrics, "cacheMB": round(cache_size() / 1048576, 2), "templates": result_rows, "trend": trend, "period": period, "videoCategories": list(HOOK_TYPES), "formula": "视频类型按首镜 0–3 秒钩子归类。消耗/ROI/留存取真实字段；缺项不补造。模板缺公式时按首镜类型 + 主题/形式标签生成聚合名。来源按 cloud/radar/reverse/templates 去重后统计。"}
