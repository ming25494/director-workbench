"""真实素材聚合统计；缺失指标保持 null，视频类型统一按首镜钩子分类。"""
from __future__ import annotations

import datetime
import time

from .config import DATA_DIR
from .hot_radar import number
from .store import _file_lock as store_file_lock, _read_raw as store_read_raw, _write_atomic as store_write_atomic, now_iso, store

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
    p = str(period or "30d").strip().lower()
    explicit = str(item.get("period") or "").strip().lower()
    if explicit:
        return explicit == p
    # 千川同步素材的消耗/ROI 对应同步统计周期，而不是视频上传日期；
    # 因此优先以 qcSyncedAt / updatedAt + qcPeriodKey 判断周期归属。
    qc_key = str(item.get("qcPeriodKey") or "").strip().lower()
    qc_period = str(item.get("qcPeriod") or "")
    is_qc = item.get("vault") == "qianchuan" or bool(qc_key or qc_period or str(item.get("sourceKey") or "").startswith("qc:"))
    days = 7 if p == "7d" else 30
    if is_qc:
        stamp = str(item.get("qcSyncedAt") or item.get("updatedAt") or item.get("observedAt") or item.get("createdAt") or "")[:10]
        try:
            synced_date = datetime.date.fromisoformat(stamp)
        except ValueError:
            synced_date = None
        if qc_key:
            period_ok = (qc_key == "7d") if p == "7d" else (qc_key in ("today", "yesterday", "7d", "14d", "30d", "custom"))
            if period_ok and (synced_date is None or (today - synced_date).days <= 30):
                return True
        elif qc_period:
            if p == "30d" or ("近7天" in qc_period or "今日" in qc_period or "昨日" in qc_period):
                if synced_date is None or (today - synced_date).days <= 30:
                    return True
        if synced_date is not None:
            return today - datetime.timedelta(days=days - 1) <= synced_date <= today
        return True
    stamp = str(item.get("observedAt") or item.get("createdAt") or item.get("updatedAt") or "")[:10]
    try:
        date = datetime.date.fromisoformat(stamp)
    except ValueError:
        return True  # archived items without dates remain visible and are counted as period-unknown
    return today - datetime.timedelta(days=days - 1) <= date <= today


def _dedup_cloud_assets(items: list[dict]) -> list[dict]:
    """按素材号 / sourceKey / 标题+时长去重，保留消耗更高或最新的记录。"""
    dedup_map: dict[str, dict] = {}
    for it in items:
        item_aid = str(it.get("accountId") or "").strip()
        mid = str(it.get("materialId") or "").strip()
        if not mid:
            skey = str(it.get("sourceKey") or "")
            if skey.startswith("qc:"):
                mid = skey.rsplit(":", 1)[-1].strip()
        if mid:
            sig = f"{item_aid}:mid:{mid}"
        elif it.get("sourceKey"):
            sig = f"{item_aid}:sk:{it.get('sourceKey')}"
        elif it.get("id"):
            sig = f"id:{it.get('id')}"
        else:
            sig = f"{item_aid}:td:{str(it.get('title') or '').strip()}|{round(float(it.get('duration') or 0), 1)}"
        prev = dedup_map.get(sig)
        it_cost = float(number(it.get("qcCost")) or number(it.get("cost")) or 0)
        prev_cost = float(number((prev or {}).get("qcCost")) or number((prev or {}).get("cost")) or 0)
        if not prev or it_cost >= prev_cost:
            dedup_map[sig] = it
    return list(dedup_map.values())


