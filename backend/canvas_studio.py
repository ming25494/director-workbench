"""多项目资产画布：校验、参考图传递、作品记录与下游出口。仅使用标准库。"""
from __future__ import annotations
import hashlib
import base64
import json
import math
import re
import threading
import urllib.parse
import urllib.request
from pathlib import Path

from .ai_client import generate_image
from .config import CLOUD_VAULT_DIR, GENERATED_IMAGES_DIR, GENERATED_VIDEOS_DIR
from .store import make_id, now_iso, store

TYPES = {"source", "character", "scene", "storybook", "image", "video"}
_LOCK = threading.RLock()
_RUNNING = set()


def validate_graph(body: dict, canvas_id: str) -> dict:
    if not isinstance(body, dict):
        raise ValueError("画布必须为对象")
    nodes, edges = body.get("nodes", []), body.get("edges", [])
    if not isinstance(nodes, list) or not isinstance(edges, list) or len(nodes) > 300 or len(edges) > 2000:
        raise ValueError("画布最多支持 300 个节点、2000 条连线")
    ids = set()
    for n in nodes:
        if not isinstance(n, dict) or not re.fullmatch(r"[\w-]{1,100}", str(n.get("id", ""))):
            raise ValueError("节点 ID 无效")
        if n["id"] in ids or n.get("type") not in TYPES:
            raise ValueError("节点重复或类型无效")
        ids.add(n["id"])
        for key in ("x", "y"):
            value = float(n.get(key, 0))
            if not math.isfinite(value) or abs(value) > 100000:
                raise ValueError("节点坐标无效")
        if n.get("aspect", "9:16") not in ("9:16", "16:9", "1:1"):
            raise ValueError("节点画幅无效")
    indegree = dict.fromkeys(ids, 0)
    adj = {i: [] for i in ids}
    seen = set()
    for e in edges:
        if not isinstance(e, dict) or e.get("from") not in ids or e.get("to") not in ids:
            raise ValueError("连线引用了不存在的节点")
        pair = (e["from"], e["to"])
        if pair in seen or pair[0] == pair[1]:
            raise ValueError("连线重复或连接自身")
        seen.add(pair)
        adj[pair[0]].append(pair[1])
        indegree[pair[1]] += 1
    queue = [k for k, v in indegree.items() if v == 0]
    count = 0
    while queue:
        key = queue.pop(0)
        count += 1
        for target in adj[key]:
            indegree[target] -= 1
            if indegree[target] == 0:
                queue.append(target)
    if count != len(ids):
        raise ValueError("连线形成环路，请先断开回路")
    groups = body.get("groups", [])
    if not isinstance(groups, list) or len(groups) > 300:
        raise ValueError("分组数据无效")
    clean_groups = []
    for group in groups:
        if not isinstance(group, dict):
            continue
        group_id = str(group.get("id") or "")
        if not re.fullmatch(r"[\w-]{1,100}", group_id):
            continue
        members = group.get("nodeIds", [])
        if not isinstance(members, list):
            continue
        members = list(dict.fromkeys(str(member) for member in members if str(member) in ids))
        if len(members) >= 2:
            clean_groups.append({"id": group_id, "name": str(group.get("name") or "分组")[:80], "nodeIds": members})
    vp = body.get("viewport") or {"x": 30, "y": 30, "zoom": 1}
    if not isinstance(vp, dict) or any(not math.isfinite(float(vp.get(k, 0))) for k in ("x", "y", "zoom")):
        raise ValueError("视口参数无效")
    vp = {"x": float(vp.get("x", 30)), "y": float(vp.get("y", 30)), "zoom": max(.15, min(2.5, float(vp.get("zoom", 1))))}
    mode = "upgrade" if body.get("mode") == "upgrade" else "replicate"
    source_ref = str(body.get("sourceRef") or "")[:500]
    project_type = str(body.get("projectType") or (mode if source_ref else "custom"))
    if project_type not in ("replicate", "upgrade", "custom"):
        project_type = mode if source_ref else "custom"
    bound_source_id = str(body.get("boundSourceId") or "")[:600]
    return {"id": canvas_id, "name": str(body.get("name") or "未命名画布")[:120],
            "mode": mode, "projectType": project_type, "boundSourceId": bound_source_id,
            "sourceRef": source_ref, "nodes": nodes, "edges": edges, "groups": clean_groups, "viewport": vp}


