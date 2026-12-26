"""可解释的送审前文本/镜头预筛（L1 规则 + L2 语境豁免 + L3 多模态语义）。

模型意见始终以待复核提醒返回；模型不可用只标注「仅完成确定性规则预筛」，
绝不把「模型未完成」等同于「素材违规拦截」。
"""
from __future__ import annotations

import json
import re
from typing import Any

from .compliance_rules import CATEGORY_IDS, PLATFORM_NAMES, PLATFORM_SAFE_CTA, list_categories, list_platforms, list_rules
from .store import store

# 中文类目名 / 旧 ID → 新类目 ID
CATEGORY_ALIASES = {
    "health_food": ("健康", "滋补", "保健", "食品", "饮品", "营养", "膳食", "养生茶"),
    "household": ("抗菌", "日化", "家居", "清洁", "除醛", "保鲜", "收纳"),
    "beauty": ("美妆", "护肤", "洗护", "彩妆", "口腔", "洗脸巾"),
    "food": ("休闲零食", "生鲜", "咖啡", "茶饮", "乳品", "粮油", "零食"),
    "digital_3c": ("3C", "数码", "小家电", "个护电", "手机配件", "办公"),
    "apparel": ("男装", "女装", "内衣", "鞋靴", "箱包", "服饰"),
    "baby_pet": ("母婴", "婴童", "童装", "宠物", "宠物粮"),
    "sports": ("运动", "健身", "露营", "户外"),
    "auto": ("汽车", "车载", "内饰", "汽车清洁"),
    "books": ("图书", "文具", "教具", "教育", "文教"),
    "jewelry": ("珠宝", "首饰", "钟表", "眼镜", "配饰"),
    "flowers": ("鲜花", "绿植", "园艺", "花艺"),
    "all": ("通用", "全部"),
}

# 否定 / 科普 / 对比 / 自嘲语境：命中候选词时优先判为豁免。
NEGATION_PATTERNS = [
    r"不是", r"并非", r"不保证", r"不承诺", r"不能替代", r"不代表", r"不等于",
    r"拒绝", r"避免", r"别信", r"慎用", r"非药品", r"不治疗", r"不包过", r"不承诺100%",
]

WARNINGS = {
    "health_food": ["口播、字幕、花字和画面包装需一起检查，避免只改口播而保留功效暗示。", "避免医疗器械、药盒、病历及医疗场景造成治疗暗示。", "保健功能表述应与商品注册/备案及获准范围逐字核对。", "对比、见证和检测材料需可追溯且与实际商品一致。"],
    "household": ["抗菌、除醛、保鲜等性能需与检测对象、方法、条件和期限一致。", "避免把局部测试结果表达为所有环境下的绝对效果。", "字幕、包装文字与口播应保持一致。"],
    "beauty": ["美白、祛斑、防晒、防脱需特殊化妆品注册证及功效评价依据。", "避免过度滤镜、PS 前后对比。", "花字与口播功效宣称需一致。"],
    "general": ["核验价格、赠品、退换和效果承诺的适用条件及证明材料。", "检查画面字幕、商品包装、口播与落地页是否一致。", "涉及肖像、商标或检测报告时确认来源与使用范围。"],
}


def _category(value: str) -> str:
    val = str(value or "").lower()
    if val in CATEGORY_IDS:
        return val
    for key, aliases in CATEGORY_ALIASES.items():
        if key in val or any(word in val for word in aliases):
            return key
    return "all"


def _segments(body: dict) -> list[dict]:
    result = []
    text = str(body.get("text") or "")
    if text:
        result.append({"text": text, "location": str(body.get("location") or "正文")})
    for i, shot in enumerate(body.get("shots") or []):
        if isinstance(shot, str):
            shot = {"text": shot}
        if not isinstance(shot, dict):
            continue
        content = " ".join(str(shot.get(k) or "") for k in ("voiceover", "subtitle", "overlay", "prompt", "text"))
        if content.strip():
            idx = shot.get("index", i + 1)
            start, end = shot.get("start"), shot.get("end")
            timing = (" (%s–%s)" % (start, end)) if start is not None and end is not None else ""
            result.append({"text": content, "location": "镜 #%s%s" % (idx, timing)})
    return result


