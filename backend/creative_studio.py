"""AI 创意工坊引擎：基于原视频反推提示词与爆点公式，生成同类型全套 AI 创意脚本。

输出完整覆盖：
  1. 创意企划与爆点映射（标题 / 高概念 / Hook / 剧情梗概 / 选题分类）
  2. 全局设定（画幅 / 节奏 / 视觉风格 / 光影 / 机位 / 声音 / 中英全局前缀）
  3. 全局负面提示词（中英双语）
  4. 人物资产（外貌 / 穿搭 / 神态 / 声音 / 角色锁定 Prompt 中英）
  5. 场景资产（环境 / 道具 / 光影 / 场景锁定 Prompt 中英）
  6. 剧情逐镜分镜 + 逐镜 AI 提示词（首帧生图 + 视频动态 + 单镜负面词 + 口播 + 花字 + 音效）
"""
from __future__ import annotations

import json
from typing import Any

from .ai_client import call_llm, resolve_ai_config
from .reverse_prompt import classify_character_tier, get_or_build_reverse_pack
from .store import now_iso, store


def scan_creative_taboos(project: dict, product: dict | None) -> list[dict]:
    raw_taboos = (product or {}).get("taboos") or []
    words: list[str] = []
    for item in raw_taboos:
        for part in str(item).replace("／", "/").replace("、", "/").replace("，", "/").split("/"):
            w = part.strip()
            if w and w not in words:
                words.append(w)
    if not words:
        return []
    hits: list[dict] = []
    for s in project.get("shots") or []:
        txt = f"{s.get('voiceover') or ''} {s.get('overlay') or ''}"
        for w in words:
            if w in txt:
                hits.append({"shot": s.get("index"), "word": w})
    return hits


def init_creative_skeleton(
    source_job_id: str,
    new_theme: str,
    *,
    product: dict | None = None,
    target_engine: str = "",
    creative_direction: str = "",
) -> dict | None:
    """基于原片反推包初始化同类型创意骨架（离线可用，新剧情字段留空不编造）。"""
    pack = get_or_build_reverse_pack(source_job_id)
    if not pack:
        return None
    gs = dict(pack.get("globalSpec") or {})
    if target_engine:
        gs["targetEngine"] = target_engine
    va = pack.get("viralAnalysis") or {}
    np_obj = pack.get("negativePrompts") or {}
    src_shots = pack.get("shotPrompts") or []
    script_rows = {int(r["index"]): r for r in ((pack.get("scriptDetail") or {}).get("rows") or []) if "index" in r}

    shots = []
    for sp in src_shots:
        idx = int(sp["index"])
        r = script_rows.get(idx) or {}
        shots.append(
            {
                "index": idx,
                "start": sp.get("start", 0),
                "end": sp.get("end", 0),
                "duration": sp.get("duration", 3),
                "narrativeRole": r.get("narrativeRole") or "",
                "character": "",
                "scene": "",
                "cameraLanguage": sp.get("measuredTech") or "",
                "actionDesc": "",
                "voiceover": "",
                "overlay": "",
                "sfxNote": r.get("sfx") or "",
                "imagePromptZh": "",
                "imagePromptEn": "",
                "videoPromptZh": "",
                "videoPromptEn": "",
                "shotNegativeZh": sp.get("shotNegativeZh") or "",
                "shotNegativeEn": sp.get("shotNegativeEn") or "",
                "origRefTip": sp.get("subtitle") or "",
            }
        )

    title = (new_theme or "").strip() or f"同类型新创意（参考 {pack.get('displayName') or source_job_id}）"
    return {
        "title": title,
        "sourceJobId": source_job_id,
        "sourceName": pack.get("displayName") or source_job_id,
        "topicCategory": va.get("topicCategory") or "其他选题",
        "productId": (product or {}).get("id") or "",
        "productName": (product or {}).get("name") or "",
        "creativeDirection": creative_direction,
        "status": "skeleton",
        "generatedBy": "skeleton",
        "concept": {
            "logline": "",
            "coreHook": "",
            "inheritedFormula": va.get("reusableFormula") or "",
            "emotionalTriggers": [],
            "synopsis": "",
        },
        "globalSpec": gs,
        "negativePrompts": {
            "combinedZh": np_obj.get("combinedZh") or "",
            "combinedEn": np_obj.get("combinedEn") or "",
        },
        "characters": [],
        "scenes": [],
        "shots": shots,
        "tabooHits": [],
        "updatedAt": now_iso(),
    }


