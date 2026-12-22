"""云端视频管理平台后端：
- 双库分离：1) 千川与工作台云库 (vault='qianchuan')  2) 独立本地上传库 (vault='local_uploads')
- 按主题类型框架 (videoCategory) 分类 + 独立「是否AI视频」(aiTag) 打标与筛选
- 千川统计周期实时同步（支持近7天/近14天/近30天/今日/昨日/自定义日期 + 3s/5s 完播率实时 CDP 只读抓取）
"""
from __future__ import annotations
import datetime
import json
import re
import time
import urllib.request
from pathlib import Path
from typing import Any

from .ai_client import call_llm, resolve_ai_config
from .config import CLOUD_VAULT_DIR, DATA_DIR, LOCAL_VAULT_DIR
from .rea_adapter import list_all_jobs
from .reverse_prompt import get_or_build_reverse_pack
from .store import now_iso, store

QIANCHUAN_DATA_DIR = Path("/Users/a11/WorkBuddy/KKK的MacBook Air/2026-11-17-19-28-14/千川素材抓取/data")
QIANCHUAN_SCRIPTS_DIR = Path("/Users/a11/WorkBuddy/KKK的MacBook Air/2026-11-17-19-28-14/千川素材抓取")
DEFAULT_QC_ACCOUNT_ID = "1870961139812364"
DEFAULT_QC_ACCOUNT_NAME = "太力官方保鲜袋-直播-美树-广东太力旗舰店-抖音"


def list_qianchuan_accounts() -> list[dict]:
    """合并默认主账户 + 本地 账户清单.csv + 用户手动添加的千川账户。"""
    import csv
    accounts: dict[str, dict] = {
        DEFAULT_QC_ACCOUNT_ID: {"id": DEFAULT_QC_ACCOUNT_ID, "name": DEFAULT_QC_ACCOUNT_NAME},
    }
    csv_path = QIANCHUAN_DATA_DIR / "账户清单.csv"
    if csv_path.exists():
        try:
            with csv_path.open("r", encoding="utf-8-sig", newline="") as f:
                for row in csv.DictReader(f):
                    aid = str(row.get("千川ID") or "").strip()
                    aname = str(row.get("账户名称") or "").strip()
                    if aid and aid not in accounts:
                        accounts[aid] = {"id": aid, "name": aname or aid}
        except Exception:
            pass
    for saved in store.list_items("qc_accounts"):
        aid = str(saved.get("id") or "").strip()
        if aid:
            accounts[aid] = {"id": aid, "name": str(saved.get("name") or aid).strip()}
    return list(accounts.values())


def add_qianchuan_account(account_id: str, account_name: str = "") -> dict:
    aid = str(account_id or "").strip()
    aname = str(account_name or "").strip() or f"千川账户 {aid}"
    return store.upsert_item("qc_accounts", {"id": aid, "name": aname}, prefix="qca")

THEME_CATEGORIES = ["产品演示", "剧情", "实验对比", "痛点场景", "口播干货", "开箱测评", "福利机制", "混剪快切"]

AI_TAGS = ["纯AI视频", "实拍+AI穿插", "纯实拍", "待标记"]


def _infer_ai_tag(title: str, tags_str: str = "", aigc_flag: bool = False) -> str:
    txt = f"{title} {tags_str}".lower()
    if aigc_flag or "纯ai" in txt or "全ai" in txt:
        return "纯AI视频"
    if "ai开头" in txt or "ai穿插" in txt or "ai片段" in txt or "+ai" in txt or "ai+" in txt or "ai" in txt:
        return "实拍+AI穿插"
    return "纯实拍"


def _resolve_period_dates(period: str, start_date: str = "", end_date: str = "") -> tuple[str, str, str]:
    today = datetime.date.today()
    p = (period or "7d").strip().lower()
    if p == "custom" and start_date and end_date:
        return start_date, end_date, f"{start_date} ~ {end_date}"
    if p == "today":
        s = today.isoformat()
        return s, s, f"今日（{s}）"
    if p == "yesterday":
        y = (today - datetime.timedelta(days=1)).isoformat()
        return y, y, f"昨日（{y}）"
    days = {"7d": 7, "14d": 14, "30d": 30}.get(p, 7)
    s = (today - datetime.timedelta(days=days - 1)).isoformat()
    e = today.isoformat()
    return s, e, f"近{days}天（{s} ~ {e}）"