def _context_verdict(rule: dict, window: str, credential_missing: bool) -> tuple[str, str]:
    """返回 (verdict, reason)。verdict ∈ block / warn / exempt。"""
    for pattern in rule.get("exemptPatterns") or []:
        try:
            if re.search(str(pattern), window):
                return "exempt", "命中语境豁免（%s）：客观材质、否定或科普语境，不计入扣分。" % str(pattern)
        except re.error:
            continue
    for pattern in NEGATION_PATTERNS:
        if re.search(pattern, window):
            return "exempt", "命中否定 / 科普 / 对比语境，按语境豁免处理。"
    if credential_missing:
        return "block", "产品未填写相应注册/备案凭证，按高风险处理；即使已填写也需核对获准功能。"
    if rule.get("severity") == "high":
        return "block", rule.get("reason") or "该词命中高风险规则。"
    return "warn", rule.get("reason") or "该词命中需复核规则。"


def audit(body: dict) -> dict:
    category = _category(str(body.get("category") or ""))
    platform = str(body.get("platform") or "douyin").strip().lower()
    if platform not in PLATFORM_NAMES and platform != "all":
        platform = "douyin"
    product = store.get_item("products", str(body.get("productId") or "")) if body.get("productId") else None
    product_category = _category(str((product or {}).get("category") or ""))
    if product and product_category != "all":
        category = product_category
    rules = [
        r for r in list_rules(store.list_items("compliance_rules"))
        if r.get("enabled", True)
        and r.get("category") in ("all", category)
        and (platform == "all" or platform in (r.get("platform") or list(PLATFORM_NAMES.keys())))
    ]
    whitelist = {str(x.get("phrase") or "").strip() for x in store.list_items("compliance_whitelist") if str(x.get("phrase") or "").strip()}
    findings = []
    segments = _segments(body)
    for segment in segments:
        text = segment["text"]
        for rule in rules:
            terms = list(rule.get("terms") or [])
            if rule.get("matchType") == "regex":
                for pattern in rule.get("patterns") or []:
                    try:
                        for match in re.finditer(str(pattern), text, flags=re.IGNORECASE):
                            findings.append(_make_finding(rule, match, text, segment, product, pattern))
                    except re.error:
                        continue
                continue
            for raw_term in terms:
                term = str(raw_term).strip()
                if not term:
                    continue
                for match in re.finditer(re.escape(term), text, flags=re.IGNORECASE):
                    findings.append(_make_finding(rule, match, text, segment, product, term))
    if product:
        for taboo in product.get("taboos") or []:
            for term in re.split(r"[/／、，,;；]+", str(taboo)):
                term = term.strip()
                if not term:
                    continue
                for segment in segments:
                    for match in re.finditer(re.escape(term), segment["text"], flags=re.IGNORECASE):
                        taboo_text = segment["text"]
                        findings.append({
                            "ruleId": "product_taboo_" + term, "severity": "high", "verdict": "block",
                            "title": "产品 Brief 自定义禁词", "location": segment["location"], "quote": match.group(0),
                            "start": match.start(), "end": match.end(),
                            "startUtf16": len(taboo_text[:match.start()].encode("utf-16-le")) // 2,
                            "endUtf16": len(taboo_text[:match.end()].encode("utf-16-le")) // 2,
                            "rule": "产品「%s」的自定义红线：%s" % (product.get("name") or "当前产品", term),
                            "reason": "该内容命中产品 Brief 中配置的禁词。",
                            "suggestion": "删除禁词并改用产品 Brief 中可核验的卖点描述。",
                            "safeReplacements": [], "legalSource": "产品自定义禁词", "window": taboo_text[:60],
                            "replacement": "", "segmentText": taboo_text,
                        })
    if whitelist:
        for f in findings:
            if f.get("quote") in whitelist or any(p in f.get("window", "") for p in whitelist):
                f["verdict"] = "exempt"
                f["severity"] = "low"
                f["reason"] = "命中白名单短语，按语境豁免处理。"
    seen, unique = set(), []
    for finding in findings:
        key = (finding["ruleId"], finding["location"], finding["start"], finding["end"])
        if key not in seen:
            seen.add(key)
            unique.append(finding)
    findings = unique
    block = sum(x.get("verdict") == "block" for x in findings)
    warn = sum(x.get("verdict") == "warn" for x in findings)
    exempt = sum(x.get("verdict") == "exempt" for x in findings)
    score = max(0, 100 - block * 25 - warn * 12)
    status = "存在高风险命中" if block else ("发现需复核项" if warn or body.get("frameUrls") else "未发现规则命中")
    result = {
        "ok": True,
        "status": status,
        "score": score,
        "category": category,
        "categoryName": CATEGORY_IDS.get(category, category),
        "targetType": body.get("targetType") or "script",
        "counts": {"high": block, "medium": warn, "low": 0, "exempt": exempt},
        "findings": findings,
        "warnings": WARNINGS.get(category, WARNINGS["general"]),
        "reviewNote": f"已严格按「{PLATFORM_NAMES.get(platform, '全平台')}」规则预筛；涉及功效/养生或引流词已自动给出保转化的过审替代表达。",
        "platform": platform,
        "platformName": PLATFORM_NAMES.get(platform, "全平台"),
        "platforms": list_platforms(),
        "productCredentials": {"type": product.get("productType") or "未填写", "registration": product.get("healthRegistration") or "未填写", "status": "待人工核对"} if product and category == "health_food" else None,
        "categories": list_categories(),
    }
    # 按目标平台补强引流/功效类 findings 的过审替代表达
    cta_alts = PLATFORM_SAFE_CTA.get(platform) or PLATFORM_SAFE_CTA["douyin"]
    for f in findings:
        rid = str(f.get("ruleId") or "")
        if any(k in rid for k in ("offsite", "induce", "xhs_hard_ad", "taobao_price", "kuaishou_fake")):
            merged = list(dict.fromkeys((f.get("safeReplacements") or []) + cta_alts))
            f["safeReplacements"] = merged[:4]
    if body.get("deepReview"):
        result["semanticReview"] = _semantic_review(body, findings)
    return result


