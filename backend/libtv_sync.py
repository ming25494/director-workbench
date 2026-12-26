"""把工作台 AI 创作画布同步到 LibTV（官方 agent-im OpenAPI）。仅使用标准库。"""
from __future__ import annotations

import json
import mimetypes
import re
import shutil
import subprocess
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

from .canvas_studio import _local_media

IM_BASE = "https://im.liblib.tv"
PROJECT_BASE = "https://www.liblib.tv/canvas?projectId="
NODE_NAMES = {
    "source": "内容来源",
    "character": "人物资产",
    "scene": "场景资产",
    "storybook": "AI 故事本",
    "image": "AI 生图",
    "video": "AI 生视频",
}
MAX_UPLOADS = 20
MAX_UPLOAD_BYTES = 100 * 1024 * 1024


class LibTvError(RuntimeError):
    pass


def _api(handler, method: str, path: str, access_key: str, body=None, headers=None, timeout: int = 90) -> dict:
    url = IM_BASE.rstrip("/") + path
    hdrs = {"Authorization": "Bearer " + access_key}
    if headers:
        hdrs.update(headers)
    data = None
    if body is not None:
        if isinstance(body, (bytes, bytearray)):
            data = bytes(body)
        else:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            hdrs.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=data, method=method, headers=hdrs)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            result = json.loads(resp.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", errors="replace") if e.fp else ""
        try:
            detail = json.loads(raw).get("message") or raw
        except Exception:
            detail = raw
        raise LibTvError(f"LibTV 接口返回 {e.code}：{str(detail)[:300]}") from e
    except urllib.error.URLError as e:
        raise LibTvError("连接 LibTV 失败：" + str(e.reason)) from e
    if isinstance(result, dict) and result.get("code") not in (None, 0, "0", 200, "200"):
        raise LibTvError("LibTV 返回错误：" + str(result.get("message") or result.get("msg") or result.get("code"))[:300])
    return result.get("data", result) if isinstance(result, dict) else {}


def _topological(nodes: list, edges: list) -> list:
    by_id = {n.get("id"): n for n in nodes if isinstance(n, dict) and n.get("id")}
    indegree = {k: 0 for k in by_id}
    adj = {k: [] for k in by_id}
    for e in edges:
        if not isinstance(e, dict):
            continue
        a, b = e.get("from"), e.get("to")
        if a in by_id and b in by_id and a != b:
            adj[a].append(b)
            indegree[b] += 1
    order_index = {n.get("id"): i for i, n in enumerate(nodes) if isinstance(n, dict) and n.get("id")}
    queue = sorted([k for k, v in indegree.items() if v == 0], key=lambda k: order_index.get(k, 0))
    ordered = []
    while queue:
        key = queue.pop(0)
        ordered.append(by_id[key])
        for nxt in adj[key]:
            indegree[nxt] -= 1
            if indegree[nxt] == 0:
                queue.append(nxt)
    seen = {n.get("id") for n in ordered}
    ordered.extend(n for n in nodes if isinstance(n, dict) and n.get("id") not in seen)
    return ordered


def build_brief(canvas: dict) -> dict:
    """把画布图转换成 LibTV 可读的结构化brief（节点按依赖顺序排列）。"""
    nodes = canvas.get("nodes") or []
    edges = canvas.get("edges") or []
    by_id = {n.get("id"): n for n in nodes if isinstance(n, dict) and n.get("id")}
    steps = []
    for idx, n in enumerate(_topological(nodes, edges), 1):
        step = {
            "order": idx,
            "id": n.get("id"),
            "type": n.get("type"),
            "typeName": NODE_NAMES.get(n.get("type"), n.get("type") or "节点"),
            "title": str(n.get("title") or ""),
            "prompt": str(n.get("prompt") or ""),
            "aspect": n.get("aspect") or "9:16",
            "outputUrl": str(n.get("outputUrl") or ""),
            "referenceUrl": str(n.get("referenceUrl") or ""),
            "upstream": [e.get("from") for e in edges if isinstance(e, dict) and e.get("to") == n.get("id")],
        }
        steps.append(step)
    return {
        "name": str(canvas.get("name") or "工作台创作画布"),
        "canvasId": canvas.get("id") or "",
        "mode": canvas.get("mode") or "",
        "sourceRef": canvas.get("sourceRef") or "",
        "nodes": steps,
        "edges": [{"from": e.get("from"), "to": e.get("to")} for e in edges if isinstance(e, dict)],
        "projectUrl": "",
    }


def build_message(brief: dict, uploaded: dict) -> str:
    lines = [
        "请把下面这张来自编导工作台的 AI 创作画布同步到 LibTV 无限画布，并按 LibTV 的专业能力继续制作（角色三视图/主体一致性、导演运镜、分镜成片）：",
        f"项目：《{brief['name']}》 · {len(brief['nodes'])} 个节点 · {len(brief['edges'])} 条连线",
    ]
    for s in brief["nodes"]:
        desc = f"{s['order']}. [{s['typeName']}] {s['title'] or s['id']}"
        if s["prompt"]:
            desc += "\n   提示词：" + s["prompt"].replace("\n", " ")[:1200]
        if s["aspect"]:
            desc += f"\n   画幅：{s['aspect']}"
        for key, label in (("referenceUrl", "参考素材"), ("outputUrl", "已生成资产")):
            url = uploaded.get(s.get(key) or "", "") or s.get(key) or ""
            if url:
                desc += f"\n   {label}：{url}"
        if s["upstream"]:
            desc += "\n   上游节点：" + "、".join(str(x) for x in s["upstream"])
        lines.append(desc)
    if brief["edges"]:
        lines.append("连线依赖：" + "；".join(f"{e['from']} → {e['to']}" for e in brief["edges"][:120]))
    return "\n".join(lines)[:24000]


def _upload_file(path, access_key: str, filename: str) -> str:
    mime = mimetypes.guess_type(filename)[0] or "application/octet-stream"
    if not (mime.startswith("image/") or mime.startswith("video/")):
        raise LibTvError("仅支持上传图片或视频：" + filename)
    raw = path.read_bytes()
    if len(raw) > MAX_UPLOAD_BYTES:
        raise LibTvError("单个素材超过 100MB：" + filename)
    boundary = "----WorkbenchLibTv" + uuid.uuid4().hex
    parts = [
        f"--{boundary}\r\n".encode(),
        b'Content-Disposition: form-data; name="accessKey"\r\n\r\n',
        (access_key + "\r\n").encode(),
        f"--{boundary}\r\n".encode(),
        f'Content-Disposition: form-data; name="file"; filename="{filename}"\r\n'.encode(),
        f"Content-Type: {mime}\r\n\r\n".encode(),
        raw,
        b"\r\n",
        f"--{boundary}--\r\n".encode(),
    ]
    data = _api(
        None, "POST", "/openapi/upload", access_key,
        body=b"".join(parts),
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        timeout=120,
    )
    url = str(data.get("url") or "")
    if not url:
        raise LibTvError("LibTV 上传未返回 OSS 地址")
    return url


LIBTV_TYPE = {
    "source": "script",
    "storybook": "script",
    "character": "image",
    "scene": "image",
    "image": "image",
    "video": "video",
}


def build_replication_manifest(canvas: dict) -> dict:
    """生成 1:1 复刻清单：节点类型/标题/提示词/画幅/坐标/连线/分组原样保留。"""
    nodes = canvas.get("nodes") or []
    edges = canvas.get("edges") or []
    by_id = {n.get("id"): n for n in nodes if isinstance(n, dict) and n.get("id")}
    used = set()
    mapped = {}
    steps = []
    for n in _topological(nodes, edges):
        nid = n.get("id")
        base = re.sub(r"[\\/:*?\"<>|\[\]{}]", "_", str(n.get("title") or nid or "节点")).strip()[:60] or "节点"
        name = base
        suffix = 2
        while name in used:
            name = f"{base} #{suffix}"
            suffix += 1
        used.add(name)
        mapped[nid] = name
        steps.append({
            "id": nid,
            "libtvName": name,
            "type": n.get("type"),
            "libtvType": LIBTV_TYPE.get(n.get("type"), "text"),
            "title": str(n.get("title") or ""),
            "prompt": str(n.get("prompt") or ""),
            "aspect": str(n.get("aspect") or "9:16"),
            "x": round(float(n.get("x") or 0)),
            "y": round(float(n.get("y") or 0)),
            "outputUrl": str(n.get("outputUrl") or ""),
            "referenceUrl": str(n.get("referenceUrl") or ""),
        })
    clean_edges = []
    for e in edges:
        if isinstance(e, dict) and e.get("from") in mapped and e.get("to") in mapped:
            clean_edges.append({"from": e["from"], "to": e["to"], "fromName": mapped[e["from"]], "toName": mapped[e["to"]]})
    groups = []
    for g in canvas.get("groups") or []:
        if isinstance(g, dict) and g.get("nodeIds"):
            members = [mapped[i] for i in g["nodeIds"] if i in mapped]
            if len(members) >= 2:
                groups.append({"name": str(g.get("name") or "分组"), "nodeNames": members})
    return {
        "name": str(canvas.get("name") or "工作台创作画布"),
        "canvasId": canvas.get("id") or "",
        "nodes": steps,
        "edges": clean_edges,
        "groups": groups,
        "viewport": canvas.get("viewport") or {},
    }


def build_replication_message(manifest: dict, uploaded: dict) -> str:
    lines = [
        "请在 LibTV 无限画布中 1:1 复刻下面这张编导工作台项目，严格按原节点数量、顺序、展示名、提示词原文、画幅、坐标与连线逐条创建，不要合并节点、不要省略、不要改写提示词：",
        f"项目：《{manifest['name']}》 · {len(manifest['nodes'])} 个节点 · {len(manifest['edges'])} 条连线 · {len(manifest['groups'])} 个分组",
    ]
    for s in manifest["nodes"]:
        desc = f"{s['libtvName']} | 类型 {s['libtvType']} | 坐标 ({s['x']},{s['y']}) | 画幅 {s['aspect']}"
        if s["prompt"]:
            desc += "\n   提示词原文：" + s["prompt"].replace("\n", " ")[:1500]
        for key, label in (("referenceUrl", "参考素材"), ("outputUrl", "已生成资产")):
            url = uploaded.get(s.get(key) or "", "") or s.get(key) or ""
            if url:
                desc += f"\n   {label}：{url}"
        lines.append(desc)
    if manifest["edges"]:
        lines.append("连线（上游 → 下游）：" + "；".join(f"{e['fromName']} → {e['toName']}" for e in manifest["edges"][:200]))
    if manifest["groups"]:
        lines.append("分组：" + "；".join(f"{g['name']}（{', '.join(g['nodeNames'][:12])}）" for g in manifest["groups"][:30]))
    return "\n".join(lines)[:24000]


def _cli(*args: str, timeout: int = 120) -> str:
    proc = subprocess.run(
        ["libtv", *args], capture_output=True, text=True, timeout=timeout, check=False
    )
    if proc.returncode != 0:
        raise LibTvError((proc.stderr or proc.stdout or "libtv CLI 执行失败").strip()[:300])
    return (proc.stdout or "").strip()


def _extract_uuid(text: str) -> str:
    try:
        data = json.loads(text)
        for key in ("uuid", "projectUuid", "project_id", "id"):
            if isinstance(data, dict) and data.get(key):
                return str(data[key])
    except Exception:
        pass
    m = re.search(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}", text)
    return m.group(0) if m else ""


def replicate_via_cli(manifest: dict) -> dict:
    """本机已安装并登录官方 libtv CLI 时，逐节点 1:1 建图（不自动触发生成）。"""
    if not shutil.which("libtv"):
        raise LibTvError("libtv CLI 未安装")
    _cli("account", "info", timeout=30)
    uuid_str = _extract_uuid(_cli("project", "create", manifest["name"], timeout=60))
    if not uuid_str:
        raise LibTvError("libtv project create 未返回画布 UUID")
    uploaded = 0
    skipped = []
    node_failed = 0
    for s in manifest["nodes"]:
        args = ["node", "create", s["libtvName"], "-p", uuid_str, "-t", s["libtvType"]]
        if s["prompt"]:
            args += ["--prompt", s["prompt"][:4000]]
        args += ["--x", str(s["x"]), "--y", str(s["y"])]
        if s["libtvType"] in ("image", "video") and s["aspect"] in ("9:16", "16:9", "1:1"):
            args += ["-s", "ratio=" + s["aspect"]]
        for key in ("referenceUrl", "outputUrl"):
            url = s.get(key) or ""
            if not url:
                continue
            try:
                path = _local_media(url)
                mime = mimetypes.guess_type(path.name)[0] or ""
                if mime.startswith("video/"):
                    continue  # 视频通过 OSS 链接保留在提示词/资产说明中
                _cli("upload", s["libtvName"] + " 素材", "-t", "image", "-f", str(path), "-g", s["libtvName"], timeout=180)
                uploaded += 1
                break
            except Exception as e:
                skipped.append({"node": s["libtvName"], "reason": str(e)[:160]})
        try:
            _cli(*args, timeout=90)
        except LibTvError as e:
            node_failed += 1
            skipped.append({"node": s["libtvName"], "reason": str(e)[:160]})
    edges_done = 0
    for target in {e["toName"] for e in manifest["edges"]}:
        ups = [e["fromName"] for e in manifest["edges"] if e["toName"] == target]
        if not ups:
            continue
        try:
            _cli("node", target, "-p", uuid_str, *[x for u in ups for x in ("--left", u)], timeout=90)
            edges_done += len(ups)
        except LibTvError as e:
            skipped.append({"edgeTo": target, "reason": str(e)[:160]})
    return {
        "ok": True,
        "mode": "cli",
        "projectUuid": uuid_str,
        "sessionId": "",
        "projectUrl": PROJECT_BASE + uuid_str,
        "nodesCreated": len(manifest["nodes"]) - node_failed,
        "edgesCreated": edges_done,
        "uploadedCount": uploaded,
        "skipped": skipped,
        "brief": manifest,
    }


def sync_canvas(access_key: str, canvas: dict, session_id: str = "", extra_message: str = "", mode: str = "replicate") -> dict:
    manifest = build_replication_manifest(canvas)
    if mode == "replicate":
        try:
            return replicate_via_cli(manifest)
        except LibTvError:
            pass  # 未安装 CLI 或未登录时，走官方 Agent OpenAPI 1:1 复刻
        access_key = str(access_key or "").strip()
        if not access_key:
            raise LibTvError("请先配置 LibTV Access Key（或安装并登录 libtv CLI 以精确逐节点复刻）")
        urls = []
        for s in manifest["nodes"]:
            for key in ("referenceUrl", "outputUrl"):
                u = s.get(key)
                if u and u not in urls:
                    urls.append(u)
        uploaded, skipped = {}, []
        for url in urls[:MAX_UPLOADS]:
            try:
                uploaded[url] = _upload_file(_local_media(url), access_key, Path(urllib.parse.unquote(urllib.parse.urlparse(url).path)).name)
            except Exception as e:
                skipped.append({"url": url[:160], "reason": str(e)[:160]})
        message = build_replication_message(manifest, uploaded)
        if extra_message.strip():
            message = extra_message.strip() + "\n\n" + message
        body = {"message": message}
        if session_id.strip():
            body["sessionId"] = session_id.strip()
        data = _api(None, "POST", "/openapi/session", access_key, body=body, timeout=90)
        project_uuid = str(data.get("projectUuid") or "")
        session_id = str(data.get("sessionId") or "")
        if not session_id:
            raise LibTvError("LibTV 未返回 sessionId")
        return {
            "ok": True,
            "mode": "agent",
            "projectUuid": project_uuid,
            "sessionId": session_id,
            "projectUrl": (PROJECT_BASE + project_uuid) if project_uuid else "",
            "nodesCreated": len(manifest["nodes"]),
            "edgesCreated": len(manifest["edges"]),
            "uploadedCount": len(uploaded),
            "skipped": skipped,
            "brief": manifest,
        }
    access_key = str(access_key or "").strip()
    if not access_key:
        raise LibTvError("请先配置 LibTV Access Key")
    brief = build_brief(canvas)
    urls = []
    for s in brief["nodes"]:
        for key in ("referenceUrl", "outputUrl"):
            u = s.get(key)
            if u and u not in urls:
                urls.append(u)
    uploaded, skipped = {}, []
    for url in urls[:MAX_UPLOADS]:
        try:
            path = _local_media(url)
            uploaded[url] = _upload_file(path, access_key, path.name)
        except Exception as e:
            skipped.append({"url": url[:160], "reason": str(e)[:160]})
    message = build_message(brief, uploaded)
    if extra_message.strip():
        message = extra_message.strip() + "\n\n" + message
    body = {"message": message}
    if session_id.strip():
        body["sessionId"] = session_id.strip()
    data = _api(None, "POST", "/openapi/session", access_key, body=body, timeout=90)
    project_uuid = str(data.get("projectUuid") or "")
    session_id = str(data.get("sessionId") or "")
    if not session_id:
        raise LibTvError("LibTV 未返回 sessionId")
    return {
        "ok": True,
        "mode": "agent-brief",
        "projectUuid": project_uuid,
        "sessionId": session_id,
        "projectUrl": (PROJECT_BASE + project_uuid) if project_uuid else "",
        "uploadedCount": len(uploaded),
        "skipped": skipped,
        "brief": brief,
    }


def query_session(access_key: str, session_id: str, after_seq: int = 0) -> dict:
    path = "/openapi/session/" + urllib.parse.quote(session_id, safe="")
    if int(after_seq or 0) > 0:
        path += "?afterSeq=" + str(int(after_seq))
    return _api(None, "GET", path, access_key)
