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


def list_qianchuan_accounts(role: str = "") -> list[dict]:
    """合并默认主账户 + 本地 账户清单.csv + 自动识别/手动添加的千川账户，附带账号类型（shop=店铺账号 / talent=达人账号）。"""
    import csv
    accounts: dict[str, dict] = {
        DEFAULT_QC_ACCOUNT_ID: {"id": DEFAULT_QC_ACCOUNT_ID, "name": DEFAULT_QC_ACCOUNT_NAME, "role": "shop"},
    }
    csv_path = QIANCHUAN_DATA_DIR / "账户清单.csv"
    if csv_path.exists():
        try:
            with csv_path.open("r", encoding="utf-8-sig", newline="") as f:
                for row in csv.DictReader(f):
                    aid = str(row.get("千川ID") or "").strip()
                    aname = str(row.get("账户名称") or "").strip()
                    if aid and aid not in accounts:
                        accounts[aid] = {"id": aid, "name": aname or aid, "role": "shop"}
        except Exception:
            pass
    for saved in store.list_items("qc_accounts"):
        aid = str(saved.get("id") or "").strip()
        if aid:
            accounts[aid] = {
                "id": aid,
                "name": str(saved.get("name") or aid).strip(),
                "role": str(saved.get("role") or "shop").strip() or "shop",
            }
    rows = list(accounts.values())
    if role in ("shop", "talent"):
        rows = [x for x in rows if x.get("role") == role]
    return rows


def add_qianchuan_account(account_id: str, account_name: str = "", role: str = "shop") -> dict:
    aid = str(account_id or "").strip()
    aname = str(account_name or "").strip() or f"千川账户 {aid}"
    use_role = role if role in ("shop", "talent") else "shop"
    return store.upsert_item("qc_accounts", {"id": aid, "name": aname, "role": use_role}, prefix="qca")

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
        item_aid = str(it.get("accountId") or (DEFAULT_QC_ACCOUNT_ID if str(it.get("sourceKey") or "").startswith("qc:") else "")).strip()
        mid = str(it.get("materialId") or "").strip()
        if not mid:
            skey = str(it.get("sourceKey") or "")
            if skey.startswith("qc:"):
                mid = skey.rsplit(":", 1)[-1].strip()
        sig = f"{item_aid}:mid:{mid}" if mid else f"{item_aid}:td:{str(it.get('title') or '').strip()}|{round(float(it.get('duration') or 0), 1)}"
        prev = dedup_map.get(sig)
        it_cost = float(it.get("qcCost") or it.get("cost") or 0)
        prev_cost = float((prev or {}).get("qcCost") or (prev or {}).get("cost") or 0)
        if not prev or it_cost >= prev_cost:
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
    try:
        from .compliance_batch import auto_audit_item
        auto_audit_item("cloud_assets", saved["id"], platform="all")
    except Exception:
        pass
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


QIANCHUAN_ORIGIN = "https://qianchuan.jinritemai.com"
QIANCHUAN_CDP_PORT = 9333
QIANCHUAN_PROFILE_DIR = DATA_DIR / "chrome_qianchuan_profile"
QIANCHUAN_SLOTS_FILE = DATA_DIR / "qianchuan_browser_slots.json"


