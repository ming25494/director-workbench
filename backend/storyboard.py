"""编导视角分镜提取、骨架转换、AI 改写与三单生成器（严格数据真实性红线）。

真实性铁律：
1. 绝不按镜头位置/百分比猜测叙事作用（narrativeRole）；无 VLM / 人工标注时明确标空并列入 missing。
2. 严禁把低置信度或带 uncertain 的像素推断展示为确定结论；所有推断字段必须附带置信度、依据与来源。
3. 严禁在初始化剧本或导出执行单时自动编造占位台词、默认音效或未经证实的产品功效；未填项一律标「—（待补）」。
"""
from __future__ import annotations
import json
import urllib.error
import urllib.request
from typing import Any

from .ai_client import call_llm, resolve_ai_config
from .rea_adapter import load_raw_breakdown, resolve_safe_asset
from .store import store


def _extract_texts(shot: dict) -> tuple[str, str]:
    subtitles: list[str] = []
    overlays: list[str] = []
    tracks = ((shot.get("text") or {}).get("tracks")) or []
    for tr in tracks:
        kind = str(tr.get("kind") or "")
        texts = [str(t).strip() for t in (tr.get("texts") or []) if str(t).strip()]
        if not texts:
            continue
        if kind == "subtitle":
            subtitles.extend(texts)
        else:
            overlays.extend(texts)

    def dedup(arr: list[str]) -> str:
        seen: set[str] = set()
        out = []
        for x in arr:
            if x not in seen:
                seen.add(x)
                out.append(x)
        return " / ".join(out)

    return dedup(subtitles), dedup(overlays)


def _camera_summary(shot: dict) -> str:
    aspects = shot.get("aspects") or {}
    framing = ((aspects.get("framing") or {}).get("result")) or {}
    camera = ((aspects.get("camera") or {}).get("result")) or {}
    lighting = ((aspects.get("lighting") or {}).get("result")) or {}
    grade = ((aspects.get("grade") or {}).get("result")) or {}
    parts = [
        framing.get("shot_size"),
        camera.get("support_zh") or camera.get("move"),
        lighting.get("setup_name") or lighting.get("key_direction"),
        grade.get("look"),
    ]
    return " · ".join([str(p) for p in parts if p])


def _extract_sfx_by_shot(bd: dict, start: float, end: float) -> list[str]:
    """仅提取 breakdown.json 里真实检出的音效事件（零编造）。"""
    hits: list[str] = []
    audio = bd.get("audio") or {}
    events = (
        (bd.get("audio_plan") or {}).get("sfx_merged")
        or audio.get("sfx")
        or audio.get("sfx_events")
        or (bd.get("packaging") or {}).get("sfx")
        or []
    )
    if not isinstance(events, list):
        return []
    for ev in events:
        if not isinstance(ev, dict):
            continue
        t = ev.get("t") if ev.get("t") is not None else ev.get("time")
        if t is None:
            continue
        try:
            tf = float(t)
        except Exception:
            continue
        if start - 0.1 <= tf <= end + 0.1:
            label = ev.get("label") or ev.get("type") or ev.get("kind") or "音效候选"
            src = ev.get("source") or ""
            on = ev.get("on") or {}
            anchor = on.get("what") or ""
            tag = f"{tf:.1f}s {label}" + (f"（卡在：{anchor}）" if anchor else "") + (" [信号候选·待确认]" if "deterministic" in str(src) else "")
            hits.append(tag)
    return hits


