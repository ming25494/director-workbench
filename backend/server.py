#!/usr/bin/env python3
"""独立编导工作台 HTTP 服务（默认 127.0.0.1:8767，零外部依赖）。"""
from __future__ import annotations
import json
import os
import re
import sys
import time
import urllib.parse
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .ai_client import fetch_remote_models, generate_image, sync_vlm_bridge, test_ai_connection, test_image_api_connection
from .auto_editor import AUTO_EDITS_DIR, qc_and_fix_edit, run_auto_edit
from .batch_workflow import continue_batch_run, create_batch_run, list_batches, retry_failed_items
from .cloud_vault import (
    AI_TAGS,
    DEFAULT_QC_ACCOUNT_ID,
    QIANCHUAN_DATA_DIR,
    THEME_CATEGORIES,
    add_qianchuan_account,
    auto_tag_all_assets,
    auto_tag_cloud_asset,
    list_cloud_assets,
    list_qianchuan_accounts,
    save_uploaded_asset,
    sync_from_qianchuan,
    sync_from_workbench,
    update_cloud_asset,
)
from .config import API_PRESETS, CLOUD_STORAGE_PRESETS, CLOUD_VAULT_DIR, GENERATED_IMAGES_DIR, HOST, IMAGE_API_PRESETS, PORT, VIDEO_API_PRESETS, WEB_DIR, WORKBENCH_PASSWORD
from .creative_studio import (
    creative_to_script,
    creative_to_sheets,
    export_creative_md,
    generate_ai_creative,
    init_creative_skeleton,
    scan_creative_taboos,
    suggest_viral_themes,
)
from .rea_adapter import (
    delete_job,
    list_all_jobs,
    probe_env,
    proxy_cancel,
    proxy_job_status,
    proxy_run,
    proxy_upload,
    resolve_safe_asset,
)
from .reverse_prompt import (
    TOPIC_CATEGORIES,
    archive_reverse_pack_topic,
    build_base_reverse_pack,
    export_reverse_pack_md,
    generate_storybook_from_job,
    get_or_build_reverse_pack,
    list_archived_topics,
    remove_archived_topic,
    run_vision_reverse_prompt,
    save_reverse_pack,
)
from .remix_studio import batches as list_remix_batches, generate as generate_remix, import_cloud as import_remix_cloud, import_job as import_remix_job, list_clips as list_remix_clips, OUT_DIR as REMIX_OUT_DIR
from .post_studio import OUT_DIR as POST_OUT_DIR, diagnose as diagnose_post, render as render_post
from .canvas_studio import handle_canvas
from .store import store
from .storyboard import (
    ai_rewrite_script,
    build_director_breakdown,
    generate_three_sheets,
    script_from_breakdown,
    script_from_template,
)

MIME = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".md": "text/markdown; charset=utf-8",
    ".txt": "text/plain; charset=utf-8",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
    ".svg": "image/svg+xml",
    ".wav": "audio/wav",
    ".mp3": "audio/mpeg",
    ".mp4": "video/mp4",
    ".mov": "video/quicktime",
}