_ANGLE_PRESETS = {
    "反转": "结尾神反转 / 打脸爽点",
    "痛点": "痛点直击 / 共鸣扎心",
    "对比": "强对比 / 反差冲击",
    "口播": "口播干货 / 知识输出",
    "强带货": "强带货转化 / 自然植入卖点",
    "AI奇观": "AI 视觉奇观 / 电影感想象力",
}


def suggest_viral_themes(
    source_job_id: str = "",
    *,
    creative_direction: str = "",
    product: dict | None = None,
    source_job_ids: list[str] | None = None,
    product_ids: list[str] | None = None,
    count: int = 5,
    angle_preset: str = "",
    avoid_themes: list[str] | None = None,
) -> tuple[bool, list[dict] | str]:
    """根据拆片源视频的爆点基因，用 AI 批量推荐可直接开拍/AI二创的爆款选题。

    向下兼容旧调用（source_job_id + product）；新增多源、多产品、条数控制、
    角度偏好与换一批去重。返回结构化 items：theme/angle/hookType/sourceJobId/productId。
    """
    base_url, api_key, model, _ = resolve_ai_config(prefer_text_model=True)
    if not (base_url and api_key and model):
        return False, "尚未配置全局 API：请先在左侧「API 配置」配置接口"

    # 兼容单源与多源
    jobs = [str(x).strip() for x in (source_job_ids or []) if str(x).strip()]
    if source_job_id and source_job_id not in jobs:
        jobs.insert(0, str(source_job_id).strip())
    if not jobs:
        return False, "请先选择拆片源视频"

    try:
        count = max(3, min(20, int(count or 5)))
    except (TypeError, ValueError):
        count = 5

    # 兼容单产品与多产品
    products: list[dict] = []
    if isinstance(product, dict) and product:
        products.append(product)
    for pid in (product_ids or []):
        p = store.get_item("products", str(pid).strip())
        if p and all(str(x.get("id")) != str(pid) for x in products):
            products.append(p)

    # 汇总所有源视频的爆点基因
    gene_lines: list[str] = []
    for jid in jobs[:8]:
        pack = get_or_build_reverse_pack(jid)
        if not pack:
            continue
        va = pack.get("viralAnalysis") or {}
        sd = pack.get("scriptDetail") or {}
        vo_preview = str(sd.get("fullVoiceoverText") or "")[:700]
        gene_lines.append(
            f"- 源 {jid}｜分类：{va.get('topicCategory') or '未分类'}；公式：{va.get('reusableFormula') or '待提炼'}；"
            f"钩子：{va.get('hookMechanism') or '—'}；台词摘录：{vo_preview or '（暂无字幕）'}"
        )
    if not gene_lines:
        return False, "找不到所选源视频的反推数据"

    angle_text = _ANGLE_PRESETS.get(str(angle_preset).strip(), "")
    avoid = [str(x).strip() for x in (avoid_themes or []) if str(x).strip()][:60]

    product_lines: list[str] = []
    for p in products[:6]:
        product_lines.append(
            f"- 名称：{p.get('name') or p.get('id')}（品类：{p.get('category') or '—'}，售价：{p.get('price') or '—'}）\n"
            f"  人群：{p.get('audience') or '—'}\n"
            f"  核心痛点：{'；'.join((p.get('painPoints') or [])[:5]) or '—'}\n"
            f"  核心卖点：{'；'.join((p.get('sellingPoints') or [])[:6]) or '—'}"
        )

    prompt = (
        f"你是顶级抖音爆款选题策划。请综合以下 {len(gene_lines)} 条已拆解视频的爆点基因，"
        f"给出 {count} 个可直接开拍/AI二创的新爆款选题方向。\n"
        "【原片爆点基因】\n" + "\n".join(gene_lines) + "\n"
        + (f"【指定升级角度（每个选题都要体现）】{angle_text}\n" if angle_text else "")
        + f"【用户期望升级方向】{creative_direction or '不限，覆盖反转/反差/职场/AI想象力等高传播方向'}\n"
        + ("【绑定产品（必须围绕产品卖点与痛点，严禁虚构未给参数）】\n" + "\n".join(product_lines) + "\n" if product_lines else "")
        + ("【换一批：请避开以下已有选题，不要重复或近似】\n" + "；".join(avoid) + "\n" if avoid else "")
        + f"\n严格返回纯 JSON 数组（不要 markdown 代码块），共 {count} 项，每项字段：\n"
        '[{"theme":"极具网感的爆款选题标题（18字内）","angle":"一句话说明爽点/反转方向","hookType":"钩子类型（痛点/反转/对比/好奇/共鸣/带货）","sourceJobId":"主要借鉴的源视频ID（从上面选，可空）","productId":"绑定产品ID（从上面选，可空）"}]'
    )
    system = "你是资深短视频爆款选题策划，只返回合法 JSON 数组，不要解释文字。"

    def _parse(text: str) -> list[dict] | None:
        cleaned = (text or "").strip()
        if "```" in cleaned:
            for part in cleaned.split("```"):
                p = part.strip()
                if p.startswith("json"):
                    p = p[4:].strip()
                if p.startswith("["):
                    cleaned = p
                    break
        try:
            data = json.loads(cleaned)
        except Exception:
            return None
        if not isinstance(data, list):
            return None
        out: list[dict] = []
        for x in data:
            if not isinstance(x, dict):
                continue
            theme = str(x.get("theme") or "").strip()
            if not theme:
                continue
            out.append({
                "theme": theme,
                "angle": str(x.get("angle") or "").strip(),
                "hookType": str(x.get("hookType") or "").strip(),
                "sourceJobId": str(x.get("sourceJobId") or "").strip(),
                "productId": str(x.get("productId") or "").strip(),
            })
        return out

    ok_llm, raw, meta = call_llm(system, [{"type": "text", "text": prompt}], prefer_text_model=True, timeout=60, temperature=0.85)
    items = _parse(raw) if ok_llm else None
    if items is None:
        # 单次重试：要求仅返回数组
        ok2, raw2, meta2 = call_llm(
            system,
            [{"type": "text", "text": "上次输出不是合法 JSON 数组。请重新严格输出一个 JSON 数组，不要任何多余文字。\n" + prompt}],
            prefer_text_model=True, timeout=60, temperature=0.7,
        )
        if ok2:
            items = _parse(raw2)
        if not items:
            reason = raw2 if ok2 else raw
            return False, f"AI 推荐选题失败（{meta.get('wireApi')}）：{str(reason)[:200]}"

    # 去重：避开已有选题 + 内部去重
    avoid_keys = {str(x).strip() for x in avoid}
    seen: set[str] = set()
    deduped: list[dict] = []
    for it in items:
        key = "".join(ch for ch in it["theme"].lower() if ch.isalnum())
        if not key or key in seen or key in avoid_keys:
            continue
        seen.add(key)
        deduped.append(it)
    return True, deduped[:count]