def build_director_breakdown(job_id: str) -> dict | None:
    """将 rea-video 的 breakdown.json 严格按「实测 / 推断 / 缺失」三层映射输出。"""
    bd = load_raw_breakdown(job_id)
    if not bd:
        return None

    source = bd.get("source") or {}
    summary = bd.get("summary") or {}
    audio = bd.get("audio") or {}
    raw_shots = bd.get("shots") or []
    total = len(raw_shots)
    job_meta = store.get_all_job_meta().get(job_id) or {}

    vlm_active = bool(bd.get("whole_video_vlm")) or any(bool(s.get("vlm")) for s in raw_shots)
    transcode_degraded = any(
        bool(((s.get("deterministic") or {}).get("facts") or {}).get("transcode_degraded"))
        for s in raw_shots
    )

    shots_out: list[dict[str, Any]] = []
    uncertain_count = 0

    for sh in raw_shots:
        idx = int(sh.get("index") or (len(shots_out) + 1))
        start = round(float(sh.get("start") or 0.0), 2)
        end = round(float(sh.get("end") or 0.0), 2)
        dur = round(float(sh.get("duration") or max(0.0, end - start)), 2)
        base = sh.get("base") or {}
        assets = sh.get("assets") or {}
        repl = sh.get("replication") or {}
        capsule = repl.get("capsule") or {}
        subtitle_text, overlay_text = _extract_texts(sh)
        uncertain = str(base.get("uncertain") or "").strip()
        conf = round(float(base.get("confidence") or 0.0), 3)
        is_uncertain = bool(uncertain) or conf < 0.7
        if is_uncertain:
            uncertain_count += 1

        vlm = sh.get("vlm") or {}
        narrative = sh.get("narrative") or {}
        nar_role = str(narrative.get("role") or "").strip()
        nar_point = str(narrative.get("point") or "").strip()
        visual_desc = str(vlm.get("description") or "").strip()
        ai_prompt = str(capsule.get("prompt") or "").strip()
        sfx_hits = _extract_sfx_by_shot(bd, start, end)

        missing: list[str] = []
        if not visual_desc:
            missing.append("画面语义描述（未开 VLM）")
        if not nar_role:
            missing.append("叙事作用（未标注，禁止自动臆测）")
        if not ai_prompt:
            missing.append(str(capsule.get("prompt_missing") or "AI 生成提示词（未开 VLM）"))
        if is_uncertain:
            missing.append("制作方式待人工看图确认")

        sheet_rel = assets.get("sheet") or ""
        first_rel = assets.get("first_frame") or ""
        last_rel = assets.get("last_frame") or ""

        shots_out.append(
            {
                "id": sh.get("id") or f"shot_{idx:03d}",
                "index": idx,
                "start": start,
                "end": end,
                "duration": dur,
                "transitionIn": sh.get("transition_in") or "",
                # 推断层（附来源与置信度）
                "label": base.get("label") or "unknown",
                "labelZh": base.get("label_zh") or "待确认",
                "confidence": conf,
                "decidedBy": base.get("decided_by") or "unknown",
                "evidence": list(base.get("evidence") or []),
                "uncertain": uncertain,
                "isUncertain": is_uncertain,
                "verdict": sh.get("verdict") or "",
                # 叙事层（绝不按位置猜测）
                "narrativeRole": nar_role,
                "narrativePoint": nar_point,
                "narrativeSource": "vlm_or_review" if nar_role else "missing",
                # 实测层（OCR + 像素/信号测量）
                "visualDesc": visual_desc,
                "subtitle": subtitle_text,
                "overlay": overlay_text,
                "cameraNote": _camera_summary(sh),
                "sfxDetected": sfx_hits,
                "lighting": (((sh.get("aspects") or {}).get("lighting") or {}).get("result")) or {},
                "framing": (((sh.get("aspects") or {}).get("framing") or {}).get("result")) or {},
                "grade": (((sh.get("aspects") or {}).get("grade") or {}).get("result")) or {},
                # 复刻路线（来自工具规则，非编造）
                "replicationNote": repl.get("note") or "",
                "replicationEngine": capsule.get("engine") or "",
                "aiPrompt": ai_prompt,
                "missing": missing,
                "thumbUrl": f"/api/rea/asset/{job_id}/{sheet_rel}" if sheet_rel else "",
                "firstFrameUrl": f"/api/rea/asset/{job_id}/{first_rel}" if first_rel else "",
                "lastFrameUrl": f"/api/rea/asset/{job_id}/{last_rel}" if last_rel else "",
            }
        )

    global_missing: list[str] = []
    if not vlm_active:
        global_missing.append("本任务未启用 VLM（仅信号与 OCR 实测）：画面语义、叙事线、AI 提示词与轻音效均留空待补")
    if transcode_degraded:
        global_missing.append("原片经平台二次转码（传感器噪声被抹除）：实拍与 AI 区分置信度偏低，必须以首中尾帧人工复核为准")
    if uncertain_count:
        global_missing.append(f"共 {uncertain_count}/{total} 个镜头制作方式为低置信/待确认，已标黄提醒")

    has_report = resolve_safe_asset(job_id, "report.html") is not None
    has_storyboard = resolve_safe_asset(job_id, "storyboard.jpg") is not None
    has_audio_png = resolve_safe_asset(job_id, "audio.png") is not None
    has_vocals = resolve_safe_asset(job_id, "stems/vocals.wav") is not None
    has_music = resolve_safe_asset(job_id, "stems/music.wav") is not None

    return {
        "jobId": job_id,
        "displayName": str(job_meta.get("displayName") or ""),
        "source": {
            "filename": source.get("filename") or source.get("file") or f"{job_id}.mp4",
            "duration": round(float(source.get("duration") or 0.0), 2),
            "size": f"{source.get('width', '?')}x{source.get('height', '?')}" if source.get("width") else source.get("size", ""),
            "fps": source.get("fps"),
            "aspect": source.get("aspect_ratio") or source.get("aspect") or "",
            "sha256Head": str(source.get("sha256_head") or "")[:12],
        },
        "provenance": {
            "vlmActive": vlm_active,
            "transcodeDegraded": transcode_degraded,
            "readers": ["tools"] + (["vlm"] if vlm_active else []),
            "missingSummary": global_missing,
        },
        "summary": {
            "verdict": summary.get("verdict") or summary.get("headline") or "",
            "confidence": summary.get("confidence"),
            "shotCount": total,
            "uncertainCount": uncertain_count,
            "bpm": audio.get("bpm") or audio.get("tempo"),
            "hasSpeech": bool(bd.get("speech")),
        },
        "assets": {
            "reportUrl": f"/api/rea/asset/{job_id}/report.html" if has_report else "",
            "storyboardUrl": f"/api/rea/asset/{job_id}/storyboard.jpg" if has_storyboard else "",
            "audioUrl": f"/api/rea/asset/{job_id}/audio.png" if has_audio_png else "",
            "vocalsUrl": f"/api/rea/asset/{job_id}/stems/vocals.wav" if has_vocals else "",
            "musicUrl": f"/api/rea/asset/{job_id}/stems/music.wav" if has_music else "",
        },
        "shots": shots_out,
    }


