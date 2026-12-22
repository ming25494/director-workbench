"""批量工作流引擎骨架：支持异步队列、灰度试产暂停（先跑2条抽检）、单条失败重试与进度持久化。"""
from __future__ import annotations
import threading
import time
from typing import Any

from .auto_editor import run_auto_edit
from .creative_studio import generate_ai_creative
from .reverse_prompt import generate_storybook_from_job, run_vision_reverse_prompt
from .store import now_iso, store

_LOCK = threading.Lock()
_ACTIVE_THREADS: dict[str, threading.Thread] = {}


def list_batches() -> list[dict]:
    return store.list_items("batch_runs")


def _theme_entries(raw_themes) -> list[dict]:
    """Normalize themes (strings or AI-generated dicts) into {theme,sourceJobId,productId}."""
    entries: list[dict] = []
    for th in (raw_themes or []):
        if isinstance(th, dict):
            theme = str(th.get("theme") or "").strip()
            if not theme:
                continue
            entries.append({
                "theme": theme,
                "sourceJobId": str(th.get("sourceJobId") or "").strip(),
                "productId": str(th.get("productId") or "").strip(),
            })
        else:
            theme = str(th).strip()
            if theme:
                entries.append({"theme": theme, "sourceJobId": "", "productId": ""})
    return entries


def create_batch_run(payload: dict) -> tuple[bool, dict | str]:
    mode = str(payload.get("mode") or "batch_upgrade").strip()
    name = str(payload.get("name") or "").strip()
    source_job_ids = [str(x).strip() for x in (payload.get("sourceJobIds") or []) if str(x).strip()]
    product_ids = [str(x).strip() for x in (payload.get("productIds") or []) if str(x).strip()]
    pairing_mode = str(payload.get("pairingMode") or "product_x_theme").strip()
    pilot_limit = max(0, int(payload.get("pilotLimit") or 0))
    target_duration = str(payload.get("targetDuration") or "").strip()
    creative_direction = str(payload.get("creativeDirection") or "").strip()
    auto_edit = bool(payload.get("autoEdit", False))

    if not source_job_ids:
        return False, "请至少选择 1 条拆片源视频"

    def _item(jid: str, pid: str, theme: str) -> dict:
        p = store.get_item("products", pid) if pid else None
        pname = (p or {}).get("name") or pid or "无产品"
        return {
            "id": f"item_{len(items)+1:03d}",
            "kind": "upgrade",
            "sourceJobId": jid,
            "productId": pid,
            "theme": theme,
            "label": f"{pname[:24]}（源 {jid[-6:]}）",
            "status": "pending",
            "resultId": "",
            "error": "",
            "updatedAt": now_iso(),
        }

    items: list[dict] = []
    if mode == "batch_reverse":
        for jid in source_job_ids:
            items.append({
                "id": f"item_{len(items)+1:03d}",
                "kind": "reverse",
                "sourceJobId": jid,
                "label": f"AI看图反推 + 故事本 · {jid}",
                "status": "pending",
                "resultId": "",
                "error": "",
                "updatedAt": now_iso(),
            })
    else:
        themes = _theme_entries(payload.get("themes"))

        if pairing_mode == "zip":
            # AI 批量生成条目自带 sourceJobId/productId → 直接直通队列
            embedded = [t for t in themes if t["sourceJobId"] or t["productId"]]
            if embedded:
                for t in embedded:
                    jid = t["sourceJobId"] or source_job_ids[0]
                    items.append(_item(jid, t["productId"], t["theme"]))
            elif themes:
                # 否则按行一一配对（源 / 产品 / 选题按行 zip）
                for i in range(max(len(source_job_ids), len(themes))):
                    jid = source_job_ids[i % len(source_job_ids)]
                    pid = product_ids[i % len(product_ids)] if product_ids else ""
                    items.append(_item(jid, pid, themes[i % len(themes)]["theme"]))
            elif product_ids:
                for i, pid in enumerate(product_ids):
                    items.append(_item(source_job_ids[i % len(source_job_ids)], pid, f"{pid} · 爆款升级"))
            else:
                return False, "按行配对请至少填写 1 条选题或勾选 1 个产品"
        else:
            # product_x_theme：产品 × 选题笛卡尔积，不再丢弃 themes[1:]
            if product_ids and themes:
                for jid in source_job_ids:
                    for pid in product_ids:
                        p = store.get_item("products", pid)
                        pname = (p or {}).get("name") or pid
                        for t in themes:
                            items.append(_item(jid, pid, t["theme"]))
            elif product_ids:
                for jid in source_job_ids:
                    for pid in product_ids:
                        p = store.get_item("products", pid)
                        pname = (p or {}).get("name") or pid
                        items.append(_item(jid, pid, f"{pname} · 爆款升级"))
            elif themes:
                for jid in source_job_ids:
                    for t in themes:
                        items.append(_item(jid, "", t["theme"]))
            else:
                return False, "批量爆款升级请至少勾选 1 个产品或填写 1 条选题"

    run = store.upsert_item(
        "batch_runs",
        {
            "name": name or (f"批量反推 ({len(items)}条)" if mode == "batch_reverse" else f"批量爆款升级 ({len(items)}条)"),
            "mode": mode,
            "status": "running",
            "pairingMode": pairing_mode,
            "pilotLimit": pilot_limit,
            "pilotApproved": pilot_limit == 0,
            "targetDuration": target_duration,
            "creativeDirection": creative_direction,
            "autoEdit": auto_edit,
            "items": items,
            "createdAt": now_iso(),
            "updatedAt": now_iso(),
        },
        prefix="batch",
    )
    _spawn_worker(run["id"])
    return True, run


