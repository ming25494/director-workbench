"""电商主图与详情页 AI 策划与生图模块：
1) 输入产品信息 + 目标平台（抖音/视频号/小红书/淘宝/快手）→ AI 优化产品卖点并生成 5 张主图 + 6 屏详情页方案；
2) 人工确认/编辑优化后的产品信息、文案与提示词；
3) 确认后调用已配置的生图 API 逐张或批量生成主图与详情页视觉图。
"""
from __future__ import annotations

import json
import mimetypes
import time
import uuid
from pathlib import Path
from typing import Any

from .ai_client import call_llm, generate_image, resolve_ai_config
from .compliance_rules import PLATFORM_NAMES, PLATFORM_SAFE_CTA
from .config import GENERATED_IMAGES_DIR
from .store import now_iso, store

PLATFORM_VISUAL_STYLES: dict[str, dict[str, str]] = {
    "douyin": {
        "name": "抖音 / 巨量千川",
        "aspectMain": "3:4",
        "aspectDetail": "9:16",
        "style": "强视觉冲击与痛点对比，前 0.5 秒抓住眼球；大字粗体利益点（买赠/规格/实测结果），高饱和度实拍质感，突出短视频同款/直播间爆款氛围。",
    },
    "channels": {
        "name": "微信视频号",
        "aspectMain": "1:1",
        "aspectDetail": "9:16",
        "style": "强信任感与熟人推荐氛围，构图端庄清晰、字体偏大易读（照顾中青年与家庭客群）；突出品质背书、材质细节、实用场景与售后安心感，避免花哨低质促销贴纸。",
    },
    "xiaohongshu": {
        "name": "小红书",
        "aspectMain": "3:4",
        "aspectDetail": "3:4",
        "style": "高审美原生种草感，去硬广、去大红大黄促销牛皮癣；采用自然光居家/生活方式实拍、干净留白、杂志感精致排版，标题克制有情绪共鸣与真实自用体验感。",
    },
    "taobao": {
        "name": "淘宝 / 天猫",
        "aspectMain": "1:1",
        "aspectDetail": "9:16",
        "style": "高信息密度与强转化结构：白底/浅灰干净首图突出商品主体与核心利益点，副图系统展示规格对比、材质工艺、实测数据与官方品质保障。",
    },
    "kuaishou": {
        "name": "快手",
        "aspectMain": "1:1",
        "aspectDetail": "9:16",
        "style": "源头实拍高性价比感，直给痛点与实测对比，文字直白有力、突出件数/分量/实用价值，拒绝虚构清仓演戏。",
    },
}


ALLOWED_SIZES = {"3:4", "1:1", "9:16", "4:3", "16:9"}


def _local_image(url: str) -> tuple[str, bytes] | None:
    """把本站生成的图片 URL 解析为 (mime, bytes)，供生图 API 作为参考图。"""
    name = str(url or "").strip().rsplit("/", 1)[-1]
    if not name or "/" in name or "\\" in name:
        return None
    path = (GENERATED_IMAGES_DIR / name).resolve()
    if GENERATED_IMAGES_DIR.resolve() not in path.parents or not path.is_file():
        return None
    raw = path.read_bytes()
    mime = mimetypes.guess_type(name)[0] or "image/png"
    if not mime.startswith("image/"):
        return None
    return mime, raw


def upload_ecom_image(raw: bytes, filename: str, role: str = "white") -> dict:
    """上传商品白底图（必传）或细节图（可选），返回站内可访问 URL。"""
    role = "detail" if role == "detail" else "white"
    if not raw or len(raw) > 20 * 1024 * 1024:
        raise ValueError("图片大小需在 1B–20MB 之间")
    if raw.startswith(b"\x89PNG\r\n\x1a\n"):
        ext, mime = ".png", "image/png"
    elif raw.startswith(b"\xff\xd8\xff"):
        ext, mime = ".jpg", "image/jpeg"
    elif raw.startswith(b"RIFF") and raw[8:12] == b"WEBP":
        ext, mime = ".webp", "image/webp"
    else:
        raise ValueError("仅支持 PNG / JPEG / WebP 图片")
    fname = f"ecom_{role}_{uuid.uuid4().hex[:10]}{ext}"
    (GENERATED_IMAGES_DIR / fname).write_bytes(raw)
    return {"url": f"/api/studio/generated/{fname}", "filename": filename or fname, "role": role, "mime": mime, "size": len(raw)}


