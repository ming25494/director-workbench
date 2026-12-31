"""爆款复刻 AI 反推引擎：全局设定 / 负面提示词 / 人物资产 / 场景资产 / 脚本细拆 / 逐镜提示词。

数据真实性铁律：
1. 离线基准模式 100% 取自 breakdown.json 实测字段（aspects / packaging / audio_plan / production_plan / shots），
   未运行视觉模型时绝不编造人物长相、服装或未检出的画面剧情，明确标示「待视觉反推或人工补全」。
2. AI 视觉反推模式会真实读取 storyboard.jpg 与代表镜头帧图（base64 image_url）连同实测字幕、光影、景别
   一起送给多模态模型看图反推，禁止脱离图片自由臆想。
"""
from __future__ import annotations

import base64
import json
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from .ai_client import call_llm, resolve_ai_config
from .rea_adapter import list_all_jobs, load_raw_breakdown, resolve_safe_asset
from .store import now_iso, store
from .storyboard import build_director_breakdown

ENGINE_OPTIONS = [
    {"id": "seedance-2.0", "name": "Seedance 2.0（即梦 / 字节）", "hint": "支持多镜连出与参考图约束（@图片1/@视频1）"},
    {"id": "minimax-h3", "name": "MiniMax H3（海螺）", "hint": "强调多模态声画一体、主体与运镜连续描述"},
    {"id": "kling-3.0", "name": "Kling 3.0（可灵）", "hint": "擅长首尾帧控制与电商实拍质感运动"},
    {"id": "veo-3.1", "name": "Veo 3.1", "hint": "强调电影级镜头语言、自然光影与原生音效"},
    {"id": "universal", "name": "通用图生视频（中英双语）", "hint": "适配任意主流文生图 + 图生视频模型"},
]

TOPIC_CATEGORIES = [
    "荒诞假设/反差脑洞",
    "职场/行业痛点吐槽",
    "对比实测/实验证明",
    "反转剧情/短剧带货",
    "干货科普/避坑揭秘",
    "口播观点/情绪共鸣",
    "开箱测评/场景种草",
    "价格锚定/福利逼单",
    "其他选题",
]

DEFAULT_NEGATIVE_CATEGORIES = [
    {
        "key": "quality",
        "title": "画质与伪影防崩",
        "zh": "低分辨率，模糊，过曝，欠曝，噪点严重，压缩伪影，色带断层，塑料感，廉价CG感，画面涂抹，过饱和荧光色",
        "en": "lowres, blurry, out of focus, overexposed, underexposed, heavy noise, jpeg artifacts, color banding, plastic skin, cheap CGI, oversaturated, muddy texture",
    },
    {
        "key": "anatomy",
        "title": "人物脸手与肢体防崩",
        "zh": "人脸变形，五官错位，眼神呆滞，恐怖谷，多指，少指，手指粘连，畸形手臂，僵硬表情，口型严重错位，人物跨镜头换脸",
        "en": "deformed face, asymmetrical eyes, uncanny valley, extra fingers, missing fingers, fused fingers, malformed hands, extra limbs, stiff posture, identity drift across shots",
    },
    {
        "key": "product",
        "title": "电商商品与文字防崩",
        "zh": "商品变形，包装扭曲，Logo错乱，乱码文字，不可读标签，材质失真，物理穿模，液体/布料运动反物理",
        "en": "distorted product, warped packaging, garbled logo, gibberish text, unreadable label, melted object, clipping, physically impossible motion",
    },
    {
        "key": "motion",
        "title": "镜头闪烁与转场防崩",
        "zh": "画面闪烁，高频抖动，背景蠕动变形，突然跳帧，构图漂移，光影突变，莫名其妙的物体凭空出现或消失",
        "en": "flickering, temporal jitter, warping background, sudden jump cut artifacts, unstable framing, abrupt lighting shift, morphing objects, popping elements",
    },
    {
        "key": "watermark",
        "title": "水印与自带乱码字幕防崩",
        "zh": "平台水印，抖音号角标，自带乱码字幕，多余花字，边框黑边，UI图标残留，时间戳水印",
        "en": "watermark, logo overlay, burned-in gibberish subtitles, random text overlay, black bars, UI icons, timestamp",
    },
]


def _join_negative(categories: list[dict], lang: str) -> str:
    return "，".join([c[lang] for c in categories if c.get(lang)]) if lang == "zh" else ", ".join([c[lang] for c in categories if c.get(lang)])


def _collect_full_transcript(bd: dict) -> list[dict]:
    """从 packaging.text_cues 提取 100% 实测时间轴字幕（按时间排序）。"""
    cues = ((bd.get("packaging") or {}).get("text_cues")) or []
    out: list[dict] = []
    for c in cues:
        if not isinstance(c, dict):
            continue
        kind = str(c.get("kind") or "")
        text = str(c.get("text") or "").strip()
        if not text:
            continue
        style = c.get("style") or {}
        out.append(
            {
                "t0": round(float(c.get("t0") or 0.0), 2),
                "t1": round(float(c.get("t1") or 0.0), 2),
                "kind": kind,
                "kindZh": str(c.get("kind_zh") or kind),
                "text": text,
                "conf": round(float(c.get("conf") or 0.0), 3),
                "style": f"{style.get('fill_name', '')}字/{style.get('stroke_name', '')}边" if style.get("fill_name") else "",
            }
        )
    out.sort(key=lambda x: (x["t0"], x["t1"]))
    return out


def _collect_sfx_events(bd: dict) -> list[dict]:
    events = ((bd.get("audio_plan") or {}).get("sfx_merged")) or []
    out: list[dict] = []
    for ev in events:
        if not isinstance(ev, dict):
            continue
        on = ev.get("on") or {}
        out.append(
            {
                "t": round(float(ev.get("t") or 0.0), 2),
                "dur": round(float(ev.get("dur") or 0.0), 2),
                "type": str(ev.get("type") or "音效"),
                "confidence": str(ev.get("confidence") or ""),
                "source": str(ev.get("source") or ""),
                "anchor": str(on.get("what") or on.get("type") or ""),
            }
        )
    out.sort(key=lambda x: x["t"])
    return out


def _build_global_spec(bd: dict, dir_bd: dict, target_engine: str) -> dict:
    aspects = bd.get("aspects") or {}
    audio = bd.get("audio") or {}
    music = audio.get("music") or {}
    voice = audio.get("voice") or {}
    sound_src = bd.get("sound_sources") or {}
    sfx_events = _collect_sfx_events(bd)
    source = dir_bd.get("source") or {}

    def lines_of(key: str) -> str:
        arr = ((aspects.get(key) or {}).get("lines")) or []
        return " ".join([str(x).strip() for x in arr if str(x).strip()])

    framing_line = lines_of("framing")
    camera_line = lines_of("camera")
    lighting_line = lines_of("lighting")
    grade_line = lines_of("grade")
    editing_line = lines_of("editing")

    key_info = music.get("key") or {}
    key_str = f"{key_info.get('tonic', '')} {key_info.get('mode', '')}".strip()
    bpm = music.get("tempo_bpm")
    voice_gender = voice.get("gender_hint") or ""
    voice_zh = {"female": "女声倾向", "male": "男声倾向"}.get(str(voice_gender), "未识别")

    style_anchor_zh = "；".join(
        [
            x
            for x in [
                f"画幅 {source.get('aspect') or '—'}（{source.get('size') or '—'}，{source.get('fps') or '—'}fps）",
                grade_line,
                lighting_line,
                framing_line,
                camera_line,
            ]
            if x
        ]
    )

    return {
        "targetEngine": target_engine,
        "format": f"{source.get('aspect') or '—'} · {source.get('size') or '—'} · {source.get('fps') or '—'}fps · 总长 {source.get('duration') or 0}s",
        "rhythm": editing_line or f"共 {dir_bd['summary']['shotCount']} 镜",
        "visualStyleZh": grade_line or "—（待视觉反推补充）",
        "lightingSpecZh": lighting_line or "—（待视觉反推补充）",
        "cameraSpecZh": " ".join([x for x in (framing_line, camera_line) if x]) or "—（待视觉反推补充）",
        "soundSpecZh": (
            f"视频声音形态：{((sound_src.get('format_context') or {}).get('video_type_zh')) or '—'}；"
            f"人声：{'有' if voice.get('present') else '无'}（{voice_zh}，占比 {round(float(voice.get('ratio') or 0)*100, 1)}%）；"
            f"BGM：{f'{bpm} BPM' if bpm else '—'}{f' · {key_str}' if key_str else ''}；"
            f"实测音效：{len(sfx_events)} 处"
        ),
        "consistencyRules": (
            "1. 全片锁定同一套人物参考图（正脸+半身）与统一光源/色温，避免跨镜换脸或光比跳变；\n"
            "2. 换主体/商品复刻时，先用图生图按首帧构图重画新首帧，再进图生视频；\n"
            "3. 后期字幕/花字/贴纸统一在剪辑软件合成，禁止让视频模型直接生成屏幕文字。"
        ),
        "globalPromptPrefixZh": style_anchor_zh,
        "globalPromptPrefixEn": "",
        "visualStyleSource": "measured" if not dir_bd["provenance"]["vlmActive"] else "vlm",
    }


