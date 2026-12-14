"""rea-video-web (8766) 引擎适配层：HTTP 代理 + 本地 jobs 目录扫描（严格保真）。"""
from __future__ import annotations
import json
import shutil
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from .store import store


def _base_url() -> str:
    return str(store.get_settings().get("reaBaseUrl") or "http://127.0.0.1:8766").rstrip("/")


def _jobs_dir() -> Path:
    return Path(str(store.get_settings().get("reaJobsDir") or "")).expanduser()


def _http_json(method: str, path: str, payload: dict | None = None, timeout: int = 8) -> tuple[int, dict]:
    url = _base_url() + path
    data = None
    headers = {"Accept": "application/json"}
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return resp.status, json.loads(raw) if raw.strip() else {}
    except urllib.error.HTTPError as err:
        raw = err.read().decode("utf-8", errors="replace")
        try:
            body = json.loads(raw)
        except Exception:
            body = {"error": raw or f"HTTP {err.code}"}
        return err.code, body
    except Exception as exc:
        return 503, {"error": f"无法连接 rea-video 引擎 ({_base_url()}): {exc}"}


def probe_env() -> dict:
    status, data = _http_json("GET", "/api/env", timeout=4)
    if status == 200 and isinstance(data, dict):
        data["online"] = True
        data["baseUrl"] = _base_url()
        return data
    return {
        "online": False,
        "baseUrl": _base_url(),
        "jobs_dir": str(_jobs_dir()),
        "error": data.get("error", "引擎离线"),
        "vlm_configured": False,
    }


def _detect_ocr_title(shots: list[dict]) -> str:
    """从首镜真实 OCR title 轨道提取片头标题（仅展示参考，不篡改真实文件名）。"""
    if not shots:
        return ""
    for tr in ((shots[0].get("text") or {}).get("tracks")) or []:
        if tr.get("kind") == "title":
            texts = [str(t).strip() for t in (tr.get("texts") or []) if str(t).strip()]
            if texts:
                return texts[0]
    return ""


def list_all_jobs() -> list[dict]:
    """合并 8766 内存任务与磁盘历史拆片目录，附带真实性状态（VLM/待确认数）。"""
    merged: dict[str, dict] = {}
    meta_map = store.get_all_job_meta()

    jobs_root = _jobs_dir()
    if jobs_root.is_dir():
        for entry in jobs_root.iterdir():
            if not entry.is_dir():
                continue
            job_id = entry.name
            out_dir = entry / "out"
            bd_file = out_dir / "breakdown.json"
            report_file = out_dir / "report.html"
            src_files = [p for p in entry.iterdir() if p.is_file() and p.name.startswith("source.")]
            mtime = bd_file.stat().st_mtime if bd_file.is_file() else entry.stat().st_mtime

            item: dict[str, Any] = {
                "id": job_id,
                "filename": src_files[0].name if src_files else f"{job_id}.mp4",
                "displayName": str((meta_map.get(job_id) or {}).get("displayName") or ""),
                "ocrTitle": "",
                "state": "done" if bd_file.is_file() else "pending",
                "started": mtime,
                "ended": mtime if bd_file.is_file() else None,
                "hasBreakdown": bd_file.is_file(),
                "hasReport": report_file.is_file(),
                "source": "disk",
                "shots": None,
                "duration": None,
                "verdict": "",
                "confidence": None,
                "vlmActive": False,
                "uncertainCount": 0,
                "thumbUrl": "",
            }
            if bd_file.is_file():
                try:
                    bd = json.loads(bd_file.read_text(encoding="utf-8"))
                    src = bd.get("source") or {}
                    summary = bd.get("summary") or {}
                    shots = bd.get("shots") or []
                    item["filename"] = src.get("filename") or src.get("file") or item["filename"]
                    item["ocrTitle"] = _detect_ocr_title(shots)
                    item["duration"] = src.get("duration")
                    item["shots"] = len(shots)
                    item["verdict"] = summary.get("verdict") or summary.get("headline") or ""
                    item["confidence"] = summary.get("confidence")
                    item["vlmActive"] = bool(bd.get("whole_video_vlm")) or any(bool(s.get("vlm")) for s in shots)
                    item["uncertainCount"] = sum(
                        1 for s in shots
                        if bool((s.get("base") or {}).get("uncertain")) or float((s.get("base") or {}).get("confidence") or 0) < 0.7
                    )
                    if shots:
                        first_sheet = (shots[0].get("assets") or {}).get("sheet")
                        if first_sheet:
                            item["thumbUrl"] = f"/api/rea/asset/{job_id}/{first_sheet}"
                except Exception:
                    pass
            merged[job_id] = item

    status, live = _http_json("GET", "/api/jobs", timeout=4)
    if status == 200 and isinstance(live.get("jobs"), list):
        for lj in live["jobs"]:
            jid = lj.get("id")
            if not jid:
                continue
            base = merged.get(jid, {
                "id": jid,
                "displayName": str((meta_map.get(jid) or {}).get("displayName") or ""),
                "ocrTitle": "",
                "hasBreakdown": False,
                "hasReport": False,
                "vlmActive": False,
                "uncertainCount": 0,
            })
            base["filename"] = lj.get("filename") or base.get("filename") or jid
            base["state"] = lj.get("state") or base.get("state") or "pending"
            base["started"] = lj.get("started") or base.get("started") or 0
            base["ended"] = lj.get("ended")
            base["source"] = "live"
            merged[jid] = base

    items = list(merged.values())
    items.sort(key=lambda x: float(x.get("started") or 0), reverse=True)
    return items[:80]