STAGE_TYPES={1:{'character','scene'},2:{'storybook'},3:{'image'},4:{'video'}}

def invalidate_downstream(graph,seeds,include_seeds=False):
    affected=set(seeds) if include_seeds else set()
    pending=list(seeds);seen=set()
    while pending:
        node_id=pending.pop()
        if node_id in seen:continue
        seen.add(node_id)
        for edge in graph.get('edges',[]):
            if edge['from']==node_id:affected.add(edge['to']);pending.append(edge['to'])
    for node in graph.get('nodes',[]):
        if node['id'] in affected and node.get('outputUrl') and node.get('type')!='source':node['status']='stale';node['error']='上游资产已调整，请重抽或上传确认新素材'

def invalidate_changed_nodes(old,graph):
    previous={n['id']:n for n in old.get('nodes',[])}
    semantic=('prompt','model','aspect','duration','referenceUrl')
    changed={n['id'] for n in graph.get('nodes',[]) if n['id'] in previous and any(n.get(k)!=previous[n['id']].get(k) for k in semantic)}
    if old.get('sourceRef')!=graph.get('sourceRef') or old.get('mode','replicate')!=graph.get('mode','replicate'):changed.update(previous)
    old_edges={(e['from'],e['to']) for e in old.get('edges',[])};new_edges={(e['from'],e['to']) for e in graph.get('edges',[])}
    changed.update(to for _,to in old_edges^new_edges)
    invalidate_downstream(graph,changed,True)


def stage_of(node):
    return next((i for i,types in STAGE_TYPES.items() if node.get('type') in types),0)

def stage_fingerprint(graph,stage):
    nodes=[{k:n.get(k) for k in ('id','type','prompt','referenceUrl','outputUrl','model','aspect','duration')} for n in graph.get('nodes',[]) if 0<stage_of(n)<=stage]
    value={'mode':graph.get('mode','replicate'),'sourceRef':graph.get('sourceRef',''),'nodes':nodes,'edges':graph.get('edges',[])}
    return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=False).encode()).hexdigest()

def current_stage(graph):
    approved=graph.get('stageApprovals') or {}
    for i in range(1,5):
        if approved.get(str(i))!=stage_fingerprint(graph,i): return i
    return 4

def confirm_stage(canvas_id,stage):
    if stage not in (1,2,3,4): raise ValueError('阶段需为 1–4')
    with _LOCK:
        if any(k[0]==canvas_id for k in _RUNNING): raise ValueError('请等待当前生成结束')
        graph=get_canvas(canvas_id)
        if stage!=current_stage(graph): raise ValueError('请先确认前一阶段')
        nodes=[n for n in graph['nodes'] if stage_of(n)==stage]
        if any(n.get('status')!='done' or not n.get('outputUrl') for n in nodes): raise ValueError('该阶段仍有未完成节点，请生成或上传替换')
        graph.setdefault('stageApprovals',{})[str(stage)]=stage_fingerprint(graph,stage)
        return store.upsert_item('canvas_graphs',graph,prefix='cvs')


def get_canvas(canvas_id: str) -> dict:
    graph = store.get_item("canvas_graphs", canvas_id)
    if not graph and canvas_id == "default":
        return {"id": "default", "name": "默认画布", "sourceRef": "", "nodes": [], "edges": [], "viewport": {"x": 30, "y": 30, "zoom": 1}}
    if not graph:
        raise LookupError("画布项目不存在")
    return graph


def save_canvas(body: dict, canvas_id: str) -> dict:
    graph = validate_graph(body, canvas_id)
    with _LOCK:
        if any(k[0] == canvas_id for k in _RUNNING):
            raise ValueError("画布正在生成资产，请等待当前节点完成后保存")
        old=store.get_item('canvas_graphs',canvas_id) or {}
        invalidate_changed_nodes(old,graph)
        approvals=old.get('stageApprovals') or {}
        graph['stageApprovals']={k:v for k,v in approvals.items() if v==stage_fingerprint(graph,int(k))}
        return store.upsert_item("canvas_graphs", graph, prefix="cvs")