def script_from_breakdown(job_id: str, product: dict | None, title: str = "") -> dict | None:
    """用真实拆片骨架初始化编导剧本：只填原片实测数据，新稿字段留空待编导或 AI 真实改写。"""
    bd = build_director_breakdown(job_id)
    if not bd:
        return None
    prod_name = (product or {}).get("name") or "未绑定产品"
    src_label = bd.get("displayName") or bd["source"]["filename"]

    shots = []
    for sh in bd["shots"]:
        mode_text = (
            f"待确认(倾向{sh['labelZh']})"
            if sh["isUncertain"]
            else sh["labelZh"]
        )
        shots.append(
            {
                "index": sh["index"],
                "sourceShotId": sh["id"],
                "start": sh["start"],
                "end": sh["end"],
                "duration": sh["duration"],
                "thumbUrl": sh["thumbUrl"],
                "narrativeRole": sh["narrativeRole"],  # 仅保留真实标注，无则为空
                "productionMode": mode_text,
                "origVisual": sh["visualDesc"],        # 仅保留真实 VLM 描述，无则为空
                "origVoiceover": sh["subtitle"],       # 真实 OCR 字幕
                "origOverlay": sh["overlay"],          # 真实 OCR 花字/标题
                "origUncertain": sh["uncertain"],
                "origConfidence": sh["confidence"],
                "newVisual": "",                       # 严格留空，绝不自动编造
                "newVoiceover": "",                    # 严格留空，绝不自动编造
                "newOverlay": "",
                "props": "",
                "cameraNote": sh["cameraNote"],        # 实测景别/机位/布光/调色
                "aiPrompt": sh["aiPrompt"],
                "sfxNote": "；".join(sh["sfxDetected"]),
                "editedBy": "unfilled",
            }
        )

    return {
        "title": title.strip() or f"{prod_name} · 改写脚本（源 {src_label}）",
        "sourceJobId": job_id,
        "sourceFilename": src_label,
        "sourceVlmActive": bd["provenance"]["vlmActive"],
        "sourceUncertainCount": bd["summary"]["uncertainCount"],
        "productId": (product or {}).get("id") or "",
        "templateId": "",
        "hookType": "",
        "status": "draft",
        "totalDuration": bd["source"]["duration"],
        "bpm": bd["summary"].get("bpm"),
        "shots": shots,
    }