def delete_job(job_id: str) -> tuple[bool, str]:
    """安全删除指定拆片任务（严格限制在 jobs_dir 内，防路径越界）。"""
    if not job_id or "/" in job_id or "\\" in job_id or ".." in job_id:
        return False, "非法任务 ID"
    # 尝试通知 8766 清理内存态（若不在 8766 内存里会 404，忽略）
    _http_json("POST", "/api/delete", {"id": job_id}, timeout=5)
    jobs_root = _jobs_dir().resolve()
    target = (jobs_root / job_id).resolve()
    if jobs_root not in target.parents:
        return False, "路径越界拒绝删除"
    if target.is_dir():
        shutil.rmtree(target, ignore_errors=True)
    store.delete_job_meta(job_id)
    return True, job_id


def proxy_upload(filename: str, raw_bytes: bytes) -> tuple[int, dict]:
    url = _base_url() + "/api/upload"
    req = urllib.request.Request(
        url,
        data=raw_bytes,
        headers={
            "Content-Type": "application/octet-stream",
            "X-Filename": urllib.parse.quote(filename),
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as err:
        raw = err.read().decode("utf-8", errors="replace")
        try:
            return err.code, json.loads(raw)
        except Exception:
            return err.code, {"error": raw or f"HTTP {err.code}"}
    except Exception as exc:
        return 503, {"error": f"上传至 8766 失败: {exc}"}


def proxy_run(job_id: str, opts: dict) -> tuple[int, dict]:
    return _http_json("POST", "/api/run", {"id": job_id, "opts": opts}, timeout=15)


def proxy_cancel(job_id: str) -> tuple[int, dict]:
    return _http_json("POST", f"/api/cancel/{urllib.parse.quote(job_id)}", {}, timeout=8)


def proxy_job_status(job_id: str) -> tuple[int, dict]:
    status, data = _http_json("GET", f"/api/job/{urllib.parse.quote(job_id)}", timeout=6)
    if status == 200:
        return status, data
    bd_file = _jobs_dir() / job_id / "out" / "breakdown.json"
    if bd_file.is_file():
        return 200, {
            "id": job_id,
            "filename": job_id,
            "state": "done",
            "log": ["[历史任务] 已从本地 jobs 目录加载拆片产物"],
            "result": {"out": str(bd_file.parent)},
            "report_url": f"/api/rea/asset/{job_id}/report.html",
            "elapsed": 0,
        }
    return status, data


def resolve_safe_asset(job_id: str, rel_path: str) -> Path | None:
    if not job_id or "/" in job_id or "\\" in job_id or ".." in job_id:
        return None
    base = (_jobs_dir() / job_id / "out").resolve()
    if not base.is_dir():
        return None
    target = (base / rel_path.lstrip("/")).resolve()
    if base != target and base not in target.parents:
        return None
    if not target.is_file():
        return None
    return target


def load_raw_breakdown(job_id: str) -> dict | None:
    path = resolve_safe_asset(job_id, "breakdown.json")
    if not path:
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None