def list_cloud_assets(
    vault: str = "qianchuan",
    account_id: str = "",
    q: str = "",
    theme_category: str = "",
    ai_tag: str = "",
    review_status: str = "",
) -> list[dict]:
    items = store.list_items("cloud_assets")
    # 按素材号（materialId）或整体素材签名（title + duration）去重，保留消耗更高/最新的记录
    dedup_map: dict[str, dict] = {}
    for it in items:
        mid = str(it.get("materialId") or "").strip()
        sig = f"mid:{mid}" if mid else f"td:{str(it.get('title') or '').strip()}|{round(float(it.get('duration') or 0), 1)}"
        prev = dedup_map.get(sig)
        if not prev or float(it.get("cost") or 0) >= float(prev.get("cost") or 0):
            dedup_map[sig] = it
    items = list(dedup_map.values())
    kw = (q or "").strip().lower()
    out = []
    for it in items:
        item_vault = it.get("vault") or ("local_uploads" if str(it.get("sourceKey") or "").startswith("upload:") else "qianchuan")
        if vault and vault != "all" and item_vault != vault:
            continue
        if account_id and account_id != "all":
            item_aid = str(it.get("accountId") or (DEFAULT_QC_ACCOUNT_ID if str(it.get("sourceKey") or "").startswith("qc:") else ""))
            if item_aid != account_id:
                continue
        if theme_category and theme_category != "全部" and (it.get("videoCategory") or "其他") != theme_category:
            continue
        if ai_tag and ai_tag != "全部" and (it.get("aiTag") or "待标记") != ai_tag:
            continue
        if review_status and review_status != "全部" and it.get("reviewStatus") != review_status:
            continue
        if kw:
            hay = " ".join([
                str(it.get("title") or ""),
                str(it.get("videoCategory") or ""),
                str(it.get("aiTag") or ""),
                str(it.get("shopTag") or ""),
                str(it.get("productName") or ""),
                str(it.get("topicTag") or ""),
                str(it.get("reviewNote") or ""),
            ]).lower()
            if not all(tok in hay for tok in kw.split()):
                continue
        out.append(it)
    return out


def sync_from_workbench() -> dict:
    """一键把工作台内已有的拆片原视频、AI 生成素材与自动剪辑成片归档到「千川与工作台云库」。"""
    existing = {str(x.get("sourceKey") or ""): x for x in store.list_items("cloud_assets") if x.get("sourceKey")}
    added = 0

    for j in list_all_jobs():
        skey = f"job:{j['id']}"
        if skey in existing:
            continue
        title = j.get("displayName") or j.get("ocrTitle") or j.get("filename") or j["id"]
        saved = store.upsert_item(
            "cloud_assets",
            {
                "vault": "qianchuan",
                "sourceKey": skey,
                "title": title,
                "assetType": "原片拆解",
                "videoCategory": "情景剧情",
                "aiTag": "待标记",
                "mediaKind": "image",
                "previewUrl": j.get("thumbUrl") or "",
                "downloadUrl": j.get("thumbUrl") or "",
                "duration": j.get("duration") or 0,
                "shopTag": "",
                "productName": "",
                "topicTag": "拆片原素材",
                "reviewStatus": "待审核",
                "reviewNote": "",
                "syncStatus": "本地已归档",
                "cloudUrl": "",
                "createdAt": now_iso(),
            },
            prefix="cv",
        )
        from .asset_enrichment import auto_enrich_asset
        auto_enrich_asset(saved["id"])
        added += 1

    for g in store.list_items("generations"):
        skey = f"gen:{g['id']}"
        if skey in existing:
            continue
        is_vid = g.get("kind") == "video"
        is_auto = bool(g.get("draftUrl"))
        saved = store.upsert_item(
            "cloud_assets",
            {
                "vault": "qianchuan",
                "sourceKey": skey,
                "title": (g.get("prompt") or g.get("tag") or g["id"])[:60],
                "assetType": "自动剪辑成片" if is_auto else ("AI生成视频" if is_vid else "AI生成图"),
                "videoCategory": "剧情反转" if is_auto else "其他",
                "aiTag": "纯AI视频",
                "mediaKind": "video" if is_vid else "image",
                "previewUrl": g.get("url") or "",
                "downloadUrl": g.get("url") or "",
                "draftUrl": g.get("draftUrl") or "",
                "srtUrl": g.get("srtUrl") or "",
                "duration": g.get("duration") or 0,
                "shopTag": "",
                "productName": "",
                "topicTag": g.get("tag") or "",
                "reviewStatus": "待审核",
                "reviewNote": "",
                "syncStatus": "本地已归档",
                "cloudUrl": "",
                "createdAt": g.get("createdAt") or now_iso(),
            },
            prefix="cv",
        )
        from .asset_enrichment import auto_enrich_asset
        auto_enrich_asset(saved["id"])
        added += 1

    all_items = store.list_items("cloud_assets")
    return {"added": added, "total": len(all_items)}