class DirectorHandler(BaseHTTPRequestHandler):
    server_version = "director-workbench/0.1"

    def log_message(self, fmt, *args):
        sys.stderr.write("[%s] %s\n" % (time.strftime("%H:%M:%S"), fmt % args))

    def send_json(self, obj, status=HTTPStatus.OK):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def read_json(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0:
            return {}
        try:
            return json.loads(self.rfile.read(length).decode("utf-8"))
        except Exception:
            return {}

    def send_file(self, path: Path, cache: bool = False):
        try:
            data = path.read_bytes()
        except OSError:
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        ext = path.suffix.lower()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", MIME.get(ext, "application/octet-stream"))
        self.send_header("Content-Length", str(len(data)))
        if not cache:
            self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _check_auth(self, path: str) -> bool:
        if not WORKBENCH_PASSWORD or path == "/api/health":
            return True
        import base64
        auth = self.headers.get("Authorization") or ""
        if auth.startswith("Basic "):
            try:
                decoded = base64.b64decode(auth[6:].strip()).decode("utf-8", errors="ignore")
                _, _, pwd = decoded.partition(":")
                if pwd == WORKBENCH_PASSWORD:
                    return True
            except Exception:
                pass
        self.send_response(HTTPStatus.UNAUTHORIZED)
        self.send_header("WWW-Authenticate", 'Basic realm="Director Workbench"')
        self.send_header("Content-Length", "0")
        self.end_headers()
        return False

    # ---------------- GET ----------------
    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        path = urllib.parse.unquote(parsed.path)
        if not self._check_auth(path):
            return
        if handle_canvas(self, "GET", path): return

        # 前端静态资源
        if path in ("/", "/index.html"):
            return self.send_file(WEB_DIR / "index.html")
        if path in ("/styles.css", "/canvas.css", "/app.js", "/canvas.js"):
            return self.send_file(WEB_DIR / path.lstrip("/"))

        # 健康检查与环境状态
        if path == "/api/health":
            env = probe_env()
            settings = store.get_settings()
            ai_ready = bool(settings.get("aiBaseUrl") and settings.get("aiApiKey") and settings.get("aiModel"))
            return self.send_json(
                {
                    "ok": True,
                    "service": "director-workbench",
                    "port": PORT,
                    "rea": env,
                    "aiConfigured": ai_ready,
                    "aiModel": settings.get("aiModel") or "",
                    "imgConfigured": bool(settings.get("imgBaseUrl") and settings.get("imgApiKey") and settings.get("imgModel")),
                    "imgModel": settings.get("imgModel") or "",
                    "vidConfigured": bool(settings.get("vidBaseUrl") and settings.get("vidApiKey") and settings.get("vidModel")),
                    "vidModel": settings.get("vidModel") or "",
                    "counts": {
                        "jobs": len(list_all_jobs()),
                        "topics": len(list_archived_topics()),
                        "creatives": len(store.list_items("creative_projects")),
                        "products": len(store.list_items("products")),
                        "scripts": len(store.list_items("scripts")),
                        "templates": len(store.list_items("templates")),
                    },
                }
            )

        # rea-video 任务列表 / 状态 / 编导分镜 / 产物代理
        if path == "/api/rea/jobs":
            return self.send_json({"ok": True, "jobs": list_all_jobs()})

        m = re.fullmatch(r"/api/rea/job/([\w.-]+)", path)
        if m:
            status, data = proxy_job_status(m.group(1))
            return self.send_json(data, status=status)

        m = re.fullmatch(r"/api/rea/breakdown/([\w.-]+)", path)
        if m:
            bd = build_director_breakdown(m.group(1))
            if not bd:
                return self.send_json({"ok": False, "error": "未找到该任务的 breakdown.json"}, HTTPStatus.NOT_FOUND)
            return self.send_json({"ok": True, "breakdown": bd})

        m = re.fullmatch(r"/api/rea/reverse-prompt/([\w.-]+)", path)
        if m:
            pack = get_or_build_reverse_pack(m.group(1))
            if not pack:
                return self.send_json({"ok": False, "error": "未找到该任务的拆片数据"}, HTTPStatus.NOT_FOUND)
            return self.send_json({"ok": True, "pack": pack})

        m = re.fullmatch(r"/api/rea/reverse-prompt/([\w.-]+)/export", path)
        if m:
            pack = get_or_build_reverse_pack(m.group(1))
            if not pack:
                return self.send_json({"ok": False, "error": "未找到该任务的拆片数据"}, HTTPStatus.NOT_FOUND)
            return self.send_json({"ok": True, "markdown": export_reverse_pack_md(pack), "pack": pack})

        m = re.fullmatch(r"/api/rea/asset/([\w.-]+)/(.+)", path)
        if m:
            target = resolve_safe_asset(m.group(1), m.group(2))
            if not target:
                self.send_error(HTTPStatus.NOT_FOUND)
                return
            return self.send_file(target, cache=True)

        # 产品 Brief 库
        if path == "/api/products":
            return self.send_json({"ok": True, "items": store.list_items("products")})

        # 编导剧本库
        if path == "/api/scripts":
            return self.send_json({"ok": True, "items": store.list_items("scripts")})

        m = re.fullmatch(r"/api/scripts/([\w.-]+)", path)
        if m:
            item = store.get_item("scripts", m.group(1))
            if not item:
                return self.send_json({"ok": False, "error": "剧本不存在"}, HTTPStatus.NOT_FOUND)
            return self.send_json({"ok": True, "item": item})

        m = re.fullmatch(r"/api/scripts/([\w.-]+)/sheets", path)
        if m:
            item = store.get_item("scripts", m.group(1))
            if not item:
                return self.send_json({"ok": False, "error": "剧本不存在"}, HTTPStatus.NOT_FOUND)
            product = store.get_item("products", item.get("productId") or "")
            return self.send_json({"ok": True, "sheets": generate_three_sheets(item, product)})

        # 爆款选题分类存档库
        if path == "/api/topics":
            qs = urllib.parse.parse_qs(parsed.query)
            cat = (qs.get("category") or [""])[0]
            return self.send_json({"ok": True, "categories": TOPIC_CATEGORIES, "items": list_archived_topics(cat)})

        # AI 创意工坊项目库
        if path == "/api/creatives":
            return self.send_json({"ok": True, "items": store.list_items("creative_projects")})

        m = re.fullmatch(r"/api/creatives/([\w.-]+)/export", path)
        if m:
            item = store.get_item("creative_projects", m.group(1))
            if not item:
                return self.send_json({"ok": False, "error": "创意项目不存在"}, HTTPStatus.NOT_FOUND)
            return self.send_json({"ok": True, "markdown": export_creative_md(item), "item": item})

        m = re.fullmatch(r"/api/creatives/([\w.-]+)/sheets", path)
        if m:
            item = store.get_item("creative_projects", m.group(1))
            if not item:
                return self.send_json({"ok": False, "error": "创意项目不存在"}, HTTPStatus.NOT_FOUND)
            product = store.get_item("products", str(item.get("productId") or "")) if item.get("productId") else None
            return self.send_json({"ok": True, "sheets": creative_to_sheets(item, product)})

        # 爆款骨架模板库
        if path == "/api/templates":
            return self.send_json({"ok": True, "items": store.list_items("templates")})

        if path == "/api/cloud/assets":
            qs = urllib.parse.parse_qs(parsed.query)
            items = list_cloud_assets(
                vault=(qs.get("vault") or ["all"])[0],
                account_id=(qs.get("accountId") or [""])[0],
                q=(qs.get("q") or [""])[0],
                theme_category=(qs.get("themeCategory") or [""])[0],
                ai_tag=(qs.get("aiTag") or [""])[0],
                review_status=(qs.get("reviewStatus") or [""])[0],
            )
            return self.send_json({
                "ok": True,
                "items": items,
                "accounts": list_qianchuan_accounts(),
                "defaultAccountId": DEFAULT_QC_ACCOUNT_ID,
                "themeCategories": THEME_CATEGORIES,
                "aiTags": AI_TAGS,
            })

        m = re.fullmatch(r"/api/cloud/qc-media/([\w-]+)/((?:a|b|c|timeline)\.jpg|v\.mp4)", path)
        if m:
            frames_root = (QIANCHUAN_DATA_DIR / "frames").resolve()
            target = (frames_root / m.group(1) / m.group(2)).resolve()
            if not target.exists() or frames_root not in target.parents:
                self.send_error(HTTPStatus.NOT_FOUND)
                return
            return self.send_file(target, cache=True)

        m = re.fullmatch(r"/api/cloud/file/([\w.-]+)", path)
        if m:
            target = (CLOUD_VAULT_DIR / m.group(1)).resolve()
            if not target.exists() or CLOUD_VAULT_DIR.resolve() not in target.parents:
                self.send_error(HTTPStatus.NOT_FOUND)
                return
            return self.send_file(target, cache=True)

        if path == "/api/workflow/batches":
            return self.send_json({"ok": True, "items": list_batches()})

        if path == "/api/canvas":
            item = store.get_item("canvas_graphs", "default") or {"id": "default", "sourceRef": "", "nodes": [], "edges": []}
            return self.send_json({"ok": True, "canvas": item})

        if path == "/api/studio/generations":
            return self.send_json({"ok": True, "items": store.list_items("generations")})

        if path == "/api/remix/clips":
            qs = urllib.parse.parse_qs(parsed.query)
            return self.send_json({"ok": True, "items": list_remix_clips((qs.get("slot") or [""])[0])})

        if path == "/api/remix/batches":
            return self.send_json({"ok": True, "items": list_remix_batches()})

        m = re.fullmatch(r"/api/remix/file/([\w.-]+)/([\w.-]+)", path)
        if m:
            root = (REMIX_OUT_DIR / m.group(1)).resolve()
            target = (root / m.group(2)).resolve()
            if root not in target.parents or not target.is_file() or target.suffix.lower() not in (".mp4", ".srt", ".json", ".zip"):
                return self.send_error(HTTPStatus.NOT_FOUND)
            return self.send_file(target, cache=True)

        m = re.fullmatch(r"/api/post/file/([\w.-]+)/([\w.-]+)", path)
        if m:
            root = (POST_OUT_DIR / m.group(1)).resolve()
            target = (root / m.group(2)).resolve()
            if root not in target.parents or not target.is_file() or target.suffix.lower() not in (".mp4", ".m4a", ".srt", ".zip", ".json"):
                return self.send_error(HTTPStatus.NOT_FOUND)
            return self.send_file(target, cache=True)

        m = re.fullmatch(r"/api/auto-edit/([\w.-]+)/([\w.-]+)", path)
        if m:
            target = (AUTO_EDITS_DIR / m.group(1) / m.group(2)).resolve()
            if not target.exists() or AUTO_EDITS_DIR.resolve() not in target.parents:
                self.send_error(HTTPStatus.NOT_FOUND)
                return
            return self.send_file(target, cache=False)

        m = re.fullmatch(r"/api/generated-video/([\w.-]+\.mp4)", path)
        if m:
            from .config import GENERATED_VIDEOS_DIR
            target = (GENERATED_VIDEOS_DIR / m.group(1)).resolve()
            if GENERATED_VIDEOS_DIR.resolve() not in target.parents or not target.is_file():
                return self.send_error(HTTPStatus.NOT_FOUND)
            return self.send_file(target, cache=True)

        m = re.fullmatch(r"/api/generated-image/([\w.-]+\.png)", path)
        if m:
            target = (GENERATED_IMAGES_DIR / m.group(1)).resolve()
            if not target.exists() or GENERATED_IMAGES_DIR.resolve() not in target.parents:
                self.send_error(HTTPStatus.NOT_FOUND)
                return
            return self.send_file(target, cache=True)

        # 设置（脱敏展示 API Key + 返回服务商预设）
        if path == "/api/settings":
            s = dict(store.get_settings())
            key = str(s.get("aiApiKey") or "")
            s["hasAiApiKey"] = bool(key)
            s["aiApiKeyMasked"] = (key[:4] + "…" + key[-4:]) if len(key) > 10 else ("***" if key else "")
            s.pop("aiApiKey", None)
            ikey = str(s.get("imgApiKey") or "")
            s["hasImgApiKey"] = bool(ikey)
            s["imgApiKeyMasked"] = (ikey[:4] + "…" + ikey[-4:]) if len(ikey) > 10 else ("***" if ikey else "")
            s.pop("imgApiKey", None)
            vkey = str(s.get("vidApiKey") or "")
            s["hasVidApiKey"] = bool(vkey)
            s["vidApiKeyMasked"] = (vkey[:4] + "…" + vkey[-4:]) if len(vkey) > 10 else ("***" if vkey else "")
            s.pop("vidApiKey", None)
            cskey = str(s.get("cloudSecretKey") or "")
            s["hasCloudSecretKey"] = bool(cskey)
            s["cloudSecretKeyMasked"] = (cskey[:4] + "…" + cskey[-4:]) if len(cskey) > 10 else ("***" if cskey else "")
            s.pop("cloudSecretKey", None)
            return self.send_json({"ok": True, "settings": s, "presets": API_PRESETS, "imgPresets": IMAGE_API_PRESETS, "vidPresets": VIDEO_API_PRESETS, "cloudPresets": CLOUD_STORAGE_PRESETS})

        self.send_error(HTTPStatus.NOT_FOUND)

    # ---------------- POST ----------------
    def do_POST(self):
        parsed = urllib.parse.urlparse(self.path)
        path = urllib.parse.unquote(parsed.path)
        if not self._check_auth(path):
            return
        if handle_canvas(self, "POST", path): return

        if path == "/api/remix/clips/import-job":
            try:
                body = self.read_json()
                items = import_remix_job(str(body.get("jobId") or ""), str(body.get("slot") or ""))
                return self.send_json({"ok": True, "items": items})
            except Exception as exc:
                return self.send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)

        if path == "/api/remix/clips/import-cloud":
            body = self.read_json()
            try:
                items = import_remix_cloud(body.get("assetIds") or [], str(body.get("slot") or ""))
                return self.send_json({"ok": True, "items": items})
            except Exception as exc:
                return self.send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)

        if path == "/api/remix/generate":
            try:
                return self.send_json(generate_remix(self.read_json()), HTTPStatus.ACCEPTED)
            except Exception as exc:
                return self.send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)

        if path == "/api/studio/post/diagnose":
            body = self.read_json()
            return self.send_json(diagnose_post(body.get("segments") or [], str(body.get("instruction") or "")))

        if path == "/api/studio/post/render":
            try:
                item = render_post(self.read_json())
                return self.send_json({"ok": True, "item": item}, HTTPStatus.CREATED)
            except Exception as exc:
                return self.send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)

        if path == "/api/remix/to-post":
            body = self.read_json()
            batch_id = str(body.get("batchId") or "")
            filename = str(body.get("filename") or "")
            root = (REMIX_OUT_DIR / batch_id).resolve()
            target = (root / filename).resolve()
            if root not in target.parents or not target.is_file() or target.suffix.lower() != ".mp4":
                return self.send_json({"ok": False, "error": "混剪成片不存在"}, HTTPStatus.NOT_FOUND)
            from .store import store as json_store
            item = json_store.upsert_item("remix_clips", {"id": "post_source_%s_%s" % (batch_id, target.stem), "title": "筷子混剪 · " + target.stem, "slot": "hook", "mediaPath": str(target), "mediaKind": "video", "duration": 5, "sourceRef": batch_id, "tags": ["混剪成片"]}, prefix="clip")
            return self.send_json({"ok": True, "item": item}, HTTPStatus.CREATED)

        m = re.fullmatch(r"/api/remix/publish/([\w.-]+)/([\w.-]+.mp4)", path)
        if m:
            root = (REMIX_OUT_DIR / m.group(1)).resolve()
            target = (root / m.group(2)).resolve()
            if root not in target.parents or not target.is_file():
                return self.send_json({"ok": False, "error": "混剪成片不存在"}, HTTPStatus.NOT_FOUND)
            item = save_uploaded_asset(target.name, target.read_bytes(), video_category="混剪成片", ai_tag="AI素材")
            item["title"] = f"筷子混剪 · {target.stem}"
            saved = store.upsert_item("cloud_assets", item, prefix="cv")
            return self.send_json({"ok": True, "item": saved})

        # AI 连通性测试（文本 + 看图）与远程模型拉取
        if path == "/api/ai/test":
            body = self.read_json()
            result = test_ai_connection(body, test_vision=body.get("testVision", True))
            return self.send_json(result, status=HTTPStatus.OK if result.get("ok") else HTTPStatus.BAD_REQUEST)

        if path == "/api/ai/models":
            body = self.read_json()
            ok, data = fetch_remote_models(body)
            if not ok:
                return self.send_json({"ok": False, "error": data}, HTTPStatus.BAD_REQUEST)
            return self.send_json({"ok": True, "models": data})

        # 代理上传视频到 8766
        if path == "/api/rea/upload":
            length = int(self.headers.get("Content-Length") or 0)
            if length <= 0:
                return self.send_json({"error": "空文件"}, HTTPStatus.BAD_REQUEST)
            raw_name = self.headers.get("X-Filename") or "upload.mp4"
            filename = os.path.basename(urllib.parse.unquote(raw_name)) or "upload.mp4"
            raw_bytes = self.rfile.read(length)
            status, data = proxy_upload(filename, raw_bytes)
            return self.send_json(data, status=status)

        if path == "/api/rea/run":
            body = self.read_json()
            status, data = proxy_run(str(body.get("id") or ""), body.get("opts") or {})
            return self.send_json(data, status=status)

        m = re.fullmatch(r"/api/rea/cancel/([\w.-]+)", path)
        if m:
            status, data = proxy_cancel(m.group(1))
            return self.send_json(data, status=status)

        m = re.fullmatch(r"/api/rea/reverse-prompt/([\w.-]+)/reset", path)
        if m:
            body = self.read_json()
            engine = str(body.get("targetEngine") or "seedance-2.0")
            pack = build_base_reverse_pack(m.group(1), target_engine=engine)
            if not pack:
                return self.send_json({"ok": False, "error": "拆片数据不存在"}, HTTPStatus.NOT_FOUND)
            store.delete_item("reverse_packs", m.group(1))
            return self.send_json({"ok": True, "pack": pack})

        m = re.fullmatch(r"/api/rea/reverse-prompt/([\w.-]+)/ai-analyze", path)
        if m:
            body = self.read_json()
            product_id = str(body.get("productId") or "").strip()
            product = store.get_item("products", product_id) if product_id else None
            ok, result = run_vision_reverse_prompt(
                m.group(1),
                target_engine=str(body.get("targetEngine") or "seedance-2.0"),
                product=product,
                extra_note=str(body.get("extraNote") or ""),
            )
            if not ok:
                return self.send_json({"ok": False, "error": result}, HTTPStatus.BAD_REQUEST)
            return self.send_json({"ok": True, "pack": result})

        m = re.fullmatch(r"/api/rea/reverse-prompt/([\w.-]+)/storybook", path)
        if m:
            body = self.read_json()
            ok, result = generate_storybook_from_job(
                m.group(1),
                extra_note=str(body.get("extraNote") or ""),
            )
            if not ok:
                return self.send_json({"ok": False, "error": result}, HTTPStatus.BAD_REQUEST)
            return self.send_json({"ok": True, "pack": result})

        m = re.fullmatch(r"/api/rea/reverse-prompt/([\w.-]+)/archive", path)
        if m:
            body = self.read_json()
            saved = archive_reverse_pack_topic(m.group(1), body)
            if not saved:
                return self.send_json({"ok": False, "error": "拆片数据不存在"}, HTTPStatus.NOT_FOUND)
            return self.send_json({"ok": True, "pack": saved})

        if path == "/api/creatives/suggest-themes":
            body = self.read_json()
            source_job_id = str(body.get("sourceJobId") or "").strip()
            if not source_job_id:
                return self.send_json({"ok": False, "error": "请先选择拆片源视频"}, HTTPStatus.BAD_REQUEST)
            product_id = str(body.get("productId") or "").strip()
            product = store.get_item("products", product_id) if product_id else None
            ok, result = suggest_viral_themes(
                source_job_id,
                creative_direction=str(body.get("creativeDirection") or ""),
                product=product,
            )
            if not ok:
                return self.send_json({"ok": False, "error": result}, HTTPStatus.BAD_REQUEST)
            return self.send_json({"ok": True, "items": result})

        # AI 创意工坊：新建骨架 / AI 一键生成 / 转剧本
        if path == "/api/creatives":
            body = self.read_json()
            source_job_id = str(body.get("sourceJobId") or "").strip()
            if not source_job_id:
                return self.send_json({"ok": False, "error": "请先选择参考原视频"}, HTTPStatus.BAD_REQUEST)
            product_id = str(body.get("productId") or "").strip()
            product = store.get_item("products", product_id) if product_id else None
            mode = str(body.get("mode") or "ai")
            if mode == "skeleton":
                draft = init_creative_skeleton(
                    source_job_id,
                    str(body.get("newTheme") or ""),
                    product=product,
                    target_engine=str(body.get("targetEngine") or "seedance-2.0"),
                    creative_direction=str(body.get("creativeDirection") or ""),
                )
                if not draft:
                    return self.send_json({"ok": False, "error": "原视频反推数据不存在"}, HTTPStatus.NOT_FOUND)
                saved = store.upsert_item("creative_projects", draft, prefix="cr")
                return self.send_json({"ok": True, "item": saved})
            ok, result = generate_ai_creative(
                source_job_id,
                str(body.get("newTheme") or ""),
                product=product,
                target_engine=str(body.get("targetEngine") or "seedance-2.0"),
                creative_direction=str(body.get("creativeDirection") or ""),
                target_shots=int(body.get("targetShots") or 0),
                target_duration=str(body.get("targetDuration") or ""),
            )
            if not ok:
                return self.send_json({"ok": False, "error": result}, HTTPStatus.BAD_REQUEST)
            return self.send_json({"ok": True, "item": result})

        m = re.fullmatch(r"/api/creatives/([\w.-]+)/to-script", path)
        if m:
            item = store.get_item("creative_projects", m.group(1))
            if not item:
                return self.send_json({"ok": False, "error": "创意项目不存在"}, HTTPStatus.NOT_FOUND)
            scr = creative_to_script(item)
            return self.send_json({"ok": True, "script": scr})

        # 从鸣哥起号工作台只读抓取产品库
        if path == "/api/products/sync-mingge":
            shops_db = Path.home() / "Library" / "Application Support" / "鸣哥专用电商打造盘" / "shops-db"
            if not shops_db.exists():
                return self.send_json({"ok": False, "error": f"未找到鸣哥起号工作台数据目录：{shops_db}"}, HTTPStatus.NOT_FOUND)
            imported = 0
            for pf in sorted(shops_db.glob("*/products.json")):
                try:
                    arr = json.loads(pf.read_text(encoding="utf-8"))
                except Exception:
                    continue
                if not isinstance(arr, list):
                    continue
                for raw_p in arr:
                    if not isinstance(raw_p, dict):
                        continue
                    name = str(raw_p.get("name") or "").strip()
                    if not name:
                        continue
                    pid = f"mg_{str(raw_p.get('id') or name[:16]).strip()}"
                    price_val = raw_p.get("price")
                    price_str = f"¥{price_val}" if price_val not in (None, "", 0, "0") else ""
                    item = {
                        "id": pid,
                        "name": name,
                        "category": str(raw_p.get("category") or "").strip(),
                        "price": price_str,
                        "audience": str(raw_p.get("audience") or "").strip(),
                        "painPoints": [str(x).strip() for x in (raw_p.get("painPoints") or []) if str(x).strip()],
                        "sellingPoints": [str(x).strip() for x in (raw_p.get("sellingPoints") or []) if str(x).strip()],
                        "taboos": [],
                        "source": "鸣哥起号工作台",
                    }
                    store.upsert_item("products", item, prefix="prod")
                    imported += 1
            return self.send_json({"ok": True, "imported": imported, "items": store.list_items("products")})

        # 产品 Brief 新增/更新
        if path == "/api/products":
            body = self.read_json()
            if not str(body.get("name") or "").strip():
                return self.send_json({"ok": False, "error": "产品名称不能为空"}, HTTPStatus.BAD_REQUEST)
            saved = store.upsert_item("products", body, prefix="prod")
            return self.send_json({"ok": True, "item": saved})

        # 编导剧本创建（支持：从拆片创建 / 从模板创建 / 直接保存）
        if path == "/api/scripts":
            body = self.read_json()
            source_job_id = str(body.get("sourceJobId") or "").strip()
            template_id = str(body.get("templateId") or "").strip()
            product_id = str(body.get("productId") or "").strip()
            product = store.get_item("products", product_id) if product_id else None

            if body.get("mode") == "from_breakdown" and source_job_id:
                draft = script_from_breakdown(source_job_id, product, str(body.get("title") or ""))
                if not draft:
                    return self.send_json({"ok": False, "error": "拆片数据不存在"}, HTTPStatus.NOT_FOUND)
                saved = store.upsert_item("scripts", draft, prefix="scr")
                return self.send_json({"ok": True, "item": saved})

            if body.get("mode") == "from_template" and template_id:
                tpl = store.get_item("templates", template_id)
                if not tpl:
                    return self.send_json({"ok": False, "error": "模板不存在"}, HTTPStatus.NOT_FOUND)
                draft = script_from_template(tpl, product, str(body.get("title") or ""))
                saved = store.upsert_item("scripts", draft, prefix="scr")
                return self.send_json({"ok": True, "item": saved})

            if not str(body.get("title") or "").strip():
                return self.send_json({"ok": False, "error": "剧本标题不能为空"}, HTTPStatus.BAD_REQUEST)
            saved = store.upsert_item("scripts", body, prefix="scr")
            return self.send_json({"ok": True, "item": saved})

        # AI 爆款升级二创（支持按爆款选题 + 全局设定 + 逐镜 AI 提示词独立创作）
        m = re.fullmatch(r"/api/scripts/([\w.-]+)/ai-rewrite", path)
        if m:
            body = self.read_json()
            item = store.get_item("scripts", m.group(1))
            if not item:
                return self.send_json({"ok": False, "error": "剧本不存在"}, HTTPStatus.NOT_FOUND)
            product = store.get_item("products", str(body.get("productId") or item.get("productId") or ""))
            ok, result = ai_rewrite_script(
                item,
                product,
                str(body.get("instruction") or ""),
                opts={
                    "topic": body.get("topic"),
                    "targetEngine": body.get("targetEngine"),
                    "targetShots": body.get("targetShots"),
                    "topicFormula": body.get("topicFormula"),
                },
            )
            if not ok:
                return self.send_json({"ok": False, "error": result}, HTTPStatus.BAD_REQUEST)
            saved = store.upsert_item("scripts", result, prefix="scr")
            return self.send_json({"ok": True, "item": saved})

        # 爆款骨架模板：支持从拆片一键沉淀
        if path == "/api/templates":
            body = self.read_json()
            if body.get("mode") == "from_breakdown" and body.get("sourceJobId"):
                bd = build_director_breakdown(str(body["sourceJobId"]))
                if not bd:
                    return self.send_json({"ok": False, "error": "拆片不存在"}, HTTPStatus.NOT_FOUND)
                tpl = {
                    "name": str(body.get("name") or "").strip() or f"骨架 · {bd['source']['filename']}",
                    "category": str(body.get("category") or "通用电商").strip(),
                    "hookType": str(body.get("hookType") or "强反转/痛点").strip(),
                    "videoForm": str(body.get("videoForm") or "混剪/实拍").strip(),
                    "sourceJobId": bd["jobId"],
                    "sourceFilename": bd.get("displayName") or bd["source"]["filename"],
                    "sourceVlmActive": bd["provenance"]["vlmActive"],
                    "sourceUncertainCount": bd["summary"]["uncertainCount"],
                    "totalDuration": bd["source"]["duration"],
                    "bpm": bd["summary"].get("bpm"),
                    "shotCount": len(bd["shots"]),
                    "shots": [
                        {
                            "sourceShotId": s["id"],
                            "duration": s["duration"],
                            "narrativeRole": s["narrativeRole"],
                            "productionMode": f"待确认(倾向{s['labelZh']})" if s["isUncertain"] else s["labelZh"],
                            "structureHint": s["visualDesc"],
                            "origVoiceover": s["subtitle"],
                            "origOverlay": s["overlay"],
                            "origUncertain": s["uncertain"],
                            "cameraNote": s["cameraNote"],
                            "sfxNote": "；".join(s["sfxDetected"]),
                            "thumbUrl": s["thumbUrl"],
                        }
                        for s in bd["shots"]
                    ],
                }
                saved = store.upsert_item("templates", tpl, prefix="tpl")
                return self.send_json({"ok": True, "item": saved})
            if not str(body.get("name") or "").strip():
                return self.send_json({"ok": False, "error": "模板名称不能为空"}, HTTPStatus.BAD_REQUEST)
            saved = store.upsert_item("templates", body, prefix="tpl")
            return self.send_json({"ok": True, "item": saved})

        if path == "/api/settings/test-image-api":
            body = self.read_json()
            override = {k: body[k] for k in ("imgBaseUrl", "imgApiKey", "imgModel", "imgWireApi", "imgAspect") if str(body.get(k) or "").strip()}
            res = test_image_api_connection(override=override or None)
            return self.send_json(res, status=HTTPStatus.OK if res.get("ok") else HTTPStatus.BAD_REQUEST)

        if path == "/api/cloud/accounts":
            body = self.read_json()
            aid = str(body.get("id") or "").strip()
            if not aid:
                return self.send_json({"ok": False, "error": "千川账户 ID 不能为空"}, HTTPStatus.BAD_REQUEST)
            acc = add_qianchuan_account(aid, str(body.get("name") or ""))
            return self.send_json({"ok": True, "account": acc, "accounts": list_qianchuan_accounts()})

        if path == "/api/cloud/sync-qianchuan":
            body = self.read_json()
            res = sync_from_qianchuan(
                account_id=str(body.get("accountId") or ""),
                period=str(body.get("period") or "7d"),
                start_date=str(body.get("startDate") or ""),
                end_date=str(body.get("endDate") or ""),
                max_count=int(body.get("maxCount") or 100),
            )
            return self.send_json(res, status=HTTPStatus.OK if res.get("ok") else HTTPStatus.BAD_REQUEST)

        if path == "/api/cloud/auto-tag-all":
            body = self.read_json()
            res = auto_tag_all_assets(vault=str(body.get("vault") or "qianchuan"))
            return self.send_json({"ok": True, **res})

        m = re.fullmatch(r"/api/cloud/assets/([\w.-]+)/auto-tag", path)
        if m:
            ok, result = auto_tag_cloud_asset(m.group(1))
            if not ok:
                return self.send_json({"ok": False, "error": str(result)}, HTTPStatus.BAD_REQUEST)
            return self.send_json({"ok": True, "item": result})

        if path == "/api/cloud/sync":
            res = sync_from_workbench()
            return self.send_json({"ok": True, **res})

        if path == "/api/cloud/upload":
            length = int(self.headers.get("Content-Length") or "0")
            if length <= 0 or length > 500 * 1024 * 1024:
                return self.send_json({"ok": False, "error": "文件为空或超过 500MB"}, HTTPStatus.BAD_REQUEST)
            raw = self.rfile.read(length)
            fname = urllib.parse.unquote(self.headers.get("X-Filename") or "upload.mp4")
            item = save_uploaded_asset(fname, raw)
            return self.send_json({"ok": True, "item": item})

        if path == "/api/workflow/batches":
            body = self.read_json()
            ok, result = create_batch_run(body)
            if not ok:
                return self.send_json({"ok": False, "error": str(result)}, HTTPStatus.BAD_REQUEST)
            return self.send_json({"ok": True, "item": result})

        m = re.fullmatch(r"/api/workflow/batches/([\w.-]+)/continue", path)
        if m:
            ok, result = continue_batch_run(m.group(1))
            if not ok:
                return self.send_json({"ok": False, "error": str(result)}, HTTPStatus.BAD_REQUEST)
            return self.send_json({"ok": True, "item": result})

        m = re.fullmatch(r"/api/workflow/batches/([\w.-]+)/retry", path)
        if m:
            ok, result = retry_failed_items(m.group(1))
            if not ok:
                return self.send_json({"ok": False, "error": str(result)}, HTTPStatus.BAD_REQUEST)
            return self.send_json({"ok": True, "item": result})

        if path == "/api/studio/qc-fix":
            body = self.read_json()
            ok, result = qc_and_fix_edit(str(body.get("genId") or ""), fix_note=str(body.get("fixNote") or ""))
            if not ok:
                return self.send_json({"ok": False, "error": str(result)}, HTTPStatus.BAD_REQUEST)
            return self.send_json({"ok": True, "item": result})

        if path == "/api/studio/auto-edit":
            body = self.read_json()
            ok, result = run_auto_edit(
                str(body.get("sourceRef") or ""),
                aspect=str(body.get("aspect") or "9:16"),
                edit_instruction=str(body.get("editInstruction") or ""),
                use_ai_plan=bool(body.get("useAiPlan", True)),
                use_tts=bool(body.get("useTts", True)),
            )
            if not ok:
                return self.send_json({"ok": False, "error": str(result)}, HTTPStatus.BAD_REQUEST)
            return self.send_json({"ok": True, "item": result})

        if path == "/api/image/generate":
            body = self.read_json()
            prompt = str(body.get("prompt") or "").strip()
            if not prompt:
                return self.send_json({"ok": False, "error": "生图提示词不能为空"}, HTTPStatus.BAD_REQUEST)
            ok, res, meta = generate_image(prompt, aspect=str(body.get("aspect") or ""))
            if not ok:
                return self.send_json({"ok": False, "error": str(res)}, HTTPStatus.BAD_REQUEST)
            fname = f"img_{int(time.time() * 1000)}.png"
            (GENERATED_IMAGES_DIR / fname).write_bytes(res)
            rec = store.upsert_item(
                "generations",
                {
                    "kind": "image",
                    "prompt": prompt,
                    "aspect": meta.get("aspect") or str(body.get("aspect") or "9:16"),
                    "model": meta.get("model") or "",
                    "url": f"/api/generated-image/{fname}",
                    "tag": str(body.get("tag") or "AI生图"),
                },
                prefix="gen",
            )
            return self.send_json({"ok": True, "url": rec["url"], "item": rec, "meta": meta})

        if path == "/api/video/generate":
            body = self.read_json()
            prompt = str(body.get("prompt") or "").strip()
            s = store.get_settings()
            if not (s.get("vidBaseUrl") and s.get("vidApiKey") and s.get("vidModel")):
                return self.send_json({"ok": False, "error": "尚未配置生视频模型 API：请先在左侧「API 配置 → 生视频模型配置」填写 Base URL / Key / Model"}, HTTPStatus.BAD_REQUEST)
            if not prompt:
                return self.send_json({"ok": False, "error": "视频提示词不能为空"}, HTTPStatus.BAD_REQUEST)
            # 调用 OpenAI 兼容 /videos/generations（或中转视频接口）
            import urllib.request as _ur, urllib.error as _ue
            base = str(s.get("vidBaseUrl")).rstrip("/")
            url = base if base.endswith("/generations") else f"{base}/videos/generations"
            payload = {
                "model": s.get("vidModel"),
                "prompt": prompt,
                "aspect_ratio": str(body.get("aspect") or "9:16"),
                "duration": int(body.get("duration") or s.get("vidDuration") or 5),
            }
            if body.get("imageUrl"):
                payload["image_url"] = str(body.get("imageUrl"))
            req = _ur.Request(
                url,
                data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json", "Authorization": f"Bearer {s.get('vidApiKey')}", "User-Agent": "director-workbench/1.0"},
                method="POST",
            )
            try:
                with _ur.urlopen(req, timeout=120) as resp:
                    data = json.loads(resp.read().decode("utf-8", errors="replace"))
                vurl = (
                    (data.get("data") or [{}])[0].get("url")
                    if isinstance(data.get("data"), list) and data.get("data")
                    else data.get("url") or data.get("video_url") or ""
                )
                rec = store.upsert_item(
                    "generations",
                    {
                        "kind": "video",
                        "prompt": prompt,
                        "aspect": payload["aspect_ratio"],
                        "duration": payload["duration"],
                        "model": s.get("vidModel") or "",
                        "url": str(vurl),
                        "taskId": str(data.get("id") or data.get("task_id") or ""),
                        "refImage": str(body.get("imageUrl") or ""),
                        "tag": str(body.get("tag") or "AI生视频"),
                    },
                    prefix="gen",
                )
                return self.send_json({"ok": True, "item": rec, "raw": data})
            except _ue.HTTPError as exc:
                return self.send_json({"ok": False, "error": f"HTTP {exc.code}: {exc.read().decode('utf-8', errors='replace')[:240]}"}, HTTPStatus.BAD_REQUEST)
            except Exception as exc:
                return self.send_json({"ok": False, "error": f"视频接口调用失败：{exc}"}, HTTPStatus.BAD_REQUEST)

        self.send_error(HTTPStatus.NOT_FOUND)

    # ---------------- PUT ----------------
    def do_PUT(self):
        parsed = urllib.parse.urlparse(self.path)
        path = urllib.parse.unquote(parsed.path)
        if not self._check_auth(path):
            return
        if handle_canvas(self, "PUT", path): return
        m = re.fullmatch(r"/api/remix/clips/([\w.-]+)", path)
        if m:
            item = store.get_item("remix_clips", m.group(1))
            if not item:
                return self.send_json({"ok": False, "error": "片段不存在"}, HTTPStatus.NOT_FOUND)
            body = self.read_json()
            for key in ("title", "slot", "tags"):
                if key in body: item[key] = body[key]
            if item.get("slot") not in ("hook", "pain", "demo", "contrast", "cta"):
                return self.send_json({"ok": False, "error": "槽位无效"}, HTTPStatus.BAD_REQUEST)
            return self.send_json({"ok": True, "item": store.upsert_item("remix_clips", item, prefix="clip")})

        if path == "/api/canvas":
            body = self.read_json()
            body["id"] = "default"
            saved = store.upsert_item("canvas_graphs", body, prefix="cvs")
            return self.send_json({"ok": True, "canvas": saved})

        if path == "/api/settings":
            body = self.read_json()
            # 持久化保护：除非用户显式清空或传入新值，否则永远沿用已保存的 API 配置
            if body.get("clearApiKey"):
                body["aiApiKey"] = ""
                body["aiBaseUrl"] = ""
                body["aiModel"] = ""
                body["textModel"] = ""
            else:
                for protected_key in ("aiApiKey", "aiBaseUrl", "aiModel"):
                    if protected_key in body and not str(body.get(protected_key) or "").strip():
                        body.pop(protected_key, None)
            if body.get("clearImgApiKey"):
                body["imgApiKey"] = ""
                body["imgBaseUrl"] = ""
                body["imgModel"] = ""
            else:
                for protected_key in ("imgApiKey", "imgBaseUrl", "imgModel"):
                    if protected_key in body and not str(body.get(protected_key) or "").strip():
                        body.pop(protected_key, None)
            if body.get("clearVidApiKey"):
                body["vidApiKey"] = ""
                body["vidBaseUrl"] = ""
                body["vidModel"] = ""
            else:
                for protected_key in ("vidApiKey", "vidBaseUrl", "vidModel"):
                    if protected_key in body and not str(body.get(protected_key) or "").strip():
                        body.pop(protected_key, None)
            if body.get("clearCloudKey"):
                body["cloudAccessKey"] = ""
                body["cloudSecretKey"] = ""
            else:
                for protected_key in ("cloudAccessKey", "cloudSecretKey"):
                    if protected_key in body and not str(body.get(protected_key) or "").strip():
                        body.pop(protected_key, None)
            saved = store.save_settings(body)
            bridge = sync_vlm_bridge(saved)
            saved_pub = dict(saved)
            key = str(saved_pub.pop("aiApiKey", "") or "")
            saved_pub["hasAiApiKey"] = bool(key)
            saved_pub["aiApiKeyMasked"] = (key[:4] + "…" + key[-4:]) if len(key) > 10 else ("***" if key else "")
            ikey = str(saved_pub.pop("imgApiKey", "") or "")
            saved_pub["hasImgApiKey"] = bool(ikey)
            saved_pub["imgApiKeyMasked"] = (ikey[:4] + "…" + ikey[-4:]) if len(ikey) > 10 else ("***" if ikey else "")
            return self.send_json({"ok": True, "settings": saved_pub, "vlmBridge": bridge})

        m = re.fullmatch(r"/api/rea/job/([\w.-]+)/meta", path)
        if m:
            body = self.read_json()
            saved = store.set_job_meta(m.group(1), body)
            return self.send_json({"ok": True, "meta": saved})

        m = re.fullmatch(r"/api/rea/reverse-prompt/([\w.-]+)", path)
        if m:
            body = self.read_json()
            saved = save_reverse_pack(m.group(1), body)
            return self.send_json({"ok": True, "pack": saved})

        m = re.fullmatch(r"/api/topics/([\w.-]+)", path)
        if m:
            ok = remove_archived_topic(m.group(1))
            if not ok:
                return self.send_json({"ok": False, "error": "爆点条目不存在"}, HTTPStatus.NOT_FOUND)
            return self.send_json({"ok": True, "deleted": m.group(1)})

        m = re.fullmatch(r"/api/cloud/assets/([\w.-]+)", path)
        if m:
            body = self.read_json()
            saved = update_cloud_asset(m.group(1), body)
            if not saved:
                return self.send_json({"ok": False, "error": "云端素材不存在"}, HTTPStatus.NOT_FOUND)
            return self.send_json({"ok": True, "item": saved})

        m = re.fullmatch(r"/api/creatives/([\w.-]+)", path)
        if m:
            body = self.read_json()
            body["id"] = m.group(1)
            if isinstance(body.get("shots"), list):
                body["totalDuration"] = round(sum(float(s.get("duration") or 0) for s in body["shots"]), 2)
            product = store.get_item("products", str(body.get("productId") or "")) if body.get("productId") else None
            body["tabooHits"] = scan_creative_taboos(body, product)
            saved = store.upsert_item("creative_projects", body, prefix="cr")
            return self.send_json({"ok": True, "item": saved})

        m = re.fullmatch(r"/api/cloud/assets/([\w.-]+)", path)
        if m:
            ok = store.delete_item("cloud_assets", m.group(1))
            if not ok:
                return self.send_json({"ok": False, "error": "云端素材不存在"}, HTTPStatus.NOT_FOUND)
            return self.send_json({"ok": True, "deleted": m.group(1)})

        m = re.fullmatch(r"/api/workflow/batches/([\w.-]+)", path)
        if m:
            ok = store.delete_item("batch_runs", m.group(1))
            if not ok:
                return self.send_json({"ok": False, "error": "批量任务不存在"}, HTTPStatus.NOT_FOUND)
            return self.send_json({"ok": True, "deleted": m.group(1)})

        m = re.fullmatch(r"/api/studio/generations/([\w.-]+)", path)
        if m:
            ok = store.delete_item("generations", m.group(1))
            if not ok:
                return self.send_json({"ok": False, "error": "生成记录不存在"}, HTTPStatus.NOT_FOUND)
            return self.send_json({"ok": True, "deleted": m.group(1)})

        m = re.fullmatch(r"/api/(products|scripts|templates)/([\w.-]+)", path)
        if m:
            col, item_id = m.group(1), m.group(2)
            body = self.read_json()
            body["id"] = item_id
            if col == "scripts" and isinstance(body.get("shots"), list):
                body["totalDuration"] = round(sum(float(s.get("duration") or 0) for s in body["shots"]), 2)
            prefix = {"products": "prod", "scripts": "scr", "templates": "tpl"}[col]
            saved = store.upsert_item(col, body, prefix=prefix)
            return self.send_json({"ok": True, "item": saved})

        self.send_error(HTTPStatus.NOT_FOUND)

    # ---------------- DELETE ----------------
    def do_DELETE(self):
        parsed = urllib.parse.urlparse(self.path)
        path = urllib.parse.unquote(parsed.path)
        if not self._check_auth(path):
            return
        if handle_canvas(self, "DELETE", path): return
        m = re.fullmatch(r"/api/remix/clips/([\w.-]+)", path)
        if m:
            if not store.delete_item("remix_clips", m.group(1)):
                return self.send_json({"ok": False, "error": "片段不存在"}, HTTPStatus.NOT_FOUND)
            return self.send_json({"ok": True, "deleted": m.group(1)})

        m = re.fullmatch(r"/api/rea/job/([\w.-]+)", path)
        if m:
            ok, info = delete_job(m.group(1))
            if not ok:
                return self.send_json({"ok": False, "error": info}, HTTPStatus.BAD_REQUEST)
            return self.send_json({"ok": True, "deleted": info})

        m = re.fullmatch(r"/api/topics/([\w.-]+)", path)
        if m:
            ok = remove_archived_topic(m.group(1))
            if not ok:
                return self.send_json({"ok": False, "error": "爆点条目不存在"}, HTTPStatus.NOT_FOUND)
            return self.send_json({"ok": True, "deleted": m.group(1)})

        m = re.fullmatch(r"/api/cloud/assets/([\w.-]+)", path)
        if m:
            body = self.read_json()
            saved = update_cloud_asset(m.group(1), body)
            if not saved:
                return self.send_json({"ok": False, "error": "云端素材不存在"}, HTTPStatus.NOT_FOUND)
            return self.send_json({"ok": True, "item": saved})

        m = re.fullmatch(r"/api/creatives/([\w.-]+)", path)
        if m:
            ok = store.delete_item("creative_projects", m.group(1))
            if not ok:
                return self.send_json({"ok": False, "error": "创意项目不存在"}, HTTPStatus.NOT_FOUND)
            return self.send_json({"ok": True, "deleted": m.group(1)})

        m = re.fullmatch(r"/api/cloud/assets/([\w.-]+)", path)
        if m:
            ok = store.delete_item("cloud_assets", m.group(1))
            if not ok:
                return self.send_json({"ok": False, "error": "云端素材不存在"}, HTTPStatus.NOT_FOUND)
            return self.send_json({"ok": True, "deleted": m.group(1)})

        m = re.fullmatch(r"/api/workflow/batches/([\w.-]+)", path)
        if m:
            ok = store.delete_item("batch_runs", m.group(1))
            if not ok:
                return self.send_json({"ok": False, "error": "批量任务不存在"}, HTTPStatus.NOT_FOUND)
            return self.send_json({"ok": True, "deleted": m.group(1)})

        m = re.fullmatch(r"/api/studio/generations/([\w.-]+)", path)
        if m:
            ok = store.delete_item("generations", m.group(1))
            if not ok:
                return self.send_json({"ok": False, "error": "生成记录不存在"}, HTTPStatus.NOT_FOUND)
            return self.send_json({"ok": True, "deleted": m.group(1)})

        m = re.fullmatch(r"/api/(products|scripts|templates)/([\w.-]+)", path)
        if m:
            col, item_id = m.group(1), m.group(2)
            ok = store.delete_item(col, item_id)
            if not ok:
                return self.send_json({"ok": False, "error": "记录不存在"}, HTTPStatus.NOT_FOUND)
            return self.send_json({"ok": True, "deleted": item_id})

        self.send_error(HTTPStatus.NOT_FOUND)


def main() -> int:
    # 启动时自动同步已持久化的全局 API 到 8766 VLM 桥接文件，确保重启后一直沿用原 API
    sync_vlm_bridge()
    server = ThreadingHTTPServer((HOST, PORT), DirectorHandler)
    print(f"独立编导工作台已启动: http://{HOST}:{PORT}/")
    print(f"关联拆片引擎: {store.get_settings().get('reaBaseUrl')}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止编导工作台")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