def script_from_template(template: dict, product: dict | None, title: str = "") -> dict:
    """用爆款骨架模板初始化剧本：保留真实节拍与参考，新稿字段严格留空不编造。"""
    prod_name = (product or {}).get("name") or "未绑定产品"
    shots = []
    t_cursor = 0.0
    for idx, st in enumerate(template.get("shots") or []):
        dur = round(float(st.get("duration") or 0.0), 2)
        shots.append(
            {
                "index": idx + 1,
                "sourceShotId": st.get("sourceShotId") or f"tpl_{idx+1:02d}",
                "start": round(t_cursor, 2),
                "end": round(t_cursor + dur, 2),
                "duration": dur,
                "thumbUrl": st.get("thumbUrl") or "",
                "narrativeRole": st.get("narrativeRole") or "",
                "productionMode": st.get("productionMode") or "待确认",
                "origVisual": st.get("structureHint") or "",
                "origVoiceover": st.get("origVoiceover") or "",
                "origOverlay": st.get("origOverlay") or "",
                "origUncertain": st.get("origUncertain") or "",
                "newVisual": "",
                "newVoiceover": "",
                "newOverlay": "",
                "props": "",
                "cameraNote": st.get("cameraNote") or "",
                "aiPrompt": "",
                "sfxNote": st.get("sfxNote") or "",
                "editedBy": "unfilled",
            }
        )
        t_cursor += dur

    return {
        "title": title.strip() or f"{prod_name} · 套用模板「{template.get('name', '未命名')}」",
        "sourceJobId": template.get("sourceJobId") or "",
        "sourceFilename": template.get("sourceFilename") or "",
        "sourceVlmActive": bool(template.get("sourceVlmActive")),
        "sourceUncertainCount": int(template.get("sourceUncertainCount") or 0),
        "productId": (product or {}).get("id") or "",
        "templateId": template.get("id") or "",
        "hookType": template.get("hookType") or "",
        "status": "draft",
        "totalDuration": round(t_cursor, 2),
        "bpm": template.get("bpm"),
        "shots": shots,
    }


def scan_taboo_hits(script: dict, product: dict | None) -> list[dict]:
    """按产品 Brief 配置的违禁词表扫描全部新口播与新花字。"""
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
    for s in script.get("shots") or []:
        text_v = str(s.get("newVoiceover") or "")
        text_o = str(s.get("newOverlay") or "")
        for w in words:
            if w in text_v or w in text_o:
                hits.append({"shot": s.get("index"), "word": w})
    return hits