def save_uploaded_asset(filename: str, raw_bytes: bytes, *, source_path=None, video_category: str = "其他", ai_tag: str = "待标记") -> dict:
    """上传本地视频/图片到独立的「本地上传库」(vault='local_uploads')。"""
    safe_name = re.sub(r"[^\w.\u4e00-\u9fff-]+", "_", filename or f"upload_{int(time.time())}.mp4")
    ext = Path(safe_name).suffix.lower() or ".mp4"
    fname = f"up_{int(time.time() * 1000)}{ext}"
    if source_path:
        __import__('os').replace(str(source_path),str(CLOUD_VAULT_DIR/fname))
    else:(CLOUD_VAULT_DIR / fname).write_bytes(raw_bytes)
    is_vid = ext in (".mp4", ".mov", ".webm", ".mkv", ".m4v")
    is_audio = ext in (".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg")
    url = f"/api/cloud/file/{fname}"
    saved = store.upsert_item(
        "cloud_assets",
        {
            "vault": "local_uploads",
            "sourceKey": f"upload:{fname}",
            "title": Path(safe_name).stem,
            "assetType": "本地上传",
            "videoCategory": video_category or "其他",
            "aiTag": ai_tag or "待标记",
            "mediaKind": "video" if is_vid else "audio" if is_audio else "image",
            "previewUrl": url,
            "downloadUrl": url,
            "duration": 0,
            "shopTag": "本地上传库",
            "productName": "",
            "topicTag": "",
            "reviewStatus": "待审核",
            "reviewNote": "",
            "syncStatus": "本地上传库",
            "cloudUrl": "",
            "createdAt": now_iso(),
        },
        prefix="cv",
    )
    from .asset_enrichment import auto_enrich_asset
    auto_enrich_asset(saved["id"])
    return saved


def update_cloud_asset(asset_id: str, patch: dict) -> dict | None:
    item = store.get_item("cloud_assets", asset_id)
    if not item:
        return None
    for k in ("title", "clipCategory", "videoCategory", "firstShotHookType", "categoryL2", "aiTag", "shopTag", "productName", "topicTag", "reviewStatus", "reviewNote", "accountId", "accountName", "storageTarget"):
        if k in patch:
            item[k] = str(patch[k] or "").strip()
    if "title" in patch:
        item["titleLocked"] = True
    if "videoCategory" in patch or "firstShotHookType" in patch:
        value = str(patch.get("firstShotHookType") or patch.get("videoCategory") or "").strip()
        if value in THEME_CATEGORIES:
            item["videoCategory"] = value
            item["firstShotHookType"] = value
            item["categoryLocked"] = True
    item["updatedAt"] = now_iso()
    return store.upsert_item("cloud_assets", item, prefix="cv")


def delete_cloud_assets(asset_ids: list[str], delete_local_file: bool = True) -> dict:
    """Remove cloud metadata and only unlink managed files with no remaining references."""
    from .config import DATA_DIR
    ids = list(dict.fromkeys(str(value).strip() for value in asset_ids if str(value).strip()))
    if not ids or len(ids) > 500:
        raise ValueError("请选择 1–500 条素材")
    items = {str(item.get("id")): item for item in store.list_items("cloud_assets") if item.get("id")}
    missing = [item_id for item_id in ids if item_id not in items]
    if missing:
        raise ValueError("部分素材已不存在：" + "、".join(missing[:5]))
    candidate_paths = {}
    for item_id in ids:
        item = items[item_id]
        for value in (item.get("mediaPath"), item.get("localPath")):
            if value:
                path = Path(str(value)).expanduser().resolve()
                if path.is_file():
                    candidate_paths.setdefault(str(path), set()).add(item_id)
        for value in (item.get("previewUrl"), item.get("downloadUrl"), item.get("cloudUrl"), item.get("videoUrl")):
            name = Path(str(value or "").split("?", 1)[0]).name
            if name and (CLOUD_VAULT_DIR / name).is_file():
                path = (CLOUD_VAULT_DIR / name).resolve()
                candidate_paths.setdefault(str(path), set()).add(item_id)
    for item_id in ids:
        store.delete_item("cloud_assets", item_id)
    freed = 0
    removed_files = []
    if delete_local_file:
        roots = tuple(path.resolve() for path in (CLOUD_VAULT_DIR, LOCAL_VAULT_DIR, DATA_DIR / "media_cache"))
        references = []
        for collection in ("cloud_assets", "generations", "post_sources", "remix_clips", "storyboard_pool", "canvas_graphs", "remix_batches"):
            references.extend(store.list_items(collection))
        for raw_path, deleted_ids in candidate_paths.items():
            path = Path(raw_path).resolve()
            if not path.is_file() or not any(root == path or root in path.parents for root in roots):
                continue
            key_values = {str(path)}
            if any(_asset_references_path(item, key_values, path) for item in references):
                continue
            size = path.stat().st_size
            path.unlink(missing_ok=True)
            freed += size
            removed_files.append(path.name)
    return {"ok": True, "deletedCount": len(ids), "freedBytes": freed, "freedMB": round(freed / 1048576, 2), "removedFiles": removed_files}