def generate_ai_creative(
    source_job_id: str,
    new_theme: str,
    *,
    product: dict | None = None,
    target_engine: str = "seedance-2.0",
    target_platform: str = "douyin",
    creative_direction: str = "",
    target_shots: int = 0,
    target_duration: str = "",
) -> tuple[bool, dict | str]:
    """调用全局统一 AI 接口（兼容 Codex /responses 与 /chat/completions），基于原片反推包生成全套同类型 AI 创意脚本。"""
    base_url, api_key, model, _ = resolve_ai_config(prefer_text_model=False)
    if not (base_url and api_key and model):
        return False, "尚未配置全局 API：请先在左侧「🔑 API 配置中心」配置接口（支持 Codex /responses 与标准 OpenAI 协议）"

    pack = get_or_build_reverse_pack(source_job_id)
    if not pack:
        return False, "找不到原视频的反推数据，请先在拆片任务池确认该视频存在"

    theme = (new_theme or "").strip()
    if not theme and not product:
        return False, "请至少填写一个「新创意主题」或绑定一个「产品 Brief」"

    va = pack.get("viralAnalysis") or {}
    gs = pack.get("globalSpec") or {}
    np_obj = pack.get("negativePrompts") or {}
    src_shots = pack.get("shotPrompts") or []
    desired_n = target_shots if (isinstance(target_shots, int) and 4 <= target_shots <= 30) else len(src_shots)
    if desired_n <= 0:
        desired_n = 10

    # 压缩原片反推精华喂给模型，避免冗长噪音
    source_digest = {
        "sourceName": pack.get("displayName"),
        "topicCategory": va.get("topicCategory"),
        "viralFormula": va.get("reusableFormula"),
        "hookMechanism": va.get("hookMechanism"),
        "emotionalTriggers": va.get("emotionalTriggers"),
        "retentionDrivers": va.get("retentionDrivers"),
        "globalSpec": {
            "format": gs.get("format"),
            "rhythm": gs.get("rhythm"),
            "visualStyleZh": gs.get("visualStyleZh"),
            "lightingSpecZh": gs.get("lightingSpecZh"),
            "cameraSpecZh": gs.get("cameraSpecZh"),
            "soundSpecZh": gs.get("soundSpecZh"),
            "globalPromptPrefixZh": gs.get("globalPromptPrefixZh"),
            "globalPromptPrefixEn": gs.get("globalPromptPrefixEn"),
        },
        "sourceCharacters": [
            {"name": c.get("name"), "role": c.get("role"), "appearance": c.get("appearance"), "outfit": c.get("outfit")}
            for c in (pack.get("characters") or [])
        ],
        "sourceScenes": [
            {"name": sc.get("name"), "environment": sc.get("environment"), "lighting": sc.get("lightingMeasured")}
            for sc in (pack.get("scenes") or [])[:6]
        ],
        "sourcePacing": [
            {
                "index": s.get("index"),
                "duration": s.get("duration"),
                "measuredTech": s.get("measuredTech"),
                "subtitle": s.get("subtitle"),
                "overlay": s.get("overlay"),
                "videoPromptZh": (s.get("videoPromptZh") or "")[:160],
            }
            for s in src_shots[:desired_n]
        ],
    }

    from .compliance_rules import PLATFORM_NAMES, PLATFORM_SAFE_CTA
    plat = str(target_platform or "douyin").strip().lower()
    if plat not in PLATFORM_NAMES:
        plat = "douyin"
    plat_name = PLATFORM_NAMES[plat]
    safe_cta = " / ".join(PLATFORM_SAFE_CTA.get(plat, PLATFORM_SAFE_CTA["douyin"]))
    platform_guardrail = (
        f"【目标投放平台前置过审护栏：{plat_name}（保持创意新颖自由发挥，仅守住过审底线）】\n"
        f"- 严禁出现绝对化极限词（全网第一/最低/绝对/100%保证）与站外导流词（加微信/二维码/私信领/去某宝某音）。\n"
        f"- 若内容涉及功效或养生场景，请用生活化、保转化的合规表达替代（例：用『日常轻滋养/换季养护好物/睡前放松仪式感』代替『养生/调理身体/治失眠/提高免疫力』）。\n"
        f"- 结尾行动引导请使用「{plat_name}」合规表达：{safe_cta}。"
    )

    product_constraint = (
        f"【绑定产品 Brief（严禁编造 Brief 外未给出的检测数字、专利或功效，严禁出现违禁词）】\n{json.dumps(product, ensure_ascii=False)}\n\n{platform_guardrail}"
        if product
        else f"【无绑定商品】按纯内容/赛道爆款方向创作，鼓励新颖创意，不要虚构具体品牌检测报告。\n\n{platform_guardrail}"
    )

    prompt = (
        "你是顶级抖音短视频创意总监 + AI 视频制片人。现在需要你根据【原片反推基因与爆点公式】，"
        f"创作一套**同类型、可直接投入 AI 生成或实拍制作**的全新创意脚本方案（目标引擎：{target_engine}，目标镜数：{desired_n} 镜）。\n\n"
        f"【本次新创意主题】{theme or ((product or {}).get('name') or '同类型爆款衍生')}\n"
        f"【目标成片时长】{target_duration or '沿用原片时长与节奏'}\n"
        f"【升级方向与人工需求】{creative_direction or '完整沿用原片已验证的节奏密度、反差爽点与镜头语言，但人物、场景、剧情与台词必须全新原创且接地气。'}\n\n"
        f"{product_constraint}\n\n"
        f"【原片反推数据参考】\n{json.dumps(source_digest, ensure_ascii=False)}\n\n"
        "请严格返回纯 JSON（不要 markdown 代码块），包含完整 6 大块，缺一不可：\n"
        "{\n"
        '  "title": "极具网感的爆款新标题",\n'
        '  "topicCategory": "选题分类",\n'
        '  "concept": {\n'
        '    "logline": "一句话高概念",\n'
        '    "coreHook": "前3秒抓人钩子设计",\n'
        '    "inheritedFormula": "继承原片的爆点母公式及本次升级点",\n'
        '    "emotionalTriggers": ["爽点/笑点/反差点1", "点2", "点3"],\n'
        '    "synopsis": "完整剧情梗概（开端→递进→高潮反转→收口）"\n'
        "  },\n"
        '  "globalSpec": {\n'
        '    "format": "画幅/分辨率/帧率/目标总时长",\n'
        '    "rhythm": "剪辑节奏与刀数设计",\n'
        '    "visualStyleZh": "统一视觉与调色风格",\n'
        '    "lightingSpecZh": "统一光影体系",\n'
        '    "cameraSpecZh": "镜头与运镜规范",\n'
        '    "soundSpecZh": "人声/BGM风格BPM/音效策略",\n'
        '    "globalPromptPrefixZh": "中文全局风格锚定前缀",\n'
        '    "globalPromptPrefixEn": "English global visual style anchor prefix",\n'
        '    "consistencyRules": "人物/场景/道具跨镜头一致性约束"\n'
        "  },\n"
        '  "negativePrompts": {\n'
        '    "combinedZh": "贴合本片题材的完整中文全局负面提示词",\n'
        '    "combinedEn": "Complete English global negative prompt"\n'
        "  },\n"
        '  "characters": [\n'
        '    {"id":"char_01","name":"","role":"主角/常驻配角/单次客串","isProtagonist":true,"shotIndices":[1,2],"appearance":"具体年龄/五官/发型/体型","outfit":"具体服装颜色材质配饰","expressionStyle":"神态/微表情/表演风格","voiceNote":"音色/语速/语气","consistencyPromptZh":"仅主角或出镜>=2次的角色填写；单次客串留空不做一致性锁定","consistencyPromptEn":"Leave empty for single-shot cameo"}\n'
        "  ],\n"
        '  "scenes": [\n'
        '    {"id":"scene_01","name":"","shotIndices":[1,2],"environment":"具体空间结构与背景细节","props":"核心道具与陈设","lightingMeasured":"具体布光色温景深","scenePromptZh":"可直接复制的场景锁定词","scenePromptEn":"English scene lock prompt"}\n'
        "  ],\n"
        '  "shots": [\n'
        '    {"index":1,"duration":3.0,"narrativeRole":"抓注意(Hook)","character":"角色名","scene":"场景名","cameraLanguage":"景别+机位+运镜","actionDesc":"具体可拍/可生成的画面动作","voiceover":"自然口语化口播台词(约4字/秒)","overlay":"屏幕花字/标题","sfxNote":"具体音效卡点","imagePromptZh":"首帧生图完整中文Prompt","imagePromptEn":"First-frame English prompt","videoPromptZh":"视频动态与运镜中文Prompt","videoPromptEn":"Video motion English prompt","shotNegativeZh":"单镜负面词中文","shotNegativeEn":"Shot negative English"}\n'
        "  ]\n"
        "}\n"
        f"要求：shots 数组必须输出 {desired_n} 个连续镜头（index 从 1 到 {desired_n}），每镜提示词必须完整自洽、可直接粘贴到 {target_engine} 生成。"
    )

    ok_llm, raw_text, meta = call_llm(
        "你是顶级短视频编导与 AI 视频提示词导演。只输出严格合法的 JSON，不附加代码块或解释。",
        [{"type": "text", "text": prompt}],
        prefer_text_model=False,
        timeout=160,
        temperature=0.65,
    )
    if not ok_llm:
        return False, f"AI 创意生成失败（协议 {meta.get('wireApi')}）：{raw_text}"

    try:
        cleaned = raw_text.strip()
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
        return False, f"AI 创意返回解析失败：{exc}｜片段：{raw_text[:220]}"

    # 标准化起止时间轴与兜底结构
    raw_shots = parsed.get("shots") or []
    t_cursor = 0.0
    norm_shots = []
    for i, s in enumerate(raw_shots, start=1):
        dur = round(float(s.get("duration") or 3.0), 2)
        norm_shots.append(
            {
                "index": i,
                "start": round(t_cursor, 2),
                "end": round(t_cursor + dur, 2),
                "duration": dur,
                "narrativeRole": str(s.get("narrativeRole") or ""),
                "character": str(s.get("character") or ""),
                "scene": str(s.get("scene") or ""),
                "cameraLanguage": str(s.get("cameraLanguage") or ""),
                "actionDesc": str(s.get("actionDesc") or ""),
                "voiceover": str(s.get("voiceover") or ""),
                "overlay": str(s.get("overlay") or ""),
                "sfxNote": str(s.get("sfxNote") or ""),
                "imagePromptZh": str(s.get("imagePromptZh") or ""),
                "imagePromptEn": str(s.get("imagePromptEn") or ""),
                "videoPromptZh": str(s.get("videoPromptZh") or ""),
                "videoPromptEn": str(s.get("videoPromptEn") or ""),
                "shotNegativeZh": str(s.get("shotNegativeZh") or ""),
                "shotNegativeEn": str(s.get("shotNegativeEn") or ""),
            }
        )
        t_cursor += dur

    gs_out = dict(gs)
    gs_out["targetEngine"] = target_engine
    for k, val in (parsed.get("globalSpec") or {}).items():
        if val:
            gs_out[k] = str(val).strip()

    np_in = parsed.get("negativePrompts") or {}
    project: dict[str, Any] = {
        "title": str(parsed.get("title") or theme or "AI 同类型创意方案").strip(),
        "sourceJobId": source_job_id,
        "sourceName": pack.get("displayName") or source_job_id,
        "topicCategory": str(parsed.get("topicCategory") or va.get("topicCategory") or "其他选题"),
        "productId": (product or {}).get("id") or "",
        "productName": (product or {}).get("name") or "",
        "creativeDirection": creative_direction,
        "totalDuration": round(t_cursor, 2),
        "status": "ai_generated",
        "generatedBy": f"ai:{meta.get('model') or model} ({meta.get('wireApi')})",
        "concept": parsed.get("concept") or {},
        "globalSpec": gs_out,
        "negativePrompts": {
            "combinedZh": str(np_in.get("combinedZh") or np_obj.get("combinedZh") or "").strip(),
            "combinedEn": str(np_in.get("combinedEn") or np_obj.get("combinedEn") or "").strip(),
        },
        "characters": [classify_character_tier(c) for c in (parsed.get("characters") or [])],
        "scenes": parsed.get("scenes") or [],
        "shots": norm_shots,
    }
    project["tabooHits"] = scan_creative_taboos(project, product)
    saved = store.upsert_item("creative_projects", project, prefix="cr")
    return True, saved


