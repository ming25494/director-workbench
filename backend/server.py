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
    relocate_cloud_asset,
    delete_cloud_assets,
    sync_from_qianchuan,
    sync_from_workbench,
    update_cloud_asset,
)
from .config import API_PRESETS, AUTH_ENABLED, CLOUD_STORAGE_PRESETS, CLOUD_VAULT_DIR, GENERATED_IMAGES_DIR, HOST, IMAGE_API_PRESETS, PORT, VIDEO_API_PRESETS, WEB_DIR, WORKBENCH_PASSWORD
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
    export_viral_analysis_report,
    export_reverse_pack_md,
    generate_storybook_from_job,
    get_or_build_reverse_pack,
    list_archived_topics,
    remove_archived_topic,
    run_vision_reverse_prompt,
    save_reverse_pack,
)
from .remix_studio import (
    add_outputs_to_local_library,
    batch_control_state as get_remix_batch_control,
    batches as list_remix_batches,
    delete_outputs_by_source,
    delete_remix_outputs,
    generate as generate_remix,
    generate_directory as generate_directory_remix,
    get_learning_profile as get_remix_learning,
    import_cloud as import_remix_cloud,
    import_job as import_remix_job,
    list_clips as list_remix_clips,
    set_batch_control as set_remix_batch_control,
    source_usage as get_remix_source_usage,
    OUT_DIR as REMIX_OUT_DIR,
)
from .post_studio import OUT_DIR as POST_OUT_DIR, analyze as analyze_post, diagnose as diagnose_post, render as render_post
from .edit_media import import_post_directory
from .canvas_studio import handle_canvas
from .aigc_creative import handle_aigc
from .libtv_sync import (
    LibTvError,
    build_brief as libtv_build_brief,
    build_replication_manifest as libtv_manifest,
    query_session as libtv_query_session,
    sync_canvas as libtv_sync_canvas,
)
from .store import store, now_iso
from .compliance_audit import audit as audit_compliance, rewrite as rewrite_compliance
from .compliance_rules import list_rules as list_compliance_rules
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


def _cached_five_dim(job_id: str):
    """五维精拆缓存读取；供常规拆解反推与二创方案自动挂载，零阻塞。"""
    from .camera_motion_analyzer import get_or_build_five_dim
    from .audio_stem_analyzer import ANALYSIS_DIR
    cache = ANALYSIS_DIR / "packs" / f"{job_id}.json"
    if not cache.is_file():
        return None
    try:
        return get_or_build_five_dim(job_id)
    except Exception:
        return None