def _asset_references_path(item: dict, keys: set[str], path: Path) -> bool:
    for field in ("mediaPath", "localPath"):
        value = item.get(field)
        if value:
            try:
                if Path(str(value)).expanduser().resolve() == path:
                    return True
            except (OSError, ValueError):
                pass
    name = path.name
    for field in ("previewUrl", "downloadUrl", "cloudUrl", "videoUrl", "url"):
        value = str(item.get(field) or "").split("?", 1)[0]
        if value and (value == str(path) or Path(value).name == name):
            return True
    return False


def relocate_cloud_asset(asset_id: str, target: str = "local", account_id: str = "", clip_category: str = "", video_category: str = "", ai_tag: str = "", topic_tag: str = "") -> dict | None:
    """Copy a local asset into the selected local/account vault and persist its classification."""
    item = store.get_item("cloud_assets", asset_id)
    if not item:
        return None
    from .edit_media import media_path
    source = media_path(item)
    account_id = re.sub(r"[^A-Za-z0-9_-]+", "_", str(account_id or "").strip())
    if target.startswith("account:"):
        account_id = re.sub(r"[^A-Za-z0-9_-]+", "_", target.split(":", 1)[1]) or account_id
    if account_id:
        account = next((x for x in list_qianchuan_accounts() if str(x.get("id")) == account_id), None)
        if not account:
            raise ValueError("千川账户不存在：" + account_id)
        target_key = "account:" + account_id
        root = LOCAL_VAULT_DIR / "accounts" / account_id
        item["accountId"] = account_id
        item["accountName"] = str(account.get("name") or account_id)
        item["vault"] = "qianchuan"
    else:
        target_key = "local"
        root = LOCAL_VAULT_DIR / "local"
        item["accountId"] = ""
        item["accountName"] = "本地库"
        item["vault"] = "local_uploads"
    category = re.sub(r"[^\w\u4e00-\u9fff-]+", "_", str(clip_category or item.get("clipCategory") or item.get("assetType") or "未分类").strip()) or "未分类"
    folder = root / category
    folder.mkdir(parents=True, exist_ok=True)
    source_name = source.name
    prefix = str(item["id"]) + "_"
    while source_name.startswith(prefix): source_name = source_name[len(prefix):]
    destination = folder / (prefix + source_name)
    if source.resolve() != destination.resolve():
        import shutil
        shutil.copy2(source, destination)
        for suffix in ('.srt', '.vtt'):
            sidecar = source.with_suffix(suffix)
            if sidecar.is_file(): shutil.copy2(sidecar, destination.with_suffix(suffix))
        subtitles = source.with_name(source.stem + '_subtitles.srt')
        if subtitles.is_file(): shutil.copy2(subtitles, destination.with_suffix('.srt'))
    item.update({"clipCategory": clip_category or item.get("clipCategory") or "切片混剪", "videoCategory": video_category or item.get("videoCategory") or "其他", "aiTag": ai_tag or item.get("aiTag") or "待标记", "topicTag": topic_tag or item.get("topicTag") or "", "storageTarget": target_key, "localPath": str(destination), "syncStatus": "已归类落盘"})
    return store.upsert_item("cloud_assets", item, prefix="cv")


def archive_generated_asset(path, title: str, clip_category: str, storage_target: str = "local", account_id: str = "", video_category: str = "其他", ai_tag: str = "实拍+AI穿插", topic_tag: str = "", preview_url: str = "", download_url: str = "", duration: float = 0) -> dict:
    """Register a generated edit in cloud metadata, then copy it into its chosen local vault."""
    path = Path(path).resolve()
    if not path.is_file() or DATA_DIR.resolve() not in path.parents:
        raise ValueError("成片路径必须位于工作台 data 目录")
    target = str(storage_target or "local")
    if target != "local":
        if target.startswith("account:"):
            account_id = target.split(":", 1)[1]
        target = "account:" + str(account_id)
    item = store.upsert_item("cloud_assets", {
        "title": str(title or path.stem), "vault": "local_uploads","sourceKey": "edit:"+path.stem,
        "assetType": str(clip_category), "clipCategory": str(clip_category), "mediaKind": "video","kind":"video",
        "previewUrl": preview_url,"downloadUrl": download_url,"mediaPath":str(path),
        "videoCategory":str(video_category or "其他"),"aiTag":str(ai_tag or "待标记"),"topicTag":str(topic_tag or ""),
        "shopTag":"","reviewStatus":"待审核","reviewNote":"","duration":float(duration or 0),"syncStatus":"本地云仓","createdAt":now_iso()
    },prefix="cv")
    saved=relocate_cloud_asset(item["id"],target=target,account_id=account_id,clip_category=clip_category,video_category=video_category,ai_tag=ai_tag,topic_tag=topic_tag)
    if not saved: raise RuntimeError("成片已生成，但归档记录未能创建")
    return saved