def creative_to_script(project: dict) -> dict:
    """将 AI 创意项目一键转为「分镜改写台 / 三单导出中心」标准剧本。"""
    shots = []
    for s in project.get("shots") or []:
        shots.append(
            {
                "index": s.get("index"),
                "sourceShotId": f"cr_{s.get('index')}",
                "start": s.get("start", 0),
                "end": s.get("end", 0),
                "duration": s.get("duration", 3),
                "thumbUrl": "",
                "narrativeRole": s.get("narrativeRole") or "",
                "productionMode": f"AI({(project.get('globalSpec') or {}).get('targetEngine') or '通用'})",
                "origVisual": f"[参考原片 {project.get('sourceName') or ''}]",
                "origVoiceover": s.get("origRefTip") or "",
                "origOverlay": "",
                "newVisual": f"【{s.get('character') or '人物'} @ {s.get('scene') or '场景'}】{s.get('actionDesc') or ''}",
                "newVoiceover": s.get("voiceover") or "",
                "newOverlay": s.get("overlay") or "",
                "props": s.get("scene") or "",
                "cameraNote": s.get("cameraLanguage") or "",
                "aiPrompt": s.get("videoPromptZh") or s.get("imagePromptZh") or "",
                "sfxNote": s.get("sfxNote") or "",
                "editedBy": "ai",
            }
        )
    return store.upsert_item(
        "scripts",
        {
            "title": f"【AI创意】{project.get('title') or '未命名创意'}",
            "sourceJobId": project.get("sourceJobId") or "",
            "sourceFilename": f"AI创意衍生({project.get('sourceName') or ''})",
            "sourceVlmActive": True,
            "productId": project.get("productId") or "",
            "hookType": project.get("topicCategory") or "",
            "status": "ai_draft",
            "totalDuration": project.get("totalDuration") or 0,
            "shots": shots,
        },
        prefix="scr",
    )