def classify_character_tier(char: dict) -> dict:
    """判定人物是否主角及是否需要跨镜头一致性锁定。
    规则：
      - 主角（isProtagonist=True 或 role 含主角/主讲/核心/主播）→ 必须锁定一致性（needConsistency=True）
      - 非主角但跨镜出现 >= 2 次 → 常驻配角，建议锁定一致性（needConsistency=True）
      - 非主角且仅出现 0–1 次 → 单次客串/路人，无需做人物一致性锁定（needConsistency=False），直接单镜描述省成本
    """
    c = dict(char)
    role_text = f"{c.get('name') or ''} {c.get('role') or ''}"
    shots = c.get("shotIndices") or []
    appear_count = len(shots)
    explicit = c.get("isProtagonist")
    if explicit is None:
        is_protag = any(k in role_text for k in ("主角", "主讲", "男主", "女主", "主播", "核心角色", "主出镜"))
    else:
        is_protag = bool(explicit)

    c["isProtagonist"] = is_protag
    c["appearCount"] = appear_count
    if is_protag:
        c["tier"] = "protagonist"
        c["tierLabel"] = "主角 · 必做一致性锁定"
        c["needConsistency"] = True
    elif appear_count >= 2:
        c["tier"] = "recurring"
        c["tierLabel"] = f"常驻配角（出镜 {appear_count} 镜）· 建议锁定"
        c["needConsistency"] = True
    else:
        c["tier"] = "cameo"
        c["tierLabel"] = f"单次客串（出镜 {appear_count} 镜）· 无需一致性锁定"
        c["needConsistency"] = False
        c["consistencyPromptZh"] = ""
        c["consistencyPromptEn"] = ""
    return c


def _build_replication_blueprint(bd: dict, dir_bd: dict, characters: list[dict], scenes: list[dict], sfx_events: list[dict], target_engine: str) -> dict:
    """基于 breakdown.json 真实 production_plan / aspects / audio_plan 构造「1:1 对标视频制作思路」。"""
    units_raw = ((bd.get("production_plan") or {}).get("units")) or []
    units = []
    for u in units_raw:
        refs = [f"{r.get('tag', '')} {r.get('what', '')}".strip() for r in (u.get("refs") or []) if isinstance(r, dict)]
        units.append(
            {
                "id": str(u.get("id") or ""),
                "shots": list(u.get("shots") or []),
                "timeRange": f"{round(float(u.get('start') or 0), 1)}–{round(float(u.get('end') or 0), 1)}s",
                "duration": round(float(u.get("duration") or 0), 2),
                "mode": "多镜连出" if u.get("mode") == "multi_shot" else "单镜生成",
                "model": str(target_engine or u.get("model") or "seedance-2.0"),
                "continuity": str(u.get("continuity") or ""),
                "refs": refs,
            }
        )

    lock_chars = [c for c in characters if c.get("needConsistency")]
    skip_chars = [c for c in characters if not c.get("needConsistency")]
    audio = bd.get("audio") or {}
    bpm = ((audio.get("music") or {}).get("tempo_bpm"))
    editing_line = (((bd.get("aspects") or {}).get("editing") or {}).get("lines") or [""])[0]
    framing_line = (((bd.get("aspects") or {}).get("framing") or {}).get("lines") or [""])[0]

    prep_checklist = [
        f"人物参考图：仅需为 {len(lock_chars)} 个核心角色准备正脸+半身参考图"
        + (f"（已自动跳过 {len(skip_chars)} 个单次客串角色，无需建参考图）" if skip_chars else ""),
        f"场景首帧底图：按 {len(scenes)} 个场景/单元准备对应首帧构图（换品时先图生图改首帧）",
        f"音频物料：按原片 40 句左右节奏录制/合成干声配音 + {f'{bpm} BPM ' if bpm else ''}BGM + {len(sfx_events)} 处卡点音效",
        "后期包装：字幕、常驻标题与花字统一在剪辑软件（剪映/PR）合成，绝不让 AI 视频模型直接生成文字",
    ]

    steps = [
        {
            "step": 1,
            "title": "定资产（只锁主角与高频配角，单次客串不锁）",
            "detail": (
                f"只给需要一致性锁定的角色（当前 {len(lock_chars)} 个）固定 1 张正脸+半身参考图（@图片1）；"
                "只出现 1 次的配角/路人直接在单镜 Prompt 里一句话带过，省去参考图槽位和反复抽卡成本。"
            ),
        },
        {
            "step": 2,
            "title": "按单元出首帧图（锁构图与景别）",
            "detail": (
                f"原片实测拆为 {len(units) or dir_bd['summary']['shotCount']} 个制作单元。每个单元先用图生图/文生图参照原片首帧构图（{framing_line or '保持原片景别'}）出高清首帧图，确保画幅、机位与光影统一。"
            ),
        },
        {
            "step": 3,
            "title": f"逐单元生成视频（目标引擎：{target_engine}）",
            "detail": (
                f"单镜单元用「首帧+动态 Prompt」生成，多镜连出单元用「参考图锁定角色 + 参考原片片段控节奏」生成，按每镜实测时长裁切（trim），严守全局负面提示词防脸手崩坏与闪烁。"
            ),
        },
        {
            "step": 4,
            "title": "先配音卡节奏，再垫 BGM 与卡点音效",
            "detail": (
                f"优先按实测逐字稿时间轴录制或生成人声干声（保证前 3 秒钩子语速干脆），再铺 {f'{bpm} BPM ' if bpm else ''}配乐，并在实测的 {len(sfx_events)} 个切镜/字幕弹出节点卡上对应音效。"
            ),
        },
        {
            "step": 5,
            "title": "剪辑精剪与包装合成",
            "detail": (
                f"按原片剪辑密度（{editing_line or '紧凑切镜'}）对齐声画切点，最后叠加顶部常驻标题、底部高对比字幕与花字贴纸，复核无违禁词与穿帮后成片。"
            ),
        },
    ]

    return {
        "routeSummary": (
            f"原片共 {dir_bd['summary']['shotCount']} 镜（{dir_bd['source']['duration']}s），"
            f"实测可归并为 {len(units)} 个生成单元（单次调用约 {len(units)} 次 {target_engine}）；"
            f"人物一致性仅锁定 {len(lock_chars)} 个核心角色，{len(skip_chars)} 个单次客串免锁定。"
        ),
        "mustKeep": [
            "前 3 秒钩子句式与信息密度（决定划走率）",
            f"剪辑切镜节奏（{editing_line or '原片切镜频率'}）与景别比例（{framing_line or '特写/近景交替'}）",
            f"关键转折与字幕弹出处的 {len(sfx_events)} 处音效卡点",
        ],
        "canReplace": [
            "主角身份、穿搭与具体行业黑话/痛点台词",
            "具体展示商品、实物道具与场景背景（先改首帧再出视频）",
            "顶部常驻标题与花字关键词（结合我方产品卖点替换）",
        ],
        "pitfalls": "",
        "prepChecklist": prep_checklist,
        "steps": steps,
        "units": units,
    }


def _build_initial_characters(bd: dict, dir_bd: dict, job_id: str) -> list[dict]:
    """严格基于实测人脸占比与 VLM/cast（如有）构建人物资产，绝不瞎编外貌。"""
    raw_shots = bd.get("shots") or []
    face_shots: list[dict] = []
    for sh, dsh in zip(raw_shots, dir_bd.get("shots") or []):
        face_ratio = float(sh.get("faces") or 0.0)
        subj = (((sh.get("aspects") or {}).get("framing") or {}).get("result") or {}).get("subject")
        if face_ratio > 0 or subj == "face":
            face_shots.append(
                {
                    "index": dsh["index"],
                    "faceRatio": round(face_ratio, 3),
                    "firstFrameUrl": dsh["firstFrameUrl"],
                    "thumbUrl": dsh["thumbUrl"],
                }
            )
    if not face_shots:
        return []

    voice_gender = ((bd.get("audio") or {}).get("voice") or {}).get("gender_hint") or ""
    gender_note = {"female": "音频基频提示女声倾向（仅声音线索，出镜人数/性别请以画面为准）", "male": "音频基频提示男声倾向（仅声音线索，请以画面为准）"}.get(
        str(voice_gender), "未检测到性别倾向"
    )
    return [
        classify_character_tier(
            {
                "id": "char_01",
                "name": "主出镜人物（待视觉反推区分主角与配角）",
                "role": "主角（待确认人数）",
                "isProtagonist": True,
                "shotIndices": [x["index"] for x in face_shots],
                "appearance": "",
                "outfit": "",
                "expressionStyle": "",
                "voiceNote": gender_note,
                "consistencyPromptZh": "",
                "consistencyPromptEn": "",
                "refFrames": [x["firstFrameUrl"] or x["thumbUrl"] for x in face_shots[:4] if (x["firstFrameUrl"] or x["thumbUrl"])],
                "status": "needs_vision",
                "note": f"实测共 {len(face_shots)} 个镜头检测到人脸/人物主体；未启用视觉反推，外观与穿搭严格留空不编造。AI 反推时会自动区分主角（必做一致性）与仅出现 1 次的客串（免做一致性）。",
            }
        )
    ]