def _account_browser_slot(account_id: str = "", role: str = "shop") -> tuple[int, Path]:
    """每个千川账户绑定独立的 CDP 端口与 Chrome 登录配置目录，保证登录态与全局所选账户一致。"""
    aid = str(account_id or DEFAULT_QC_ACCOUNT_ID).strip() or DEFAULT_QC_ACCOUNT_ID
    if aid == DEFAULT_QC_ACCOUNT_ID:
        return QIANCHUAN_CDP_PORT, QIANCHUAN_PROFILE_DIR
    try:
        reg = json.loads(QIANCHUAN_SLOTS_FILE.read_text(encoding="utf-8")) if QIANCHUAN_SLOTS_FILE.exists() else {}
    except Exception:
        reg = {}
    if not isinstance(reg, dict):
        reg = {}
    entry = reg.get(aid)
    if isinstance(entry, dict) and entry.get("port") and entry.get("profile"):
        return int(entry["port"]), Path(str(entry["profile"]))
    used = {int(v.get("port")) for v in reg.values() if isinstance(v, dict) and v.get("port")}
    used.add(QIANCHUAN_CDP_PORT)
    port = next((p for p in range(9340, 9440) if p not in used), 9340)
    profile = DATA_DIR / ("chrome_qianchuan_" + re.sub(r"\W+", "_", aid))
    reg[aid] = {"port": port, "profile": str(profile), "role": role if role in ("shop", "talent") else "shop"}
    try:
        QIANCHUAN_SLOTS_FILE.write_text(json.dumps(reg, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass
    return port, profile


def _cdp_http_json(port: int, path: str, method: str = "GET", timeout: float = 3.0) -> Any:
    """支持 Chrome 159+（localhost/IPv6）与旧版（127.0.0.1/IPv4）的双主机 CDP HTTP 探测。"""
    last_error: Exception | None = None
    for host in ("localhost", "127.0.0.1"):
        try:
            req = urllib.request.Request(f"http://{host}:{port}{path}", method=method)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read(2 * 1024 * 1024)
            return json.loads(raw.decode("utf-8")) if raw else {}
        except Exception as exc:
            last_error = exc
    raise last_error or RuntimeError(f"CDP 端口 {port} 不可达")


def _probe_cdp_port(port: int) -> dict | None:
    try:
        ver = _cdp_http_json(port, "/json/version", timeout=2.0)
        return ver if isinstance(ver, dict) and ver.get("webSocketDebuggerUrl") else None
    except Exception:
        return None


def _close_cdp_browser(port: int) -> None:
    ver = _probe_cdp_port(port)
    if not ver:
        return
    try:
        from .browser_cdp import _WebSocket
        ws = _WebSocket(str(ver["webSocketDebuggerUrl"]), timeout=3.0)
        try:
            ws.send({"id": 1, "method": "Browser.close"})
        finally:
            ws.close()
    except Exception:
        pass
    for _ in range(20):
        if not _probe_cdp_port(port):
            break
        time.sleep(0.15)


def ensure_qianchuan_login_browser(headless: bool = False, role: str = "shop", account_id: str = "") -> dict:
    """确保全局所选千川账户专属 Chrome CDP 已启动；登录态按账户隔离并带入 aavid。"""
    import shutil
    import subprocess
    from .browser_cdp import _chrome_candidates

    use_role = role if role in ("shop", "talent") else "shop"
    role_label = "达人账号" if use_role == "talent" else "店铺账号"
    use_aid = str(account_id or DEFAULT_QC_ACCOUNT_ID).strip() or DEFAULT_QC_ACCOUNT_ID
    port, profile_dir = _account_browser_slot(use_aid, use_role)
    login_url = (f"{QIANCHUAN_ORIGIN}/login?aavid={use_aid}" if not headless else f"{QIANCHUAN_ORIGIN}/home?aavid={use_aid}")

    ver = _probe_cdp_port(port)
    if ver:
        running_headless = "headless" in str(ver.get("User-Agent") or "").lower()
        if not headless and running_headless:
            _close_cdp_browser(port)
            ver = None
        else:
            return {"ok": True, "alreadyRunning": True, "headless": running_headless, "port": port, "accountId": use_aid, "role": use_role, "roleLabel": role_label}

    exe = next((c for c in _chrome_candidates() if Path(c).exists() or shutil.which(c)), None)
    if not exe:
        return {"ok": False, "alreadyRunning": False, "error": "未找到本机 Chrome/Chromium"}
    profile_dir.mkdir(parents=True, exist_ok=True)
    args = [
        exe,
        f"--remote-debugging-port={port}",
        f"--user-data-dir={profile_dir}",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-blink-features=AutomationControlled",
    ]
    if headless:
        args.append("--headless=new")
    args.append(login_url)
    try:
        subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError as exc:
        return {"ok": False, "alreadyRunning": False, "error": f"启动千川浏览器失败：{exc}"}
    for _ in range(40):
        if _probe_cdp_port(port):
            return {"ok": True, "alreadyRunning": False, "headless": headless, "port": port, "accountId": use_aid, "role": use_role, "roleLabel": role_label}
        time.sleep(0.25)
    return {"ok": False, "alreadyRunning": False, "error": f"千川浏览器启动超时（端口 {port} 未就绪）"}


def _extract_accounts_from_payload(payload: Any, default_role: str = "shop") -> list[dict]:
    """从千川后台接口响应 JSON 中递归提取账户 ID（aavid/advId/advertiserId）与名称。"""
    found: dict[str, dict] = {}
    id_keys = ("aavid", "advId", "adv_id", "advertiserId", "advertiser_id", "accountId", "account_id")
    name_keys = ("advName", "adv_name", "advertiserName", "advertiser_name", "accountName", "account_name", "shopName", "shop_name", "awemeName", "aweme_name", "nickName", "nickname", "name")

    def walk(node: Any, depth: int = 0) -> None:
        if depth > 8:
            return
        if isinstance(node, list):
            for item in node:
                walk(item, depth + 1)
            return
        if not isinstance(node, dict):
            return
        aid = ""
        for k in id_keys:
            v = node.get(k)
            if v is not None and str(v).strip().isdigit() and len(str(v).strip()) >= 12:
                aid = str(v).strip()
                break
        if aid:
            name = ""
            for nk in name_keys:
                nv = str(node.get(nk) or "").strip()
                if nv and not nv.isdigit():
                    name = nv
                    break
            role = default_role
            role_hint = str(node.get("accountRole") or node.get("role") or node.get("accountType") or node.get("type") or "").lower()
            if any(tok in role_hint for tok in ("talent", "aweme", "kol", "达人", "抖音号")):
                role = "talent"
            elif any(tok in role_hint for tok in ("shop", "store", "ecp", "店铺", "商家")):
                role = "shop"
            prev = found.get(aid)
            if not prev or (name and (not prev["name"] or prev["name"].startswith("千川账户 "))):
                found[aid] = {"id": aid, "name": name or (prev["name"] if prev else f"千川账户 {aid}"), "role": role}
        for arr_key in ("AdvIds", "advIds", "adv_ids", "accountIds", "account_ids", "advertiserIds", "advertiser_ids"):
            arr = node.get(arr_key)
            if isinstance(arr, list):
                for raw_id in arr:
                    sid = str(raw_id or "").strip()
                    if sid.isdigit() and len(sid) >= 12 and sid not in found:
                        found[sid] = {"id": sid, "name": f"千川账户 {sid}", "role": default_role}
        for v in node.values():
            if isinstance(v, (dict, list)):
                walk(v, depth + 1)

    walk(payload)
    return list(found.values())


def discover_qianchuan_accounts(role: str = "shop", account_id: str = "") -> dict:
    """从全局所选账户的已登录千川后台识别可访问账户列表，合并写入账户库。"""
    import base64
    from .browser_cdp import CDPSession, _WebSocket

    use_role = role if role in ("shop", "talent") else "shop"
    use_aid = str(account_id or DEFAULT_QC_ACCOUNT_ID).strip() or DEFAULT_QC_ACCOUNT_ID
    port, profile_dir = _account_browser_slot(use_aid, use_role)
    if not _probe_cdp_port(port) and profile_dir.is_dir():
        launched = ensure_qianchuan_login_browser(headless=True, role=use_role, account_id=use_aid)
        if launched.get("ok"):
            port = int(launched["port"])
    if not port or not _probe_cdp_port(port):
        return {"ok": False, "error": "该千川账户的登录浏览器未启动，请先选择账户并点「🔑 登录」", "accounts": list_qianchuan_accounts()}

    ver = _probe_cdp_port(port)
    if not ver:
        return {"ok": False, "error": f"端口 {port} 不可达", "accounts": list_qianchuan_accounts()}

    tid = ""
    try:
        bws = _WebSocket(str(ver["webSocketDebuggerUrl"]), timeout=6.0)
        try:
            bws.send({"id": 1, "method": "Target.createTarget", "params": {"url": "about:blank", "background": True}})
            deadline = time.time() + 6.0
            while time.time() < deadline:
                msg = bws.recv()
                if msg.get("id") == 1:
                    tid = str((msg.get("result") or {}).get("targetId") or "")
                    break
        finally:
            bws.close()
    except Exception as exc:
        return {"ok": False, "error": f"连接千川浏览器失败：{exc}", "accounts": list_qianchuan_accounts()}

    if not tid:
        return {"ok": False, "error": "创建后台识别标签失败", "accounts": list_qianchuan_accounts()}

    target = None
    for _ in range(15):
        try:
            pages = _cdp_http_json(port, "/json/list", timeout=3.0)
            if isinstance(pages, list):
                target = next((p for p in pages if isinstance(p, dict) and p.get("id") == tid), None)
        except Exception:
            target = None
        if target and target.get("webSocketDebuggerUrl"):
            break
        time.sleep(0.25)

    if not target:
        return {"ok": False, "error": "无法连接后台识别标签", "accounts": list_qianchuan_accounts()}

    discovered: dict[str, dict] = {}
    login_required = False
    sess = CDPSession(target, timeout=8.0)
    try:
        sess.request("Network.enable", {"maxTotalBufferSize": 8 * 1024 * 1024, "maxResourceBufferSize": 4 * 1024 * 1024}, timeout=5.0)
        sess.request("Page.enable", timeout=5.0)
        sess.request("Runtime.enable", timeout=5.0)
        seed_aid = use_aid
        sess.request("Page.navigate", {"url": f"{QIANCHUAN_ORIGIN}/home?aavid={seed_aid}"}, timeout=8.0)

        matched_rids: set[str] = set()
        fetched_rids: set[str] = set()
        deadline = time.time() + 10.0

        def _fetch_body(rid: str) -> None:
            if rid in fetched_rids:
                return
            fetched_rids.add(rid)
            try:
                res = sess.request("Network.getResponseBody", {"requestId": rid}, timeout=3.0)
                raw = res.get("body") or ""
                if res.get("base64Encoded"):
                    raw = base64.b64decode(raw).decode("utf-8", "replace")
                if not raw:
                    return
                data = json.loads(raw)
                for acc in _extract_accounts_from_payload(data, default_role=use_role):
                    prev = discovered.get(acc["id"])
                    if not prev or (acc["name"] and not acc["name"].startswith("千川账户 ")):
                        discovered[acc["id"]] = acc
            except Exception:
                pass

        while time.time() < deadline:
            msg = sess.pump(0.4)
            if not msg:
                continue
            method = msg.get("method")
            if method == "Network.responseReceived":
                params = msg.get("params") or {}
                url = str((params.get("response") or {}).get("url") or "")
                rid = str(params.get("requestId") or "")
                if rid and "qianchuan.jinritemai.com" in url and any(k in url.lower() for k in ("account", "adv", "user/info", "shop", "aweme")):
                    matched_rids.add(rid)
                    m_aavid = re.search(r"[?&]aavid=(\d{12,})", url)
                    if m_aavid and m_aavid.group(1) not in discovered:
                        discovered[m_aavid.group(1)] = {"id": m_aavid.group(1), "name": f"千川账户 {m_aavid.group(1)}", "role": use_role}
            elif method == "Network.loadingFinished":
                rid = str((msg.get("params") or {}).get("requestId") or "")
                if rid in matched_rids:
                    _fetch_body(rid)

        for rid in list(matched_rids - fetched_rids):
            _fetch_body(rid)

        # 对仅拿到 ID（如 GetAdvIdsByShopId 的 AdvIds）的账户，通过 /ad/api/v1/account/user/info?aavid=... 补全真实账户名称
        unnamed_ids = [aid for aid, acc in discovered.items() if not acc.get("name") or str(acc.get("name")).startswith("千川账户 ")][:30]
        if unnamed_ids:
            try:
                resolve_js = (
                    "(async () => {"
                    f"  const ids = {json.dumps(unnamed_ids)};"
                    "  const out = {};"
                    "  for (const id of ids) {"
                    "    try {"
                    "      const r = await fetch('/ad/api/v1/account/user/info?aavid=' + encodeURIComponent(id), {credentials: 'include'});"
                    "      if (!r.ok) continue;"
                    "      const j = await r.json();"
                    "      const d = (j && j.data) || {};"
                    "      const name = d.advName || d.adv_name || d.accountName || d.shopName || d.awemeName || d.name || (d.userInfo && (d.userInfo.advName || d.userInfo.name)) || '';"
                    "      if (name) out[id] = String(name);"
                    "    } catch (e) {}"
                    "  }"
                    "  return out;"
                    "})()"
                )
                ev_names = sess.request("Runtime.evaluate", {"expression": resolve_js, "returnByValue": True, "awaitPromise": True}, timeout=20.0)
                name_map = (ev_names.get("result") or {}).get("value") or {}
                if isinstance(name_map, dict):
                    for aid, real_name in name_map.items():
                        if aid in discovered and str(real_name or "").strip():
                            discovered[aid]["name"] = str(real_name).strip()
            except Exception:
                pass

        try:
            ev = sess.request("Runtime.evaluate", {"expression": "({href: location.href, title: document.title || ''})", "returnByValue": True}, timeout=4.0)
            st = (ev.get("result") or {}).get("value") or {}
            href = str(st.get("href") or "")
            if any(tok in href.lower() for tok in ("/login", "passport.", "doudian-sso", "/signin")):
                login_required = True
            m_href = re.search(r"[?&]aavid=(\d{12,})", href)
            if m_href and m_href.group(1) not in discovered:
                discovered[m_href.group(1)] = {"id": m_href.group(1), "name": f"千川账户 {m_href.group(1)}", "role": use_role}
        except Exception:
            pass
    finally:
        try:
            sess.close()
        except Exception:
            pass
        try:
            _cdp_http_json(port, f"/json/close/{tid}", timeout=2.0)
        except Exception:
            pass

    if login_required and not discovered:
        return {"ok": False, "loginRequired": True, "error": "千川尚未登录，请先在弹出的浏览器窗口完成扫码登录，再点「识别账户」", "accounts": list_qianchuan_accounts()}

    existing_map = {a["id"]: a for a in list_qianchuan_accounts()}
    newly_added = 0
    for aid, acc in discovered.items():
        if aid in existing_map:
            # 已有账户保留更清晰的名称
            old_name = existing_map[aid].get("name") or ""
            use_name = acc["name"] if (acc["name"] and not acc["name"].startswith("千川账户 ")) else old_name
            add_qianchuan_account(aid, use_name, acc.get("role") or existing_map[aid].get("role") or use_role)
        else:
            add_qianchuan_account(aid, acc["name"], acc.get("role") or use_role)
            newly_added += 1

    all_accounts = list_qianchuan_accounts()
    return {
        "ok": True,
        "port": port,
        "role": use_role,
        "discoveredCount": len(discovered),
        "newlyAdded": newly_added,
        "discovered": list(discovered.values()),
        "accounts": all_accounts,
        "message": f"已从千川后台识别 {len(discovered)} 个账户（新增 {newly_added} 个，当前共 {len(all_accounts)} 个）",
    }


def check_qianchuan_login_status(role: str = "shop", account_id: str = "") -> dict:
    """检测全局所选千川账户专属浏览器的真实登录态，返回 logged_in / login_required / browser_off。"""
    from .browser_cdp import CDPSession, _WebSocket

    use_role = role if role in ("shop", "talent") else "shop"
    use_aid = str(account_id or DEFAULT_QC_ACCOUNT_ID).strip() or DEFAULT_QC_ACCOUNT_ID
    port, _profile_dir = _account_browser_slot(use_aid, use_role)
    if not _probe_cdp_port(port):
        return {
            "ok": True,
            "loggedIn": False,
            "status": "browser_off",
            "port": None,
            "accountId": use_aid,
            "role": use_role,
            "message": f"账户 {use_aid} 的千川登录浏览器未启动，请先选好账户并点「🔑 登录」",
        }

    ver = _probe_cdp_port(port)
    if not ver:
        return {"ok": True, "loggedIn": False, "status": "browser_off", "port": None, "role": use_role, "message": "千川调试端口不可达"}

    tid = ""
    try:
        bws = _WebSocket(str(ver["webSocketDebuggerUrl"]), timeout=5.0)
        try:
            bws.send({"id": 1, "method": "Target.createTarget", "params": {"url": "about:blank", "background": True}})
            deadline = time.time() + 5.0
            while time.time() < deadline:
                msg = bws.recv()
                if msg.get("id") == 1:
                    tid = str((msg.get("result") or {}).get("targetId") or "")
                    break
        finally:
            bws.close()
    except Exception as exc:
        return {"ok": True, "loggedIn": False, "status": "browser_off", "port": port, "role": use_role, "message": f"浏览器连接失败：{exc}"}

    if not tid:
        return {"ok": True, "loggedIn": False, "status": "browser_off", "port": port, "role": use_role, "message": "无法创建检测标签"}

    target = None
    for _ in range(12):
        try:
            pages = _cdp_http_json(port, "/json/list", timeout=2.5)
            if isinstance(pages, list):
                target = next((p for p in pages if isinstance(p, dict) and p.get("id") == tid), None)
        except Exception:
            target = None
        if target and target.get("webSocketDebuggerUrl"):
            break
        time.sleep(0.2)

    if not target:
        return {"ok": True, "loggedIn": False, "status": "browser_off", "port": port, "role": use_role, "message": "检测标签连接超时"}

    sess = CDPSession(target, timeout=8.0)
    try:
        sess.request("Page.enable", timeout=4.0)
        sess.request("Runtime.enable", timeout=4.0)
        sess.request("Page.navigate", {"url": f"{QIANCHUAN_ORIGIN}/home?aavid={use_aid}"}, timeout=6.0)
        deadline = time.time() + 8.0
        href = ""
        title = ""
        while time.time() < deadline:
            time.sleep(0.8)
            try:
                ev = sess.request("Runtime.evaluate", {"expression": "({href: location.href, ready: document.readyState, title: document.title || ''})", "returnByValue": True}, timeout=3.0)
                st = (ev.get("result") or {}).get("value") or {}
                href = str(st.get("href") or "")
                title = str(st.get("title") or "")
                if any(tok in href.lower() for tok in ("/login", "passport.", "doudian-sso", "/signin")):
                    return {"ok": True, "loggedIn": False, "status": "login_required", "port": port, "role": use_role, "message": f"千川未登录或登录态已过期（端口 {port}），请点「🔑 登录」扫码"}
                if "qianchuan.jinritemai.com" in href and st.get("ready") in ("interactive", "complete"):
                    break
            except Exception:
                pass

        # 用轻量 user/info 接口二次核验登录态与当前账户名
        ev2 = sess.request(
            "Runtime.evaluate",
            {
                "expression": f"(async () => {{ try {{ const r = await fetch('/ad/api/v1/account/user/info?aavid={use_aid}', {{credentials:'include'}}); const j = await r.json(); return {{status: r.status, code: j.status_code ?? j.code ?? 0, data: j.data || {{}}}}; }} catch (e) {{ return {{err: String(e)}}; }} }})()",
                "returnByValue": True,
                "awaitPromise": True,
            },
            timeout=8.0,
        )
        info = (ev2.get("result") or {}).get("value") or {}
        if isinstance(info, dict) and info.get("status") == 200 and int(info.get("code") or 0) == 0:
            data = info.get("data") or {}
            acc_name = str(data.get("advName") or data.get("accountName") or data.get("shopName") or data.get("awemeName") or title or "巨量千川").strip()
            return {
                "ok": True,
                "loggedIn": True,
                "status": "logged_in",
                "port": port,
                "accountId": use_aid,
                "role": use_role,
                "accountName": acc_name,
                "message": f"千川已登录（端口 {port} · {acc_name[:18]}）",
            }
        return {"ok": True, "loggedIn": False, "status": "login_required", "port": port, "role": use_role, "message": f"千川登录态失效（端口 {port}），请点「🔑 登录」重新扫码"}
    except Exception as exc:
        return {"ok": True, "loggedIn": False, "status": "login_required", "port": port, "role": use_role, "message": f"登录态检测异常：{exc}"}
    finally:
        try:
            sess.close()
        except Exception:
            pass
        try:
            _cdp_http_json(port, f"/json/close/{tid}", timeout=2.0)
        except Exception:
            pass


def _fetch_qianchuan_on_port(port: int, aavid: str, start_date: str, end_date: str, max_count: int = 500) -> tuple[bool, list[dict] | str]:
    """在指定 CDP 端口开一个后台只读标签页，调用千川视频素材列表接口（纯标准库 CDP，零外部依赖）。"""
    from .browser_cdp import CDPSession, _WebSocket

    ver = _probe_cdp_port(port)
    if not ver:
        return False, f"端口 {port} 未启动"

    tid = ""
    try:
        bws = _WebSocket(str(ver["webSocketDebuggerUrl"]), timeout=6.0)
        try:
            bws.send({"id": 1, "method": "Target.createTarget", "params": {"url": "about:blank", "background": True}})
            deadline = time.time() + 6.0
            while time.time() < deadline:
                msg = bws.recv()
                if msg.get("id") == 1:
                    if msg.get("error"):
                        return False, f"创建后台标签失败：{msg['error']}"
                    tid = str((msg.get("result") or {}).get("targetId") or "")
                    break
        finally:
            bws.close()
    except Exception as exc:
        return False, f"连接端口 {port} 失败：{exc}"

    if not tid:
        return False, f"端口 {port} 创建后台标签未返回 targetId"

    target = None
    for _ in range(15):
        try:
            pages = _cdp_http_json(port, "/json/list", timeout=3.0)
            if isinstance(pages, list):
                target = next((p for p in pages if isinstance(p, dict) and p.get("id") == tid), None)
        except Exception:
            target = None
        if target and target.get("webSocketDebuggerUrl"):
            break
        time.sleep(0.25)

    if not target:
        try:
            _cdp_http_json(port, f"/json/close/{tid}", timeout=2.0)
        except Exception:
            pass
        return False, f"端口 {port} 找不到新建标签页连接"

    use_aavid = str(aavid or DEFAULT_QC_ACCOUNT_ID).strip()
    target_limit = max(1, min(3000, int(max_count or 100)))
    max_pages = max(1, min(30, (target_limit + 99) // 100))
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
        f"  const maxPages = {max_pages}; const limit = {target_limit};"
        "  const all = []; let total = 0;"
        "  for (let page = 1; page <= maxPages; page++) {"
        "    const params = new URLSearchParams({"
        "      page: String(page), pageSize: '100', orderBy: '2', field: 'stat_cost',"
        "      queryString: '', source: '', tags: '', imageModes: '', analysisType: '', from: '2',"
        f"      metrics: {json.dumps(metrics)},"
        f"      metricsStartTime: {json.dumps(start_date + ' 00:00:00')},"
        f"      metricsEndTime: {json.dumps(end_date + ' 23:59:59')},"
        "      auditStatuses: '', materialDeliveryStatus: '',"
        f"      aavid: {json.dumps(use_aavid)}"
        "    });"
        "    const resp = await fetch('/ad/api/creation/material/video-list?' + params.toString(), {credentials: 'include'});"
        "    const ct = (resp.headers.get('content-type') || '').toLowerCase();"
        "    if (resp.status === 401 || resp.status === 403 || !ct.includes('json')) {"
        "      return {loginRequired: true, status: resp.status, ct};"
        "    }"
        "    const r = await resp.json();"
        "    const code = r && (r.status_code ?? r.code ?? 0);"
        "    if (code && Number(code) !== 0) {"
        "      const msg = String((r && (r.message || r.msg)) || '');"
        "      if (/login|auth|登录|未授权|失效/i.test(msg)) return {loginRequired: true, code, msg};"
        "      return {err: msg || ('code=' + code), code};"
        "    }"
        "    const d = (r && r.data) ? r.data : {};"
        "    const rows = d.personalVideos || d.videos || d.list || [];"
        "    if (d.total) total = Number(d.total) || total;"
        "    all.push(...rows);"
        "    if (all.length >= limit || !d.hasMore || rows.length < 100) break;"
        "    await new Promise(res => setTimeout(res, 450));"
        "  }"
        "  return {ok: true, total, list: all.slice(0, limit)};"
        "})()"
    )

    sess = CDPSession(target, timeout=10.0)
    try:
        sess.request("Page.enable", timeout=5.0)
        sess.request("Runtime.enable", timeout=5.0)
        sess.request(
            "Page.navigate",
            {"url": f"{QIANCHUAN_ORIGIN}/tools/creative-management/video-library?aavid={use_aavid}"},
            timeout=8.0,
        )
        deadline = time.time() + 14.0
        ready_ok = False
        while time.time() < deadline:
            time.sleep(1.0)
            try:
                ev = sess.request(
                    "Runtime.evaluate",
                    {
                        "expression": "({href: location.href, ready: document.readyState, title: document.title || ''})",
                        "returnByValue": True,
                    },
                    timeout=4.0,
                )
                st = (ev.get("result") or {}).get("value") or {}
                href = str(st.get("href") or "")
                ready = str(st.get("ready") or "")
                if any(tok in href.lower() for tok in ("/login", "passport.", "doudian-sso", "/signin")):
                    return False, "login_required"
                if "qianchuan.jinritemai.com" in href and ready in ("interactive", "complete"):
                    ready_ok = True
                    if ready == "complete":
                        break
            except Exception:
                pass
        if not ready_ok:
            return False, f"千川页面加载超时（端口 {port}）"
        time.sleep(1.2)
        eval_res = sess.request(
            "Runtime.evaluate",
            {"expression": fetch_js, "returnByValue": True, "awaitPromise": True, "userGesture": True},
            timeout=max(45.0, max_pages * 10.0),
        )
        res = (eval_res.get("result") or {}).get("value")
        if isinstance(res, dict):
            if res.get("loginRequired"):
                return False, "login_required"
            if isinstance(res.get("list"), list):
                return True, res["list"]
            return False, f"千川接口未返回素材列表：{str(res)[:160]}"
        return False, f"千川接口返回为空：{str(res)[:120]}"
    except Exception as exc:
        return False, f"实时拉取异常：{exc}"
    finally:
        try:
            sess.close()
        except Exception:
            pass
        try:
            _cdp_http_json(port, f"/json/close/{tid}", timeout=2.0)
        except Exception:
            pass


def _try_live_cdp_qianchuan_fetch(aavid: str, start_date: str, end_date: str, max_count: int = 500, role: str = "shop") -> tuple[bool, list[dict] | str]:
    """实时只读拉取千川素材：严格使用全局所选账户专属的 CDP 登录态，避免串号。"""
    use_aid = str(aavid or DEFAULT_QC_ACCOUNT_ID).strip() or DEFAULT_QC_ACCOUNT_ID
    port, profile_dir = _account_browser_slot(use_aid, role)
    if not _probe_cdp_port(port) and profile_dir.is_dir():
        launch = ensure_qianchuan_login_browser(headless=True, role=role, account_id=use_aid)
        if launch.get("ok"):
            port = int(launch["port"])
    if not _probe_cdp_port(port):
        return False, f"账户 {use_aid} 的千川登录浏览器（端口 {port}）未启动，请先选中该账户并点「🔑 登录」"
    ok, res = _fetch_qianchuan_on_port(port, use_aid, start_date, end_date, max_count=max_count)
    if ok:
        return True, res
    if res == "login_required":
        return False, "login_required"
    return False, f"账户 {use_aid} 实时同步失败（端口 {port}）：{res}"


def _extract_metric_num(stats: dict, keys: tuple[str, ...], group_order: tuple[str, ...] | None = None) -> float | None:
    if not isinstance(stats, dict):
        return None
    groups = group_order or ("metrics", "roi2StatsData", "normalStatsData", "playStatsData", "videoStatsData")
    fallback_zero: float | None = None
    for grp in groups:
        g = stats.get(grp)
        if isinstance(g, dict):
            for k in keys:
                v = g.get(k)
                raw_val = v.get("value") if isinstance(v, dict) else v
                if raw_val not in (None, ""):
                    try:
                        num = round(float(raw_val), 2)
                        if num > 0:
                            return num
                        if fallback_zero is None:
                            fallback_zero = num
                    except Exception:
                        pass
    return fallback_zero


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
    """按所选千川账户(严格隔离) + 统计周期 + 同步条数上限拉取素材；account_id='all' 时依次同步全部已配置账户。"""
    raw_aid = str(account_id or DEFAULT_QC_ACCOUNT_ID).strip()
    if raw_aid == "all":
        accounts = list_qianchuan_accounts()
        per_account = []
        total_added = 0
        total_updated = 0
        live_any = False
        s_date, e_date, period_label = _resolve_period_dates(period, start_date, end_date)
        per_limit = max(20, min(200, int(max_count or 100)))
        for acc in accounts:
            res = sync_from_qianchuan(
                account_id=str(acc["id"]),
                period=period,
                start_date=start_date,
                end_date=end_date,
                max_count=per_limit,
            )
            per_account.append({
                "accountId": acc["id"],
                "accountName": acc["name"],
                "live": bool(res.get("live")),
                "added": int(res.get("added") or 0),
                "updated": int(res.get("updated") or 0),
                "total": int(res.get("total") or 0),
                "notice": str(res.get("notice") or ""),
            })
            total_added += int(res.get("added") or 0)
            total_updated += int(res.get("updated") or 0)
            if res.get("live"):
                live_any = True
        ok_cnt = sum(1 for x in per_account if x["live"])
        all_qc = list_cloud_assets(vault="qianchuan", account_id="all")
        return {
            "ok": True,
            "live": live_any,
            "accountId": "all",
            "accountName": f"全部千川账户（{len(accounts)} 个）",
            "period": period,
            "periodLabel": period_label,
            "notice": f"已完成全部 {len(accounts)} 个账户同步（实时成功 {ok_cnt} 个 · 新增 {total_added} / 更新 {total_updated} 条）",
            "added": total_added,
            "updated": total_updated,
            "total": len(all_qc),
            "accounts": per_account,
        }
    use_aid = raw_aid
    acc_map = {a["id"]: a["name"] for a in list_qianchuan_accounts()}
    role_map = {a["id"]: a.get("role", "shop") for a in list_qianchuan_accounts()}
    use_aname = acc_map.get(use_aid, f"千川账户 {use_aid}")

    s_date, e_date, period_label = _resolve_period_dates(period, start_date, end_date)
    live_ok, live_res = _try_live_cdp_qianchuan_fetch(use_aid, s_date, e_date, max_count=max_count, role=role_map.get(use_aid, "shop"))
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
            vurl_obj = r.get("videoUrl")
            remote_video = (
                str((vurl_obj.get("urlList") or [""])[0] or "") if isinstance(vurl_obj, dict) else str(vurl_obj or "")
            ).strip()
            iurl_obj = r.get("imageUrl")
            remote_cover = (
                str((iurl_obj.get("urlList") or [""])[0] or "") if isinstance(iurl_obj, dict) else str(iurl_obj or "")
            ).strip() or str(r.get("cover_url") or r.get("poster_url") or r.get("thumb") or "").strip()
            poster_url = f"/api/cloud/qc-media/{mid}/{local_jpg.name}" if local_jpg else remote_cover
            if local_mp4.exists():
                media_kind = "video"
                preview_url = f"/api/cloud/qc-media/{mid}/v.mp4"
            elif remote_video:
                media_kind = "video"
                preview_url = remote_video
            elif poster_url:
                media_kind = "image"
                preview_url = poster_url
            else:
                media_kind = "image"
                preview_url = ""

            stats = r.get("materialStatsData") or {}
            cost_val = float(r.get("cost") or _extract_metric_num(stats, ("statCost", "stat_cost")) or 0)
            roi_val = float(r.get("roi") or _extract_metric_num(
                stats,
                ("totalPrepayAndPayOrderRoi2", "prepayAndPayOrderRoi", "roi"),
                group_order=("roi2StatsData", "metrics", "normalStatsData", "playStatsData", "videoStatsData"),
            ) or 0)
            ctr_val = float(r.get("ctr") or _extract_metric_num(stats, ("ctr",)) or 0)
            p3_val = _normalize_rate(_extract_metric_num(stats, ("playDuration3sRate", "play_duration_3s_rate", "play3sRate", "play3s", "play_over_3s_rate", "playOver3sRate", "qcPlay3s", "three_sec_rate", "playFinishRate3S")))
            if p3_val is None:
                for rk in ("qcPlay3s", "play3s", "play3sRate", "play_over_3s_rate"):
                    if r.get(rk) not in (None, ""):
                        p3_val = _normalize_rate(float(r[rk]))
                        break
            p5_val = _normalize_rate(_extract_metric_num(stats, ("playDuration5sRate", "play_duration_5s_rate", "play5sRate", "play5s", "play_over_5s_rate", "playOver5sRate", "qcPlay5s", "five_sec_rate")))
            if p5_val is None:
                for rk in ("qcPlay5s", "play5s", "play5sRate", "play_over_5s_rate"):
                    if r.get(rk) not in (None, ""):
                        p5_val = _normalize_rate(float(r[rk]))
                        break

            tags_raw = r.get("tags") or []
            tags_str = "、".join([str(x).strip() for x in tags_raw if str(x).strip()]) if isinstance(tags_raw, list) else str(tags_raw or "")
            ai_tag = _infer_ai_tag(title, tags_str, bool(r.get("aigc")))
            theme_cat = str(r.get("type") or "").strip() or "其他"
            synced_at = now_iso()

            if ex_hit:
                ex = dict(ex_hit)
                ex["vault"] = "qianchuan"
                ex["sourceKey"] = skey
                ex["materialId"] = mid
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
                ex["qcPeriodKey"] = str(period or "7d").strip().lower()
                ex["qcSyncedAt"] = synced_at
                ex["updatedAt"] = synced_at
                if live_ok:
                    ex["syncStatus"] = "千川已同步"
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
                    "materialId": mid,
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
                    "qcPeriodKey": str(period or "7d").strip().lower(),
                    "qcSyncedAt": synced_at,
                    "updatedAt": synced_at,
                    "shopTag": use_aname[:20],
                    "productName": "",
                    "topicTag": tags_str,
                    "reviewStatus": "待审核",
                    "reviewNote": str(r.get("evidence") or "")[:120],
                    "syncStatus": "千川已同步" if live_ok else "千川本地快照",
                    "cloudUrl": "",
                    "createdAt": str(r.get("created") or r.get("createTime") or synced_at),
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


_QC_SYNC_DAEMON_STARTED = False


def start_daily_qianchuan_sync_daemon(interval_hours: float = 24.0) -> None:
    """启动后台守护线程：每 24 小时静默同步一次全部已配置千川账号的近 7 天消耗/ROI/完播率数据（不影响人工筛选混剪）。"""
    global _QC_SYNC_DAEMON_STARTED
    if _QC_SYNC_DAEMON_STARTED:
        return
    _QC_SYNC_DAEMON_STARTED = True
    import threading

    def _loop() -> None:
        sleep_sec = max(3600.0, float(interval_hours) * 3600.0)
        while True:
            time.sleep(sleep_sec)
            try:
                if any(_probe_cdp_port(_account_browser_slot(a["id"], a.get("role", "shop"))[0]) for a in list_qianchuan_accounts()):
                    sync_from_qianchuan(account_id="all", period="7d", max_count=100)
            except Exception:
                pass

    threading.Thread(target=_loop, name="qianchuan-daily-sync", daemon=True).start()