def export_creative_md(project: dict) -> str:
    """导出完整 AI 创意制作总包 Markdown（企划/全局/负面词/人物/场景/剧情分镜/逐镜Prompt）。"""
    cp = project.get("concept") or {}
    gs = project.get("globalSpec") or {}
    np_obj = project.get("negativePrompts") or {}
    chars = project.get("characters") or []
    scenes = project.get("scenes") or []
    shots = project.get("shots") or []
    hits = project.get("tabooHits") or []

    v = lambda x: str(x or "").strip() or "—（待补）"
    lines = [
        f"# AI 同类型创意制作总包 · {v(project.get('title'))}",
        "",
        f"> - **来源声明**：由 `{v(project.get('generatedBy'))}` 基于原片 `{v(project.get('sourceJobId'))}`（{v(project.get('sourceName'))}）反推骨架衍生，属 AI 创意新稿（非原片实测数据）",
        f"> - **选题分类**：{v(project.get('topicCategory'))} ｜ **目标引擎**：{v(gs.get('targetEngine'))} ｜ **总时长**：约 {project.get('totalDuration') or 0}s（{len(shots)} 镜）",
        f"> - **绑定产品**：{project.get('productName') or '无（纯内容创意）'}",
        (
            f"> - ⚠️ **违禁词告警（{len(hits)} 处）**：" + "、".join(f"#{h['shot']}「{h['word']}」" for h in hits)
            if hits
            else "> - 违禁词自检：通过"
        ),
        "",
        "## 一、创意企划与爆点设计",
        "",
        f"- **一句话高概念**：{v(cp.get('logline'))}",
        f"- **前 3 秒新 Hook**：{v(cp.get('coreHook'))}",
        f"- **继承的爆点公式**：{v(cp.get('inheritedFormula'))}",
        f"- **核心爽点/冲突点**：{'；'.join(cp.get('emotionalTriggers') or []) or '—'}",
        f"- **完整剧情梗概**：{v(cp.get('synopsis'))}",
        "",
        "## 二、全局设定与负面提示词",
        "",
        f"- **画幅与规格**：{v(gs.get('format'))}",
        f"- **剪辑节奏**：{v(gs.get('rhythm'))}",
        f"- **视觉风格**：{v(gs.get('visualStyleZh'))}",
        f"- **光影体系**：{v(gs.get('lightingSpecZh'))}",
        f"- **机位运镜**：{v(gs.get('cameraSpecZh'))}",
        f"- **声景与音乐**：{v(gs.get('soundSpecZh'))}",
        "",
        "### 全局正向前缀（ZH / EN）",
        "```text",
        f"[ZH] {v(gs.get('globalPromptPrefixZh'))}",
        f"[EN] {v(gs.get('globalPromptPrefixEn'))}",
        "```",
        "",
        "### 全局负面提示词（ZH / EN）",
        "```text",
        f"[ZH] {v(np_obj.get('combinedZh'))}",
        f"[EN] {v(np_obj.get('combinedEn'))}",
        "```",
        "",
        "## 三、人物资产（Character Bible）",
        "",
    ]
    for c in chars:
        lines += [
            f"### {v(c.get('name'))}（{v(c.get('role'))}）",
            f"- **出镜镜号**：{', '.join('#' + str(i) for i in (c.get('shotIndices') or [])) or '—'}",
            f"- **外貌特征**：{v(c.get('appearance'))}",
            f"- **穿搭造型**：{v(c.get('outfit'))}",
            f"- **神态表演**：{v(c.get('expressionStyle'))}",
            f"- **人声设定**：{v(c.get('voiceNote'))}",
            f"- **角色锁定词（ZH）**：{v(c.get('consistencyPromptZh'))}",
            f"- **Character Lock（EN）**：{v(c.get('consistencyPromptEn'))}",
            "",
        ]

    lines += ["## 四、场景资产（Scene Bible）", ""]
    for sc in scenes:
        lines += [
            f"### {v(sc.get('name'))}",
            f"- **出现镜号**：{', '.join('#' + str(i) for i in (sc.get('shotIndices') or [])) or '—'}",
            f"- **空间环境**：{v(sc.get('environment'))}",
            f"- **核心道具**：{v(sc.get('props'))}",
            f"- **布光色温**：{v(sc.get('lightingMeasured'))}",
            f"- **场景锁定词（ZH）**：{v(sc.get('scenePromptZh'))}",
            f"- **Scene Lock（EN）**：{v(sc.get('scenePromptEn'))}",
            "",
        ]

    lines += ["## 五、完整剧情分镜与逐镜 AI 提示词", ""]
    for s in shots:
        lines += [
            f"### 镜 #{s['index']}（{s.get('start', 0)}–{s.get('end', 0)}s · {s.get('duration', 0)}s · {v(s.get('narrativeRole'))}）",
            f"- **人物 / 场景**：{v(s.get('character'))} @ {v(s.get('scene'))}",
            f"- **镜头语言**：{v(s.get('cameraLanguage'))}",
            f"- **画面动作**：{v(s.get('actionDesc'))}",
            f"- **口播台词**：{v(s.get('voiceover'))}",
            f"- **屏幕花字 / 音效**：{v(s.get('overlay'))} ｜ {v(s.get('sfxNote'))}",
            f"- **首帧生图 Prompt（ZH）**：{v(s.get('imagePromptZh'))}",
            f"- **First-Frame Prompt（EN）**：{v(s.get('imagePromptEn'))}",
            f"- **视频动态 Prompt（ZH）**：{v(s.get('videoPromptZh'))}",
            f"- **Video Motion Prompt（EN）**：{v(s.get('videoPromptEn'))}",
            f"- **单镜负面词（ZH / EN）**：{v(s.get('shotNegativeZh'))} / {v(s.get('shotNegativeEn'))}",
            "",
        ]
    return "\n".join(lines)