def analytics(category: str = "", period: str = "30d", account_id: str = "", ai_tag: str = "", source_scope: str = "qianchuan", breakeven_roi=None, product_id: str = "") -> dict:
    today = datetime.date.today()
    scope = "all" if str(source_scope or "").strip().lower() in ("all", "with_radar", "hot_radar") else "qianchuan"
    raw_cloud_all = _dedup_cloud_assets(store.list_items("cloud_assets"))
    raw_cloud = raw_cloud_all if scope == "all" else [x for x in raw_cloud_all if str(x.get("vault") or "") != "hot_radar"]
    groups: dict[tuple[str, str], dict] = {}
    refs: dict[tuple[str, str], dict] = {}
    matched_cloud: list[dict] = []
    source_breakdown = {"cloud": 0, "paidCloud": 0, "radar": 0, "reverse": 0, "templates": 0}

    for item in raw_cloud:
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
        matched_cloud.append(item)
        source_breakdown["cloud"] += 1
        if str(item.get("vault") or "") == "hot_radar":
            source_breakdown["radar"] += 1

        raw_formula = str(item.get("reusableFormula") or viral.get("reusableFormula") or item.get("formula") or "").strip()
        framework = str(item.get("framework") or item.get("formatTag") or item.get("hookType") or "首镜钩子").strip()
        formula = raw_formula or (hook_type + " · " + framework)
        key = (hook_type, formula)
        row = groups.setdefault(
            key,
            {
                "category": hook_type,
                "formula": formula,
                "n": 0,
                "cost": [],
                "roi": [],
                "p3": [],
                "p5": [],
                "s": 0,
                "graded": 0,
                "periodKnown": 0,
                "assets": [],
            },
        )
        cost_val = number(item.get("qcCost"))
        if cost_val is None:
            cost_val = number(item.get("cost"))
        roi_val = number(item.get("qcRoi"))
        p3_val = number(item.get("qcPlay3s") if item.get("qcPlay3s") is not None else item.get("play3sRate"))
        p5_val = number(item.get("qcPlay5s") if item.get("qcPlay5s") is not None else item.get("play5sRate"))

        # 代表样本优先选本组中消耗最高的素材
        prev_ref = refs.get(key)
        prev_ref_cost = float(number((prev_ref or {}).get("qcCost")) or 0)
        if prev_ref is None or (cost_val or 0) > prev_ref_cost:
            refs[key] = item

        row["n"] += 1
        row["periodKnown"] += int(bool(item.get("qcPeriod") or item.get("qcSyncedAt") or item.get("period") or item.get("createdAt") or item.get("observedAt")))
        if cost_val is not None and cost_val > 0:
            row["cost"].append(cost_val)
            source_breakdown["paidCloud"] += 1
            row["assets"].append({
                "id": str(item.get("id") or ""),
                "materialId": str(item.get("materialId") or ""),
                "title": str(item.get("title") or item.get("id") or ""),
                "qcCost": round(cost_val, 2),
                "qcRoi": round(roi_val, 2) if roi_val is not None and roi_val > 0 else None,
                "accountName": str(item.get("accountName") or ""),
            })
        if roi_val is not None and roi_val > 0:
            row["roi"].append(roi_val)
        if p3_val is not None and p3_val > 0:
            row["p3"].append(p3_val)
        if p5_val is not None and p5_val > 0:
            row["p5"].append(p5_val)
        grade = str(item.get("grade") or viral.get("grade") or "").upper()
        if grade:
            row["graded"] += 1
            row["s"] += int(grade.startswith("S"))

    all_avg_costs = [sum(row["cost"]) / len(row["cost"]) for row in groups.values() if row["cost"]]
    max_avg_cost = max(all_avg_costs) if all_avg_costs else 0.0
    total = sum(row["n"] for row in groups.values())
    total_paid = sum(len(row["cost"]) for row in groups.values())
    result_rows = []
    mean = lambda values: round(sum(values) / len(values), 2) if values else None
    for key, row in groups.items():
        cost_avg = mean(row["cost"])
        cost_total = round(sum(row["cost"]), 2) if row["cost"] else None
        cost_max = round(max(row["cost"]), 2) if row["cost"] else None
        roi, p3, p5 = (mean(row[k]) for k in ("roi", "p3", "p5"))
        ret = [x * 100 if 0 <= x <= 1 else x for x in (p3, p5) if x is not None]
        paid_n = len(row["cost"])
        components = {
            "cost": (round(100 * cost_avg / max_avg_cost, 1) if cost_avg is not None and max_avg_cost > 0 else None, .4),
            "roi": (round(max(0, min(100, roi / 5 * 100)), 1) if roi is not None else None, .3),
            "retention": (round(max(0, min(100, sum(ret) / len(ret))), 1) if ret else None, .15),
            "frequencyAndS": (round(min(100, (paid_n / max(1, total_paid) * 100 if total_paid else row["n"] / max(1, total) * 100) + (row["s"] / row["graded"] * 50 if row["graded"] else 0)), 1), .15),
        }
        valid = [(value, weight) for value, weight in components.values() if value is not None]
        score = round(sum(value * weight for value, weight in valid) / sum(weight for _, weight in valid), 1) if valid else None
        top_assets = sorted(row["assets"], key=lambda a: a["qcCost"], reverse=True)[:3]
        result_rows.append({
            "category": row["category"],
            "formula": row["formula"],
            "samples": row["n"],
            "paidSamples": paid_n,
            "sampleShare": round(paid_n / max(1, total_paid) * 100, 1) if total_paid else round(row["n"] / max(1, total) * 100, 1),
            "costAvg": cost_avg,
            "costTotal": cost_total,
            "costMax": cost_max,
            "roiAvg": roi,
            "roi2Share": round(sum(v >= 2 for v in row["roi"]) / len(row["roi"]) * 100, 1) if row["roi"] else None,
            "play3sAvg": p3,
            "play5sAvg": p5,
            "index": score,
            "components": {k: v for k, (v, _) in components.items()},
            "periodKnownSamples": row["periodKnown"],
            "topAssets": top_assets,
        })

    for row in result_rows:
        ref = refs[(row["category"], row["formula"])]
        row["sourceJobId"] = ref.get("jobId") or ref.get("sourceJobId") or ""
        row["categoryL2"] = ref.get("categoryL2") or ref.get("subcategory") or row["category"]
        shots = ref.get("shots") or ref.get("shotPrompts") or []
        row["structure"] = [str(s.get("role") or s.get("purpose") or s.get("description") or "") for s in shots if isinstance(s, dict) and (s.get("role") or s.get("purpose") or s.get("description"))]
        row["sourceAssetId"] = ref.get("id") if ref.get("previewUrl") else ""

    # 爆款模板认定规则：仅基于「我的素材库」有真实消耗的素材，按模板平均消耗（costAvg）从高到低排序，
    # 仅排名前 3（Top 3）的模板才能认定为爆款模板，并结合保本 ROI 判断达标/待优化。
    product = store.get_item("products", product_id) if product_id else None
    sku_breakeven = number(product.get("breakevenRoi")) if product else None
    if breakeven_roi is not None and number(breakeven_roi) and number(breakeven_roi) > 0:
        breakeven_roi_val = float(number(breakeven_roi))
        breakeven_source = "请求指定"
    elif sku_breakeven and sku_breakeven > 0:
        breakeven_roi_val = float(sku_breakeven)
        breakeven_source = "产品 Brief"
    else:
        breakeven_roi_val = float(store.get_settings().get("breakevenRoi") or 2.0)
        breakeven_source = "全局设置"
    with_cost = [r for r in result_rows if (r.get("costAvg") or 0) > 0 and (r.get("paidSamples") or 0) > 0]
    with_cost.sort(key=lambda x: (x.get("costAvg") or 0, x.get("costTotal") or 0, x.get("index") or 0), reverse=True)
    result_rows = with_cost[:3]
    for rank_idx, r in enumerate(result_rows, 1):
        r["rank"] = rank_idx
        r["isViralTemplate"] = True
        roi_val = r.get("roiAvg")
        r["breakevenRoi"] = breakeven_roi_val
        r["breakevenSource"] = breakeven_source
        r["linkedProductId"] = str(product.get("id") or "") if product else ""
        r["linkedProductName"] = str(product.get("name") or "") if product else ""
        r["roiSafetyMargin"] = round(roi_val / breakeven_roi_val, 2) if roi_val is not None and breakeven_roi_val > 0 else None
        if roi_val is None:
            r["roiStatus"] = "待补充ROI"
        elif roi_val >= breakeven_roi_val:
            r["roiStatus"] = "达标爆款"
        elif roi_val >= breakeven_roi_val * 0.8:
            r["roiStatus"] = "接近保本（可微调）"
        else:
            r["roiStatus"] = "待优化（低于保本80%）"

    cloud = [x for x in raw_cloud if (not account_id or str(x.get("accountId") or "") == str(account_id)) and (not ai_tag or str(x.get("aiTag") or "") == str(ai_tag))]
    distribution: dict[str, int] = {}
    category_metrics: dict[str, dict] = {}
    for item in cloud:
        key = _first_shot_type(item, item.get("viralAnalysis") or {})
        distribution[key] = distribution.get(key, 0) + 1
        row = category_metrics.setdefault(key, {"samples": 0, "paidSamples": 0, "costSum": 0.0, "roiMeasured": 0, "roi2": 0})
        row["samples"] += 1
        c = number(item.get("qcCost"))
        if c is not None and c > 0:
            row["paidSamples"] += 1
            row["costSum"] += c
        roi = number(item.get("qcRoi"))
        if roi is not None and roi > 0:
            row["roiMeasured"] += 1
            row["roi2"] += int(roi >= 2)
    for row in category_metrics.values():
        row["costAvg"] = round(row["costSum"] / row["paidSamples"], 2) if row["paidSamples"] else None
        row["roi2Share"] = round(row["roi2"] / row["roiMeasured"] * 100, 1) if row["roiMeasured"] else None
        del row["costSum"]
    cloud_roi = [number(x.get("qcRoi")) for x in cloud if (number(x.get("qcRoi")) or 0) > 0]
    cloud_cost = [number(x.get("qcCost")) for x in cloud if (number(x.get("qcCost")) or 0) > 0]
    cloud_p3 = [v for x in cloud if (v := number(x.get("qcPlay3s") if x.get("qcPlay3s") is not None else x.get("play3sRate")) or 0) > 0]
    cloud_p5 = [v for x in cloud if (v := number(x.get("qcPlay5s") if x.get("qcPlay5s") is not None else x.get("play5sRate")) or 0) > 0]
    qc_items = [x for x in cloud if x.get("vault") == "qianchuan" or str(x.get("sourceKey") or "").startswith("qc:")]
    latest_sync_at = max((str(x.get("qcSyncedAt") or x.get("updatedAt") or "") for x in qc_items), default="")
    latest_sync_period = next((str(x.get("qcPeriod") or "") for x in sorted(qc_items, key=lambda r: str(r.get("qcSyncedAt") or r.get("updatedAt") or ""), reverse=True) if x.get("qcPeriod")), "")
    trend = []
    for delta in range(13, -1, -1):
        date = today - datetime.timedelta(days=delta)
        rows_day = [x for x in cloud if str(x.get("createdAt") or "")[:10] == date.isoformat()]
        roi_day = [number(x.get("qcRoi")) for x in rows_day if (number(x.get("qcRoi")) or 0) > 0]
        cost_day = [number(x.get("qcCost")) for x in rows_day if (number(x.get("qcCost")) or 0) > 0]
        trend.append({"date": date.isoformat(), "samples": len(rows_day), "roiAvg": mean(roi_day), "cost": round(sum(cost_day), 2) if cost_day else None, "indexAvg": mean([number(x.get("viralIndex") or x.get("index")) for x in rows_day if number(x.get("viralIndex") or x.get("index")) is not None])})
    passed = {"通过", "过审", "已通过", "已过审"}
    reviewed = [x for x in cloud if x.get("reviewStatus") in passed | {"返工", "需返工"}]
    creatives = store.list_items("creative_projects")
    counts = {
        "cloudAssets": len(cloud),
        "paidAssets": len(cloud_cost),
        "costAvg": mean(cloud_cost),
        "templates": len(result_rows),
        "creatives": len(creatives),
        "products": len(store.list_items("products")),
        "reviewed": len(reviewed),
        "approvalRate": round(sum(x.get("reviewStatus") in passed for x in reviewed) / len(reviewed) * 100, 1) if reviewed else None,
        "roiAvg": mean(cloud_roi),
        "play3sAvg": mean(cloud_p3),
        "play5sAvg": mean(cloud_p5),
        "highIndexTemplates": sum(1 for x in result_rows if x.get("index") is not None and x["index"] >= 80),
        "allSources": total,
    }
    by_category: dict[str, dict] = {}
    for row in result_rows:
        bucket = by_category.setdefault(row["category"], {"category": row["category"], "samples": 0, "paidSamples": 0, "indices": [], "roi": [], "costAvg": []})
        bucket["samples"] += row["samples"]
        bucket["paidSamples"] += row.get("paidSamples") or 0
        if row["index"] is not None:
            bucket["indices"].extend([row["index"]] * max(1, row.get("paidSamples") or row["samples"]))
        if row["roiAvg"] is not None:
            bucket["roi"].extend([row["roiAvg"]] * max(1, row.get("paidSamples") or row["samples"]))
        if row["costAvg"] is not None:
            bucket["costAvg"].append(row["costAvg"])
    category_templates = [{"category": x["category"], "samples": x["samples"], "paidSamples": x["paidSamples"], "costAvg": mean(x["costAvg"]), "indexAvg": mean(x["indices"]), "roiAvg": mean(x["roi"])} for x in by_category.values()]
    category_templates.sort(key=lambda x: (x["costAvg"] or 0, x["indexAvg"] or 0), reverse=True)
    return {
        "ok": True,
        "categoryTemplates": category_templates,
        "counts": counts,
        "sourceBreakdown": source_breakdown,
        "distribution": distribution,
        "categoryMetrics": category_metrics,
        "qianchuanSync": {"totalSynced": len(qc_items), "paidSynced": len(cloud_cost), "lastSyncedAt": latest_sync_at, "lastPeriod": latest_sync_period},
        "cacheMB": round(cache_size() / 1048576, 2),
        "templates": result_rows,
        "trend": trend,
        "period": period,
        "sourceScope": scope,
        "breakevenContext": {
            "breakevenRoi": breakeven_roi_val,
            "source": breakeven_source,
            "productId": str(product.get("id") or "") if product else "",
            "productName": str(product.get("name") or "") if product else "",
        },
        "videoCategories": list(HOOK_TYPES),
        "formula": (
            "统计口径：当前包含「千川投放 + 热点素材库」中有真实消耗的素材，按首镜钩子/复刻公式聚合取平均消耗 Top 3（缺项保持 —）。"
            if scope == "all"
            else "统计口径：仅基于「千川投放素材库」有真实消耗的素材按首镜钩子/复刻公式聚合，按平均消耗从高到低取 Top 前 3 认定为爆款模板（不混入外部热点榜数据，缺项保持 —）。"
        ),
    }