def _build_initial_scenes(bd: dict, dir_bd: dict) -> list[dict]:
    """按 production_plan.units（真实镜头聚类单元）整理场景资产骨架，绝不编造环境内容。"""
    units = ((bd.get("production_plan") or {}).get("units")) or []
    shots_by_idx = {s["index"]: s for s in (dir_bd.get("shots") or [])}
    scenes: list[dict] = []

    if units:
        for i, u in enumerate(units, start=1):
            idxs = [int(x) for x in (u.get("shots") or []) if int(x) in shots_by_idx]
            if not idxs:
                continue
            first_sh = shots_by_idx[idxs[0]]
            lighting = first_sh.get("lighting") or {}
            grade = first_sh.get("grade") or {}
            scenes.append(
                {
                    "id": f"scene_{i:02d}",
                    "unitId": str(u.get("id") or f"G{i}"),
                    "name": f"场景单元 {u.get('id') or f'G{i}'}（镜 #{idxs[0]}" + (f"–#{idxs[-1]}" if len(idxs) > 1 else "") + "）",
                    "shotIndices": idxs,
                    "timeRange": f"{round(float(u.get('start') or 0), 1)}–{round(float(u.get('end') or 0), 1)}s",
                    "environment": "",
                    "props": "",
                    "lightingMeasured": " · ".join(
                        [str(x) for x in (lighting.get("setup_name"), lighting.get("color_temp"), lighting.get("depth"), grade.get("look")) if x]
                    ) or "—",
                    "scenePromptZh": "",
                    "scenePromptEn": "",
                    "refFrames": [shots_by_idx[k]["firstFrameUrl"] or shots_by_idx[k]["thumbUrl"] for k in idxs[:3] if (shots_by_idx[k]["firstFrameUrl"] or shots_by_idx[k]["thumbUrl"])],
                    "status": "needs_vision",
                    "note": "以上为原片实测聚类单元与实测光影；具体空间与陈设未运行视觉反推前保持留空不编造。",
                }
            )
    return scenes


def _build_shot_prompts(bd: dict, dir_bd: dict, target_engine: str) -> list[dict]:
    """构建逐镜爆款复刻 AI 反推提示词骨架（实测参数 + 真实参考帧 + 待视觉补全提示）。"""
    units = ((bd.get("production_plan") or {}).get("units")) or []
    shot_to_unit: dict[int, dict] = {}
    for u in units:
        for idx in u.get("shots") or []:
            shot_to_unit[int(idx)] = u

    out: list[dict] = []
    for sh in dir_bd.get("shots") or []:
        u = shot_to_unit.get(sh["index"]) or {}
        refs = [f"{r.get('tag', '')} {r.get('what', '')}".strip() for r in (u.get("refs") or []) if isinstance(r, dict)]
        tech_bits = [x for x in (sh.get("cameraNote"), f"时长 {sh['duration']}s") if x]
        measured_prefix = "，".join(tech_bits)
        existing_prompt = str(sh.get("aiPrompt") or "").strip()

        out.append(
            {
                "index": sh["index"],
                "shotId": sh["id"],
                "unitId": str(u.get("id") or ""),
                "start": sh["start"],
                "end": sh["end"],
                "duration": sh["duration"],
                "thumbUrl": sh["thumbUrl"],
                "firstFrameUrl": sh["firstFrameUrl"],
                "lastFrameUrl": sh["lastFrameUrl"],
                "measuredTech": measured_prefix,
                "subtitle": sh["subtitle"],
                "overlay": sh["overlay"],
                "engine": target_engine or sh.get("replicationEngine") or "seedance-2.0",
                "refs": refs,
                "continuity": str(u.get("continuity") or ""),
                "imagePromptZh": existing_prompt,
                "imagePromptEn": "",
                "videoPromptZh": existing_prompt,
                "videoPromptEn": "",
                "shotNegativeZh": "画面闪烁，人脸五官漂移，手部畸形，出现多余乱码字幕",
                "shotNegativeEn": "flickering, face drift, deformed hands, garbled text overlay",
                "source": "vlm" if existing_prompt else "measured_skeleton",
            }
        )
    return out


def build_base_reverse_pack(job_id: str, target_engine: str = "seedance-2.0") -> dict | None:
    """从 breakdown.json 构造 100% 实测保真的爆款复刻 AI 反推包。"""
    bd = load_raw_breakdown(job_id)
    dir_bd = build_director_breakdown(job_id)
    if not bd or not dir_bd:
        return None

    cues = _collect_full_transcript(bd)
    subtitles_only = [c for c in cues if c["kind"] == "subtitle"]
    titles_only = [c for c in cues if c["kind"] != "subtitle"]
    sfx_events = _collect_sfx_events(bd)

    script_rows = []
    for sh in dir_bd.get("shots") or []:
        script_rows.append(
            {
                "index": sh["index"],
                "start": sh["start"],
                "end": sh["end"],
                "duration": sh["duration"],
                "narrativeRole": sh["narrativeRole"],
                "actionDesc": sh["visualDesc"],
                "voiceover": sh["subtitle"],
                "overlay": sh["overlay"],
                "cameraNote": sh["cameraNote"],
                "sfx": "；".join(sh["sfxDetected"]),
                "emotionBeat": "",
            }
        )

    neg_cats = [dict(c) for c in DEFAULT_NEGATIVE_CATEGORIES]
    first_title = titles_only[0]["text"] if titles_only else ""
    first_subs = " / ".join([c["text"] for c in subtitles_only[:3]])
    init_chars = _build_initial_characters(bd, dir_bd, job_id)
    init_scenes = _build_initial_scenes(bd, dir_bd)
    return {
        "jobId": job_id,
        "displayName": dir_bd.get("displayName") or dir_bd["source"]["filename"],
        "mode": "measured_skeleton" if not dir_bd["provenance"]["vlmActive"] else "vlm_backed",
        "analyzedWithVision": bool(dir_bd["provenance"]["vlmActive"]),
        "visionModel": "",
        "boundProductId": "",
        "boundProductName": "",
        "engineOptions": ENGINE_OPTIONS,
        "topicCategories": TOPIC_CATEGORIES,
        "viralAnalysis": {
            "topicCategory": "",
            "topicTags": [],
            "grade": "",
            "targetTrack": "",
            "hookMechanism": f"实测片头标题：「{first_title}」；前3句台词：{first_subs}" if (first_title or first_subs) else "",
            "emotionalTriggers": [],
            "retentionDrivers": (
                f"实测剪辑节奏：{((bd.get('aspects') or {}).get('editing') or {}).get('lines', [''])[0]}；"
                f"检出字幕 {len(subtitles_only)} 句、音效卡点 {len(sfx_events)} 处"
            ),
            "commentBait": "",
            "reusableFormula": "",
            "whyItWorks": "",
            "status": "measured_only",
        },
        "archivedAt": "",
        "replicationBlueprint": _build_replication_blueprint(bd, dir_bd, init_chars, init_scenes, sfx_events, target_engine),
        "globalSpec": _build_global_spec(bd, dir_bd, target_engine),
        "negativePrompts": {
            "categories": neg_cats,
            "combinedZh": _join_negative(neg_cats, "zh"),
            "combinedEn": _join_negative(neg_cats, "en"),
        },
        "characters": init_chars,
        "scenes": init_scenes,
        "scriptDetail": {
            "coreHook": "",
            "storyArc": "",
            "pacingSummary": dir_bd["summary"]["verdict"],
            "fullVoiceoverText": "\n".join([f"[{c['t0']}s–{c['t1']}s] {c['text']}" for c in subtitles_only]),
            "persistentTitles": [f"[{c['kindZh']}] {c['text']}（{c['t0']}–{c['t1']}s · {c['style']}）" for c in titles_only],
            "sfxList": sfx_events,
            "rows": script_rows,
        },
        "storyBookMeta": {
            "storySpine": "",
            "pacingFlow": dir_bd["summary"]["verdict"],
            "continuationGuide": "保持主角人设、场景光影与情绪节奏前后连贯，按起承转合自然推进，避免生硬切镜与逻辑跳脱。",
            "fullPromptZh": "",
            "fullPromptEn": "",
        },
        "shotPrompts": _build_shot_prompts(bd, dir_bd, target_engine),
        "updatedAt": now_iso(),
    }