def _make_finding(rule: dict, match, text: str, segment: dict, product: dict | None, term: str) -> dict:
    start, end = match.start(), match.end()
    window = text[max(0, start - 18): min(len(text), end + 18)]
    credential = rule.get("credentialRequired") or ""
    credential_missing = bool(credential and not (
        (product or {}).get("healthRegistration") or (product or {}).get("cosmeticRegistration")
    ))
    verdict, reason = _context_verdict(rule, window, credential_missing)
    severity = "high" if verdict == "block" else ("medium" if verdict == "warn" else "low")
    return {
        "ruleId": rule["id"],
        "severity": severity,
        "verdict": verdict,
        "title": rule.get("title") or "自定义红线词",
        "location": segment["location"],
        "quote": match.group(0),
        "term": term,
        "start": start,
        "end": end,
        "startUtf16": len(text[:start].encode("utf-16-le")) // 2,
        "endUtf16": len(text[:end].encode("utf-16-le")) // 2,
        "window": window,
        "rule": rule.get("reason") or rule.get("title") or "产品自定义禁词",
        "reason": reason,
        "suggestion": rule.get("suggestion") or "删除该表述，改用可核验的商品事实。",
        "safeReplacements": rule.get("safeReplacements") or [],
        "legalSource": rule.get("legalSource") or "",
        "credentialRequired": credential,
        "replacement": "",
        "segmentText": text,
    }


def _semantic_review(body: dict, findings: list[dict]) -> dict:
    """L3 多模态语义理解：识别谐音/拆字/隐喻与关键帧风险，输出结构化 JSON。"""
    try:
        from .ai_client import call_llm
        text = "\n".join(s["location"] + "：" + s["text"] for s in _segments(body))
        hint = ""
        if findings:
            hint = "规则层已命中候选：\n" + "\n".join(
                "- %s（%s）" % (f.get("quote"), f.get("verdict")) for f in findings[:20]
            ) + "\n"
        platform = str(body.get("platform") or "douyin").strip().lower()
        platform_label = PLATFORM_NAMES.get(platform, "抖音 / 千川")
        parts: list[dict[str, Any]] = [{
            "type": "text",
            "text": (
                f"你是「{platform_label}」广告素材合规与过审改写专家。请严格按「{platform_label}」平台规则识别谐音/拆字/隐喻暗示"
                "（如『三高救星』『养生调理』『睡不着喝它』『药店同款』『私信加微』『去某宝』），以及关键帧画面风险（白大褂、病历、药盒、夸张前后对比、水印/二维码）。"
                "重点：凡涉及功效/养生或引流表达，必须在 rewriteOptions 中给出**保留原视频种草/转化效果且能通过该平台审核的替代表达**"
                "（例：『养生调理』→『日常轻滋养/换季养护好物』；『加微信/去某宝』→该平台合规商品卡引导）。"
                "只返回 JSON 数组，每项字段："
                '{"quote":"原文片段","riskCategory":"风险类别","impliedClaim":"暗示主张",'
                '"confidence":0-1,"verdict":"block|warn|exempt","reason":"理由",'
                '"legalBasis":"法规或依据","rewriteOptions":["保转化过审改写1","保转化过审改写2"]}。没有风险返回 []。'
                "只指出待复核风险，不判定平台最终结果。\n"
                "类目：%s\n%s内容：\n%s" % (body.get("category") or "未指定", hint, text[:10000])
            ),
        }]
        for image in (body.get("frameUrls") or [])[:4]:
            if isinstance(image, str) and image.startswith("data:image/") and ";base64," in image:
                parts.append({"type": "image_url", "image_url": {"url": image}})
        ok, response, meta = call_llm(
            "你是广告内容预筛助手。输出严格 JSON，不作法律或平台最终判定。",
            parts, prefer_text_model=not any(p.get("type") == "image_url" for p in parts),
            timeout=60, temperature=0, max_tokens=1400,
        )
        if not ok:
            return {
                "available": False, "status": "仅完成确定性规则预筛（模型复核未完成）",
                "detail": str(response)[:300], "model": meta.get("model", ""),
                "items": [], "note": "模型不可用不等于素材违规，请结合规则层结果人工复核。",
            }
        raw = str(response).strip()
        if "```" in raw:
            for chunk in raw.split("```"):
                c = chunk.strip()
                if c.startswith("json"):
                    c = c[4:].strip()
                if c.startswith("["):
                    raw = c
                    break
        parsed = json.loads(raw)
        if not isinstance(parsed, list):
            raise ValueError("模型返回格式不是 JSON 数组")
        items = []
        for x in parsed[:12]:
            if not isinstance(x, dict):
                continue
            items.append({
                "quote": str(x.get("quote") or "")[:300],
                "riskCategory": str(x.get("riskCategory") or ""),
                "impliedClaim": str(x.get("impliedClaim") or ""),
                "confidence": x.get("confidence") if isinstance(x.get("confidence"), (int, float)) else None,
                "verdict": str(x.get("verdict") or "warn"),
                "reason": str(x.get("reason") or ""),
                "legalBasis": str(x.get("legalBasis") or ""),
                "rewriteOptions": [str(z) for z in (x.get("rewriteOptions") or []) if str(z).strip()][:4],
            })
        return {
            "available": True,
            "status": "模型提示需人工复核" if items else "模型未提出额外提示",
            "items": items, "model": meta.get("model", ""),
        }
    except Exception as exc:
        return {
            "available": False, "status": "仅完成确定性规则预筛（模型复核未完成）",
            "detail": str(exc)[:300], "items": [],
            "note": "模型不可用不等于素材违规，请结合规则层结果人工复核。",
        }