def _infer_formula_segments(item: dict) -> str:
    """基于标题、时长与首镜特征生成结构化可复用母公式。"""
    title = str(item.get("title") or "")
    viral = item.get("viralAnalysis") or {}
    hook_type = _first_shot_type(item, viral)
    shots = item.get("shots") or item.get("shotPrompts") or []
    first = shots[0] if shots and isinstance(shots[0], dict) else {}
    first_hint = " ".join(str(first.get(k) or "") for k in ("role", "description", "subtitle", "voiceover", "title"))
    text = (title + " " + first_hint + " " + str(item.get("contentSummary") or "")).lower()
    dur = number(item.get("duration"))
    total = min(24, max(12, int(round(dur)) if dur and 6 <= dur <= 180 else 16))
    head = 3
    tail = 5 if total >= 14 else 3
    mid = max(5, min(12, total - head - tail))

    hook_map = (
        ("痛点反问", ("?", "？", "别再", "为什么", "怎么", "痛点", "不好用", "太薄", "会破", "漏", "异味")),
        ("暴力实测对比", ("实测", "拉扯", "承重", "对比", "防水", "密封", "倒置", "暴力", "测试", "实验")),
        ("福利破价", ("福利", "到手", "立省", "买一送", "优惠", "破价", "限时", "券", "凑单")),
        ("开箱展示", ("开箱", "拆箱", "上手", "种草", "礼盒")),
        ("剧情反差", ("剧情", "反转", "夫妻", "一家", "对话", "冲突")),
    )
    hook = next((name for name, keys in hook_map if any(k in text for k in keys)), hook_type)

    if any(k in text for k in ("拉扯", "承重", "实测", "对比", "防水", "密封", "倒置")):
        mid_label = "暴力拉扯实测"
    elif any(k in text for k in ("单手", "断点", "抽断", "连抽", "按压", "折叠", "一秒")):
        mid_label = "核心手法特写演示"
    elif any(k in text for k in ("场景", "厨房", "衣柜", "卫生间", "收纳")):
        mid_label = "多场景痛点连切"
    elif any(k in text for k in ("开箱", "拆箱", "上手")):
        mid_label = "开箱细节逐项展示"
    else:
        mid_label = "主体卖点强视觉演示"

    if any(k in text for k in ("到手", "折算", "单只", "均价", "立省", "优惠", "买一送", "福利")):
        tail_label = "单只折算锚点"
    elif any(k in text for k in ("防漏", "密封", "售后", "包赔", "破损")):
        tail_label = "品质承诺兜底"
    else:
        tail_label = "利益机制收口逼单"
    return f"[{hook}{head}s] + [{mid_label}{mid}s] + [{tail_label}{tail}s]"