def get_or_build_reverse_pack(job_id: str) -> dict | None:
    saved = store.get_item("reverse_packs", job_id)
    if saved:
        saved.setdefault("engineOptions", ENGINE_OPTIONS)
        saved.setdefault("topicCategories", TOPIC_CATEGORIES)
        saved.setdefault("viralAnalysis", {
            "topicCategory": "", "topicTags": [], "grade": "", "targetTrack": "",
            "hookMechanism": "", "emotionalTriggers": [], "retentionDrivers": "",
            "commentBait": "", "reusableFormula": "", "whyItWorks": "", "status": "measured_only",
        })
        saved.setdefault("archivedAt", "")
        saved["characters"] = [classify_character_tier(c) for c in (saved.get("characters") or [])]
        if not saved.get("replicationBlueprint"):
            fresh = build_base_reverse_pack(job_id, target_engine=(saved.get("globalSpec") or {}).get("targetEngine") or "seedance-2.0")
            if fresh:
                saved["replicationBlueprint"] = fresh.get("replicationBlueprint")
        return saved
    pack = build_base_reverse_pack(job_id)
    return pack


def _norm_title_fp(text: str) -> str:
    return "".join(ch for ch in str(text or "").lower() if ch.isalnum())


def _sync_reverse_pack_to_cloud_assets(job_id: str, pack: dict) -> int:
    """拆片反推产出 reusableFormula / 分镜结构并归档时，自动按 jobId / sourceKey / title 回写到 cloud_assets.json。"""
    va = pack.get("viralAnalysis") or {}
    formula = str(va.get("reusableFormula") or "").strip()
    shots_src = pack.get("shotPrompts") or (pack.get("scriptDetail") or {}).get("rows") or []
    compact_shots = []
    for s in shots_src[:30]:
        if isinstance(s, dict):
            role = str(s.get("narrativeRole") or s.get("role") or s.get("purpose") or "").strip()
            desc = str(s.get("actionDesc") or s.get("subtitle") or s.get("measuredTech") or "").strip()
            if role or desc:
                compact_shots.append({"index": s.get("index"), "role": role, "description": desc[:120]})
    if not formula and not compact_shots and not va.get("topicCategory"):
        return 0
    titles = {
        _norm_title_fp(t)
        for t in (pack.get("displayName"), va.get("title"))
        if _norm_title_fp(t)
    }
    pack_skey = str(pack.get("sourceKey") or "").strip()
    updated = 0
    for asset in store.list_items("cloud_assets"):
        a_job = str(asset.get("jobId") or asset.get("sourceJobId") or "").strip()
        a_skey = str(asset.get("sourceKey") or "").strip()
        a_fp = _norm_title_fp(asset.get("title") or "")
        matched = (
            (a_job and a_job == job_id)
            or (a_skey and a_skey == f"job:{job_id}")
            or (pack_skey and a_skey and a_skey == pack_skey)
            or (a_fp and len(a_fp) >= 4 and a_fp in titles)
        )
        if not matched:
            continue
        changed = False
        if not asset.get("jobId") and not str(job_id).startswith("radar_"):
            asset["jobId"] = job_id
            changed = True
        if formula and asset.get("reusableFormula") != formula:
            asset["reusableFormula"] = formula
            changed = True
        if compact_shots and not asset.get("shots"):
            asset["shots"] = compact_shots
            changed = True
        if va.get("topicCategory") or va.get("grade") or formula:
            a_va = dict(asset.get("viralAnalysis") or {})
            for k in ("topicCategory", "grade", "hookMechanism", "reusableFormula", "whyItWorks"):
                if va.get(k):
                    a_va[k] = va[k]
            asset["viralAnalysis"] = a_va
            if va.get("grade") and not asset.get("grade"):
                asset["grade"] = va["grade"]
            changed = True
        if changed:
            asset["updatedAt"] = now_iso()
            store.upsert_item("cloud_assets", asset, prefix="cv")
            updated += 1
    return updated


def save_reverse_pack(job_id: str, pack: dict) -> dict:
    payload = dict(pack)
    payload["id"] = job_id
    payload["jobId"] = job_id
    if isinstance(payload.get("characters"), list):
        payload["characters"] = [classify_character_tier(c) for c in payload["characters"]]
    saved = store.upsert_item("reverse_packs", payload, prefix="rp")
    try:
        _sync_reverse_pack_to_cloud_assets(job_id, saved)
    except Exception:
        pass
    return saved


def archive_reverse_pack_topic(job_id: str, patch: dict) -> dict | None:
    """将反推包的爆点分析与爆款选题分类正式归档（供分类筛选与 AI 创意工坊调用）。"""
    pack = get_or_build_reverse_pack(job_id)
    if not pack:
        return None
    va = dict(pack.get("viralAnalysis") or {})
    for k in ("topicCategory", "grade", "targetTrack", "hookMechanism", "retentionDrivers", "commentBait", "reusableFormula", "whyItWorks"):
        if k in patch:
            va[k] = str(patch[k] or "").strip()
    if "title" in patch:
        title = str(patch.get("title") or "").strip()[:160]
        if title:
            va["title"] = title
            va["titleLocked"] = True
    if "topicTags" in patch:
        raw_tags = patch["topicTags"]
        if isinstance(raw_tags, str):
            va["topicTags"] = [x.strip() for x in raw_tags.replace("，", ",").replace("、", ",").split(",") if x.strip()]
        elif isinstance(raw_tags, list):
            va["topicTags"] = [str(x).strip() for x in raw_tags if str(x).strip()]
    if "emotionalTriggers" in patch:
        raw_em = patch["emotionalTriggers"]
        if isinstance(raw_em, str):
            va["emotionalTriggers"] = [x.strip() for x in raw_em.splitlines() if x.strip()]
        elif isinstance(raw_em, list):
            va["emotionalTriggers"] = [str(x).strip() for x in raw_em if str(x).strip()]
    if not va.get("topicCategory"):
        va["topicCategory"] = "其他选题"
    pack["viralAnalysis"] = va
    pack["archivedAt"] = now_iso()
    if patch.get("displayName"):
        pack["displayName"] = str(patch["displayName"]).strip()
    return save_reverse_pack(job_id, pack)


def remove_archived_topic(job_id: str) -> bool:
    """从爆点收集库移除指定条目（不删除原始拆片视频文件）。"""
    saved = store.get_item("reverse_packs", job_id)
    if not saved:
        return False
    saved["archivedAt"] = ""
    va = dict(saved.get("viralAnalysis") or {})
    va["topicCategory"] = ""
    saved["viralAnalysis"] = va
    save_reverse_pack(job_id, saved)
    return True


def list_archived_topics(category: str = "") -> list[dict]:
    """按爆款选题分类列出已存档的反推爆款库。"""
    packs = store.list_items("reverse_packs")
    jobs = {str(x.get("id") or ""): x for x in list_all_jobs()}
    refs_by_job: dict[str, dict] = {}
    for asset in store.list_items("cloud_assets") + store.list_items("hot_radar"):
        source_key = str(asset.get("sourceKey") or "")
        ref_job = str(asset.get("jobId") or asset.get("sourceJobId") or "")
        if not ref_job and source_key.startswith("job:"):
            ref_job = source_key[4:]
        if ref_job and any(asset.get(k) is not None for k in ("qcPlay3s", "qcRoi", "qcCost", "duration")):
            previous = refs_by_job.get(ref_job) or {}
            score = sum(asset.get(k) is not None for k in ("qcPlay3s", "qcRoi", "qcCost", "duration"))
            previous_score = sum(previous.get(k) is not None for k in ("qcPlay3s", "qcRoi", "qcCost", "duration"))
            if score > previous_score:
                refs_by_job[ref_job] = asset
    usage_by_job: dict[str, int] = {}
    for creative in store.list_items("creative_projects"):
        source_job = str(creative.get("sourceJobId") or "")
        if source_job:
            usage_by_job[source_job] = usage_by_job.get(source_job, 0) + 1
    out = []
    for p in packs:
        va = p.get("viralAnalysis") or {}
        cat = str(va.get("topicCategory") or "").strip()
        if not p.get("archivedAt") and not cat:
            continue
        if category and category != "全部" and cat != category:
            continue
        shots = p.get("shotPrompts") or []
        job_id = str(p.get("jobId") or p.get("id") or "")
        job = jobs.get(job_id) or {}
        filename = str(job.get("filename") or "")
        script = p.get("scriptDetail") or {}
        metrics = refs_by_job.get(job_id) or {}
        out.append(
            {
                "jobId": job_id,
                "displayName": p.get("displayName") or p.get("jobId"),
                "title": va.get("title") or p.get("displayName") or p.get("jobId"),
                "titleLocked": bool(va.get("titleLocked")),
                "displayNameLocked": bool(p.get("displayNameLocked")),
                "topicCategory": cat or "其他选题",
                "topicTags": va.get("topicTags") or [],
                "grade": va.get("grade") or "—",
                "targetTrack": va.get("targetTrack") or "",
                "hookMechanism": va.get("hookMechanism") or "",
                "emotionalTriggers": va.get("emotionalTriggers") or [],
                "reusableFormula": va.get("reusableFormula") or "",
                "whyItWorks": va.get("whyItWorks") or "",
                "retentionDrivers": va.get("retentionDrivers") or "",
                "commentBait": va.get("commentBait") or "",
                "coreHook": script.get("coreHook") or "",
                "pacingSummary": script.get("pacingSummary") or "",
                "fullVoiceoverText": script.get("fullVoiceoverText") or "",
                "analyzedWithVision": bool(p.get("analyzedWithVision")),
                "source": p.get("source") or "reverse_prompt",
                "shotCount": len(shots),
                "duration": job.get("duration") if job.get("duration") is not None else (metrics.get("duration") if metrics.get("duration") is not None else p.get("duration")),
                "qcPlay3s": metrics.get("qcPlay3s") if metrics.get("qcPlay3s") is not None else p.get("qcPlay3s"),
                "qcRoi": metrics.get("qcRoi") if metrics.get("qcRoi") is not None else p.get("qcRoi"),
                "qcCost": metrics.get("qcCost") if metrics.get("qcCost") is not None else p.get("qcCost"),
                "usageCount": usage_by_job.get(job_id, 0),
                "thumbUrl": (shots[0].get("thumbUrl") if shots else "") or p.get("thumbUrl") or "",
                "videoUrl": (("/api/rea/asset/%s/%s" % (job_id, filename)) if filename.lower().endswith((".mp4", ".mov", ".mkv", ".webm")) else (p.get("videoUrl") or "")),
                "archivedAt": p.get("archivedAt") or p.get("updatedAt") or "",
            }
        )
    return out