def _ensure_five_dim(job_id: str):
    """同步构建五维精拆包；失败返回结构化降级结果，保证接口 HTTP 200。"""
    from .camera_motion_analyzer import get_or_build_five_dim
    try:
        return get_or_build_five_dim(job_id)
    except Exception as exc:
        return {"ok": False, "jobId": job_id, "error": str(exc), "fiveDimShots": [], "soundscapeProfile": {}, "cameraAnalysis": {}, "pacingSummary": {}}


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
            handle=path.open('rb')
        except OSError:
            return self.send_error(HTTPStatus.NOT_FOUND)
        with handle:
            size=os.fstat(handle.fileno()).st_size
            start,end=0,size-1
            value=self.headers.get('Range','')
            if value:
                m=re.fullmatch(r'bytes=(\d*)-(\d*)',value.strip())
                try:
                    if not m or not any(m.groups()): raise ValueError()
                    left,right=m.groups()
                    if left:
                        start=int(left); end=min(int(right),size-1) if right else size-1
                    else:
                        suffix=int(right)
                        if suffix<=0: raise ValueError()
                        start=max(0,size-suffix)
                    if start>=size or start>end: raise ValueError()
                except ValueError:
                    self.send_response(416); self.send_header('Content-Range','bytes */%d'%size)
                    self.send_header('Content-Length','0'); self.send_header('Accept-Ranges','bytes'); self.end_headers(); return
            length=max(0,end-start+1)
            self.send_response(206 if value else 200)
            self.send_header('Content-Type',MIME.get(path.suffix.lower(),'application/octet-stream'))
            self.send_header('Content-Length',str(length)); self.send_header('Accept-Ranges','bytes')
            if value: self.send_header('Content-Range','bytes %d-%d/%d'%(start,end,size))
            if not cache: self.send_header('Cache-Control','no-store')
            self.end_headers()
            handle.seek(start)
            try:
                while length:
                    chunk=handle.read(min(65536,length))
                    if not chunk: break
                    self.wfile.write(chunk); length-=len(chunk)
            except (BrokenPipeError,ConnectionResetError): pass

    def _is_https(self) -> bool:
        proto = (self.headers.get("X-Forwarded-Proto") or "").split(",")[0].strip().lower()
        cf_visitor = self.headers.get("CF-Visitor") or ""
        return proto == "https" or '"scheme":"https"' in cf_visitor.replace(" ", "")

    def _session_cookie(self, value: str, max_age: int = 2592000) -> str:
        secure = "; Secure" if self._is_https() else ""
        return f"wb_session={value}; Path=/; HttpOnly; SameSite=Lax; Max-Age={max_age}{secure}"

    def _get_session_user(self) -> dict | None:
        cookie = self.headers.get("Cookie") or ""
        token = ""
        for part in cookie.split(";"):
            k, _, v = part.strip().partition("=")
            if k == "wb_session":
                token = v.strip()
                break
        if not token:
            return None
        sess = store.get_item("sessions", token)
        if not sess:
            return None
        return store.get_item("users", sess.get("userId", ""))

    def _check_auth(self, path: str) -> bool:
        if not path.startswith("/api/") or path == "/api/health" or path.startswith("/api/auth/"):
            return True
        admin_only = (
            (path == "/api/settings" and self.command in ("PUT", "POST", "DELETE"))
            or path == "/api/ai/sync-cc"
            or (path.startswith("/api/compliance/rules") and self.command in ("POST", "PUT", "DELETE"))
        )
        is_local = self.client_address[0] in ("127.0.0.1", "::1") and not self.headers.get("CF-Connecting-IP")
        if not AUTH_ENABLED:
            if admin_only and not is_local:
                self.send_json({"ok": False, "error": "仅本地管理员有权限修改项目配置与文件"}, HTTPStatus.FORBIDDEN)
                return False
            return True
        u = self._get_session_user()
        if u:
            if admin_only and ((u.get("role") or "user") != "admin" or not is_local):
                self.send_json({"ok": False, "error": "仅本地管理员有权限修改项目配置与文件"}, HTTPStatus.FORBIDDEN)
                return False
            return True
        if WORKBENCH_PASSWORD:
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
        self.send_json({"ok": False, "error": "请先登录"}, HTTPStatus.UNAUTHORIZED)
        return False

    # ---------------- GET ----------------
    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        path = urllib.parse.unquote(parsed.path)
        if not self._check_auth(path):
            return
        if handle_canvas(self, "GET", path): return
        if handle_aigc(self, "GET", path): return

        if path == "/api/auth/me":
            if not AUTH_ENABLED:
                return self.send_json({"ok": True, "authEnabled": False, "user": None})
            u = self._get_session_user()
            if not u:
                return self.send_json({"ok": False, "authEnabled": True, "user": None}, HTTPStatus.UNAUTHORIZED)
            return self.send_json({"ok": True, "authEnabled": True, "user": {"id": u["id"], "account": u["account"], "nickname": u.get("nickname") or u["account"], "role": u.get("role") or "user"}})

        if path == "/api/compliance/rules":
            from .compliance_rules import list_categories
            return self.send_json({
                "ok": True,
                "items": list_compliance_rules(store.list_items("compliance_rules")),
                "categories": list_categories(),
                "whitelist": store.list_items("compliance_whitelist"),
            })

        if path == "/api/compliance/whitelist":
            return self.send_json({"ok": True, "items": store.list_items("compliance_whitelist")})

        if path == "/api/compliance/temp-assets":
            from .compliance_temp import list_temp_assets
            return self.send_json({"ok": True, "items": list_temp_assets()})

        temp_match = re.fullmatch(r"/api/compliance/temp-file/([\w.-]+)", path)
        if temp_match:
            from .compliance_temp import TEMP_DIR
            item = store.get_item("audit_temp_assets", temp_match.group(1))
            target = Path(str((item or {}).get("mediaPath") or "")).resolve()
            if not item or TEMP_DIR.resolve() not in target.parents or not target.is_file():
                return self.send_error(HTTPStatus.NOT_FOUND)
            return self.send_file(target, cache=False)

        if path == "/api/hot-radar/sources":
            from .hot_radar import list_sources, CATEGORIES, PLATFORMS
            return self.send_json({"ok": True, "items": list_sources(), "categories": CATEGORIES, "platforms": PLATFORMS})

        if path == "/api/hot-radar/browser-status":
            from .browser_sources import status
            return self.send_json(status())

        if path == "/api/hot-radar/login-state":
            from .browser_sources import login_overview
            return self.send_json(login_overview())

        batch_match = re.fullmatch(r"/api/compliance/batches/([\w.-]+)", path)
        if batch_match:
            from .compliance_batch import get_run
            record = get_run(batch_match.group(1))
            return self.send_json({"ok": True, "batch": record}) if record else self.send_json({"ok": False, "error": "检测批次不存在"}, 404)

        if path in ('/api/hot-radar','/api/analytics/templates','/api/analytics/overview'):
            from .hot_radar import list_radar
            from .analytics import analytics
            q=urllib.parse.parse_qs(parsed.query); val=lambda k,d='':(q.get(k) or [d])[0]
            try:
                return self.send_json(list_radar(val('category'),val('period','all'),val('limit','20'),val('keyword'),val('platform','douyin'),val('subcategory'),val('onlyNew')=='1',val('viralOnly')=='1',val('captureDate'),val('hasVideo')=='1',int(val('distinctAccounts','0') or 0)) if path=='/api/hot-radar' else analytics(val('category'),val('period','30d'),val('accountId'),val('aiTag'),val('sourceScope','qianchuan'),val('breakevenRoi') or None,val('productId')))
            except (ValueError,TypeError) as exc: return self.send_json({'ok':False,'error':str(exc)},400)

        source_match = re.fullmatch(r"/api/media-source/([\w.-]+)", path)
        if source_match:
            from .compliance_batch import assets
            from .edit_media import media_path
            item = assets().get(source_match.group(1)) or store.get_item('hot_radar', source_match.group(1))
            try:
                if not item: raise FileNotFoundError('素材不存在')
                return self.send_file(media_path(item))
            except Exception as exc:
                return self.send_json({'ok': False, 'error': str(exc)}, 404)

        # 前端静态资源
        if path in ("/", "/index.html"):
            return self.send_file(WEB_DIR / "index.html")
        if path in ("/styles.css", "/canvas.css", "/app.js", "/canvas.js", "/handoff.js"):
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

        m = re.fullmatch(r"/api/rea/analyze-5d/([\w.-]+)", path)
        if m:
            return self.send_json(_ensure_five_dim(m.group(1)))

        m = re.fullmatch(r"/api/rea/reverse-prompt/([\w.-]+)", path)
        if m:
            pack = get_or_build_reverse_pack(m.group(1))
            if not pack:
                return self.send_json({"ok": False, "error": "未找到该任务的拆片数据"}, HTTPStatus.NOT_FOUND)
            five_dim = _cached_five_dim(m.group(1))
            if five_dim:
                pack["fiveDim"] = five_dim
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

        m = re.fullmatch(r"/api/topics/([\w.-]+)/report", path)
        if m:
            job_id = m.group(1)
            pack = get_or_build_reverse_pack(job_id)
            if not pack:
                return self.send_json({"ok": False, "error": "未找到该条目的反推分析"}, HTTPStatus.NOT_FOUND)
            summary = next((x for x in list_archived_topics() if str(x.get("jobId")) == job_id), {})
            return self.send_json({"ok": True, "markdown": export_viral_analysis_report(pack, summary)})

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

        # 获批精剪模板库
        if path == "/api/post/edit-templates":
            return self.send_json({"ok": True, "items": store.list_items("edit_templates")})

        if path == "/api/ecom-visual/projects":
            return self.send_json({"ok": True, "items": store.list_items("ecom_visual_projects")})

        if path == "/api/cloud/qianchuan-status":
            from .cloud_vault import check_qianchuan_login_status
            qs = urllib.parse.parse_qs(parsed.query)
            role = (qs.get("role") or ["shop"])[0]
            aid = (qs.get("accountId") or [""])[0]
            return self.send_json(check_qianchuan_login_status(role=role, account_id=aid))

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

        m = re.fullmatch(r"/api/media-tools/file/([\w.-]+)", path)
        if m:
            from .media_dedup import MEDIA_TOOLS_DIR
            target = (MEDIA_TOOLS_DIR / m.group(1)).resolve()
            if not target.exists() or MEDIA_TOOLS_DIR.resolve() not in target.parents:
                self.send_error(HTTPStatus.NOT_FOUND)
                return
            return self.send_file(target, cache=False)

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

        brief_match = re.fullmatch(r"/api/canvases/([\w-]+)/libtv-brief", path)
        if brief_match:
            canvas = store.get_item("canvas_graphs", brief_match.group(1))
            if not canvas:
                return self.send_json({"ok": False, "error": "画布不存在"}, HTTPStatus.NOT_FOUND)
            return self.send_json({"ok": True, "brief": libtv_build_brief(canvas), "manifest": libtv_manifest(canvas)})

        sess_match = re.fullmatch(r"/api/libtv/session/([\w-]+)", path)
        if sess_match:
            qs = urllib.parse.parse_qs(parsed.query)
            key = str(store.get_settings().get("libtvAccessKey") or "")
            try:
                return self.send_json({"ok": True, "data": libtv_query_session(key, sess_match.group(1), int((qs.get("afterSeq") or ["0"])[0] or 0))})
            except (LibTvError, ValueError) as exc:
                return self.send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)

        if path == "/api/studio/generations":
            return self.send_json({"ok": True, "items": store.list_items("generations")})

        if path == "/api/remix/clips":
            qs = urllib.parse.parse_qs(parsed.query)
            return self.send_json({"ok": True, "items": list_remix_clips((qs.get("slot") or [""])[0])})

        if path == "/api/remix/batches":
            return self.send_json({"ok": True, "items": list_remix_batches(), "learning": get_remix_learning()})

        if path == "/api/remix/source-usage":
            return self.send_json(get_remix_source_usage())

        if path == "/api/remix/learning":
            return self.send_json({"ok": True, "learning": get_remix_learning()})

        if path == "/api/remix/simulate-qianchuan-launches":
            from .qc_sim_sandbox import SAFETY_NOTICE, list_simulated_launches
            qs = urllib.parse.parse_qs(parsed.query)
            limit = int((qs.get("limit") or ["30"])[0] or 30)
            return self.send_json({"ok": True, "sandbox": True, "safetyNotice": SAFETY_NOTICE, "items": list_simulated_launches(limit)})

        if path == "/api/post/sources":
            return self.send_json({"ok": True, "items": store.list_items("post_sources")})

        m = re.fullmatch(r"/api/export/jianying-file/([\w.-]+\.zip)", path)
        if m:
            from .jianying_exporter import EXPORT_DIR
            target = (EXPORT_DIR / m.group(1)).resolve()
            if EXPORT_DIR.resolve() not in target.parents or not target.is_file():
                return self.send_error(HTTPStatus.NOT_FOUND)
            return self.send_file(target, cache=False)

        m = re.fullmatch(r"/api/export/fission-file/([\w.-]+)/([\w.-]+\.mp4)", path)
        if m:
            from .remix_fission import FISSION_DIR
            root = (FISSION_DIR / m.group(1)).resolve()
            target = (root / m.group(2)).resolve()
            if root not in target.parents or not target.is_file():
                return self.send_error(HTTPStatus.NOT_FOUND)
            return self.send_file(target, cache=True)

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

        m = re.fullmatch(r"/api/media-thumb/([\w.-]+)", path)
        if m:
            try:
                from .media_thumbnails import thumbnail
                return self.send_file(thumbnail(m.group(1)), cache=True)
            except FileNotFoundError:
                return self.send_error(HTTPStatus.NOT_FOUND)
            except Exception as exc:
                return self.send_json({"ok":False,"error":str(exc)},HTTPStatus.BAD_REQUEST)

        m = re.fullmatch(r"/api/generated-image/([\w.-]+\.png)", path)
        if m:
            target = (GENERATED_IMAGES_DIR / m.group(1)).resolve()
            if not target.exists() or GENERATED_IMAGES_DIR.resolve() not in target.parents:
                self.send_error(HTTPStatus.NOT_FOUND)
                return
            return self.send_file(target, cache=True)

        # 设置（脱敏展示 API Key + 返回服务商预设）
        if path == "/api/ai/cc-providers":
            from urllib.parse import parse_qs, urlsplit
            from .ai_client import list_cc_providers
            qs = parse_qs(urlsplit(self.path).query)
            verified = qs.get("verified", [""])[0] in ("1", "true", "yes")
            return self.send_json({"ok": True, "providers": list_cc_providers(verified=verified)})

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
            cakey = str(s.get("cloudAccessKey") or "")
            s["hasCloudAccessKey"] = bool(cakey)
            s["cloudAccessKeyMasked"] = (cakey[:4] + "…" + cakey[-4:]) if len(cakey) > 10 else ("***" if cakey else "")
            s.pop("cloudAccessKey", None)
            cskey = str(s.get("cloudSecretKey") or "")
            s["hasCloudSecretKey"] = bool(cskey)
            s["cloudSecretKeyMasked"] = (cskey[:4] + "…" + cskey[-4:]) if len(cskey) > 10 else ("***" if cskey else "")
            s.pop("cloudSecretKey", None)
            ltkey = str(s.get("libtvAccessKey") or "")
            s["hasLibtvAccessKey"] = bool(ltkey)
            s["libtvAccessKeyMasked"] = (ltkey[:4] + "…" + ltkey[-4:]) if len(ltkey) > 10 else ("***" if ltkey else "")
            s.pop("libtvAccessKey", None)
            return self.send_json({"ok": True, "settings": s, "presets": API_PRESETS, "imgPresets": IMAGE_API_PRESETS, "vidPresets": VIDEO_API_PRESETS, "cloudPresets": CLOUD_STORAGE_PRESETS})

        self.send_error(HTTPStatus.NOT_FOUND)

    # ---------------- POST ----------------
    def do_POST(self):
        parsed = urllib.parse.urlparse(self.path)
        path = urllib.parse.unquote(parsed.path)
        if not self._check_auth(path):
            return
        if path == "/api/auth/register":
            import hashlib, secrets
            body = self.read_json()
            account = str(body.get("account") or "").strip().lower()
            password = str(body.get("password") or "")
            nickname = str(body.get("nickname") or "").strip() or account
            is_phone = bool(re.fullmatch(r"1[3-9]\d{9}", account))
            is_email = bool(re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", account))
            if not (is_phone or is_email):
                return self.send_json({"ok": False, "error": "请输入正确的手机号或邮箱"}, HTTPStatus.BAD_REQUEST)
            if len(password) < 6:
                return self.send_json({"ok": False, "error": "密码至少需要 6 位"}, HTTPStatus.BAD_REQUEST)
            if any(u.get("account") == account for u in store.list_items("users")):
                return self.send_json({"ok": False, "error": "该手机号或邮箱已注册，请直接登录"}, HTTPStatus.BAD_REQUEST)
            salt = secrets.token_hex(8)
            pw_hash = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 60000).hex()
            is_local = self.client_address[0] in ("127.0.0.1", "::1") and not self.headers.get("CF-Connecting-IP")
            role = "admin" if (not store.list_items("users") or is_local) else "user"
            user = store.upsert_item("users", {"account": account, "nickname": nickname, "role": role, "salt": salt, "pwHash": pw_hash}, prefix="usr")
            token = secrets.token_urlsafe(24)
            store.upsert_item("sessions", {"id": token, "userId": user["id"]}, prefix="ses")
            payload = json.dumps({"ok": True, "user": {"id": user["id"], "account": account, "nickname": nickname, "role": role}}, ensure_ascii=False).encode("utf-8")
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Set-Cookie", self._session_cookie(token))
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return

        if path == "/api/auth/login":
            import hashlib, secrets
            body = self.read_json()
            account = str(body.get("account") or "").strip().lower()
            password = str(body.get("password") or "")
            user = next((u for u in store.list_items("users") if u.get("account") == account), None)
            if not user:
                return self.send_json({"ok": False, "error": "账号不存在，请先注册"}, HTTPStatus.UNAUTHORIZED)
            pw_hash = hashlib.pbkdf2_hmac("sha256", password.encode(), str(user.get("salt") or "").encode(), 60000).hex()
            if pw_hash != user.get("pwHash"):
                return self.send_json({"ok": False, "error": "密码错误"}, HTTPStatus.UNAUTHORIZED)
            token = secrets.token_urlsafe(24)
            store.upsert_item("sessions", {"id": token, "userId": user["id"]}, prefix="ses")
            payload = json.dumps({"ok": True, "user": {"id": user["id"], "account": account, "nickname": user.get("nickname") or account, "role": user.get("role") or "user"}}, ensure_ascii=False).encode("utf-8")
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Set-Cookie", self._session_cookie(token))
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return

        if path == "/api/auth/logout":
            payload = b'{"ok":true}'
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Set-Cookie", self._session_cookie("", max_age=0))
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return

        sync_match = re.fullmatch(r"/api/canvases/([\w-]+)/sync-libtv", path)
        if sync_match:
            canvas = store.get_item("canvas_graphs", sync_match.group(1))
            if not canvas:
                return self.send_json({"ok": False, "error": "画布不存在"}, HTTPStatus.NOT_FOUND)
            body = self.read_json()
            key = str(body.get("accessKey") or "").strip()
            if key:
                saved = dict(store.get_settings())
                saved["libtvAccessKey"] = key
                store.save_settings(saved)
            else:
                key = str(store.get_settings().get("libtvAccessKey") or "").strip()
            try:
                return self.send_json(libtv_sync_canvas(key, canvas, str(body.get("sessionId") or ""), str(body.get("message") or "")))
            except (LibTvError, ValueError) as exc:
                return self.send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)

        if handle_canvas(self, "POST", path): return
        if handle_aigc(self, "POST", path): return

        if path == "/api/compliance/batch-audit":
            from .compliance_batch import start_batch
            try:
                return self.send_json(start_batch(self.read_json()), HTTPStatus.ACCEPTED)
            except (ValueError, TypeError) as exc:
                return self.send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)

        if path == "/api/compliance/upload-temp":
            length = int(self.headers.get("Content-Length") or "0")
            if length <= 0 or length > 500 * 1024 * 1024:
                return self.send_json({"ok": False, "error": "视频为空或超过 500MB"}, HTTPStatus.BAD_REQUEST)
            from .compliance_temp import TEMP_DIR, finalize_upload
            import tempfile
            temp = None
            try:
                with tempfile.NamedTemporaryFile(dir=str(TEMP_DIR), prefix="incoming_", suffix=".part", delete=False) as output:
                    temp = Path(output.name)
                    remaining = length
                    while remaining:
                        chunk = self.rfile.read(min(65536, remaining))
                        if not chunk:
                            raise ValueError("上传连接提前结束")
                        output.write(chunk)
                        remaining -= len(chunk)
                item = finalize_upload(temp, urllib.parse.unquote(self.headers.get("X-Filename") or "video.mp4"))
                return self.send_json({"ok": True, "item": item}, HTTPStatus.CREATED)
            except Exception as exc:
                return self.send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
            finally:
                if temp:
                    temp.unlink(missing_ok=True)

        temp_store_match = re.fullmatch(r"/api/compliance/temp-assets/([\w.-]+)/store", path)
        if temp_store_match:
            try:
                body = self.read_json()
                asset_id = temp_store_match.group(1)
                item = store.get_item("audit_temp_assets", asset_id)
                run = store.get_item("compliance_runs", str(body.get("runId") or ""))
                result = next((x for x in (run or {}).get("items") or [] if str(x.get("assetId")) == asset_id), None)
                if not item or not result:
                    return self.send_json({"ok": False, "error": "临时素材或审核记录不存在"}, HTTPStatus.NOT_FOUND)
                if result.get("canUpload") is not True or (result.get("duplicate") or {}).get("score") is not None and (result["duplicate"].get("score") or 0) >= 70:
                    return self.send_json({"ok": False, "error": "该素材未达到预筛通过且低相似条件"}, HTTPStatus.CONFLICT)
                saved = save_uploaded_asset(str(item.get("filename") or (item.get("title") or "待检视频") + ".mp4"), b"", source_path=str(item.get("mediaPath") or ""))
                store.delete_item("audit_temp_assets", asset_id)
                return self.send_json({"ok": True, "item": saved}, HTTPStatus.CREATED)
            except Exception as exc:
                return self.send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)

        if path == "/api/cloud/assets/batch-delete":
            try:
                body = self.read_json()
                result = delete_cloud_assets(body.get("ids") or [], bool(body.get("deleteLocalFile", True)))
                return self.send_json(result)
            except (ValueError, TypeError) as exc:
                return self.send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)

        if path == "/api/hot-radar/douyin-public":
            try:
                from .douyin_public import capture_public_douyin
                from .hot_radar import import_rows, evaluate_viral, count_distinct_accounts
                body = self.read_json()
                keyword = str(body.get("keyword") or "").strip()
                category = str(body.get("category") or "").strip()
                subcategory = str(body.get("subcategory") or "").strip()
                limit = int(body.get("limit") or 20)
                distinct_accounts = int(body.get("distinctAccounts") or 0)
                res = capture_public_douyin(
                    keyword=keyword,
                    limit=limit,
                    include_hot_search=bool(body.get("includeHotSearch", True)),
                    category=category,
                    subcategory=subcategory,
                    distinct_accounts=distinct_accounts,
                )
                rows = res.get("rows") or []
                for row in rows:
                    if category:
                        row["categoryL1"] = category
                    if subcategory:
                        row["categoryL2"] = subcategory
                    if keyword:
                        row["categoryL3"] = keyword
                    if body.get("period") and str(body["period"]) != "all":
                        row["period"] = str(body["period"])
                src_name = "抖音垂类检索（CDP）" if res.get("channel") == "cdp_search" else "抖音公开直抓（免Docker）"
                saved = import_rows({"rows": rows, "platform": "douyin", "sourceName": src_name}) if rows else []
                viral_count = sum(1 for x in saved if evaluate_viral(x)[0])
                distinct_cnt = count_distinct_accounts(saved)
                q_label = res.get("query") or keyword or subcategory or category
                msg = (
                    f"{src_name}完成：入库 {len(saved)} 条，覆盖 {distinct_cnt} 个不同账号（视频 {res.get('videoCount', 0)} 条，热榜 {res.get('topicCount', 0)} 条，其中 {viral_count} 条达爆款界限）。"
                    if saved
                    else ("未匹配到「" + q_label + "」，请先点「🔑 登录」启动已登录抖音浏览器后再抓取，或清空类目/关键词抓公开热榜。" if q_label else "暂未抓到公开数据，请稍后重试。")
                )
                return self.send_json({"ok": True, "captured": len(saved), "distinctAccountCount": distinct_cnt, "channel": res.get("channel"), "query": q_label, "viralCount": viral_count, "videoCount": res.get("videoCount", 0), "topicCount": res.get("topicCount", 0), "errors": res.get("errors", []), "message": msg})
            except Exception as exc:
                return self.send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)

        if path == "/api/hot-radar/supplement-link":
            from .hot_radar import supplement_video_link
            try:
                body = self.read_json()
                updated = supplement_video_link(str(body.get("id") or ""), str(body.get("videoUrl") or ""))
                return self.send_json({"ok": True, "item": updated})
            except Exception as exc:
                return self.send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)

        if path == "/api/hot-radar/browser-ensure":
            try:
                from .browser_sources import ensure
                try:
                    body = self.read_json()
                except Exception:
                    body = {}
                # 默认有头启动：抖音无头模式会触发验证码中间页，且有头登录态可长期复用
                return self.send_json(ensure(headless=bool(body.get("headless", False))), HTTPStatus.CREATED)
            except Exception as exc:
                return self.send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)

        if path == "/api/hot-radar/login-all":
            try:
                from .browser_sources import login_all
                return self.send_json(login_all(), HTTPStatus.CREATED)
            except Exception as exc:
                return self.send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)

        if path == "/api/hot-radar/browser-open":
            try:
                from .browser_sources import open_provider
                body = self.read_json()
                return self.send_json(open_provider(str(body.get("provider") or ""), headless=bool(body.get("headless", False)), keyword=str(body.get("keyword") or ""), url=str(body.get("url") or "")), HTTPStatus.CREATED)
            except Exception as exc:
                return self.send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)

        if path == "/api/hot-radar/browser-capture":
            try:
                from .browser_sources import capture, PROVIDERS
                from .hot_radar import import_rows, evaluate_viral
                body = self.read_json()
                provider = str(body.get("provider") or "giant")
                result = capture(provider, filters=body)
                rows = []
                platform = PROVIDERS.get(provider, {}).get("platform", "douyin")
                for row in result.get("rows") or []:
                    item = dict(row)
                    item["platform"] = platform
                    item["sourceUrl"] = row.get("sourceUrl") or result.get("url") or ""
                    item["categoryL1"] = str(body.get("category") or "") or item.get("categoryL1")
                    item["categoryL2"] = str(body.get("subcategory") or "") or item.get("categoryL2")
                    item["categoryL3"] = str(body.get("keyword") or "").strip() or item.get("categoryL3")
                    item["period"] = str(body.get("period") or "") or item.get("period")
                    item["sourceKey"] = row.get("sourceKey") and "browser:%s:%s" % (provider, row["sourceKey"]) or "browser:%s:%s" % (provider, item.get("videoUrl") or item.get("title") or "")
                    rows.append(item)
                saved = import_rows({"rows": rows, "platform": platform, "sourceName": result.get("providerName")}) if rows else []
                from .hot_radar import count_distinct_accounts
                distinct_cnt = count_distinct_accounts(saved)
                viral_count = sum(1 for x in saved if evaluate_viral(x)[0])
                ks = (result.get("keywordSearch") or {}).get("keywords") or []
                kw_note = ("检索词「%s」" % " / ".join(ks)) if ks else ""
                message = result.get("reason") or ("%s从%s通过%s读取到 %d 条真实榜单记录，覆盖 %d 个不同账号（其中 %d 条达爆款界限）。" % (kw_note + "，" if kw_note else "", result.get("providerName"), "网络响应拦截" if result.get("method") == "network" else "页面提取", len(saved), distinct_cnt, viral_count))
                return self.send_json({"ok": True, "provider": provider, "method": result.get("method"), "captured": len(saved), "distinctAccountCount": distinct_cnt, "viralCount": viral_count, "items": saved, "keywordSearch": result.get("keywordSearch"), "message": message})
            except Exception as exc:
                return self.send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)

        if path == "/api/hot-radar/extract-commonality":
            from .hot_radar import extract_radar_commonality
            try:
                return self.send_json(extract_radar_commonality(self.read_json() or {}))
            except Exception as exc:
                return self.send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)

        if path == "/api/hot-radar/save-commonality-topic":
            from .hot_radar import save_commonality_to_topics
            try:
                return self.send_json(save_commonality_to_topics(self.read_json() or {}))
            except Exception as exc:
                return self.send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)

        if path in ("/api/hot-radar/sources", "/api/hot-radar/sync", "/api/hot-radar/add-cloud", "/api/hot-radar/add-topic", "/api/hot-radar/batch-delete"):
            from .hot_radar import save_source, sync_sources, add_to_cloud, add_to_topics, delete_radar_items
            try:
                body = self.read_json()
                if path.endswith('/sources'):
                    return self.send_json({"ok": True, "item": save_source(body)})
                if path.endswith('/add-cloud'):
                    return self.send_json({"ok": True, "item": add_to_cloud(str(body.get('id') or ''))})
                if path.endswith('/add-topic'):
                    return self.send_json({"ok": True, "item": add_to_topics(str(body.get('id') or ''))})
                if path.endswith('/batch-delete'):
                    ids = body.get('ids') or ([] if not body.get('id') else [body.get('id')])
                    return self.send_json(delete_radar_items(ids))
                return self.send_json(sync_sources(body))
            except Exception as exc:
                return self.send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)

        if path == "/api/compliance/audit":
            try:
                body = self.read_json()
                result = audit_compliance(body)
                asset_id = str(body.get("assetId") or "")
                if asset_id:
                    asset = store.get_item("cloud_assets", asset_id)
                    if not asset:
                        return self.send_json({"ok": False, "error": "云库素材不存在"}, HTTPStatus.NOT_FOUND)
                    asset["complianceAudit"] = result
                    store.upsert_item("cloud_assets", asset, prefix="cv")
                return self.send_json(result)
            except Exception as exc:
                return self.send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)

        if path == "/api/compliance/rewrite":
            try:
                result = rewrite_compliance(self.read_json())
                return self.send_json(result)
            except Exception as exc:
                return self.send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)

        if path == "/api/auth/me":
            if not AUTH_ENABLED:
                return self.send_json({"ok": True, "authEnabled": False, "user": None})
            u = self._get_session_user()
            if not u:
                return self.send_json({"ok": False, "authEnabled": True, "user": None}, HTTPStatus.UNAUTHORIZED)
            return self.send_json({"ok": True, "authEnabled": True, "user": {"id": u["id"], "account": u["account"], "nickname": u.get("nickname") or u["account"], "role": u.get("role") or "user"}})

        if path == "/api/compliance/rules":
            body = self.read_json()
            terms = body.get("terms") or []
            if isinstance(terms, str):
                terms = [x.strip() for x in re.split(r"[\\n,，、]+", terms) if x.strip()]
            if not terms or len(terms) > 100:
                return self.send_json({"ok": False, "error": "请填写 1–100 个词条"}, HTTPStatus.BAD_REQUEST)
            item = {"id": str(body.get("id") or "custom_" + str(int(time.time() * 1000))), "category": str(body.get("category") or "all"), "severity": str(body.get("severity") or "medium"), "terms": [str(x)[:80] for x in terms], "matchType": str(body.get("matchType") or "term"), "patterns": [str(x)[:200] for x in (body.get("patterns") or [])], "exemptPatterns": [str(x)[:200] for x in (body.get("exemptPatterns") or [])], "safeReplacements": [str(x)[:120] for x in (body.get("safeReplacements") or [])], "credentialRequired": str(body.get("credentialRequired") or ""), "legalSource": str(body.get("legalSource") or ""), "title": str(body.get("title") or "自定义红线词")[:100], "reason": str(body.get("reason") or "命中自定义规则，请结合上下文复核。")[:500], "suggestion": str(body.get("suggestion") or "改为可核验的商品事实描述。")[:500], "enabled": bool(body.get("enabled", True)), "custom": True}
            saved = store.upsert_item("compliance_rules", item, prefix="rule")
            return self.send_json({"ok": True, "item": saved}, HTTPStatus.CREATED)

        if path == "/api/compliance/whitelist":
            body = self.read_json()
            phrase = str(body.get("phrase") or "").strip()
            if not phrase:
                return self.send_json({"ok": False, "error": "请填写豁免短语"}, HTTPStatus.BAD_REQUEST)
            item = {"id": str(body.get("id") or "wl_" + str(int(time.time() * 1000))), "phrase": phrase[:120], "note": str(body.get("note") or "")[:200], "createdAt": now_iso()}
            saved = store.upsert_item("compliance_whitelist", item, prefix="wl")
            return self.send_json({"ok": True, "item": saved}, HTTPStatus.CREATED)

        if path in ('/api/hot-radar/import','/api/analytics/clean-cache'):
            try:
                from .hot_radar import import_rows
                from .analytics import clean_cache
                return self.send_json({'ok':True,'items':import_rows(self.read_json())} if path.endswith('/import') else clean_cache())
            except Exception as exc: return self.send_json({'ok':False,'error':str(exc)},400)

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

        if path == "/api/remix/generate-directory":
            try:
                return self.send_json(generate_directory_remix(self.read_json()), HTTPStatus.ACCEPTED)
            except Exception as exc:
                return self.send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)

        if path == "/api/remix/outputs/delete":
            try:
                return self.send_json(delete_remix_outputs((self.read_json() or {}).get("items") or []))
            except Exception as exc:
                return self.send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)

        if path == "/api/remix/cleanup":
            try:
                from .remix_studio import UNSAVED_REMIX_TTL_HOURS, cleanup_unsaved_remix_assets
                body = self.read_json() or {}
                ttl = float(body.get("maxAgeHours", UNSAVED_REMIX_TTL_HOURS))
                return self.send_json(cleanup_unsaved_remix_assets(ttl))
            except Exception as exc:
                return self.send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)

        if path == "/api/remix/outputs/delete-by-source":
            try:
                return self.send_json(delete_outputs_by_source((self.read_json() or {}).get("sourceIds") or []))
            except Exception as exc:
                return self.send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)

        if path == "/api/remix/batch/control":
            try:
                body = self.read_json() or {}
                batch_id = str(body.get("batchId") or "").strip()
                action = str(body.get("action") or "").strip()
                if not batch_id:
                    raise ValueError("缺少批次 ID")
                result = set_remix_batch_control(batch_id, action)
                result["control"] = get_remix_batch_control(batch_id)
                return self.send_json(result)
            except Exception as exc:
                return self.send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)

        if path == "/api/remix/outputs/add-local":
            try:
                return self.send_json(add_outputs_to_local_library((self.read_json() or {}).get("items") or []))
            except Exception as exc:
                return self.send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)

        m = re.fullmatch(r"/api/remix/([\w.-]+)/replace-clip", path)
        if m:
            from .remix_fission import replace_clip
            body = self.read_json() or {}
            body.setdefault("remixId", m.group(1))
            try:
                return self.send_json(replace_clip(body))
            except Exception as exc:
                return self.send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)

        if path == "/api/remix/head-swap-fission":
            from .remix_fission import head_swap_fission
            try:
                return self.send_json(head_swap_fission(self.read_json() or {}))
            except Exception as exc:
                return self.send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)

        if path == "/api/export/jianying-draft":
            from .jianying_exporter import export_draft
            try:
                return self.send_json(export_draft(self.read_json() or {}))
            except Exception as exc:
                return self.send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)

        if path == "/api/voice/plan":
            from .voice_aligner import plan_voice_locked_timing
            body = self.read_json() or {}
            lines = body.get("lines") if isinstance(body.get("lines"), list) else []
            try:
                return self.send_json(plan_voice_locked_timing(lines, task_id=str(body.get("taskId") or ""), voice=str(body.get("voice") or "zh-CN-XiaoxiaoNeural")))
            except Exception as exc:
                return self.send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)

        if path == "/api/qc-preflight/check":
            from .preflight_qc import run_preflight
            try:
                return self.send_json(run_preflight(self.read_json() or {}))
            except Exception as exc:
                return self.send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)

        if path == "/api/cloud/backfill-formulas":
            from .analytics import backfill_formulas
            body = self.read_json() or {}
            try:
                return self.send_json(backfill_formulas(int(body.get("limit") or 20), str(body.get("accountId") or "")))
            except Exception as exc:
                return self.send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)

        if path == "/api/briefs/sync-from-8768":
            from .brief_sync import sync_from_8768
            try:
                return self.send_json(sync_from_8768(self.read_json() or {}))
            except Exception as exc:
                return self.send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)

        if path == "/api/canvas/render-promo-card":
            from .promo_card_renderer import render_promo_card
            try:
                return self.send_json(render_promo_card(self.read_json() or {}))
            except Exception as exc:
                return self.send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)

        if path == "/api/remix/simulate-qianchuan-upload":
            from .qc_sim_sandbox import simulate_qianchuan_upload
            try:
                return self.send_json(simulate_qianchuan_upload(self.read_json() or {}))
            except Exception as exc:
                return self.send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)

        if path == "/api/post/analyze":
            try:
                return self.send_json(analyze_post(self.read_json()))
            except Exception as exc:
                return self.send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)

        if path == "/api/post/sources/import-folder":
            try:
                body=self.read_json()
                return self.send_json({"ok":True,"items":import_post_directory(str(body.get("directory") or ""))},HTTPStatus.CREATED)
            except Exception as exc:
                return self.send_json({"ok":False,"error":str(exc)},HTTPStatus.BAD_REQUEST)

        if path == "/api/studio/post/diagnose":
            body = self.read_json()
            return self.send_json(diagnose_post(body.get("segments") or [], str(body.get("instruction") or "")))

        if path == "/api/post/auto-pipeline":
            from .auto_editor import run_one_click_post
            body = self.read_json()
            ok, res = run_one_click_post(
                str(body.get("sourceRef") or ""),
                aspect=str(body.get("aspect") or "9:16"),
                target_duration=float(body.get("targetDuration") or 0),
                edit_instruction=str(body.get("editInstruction") or ""),
            )
            if not ok:
                return self.send_json({"ok": False, "error": str(res)}, HTTPStatus.BAD_REQUEST)
            return self.send_json({"ok": True, "item": res})

        if path == "/api/post/link-qianchuan":
            from .auto_editor import link_qianchuan_asset
            body = self.read_json()
            ok, result = link_qianchuan_asset(str(body.get("genId") or ""), str(body.get("assetId") or ""))
            if not ok:
                return self.send_json({"ok": False, "error": str(result)}, HTTPStatus.BAD_REQUEST)
            return self.send_json({"ok": True, "asset": result})

        if path == "/api/post/approve":
            from .auto_editor import approve_edit
            body = self.read_json()
            ok, res = approve_edit(
                str(body.get("genId") or ""),
                bool(body.get("approved", True)),
                str(body.get("note") or ""),
            )
            if not ok:
                return self.send_json({"ok": False, "error": str(res)}, HTTPStatus.BAD_REQUEST)
            return self.send_json({"ok": True, "item": res})

        if path in ("/api/studio/post/render", "/api/post/render"):
            try:
                body = self.read_json()
                preflight = audit_compliance({"targetType": "video", "category": body.get("category") or "", "productId": body.get("productId") or "", "shots": [{"index": i + 1, **row} for i, row in enumerate(body.get("segments") or [])]})
                if preflight["counts"]["high"]:
                    return self.send_json({"ok": False, "error": "精剪渲染已暂停：请先处理高风险命中并重新渲染", "compliance": preflight}, HTTPStatus.CONFLICT)
                item = render_post(body)
                return self.send_json({"ok": True, "item": item}, HTTPStatus.CREATED)
            except Exception as exc:
                return self.send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)

        if path == "/api/post/save-to-remix":
            try:
                from .post_studio import save_to_remix_library
                body=self.read_json() or {}
                clip=save_to_remix_library(str(body.get("genId") or ""))
                return self.send_json({"ok":True,"item":clip},HTTPStatus.CREATED)
            except Exception as exc:
                return self.send_json({"ok":False,"error":str(exc)},HTTPStatus.BAD_REQUEST)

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
            # 传递可编辑 Timeline：逐镜换画面/改口播/插镜头，而不是把整条 MP4 当单个片段
            timeline = None
            tl_path = root / (target.stem + "_timeline.json")
            if tl_path.is_file():
                try:
                    timeline = json.loads(tl_path.read_text(encoding="utf-8"))
                except Exception:
                    timeline = None
            segments = []
            for s in (timeline or {}).get("segments") or []:
                segments.append({
                    "slot": s.get("slot") or "demo", "clipId": s.get("clipId") or "",
                    "inSec": s.get("inSec") or 0, "outSec": s.get("outSec") or 0,
                    "duration": s.get("duration") or 3, "motion": s.get("motion") or "快切卡点",
                    "voiceover": s.get("voiceover") or "", "subtitle": s.get("subtitle") or "",
                    "transition": s.get("transition") or "hard", "reason": s.get("reason") or "",
                })
            return self.send_json({"ok": True, "item": item, "timeline": timeline, "segments": segments}, HTTPStatus.CREATED)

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

        if path == "/api/ai/sync-cc":
            from .ai_client import sync_cc_config
            body = self.read_json()
            ok, res = sync_cc_config(
                target=str(body.get("target") or "primary"),
                provider_hint=str(body.get("providerHint") or ""),
                provider_id=str(body.get("providerId") or ""),
            )
            if not ok:
                return self.send_json({"ok": False, "error": str(res)}, HTTPStatus.BAD_REQUEST)
            return self.send_json({"ok": True, **res})

        if path == "/api/ai/quota":
            from .ai_client import fetch_api_quota
            body = self.read_json()
            return self.send_json(fetch_api_quota(body))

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

        m = re.fullmatch(r"/api/rea/analyze-5d/([\w.-]+)", path)
        if m:
            return self.send_json(_ensure_five_dim(m.group(1)))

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
            source_job_ids = [str(x).strip() for x in (body.get("sourceJobIds") or []) if str(x).strip()]
            if not source_job_id and not source_job_ids:
                return self.send_json({"ok": False, "error": "请先选择拆片源视频"}, HTTPStatus.BAD_REQUEST)
            product_id = str(body.get("productId") or "").strip()
            product_ids = [str(x).strip() for x in (body.get("productIds") or []) if str(x).strip()]
            product = store.get_item("products", product_id) if product_id else None
            ok, result = suggest_viral_themes(
                source_job_id,
                creative_direction=str(body.get("creativeDirection") or ""),
                product=product,
                source_job_ids=source_job_ids,
                product_ids=product_ids,
                count=body.get("count") or 5,
                angle_preset=str(body.get("anglePreset") or ""),
                avoid_themes=body.get("avoidThemes") or [],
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
            if product_id and not product:
                return self.send_json({"ok": False, "error": "绑定产品不存在或已删除，请重新选择产品"}, HTTPStatus.BAD_REQUEST)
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
                draft["complianceAudit"] = audit_compliance({"targetType": "script", "category": product.get("category", "") if product else "", "productId": product_id, "shots": draft.get("shots") or []})
                saved = store.upsert_item("creative_projects", draft, prefix="cr")
                return self.send_json({"ok": True, "item": saved})
            target_platform = str(body.get("targetPlatform") or "douyin").strip().lower()
            ok, result = generate_ai_creative(
                source_job_id,
                str(body.get("newTheme") or ""),
                product=product,
                target_engine=str(body.get("targetEngine") or "seedance-2.0"),
                target_platform=target_platform,
                creative_direction=str(body.get("creativeDirection") or ""),
                target_shots=int(body.get("targetShots") or 0),
                target_duration=str(body.get("targetDuration") or ""),
            )
            if not ok:
                return self.send_json({"ok": False, "error": result}, HTTPStatus.BAD_REQUEST)
            result["targetPlatform"] = target_platform
            result["complianceAudit"] = audit_compliance({"targetType": "script", "platform": target_platform, "category": product.get("category", "") if product else "", "productId": product_id, "shots": result.get("shots") or []})
            five_dim = _cached_five_dim(source_job_id)
            if five_dim:
                result["fiveDimConstraints"] = {
                    "diagnosis": five_dim.get("diagnosis"),
                    "soundscapeProfile": five_dim.get("soundscapeProfile"),
                    "pacingSummary": five_dim.get("pacingSummary"),
                    "fiveDimShots": five_dim.get("fiveDimShots"),
                }
            result = store.upsert_item("creative_projects", result, prefix="cr")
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

        if path == '/api/settings/test-video-api':
            try:
                from .video_client import test_connection
                return self.send_json(test_connection(self.read_json()))
            except Exception as exc:return self.send_json({'ok':False,'error':str(exc)},400)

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
            acc = add_qianchuan_account(aid, str(body.get("name") or ""), str(body.get("role") or "shop"))
            return self.send_json({"ok": True, "account": acc, "accounts": list_qianchuan_accounts()})

        if path == "/api/cloud/qianchuan-login":
            is_local = self.client_address[0] in ("127.0.0.1", "::1") and not self.headers.get("CF-Connecting-IP")
            if not is_local:
                return self.send_json({"ok": False, "error": "仅本机访问可打开千川登录浏览器"}, HTTPStatus.FORBIDDEN)
            from .cloud_vault import ensure_qianchuan_login_browser
            body = self.read_json() or {}
            res = ensure_qianchuan_login_browser(headless=False, role=str(body.get("role") or "shop"), account_id=str(body.get("accountId") or ""))
            return self.send_json(res, status=HTTPStatus.OK if res.get("ok") else HTTPStatus.BAD_REQUEST)

        if path == "/api/cloud/discover-accounts":
            from .cloud_vault import discover_qianchuan_accounts
            body = self.read_json() or {}
            res = discover_qianchuan_accounts(role=str(body.get("role") or "shop"), account_id=str(body.get("accountId") or ""))
            return self.send_json(res, status=HTTPStatus.OK if res.get("ok") else HTTPStatus.BAD_REQUEST)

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

        if path == "/api/ecom-visual/upload":
            from .ecom_visual import upload_ecom_image
            length = int(self.headers.get("Content-Length") or "0")
            if length <= 0 or length > 20 * 1024 * 1024:
                return self.send_json({"ok": False, "error": "图片大小需在 1B–20MB 之间"}, HTTPStatus.BAD_REQUEST)
            raw = self.rfile.read(length)
            name = urllib.parse.unquote(self.headers.get("X-Filename") or "product.png")
            role = self.headers.get("X-Role") or "white"
            try:
                return self.send_json({"ok": True, "image": upload_ecom_image(raw, name, role)})
            except ValueError as exc:
                return self.send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)

        if path == "/api/ecom-visual/plan":
            from .ecom_visual import plan_ecom_visual
            ok, result = plan_ecom_visual(self.read_json() or {})
            if not ok:
                return self.send_json({"ok": False, "error": str(result)}, HTTPStatus.BAD_REQUEST)
            return self.send_json({"ok": True, "item": result})

        if path == "/api/ecom-visual/generate-image":
            from .ecom_visual import generate_ecom_slot_image
            body = self.read_json() or {}
            ok, result = generate_ecom_slot_image(
                str(body.get("projectId") or ""),
                str(body.get("kind") or "main"),
                int(body.get("index") or 1),
                str(body.get("prompt") or ""),
            )
            if not ok:
                return self.send_json({"ok": False, "error": str(result)}, HTTPStatus.BAD_REQUEST)
            return self.send_json({"ok": True, **result})

        if path == "/api/ecom-visual/stitch-detail":
            from .ecom_visual import stitch_detail_long_image
            body = self.read_json() or {}
            ok, result = stitch_detail_long_image(str(body.get("projectId") or ""))
            if not ok:
                return self.send_json({"ok": False, "error": str(result)}, HTTPStatus.BAD_REQUEST)
            return self.send_json({"ok": True, **result})

        if path == "/api/media-tools/zip":
            import io
            import zipfile
            from .media_dedup import MEDIA_TOOLS_DIR
            body = self.read_json() or {}
            names = [Path(str(x)).name for x in (body.get("filenames") or []) if str(x).strip()]
            files = []
            root = MEDIA_TOOLS_DIR.resolve()
            for n in names:
                p = (MEDIA_TOOLS_DIR / n).resolve()
                if root in p.parents and p.is_file():
                    files.append(p)
            if not files:
                return self.send_json({"ok": False, "error": "没有可打包的成片文件"}, HTTPStatus.BAD_REQUEST)
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as zf:
                for p in files:
                    zf.write(p, arcname=p.name)
            data = buf.getvalue()
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "application/zip")
            self.send_header("Content-Disposition", 'attachment; filename="dedup_outputs.zip"')
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return

        if path == "/api/media-tools/upload":
            import uuid
            from .media_dedup import MEDIA_TOOLS_DIR
            length = int(self.headers.get("Content-Length") or "0")
            if length <= 0 or length > 500 * 1024 * 1024:
                return self.send_json({"ok": False, "error": "文件大小需在 1B–500MB 之间"}, HTTPStatus.BAD_REQUEST)
            raw_name = urllib.parse.unquote(self.headers.get("X-Filename") or "video.mp4")
            ext = Path(raw_name).suffix.lower() or ".mp4"
            up_dir = MEDIA_TOOLS_DIR / "uploads"
            up_dir.mkdir(parents=True, exist_ok=True)
            fname = f"src_{uuid.uuid4().hex[:10]}{ext}"
            dest = up_dir / fname
            remaining = length
            with dest.open("wb") as f:
                while remaining > 0:
                    chunk = self.rfile.read(min(1024 * 1024, remaining))
                    if not chunk:
                        break
                    f.write(chunk)
                    remaining -= len(chunk)
            return self.send_json({"ok": True, "filename": fname, "originalName": raw_name, "path": str(dest)})

        if path == "/api/media-tools/preview-frame":
            from .edit_media import media_path
            from .media_dedup import MEDIA_TOOLS_DIR, extract_preview_frame
            body = self.read_json() or {}
            try:
                src_path = None
                if body.get("uploadFilename"):
                    up_name = Path(str(body["uploadFilename"])).name
                    candidate = (MEDIA_TOOLS_DIR / "uploads" / up_name).resolve()
                    if (MEDIA_TOOLS_DIR / "uploads").resolve() in candidate.parents and candidate.is_file():
                        src_path = candidate
                elif body.get("assetId"):
                    aid = str(body["assetId"]).strip()
                    item = store.get_item("cloud_assets", aid) or store.get_item("storyboard_pool", aid)
                    if item:
                        src_path = media_path(item)
                if not src_path:
                    raise ValueError("找不到预览视频")
                return self.send_json({"ok": True, "image": extract_preview_frame(src_path)})
            except Exception as exc:
                return self.send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)

        if path == "/api/media-tools/process":
            from .edit_media import media_path
            from .media_dedup import MEDIA_TOOLS_DIR, process_video
            body = self.read_json() or {}
            try:
                sources: list[tuple[Path, str]] = []
                # 支持单条或批量本地上传 + 单条或批量素材库视频
                up_list = list(body.get("uploadFilenames") or [])
                if body.get("uploadFilename") and body["uploadFilename"] not in up_list:
                    up_list.insert(0, body["uploadFilename"])
                orig_map = body.get("originalNames") or {}
                for raw_up in up_list:
                    up_name = Path(str(raw_up)).name
                    candidate = (MEDIA_TOOLS_DIR / "uploads" / up_name).resolve()
                    if (MEDIA_TOOLS_DIR / "uploads").resolve() in candidate.parents and candidate.is_file():
                        prefix = str(orig_map.get(up_name) or body.get("originalName") or up_name)
                        sources.append((candidate, Path(prefix).stem))
                aid_list = list(body.get("assetIds") or [])
                if body.get("assetId") and body["assetId"] not in aid_list:
                    aid_list.insert(0, body["assetId"])
                for raw_aid in aid_list:
                    aid = str(raw_aid).strip()
                    item = store.get_item("cloud_assets", aid) or store.get_item("storyboard_pool", aid)
                    if item:
                        p = media_path(item)
                        sources.append((p, str(item.get("title") or p.stem)))
                if not sources:
                    raise ValueError("请先上传视频或从素材库选择至少一条视频")
                all_items = []
                first_md5 = ""
                for src_path, title_prefix in sources:
                    res = process_video(
                        src_path,
                        dedup_level=str(body.get("dedupLevel") or "standard"),
                        copies=int(body.get("copies") or 1),
                        mirror=bool(body.get("mirror", False)),
                        watermark_preset=str(body.get("watermarkPreset") or "none"),
                        watermark_mode=str(body.get("watermarkMode") or "delogo"),
                        custom_regions=body.get("customRegions") or [],
                        title_prefix=str(body.get("title") or "").strip() or title_prefix,
                    )
                    if not first_md5:
                        first_md5 = res.get("sourceMd5") or ""
                    all_items.extend(res.get("items") or [])
                return self.send_json({"ok": True, "sourceMd5": first_md5, "sourceCount": len(sources), "count": len(all_items), "items": all_items})
            except Exception as exc:
                return self.send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)

        if path == "/api/media-tools/save-local":
            from .media_dedup import save_output_to_local_library
            body = self.read_json() or {}
            try:
                saved = save_output_to_local_library(str(body.get("filename") or ""), str(body.get("title") or ""))
                return self.send_json({"ok": True, "item": saved})
            except Exception as exc:
                return self.send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)

        if path == "/api/cloud/auto-audit-all":
            from .compliance_batch import auto_audit_cloud_and_storyboard
            body = self.read_json() or {}
            res = auto_audit_cloud_and_storyboard(
                platform=str(body.get("platform") or "auto"),
                missing_only=bool(body.get("missingOnly", False)),
            )
            return self.send_json(res)

        if path == "/api/cloud/auto-tag-all":
            body = self.read_json()
            res = auto_tag_all_assets(vault=str(body.get("vault") or "qianchuan"))
            return self.send_json({"ok": True, **res})

        if path == "/api/cloud/reclassify-first-shot":
            body = self.read_json()
            items = list_cloud_assets(vault=str(body.get("vault") or "all"), account_id=str(body.get("accountId") or ""))
            selected = {str(x) for x in (body.get("assetIds") or [])}
            if selected:
                items = [x for x in items if str(x.get("id") or "") in selected]
            video_ids = [str(x["id"]) for x in items if str(x.get("mediaKind") or x.get("kind") or "") == "video"]
            from .asset_enrichment import enqueue_assets
            res = enqueue_assets(video_ids, missing_only=False, force_reclassify=True)
            return self.send_json({"ok": True, **res, "scanned": len(video_ids), "message": "已排队按首镜 0–3 秒重算未锁定视频；手动锁定类型保持不变。"})

        m = re.fullmatch(r"/api/cloud/assets/([\w.-]+)/auto-tag", path)
        if m:
            ok, result = auto_tag_cloud_asset(m.group(1))
            if not ok:
                return self.send_json({"ok": False, "error": str(result)}, HTTPStatus.BAD_REQUEST)
            return self.send_json({"ok": True, "item": result})

        m = re.fullmatch(r"/api/cloud/assets/([\w.-]+)/compliance-audit", path)
        if m:
            asset = store.get_item("cloud_assets", m.group(1))
            if not asset:
                return self.send_json({"ok": False, "error": "云库素材不存在"}, HTTPStatus.NOT_FOUND)
            body = self.read_json()
            text = " ".join(str(asset.get(k) or "") for k in ("title", "topicTag", "reviewNote", "ocrText", "subtitleText", "transcript"))
            product = next((p for p in store.list_items("products") if p.get("name") and p["name"] in text), None)
            frame_urls=[]; frame_error=""
            if body.get("deepReview") and asset.get("mediaKind", asset.get("kind")) == "video":
                try:
                    import base64, tempfile
                    from .edit_media import media_path
                    from .media_runtime import run as run_media
                    from .post_studio import FFMPEG, _probe
                    source=media_path(asset); duration=_probe(source)
                    if not FFMPEG or duration <= 0: raise RuntimeError("视频关键帧提取环境不可用")
                    with tempfile.TemporaryDirectory(prefix="compliance_frames_") as temp_dir:
                        for idx,ratio in enumerate((0.12,0.5,0.88),1):
                            target=Path(temp_dir)/("frame_%d.jpg"%idx)
                            proc=run_media([FFMPEG,"-v","error","-ss","%.3f"%(duration*ratio),"-i",str(source),"-frames:v","1","-vf","scale=640:-2","-q:v","5",str(target)],capture_output=True,text=True,timeout=45)
                            if proc.returncode==0 and target.is_file(): frame_urls.append("data:image/jpeg;base64,"+base64.b64encode(target.read_bytes()).decode("ascii"))
                    if not frame_urls: raise RuntimeError("没有提取到可审核关键帧")
                except Exception as exc: frame_error=str(exc)[:240]
            result = audit_compliance({"targetType": "video", "category": product.get("category", "") if product else asset.get("videoCategory", ""), "productId": product.get("id", "") if product else "", "text": text, "frameUrls":frame_urls, "deepReview": bool(body.get("deepReview"))})
            if frame_error: result["frameReview"]={"available":False,"detail":frame_error}
            elif frame_urls: result["frameReview"]={"available":True,"count":len(frame_urls),"detail":"已抽取视频关键帧用于模型复核"}
            asset["complianceAudit"] = result
            store.upsert_item("cloud_assets", asset, prefix="cv")
            return self.send_json({"ok": True, "item": asset, "report": result})

        if path == "/api/cloud/sync":
            res = sync_from_workbench()
            return self.send_json({"ok": True, **res})

        m = re.fullmatch(r"/api/cloud/assets/([\w.-]+)/relocate", path)
        if m:
            body = self.read_json()
            try:
                item = relocate_cloud_asset(
                    m.group(1),
                    target=str(body.get("target") or "local"),
                    account_id=str(body.get("accountId") or ""),
                    clip_category=str(body.get("clipCategory") or ""),
                    video_category=str(body.get("videoCategory") or ""),
                    ai_tag=str(body.get("aiTag") or ""),
                    topic_tag=str(body.get("topicTag") or ""),
                )
                if not item:
                    return self.send_json({"ok": False, "error": "云端素材不存在"}, HTTPStatus.NOT_FOUND)
                return self.send_json({"ok": True, "item": item})
            except Exception as exc:
                return self.send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)

        m=re.fullmatch(r"/api/cloud/assets/([\w.-]+)/upload-object",path)
        if m:
            try:
                from .object_storage import upload_asset
                return self.send_json({'ok':True,'item':upload_asset(m.group(1))})
            except LookupError as exc:return self.send_json({'ok':False,'error':str(exc)},404)
            except Exception as exc:return self.send_json({'ok':False,'error':str(exc)},400)

        if path == "/api/cloud/upload":
            length = int(self.headers.get("Content-Length") or "0")
            if length <= 0 or length > 500 * 1024 * 1024:
                return self.send_json({"ok": False, "error": "文件为空或超过 500MB"}, HTTPStatus.BAD_REQUEST)
            import tempfile
            fname=urllib.parse.unquote(self.headers.get('X-Filename') or 'upload.mp4')
            temp=None
            try:
                with tempfile.NamedTemporaryFile(dir=str(CLOUD_VAULT_DIR),prefix='upload_',suffix='.tmp',delete=False) as output:
                    temp=Path(output.name); remaining=length
                    while remaining:
                        chunk=self.rfile.read(min(65536,remaining))
                        if not chunk:raise ValueError('上传连接提前结束')
                        output.write(chunk);remaining-=len(chunk)
                item=save_uploaded_asset(fname,b'',source_path=temp)
                if store.get_settings().get('cloudProvider')!='local_vault':
                    from .object_storage import upload_asset
                    try:item=upload_asset(item['id'])
                    except Exception as exc:item['uploadWarning']=str(exc)
                return self.send_json({'ok':True,'item':item})
            except Exception as exc:return self.send_json({'ok':False,'error':str(exc)},400)
            finally:
                if temp:temp.unlink(missing_ok=True)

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
            body=self.read_json()
            try:
                from .video_client import generate_video
                item=generate_video(str(body.get('prompt') or ''),str(body.get('imageUrl') or ''),str(body.get('aspect') or '9:16'),int(body.get('duration') or 5),str(body.get('tag') or 'AI生视频'),timeout=240)
                return self.send_json({'ok':True,'item':item},HTTPStatus.CREATED)
            except Exception as exc: return self.send_json({'ok':False,'error':str(exc)},HTTPStatus.BAD_REQUEST)

        self.send_error(HTTPStatus.NOT_FOUND)

    # ---------------- PUT ----------------
    def do_PUT(self):
        parsed = urllib.parse.urlparse(self.path)
        path = urllib.parse.unquote(parsed.path)
        if not self._check_auth(path):
            return
        m = re.fullmatch(r"/api/compliance/rules/([\w.-]+)", path)
        if m:
            item = store.get_item("compliance_rules", m.group(1))
            if not item:
                return self.send_json({"ok": False, "error": "自定义规则不存在"}, HTTPStatus.NOT_FOUND)
            body = self.read_json()
            for key in ("title", "category", "severity", "terms", "matchType", "patterns", "exemptPatterns", "safeReplacements", "credentialRequired", "legalSource", "reason", "suggestion", "enabled"):
                if key in body: item[key] = body[key]
            return self.send_json({"ok": True, "item": store.upsert_item("compliance_rules", item, prefix="rule")})
        if handle_canvas(self, "PUT", path): return
        m = re.fullmatch(r"/api/ecom-visual/projects/([\w.-]+)", path)
        if m:
            from .ecom_visual import update_ecom_project
            saved = update_ecom_project(m.group(1), self.read_json() or {})
            if not saved:
                return self.send_json({"ok": False, "error": "电商视觉方案不存在"}, HTTPStatus.NOT_FOUND)
            return self.send_json({"ok": True, "item": saved})

        m = re.fullmatch(r"/api/remix/clips/([\w.-]+)", path)
        if m:
            item = store.get_item("storyboard_pool", m.group(1)) or store.get_item("remix_clips", m.group(1))
            if not item:
                return self.send_json({"ok": False, "error": "片段不存在"}, HTTPStatus.NOT_FOUND)
            body = self.read_json()
            for key in ("title", "slot", "tags", "start", "end", "inSec", "outSec"):
                if key in body: item[key] = body[key]
            if item.get("slot") not in ("hook", "pain", "demo", "scene", "contrast", "cta"):
                return self.send_json({"ok": False, "error": "槽位无效"}, HTTPStatus.BAD_REQUEST)
            item["saved"] = True
            from .storyboard_pool import save_pool_item
            saved = save_pool_item(item)
            if store.get_item("remix_clips", m.group(1)):
                store.upsert_item("remix_clips", saved, prefix="clip")
            return self.send_json({"ok": True, "item": saved})

        if path == "/api/canvas":
            body = self.read_json()
            body["id"] = "default"
            saved = store.upsert_item("canvas_graphs", body, prefix="cvs")
            return self.send_json({"ok": True, "canvas": saved})

        if path == "/api/ai/cc-providers":
            from urllib.parse import parse_qs, urlsplit
            from .ai_client import list_cc_providers
            qs = parse_qs(urlsplit(self.path).query)
            verified = qs.get("verified", [""])[0] in ("1", "true", "yes")
            return self.send_json({"ok": True, "providers": list_cc_providers(verified=verified)})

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
            if body.get("clearFallbackApiKey"):
                body["aiFallbackApiKey"] = ""
                body["aiFallbackBaseUrl"] = ""
                body["aiFallbackModel"] = ""
            else:
                for protected_key in ("aiFallbackApiKey", "aiFallbackBaseUrl", "aiFallbackModel"):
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
            if body.get("clearLibtvAccessKey"):
                body["libtvAccessKey"] = ""
            elif "libtvAccessKey" in body and not str(body.get("libtvAccessKey") or "").strip():
                body.pop("libtvAccessKey", None)
            saved = store.save_settings(body)
            bridge = sync_vlm_bridge(saved)
            saved_pub = dict(saved)
            key = str(saved_pub.pop("aiApiKey", "") or "")
            saved_pub["hasAiApiKey"] = bool(key)
            saved_pub["aiApiKeyMasked"] = (key[:4] + "…" + key[-4:]) if len(key) > 10 else ("***" if key else "")
            ikey = str(saved_pub.pop("imgApiKey", "") or "")
            saved_pub["hasImgApiKey"] = bool(ikey)
            saved_pub["imgApiKeyMasked"] = (ikey[:4] + "…" + ikey[-4:]) if len(ikey) > 10 else ("***" if ikey else "")
            for secret,flag in (("vidApiKey","hasVidApiKey"),("cloudSecretKey","hasCloudSecretKey"),("cloudAccessKey","hasCloudAccessKey"),("libtvAccessKey","hasLibtvAccessKey")):
                saved_pub[flag]=bool(saved_pub.pop(secret,''))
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
            saved = archive_reverse_pack_topic(m.group(1), self.read_json())
            if not saved:
                return self.send_json({"ok": False, "error": "爆点条目不存在"}, HTTPStatus.NOT_FOUND)
            return self.send_json({"ok": True, "item": saved})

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

        m = re.fullmatch(r"/api/hot-radar/([\w.-]+)", path)
        if m:
            from .hot_radar import delete_radar_items
            res = delete_radar_items([m.group(1)])
            if not res["deleted"]:
                return self.send_json({"ok": False, "error": "榜单素材不存在"}, HTTPStatus.NOT_FOUND)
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
            body = self.read_json()
            body["id"] = item_id
            if col == "scripts" and isinstance(body.get("shots"), list):
                body["totalDuration"] = round(sum(float(s.get("duration") or 0) for s in body["shots"]), 2)
            prefix = {"products": "prod", "scripts": "scr", "templates": "tpl"}[col]
            saved = store.upsert_item(col, body, prefix=prefix)
            return self.send_json({"ok": True, "item": saved})

        self.send_error(HTTPStatus.NOT_FOUND)

    # ---------------- DELETE ----------------
    def do_PATCH(self):
        parsed = urllib.parse.urlparse(self.path)
        path = urllib.parse.unquote(parsed.path)
        if not self._check_auth(path):
            return
        if handle_aigc(self, "PATCH", path): return
        self.send_error(HTTPStatus.NOT_FOUND)

    def do_DELETE(self):
        parsed = urllib.parse.urlparse(self.path)
        path = urllib.parse.unquote(parsed.path)
        if not self._check_auth(path):
            return
        m = re.fullmatch(r"/api/compliance/rules/([\w.-]+)", path)
        if m:
            item = store.get_item("compliance_rules", m.group(1))
            if not item or not item.get("custom"):
                return self.send_json({"ok": False, "error": "仅可删除自定义规则"}, HTTPStatus.NOT_FOUND)
            store.delete_item("compliance_rules", m.group(1))
            return self.send_json({"ok": True, "deleted": m.group(1)})
        wl = re.fullmatch(r"/api/compliance/whitelist/([\w.-]+)", path)
        if wl:
            store.delete_item("compliance_whitelist", wl.group(1))
            return self.send_json({"ok": True, "deleted": wl.group(1)})
        if handle_canvas(self, "DELETE", path): return
        m = re.fullmatch(r"/api/ecom-visual/projects/([\w.-]+)", path)
        if m:
            from .ecom_visual import update_ecom_project
            saved = update_ecom_project(m.group(1), self.read_json() or {})
            if not saved:
                return self.send_json({"ok": False, "error": "电商视觉方案不存在"}, HTTPStatus.NOT_FOUND)
            return self.send_json({"ok": True, "item": saved})

        m = re.fullmatch(r"/api/remix/clips/([\w.-]+)", path)
        if m:
            from .storyboard_pool import delete_pool_item
            if not delete_pool_item(m.group(1)):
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

        m = re.fullmatch(r"/api/hot-radar/([\w.-]+)", path)
        if m:
            from .hot_radar import delete_radar_items
            res = delete_radar_items([m.group(1)])
            if not res["deleted"]:
                return self.send_json({"ok": False, "error": "榜单素材不存在"}, HTTPStatus.NOT_FOUND)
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

        if handle_aigc(self, "DELETE", path): return

        self.send_error(HTTPStatus.NOT_FOUND)


def main() -> int:
    # 启动时自动同步已持久化的全局 API 到 8766 VLM 桥接文件，确保重启后一直沿用原 API
    sync_vlm_bridge()
    # 启动混剪自动清理守护线程：立即删除失败批次，并每 24 小时自动清理未保存到素材库的混剪素材
    from .remix_studio import start_auto_cleanup_daemon
    start_auto_cleanup_daemon()
    # 启动千川每日定时静默同步守护线程（每 24 小时自动同步各账户近 7 天消耗/ROI 数据）
    from .cloud_vault import start_daily_qianchuan_sync_daemon
    start_daily_qianchuan_sync_daemon(24.0)
    # 启动时后台对尚未合规检验的云端视频与混剪分镜自动补检打标
    import threading as _th
    def _startup_auto_audit() -> None:
        try:
            from .compliance_batch import auto_audit_cloud_and_storyboard
            auto_audit_cloud_and_storyboard(platform="auto", missing_only=True)
        except Exception:
            pass
    _th.Thread(target=_startup_auto_audit, name="cloud-auto-compliance", daemon=True).start()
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
