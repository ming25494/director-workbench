"""Canonical shot library shared by batch remix and fine editing."""
from __future__ import annotations

from pathlib import Path

from .store import store

SLOTS = {"hook", "pain", "demo", "scene", "contrast", "cta"}


def _normalize(item: dict, source_collection: str = "") -> dict:
    row = dict(item)
    row["id"] = str(row.get("id") or "")
    row["mediaKind"] = row.get("mediaKind") or row.get("kind") or "video"
    row["kind"] = row.get("kind") or row["mediaKind"]
    row["slot"] = row.get("slot") if row.get("slot") in SLOTS else "demo"
    row["sourceCollection"] = row.get("sourceCollection") or source_collection or "storyboard_pool"
    ref = str(row.get("sourceRef") or row.get("sourceAssetId") or "")
    origin = store.get_item("cloud_assets", ref) if ref else None
    if not origin and ref:
        origin = store.get_item("post_sources", ref)
    if origin:
        row["sourceAssetId"] = str(origin.get("id") or ref)
        row["sourceFileName"] = row.get("sourceFileName") or origin.get("filename") or origin.get("sourceFilename") or origin.get("title") or Path(str(origin.get("mediaPath") or "")).name
        row["accountId"] = row.get("accountId") or origin.get("accountId") or ""
        row["accountName"] = row.get("accountName") or origin.get("accountName") or ("本地上传" if origin.get("vault") == "local_uploads" else "未归属账户")
    else:
        row["sourceAssetId"] = row.get("sourceAssetId") or ref
        path = str(row.get("mediaPath") or row.get("localPath") or "")
        row["sourceFileName"] = row.get("sourceFileName") or Path(path).name or str(row.get("title") or "来源文件未记录")
        row["accountId"] = row.get("accountId") or ""
        row["accountName"] = row.get("accountName") or str(row.get("source") or "本地上传")
    return row


def ensure_pool() -> int:
    existing = {str(x.get("id")): x for x in store.list_items("storyboard_pool") if x.get("id")}
    deleted_ids = {str(x.get("id")) for x in store.list_items("storyboard_deleted") if x.get("id")}
    sources = [("remix_clips", store.list_items("remix_clips")), ("post_sources", store.list_items("post_sources"))]
    sources.append(("generations", [x for x in store.list_items("generations") if x.get("kind") == "video" and x.get("canvasId")]))
    sources.append(("cloud_assets", [x for x in store.list_items("cloud_assets") if x.get("mediaKind") == "video" and (x.get("assetType") == "画布资产" or x.get("sourceCollection") == "storyboard_pool")]))
    added = 0
    for collection, rows in sources:
        for item in rows:
            if not item.get("id") or (item.get("mediaKind") or item.get("kind") or "video") != "video":
                continue
            item_id = str(item["id"])
            if item_id in deleted_ids:
                continue
            # 临时自动切镜（auto:*）未手动保存时不再自动灌入混剪素材库，防止 24h 自动清理后反复回灌。
            if collection == "remix_clips" and str(item.get("sourceRef") or "").startswith("auto:") and not (item.get("saved") or item.get("savedToLibrary")):
                continue
            normalized = _normalize(item, collection)
            if item_id in existing:
                current = existing[item_id]
                changed = False
                for key in ("sourceFileName", "sourceAssetId", "accountId", "accountName", "sourceCollection"):
                    if not current.get(key) and normalized.get(key):
                        current[key] = normalized[key]
                        changed = True
                if changed:
                    store.upsert_item("storyboard_pool", current, "shot")
                continue
            existing[item_id] = store.upsert_item("storyboard_pool", normalized, "shot")
            added += 1
    return added


def list_pool(slot: str = "", account_id: str = "", source_file: str = "") -> list[dict]:
    ensure_pool()
    rows = store.list_items("storyboard_pool")
    if slot:
        rows = [x for x in rows if x.get("slot") == slot]
    if account_id:
        rows = [x for x in rows if str(x.get("accountId") or x.get("accountName") or "") == account_id]
    if source_file:
        rows = [x for x in rows if str(x.get("sourceFileName") or "") == source_file]
    return rows


def save_pool_item(item: dict) -> dict:
    if not item.get("id"):
        raise ValueError("分镜缺少 ID")
    store.delete_item("storyboard_deleted", str(item["id"]))
    saved = store.upsert_item("storyboard_pool", _normalize(item, str(item.get("sourceCollection") or "storyboard_pool")), "shot")
    try:
        from .compliance_batch import auto_audit_item
        audited = auto_audit_item("storyboard_pool", saved["id"], platform="all")
        if audited:
            return audited
    except Exception:
        pass
    return saved


def delete_pool_item(item_id: str) -> bool:
    sid = str(item_id or "").strip()
    if not sid:
        return False
    d1 = store.delete_item("storyboard_pool", sid)
    d2 = store.delete_item("remix_clips", sid)
    d3 = store.delete_item("post_sources", sid)
    if d1 or d2 or d3:
        store.upsert_item("storyboard_deleted", {"id": sid}, "del")
        return True
    return False