def _encode_image_data_url(path: Path) -> str | None:
    if not path or not path.is_file():
        return None
    raw = path.read_bytes()
    # 单张超过 2.5MB 时跳过，避免请求体过大
    if len(raw) > 2_500_000:
        return None
    ext = path.suffix.lower()
    mime = "image/png" if ext == ".png" else "image/jpeg"
    return f"data:{mime};base64,{base64.b64encode(raw).decode('ascii')}"


def _select_vision_images(job_id: str, dir_bd: dict, max_shots: int = 10) -> list[tuple[str, str]]:
    """挑选真实图片送视觉模型：整片 storyboard.jpg + 均匀采样的真实镜头联系表（含首镜与尾镜）。"""
    out: list[tuple[str, str]] = []
    sb = resolve_safe_asset(job_id, "storyboard.jpg")
    if sb:
        url = _encode_image_data_url(sb)
        if url:
            out.append(("整片故事板 storyboard.jpg（全片全部镜头按顺序排列）", url))

    shots = dir_bd.get("shots") or []
    total = len(shots)
    if total <= max_shots:
        chosen = shots
    else:
        step = (total - 1) / float(max_shots - 1)
        idxs = sorted({round(i * step) for i in range(max_shots)})
        chosen = [shots[i] for i in idxs]

    for sh in chosen:
        rel = sh["thumbUrl"].split(f"/api/rea/asset/{job_id}/")[-1] if sh.get("thumbUrl") else ""
        if not rel:
            continue
        p = resolve_safe_asset(job_id, rel)
        if p:
            url = _encode_image_data_url(p)
            if url:
                out.append((f"第 #{sh['index']} 镜联系表（{sh['start']}–{sh['end']}s，左首帧/中中帧/右尾帧）", url))
    return out