def plan_ecom_visual(body: dict[str, Any]) -> tuple[bool, dict | str]:
    """第一步：校验白底图必传，AI 优化产品信息并按平台/张数/尺寸生成主图与详情方案（等待人工确认）。"""
    base_url, api_key, model, _ = resolve_ai_config(prefer_text_model=True)
    if not (base_url and api_key and model):
        return False, "尚未配置 GPT / 文本 API：请先点击「🔑 配置 GPT / 生图 API」填写密钥"

    white_url = str(body.get("whiteImageUrl") or "").strip()
    if not white_url:
        return False, "请先上传商品白底图（必传）"
    detail_urls = [str(u).strip() for u in (body.get("detailImageUrls") or []) if isinstance(u, str) and u.strip()][:6]
    gen_type = str(body.get("genType") or "both").strip().lower()
    if gen_type not in ("main", "detail", "both"):
        gen_type = "both"
    try:
        main_count = max(1, min(10, int(body.get("mainCount") or 5)))
        detail_count = max(1, min(12, int(body.get("detailCount") or 6)))
    except (TypeError, ValueError):
        return False, "主图张数与详情图张数需为整数"
    if gen_type == "main":
        detail_count = 0
    elif gen_type == "detail":
        main_count = 0

    size = str(body.get("size") or "auto").strip().lower()
    platform = str(body.get("platform") or "douyin").strip().lower()
    if platform not in PLATFORM_VISUAL_STYLES:
        platform = "douyin"
    pstyle = PLATFORM_VISUAL_STYLES[platform]
    aspect_main = size if size in ALLOWED_SIZES else pstyle["aspectMain"]
    aspect_detail = size if size in ALLOWED_SIZES else pstyle["aspectDetail"]

    product_id = str(body.get("productId") or "").strip()
    brief = store.get_item("products", product_id) if product_id else None
    product_name = str(body.get("productName") or (brief or {}).get("name") or "").strip()
    selling_points = str(body.get("sellingPoints") or (brief or {}).get("sellingPoints") or (brief or {}).get("coreBenefits") or "").strip()
    specs = str(body.get("specs") or (brief or {}).get("specs") or "").strip()
    audience = str(body.get("audience") or (brief or {}).get("targetAudience") or "").strip()
    price_promo = str(body.get("pricePromo") or (brief or {}).get("price") or "").strip()
    extra_note = str(body.get("extraNote") or "").strip()

    if not product_name:
        return False, "请先填写产品名称"

    safe_cta = " / ".join(PLATFORM_SAFE_CTA.get(platform, PLATFORM_SAFE_CTA["douyin"]))
    scope_text = ("、".join([f"{main_count} 张主图" if main_count else "", f"{detail_count} 屏详情页" if detail_count else ""])).strip("、")
    prompt = (
        f"你是资深电商视觉策划总监。请基于已上传的商品实拍图，为以下商品打造「{pstyle['name']}」平台风格的【{scope_text}】完整策划方案。\n\n"
        f"【目标平台视觉风格要求】\n{pstyle['style']}\n"
        f"【生成尺寸】主图 {aspect_main} · 详情页 {aspect_detail}\n"
        f"【商品参考图】\n"
        f"- 商品白底图（必传，必须严格保持商品外观、颜色、包装与标识一致）：{white_url}\n"
        f"- 商品细节图（可选，可体现材质/工艺/卖点）：{('；'.join(detail_urls) if detail_urls else '无')}\n"
        f"【平台合规红线】严禁绝对化极限词（全网第一/最低/绝对/100%保证）、严禁站外导流（加微信/去某宝某音）、严禁无依据医疗/养生功效宣称（若涉及养生/健康请改用『日常轻滋养/换季养护/生活仪式感』等过审表达）；行动引导优先用：{safe_cta}。\n\n"
        f"【产品详细信息】\n"
        f"- 产品名称：{product_name}\n"
        f"- 核心卖点：{selling_points or '请基于产品名称提炼真实合理的日用/使用卖点，不编造检测数字'}\n"
        f"- 规格材质：{specs or '未填'}\n"
        f"- 目标人群：{audience or '未填'}\n"
        f"- 价格/活动：{price_promo or '未填'}\n"
        f"- 补充要求：{extra_note or '无'}\n\n"
        "请严格返回纯 JSON（不要 markdown 代码块），结构如下：\n"
        "{\n"
        '  "optimizedProduct": {\n'
        '    "name": "优化后的商品短标题",\n'
        '    "positioning": "一句话核心定位",\n'
        '    "coreSellingPoints": ["提炼卖点1", "提炼卖点2", "提炼卖点3", "提炼卖点4"],\n'
        '    "targetAudience": "精准人群画像",\n'
        '    "complianceNote": "本平台合规避坑提示"\n'
        "  },\n"
        '  "mainImages": [\n'
        '    {"index": 1, "role": "首图·强点击主视觉", "headline": "主标题(6-10字)", "subline": "卖点副标(10-16字)", "visualPrompt": "可直接用于 AI 生图的高清中文+英文视觉提示词（含构图、光线、背景、商品主体、平台风格，不含乱码文字要求）"}\n'
        "  ],\n"
        '  "detailSections": [\n'
        '    {"index": 1, "sectionTitle": "第1屏·痛点场景共鸣", "copy": "本屏核心卖点文案(25-50字)", "visualPrompt": "本屏详情页高清生图提示词"}\n'
        "  ]\n"
        "}\n"
        f"数量要求：mainImages 严格输出 {main_count} 张（按首图强点击、核心场景、卖点对比、材质细节、规格权益等角色依次铺开）；detailSections 严格输出 {detail_count} 屏（按痛点共鸣、解决方案、材质工艺、多场景、对比信任、规格保障等顺序铺开）；不生成的数组返回 []。所有 visualPrompt 中必须保留「与白底图商品保持一致」的表述。"
    )

    ok, raw, _ = call_llm(
        "你是电商主图与详情页视觉策划总监，只输出合法纯 JSON。",
        [{"type": "text", "text": prompt}],
        prefer_text_model=True,
        timeout=90,
        temperature=0.4,
        max_tokens=3200,
    )
    if not ok:
        return False, f"AI 优化产品信息失败：{raw}"

    try:
        cleaned = str(raw).strip()
        if "```" in cleaned:
            for part in cleaned.split("```"):
                p = part.strip()
                if p.startswith("json"):
                    p = p[4:].strip()
                if p.startswith("{"):
                    cleaned = p
                    break
        parsed = json.loads(cleaned[cleaned.find("{"):cleaned.rfind("}") + 1])
    except Exception as exc:
        return False, f"解析 AI 策划结果失败：{exc}"

    main_imgs = [
        {
            "index": i,
            "role": str(m.get("role") or f"主图 {i}"),
            "headline": str(m.get("headline") or ""),
            "subline": str(m.get("subline") or ""),
            "visualPrompt": str(m.get("visualPrompt") or ""),
            "imageUrl": "",
        }
        for i, m in enumerate((parsed.get("mainImages") or [])[:max(main_count, 1)], 1)
        if isinstance(m, dict)
    ][:main_count]
    detail_secs = [
        {
            "index": i,
            "sectionTitle": str(s.get("sectionTitle") or f"详情第 {i} 屏"),
            "copy": str(s.get("copy") or ""),
            "visualPrompt": str(s.get("visualPrompt") or ""),
            "imageUrl": "",
        }
        for i, s in enumerate((parsed.get("detailSections") or [])[:max(detail_count, 1)], 1)
        if isinstance(s, dict)
    ][:detail_count]

    project = store.upsert_item(
        "ecom_visual_projects",
        {
            "title": f"[{pstyle['name']}] {product_name}",
            "platform": platform,
            "platformName": pstyle["name"],
            "aspectMain": aspect_main,
            "aspectDetail": aspect_detail,
            "size": size,
            "genType": gen_type,
            "mainCount": main_count,
            "detailCount": detail_count,
            "whiteImageUrl": white_url,
            "detailImageUrls": detail_urls,
            "productId": product_id,
            "rawInput": {
                "productName": product_name,
                "sellingPoints": selling_points,
                "specs": specs,
                "audience": audience,
                "pricePromo": price_promo,
                "extraNote": extra_note,
            },
            "optimizedProduct": parsed.get("optimizedProduct") or {},
            "confirmed": False,
            "mainImages": main_imgs,
            "detailSections": detail_secs,
            "createdAt": now_iso(),
            "updatedAt": now_iso(),
        },
        prefix="evp",
    )
    return True, project