def _local_media(url: str) -> Path:
    parts = urllib.parse.urlparse(url)
    if parts.scheme or parts.netloc:
        from .edit_media import media_path
        return media_path({'url':url,'kind':'image'})
    path = urllib.parse.unquote(parts.path)
    roots = {"/api/generated-image/": GENERATED_IMAGES_DIR, "/api/generated-video/": GENERATED_VIDEOS_DIR, "/api/cloud/file/": CLOUD_VAULT_DIR}
    for prefix, root in roots.items():
        if path.startswith(prefix):
            target = (root / path[len(prefix):]).resolve()
            if root.resolve() in target.parents and target.is_file():
                return target
    raise ValueError("资产文件不存在")


def _image_data(url: str) -> tuple[str, bytes]:
    path = _local_media(url)
    data = path.read_bytes()
    if len(data) > 20 * 1024 * 1024:
        raise ValueError("参考图超过 20MB")
    if data.startswith(b'\x89PNG\r\n\x1a\n'): mime = "image/png"
    elif data.startswith(b'\xff\xd8\xff'): mime = "image/jpeg"
    elif data.startswith(b'RIFF') and data[8:12] == b'WEBP': mime = "image/webp"
    else: raise ValueError("仅支持 PNG / JPEG / WebP 参考图")
    return mime, data


def upstream(graph: dict, node_id: str) -> list[dict]:
    mapping = {n["id"]: n for n in graph["nodes"]}
    visited, result = set(), []
    def visit(key):
        for e in graph["edges"]:
            if e["to"] == key and e["from"] not in visited:
                visited.add(e["from"])
                visit(e["from"])
                result.append(mapping[e["from"]])
    visit(node_id)
    return result


def run_node(canvas_id: str, node_id: str, stage_run=False) -> dict:
    key = (canvas_id, node_id)
    with _LOCK:
        if any(k[0] == canvas_id for k in _RUNNING):
            raise ValueError("该画布已有正在执行的节点")
        graph = get_canvas(canvas_id)
        node = next((n for n in graph["nodes"] if n["id"] == node_id), None)
        if not node: raise LookupError("节点不存在")
        if stage_run and stage_of(node)!=current_stage(graph): raise ValueError('请先确认前一阶段后再运行')
        changed=stage_of(node)
        graph['stageApprovals']={k:v for k,v in (graph.get('stageApprovals') or {}).items() if int(k)<changed}
        _RUNNING.add(key)
    try:
        if node["type"] == "source":
            node.update(status="done", error="")
        else:
            ancestors = upstream(graph, node_id)
            context = [f"[{n.get('title', n['type'])}] {n.get('prompt', '')}" for n in ancestors if n.get("prompt")]
            prompt = "\n\n".join(context + [str(node.get("prompt") or "")]).strip()
            if not prompt: raise ValueError("请填写提示词或连入上游节点")
            from .compliance_audit import audit
            prompt_review = audit({"targetType": "prompt", "category": graph.get("category") or "", "text": prompt})
            if prompt_review["counts"]["high"]:
                node.update(status="error", error="提示词预筛命中高风险项：" + "、".join(x["quote"] for x in prompt_review["findings"] if x["severity"] == "high")[:220])
                store.upsert_item("canvas_graphs", graph, prefix="cvs")
                raise ValueError(node["error"])
            refs = list(dict.fromkeys(n["outputUrl"] for n in ancestors if n.get("outputKind") == "image" and n.get("outputUrl")))
            if node.get("referenceUrl"): refs.append(node["referenceUrl"])
            node.update(status="running", error="")
            store.upsert_item("canvas_graphs", graph, prefix="cvs")
            settings = store.get_settings()
            if node["type"] == "video":
                direct=[n for n in ancestors if any(e["from"]==n["id"] and e["to"]==node_id for e in graph["edges"])]
                first=next((n["outputUrl"] for n in reversed(direct) if n.get("outputKind")=="image" and n.get("outputUrl")),node.get("referenceUrl",""))
                if not first: raise ValueError("首帧生视频需先生成并连入上游图片")
                mime,raw=_image_data(first)
                image_url=f"data:{mime};base64,"+base64.b64encode(raw).decode("ascii")
                from .video_client import generate_video
                result=generate_video(prompt,image_url,node.get("aspect","9:16"),int(node.get("duration") or 5),str(node.get("title") or "画布生视频"),timeout=240,override={"vidModel":node.get("model") or settings.get("vidModel")},record=False)
                output_url=result["url"];kind="video";model=result.get("model") or settings.get("vidModel")
            else:
                images = [_image_data(url) for url in list(dict.fromkeys(refs))[:12]]
                override = {"imgBaseUrl": settings.get("imgBaseUrl"), "imgApiKey": settings.get("imgApiKey"),
                            "imgModel": node.get("model") or settings.get("imgModel"), "imgWireApi": settings.get("imgWireApi"),
                            "imgAspect": settings.get("imgAspect")}
                ok, result, meta = generate_image(prompt, aspect=node.get("aspect", "9:16"), override=override, reference_images=images, timeout=180)
                if not ok: raise ValueError(str(result))
                target = GENERATED_IMAGES_DIR / (make_id("canvas_img") + ".png")
                target.write_bytes(result)
                output_url, kind, model = "/api/generated-image/" + target.name, "image", meta.get("model", "")
                from .object_storage import publish_generated
                uploaded=publish_generated(target,output_url);output_url=uploaded['url']
            record = store.upsert_item("generations", {"kind": kind, "url": output_url, "prompt": prompt, "tag": node.get("title") or node["type"],
                "canvasId": canvas_id, "nodeId": node_id, "aspect": node.get("aspect", "9:16"), "duration": node.get("duration", 5) if kind == "video" else 0, "model": model}, prefix="gen")
            node.update(outputUrl=output_url, outputKind=kind, generationId=record["id"], status="done", error="")
        invalidate_downstream(graph,[node_id])
        store.upsert_item("canvas_graphs", graph, prefix="cvs")
        return {"ok": True, "node": node, "canvas": graph}
    except Exception as exc:
        node.update(status="error", error=str(exc)[:600])
        store.upsert_item("canvas_graphs", graph, prefix="cvs")
        raise ValueError(node["error"]) from exc
    finally:
        with _LOCK: _RUNNING.discard(key)