def run_vision_reverse_prompt(
    job_id: str,
    target_engine: str = "seedance-2.0",
    product: dict | None = None,
    extra_note: str = "",
) -> tuple[bool, dict | str]:
    """读取真实 storyboard.jpg + 镜头联系表图，调用全局多模态 API 深度反推完整爆款复刻包。"""
    base_url, api_key, model, _ = resolve_ai_config(prefer_text_model=False)
    if not (base_url and api_key and model):
        return False, "尚未配置全局 API：请先在左侧「🔑 API 配置中心」填写支持看图的多模态模型（Base URL / API Key / Model）"

    base_pack = build_base_reverse_pack(job_id, target_engine=target_engine)
    dir_bd = build_director_breakdown(job_id)
    if not base_pack or not dir_bd:
        return False, "找不到该拆片任务的 breakdown.json"

    images = _select_vision_images(job_id, dir_bd, max_shots=10)
    if not images:
        return False, "未找到可用的故事板或镜头帧图，无法执行看图反推"

    compact_shots = [
        {
            "index": s["index"],
            "start": s["start"],
            "end": s["end"],
            "duration": s["duration"],
            "subtitle": s["subtitle"],
            "overlay": s["overlay"],
            "cameraNote": s["cameraNote"],
            "sfx": s["sfxDetected"],
        }
        for s in dir_bd["shots"]
    ]

    mode_desc = (
        f"按【我方产品 Brief】做同款爆款复刻替换（保留原片全部节奏、构图、人物关系与冲突结构，把产品/卖点替换成我方产品，严禁编造 Brief 外参数与违禁词）：{json.dumps(product, ensure_ascii=False)}"
        if product
        else "对原片做 1:1 真实爆款深度反推（严格依据实际看到的图片内容和实测字幕/光影，不要胡编图片里没出现的元素）。"
    )

    instruction_text = (
        "你是顶级短视频导演 + AI 视频提示词逆向工程师。我已附上本视频真实的整片故事板图和关键镜头联系表图，以及实测时间轴、OCR 字幕、景别与布光数据。\n"
        f"目标生成引擎：{target_engine}\n"
        f"本次任务模式：{mode_desc}\n"
        f"补充要求：{extra_note or '每镜提示词必须可直接复制到 AI 视频/生图模型使用，人物和场景命名全片一致。'}\n\n"
        f"【实测全局数据】\n{json.dumps(base_pack['globalSpec'], ensure_ascii=False)}\n\n"
        f"【实测全片字幕与镜头参数】\n{json.dumps(compact_shots, ensure_ascii=False)}\n\n"
        "请严格返回纯 JSON（不要 markdown 代码块），结构如下：\n"
        "{\n"
        '  "viralAnalysis": {"topicCategory":"从' + str(TOPIC_CATEGORIES) + '中选最贴切的一项", "topicTags":["标签1","标签2"], "grade":"S/A/B", "targetTrack":"适配行业或赛道", "hookMechanism":"前3秒具体怎么抓人(引用原片实测台词/画面)", "emotionalTriggers":["爽点/反差/痛点1(带时间点或台词依据)","点2"], "retentionDrivers":"中段靠什么拉高完播", "commentBait":"引发评论或转发的互动点", "reusableFormula":"抽象成可跨行业复用的爆款公式(如: 极端假设+职场对比+荒诞反转)", "whyItWorks":"一句话总结为什么能爆"},\n'
        '  "storyBookMeta": {"storySpine":"全片故事主线（开端→递进→反转高潮→收口，逻辑严密）", "pacingFlow":"全片节奏推进与情绪起伏设计", "continuationGuide":"告诉 AI 全片延续思路：人物状态、情绪递进、场景过渡与叙事因果如何按顺序自然往下执行（不拆死单帧，保证连贯不跑偏）", "fullPromptZh":"整篇联通的中文 AI 故事本提示词（相当于一整张按顺序执行的 AI 故事分镜图提示词）：用连贯段落按时间顺序串联起承转合、核心动作推进、情绪节奏与前后延续思路，无需逐镜拆死每一个具体画面，直接可复制给 AI 按顺序执行", "fullPromptEn":"One cohesive, sequential English AI StoryBook prompt (acting as a unified storyboard prompt executed in order) connecting the full narrative flow and continuation logic without rigid per-shot breakdowns"},\n'
        '  "globalSpec": {"visualStyleZh":"", "lightingSpecZh":"", "cameraSpecZh":"", "soundSpecZh":"", "globalPromptPrefixZh":"", "globalPromptPrefixEn":"", "consistencyRules":""},\n'
        '  "negativePrompts": {"combinedZh":"", "combinedEn":""},\n'
        '  "characters": [{"id":"char_01","name":"","role":"主角/常驻配角/单次客串","isProtagonist":true,"shotIndices":[1,2],"appearance":"","outfit":"","expressionStyle":"","voiceNote":"","consistencyPromptZh":"仅主角或出现>=2次的角色填写；仅出现1次的非主角留空","consistencyPromptEn":""}],\n'
        '  "scenes": [{"id":"scene_01","name":"","shotIndices":[1,2],"environment":"","props":"","lightingMeasured":"","scenePromptZh":"","scenePromptEn":""}],\n'
        '  "scriptDetail": {"coreHook":"","storyArc":"","rows":[{"index":1,"speaker":"@人物名 或 旁白/画外音（无台词留空）","narrativeRole":"","actionDesc":"","emotionBeat":""}]}\n'
        "}\n"
        "铁律：没看清的细节如实写「画面细节待人工确认」，不要编造；storyBookMeta.fullPromptZh 必须是整篇联通、节奏流畅、逻辑缜密、可直接交给 AI 延续创作的完整故事本提示词。"
    )

    content_parts: list[dict] = [{"type": "text", "text": instruction_text}]
    for caption, data_url in images:
        content_parts.append({"type": "text", "text": f"[参考图] {caption}"})
        content_parts.append({"type": "image_url", "image_url": {"url": data_url}})

    ok_llm, raw_content, meta = call_llm(
        "你是严谨的视觉逆向与分镜提示词专家。只返回合法 JSON，绝不编造图片中不存在的内容。",
        content_parts,
        prefer_text_model=False,
        timeout=150,
        temperature=0.4,
    )
    if not ok_llm:
        return False, f"视觉反推调用失败（协议 {meta.get('wireApi')}）：{raw_content}"
    try:
        cleaned = raw_content.strip()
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
        return False, f"模型返回非合法 JSON（协议 {meta.get('wireApi')}）：{exc}｜片段：{raw_content[:200]}"

    # 合并到实测基准包（绝不丢失真实时间轴、OCR 字幕与实拍参考帧）
    pack = dict(base_pack)
    pack["mode"] = "vision_reversed"
    pack["analyzedWithVision"] = True
    pack["visionModel"] = model
    pack["boundProductId"] = (product or {}).get("id") or ""
    pack["boundProductName"] = (product or {}).get("name") or ""

    va_in = parsed.get("viralAnalysis") or {}
    if isinstance(va_in, dict) and va_in:
        va = dict(pack.get("viralAnalysis") or {})
        for k in ("topicCategory", "grade", "targetTrack", "hookMechanism", "retentionDrivers", "commentBait", "reusableFormula", "whyItWorks"):
            if va_in.get(k):
                va[k] = str(va_in[k]).strip()
        if isinstance(va_in.get("topicTags"), list):
            va["topicTags"] = [str(x).strip() for x in va_in["topicTags"] if str(x).strip()]
        if isinstance(va_in.get("emotionalTriggers"), list):
            va["emotionalTriggers"] = [str(x).strip() for x in va_in["emotionalTriggers"] if str(x).strip()]
        va["status"] = f"vision:{model}"
        pack["viralAnalysis"] = va

    gs_in = parsed.get("globalSpec") or {}
    for k in ("visualStyleZh", "lightingSpecZh", "cameraSpecZh", "soundSpecZh", "globalPromptPrefixZh", "globalPromptPrefixEn", "consistencyRules"):
        if gs_in.get(k):
            pack["globalSpec"][k] = str(gs_in[k]).strip()
    pack["globalSpec"]["visualStyleSource"] = f"vision:{model}"

    np_in = parsed.get("negativePrompts") or {}
    if np_in.get("combinedZh"):
        pack["negativePrompts"]["combinedZh"] = str(np_in["combinedZh"]).strip()
    if np_in.get("combinedEn"):
        pack["negativePrompts"]["combinedEn"] = str(np_in["combinedEn"]).strip()

    shots_by_idx = {s["index"]: s for s in dir_bd["shots"]}
    if isinstance(parsed.get("characters"), list) and parsed["characters"]:
        chars = []
        for idx_c, c in enumerate(parsed["characters"], start=1):
            s_idxs = [int(x) for x in (c.get("shotIndices") or []) if int(x) in shots_by_idx]
            chars.append(
                classify_character_tier(
                    {
                        "id": str(c.get("id") or f"char_{idx_c:02d}"),
                        "name": str(c.get("name") or f"角色{idx_c}"),
                        "role": str(c.get("role") or ""),
                        "isProtagonist": c.get("isProtagonist"),
                        "shotIndices": s_idxs,
                        "appearance": str(c.get("appearance") or ""),
                        "outfit": str(c.get("outfit") or ""),
                        "expressionStyle": str(c.get("expressionStyle") or ""),
                        "voiceNote": str(c.get("voiceNote") or ""),
                        "consistencyPromptZh": str(c.get("consistencyPromptZh") or ""),
                        "consistencyPromptEn": str(c.get("consistencyPromptEn") or ""),
                        "refFrames": [shots_by_idx[k]["firstFrameUrl"] or shots_by_idx[k]["thumbUrl"] for k in s_idxs[:4]],
                        "status": "vision_reversed",
                        "note": f"由视觉模型 {model} 结合真实参考帧反推，请人工核对细节",
                    }
                )
            )
        pack["characters"] = chars

    rb_in = parsed.get("replicationBlueprint") or {}
    if isinstance(rb_in, dict) and rb_in:
        rb = dict(pack.get("replicationBlueprint") or {})
        if rb_in.get("routeSummary"):
            rb["routeSummary"] = str(rb_in["routeSummary"]).strip()
        if rb_in.get("pitfalls"):
            rb["pitfalls"] = str(rb_in["pitfalls"]).strip()
        if isinstance(rb_in.get("mustKeep"), list) and rb_in["mustKeep"]:
            rb["mustKeep"] = [str(x).strip() for x in rb_in["mustKeep"] if str(x).strip()]
        if isinstance(rb_in.get("canReplace"), list) and rb_in["canReplace"]:
            rb["canReplace"] = [str(x).strip() for x in rb_in["canReplace"] if str(x).strip()]
        pack["replicationBlueprint"] = rb

    if isinstance(parsed.get("scenes"), list) and parsed["scenes"]:
        scenes = []
        for idx_s, sc in enumerate(parsed["scenes"], start=1):
            s_idxs = [int(x) for x in (sc.get("shotIndices") or []) if int(x) in shots_by_idx]
            scenes.append(
                {
                    "id": str(sc.get("id") or f"scene_{idx_s:02d}"),
                    "unitId": "",
                    "name": str(sc.get("name") or f"场景{idx_s}"),
                    "shotIndices": s_idxs,
                    "timeRange": f"{shots_by_idx[s_idxs[0]]['start']}–{shots_by_idx[s_idxs[-1]]['end']}s" if s_idxs else "",
                    "environment": str(sc.get("environment") or ""),
                    "props": str(sc.get("props") or ""),
                    "lightingMeasured": str(sc.get("lightingMeasured") or ""),
                    "scenePromptZh": str(sc.get("scenePromptZh") or ""),
                    "scenePromptEn": str(sc.get("scenePromptEn") or ""),
                    "refFrames": [shots_by_idx[k]["firstFrameUrl"] or shots_by_idx[k]["thumbUrl"] for k in s_idxs[:3]],
                    "status": "vision_reversed",
                    "note": f"由视觉模型 {model} 结合真实参考帧反推",
                }
            )
        pack["scenes"] = scenes

    sd_in = parsed.get("scriptDetail") or {}
    if sd_in.get("coreHook"):
        pack["scriptDetail"]["coreHook"] = str(sd_in["coreHook"]).strip()
    if sd_in.get("storyArc"):
        pack["scriptDetail"]["storyArc"] = str(sd_in["storyArc"]).strip()
    rows_by_idx = {int(r["index"]): r for r in (sd_in.get("rows") or []) if "index" in r}
    for row in pack["scriptDetail"]["rows"]:
        hit = rows_by_idx.get(int(row["index"]))
        if hit:
            for k in ("speaker", "narrativeRole", "actionDesc", "emotionBeat"):
                if hit.get(k):
                    row[k] = str(hit[k]).strip()

    sbm_in = parsed.get("storyBookMeta") or {}
    if isinstance(sbm_in, dict) and sbm_in:
        pack["storyBookMeta"] = {
            "storySpine": str(sbm_in.get("storySpine") or "").strip(),
            "pacingFlow": str(sbm_in.get("pacingFlow") or "").strip(),
            "continuationGuide": str(sbm_in.get("continuationGuide") or sbm_in.get("continuityLogic") or "").strip(),
            "fullPromptZh": str(sbm_in.get("fullPromptZh") or "").strip(),
            "fullPromptEn": str(sbm_in.get("fullPromptEn") or "").strip(),
        }

    sp_by_idx = {int(x["index"]): x for x in (parsed.get("shotPrompts") or []) if "index" in x}
    for sp in pack["shotPrompts"]:
        hit = sp_by_idx.get(int(sp["index"]))
        if hit:
            for k in ("storyBeat", "transitionNote", "imagePromptZh", "imagePromptEn", "videoPromptZh", "videoPromptEn", "shotNegativeZh", "shotNegativeEn"):
                if hit.get(k):
                    sp[k] = str(hit[k]).strip()
            sp["source"] = f"vision:{model}"

    saved = save_reverse_pack(job_id, pack)
    return True, saved