def rewrite(body: dict) -> dict:
    """生成可供用户复核的全文改写，并对改写稿重新运行确定性规则。"""
    import re as _re
    original = str(body.get("text") or "")
    if not original.strip():
        raise ValueError("待改写正文为空")
    product = store.get_item("products", str(body.get("productId") or "")) if body.get("productId") else None
    facts = {key: product.get(key) for key in ("name", "category", "sellingPoints", "price", "taboos", "healthRegistration") if product and product.get(key)}
    prompt = ("请把广告文案改写为较低风险、事实可核验的版本。只输出 JSON 对象 {\"text\":\"改写全文\"}。保留原有段落和转化意图；删除疾病治疗、人体功效、绝对承诺及无凭据效果，不得编造效果、资质、检测数据、价格或优惠；只可使用给定商品事实。若无法安全改写某句，删除该句。不要声称平台审核必过。\n类目：%s\n商品事实：%s\n原文：\n%s" % (body.get("category") or "未指定", json.dumps(facts, ensure_ascii=False), original[:12000]))
    from .ai_client import call_llm
    ok, response, meta = call_llm("你是审慎的广告文案编辑，只输出符合指定 JSON 结构的内容。", [{"type": "text", "text": prompt}], prefer_text_model=True, timeout=60, temperature=0, max_tokens=2200)
    if not ok:
        raise RuntimeError(str(response)[:400])
    value = str(response).strip()
    if value.startswith("```"):
        value = _re.sub(r"^```(?:json)?\s*|\s*```$", "", value, flags=_re.IGNORECASE).strip()
    try:
        parsed = json.loads(value)
    except json.JSONDecodeError:
        try:
            parsed = json.loads(value[value.find("{"):value.rfind("}") + 1]) if "{" in value and "}" in value else None
        except json.JSONDecodeError:
            parsed = None
    if isinstance(parsed, dict):
        rewritten = next((parsed.get(key) for key in ("text", "rewrittenText", "content", "rewrite") if isinstance(parsed.get(key), str)), None)
        if rewritten is None and len(parsed) == 1 and isinstance(next(iter(parsed.values())), str):
            rewritten = next(iter(parsed.values()))
    else:
        rewritten = value if isinstance(value, str) else None
    if not isinstance(rewritten, str) or not rewritten.strip():
        raise ValueError("改写模型未返回有效正文")
    report = audit({**body, "text": rewritten, "deepReview": False})
    return {"ok": True, "text": rewritten, "report": report, "model": meta.get("model", ""), "original": original}