def export_node(canvas_id: str, node_id: str, destination: str, slot: str = "demo") -> dict:
    graph = get_canvas(canvas_id)
    node = next((n for n in graph["nodes"] if n["id"] == node_id), None)
    if not node or not node.get("outputUrl"): raise ValueError("请先生成或上传节点资产")
    path = _local_media(node["outputUrl"])
    common = {"title": node.get("title") or "画布资产", "mediaKind": node.get("outputKind", "image"), "sourceRef": canvas_id + ":" + node_id, "duration": node.get("duration", 5)}
    stable_id = ("canvas_" + canvas_id + "_" + node_id)
    if destination == "remix":
        if slot not in ("hook", "pain", "demo", "scene", "contrast", "cta"): raise ValueError("片段槽位无效")
        return store.upsert_item("remix_clips", dict(common, id=stable_id, slot=slot, tags=["画布生成"], mediaPath=str(path)), prefix="clip")
    if destination == 'cloud':
        return store.upsert_item("cloud_assets", dict(common, id=stable_id, vault="local_uploads", sourceKey=stable_id, assetType="画布资产",
        previewUrl=node["outputUrl"], downloadUrl=node["outputUrl"], reviewStatus="待审核", reviewNote="", videoCategory="画布生成", aiTag="AI生成", shopTag="创作画布", syncStatus="本地云仓"), prefix="cv")
    if destination == 'post':
        if node.get('outputKind')!='video':raise ValueError('后期剪辑池目前只接收视频资产')
        return store.upsert_item('post_sources',dict(common,id=stable_id,kind='video',mediaPath=str(path),source='创作画布'),prefix='postsrc')
    raise ValueError('出口类型无效')


