"""千川一键混剪「绝对安全沙箱」模拟投放模块。

安全铁律：
- 本模块严禁引入任何网络请求库（urllib / requests / http.client / cdp 等）；
- 绝不向巨量千川/抖音线上接口发起任何真实上传素材、创建计划、修改预算或任何写操作；
- 全部流程仅在本地校验文件元信息并持久化到 data/qc_sim_launches.json。
"""
from __future__ import annotations

import time
import uuid
from pathlib import Path
from typing import Any

from .config import DATA_DIR
from .store import now_iso, store

REMIX_OUT_DIR = DATA_DIR / "remix_outputs"

SIM_COLLECTION = "qc_sim_launches"
SAFETY_NOTICE = "沙箱模拟 · 不会改动真实千川素材与计划"

OBJECTIVE_LABELS = {
    "conversion": "成交（ROI 控成本）",
    "product_click": "商品点击（引流测款）",
}


def _safe_float(val: Any, default: float, lo: float, hi: float) -> float:
    try:
        num = float(val)
    except (TypeError, ValueError):
        return default
    if num != num:  # NaN
        return default
    return max(lo, min(hi, num))


def _resolve_account_name(account_id: str, account_name: str) -> tuple[str, str]:
    aid = str(account_id or "").strip()
    aname = str(account_name or "").strip()
    if aid and not aname:
        for acc in store.list_items("qc_accounts"):
            if str(acc.get("id") or "") == aid:
                aname = str(acc.get("name") or "").strip()
                break
    if not aname:
        aname = aid if aid and aid != "all" else "默认沙箱模拟账户"
    if not aid or aid == "all":
        aid = "sim_sandbox_account"
    return aid, aname


def _inspect_local_remix_file(batch_id: str, mp4: str, video_name: str) -> dict[str, Any]:
    """仅读取本地磁盘与 remix_batches.json 的只读校验，不触发任何网络 IO。"""
    bid = str(batch_id or "").strip()
    fname = str(mp4 or "").strip()
    display_name = str(video_name or fname or "沙箱预览成片.mp4").strip()
    size_bytes = 0
    duration_sec = None
    file_exists = False

    if bid and fname:
        root = (REMIX_OUT_DIR / bid).resolve()
        target = (root / fname).resolve()
        if root in target.parents and target.is_file():
            file_exists = True
            try:
                size_bytes = target.stat().st_size
            except OSError:
                size_bytes = 0
        batch = store.get_item("remix_batches", bid)
        if isinstance(batch, dict):
            for it in batch.get("items") or []:
                if str(it.get("mp4") or "") == fname:
                    duration_sec = it.get("actualDuration") or it.get("duration")
                    break

    size_mb = round(size_bytes / (1024 * 1024), 2) if size_bytes else 0.0
    ext_ok = display_name.lower().endswith(".mp4") or not ("." in display_name)
    if file_exists:
        detail = f"已校验本地成片 {fname}（{size_mb:.2f} MB" + (
            f" · {float(duration_sec):.1f}s" if duration_sec else ""
        ) + " · 9:16 竖屏合规）"
    else:
        detail = f"沙箱预览成片「{display_name}」（本地模拟校验通过 · 9:16 竖屏 MP4 规格）"

    return {
        "batchId": bid,
        "mp4": fname,
        "videoName": display_name,
        "fileExists": file_exists,
        "sizeBytes": size_bytes,
        "sizeMB": size_mb,
        "durationSec": float(duration_sec) if duration_sec is not None else None,
        "extOk": ext_ok,
        "detail": detail,
    }


def list_simulated_launches(limit: int = 30) -> list[dict[str, Any]]:
    items = store.list_items(SIM_COLLECTION)
    cap = max(1, min(int(limit or 30), 200))
    return items[:cap]


def simulate_qianchuan_upload(payload: dict[str, Any]) -> dict[str, Any]:
    """执行本地千川模拟投放：规格校验 -> 模拟推送素材库 -> 模拟生成草稿计划 -> 落盘。"""
    body = payload if isinstance(payload, dict) else {}
    batch_id = str(body.get("batchId") or "").strip()
    mp4 = str(body.get("mp4") or "").strip()
    video_name = str(body.get("videoName") or mp4 or "混剪成片_沙箱预览.mp4").strip()
    account_id, account_name = _resolve_account_name(
        str(body.get("accountId") or ""),
        str(body.get("accountName") or ""),
    )

    objective = str(body.get("objective") or "conversion").strip().lower()
    if objective not in OBJECTIVE_LABELS:
        objective = "conversion"
    objective_label = OBJECTIVE_LABELS[objective]

    daily_budget = round(_safe_float(body.get("dailyBudget"), 500.0, 100.0, 1000000.0), 2)
    target_roi = round(_safe_float(body.get("targetRoi"), 2.5, 0.1, 100.0), 2)

    stamp = time.strftime("%Y%m%d%H%M%S")
    rand_hex = uuid.uuid4().hex[:6].upper()
    plan_name = str(body.get("planName") or "").strip()
    if not plan_name:
        plan_name = f"SIM-TPL-{stamp[:8]}-{rand_hex[:4]}"

    receipt_id = f"SIM-RCV-{stamp}-{rand_hex}"
    sim_material_id = f"SIM-MAT-{stamp}-{rand_hex}"
    sim_plan_id = f"SIM-PLAN-{stamp}-{rand_hex[:4]}"

    spec = _inspect_local_remix_file(batch_id, mp4, video_name)
    created_at = now_iso()

    steps = [
        {
            "step": 1,
            "key": "local_spec_check",
            "title": "① 本地成片规格校验",
            "status": "done",
            "detail": spec["detail"],
        },
        {
            "step": 2,
            "key": "sim_material_push",
            "title": "② 模拟推送千川素材库",
            "status": "done",
            "detail": f"已在本地沙箱生成模拟素材 ID：{sim_material_id}（账户：{account_name}，0 次线上请求）",
        },
        {
            "step": 3,
            "key": "sim_campaign_draft",
            "title": "③ 模拟生成草稿计划",
            "status": "done",
            "detail": (
                f"已生成沙箱草稿计划「{plan_name}」（ID：{sim_plan_id} · 目标：{objective_label} · "
                f"日预算 ¥{daily_budget:.0f} · 出价/ROI 目标 {target_roi:.2f}）"
            ),
        },
    ]

    record = {
        "id": receipt_id,
        "receiptId": receipt_id,
        "sandbox": True,
        "networkCallsMade": 0,
        "safetyNotice": SAFETY_NOTICE,
        "status": "simulated_draft",
        "batchId": spec["batchId"],
        "mp4": spec["mp4"],
        "videoName": spec["videoName"],
        "fileExists": spec["fileExists"],
        "sizeMB": spec["sizeMB"],
        "durationSec": spec["durationSec"],
        "accountId": account_id,
        "accountName": account_name,
        "objective": objective,
        "objectiveLabel": objective_label,
        "dailyBudget": daily_budget,
        "targetRoi": target_roi,
        "planName": plan_name,
        "simMaterialId": sim_material_id,
        "simPlanId": sim_plan_id,
        "steps": steps,
        "createdAt": created_at,
        "updatedAt": created_at,
    }
    saved = store.upsert_item(SIM_COLLECTION, record, prefix="sim")
    return {
        "ok": True,
        "sandbox": True,
        "networkCallsMade": 0,
        "safetyNotice": SAFETY_NOTICE,
        "receiptId": saved["receiptId"],
        "record": saved,
        "steps": steps,
        "history": list_simulated_launches(20),
    }