def auto_tag_cloud_asset(asset_id: str) -> tuple[bool, dict | str]:
    from .asset_enrichment import _enrich_sync
    return _enrich_sync(asset_id)

    """用全局 AI 自动识别视频标题（无标题则按视频主题提炼）、主题类型框架、是否 AI 视频与检索标签。"""
    item = store.get_item("cloud_assets", asset_id)
    if not item:
        return False, "云端素材不存在"

    base_url, api_key, model, _ = resolve_ai_config(prefer_text_model=True)
    if not (base_url and api_key and model):
        return False, "尚未配置全局 API：请先在「API 配置」配置模型"

    context_bits = [
        f"当前名称：{item.get('title') or ''}",
        f"已有主题类型：{item.get('videoCategory') or '未分类'}",
        f"已有AI属性：{item.get('aiTag') or '待标记'}",
        f"店铺/产品：{item.get('shopTag') or item.get('productName') or '未填'}",
        f"已有标签/备注：{item.get('topicTag') or ''} {item.get('reviewNote') or ''}",
    ]
    skey = str(item.get("sourceKey") or "")
    if skey.startswith("job:"):
        pack = get_or_build_reverse_pack(skey[4:])
        if pack:
            vo = str((pack.get("scriptDetail") or {}).get("fullVoiceoverText") or "")[:900]
            titles = (pack.get("scriptDetail") or {}).get("persistentTitles") or []
            if titles:
                context_bits.append(f"画面识别标题：{'；'.join(titles[:3])}")
            if vo:
                context_bits.append(f"实测口播字幕：\n{vo}")

    prompt = (
        "你是资深短视频内容编导与媒资归档专家。请根据下方素材信息，自动识别：\n"
        "1. title：视频标题（若画面或信息里已有明确标题就保留；若无标题，则按视频核心主题提炼 10–20 字标题）；\n"
        f"2. videoCategory：按素材的主题类型框架选最贴切的一项（从 {THEME_CATEGORIES} 中选）；\n"
        f"3. aiTag：判断是否为 AI 视频（从 {AI_TAGS} 中选：纯AI视频 / 实拍+AI穿插 / 纯实拍 / 待标记）；\n"
        "4. tags：3–5 个精准检索标签数组。\n\n"
        + "\n".join(context_bits)
        + "\n\n请严格返回纯 JSON（不要 markdown 代码块）：\n"
        '{"title": "", "videoCategory": "", "aiTag": "", "tags": ["标签1", "标签2", "标签3"]}'
    )
    ok_llm, raw, _ = call_llm(
        "你是短视频媒资打标专家，只返回合法 JSON。",
        [{"type": "text", "text": prompt}],
        prefer_text_model=True,
        timeout=50,
        temperature=0.3,
    )
    if not ok_llm:
        return False, f"AI 自动打标失败：{raw}"
    try:
        cleaned = raw.strip()
        if "```" in cleaned:
            for part in cleaned.split("```"):
                p = part.strip()
                if p.startswith("json"):
                    p = p[4:].strip()
                if p.startswith("{"):
                    cleaned = p
                    break
        parsed = json.loads(cleaned)
    except Exception as exc:
        return False, f"解析打标结果失败：{exc}"

    if parsed.get("title"):
        item["title"] = str(parsed["title"]).strip()
    if parsed.get("videoCategory"):
        item["videoCategory"] = str(parsed["videoCategory"]).strip()
    if parsed.get("aiTag") in AI_TAGS:
        item["aiTag"] = str(parsed["aiTag"]).strip()
    if isinstance(parsed.get("tags"), list):
        tags = [str(x).strip() for x in parsed["tags"] if str(x).strip()]
        if tags:
            item["topicTag"] = "、".join(tags[:5])
    item["autoTaggedAt"] = now_iso()
    item["updatedAt"] = now_iso()
    saved = store.upsert_item("cloud_assets", item, prefix="cv")
    return True, saved


def auto_tag_all_assets(vault: str = "qianchuan") -> dict:
    items = list_cloud_assets(vault=vault)
    from .asset_enrichment import enqueue_assets
    result = enqueue_assets([it["id"] for it in items], missing_only=True)
    return {"tagged": result["queued"], "failed": 0, "skipped": result["skipped"], "total": len(items), "async": True}