def update_ecom_project(project_id: str, patch: dict[str, Any]) -> dict | None:
    """人工编辑并确认 AI 优化后的产品信息、主图与详情页提示词。"""
    proj = store.get_item("ecom_visual_projects", str(project_id))
    if not proj:
        return None
    for k in ("optimizedProduct", "mainImages", "detailSections", "confirmed"):
        if k in patch:
            proj[k] = patch[k]
    proj["updatedAt"] = now_iso()
    return store.upsert_item("ecom_visual_projects", proj, prefix="evp")


def generate_ecom_slot_image(project_id: str, kind: str, index: int, custom_prompt: str = "") -> tuple[bool, dict | str]:
    """人工确认后，调用全局生图 API 生成单张主图或单屏详情页配图。"""
    proj = store.get_item("ecom_visual_projects", str(project_id))
    if not proj:
        return False, "电商视觉方案不存在"
    bucket_key = "mainImages" if kind == "main" else "detailSections"
    rows = list(proj.get(bucket_key) or [])
    target = next((r for r in rows if int(r.get("index") or 0) == int(index)), None)
    if not target:
        return False, f"找不到对应图位（{kind} #{index}）"
    prompt = str(custom_prompt or target.get("visualPrompt") or "").strip()
    if not prompt:
        return False, "生图提示词不能为空"
    aspect = proj.get("aspectMain") if kind == "main" else proj.get("aspectDetail")
    refs = []
    for u in [str(proj.get("whiteImageUrl") or ""), *(proj.get("detailImageUrls") or [])[:3]]:
        found = _local_image(u)
        if found:
            refs.append(found)
    if refs:
        prompt = "严格保持上传商品白底图中的商品外观、颜色、包装与标识一致；" + prompt
    ok, res, _meta = generate_image(prompt, aspect=str(aspect or "3:4"), reference_images=refs or None)
    if not ok:
        return False, f"生图失败（请检查「🔑 API 配置」中的生图密钥）：{res}"
    fname = f"ecom_{proj['id'][-6:]}_{kind}_{index}_{int(time.time() * 1000)}.png"
    (GENERATED_IMAGES_DIR / fname).write_bytes(res)
    url = f"/api/studio/generated/{fname}"
    target["visualPrompt"] = prompt
    target["imageUrl"] = url
    target["generatedAt"] = now_iso()
    proj[bucket_key] = rows
    proj["confirmed"] = True
    proj["updatedAt"] = now_iso()
    saved = store.upsert_item("ecom_visual_projects", proj, prefix="evp")
    return True, {"imageUrl": url, "project": saved}