def generate_three_sheets(script: dict, product: dict | None) -> dict[str, Any]:
    """严格保真生成 3 张落地执行单：未填项标「—（待补）」，附真实性声明与违禁词自检。"""
    title = script.get("title") or "未命名脚本"
    shots = script.get("shots") or []
    total_dur = round(sum(float(s.get("duration") or 0) for s in shots), 1)
    prod_name = (product or {}).get("name") or "—（未绑定产品 Brief）"
    taboo_list = (product or {}).get("taboos") or []
    taboos_text = "、".join(taboo_list) if taboo_list else "—（未在产品 Brief 配置违禁词表，请补充）"
    taboo_hits = scan_taboo_hits(script, product)

    filled_voice = sum(1 for s in shots if str(s.get("newVoiceover") or "").strip())
    filled_visual = sum(1 for s in shots if str(s.get("newVisual") or "").strip())
    vlm_flag = "已启用 VLM" if script.get("sourceVlmActive") else "未启用 VLM（原片仅信号与 OCR 实测，无自动画面语义）"

    truth_block = [
        "> **数据真实性与来源声明**",
        f"> - 原片任务：`{script.get('sourceJobId') or '自定义新建'}`（{vlm_flag}）",
        f"> - 原片实测字段：时长、起止时间、OCR 原字幕/原花字、景别/机位/布光测量值",
        f"> - 编导改写进度：新口播已填 **{filled_voice}/{len(shots)}** 镜，新画面已填 **{filled_visual}/{len(shots)}** 镜；未填项一律标 `—（待补）`，严禁自动编造",
        (
            f"> - ⚠️ **违禁词命中告警（{len(taboo_hits)} 处）**："
            + "、".join(f"#{h['shot']}「{h['word']}」" for h in taboo_hits)
            if taboo_hits
            else f"> - 违禁词自检：{'未命中已配置红线词' if taboo_list else '未配置红线词表（待补）'}"
        ),
        "",
    ]

    def cell(val: Any) -> str:
        s = str(val or "").strip().replace("|", "／").replace("\n", " ")
        return s if s else "—（待补）"

    # 1) 拍摄通告单
    shoot_lines = [
        f"# 拍摄通告单 · {title}",
        "",
        *truth_block,
        f"- **产品**：{prod_name} ｜ **总时长**：{total_dur}s ｜ **总镜数**：{len(shots)} 镜",
        f"- **合规红线（口播禁说）**：{taboos_text}",
        "",
        "## 逐镜拍摄与提词表",
        "",
        "| 镜号 | 时长(实测) | 叙事作用 | 制作方式 | 景别/机位/布光(实测) | 新画面动作(编导填) | 道具(编导填) | 新口播提词(编导填) |",
        "|---|---|---|---|---|---|---|---|",
    ]
    all_props: set[str] = set()
    for s in shots:
        props = str(s.get("props") or "").strip()
        if props:
            all_props.add(props)
        shoot_lines.append(
            f"| #{s.get('index')} | {s.get('duration', 0)}s | {cell(s.get('narrativeRole'))} | "
            f"{cell(s.get('productionMode'))} | {cell(s.get('cameraNote'))} | "
            f"{cell(s.get('newVisual'))} | {cell(props)} | {cell(s.get('newVoiceover'))} |"
        )
    shoot_lines += ["", "## 道具准备清单", ""]
    if all_props:
        shoot_lines.extend(f"- [ ] {p}" for p in sorted(all_props))
    else:
        shoot_lines.append("- [ ] —（尚未在分镜中填写道具，待编导补充）")

    # 2) 剪辑包装单
    edit_lines = [
        f"# 剪辑包装单 · {title}",
        "",
        *truth_block,
        f"- **目标总时长**：{total_dur}s ｜ **原片实测 BPM**：{script.get('bpm') or '—（未测得）'} ｜ **切镜数**：{len(shots)}",
        "",
        "## 时间轴包装与音效卡点表",
        "",
        "| 镜号 | 起止时间(实测) | 时长 | 新口播字幕(编导填) | 新屏幕花字(编导填) | 原片OCR参考 | 音效/卡点(实测或编导填) |",
        "|---|---|---|---|---|---|---|",
    ]
    for s in shots:
        orig_ref = " / ".join([x for x in (s.get("origVoiceover"), s.get("origOverlay")) if x])
        edit_lines.append(
            f"| #{s.get('index')} | {s.get('start', 0)}–{s.get('end', 0)}s | {s.get('duration', 0)}s | "
            f"{cell(s.get('newVoiceover'))} | {cell(s.get('newOverlay'))} | "
            f"{cell(orig_ref)} | {cell(s.get('sfxNote'))} |"
        )

    # 3) AI / 混剪生成单
    ai_shots = [s for s in shots if "AI" in str(s.get("productionMode") or "").upper() or str(s.get("aiPrompt") or "").strip()]
    ai_lines = [
        f"# AI / 混剪生成单 · {title}",
        "",
        *truth_block,
        f"- **标记含 AI / 有提示词镜头数**：{len(ai_shots)} / {len(shots)} 镜（注：若原片未开 VLM，标「待确认(倾向AI)」的镜头请先看图确认是否真用 AI 生成）",
        "",
        "| 镜号 | 目标时长 | 制作方式状态 | 新画面目标(编导填) | 原片参考帧 | AI 生成提示词 |",
        "|---|---|---|---|---|---|",
    ]
    if ai_shots:
        for s in ai_shots:
            ai_lines.append(
                f"| #{s.get('index')} | {s.get('duration', 0)}s | {cell(s.get('productionMode'))} | "
                f"{cell(s.get('newVisual'))} | {'有原片首中尾帧图' if s.get('thumbUrl') else '无'} | "
                f"{cell(s.get('aiPrompt'))} |"
            )
    else:
        ai_lines.append("| — | — | 无 AI 类镜头 | — | — | — |")

    return {
        "shooting": "\n".join(shoot_lines),
        "editing": "\n".join(edit_lines),
        "ai": "\n".join(ai_lines),
        "tabooHits": taboo_hits,
    }