def continue_batch_run(run_id: str) -> tuple[bool, dict | str]:
    run = store.get_item("batch_runs", run_id)
    if not run:
        return False, "批量任务不存在"
    run["pilotApproved"] = True
    run["status"] = "running"
    run["updatedAt"] = now_iso()
    saved = store.upsert_item("batch_runs", run, prefix="batch")
    _spawn_worker(run_id)
    return True, saved


def retry_failed_items(run_id: str) -> tuple[bool, dict | str]:
    run = store.get_item("batch_runs", run_id)
    if not run:
        return False, "批量任务不存在"
    changed = 0
    for it in run.get("items") or []:
        if it.get("status") == "failed":
            it["status"] = "pending"
            it["error"] = ""
            it["updatedAt"] = now_iso()
            changed += 1
    if not changed:
        return False, "没有需要重试的失败项"
    run["status"] = "running"
    run["updatedAt"] = now_iso()
    saved = store.upsert_item("batch_runs", run, prefix="batch")
    _spawn_worker(run_id)
    return True, saved


def _spawn_worker(run_id: str) -> None:
    with _LOCK:
        t = _ACTIVE_THREADS.get(run_id)
        if t and t.is_alive():
            return
        worker = threading.Thread(target=_run_worker, args=(run_id,), daemon=True)
        _ACTIVE_THREADS[run_id] = worker
        worker.start()


def _run_worker(run_id: str) -> None:
    try:
        while True:
            run = store.get_item("batch_runs", run_id)
            if not run:
                return
            items = run.get("items") or []
            done_cnt = sum(1 for x in items if x.get("status") == "done")
            pilot = int(run.get("pilotLimit") or 0)
            if pilot > 0 and not run.get("pilotApproved") and done_cnt >= pilot:
                run["status"] = "paused_pilot"
                run["updatedAt"] = now_iso()
                store.upsert_item("batch_runs", run, prefix="batch")
                return

            nxt = next((x for x in items if x.get("status") == "pending"), None)
            if not nxt:
                has_fail = any(x.get("status") == "failed" for x in items)
                run["status"] = "done_with_errors" if has_fail else "done"
                run["updatedAt"] = now_iso()
                store.upsert_item("batch_runs", run, prefix="batch")
                return

            nxt["status"] = "running"
            nxt["updatedAt"] = now_iso()
            store.upsert_item("batch_runs", run, prefix="batch")

            ok = False
            res: Any = ""
            try:
                if nxt.get("kind") == "reverse":
                    ok, res = run_vision_reverse_prompt(nxt["sourceJobId"])
                    if ok:
                        generate_storybook_from_job(nxt["sourceJobId"])
                        nxt["resultId"] = nxt["sourceJobId"]
                else:
                    prod = store.get_item("products", nxt["productId"]) if nxt.get("productId") else None
                    ok, res = generate_ai_creative(
                        nxt["sourceJobId"],
                        nxt.get("theme") or "",
                        product=prod,
                        creative_direction=run.get("creativeDirection") or "",
                        target_duration=run.get("targetDuration") or "",
                    )
                    if ok and isinstance(res, dict):
                        nxt["resultId"] = str(res.get("id") or "")
                        if run.get("autoEdit") and nxt["resultId"]:
                            run_auto_edit(f"cr:{nxt['resultId']}", aspect="9:16", use_ai_plan=True, use_tts=True)
            except Exception as exc:
                ok = False
                res = str(exc)

            # 重新读取保存最新状态
            run2 = store.get_item("batch_runs", run_id)
            if not run2:
                return
            for x in run2.get("items") or []:
                if x.get("id") == nxt["id"]:
                    x["status"] = "done" if ok else "failed"
                    x["resultId"] = nxt.get("resultId") or ""
                    x["error"] = "" if ok else str(res)[:240]
                    x["updatedAt"] = now_iso()
                    break
            run2["updatedAt"] = now_iso()
            store.upsert_item("batch_runs", run2, prefix="batch")
            time.sleep(0.5)
    finally:
        with _LOCK:
            _ACTIVE_THREADS.pop(run_id, None)
