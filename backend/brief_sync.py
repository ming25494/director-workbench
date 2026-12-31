"""直连 8768 选品与定价工作台：货盘 Brief、保本 ROI 与竞品差评痛点反击对照。

优先 HTTP 读取 8768 只读接口；8768 未响应时只读本地 data/ 目录，零线上写请求。
"""
from __future__ import annotations

import json
import urllib.request
from pathlib import Path
from typing import Any

from .store import now_iso, store

UPSTREAM = "http://127.0.0.1:8768"
UPSTREAM_DATA = Path("/Users/a11/orca/projects/选品与定价工作台/data")
ROLE_LABELS = {
    "traffic": "引流品",
    "hero": "主推品",
    "profit": "利润品",
    "bundle": "凑单品",
}
CATEGORY_HINTS = {
    "保鲜袋": ("保鲜袋", "抽取", "厨房", "保鲜"),
    "除湿袋": ("除湿", "防潮", "衣柜"),
    "咖啡杯": ("咖啡杯", "随行杯", "硅胶", "折叠"),
    "全家桶": ("全家桶", "保鲜袋", "除湿"),
}


def _fetch(path: str, filename: str, modes: list[str] | None = None) -> list[dict[str, Any]]:
    try:
        with urllib.request.urlopen(f"{UPSTREAM}/api/{path}", timeout=3) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            items = data.get("items") if isinstance(data, dict) else data
            if isinstance(items, list):
                if modes is not None:
                    modes.append("http")
                return [x for x in items if isinstance(x, dict)]
    except Exception:
        pass
    local = UPSTREAM_DATA / filename
    if local.is_file():
        try:
            data = json.loads(local.read_text(encoding="utf-8"))
            items = data.get("items") if isinstance(data, dict) else data
            if isinstance(items, list):
                if modes is not None:
                    modes.append("local_readonly")
                return [x for x in items if isinstance(x, dict)]
        except Exception:
            pass
    return []


def _match_competitors(asset: dict, competitors: list[dict]) -> list[dict]:
    text = " ".join(str(asset.get(k) or "") for k in ("name", "selling_point", "category"))
    scored = []
    for cmp in competitors:
        parts = [str(cmp.get("name") or ""), str(cmp.get("category") or ""),
                 str(cmp.get("hero_hook") or ""), " ".join(cmp.get("pain_points") or [])]
        hay = " ".join(parts)
        score = sum(1 for kw in ("保鲜袋", "除湿", "硅胶", "随行杯", "咖啡杯") if kw in text and kw in hay)
        if score:
            scored.append((score, cmp))
    scored.sort(key=lambda pair: pair[0], reverse=True)
    return [c for _, c in scored[:2]]


def _contrast_rows(asset: dict, competitors: list[dict]) -> list[dict]:
    ours = [str(x).strip() for x in (asset.get("selling_points") or []) if str(x).strip()]
    if asset.get("selling_point"):
        ours.insert(0, str(asset["selling_point"]).strip())
    matched = _match_competitors(asset, competitors)
    rows = []
    for cmp in matched:
        pains = [str(x).strip() for x in (cmp.get("pain_points") or []) if str(x).strip()]
        their = [str(x).strip() for x in (cmp.get("selling_points") or []) if str(x).strip()]
        for idx, pain in enumerate(pains[:4]):
            answer = ours[idx % len(ours)] if ours else str(asset.get("selling_point") or "")
            rows.append({
                "competitor": str(cmp.get("name") or ""),
                "painPoint": pain,
                "ourSellingPoint": answer,
                "theirSellingPoint": their[idx % len(their)] if their else "",
            })
    return rows


def _counter_script(asset: dict, rows: list[dict]) -> str:
    if not rows:
        return f"针对「{asset.get('name', '')}」：前3秒抛出「为什么别人用两次就破？」，接实测对比与 {asset.get('selling_point') or '核心卖点'}，尾部用 ¥{asset.get('price', '')} 机制收口。"
    lines = [f"【差评反击 · {asset.get('name', '')}】"]
    for i, r in enumerate(rows[:3], 1):
        lines.append(f"{i}. 对手差评「{r['painPoint']}」→ 我方「{r['ourSellingPoint']}」")
    lines.append(f"保本 ROI {asset.get('breakevenRoi', 2.0)}，前3秒先打痛点反差，中段暴力实测，尾段机制逼单。")
    return "\n".join(lines)


def sync_from_8768(body: dict | None = None) -> dict[str, Any]:
    """把 8768 货盘、真实保本 ROI 与竞品差评对照同步进 8767 产品 Brief。"""
    modes: list[str] = []
    assortment = _fetch("assortment", "assortment.json", modes)
    competitors = _fetch("competitors", "competitors.json")
    pricing = _fetch("pricing/models", "pricing_models.json")
    if not assortment:
        return {"ok": False, "error": "8768 货盘数据不可用（HTTP 与本地只读文件均为空）", "imported": 0, "items": []}

    price_by_name = {}
    for p in pricing:
        nm = str(p.get("product_name") or "").strip()
        metrics = p.get("metrics") or {}
        if nm:
            price_by_name[nm] = {
                "price": float(p.get("target_price") or metrics.get("target_price") or 0),
                "marginRate": float(metrics.get("margin_rate") or 0),
                "breakevenRoi": float(metrics.get("break_even_roi") or 0),
            }

    imported = []
    for ast in assortment:
        name = str(ast.get("name") or "").strip()
        if not name:
            continue
        extra = price_by_name.get(name, {})
        breakeven = float(ast.get("break_even_roi") or extra.get("breakevenRoi") or 2.0)
        margin = float(ast.get("margin_rate") or extra.get("marginRate") or 0.0)
        price = float(ast.get("price") or extra.get("price") or 0.0)
        sp = str(ast.get("selling_point") or "").strip()
        item = {
            "id": "8768_" + str(ast.get("id") or name[:24]),
            "name": name,
            "category": "8768 选品货盘 / " + ROLE_LABELS.get(str(ast.get("role") or ""), "选品"),
            "price": f"¥{price:.2f}" if price else "",
            "targetPrice": price,
            "marginRate": round(margin, 2),
            "breakevenRoi": round(breakeven, 2),
            "role": str(ast.get("role") or ""),
            "roleLabel": ROLE_LABELS.get(str(ast.get("role") or ""), "选品"),
            "assortmentId": str(ast.get("id") or ""),
            "source": "8768 选品与定价工作台",
            "sourceUrl": UPSTREAM,
            "sellingPoints": [sp] if sp else [],
            "painPoints": [],
            "taboos": [],
            "competitorContrast": [],
            "counterScript": "",
            "syncedAt": now_iso(),
        }
        rows = _contrast_rows(item, competitors)
        item["competitorContrast"] = rows
        item["painPoints"] = list(dict.fromkeys(r["painPoint"] for r in rows))
        item["counterScript"] = _counter_script(item, rows)
        if rows:
            item["competitorName"] = rows[0]["competitor"]
        saved = store.upsert_item("products", item, prefix="prod")
        imported.append(saved)

    return {
        "ok": True,
        "mode": "http_8768" if "http" in modes else "local_readonly",
        "source": UPSTREAM,
        "imported": len(imported),
        "competitorCount": len(competitors),
        "pricingModelCount": len(pricing),
        "items": imported,
        "breakevenRoiMap": {x["id"]: x["breakevenRoi"] for x in imported},
    }