def backfill_formulas(limit: int = 20, account_id: str = "") -> dict:
    """为云端库 Top 消耗且缺母公式的素材批量回填可复用母公式并落盘。"""
    items = store.list_items("cloud_assets")
    cap = max(1, min(int(limit or 20), 50))
    candidates = [
        x for x in items
        if (number(x.get("qcCost")) or 0) > 0
        and not str(x.get("reusableFormula") or (x.get("viralAnalysis") or {}).get("reusableFormula") or "").strip()
        and (not account_id or str(x.get("accountId") or "") == str(account_id))
    ]
    candidates.sort(key=lambda x: (number(x.get("qcCost")) or 0), reverse=True)
    chosen = candidates[:cap]
    updated = []
    with store_file_lock("cloud_assets"):
        current = store_read_raw("cloud_assets", [])
        if not isinstance(current, list):
            current = items
        by_id = {str(x.get("id")): x for x in current if isinstance(x, dict) and x.get("id")}
        for item in chosen:
            formula = _infer_formula_segments(item)
            target = by_id.get(str(item.get("id"))) or item
            target["reusableFormula"] = formula
            target["formulaSource"] = "backfill_rules"
            target["formulaUpdatedAt"] = now_iso()
            if str(item.get("id")) not in by_id:
                current.append(target)
            updated.append({"id": str(item.get("id") or ""), "title": str(item.get("title") or ""), "qcCost": item.get("qcCost"), "reusableFormula": formula})
        store_write_atomic("cloud_assets", current)
    remaining = sum(
        1 for x in candidates[cap:]
    )
    return {"ok": True, "updatedCount": len(updated), "requested": cap, "remainingWithoutFormula": remaining, "items": updated}