def creative_to_sheets(project: dict, product: dict | None) -> dict[str, Any]:
    """直接从「AI 创意与爆款升级」方案生成 3 张落地执行单（拍摄/剪辑/AI生成），无需中间转换。"""
    title = project.get("title") or "未命名爆款升级方案"
    gs = project.get("globalSpec") or {}
    np_obj = project.get("negativePrompts") or {}
    shots = project.get("shots") or []
    total_dur = round(sum(float(s.get("duration") or 0) for s in shots), 1)
    prod_name = (product or {}).get("name") or project.get("productName") or "无（纯爆款创意二创）"
    taboo_hits = scan_creative_taboos(project, product)
    cell = lambda x: str(x or "").strip().replace("|", "／").replace("\n", " ") or "—（待补）"

    header = [
        f"> **方案来源**：基于拆片 `{project.get('sourceJobId') or '—'}`（{project.get('sourceName') or '—'}）衍生 · 生成方式：`{project.get('generatedBy') or '人工/AI'}`",
        f"> **目标引擎**：{gs.get('targetEngine') or '—'} ｜ **画幅/时长**：{gs.get('format') or f'{total_dur}s'} ｜ **总镜数**：{len(shots)} 镜",
        f"> **绑定产品**：{prod_name}",
        (
            f"> ⚠️ **违禁词命中告警（{len(taboo_hits)} 处）**：" + "、".join(f"#{h['shot']}「{h['word']}」" for h in taboo_hits)
            if taboo_hits
            else "> 违禁词自检：通过"
        ),
        "",
    ]

    # 1) 拍摄通告单
    shoot = [
        f"# 拍摄通告单 · {title}",
        "",
        *header,
        "| 镜号 | 时长 | 叙事作用 | 人物 / 场景 | 镜头语言 | 画面动作 | 口播提词 |",
        "|---|---|---|---|---|---|---|",
    ]
    for s in shots:
        who = " @ ".join([x for x in (s.get("character"), s.get("scene")) if x])
        shoot.append(
            f"| #{s.get('index')} | {s.get('duration', 0)}s | {cell(s.get('narrativeRole'))} | "
            f"{cell(who)} | {cell(s.get('cameraLanguage'))} | {cell(s.get('actionDesc'))} | {cell(s.get('voiceover'))} |"
        )

    # 2) 剪辑包装单
    edit = [
        f"# 剪辑包装单 · {title}",
        "",
        *header,
        f"- **声景与音乐策略**：{cell(gs.get('soundSpecZh'))}",
        "",
        "| 镜号 | 起止时间 | 时长 | 口播字幕 | 屏幕花字 / 标题 | 音效卡点 |",
        "|---|---|---|---|---|---|",
    ]
    for s in shots:
        edit.append(
            f"| #{s.get('index')} | {s.get('start', 0)}–{s.get('end', 0)}s | {s.get('duration', 0)}s | "
            f"{cell(s.get('voiceover'))} | {cell(s.get('overlay'))} | {cell(s.get('sfxNote'))} |"
        )

    # 3) AI 视频生成单
    ai = [
        f"# AI 视频生成单 · {title}",
        "",
        *header,
        f"- **全局正向风格前缀（ZH）**：{cell(gs.get('globalPromptPrefixZh'))}",
        f"- **Global Style Anchor（EN）**：{cell(gs.get('globalPromptPrefixEn'))}",
        f"- **全局负面提示词（ZH）**：{cell(np_obj.get('combinedZh'))}",
        f"- **Global Negative（EN）**：{cell(np_obj.get('combinedEn'))}",
        "",
        "| 镜号 | 时长 | 首帧生图 Prompt（ZH） | 视频动态 Prompt（ZH） | Video Prompt（EN） | 单镜负面词 |",
        "|---|---|---|---|---|---|",
    ]
    for s in shots:
        ai.append(
            f"| #{s.get('index')} | {s.get('duration', 0)}s | {cell(s.get('imagePromptZh'))} | "
            f"{cell(s.get('videoPromptZh'))} | {cell(s.get('videoPromptEn'))} | {cell(s.get('shotNegativeZh'))} |"
        )

    return {
        "shooting": "\n".join(shoot),
        "editing": "\n".join(edit),
        "ai": "\n".join(ai),
        "tabooHits": taboo_hits,
    }