def stitch_detail_long_image(project_id: str) -> tuple[bool, dict | str]:
    """将已生成的详情页多屏图片纵向拼接为一张移动端长图 PNG（优先 FFmpeg vstack，自动统一宽度）。"""
    from .edit_media import FFMPEG
    from .media_runtime import run as run_media

    proj = store.get_item("ecom_visual_projects", str(project_id))
    if not proj:
        return False, "电商视觉方案不存在"
    paths = []
    for sec in proj.get("detailSections") or []:
        u = str(sec.get("imageUrl") or "").strip()
        if u.startswith("/api/studio/generated/"):
            p = (GENERATED_IMAGES_DIR / u.rsplit("/", 1)[-1]).resolve()
            if GENERATED_IMAGES_DIR.resolve() in p.parents and p.is_file():
                paths.append(p)
    if not paths:
        return False, "请先至少生成 1 屏详情页图片后再拼接长图"
    if not FFMPEG:
        return False, "本机未检测到 FFmpeg，无法拼接长图"
    fname = f"ecom_detail_long_{proj['id'][-6:]}_{int(time.time() * 1000)}.png"
    out_path = GENERATED_IMAGES_DIR / fname
    if len(paths) == 1:
        out_path.write_bytes(paths[0].read_bytes())
    else:
        cmd = [FFMPEG, "-y", "-v", "error"]
        for p in paths:
            cmd.extend(["-i", str(p)])
        scales = "".join(f"[{i}:v]scale=750:-2[v{i}];" for i in range(len(paths)))
        inputs = "".join(f"[v{i}]" for i in range(len(paths)))
        fc = f"{scales}{inputs}vstack=inputs={len(paths)}[out]"
        cmd.extend(["-filter_complex", fc, "-map", "[out]", str(out_path)])
        proc = run_media(cmd, capture_output=True, text=True, timeout=120)
        if proc.returncode != 0 or not out_path.is_file():
            return False, f"长图拼接失败：{(proc.stderr or '')[-240:]}"
    url = f"/api/studio/generated/{fname}"
    proj["detailLongImageUrl"] = url
    proj["updatedAt"] = now_iso()
    saved = store.upsert_item("ecom_visual_projects", proj, prefix="evp")
    return True, {"imageUrl": url, "count": len(paths), "project": saved}