def handle_canvas(handler, method: str, path: str) -> bool:
    """由 HTTP handler 调用，返回是否已处理。"""
    if not (path == "/api/canvases" or path.startswith("/api/canvases/")): return False
    try:
        if path == "/api/canvases":
            if method == "GET":
                graphs = store.list_items("canvas_graphs")
                if not any(c.get("id") == "default" for c in graphs):
                    legacy = store.get_item("canvas_graphs", "default") or {"id": "default", "name": "默认画布", "sourceRef": "", "nodes": [], "edges": [], "viewport": {"x": 30, "y": 30, "zoom": 1}}
                    graphs.append(legacy)
                items = [{k: v for k, v in c.items() if k not in ("nodes", "edges")} | {"nodeCount": len(c.get("nodes", []))} for c in graphs]
                handler.send_json({"ok": True, "items": items})
            elif method == "POST":
                body = handler.read_json()
                canvas_id = make_id("cvs")
                graph = save_canvas(body, canvas_id)
                handler.send_json({"ok": True, "canvas": graph}, 201)
            else: handler.send_json({"ok": False, "error": "方法不支持"}, 405)
            return True
        stage_match=re.fullmatch(r'/api/canvases/([\w-]+)/confirm-stage',path)
        if stage_match:
            if method!='POST': handler.send_json({'ok':False,'error':'方法不支持'},405)
            else: handler.send_json({'ok':True,'canvas':confirm_stage(stage_match[1],int(handler.read_json().get('stage') or 0))})
            return True
        m = re.fullmatch(r"/api/canvases/([\w-]+)(?:/nodes/([\w-]+)/(run|export|upload))?", path)
        if not m: raise LookupError("画布地址不存在")
        canvas_id, node_id, action = m.groups()
        if not action:
            if method == "GET": handler.send_json({"ok": True, "canvas": get_canvas(canvas_id)})
            elif method == "PUT":
                get_canvas(canvas_id)
                handler.send_json({"ok": True, "canvas": save_canvas(handler.read_json(), canvas_id)})
            elif method == "DELETE":
                with _LOCK:
                    if any(k[0] == canvas_id for k in _RUNNING): raise ValueError("请等待执行结束后删除画布")
                    get_canvas(canvas_id)
                    store.delete_item("canvas_graphs", canvas_id)
                handler.send_json({"ok": True, "deleted": canvas_id})
            else: handler.send_json({"ok": False, "error": "方法不支持"}, 405)
        elif method != "POST": handler.send_json({"ok": False, "error": "方法不支持"}, 405)
        elif action == "run": handler.send_json(run_node(canvas_id, node_id, bool(handler.read_json().get("stageRun"))))
        elif action == "export":
            body = handler.read_json()
            handler.send_json({"ok": True, "item": export_node(canvas_id, node_id, str(body.get("destination")), str(body.get("slot") or "demo"))})
        else:
            body = handler.read_json()
            with _LOCK:
                if any(k[0] == canvas_id for k in _RUNNING): raise ValueError("生成期间请稍后上传参考图")
                graph = get_canvas(canvas_id)
                node = next((n for n in graph["nodes"] if n["id"] == node_id), None)
                if not node: raise LookupError("节点不存在")
                raw = base64.b64decode(str(body.get("base64") or ""), validate=True)
                if not raw or len(raw) > 500 * 1024 * 1024: raise ValueError("文件需为 1B 至 500MB")
                ext = ".png" if raw.startswith(b'\x89PNG\r\n\x1a\n') else ".jpg" if raw.startswith(b'\xff\xd8\xff') else ".webp" if raw.startswith(b'RIFF') and raw[8:12] == b'WEBP' else ""
                if not ext and raw[4:8] == b'ftyp': ext = ".mp4"
                if not ext: raise ValueError("仅支持 PNG / JPEG / WebP / MP4")
                if (node['type']=='video') != (ext=='.mp4'): raise ValueError('视频节点请上传 MP4，图片资产节点请上传图片')
                if node['type']=='source': raise ValueError('来源节点请切换拆片/升级来源')
                target = CLOUD_VAULT_DIR / (make_id("canvas_ref") + ext)
                target.write_bytes(raw)
                url = "/api/cloud/file/" + target.name
                node.update(referenceUrl=url)
                if node["type"] in ("character", "scene", "image", "storybook", "video"):
                    node.update(outputUrl=url, outputKind="video" if ext==".mp4" else "image", status="done", error="")
                invalidate_downstream(graph,[node_id])
                graph['stageApprovals']={k:v for k,v in (graph.get('stageApprovals') or {}).items() if int(k)<stage_of(node)}
                store.upsert_item("canvas_graphs", graph, prefix="cvs")
                store.upsert_item('generations',{'kind':node['outputKind'],'url':url,'previewUrl':url,'title':node.get('title'),'canvasId':canvas_id,'nodeId':node_id,'source':'local_upload'},prefix='gen')
            handler.send_json({"ok": True, "canvas": graph, "node": node})
    except LookupError as exc: handler.send_json({"ok": False, "error": str(exc)}, 404)
    except Exception as exc: handler.send_json({"ok": False, "error": str(exc)}, 400)
    return True