def generate_storybook_from_job(job_id: str, extra_note: str = "") -> tuple[bool, dict | str]:
    """根据当前拆片数据自动生成「整篇联通、按顺序执行的 AI 故事本提示词」。"""
    settings = store.get_settings()
    base_url = str(settings.get("aiBaseUrl") or "").strip()
    api_key = str(settings.get("aiApiKey") or "").strip()
    model = str(settings.get("aiModel") or "").strip()
    if not (base_url and api_key and model):
        return False, "尚未配置全局 API：请先在左侧「API 配置」填写 Base URL / API Key / Model"

    pack = get_or_build_reverse_pack(job_id)
    dir_bd = build_director_breakdown(job_id)
    if not pack or not dir_bd:
        return False, "找不到该拆片任务的 breakdown.json"

    images = _select_vision_images(job_id, dir_bd, max_shots=6)
    compact_shots = [
        {
            "index": s["index"],
            "time": f"{s['start']}–{s['end']}s",
            "duration": s["duration"],
            "subtitle": s["subtitle"],
            "overlay": s["overlay"],
            "camera": s["cameraNote"],
        }
        for s in dir_bd["shots"]
    ]

    lock_chars = [
        {
            "tag": f"@{c.get('name') or c.get('id')}",
            "role": c.get("role") or "",
            "appearance": c.get("appearance") or "",
            "outfit": c.get("outfit") or "",
        }
        for c in (pack.get("characters") or [])
        if c.get("needConsistency", True)
    ]
    scene_refs = [
        {
            "tag": f"@{sc.get('name') or sc.get('id')}",
            "environment": sc.get("environment") or "",
            "lighting": sc.get("lightingMeasured") or "",
        }
        for sc in (pack.get("scenes") or [])[:8]
    ]

    instruction = (
        "你是顶级短视频编导 + AI 故事本分镜图提示词专家。\n"
        "请根据这条已拆解视频的真实时间轴、台词、画面故事板，以及已锁定的人物/场景资产，生成【一张按故事顺序排列的 AI 故事本图片提示词】。\n"
        "核心要求：\n"
        "1. 故事本本身是一张按顺序记录整个故事推进的多格连贯故事分镜图，按时间顺序串联开场→递进→高潮反转→收口，告诉 AI 故事延续的思路，无需拆成几十条孤立的单镜 Prompt；\n"
        "2. 必须在故事本提示词中显式使用 `@人物名` 和 `@场景名` 来引用下方已锁定的人物资产与场景资产，确保整张故事本图的人物脸部、穿搭、场景空间与光影完全一致（单次客串路人无需 @）；\n"
        "3. 确保故事节奏流畅、前后格因果与动作衔接严密，可直接复制给 AI 生图/视频模型按顺序执行。\n"
        f"4. 补充要求：{extra_note or '直接可复制发给 AI 模型生成连贯故事本分镜图并按顺序执行。'}\n\n"
        f"【需 @ 锁定的人物资产】{json.dumps(lock_chars, ensure_ascii=False)}\n"
        f"【需 @ 锁定的场景资产】{json.dumps(scene_refs, ensure_ascii=False)}\n"
        f"【视频概览】{json.dumps(dir_bd.get('summary') or {}, ensure_ascii=False)}\n"
        f"【实测全片台词与镜头顺序】{json.dumps(compact_shots, ensure_ascii=False)}\n\n"
        "请严格返回纯 JSON（不要 markdown 代码块）：\n"
        "{\n"
        '  "storySpine": "全片故事主线（开端→递进→反转高潮→收口）",\n'
        '  "pacingFlow": "全片节奏推进与情绪起伏",\n'
        '  "continuationGuide": "告诉 AI 故事本按顺序往下延续与画面衔接的核心思路",\n'
        '  "assetMentions": ["@人物资产1", "@场景资产1"],\n'
        '  "fullPromptZh": "一整张按顺序执行的 AI 故事本图片提示词（中文，文中显式使用 @人物名 和 @场景名 保证跨格一致性）",\n'
        '  "fullPromptEn": "One cohesive sequential AI StoryBook sheet prompt (EN, explicitly referencing @Character and @Scene assets for consistency)"\n'
        "}"
    )

    content_parts: list[dict] = [{"type": "text", "text": instruction}]
    for caption, data_url in images:
        content_parts.append({"type": "text", "text": f"[拆片参考图] {caption}"})
        content_parts.append({"type": "image_url", "image_url": {"url": data_url}})

    ok_llm, raw_content, meta = call_llm(
        "你是严谨的短视频故事本提示词专家。只返回合法 JSON，确保故事流畅、逻辑缜密。",
        content_parts,
        prefer_text_model=False,
        timeout=120,
        temperature=0.5,
    )
    if not ok_llm:
        return False, f"故事本生成失败（协议 {meta.get('wireApi')}）：{raw_content}"

    try:
        cleaned = raw_content.strip()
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
        return False, f"模型返回非合法 JSON：{exc}｜片段：{raw_content[:200]}"

    pack["storyBookMeta"] = {
        "storySpine": str(parsed.get("storySpine") or "").strip(),
        "pacingFlow": str(parsed.get("pacingFlow") or "").strip(),
        "continuationGuide": str(parsed.get("continuationGuide") or "").strip(),
        "assetMentions": [str(x).strip() for x in (parsed.get("assetMentions") or []) if str(x).strip()],
        "fullPromptZh": str(parsed.get("fullPromptZh") or "").strip(),
        "fullPromptEn": str(parsed.get("fullPromptEn") or "").strip(),
        "generatedAt": now_iso(),
        "model": model,
    }
    saved = save_reverse_pack(job_id, pack)
    return True, saved


def export_viral_analysis_report(pack: dict, metrics: dict | None = None) -> str:
    """Export the compact editorial analysis without AI prompts or storybook data."""
    va = pack.get("viralAnalysis") or {}
    sd = pack.get("scriptDetail") or {}
    rb = pack.get("replicationBlueprint") or {}
    metrics = metrics or {}

    def v(value: Any) -> str:
        text = "" if value is None else str(value).strip()
        return text if text else "—"

    def percent(value: Any) -> str:
        try:
            number = float(value)
        except (TypeError, ValueError):
            return "—"
        if 0 <= number <= 1:
            number *= 100
        return f"{number:.1f}%"

    def cell(value: Any) -> str:
        return v(value).replace("|", "／").replace("\n", " ")

    lines = [
        f"# 爆点分析报告 · {pack.get('displayName') or va.get('title') or pack.get('jobId')}",
        "",
        f"> 原片任务：{pack.get('jobId') or '—'} · 赛道：{v(va.get('targetTrack'))} · 分类：{v(va.get('topicCategory'))} · 评级：{v(va.get('grade'))}",
        f"> 时长：{v(metrics.get('duration'))}{' 秒' if metrics.get('duration') is not None else ''} · 镜数：{metrics.get('shotCount', len(pack.get('shotPrompts') or []))} · 视觉反推：{'已完成' if pack.get('analyzedWithVision') else '未完成（仅实测拆解字段）'}",
        f"> 3 秒播放率：{percent(metrics.get('qcPlay3s'))} · ROI：{v(metrics.get('qcRoi'))} · 消耗：{v(metrics.get('qcCost'))}",
        "",
        "## 爆点归因",
        f"- **一句话结论**：{v(va.get('whyItWorks'))}",
        f"- **前 3 秒钩子**：{v(va.get('hookMechanism') or sd.get('coreHook'))}",
        f"- **情绪触发**：{'；'.join(str(x) for x in (va.get('emotionalTriggers') or []) if str(x).strip()) or '—'}",
        f"- **留存驱动**：{v(va.get('retentionDrivers'))}",
        f"- **评论诱因**：{v(va.get('commentBait'))}",
        f"- **节奏概括**：{v(sd.get('pacingSummary'))}",
        "",
        "## 节拍结构",
        "| 时间 | 叙事作用 | 画面动作 | 口播 / 字幕 |",
        "|---|---|---|---|",
    ]
    for row in sd.get("rows") or []:
        if not isinstance(row, dict):
            continue
        lines.append(
            f"| {cell(row.get('start'))}–{cell(row.get('end'))}s | {cell(row.get('narrativeRole'))} | "
            f"{cell(row.get('actionDesc'))} | {cell(row.get('voiceover') or row.get('overlay'))} |"
        )
    lines += ["", "## 完整口播稿", "", chr(96) * 3 + "text", v(sd.get("fullVoiceoverText")), chr(96) * 3, "", "## 可复用方法", ""]
    lines += [
        f"- **母公式**：{v(va.get('reusableFormula'))}",
        f"- **必须保留**：{'；'.join(str(x) for x in (rb.get('mustKeep') or []) if str(x).strip()) or '—'}",
        f"- **可替换项**：{'；'.join(str(x) for x in (rb.get('canReplace') or []) if str(x).strip()) or '—'}",
        f"- **避坑**：{v(rb.get('pitfalls'))}",
        "",
    ]
    return "\n".join(lines)