def ai_rewrite_script(script: dict, product: dict | None, instruction: str = "", opts: dict | None = None) -> tuple[bool, dict | str]:
    """爆款升级 · AI 二创引擎：根据爆款选题 + 升级方向（可选绑定产品/选题公式），
    独立创作全局设定、负面提示词、完整分镜脚本与逐镜 AI 视频提示词（不依赖原对标视频画面）。
    """
    base_url, api_key, model, _ = resolve_ai_config(prefer_text_model=True)
    if not (base_url and api_key and model):
        return False, "尚未配置全局 API：请在左侧「🔑 API 配置中心」填写 Base URL、API Key 与 Model"
    op = opts or {}
    topic = str(op.get("topic") or script.get("topic") or script.get("title") or "").strip()
    idea = (instruction or "").strip()
    target_engine = str(op.get("targetEngine") or (script.get("globalSpec") or {}).get("targetEngine") or "seedance-2.0").strip()
    topic_formula = str(op.get("topicFormula") or "").strip()
    target_shots = int(op.get("targetShots") or 0)
    if target_shots < 3 or target_shots > 24:
        existing_n = len(script.get("shots") or [])
        target_shots = existing_n if 3 <= existing_n <= 24 else 8

    if not product and not idea and not topic:
        return False, "请填写「爆款选题」或「升级方向 / 创意想法」（或绑定产品 Brief）"

    if product:
        mode_block = (
            "【创作模式：产品结合 · 爆款升级二创】\n"
            "1. 只能使用【我方产品 Brief】中明确给出的卖点、价格、痛点与人群，绝不编造未提供的检测报告、百分比数据、专利号或功效承诺。\n"
            "2. 严格避开【违禁词】列表中的任何词。\n"
            f"【我方产品 Brief】\n{json.dumps(product, ensure_ascii=False)}\n\n"
        )
    else:
        mode_block = (
            "【创作模式：纯爆款选题 · AI 视频二创升级（不带商品）】\n"
            "1. 紧扣用户的【爆款选题】与【升级方向】进行原创二次创作，不要硬塞商品广告或编造虚假数据。\n"
            "2. 强化前 3 秒钩子、视觉冲击力、冲突递进与反转爽点，直接适配 AI 视频模型生成。\n\n"
        )

    prompt = (
        f"你是顶级短视频爆款导演 + AI 视频提示词架构师。请根据以下【爆款选题】与【升级方向】，"
        f"为目标引擎 **{target_engine}** 创作一套完整的**爆款升级 AI 二创方案**（共 **{target_shots} 镜**，完全原创拓展，不照搬原片画面）：\n\n"
        f"【爆款选题】{topic or '由创意方向决定'}\n"
        f"【参考爆款母公式（可选）】{topic_formula or '按最易出爆款的钩子→递进→高潮反转→收口结构设计'}\n"
        f"【用户升级方向 / 创意想法】{idea or '在同类爆款基础上拉高视觉奇观与反转密度，节奏紧凑，口播自然有网感（约4字/秒）。'}\n\n"
        f"{mode_block}"
        "请严格返回纯 JSON（不要 markdown 代码块），结构如下：\n"
        "{\n"
        '  "title": "更具爆款网感的新标题",\n'
        '  "hookType": "选题/钩子类型",\n'
        '  "upgradeHighlights": "一句话说明本次相对常规做法的爆款升级点",\n'
        '  "globalSpec": {\n'
        '    "format": "画幅比例与目标总时长（如 9:16 竖屏 · 约30s）",\n'
        '    "visualStyleZh": "统一视觉风格与调色基调",\n'
        '    "lightingSpecZh": "统一光影方案",\n'
        '    "cameraSpecZh": "镜头语言与运镜节奏",\n'
        '    "soundSpecZh": "人声风格 + BGM 风格/BPM + 音效策略",\n'
        '    "globalPromptPrefixZh": "中文全局风格锚定前缀（可直接拼到每镜前）",\n'
        '    "globalPromptPrefixEn": "English global visual style anchor prefix",\n'
        '    "negativeZh": "完整中文全局负面提示词（防崩坏/防闪烁/防乱码字幕）",\n'
        '    "negativeEn": "Complete English global negative prompt"\n'
        "  },\n"
        '  "shots": [\n'
        '    {"index":1,"duration":3.0,"narrativeRole":"抓注意(Hook)","productionMode":"AI视频","cameraNote":"景别+机位+运镜","newVisual":"具体画面动作与主体细节","newVoiceover":"口播台词","newOverlay":"屏幕花字/标题","props":"核心道具","sfxNote":"音效卡点","imagePromptZh":"首帧生图完整中文Prompt","imagePromptEn":"First-frame English prompt","aiPrompt":"视频动态与运镜中文Prompt","videoPromptEn":"Video motion English prompt","shotNegativeZh":"单镜负面词中文","shotNegativeEn":"Shot negative EN"}\n'
        "  ]\n"
        "}\n"
        f"要求：shots 必须连续输出 {target_shots} 镜（index 1..{target_shots}），每镜提示词完整自洽、可直接粘进 {target_engine} 生成。"
    )

    ok_llm, content, meta = call_llm(
        "只输出严格合法的 JSON。若为产品改写绝不编造 Brief 外参数；若为纯创意二创紧扣爆款选题不硬塞广告。",
        [{"type": "text", "text": prompt}],
        prefer_text_model=True,
        timeout=130,
        temperature=0.65 if not product else 0.5,
    )
    if not ok_llm:
        return False, f"AI 爆款升级生成失败（协议 {meta.get('wireApi')}）：{content}"
    try:
        cleaned = content.strip()
        if "```" in cleaned:
            parts = cleaned.split("```")
            for p in parts:
                p = p.strip()
                if p.startswith("json"):
                    p = p[4:].strip()
                if p.startswith("{"):
                    cleaned = p
                    break
        parsed = json.loads(cleaned)
        raw_shots = parsed.get("shots") or []
        t_cursor = 0.0
        updated_shots = []
        for i, hit in enumerate(raw_shots, start=1):
            dur = round(float(hit.get("duration") or 3.0), 2)
            updated_shots.append(
                {
                    "index": i,
                    "sourceShotId": f"up_{i:02d}",
                    "start": round(t_cursor, 2),
                    "end": round(t_cursor + dur, 2),
                    "duration": dur,
                    "narrativeRole": str(hit.get("narrativeRole") or ""),
                    "productionMode": str(hit.get("productionMode") or f"AI({target_engine})"),
                    "cameraNote": str(hit.get("cameraNote") or ""),
                    "newVisual": str(hit.get("newVisual") or ""),
                    "newVoiceover": str(hit.get("newVoiceover") or ""),
                    "newOverlay": str(hit.get("newOverlay") or ""),
                    "props": str(hit.get("props") or ""),
                    "sfxNote": str(hit.get("sfxNote") or ""),
                    "imagePromptZh": str(hit.get("imagePromptZh") or ""),
                    "imagePromptEn": str(hit.get("imagePromptEn") or ""),
                    "aiPrompt": str(hit.get("aiPrompt") or hit.get("videoPromptZh") or ""),
                    "videoPromptEn": str(hit.get("videoPromptEn") or ""),
                    "shotNegativeZh": str(hit.get("shotNegativeZh") or ""),
                    "shotNegativeEn": str(hit.get("shotNegativeEn") or ""),
                    "editedBy": "ai",
                }
            )
            t_cursor += dur

        gs_in = parsed.get("globalSpec") or {}
        gs_out = dict(script.get("globalSpec") or {})
        gs_out["targetEngine"] = target_engine
        for k in ("format", "visualStyleZh", "lightingSpecZh", "cameraSpecZh", "soundSpecZh", "globalPromptPrefixZh", "globalPromptPrefixEn", "negativeZh", "negativeEn"):
            if gs_in.get(k):
                gs_out[k] = str(gs_in[k]).strip()

        out = dict(script)
        if parsed.get("title"):
            out["title"] = str(parsed["title"]).strip()
        if parsed.get("hookType"):
            out["hookType"] = str(parsed["hookType"]).strip()
        out["topic"] = topic or out.get("title") or ""
        out["upgradeHighlights"] = str(parsed.get("upgradeHighlights") or "").strip()
        out["globalSpec"] = gs_out
        out["shots"] = updated_shots
        out["totalDuration"] = round(t_cursor, 2)
        out["status"] = "ai_upgraded"
        out["generatedBy"] = f"ai:{meta.get('model') or model} ({meta.get('wireApi')})"
        return True, out
    except Exception as exc:
        return False, f"AI 返回解析失败：{exc}"