def _try_live_cdp_qianchuan_fetch(aavid: str, start_date: str, end_date: str, max_count: int = 500) -> tuple[bool, list[dict] | str]:
    """若本地千川 Chrome CDP (127.0.0.1:9333) 在线，只读按选定账户(aavid)与翻页上限拉取消耗/ROI/CTR/3s/5s 完播率。"""
    try:
        urllib.request.urlopen("http://127.0.0.1:9333/json/version", timeout=2).read()
    except Exception:
        return False, "千川浏览器登录态（端口 9333）未启动"

    try:
        import sys
        _sp = "/Users/a11/b/lib/python3.15/site-packages"
        if _sp not in sys.path:
            sys.path.insert(0, _sp)
        import websocket  # type: ignore
        if str(QIANCHUAN_SCRIPTS_DIR) not in sys.path:
            sys.path.insert(0, str(QIANCHUAN_SCRIPTS_DIR))
        from qc_material import ORIGIN, close_tab, create_background_tab  # type: ignore
    except Exception as exc:
        return False, f"本地千川抓取模块不可用：{exc}"

    use_aavid = str(aavid or DEFAULT_QC_ACCOUNT_ID).strip()
    max_pages = max(1, min(30, (int(max_count or 100) + 99) // 100))
    metrics = ",".join([
        "stat_cost",
        "total_prepay_and_pay_order_roi2",
        "prepay_and_pay_order_roi",
        "ctr",
        "play_duration_3s_rate",
        "play_duration_5s_rate",
        "play_over_rate",
    ])
    fetch_js = (
        "(async () => {"
        "  const q = window.QCHttpRequest;"
        "  if (!q) return {err: 'no QCHttpRequest'};"
        f"  const all = []; let total = 0; const maxPages = {max_pages};"
        "  for (let page = 1; page <= maxPages; page++) {"
        f"    const params = {{page, pageSize:100, orderBy:1, field:'stat_cost', queryString:'', source:'', tags:'', imageModes:'', analysisType:'', from:2, metrics:'{metrics}', metricsStartTime:'{start_date} 00:00:00', metricsEndTime:'{end_date} 23:59:59', auditStatuses:'', materialDeliveryStatus:'', aavid:'{use_aavid}'}};"
        "    const r = await q.ajax({url:'/ad/api/creation/material/video-list', method:'GET', params}, {needCaptureError:false, checkStatusCode:false});"
        "    const d = (r && r.data) ? r.data : {};"
        "    const rows = d.personalVideos || d.videos || d.list || [];"
        "    if (d.total) total = Number(d.total) || total;"
        "    all.push(...rows);"
        "    if (!d.hasMore || rows.length < 100) break;"
        "    await new Promise(res => setTimeout(res, 600));"
        "  }"
        "  return {total, list: all};"
        "})()"
    )
    tid, ws_url = create_background_tab()
    ws = websocket.create_connection(ws_url, timeout=1, suppress_origin=True)
    mid = [0]

    def send(method: str, params: dict | None = None) -> int:
        mid[0] += 1
        ws.send(json.dumps({"id": mid[0], "method": method, "params": params or {}}))
        return mid[0]

    def drain(sec: float) -> None:
        end_t = time.time() + sec
        while time.time() < end_t:
            try:
                ws.recv()
            except Exception:
                pass

    def evaluate(expr: str, sec: float = 90.0) -> Any:
        rid = send("Runtime.evaluate", {"expression": expr, "returnByValue": True, "awaitPromise": True, "userGesture": True})
        end_t = time.time() + sec
        while time.time() < end_t:
            try:
                msg = json.loads(ws.recv())
            except Exception:
                continue
            if msg.get("id") == rid:
                return msg.get("result", {}).get("result", {}).get("value")
        return None

    try:
        send("Page.enable")
        send("Runtime.enable")
        send("Page.navigate", {"url": f"{ORIGIN}/creative/material-management/video-library?aavid={use_aavid}"})
        drain(14)
        res = evaluate(fetch_js, max(45.0, max_pages * 8.0))
        if isinstance(res, dict) and isinstance(res.get("list"), list) and res["list"]:
            return True, res["list"]
        return False, f"千川接口未返回素材列表：{str(res)[:160]}"
    except Exception as exc:
        return False, f"实时拉取异常：{exc}"
    finally:
        try:
            ws.close()
        except Exception:
            pass
        close_tab(tid)


def _extract_metric_num(stats: dict, keys: tuple[str, ...]) -> float | None:
    if not isinstance(stats, dict):
        return None
    for grp in ("metrics", "normalStatsData", "roi2StatsData", "playStatsData", "videoStatsData"):
        g = stats.get(grp)
        if isinstance(g, dict):
            for k in keys:
                v = g.get(k)
                if isinstance(v, dict) and v.get("value") not in (None, ""):
                    try:
                        return round(float(v["value"]), 2)
                    except Exception:
                        pass
                elif v not in (None, ""):
                    try:
                        return round(float(v), 2)
                    except Exception:
                        pass
    return None


def _normalize_rate(value: float | None) -> float | None:
    if value is None:
        return None
    number = float(value)
    return round(number * 100 if 0 <= number <= 1 else number, 2)


def sync_from_qianchuan(
    account_id: str = "",
    period: str = "7d",
    start_date: str = "",
    end_date: str = "",
    max_count: int = 500,
) -> dict:
    """按所选千川账户(严格隔离) + 统计周期 + 同步条数上限拉取素材（优先 9333 实时只读拉取含 3s/5s 完播率）。"""
    use_aid = str(account_id or DEFAULT_QC_ACCOUNT_ID).strip()
    if use_aid == "all":
        use_aid = DEFAULT_QC_ACCOUNT_ID
    acc_map = {a["id"]: a["name"] for a in list_qianchuan_accounts()}
    use_aname = acc_map.get(use_aid, f"千川账户 {use_aid}")

    s_date, e_date, period_label = _resolve_period_dates(period, start_date, end_date)
    live_ok, live_res = _try_live_cdp_qianchuan_fetch(use_aid, s_date, e_date, max_count=max_count)
    notice = ""

    rows_batches: list[list[dict]] = []
    if live_ok and isinstance(live_res, list):
        rows_batches.append(live_res)
        notice = f"已从账户【{use_aname[:18]}】实时同步 {period_label} 共 {len(live_res)} 条（含消耗/ROI/3s/5s 完播率）"
    else:
        if use_aid == DEFAULT_QC_ACCOUNT_ID and QIANCHUAN_DATA_DIR.exists():
            notice = f"{live_res}；当前展示【{use_aname[:16]}】本地快照（打开千川登录态后可按所选周期实时拉取最多 {max_count} 条）"
            candidates = sorted(QIANCHUAN_DATA_DIR.glob("_tagged_*.json"), reverse=True) + sorted(QIANCHUAN_DATA_DIR.glob("grab_full_*.json"), reverse=True)[:2]
            for jf in candidates:
                try:
                    raw = json.loads(jf.read_text(encoding="utf-8"))
                    rows = raw if isinstance(raw, list) else (raw.get("list") or raw.get("data") or [])
                    if isinstance(rows, list) and rows:
                        rows_batches.append(rows)
                except Exception:
                    continue
        else:
            notice = f"{live_res}；账户【{use_aname[:18]}】暂无本地快照，打开千川登录态（9333）后点「按周期同步」即可拉取该账户独立素材"

    existing_by_skey = {str(x.get("sourceKey") or ""): x for x in store.list_items("cloud_assets") if x.get("sourceKey")}
    added = 0
    updated = 0
    enrich_ids: list[str] = []
    seen_ids: set[str] = set()

    for rows in rows_batches:
        for r in rows:
            if not isinstance(r, dict):
                continue
            mid = str(r.get("materialId") or r.get("id") or r.get("material_id") or r.get("video_id") or "").strip()
            title = str(r.get("title") or r.get("name") or r.get("filename") or mid).strip()
            if not mid or mid in seen_ids:
                continue
            seen_ids.add(mid)
            # 严格按账户隔离 sourceKey，兼容迁移旧的 qc:{mid}
            skey = f"qc:{use_aid}:{mid}"
            legacy_skey = f"qc:{mid}"
            ex_hit = existing_by_skey.get(skey) or (existing_by_skey.get(legacy_skey) if use_aid == DEFAULT_QC_ACCOUNT_ID else None)

            fdir = QIANCHUAN_DATA_DIR / "frames" / mid
            local_mp4 = fdir / "v.mp4"
            local_jpg = next((fdir / n for n in ("a.jpg", "b.jpg", "timeline.jpg") if (fdir / n).exists()), None)
            poster_url = f"/api/cloud/qc-media/{mid}/{local_jpg.name}" if local_jpg else ""
            if local_mp4.exists():
                media_kind = "video"
                preview_url = f"/api/cloud/qc-media/{mid}/v.mp4"
            elif poster_url:
                media_kind = "image"
                preview_url = poster_url
            else:
                media_kind = "image"
                preview_url = str(r.get("cover_url") or r.get("poster_url") or r.get("thumb") or "")

            stats = r.get("materialStatsData") or {}
            cost_val = float(r.get("cost") or _extract_metric_num(stats, ("statCost", "stat_cost")) or 0)
            roi_val = float(r.get("roi") or _extract_metric_num(stats, ("totalPrepayAndPayOrderRoi2", "prepayAndPayOrderRoi", "roi")) or 0)
            ctr_val = float(r.get("ctr") or _extract_metric_num(stats, ("ctr",)) or 0)
            p3_val = _normalize_rate(_extract_metric_num(stats, ("playDuration3sRate", "play_duration_3s_rate", "play3sRate", "play3s")))
            if p3_val is None and r.get("play3s") not in (None, ""):
                p3_val = _normalize_rate(float(r["play3s"]))
            p5_val = _normalize_rate(_extract_metric_num(stats, ("playDuration5sRate", "play_duration_5s_rate", "play5sRate", "play5s")))
            if p5_val is None and r.get("play5s") not in (None, ""):
                p5_val = _normalize_rate(float(r["play5s"]))

            tags_raw = r.get("tags") or []
            tags_str = "、".join([str(x).strip() for x in tags_raw if str(x).strip()]) if isinstance(tags_raw, list) else str(tags_raw or "")
            ai_tag = _infer_ai_tag(title, tags_str, bool(r.get("aigc")))
            theme_cat = str(r.get("type") or "").strip() or "其他"

            if ex_hit:
                ex = dict(ex_hit)
                ex["vault"] = "qianchuan"
                ex["sourceKey"] = skey
                ex["accountId"] = use_aid
                ex["accountName"] = use_aname
                if preview_url:
                    ex["mediaKind"] = media_kind
                    ex["previewUrl"] = preview_url
                    ex["posterUrl"] = poster_url
                    ex["downloadUrl"] = preview_url
                if not ex.get("aiTag") or ex.get("aiTag") == "待标记":
                    ex["aiTag"] = ai_tag
                if theme_cat != "其他" and (not ex.get("videoCategory") or ex.get("videoCategory") == "其他"):
                    ex["videoCategory"] = theme_cat
                if live_ok or not ex.get("qcCost"):
                    ex["qcCost"] = round(cost_val, 2)
                if live_ok or not ex.get("qcRoi"):
                    ex["qcRoi"] = round(roi_val, 2)
                if live_ok or not ex.get("qcCtr"):
                    ex["qcCtr"] = round(ctr_val, 2)
                if p3_val is not None:
                    ex["qcPlay3s"] = p3_val
                if p5_val is not None:
                    ex["qcPlay5s"] = p5_val
                if p3_val is not None or p5_val is not None:
                    ex["qcMetricSource"] = "千川视频素材列表接口" if live_ok else "千川本地快照字段"
                ex["qcPeriod"] = period_label
                saved = store.upsert_item("cloud_assets", ex, prefix="cv")
                if not saved.get("firstShotHookType") or not saved.get("contentSummary"):
                    enrich_ids.append(saved["id"])
                updated += 1
                continue

            saved = store.upsert_item(
                "cloud_assets",
                {
                    "vault": "qianchuan",
                    "sourceKey": skey,
                    "accountId": use_aid,
                    "accountName": use_aname,
                    "title": title,
                    "assetType": "千川素材",
                    "videoCategory": theme_cat,
                    "aiTag": ai_tag,
                    "mediaKind": media_kind,
                    "previewUrl": preview_url,
                    "posterUrl": poster_url,
                    "downloadUrl": preview_url,
                    "duration": float(r.get("dur") or r.get("duration") or 0),
                    "qcCost": round(cost_val, 2),
                    "qcRoi": round(roi_val, 2),
                    "qcCtr": round(ctr_val, 2),
                    "qcPlay3s": p3_val,
                    "qcPlay5s": p5_val,
                    "qcMetricSource": "千川视频素材列表接口" if live_ok else "千川本地快照字段",
                    "qcPeriod": period_label,
                    "shopTag": use_aname[:20],
                    "productName": "",
                    "topicTag": tags_str,
                    "reviewStatus": "待审核",
                    "reviewNote": str(r.get("evidence") or "")[:120],
                    "syncStatus": "千川已同步" if live_ok else "千川本地快照",
                    "cloudUrl": "",
                    "createdAt": str(r.get("created") or r.get("createTime") or now_iso()),
                },
                prefix="cv",
            )
            enrich_ids.append(saved["id"])
            added += 1

    all_acc = list_cloud_assets(vault="qianchuan", account_id=use_aid)
    enrichment = {"queued": 0, "skipped": 0}
    if enrich_ids:
        try:
            from .asset_enrichment import enqueue_assets
            enrichment = enqueue_assets(enrich_ids, missing_only=True)
        except Exception:
            enrichment = {"queued": 0, "skipped": len(enrich_ids)}
    return {
        "ok": True,
        "live": live_ok,
        "accountId": use_aid,
        "accountName": use_aname,
        "period": period,
        "periodLabel": period_label,
        "notice": notice,
        "added": added,
        "updated": updated,
        "enrichmentQueued": enrichment.get("queued", 0),
        "total": len(all_acc),
    }