def export_reverse_pack_md(pack: dict) -> str:
    """将完整爆款复刻 AI 反推包导出为结构化 Markdown 手册。"""
    gs = pack.get("globalSpec") or {}
    np_obj = pack.get("negativePrompts") or {}
    sd = pack.get("scriptDetail") or {}
    chars = pack.get("characters") or []
    scenes = pack.get("scenes") or []
    shots = pack.get("shotPrompts") or []

    def v(x: Any) -> str:
        s = str(x or "").strip()
        return s if s else "—（待补）"

    va = pack.get("viralAnalysis") or {}
    rb = pack.get("replicationBlueprint") or {}
    lines = [
        f"# 爆款复刻 AI 反推提示词手册 · {pack.get('displayName') or pack.get('jobId')}",
        "",
        f"> - 原片任务：`{pack.get('jobId')}` ｜ 模式：`{pack.get('mode')}` ｜ 目标引擎：`{gs.get('targetEngine')}`",
        f"> - 视觉反推状态：{'已看图反推（' + str(pack.get('visionModel') or 'VLM') + '）' if pack.get('analyzedWithVision') else '仅实测基准骨架（未运行视觉模型，未编造画面外貌/剧情）'}",
        f"> - 爆款选题分类：{v(va.get('topicCategory'))} ｜ 评级：{v(va.get('grade'))} ｜ 标签：{' / '.join(va.get('topicTags') or []) or '—'}",
        f"> - 绑定产品：{pack.get('boundProductName') or '原片 1:1 复刻'}",
        "",
        "## 零、爆点分析与可复制公式（Viral Analysis）",
        "",
        f"- **一句话爆点总结**：{v(va.get('whyItWorks'))}",
        f"- **前 3 秒钩子机制**：{v(va.get('hookMechanism'))}",
        f"- **情绪爽点 / 冲突点**：{'；'.join(va.get('emotionalTriggers') or []) or '—（待补）'}",
        f"- **留存与完播驱动**：{v(va.get('retentionDrivers'))}",
        f"- **评论 / 转发互动诱因**：{v(va.get('commentBait'))}",
        f"- **可复制同类型母公式**：{v(va.get('reusableFormula'))}",
        "",
        "## 零点五、1:1 对标视频制作思路（Replication Blueprint）",
        "",
        f"- **总制作路线**：{v(rb.get('routeSummary'))}",
        f"- **1:1 复刻必保留基因**：{'；'.join(rb.get('mustKeep') or []) or '—'}",
        f"- **换品/本地化可替换项**：{'；'.join(rb.get('canReplace') or []) or '—'}",
        f"- **高频翻车避坑点**：{v(rb.get('pitfalls'))}",
        "",
        "### 开工前资产准备清单",
        *(f"- [ ] {x}" for x in (rb.get("prepChecklist") or [])),
        "",
        "### 1:1 分步制作流程（SOP）",
        *(f"{st['step']}. **{st['title']}**：{st['detail']}" for st in (rb.get("steps") or [])),
        "",
        "## 一、全局设定（Global Style & Spec）",
        "",
        f"- **画幅与规格（实测）**：{v(gs.get('format'))}",
        f"- **剪辑节奏（实测）**：{v(gs.get('rhythm'))}",
        f"- **视觉与调色风格**：{v(gs.get('visualStyleZh'))}",
        f"- **光影方案**：{v(gs.get('lightingSpecZh'))}",
        f"- **镜头与机位规范**：{v(gs.get('cameraSpecZh'))}",
        f"- **声音与节拍设定**：{v(gs.get('soundSpecZh'))}",
        "",
        "### 全局正向风格锚定前缀（中 / 英）",
        "```text",
        f"[ZH] {v(gs.get('globalPromptPrefixZh'))}",
        f"[EN] {v(gs.get('globalPromptPrefixEn'))}",
        "```",
        "",
        "### 一致性锁定规则",
        v(gs.get("consistencyRules")),
        "",
        "## 二、全局负面提示词（Global Negative Prompts）",
        "",
        "### 中文负面提示词",
        "```text",
        v(np_obj.get("combinedZh")),
        "```",
        "",
        "### English Negative Prompt",
        "```text",
        v(np_obj.get("combinedEn")),
        "```",
        "",
        "## 三、人物资产拆解（Character Assets）",
        "",
    ]
    if chars:
        lock_chars = [c for c in chars if c.get("needConsistency", True)]
        cameo_chars = [c for c in chars if not c.get("needConsistency", True)]
        for c in lock_chars:
            lines += [
                f"### {v(c.get('name'))}（{v(c.get('tierLabel') or c.get('role'))}）",
                f"- **出镜镜头**：{', '.join('#' + str(i) for i in (c.get('shotIndices') or [])) or '—'}",
                f"- **外貌特征**：{v(c.get('appearance'))}",
                f"- **穿搭造型**：{v(c.get('outfit'))}",
                f"- **神态与表演**：{v(c.get('expressionStyle'))}",
                f"- **人声线索**：{v(c.get('voiceNote'))}",
                f"- **角色锁定 Prompt（ZH）**：{v(c.get('consistencyPromptZh'))}",
                f"- **Character Lock Prompt（EN）**：{v(c.get('consistencyPromptEn'))}",
                "",
            ]
        if cameo_chars:
            lines += [
                "### 单次客串 / 路人角色（无需制定人物一致性，单镜直接描述即可）",
                "",
                "| 角色 | 出镜镜号 | 外貌与穿搭（单镜简述） |",
                "|---|---|---|",
            ]
            for c in cameo_chars:
                s_idx = ", ".join("#" + str(i) for i in (c.get("shotIndices") or [])) or "—"
                desc = "；".join([x for x in (c.get("appearance"), c.get("outfit")) if x]) or "单镜按剧情简述"
                lines.append(f"| {v(c.get('name'))} | {s_idx} | {desc} |")
            lines.append("")
    else:
        lines += ["—（原片未检出明确人物出镜）", ""]

    lines += ["## 四、场景资产拆解（Scene Assets）", ""]
    if scenes:
        for sc in scenes:
            lines += [
                f"### {v(sc.get('name'))}（{v(sc.get('timeRange'))}）",
                f"- **出现镜头**：{', '.join('#' + str(i) for i in (sc.get('shotIndices') or [])) or '—'}",
                f"- **实测光影色温**：{v(sc.get('lightingMeasured'))}",
                f"- **空间环境**：{v(sc.get('environment'))}",
                f"- **核心道具陈设**：{v(sc.get('props'))}",
                f"- **场景锁定 Prompt（ZH）**：{v(sc.get('scenePromptZh'))}",
                f"- **Scene Lock Prompt（EN）**：{v(sc.get('scenePromptEn'))}",
                "",
            ]
    else:
        lines += ["—（无场景单元）", ""]

    lines += [
        "## 五、脚本细节拆解（Script & Narrative Breakdown）",
        "",
        f"- **核心钩子（Hook）**：{v(sd.get('coreHook'))}",
        f"- **叙事弧线**：{v(sd.get('storyArc'))}",
        "",
        "### 完整实测口播逐字稿",
        "```text",
        v(sd.get("fullVoiceoverText")),
        "```",
        "",
        "### 逐镜脚本细表",
        "",
        "| 镜号 | 时间轴 | 叙事作用 | 画面动作 | 口播台词(实测OCR) | 屏幕花字 | 景别/机位/光影 | 音效卡点 |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for r in sd.get("rows") or []:
        c = lambda x: str(x or "").strip().replace("|", "／").replace("\n", " ") or "—"
        lines.append(
            f"| #{r['index']} | {r['start']}–{r['end']}s ({r['duration']}s) | {c(r.get('narrativeRole'))} | "
            f"{c(r.get('actionDesc'))} | {c(r.get('voiceover'))} | {c(r.get('overlay'))} | "
            f"{c(r.get('cameraNote'))} | {c(r.get('sfx'))} |"
        )

    lines += ["", "## 六、逐镜 AI 反推提示词（Per-Shot Prompts）", ""]
    for sp in shots:
        lines += [
            f"### 镜 #{sp['index']}（{sp['start']}–{sp['end']}s · {sp['duration']}s · 单元 {sp.get('unitId') or '—'}）",
            f"- **实测技术参数**：{v(sp.get('measuredTech'))}",
            f"- **实测字幕 / 花字**：{v(sp.get('subtitle'))} ｜ {v(sp.get('overlay'))}",
            f"- **参考输入约束**：{'；'.join(sp.get('refs') or []) or '—'}",
            f"- **首帧生图 Prompt（ZH）**：{v(sp.get('imagePromptZh'))}",
            f"- **First-Frame Prompt（EN）**：{v(sp.get('imagePromptEn'))}",
            f"- **视频动态 Prompt（ZH）**：{v(sp.get('videoPromptZh'))}",
            f"- **Video Motion Prompt（EN）**：{v(sp.get('videoPromptEn'))}",
            f"- **单镜负面词（ZH / EN）**：{v(sp.get('shotNegativeZh'))} / {v(sp.get('shotNegativeEn'))}",
            "",
        ]

    return "\n".join(lines)
