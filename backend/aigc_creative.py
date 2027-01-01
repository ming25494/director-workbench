"""《脑洞片场》独立 AIGC 创意模块：选题/提示词优化/状态机/资产库/HTTP 分发。

全部持久化隔离在 data/aigc/（ideas.json、projects.json、assets.json、voices/、projects/<id>/），
复用 backend/store.py 的 JsonStore/now_iso/make_id，不触碰工作台原有业务集合。
"""
from __future__ import annotations

import base64
import json
import os
import re
import shutil
import threading
import traceback
from http import HTTPStatus
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from .ai_client import call_llm, resolve_ai_config
from .store import JsonStore, make_id, now_iso
from . import aigc_render as R
from . import aigc_pipeline as P
from . import aigc_audio as AUD
from .aigc_templates import (
    AIGC_DIR, DEFAULT_GLOBAL, PACKAGE_FIELDS, TEMPLATES,
    aspect_size, default_timeline, render_storyboard_frames, storyboard_wall_html,
)


class LlmUnavailableError(RuntimeError):
    """对话 API 不可用时显式上抛，绝不用本地模板伪造成 AI 润色。"""

    def __init__(self, message: str, meta: dict | None = None):
        super().__init__(message)
        self.meta = meta or {}


class ConflictError(RuntimeError):
    """门禁或渲染中拦截。"""

    def __init__(self, message: str, code: str = "CONFLICT"):
        super().__init__(message)
        self.code = code


class AigcStore(JsonStore):
    """继承 JsonStore 的 now_iso/make_id 语义，把所有集合原子落盘定向到 data/aigc/。"""

    def _path(self, name: str) -> Path:
        return AIGC_DIR / f"{name}.json"

    def _read(self, name: str, default):
        p = self._path(name)
        if not p.is_file():
            return default
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            return default

    def _write(self, name: str, data) -> None:
        p = self._path(name)
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(f".json.tmp.{os.getpid()}.{threading.get_ident()}")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, p)

    def _lock(self, name: str):
        from contextlib import contextmanager
        import fcntl
        from . import store as base_store

        @contextmanager
        def _guarded():
            with base_store._LOCK:
                key = "aigc:" + name.replace("/", "_")
                lock = base_store._LOCK_FILES.get(key)
                if lock is None:
                    AIGC_DIR.mkdir(parents=True, exist_ok=True)
                    lock = open(AIGC_DIR / f".{key[5:]}.lock", "a+")
                    base_store._LOCK_FILES[key] = lock
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(lock.fileno(), fcntl.LOCK_UN)
        return _guarded()

    def list_items(self, collection: str) -> list[dict]:
        with self._lock(collection):
            items = self._read(collection, [])
        if not isinstance(items, list):
            return []
        return sorted(items, key=lambda x: str(x.get("updatedAt") or ""), reverse=True)

    def get_item(self, collection: str, item_id: str) -> dict | None:
        with self._lock(collection):
            items = self._read(collection, [])
        if not isinstance(items, list):
            return None
        return next((it for it in items if it.get("id") == item_id), None)

    def upsert_item(self, collection: str, item: dict, prefix: str) -> dict:
        with self._lock(collection):
            items = self._read(collection, [])
            if not isinstance(items, list):
                items = []
            rec = dict(item)
            if not rec.get("id"):
                rec["id"] = make_id(prefix)
                rec["createdAt"] = now_iso()
            rec["updatedAt"] = now_iso()
            replaced = False
            for idx, existing in enumerate(items):
                if existing.get("id") == rec["id"]:
                    rec.setdefault("createdAt", existing.get("createdAt") or now_iso())
                    items[idx] = rec
                    replaced = True
                    break
            if not replaced:
                items.insert(0, rec)
            self._write(collection, items)
            return rec

    def delete_item(self, collection: str, item_id: str) -> bool:
        with self._lock(collection):
            items = self._read(collection, [])
            if not isinstance(items, list):
                return False
            new_items = [x for x in items if x.get("id") != item_id]
            if len(new_items) == len(items):
                return False
            self._write(collection, new_items)
            return True


aigc = AigcStore()
VOICES_DIR = AIGC_DIR / "voices"
PROJECTS_DIR = AIGC_DIR / "projects"
for _d in (AIGC_DIR, VOICES_DIR, PROJECTS_DIR):
    _d.mkdir(parents=True, exist_ok=True)

_LOCK = threading.RLock()
_THREADS: dict[str, threading.Thread] = {}

def _project_dir(pid: str) -> Path:
    p = PROJECTS_DIR / pid
    p.mkdir(parents=True, exist_ok=True)
    return p


def _project_file(pid: str) -> Path:
    return _project_dir(pid) / "project.json"


def _flush_project(proj: dict) -> dict:
    rec = aigc.upsert_item("projects", proj, prefix="proj")
    _project_file(rec["id"]).write_text(json.dumps(rec, ensure_ascii=False, indent=2), encoding="utf-8")
    return rec


def get_project(pid: str) -> dict:
    rec = aigc.get_item("projects", pid)
    if not rec:
        raise LookupError(f"项目不存在: {pid}")
    return rec


def _save_asset(item: dict) -> dict:
    return aigc.upsert_item("assets", item, prefix="ast")


def _job(job_id: str) -> dict:
    return aigc.get_item("assets", job_id) or {}


def _job_update(job_id: str, **patch) -> dict:
    rec = _job(job_id)
    if not rec:
        return {}
    rec.update(patch)
    rec["updatedAt"] = now_iso()
    return _save_asset(rec)


def _start_job(handler, kind: str, project_id: str, fn) -> dict:
    # 同一项目禁止并发出片/配音/分镜任务，避免多个 ffmpeg 写同一 MP4 导致 moov 损坏
    if kind in ("auto_produce", "render", "narration", "storyboard"):
        busy = [a.get("id") for a in aigc.list_items("assets")
                if a.get("kind") == "job" and a.get("projectId") == project_id
                and a.get("status") == "running" and a.get("jobType") in ("auto_produce", "render", "narration", "storyboard")]
        if busy:
            raise ConflictError(f"项目已有任务正在执行（{', '.join(busy[:2])}），请等待完成后再试", "PROJECT_BUSY")
    jid = make_id("aigc_job")
    rec = {"id": jid, "kind": "job", "jobType": kind, "projectId": project_id,
           "status": "running", "progress": 0, "message": "已启动", "result": {}, "error": ""}
    _save_asset(rec)

    def run():
        try:
            res = fn(jid)
            _job_update(jid, status="done", progress=100, message="完成", result=res or {})
        except Exception as exc:
            _job_update(jid, status="failed", message="失败", error=str(exc),
                        traceback=traceback.format_exc()[-1200:])
        finally:
            with _LOCK:
                _THREADS.pop(jid, None)

    t = threading.Thread(target=run, name=f"aigc-{kind}-{jid}", daemon=True)
    with _LOCK:
        _THREADS[jid] = t
    t.start()
    handler.send_json({"ok": True, "jobId": jid, "status": "running", "kind": kind})
    return rec


def _extract_json(text: str) -> dict:
    t = str(text or "").strip()
    m = re.search(r"```(?:json)?\s*([\s\S]*?)```", t)
    if m:
        t = m.group(1).strip()
    start = t.find("{")
    end = t.rfind("}")
    if start >= 0 and end > start:
        try:
            obj = json.loads(t[start:end + 1])
            if isinstance(obj, dict):
                return obj
        except Exception:
            pass
    return {}


def _local_package(idea: str) -> dict:
    idea = str(idea or "").strip() or "一个脑洞创意"
    return {
        "concept": f"{idea}｜用强反差开场与三次反转，把一句想法浓缩成 12 秒可传播短片。",
        "visualStyle": "黑金高对比扁平 2D 插画 · 电影级构图 · 强光影切面",
        "characters": "主角：单人剪影，动作克制、眼神有戏，随节奏推进产生姿态变化",
        "scenes": "极简舞台 + 符号化道具（光束 / 账本 / 计时器），留白突出主体",
        "camera": "前 2 秒快切钩子，中段缓推与反打交替，结尾定格落版",
        "captions": "底部居中粗体字幕，关键词鎏金高亮，每镜 6-12 字",
        "sound": "原片完整 no_vocals.wav 配乐 + 神经旁白 -9dB/0.18s ducking，强拍卡点切镜",
        "negative": "低清晰度、杂乱背景、多余文字、水印、面部畸变、色调发灰",
    }


AUTO_DIRECT_SYSTEM = """你是短视频导演兼编导，擅长把一句主题按指定优化方向润色成「可直接核对并开拍」的电影级 2.5D 逐镜分镜脚本。
严格只输出一个合法 JSON 对象，不要 markdown、不要任何解释文字。JSON 结构固定为：
{
  "intentSummary": "一句话复述用户真正想表达的核心观点与情绪（不超过40字）",
  "intentCheck": [{"point": "用户原意中的关键约束/情绪", "covered": true}],
  "package": {"concept": "...", "visualStyle": "...", "characters": "...", "scenes": "...", "camera": "...", "captions": "...", "sound": "...", "negative": "..."},
  "autoSettings": {"aspect": "9:16或16:9", "stylePack": "black_gold_fable/editorial_collage/cyber_hud/minimal_fresh/comic_panel/guochao_ink（必须按主题差异化选择）", "template": "black_gold_fable/flat_2d/data_viz/minimal_grid/cyber_neon/editorial_collage/retro_film/ink_wash", "voice": "zh-CN-YunyangNeural/zh-CN-XiaoxiaoNeural/zh-CN-YunxiNeural", "style": "视觉风格标签", "palette": "主色调方案", "subtitleStyle": "字幕排版样式"},
  "shots": [
    {"visual": "画面里具体发生什么（人物/动作/场景/道具，禁止写设计说明）", "prompt": "可直接用于AI生图的中文画面提示词", "narration": "这一镜的真人口播台词，必须口语化、贴合主题，可用 *鎏金词* 或 !爆点红词! 标注高亮", "caption": "屏幕花字，不超过14字", "shotType": "景别（特写/中景/全景）", "scene": "2.5D动画场景名（必填其一）", "variant": "场景变体（可选）", "motion": "whip_zoom/split_slam/push/pull/pan/whip/pulse/impact/drift", "fx": "speed_lines/glitch_rgb/highlighter/spotlight/halftone_pop/ink_wash/scanline/soft_glow/none", "transition": "wipe_glow/diagonal_slash/paper_tear/flash_cut/iris_open/wipeleft", "sceneProps": {}, "layout": "wide/split/chart/lower_third/quote/end_card", "art": "halo/blocks/chart/grid/seal/neon/wave", "weight": 1.0}
  ]
}
可选的 13 套 2.5D 电影场景（相邻镜尽量交替切换景别与场景，制造强烈节奏感）：
- tarot_fan（悬念牌阵3D翻牌，variant: fan/flip/focus）
- council_table（群像长桌全景，variant: normal/tense/silence/empty_chair）
- crowd_pressure（群情压迫/震惊/狂欢正打，variant: accuse/shock/cheer）
- hero_closeup（主角孤立反打+镜片反光+道具，variant: calm/accused/resolve/cold_night）
- metric_chart（动态折线大屏+数字跳动计数器，variant: surge/drop）
- redlines_converge（5~7条红线卡拍汇聚射向中心）
- stamp_notice（红头通知纸+重锤红章过冲砸落+震屏，variant: single/double/relabel）
- ledger_breakdown（真实明细拆解表+底框红光脉冲，variant: open/highlight/verdict）
- flow_compare（三段真相链路 起点→转折→结果）
- vote_checks（多格表决卡强拍连打红勾）
- phone_alert（手机群聊弹窗+红色系统告警）
- snow_walk（雪夜独行远景+远仓霓虹气泡+提灯脚印）
- finale_card（黑底鎏金落版+展开金线+红印收束，variant: quote1/outro）
硬性要求：
1. shots 数量 5~14 镜，紧凑有起伏：开场悬念(tarot_fan/crowd_pressure) → 情境全景(council_table) → 冲突/反打(redlines_converge/hero_closeup/stamp_notice) → 证据拆解(metric_chart/ledger_breakdown/flow_compare) → 高潮(vote_checks/phone_alert/snow_walk) → 落版(finale_card:outro)；
2. 每镜 narration 必须是真正可念出来的口播台词，一镜一句，连起来是完整故事；绝不把「底部居中粗体字幕」「黑金高对比扁平2D插画」这类设计说明写进台词或花字；
3. 严格贴合用户给定主题与优化方向，不得套用与主题无关的固定故事或固定人物；
4. autoSettings 按题材和目标时长自动决策：观点冲突/带货/脑洞快节奏选 9:16 与 zh-CN-YunxiNeural，沉稳寓言/商业复盘选 16:9 与 zh-CN-YunyangNeural，温情种草选 zh-CN-XiaoxiaoNeural；
5. 所有字符串使用中文，JSON 必须可被 json.loads 直接解析。"""


def _get_in(d: dict, *keys, default=""):
    for k in keys:
        if isinstance(d, dict) and d.get(k) not in (None, ""):
            return d[k]
    return default


def _resolve_auto_settings(raw: dict, duration: float, direction: str, idea: str = "") -> dict:
    from .aigc_cinema import STYLE_PACKS, select_style_pack
    s = dict(DEFAULT_GLOBAL)
    aspect = "9:16" if str(_get_in(raw, "aspect", default="9:16")) == "9:16" else "16:9"
    w, h = aspect_size({"aspect": aspect})
    sp_key = select_style_pack(idea, direction, str(_get_in(raw, "stylePack", default="")))
    sp = STYLE_PACKS[sp_key]
    tpl = str(_get_in(raw, "template", default=""))
    if tpl not in TEMPLATES:
        tpl = sp["themeKey"] if sp["themeKey"] in TEMPLATES else "black_gold_fable"
    voice = str(_get_in(raw, "voice", default=""))
    if voice not in ("zh-CN-YunyangNeural", "zh-CN-XiaoxiaoNeural", "zh-CN-YunxiNeural"):
        voice = "zh-CN-YunyangNeural" if aspect == "16:9" else "zh-CN-YunxiNeural"
    bgm_prof_key = AUD.select_bgm_profile(idea, direction, sp_key)
    bgm_prof = AUD.BGM_PROFILES[bgm_prof_key]
    bgm = str(AUD.ensure_profile_bgm(bgm_prof_key, min_duration=max(30.0, float(duration) + 5.0)))
    s.update({
        "aspect": aspect, "width": w, "height": h, "duration": float(duration), "fps": 60,
        "stylePack": sp_key, "stylePackName": sp["name"],
        "bgmProfile": bgm_prof_key, "bgmProfileName": bgm_prof["name"],
        "template": tpl, "voice": voice, "bgm": bgm,
        "style": str(_get_in(raw, "style", default=sp["name"]))[:80],
        "palette": str(_get_in(raw, "palette", default=f"{TEMPLATES[tpl]['accent']} + {TEMPLATES[tpl]['secondary']}"))[:80],
        "subtitleStyle": str(_get_in(raw, "subtitleStyle", default="底部居中 · 粗体描边 · 关键词高亮"))[:80],
        "duckingDb": -9.0, "duckingFade": 0.18,
    })
    return s


def _normalize_shots(raw_shots: list, duration: float) -> list[dict]:
    """把 AI 逐镜剧本归一化为项目时间轴，时长按 weight 精确缩放到目标秒数。"""
    from .aigc_templates import SHOT_RECIPES
    # 归一化后补齐 2.5D 场景字段，供审片表展示与用户手动切换
    from .aigc_cinema import infer_scene_and_variant, infer_shot_fx
    prev_sc = ""
    prev_fx = ""
    clean = []
    for i, item in enumerate(raw_shots[:14]):
        if not isinstance(item, dict):
            continue
        narration = str(_get_in(item, "narration", "口播台词", "text", default="")).strip()[:120]
        visual = str(_get_in(item, "visual", "画面内容", "画面", default="")).strip()[:200]
        caption = str(_get_in(item, "caption", "字幕花字", "花字", default="")).strip()[:48]
        if not narration and not visual:
            continue
        if not narration:
            narration = visual[:60]
        recipe = SHOT_RECIPES[i % len(SHOT_RECIPES)]
        params = {
            "motion": str(_get_in(item, "motion", default=recipe["motion"]))[:24],
            "fx": str(_get_in(item, "fx", default=""))[:24],
            "transition": str(_get_in(item, "transition", default=recipe["transition"]))[:24],
            "layout": str(_get_in(item, "layout", default=recipe["layout"]))[:24],
            "art": str(_get_in(item, "art", default=recipe["art"]))[:24],
            "scene": str(_get_in(item, "scene", default=""))[:32],
            "variant": str(_get_in(item, "variant", default=""))[:32],
            "tag": str(_get_in(item, "shotType", "景别", default=recipe["tag"]))[:24],
            "seed": i + 1,
        }
        if isinstance(item.get("sceneProps"), dict) and item.get("sceneProps"):
            params["sceneProps"] = item["sceneProps"]
        elif isinstance(item.get("sceneData"), dict) and item.get("sceneData"):
            params["sceneData"] = item["sceneData"]
        try:
            weight = max(0.4, min(4.0, float(item.get("weight") or 1.0)))
        except Exception:
            weight = 1.0
        clean.append({
            "narration": narration, "visual": visual, "caption": caption,
            "prompt": str(_get_in(item, "prompt", "生图提示词", default=visual))[:400],
            "shotType": params["tag"], "weight": weight, "params": params,
        })
    if len(clean) < 2:
        raise ValueError("AI 返回的逐镜剧本不足 2 镜，请重新生成")
    total_w = sum(x["weight"] for x in clean)
    timeline = []
    cur = 0.0
    for i, shot in enumerate(clean):
        d = round(float(duration) * shot["weight"] / total_w, 3)
        start = round(cur, 3)
        end = round(float(duration), 3) if i == len(clean) - 1 else round(cur + d, 3)
        cur = end
        el_tmp = {
            "id": f"el_{i + 1:02d}", "type": "shot", "start": start, "end": end,
            "text": shot["narration"], "caption": shot["caption"],
            "visual": shot["visual"], "prompt": shot["prompt"], "shotType": shot["shotType"],
            "asset": "", "template": "", "params": shot["params"],
        }
        sc, vr = infer_scene_and_variant(el_tmp, i, len(clean), prev_sc)
        prev_sc = sc
        mo, fx, tr = infer_shot_fx(el_tmp, i, len(clean), "black_gold_fable", sc, prev_fx)
        prev_fx = fx
        shot["params"]["scene"] = sc
        shot["params"]["variant"] = vr
        shot["params"]["motion"] = mo
        shot["params"]["fx"] = fx
        shot["params"]["transition"] = tr
        shot["scene"] = sc
        shot["variant"] = vr
        shot["fx"] = fx
        shot["transition"] = tr
        el_tmp["shotHash"] = P.compute_shot_hash(el_tmp, DEFAULT_GLOBAL)
        timeline.append(el_tmp)
    return timeline, clean


def auto_direct_idea(body: dict) -> dict:
    """导演模式：仅由用户填写主题/时长/方向，其余全由 AI 决定并输出逐镜核对单。"""
    theme = str(body.get("theme") or body.get("idea") or "").strip()
    direction = str(body.get("direction") or "").strip()
    if not theme:
        raise ValueError("请填写主题 / 想法")
    if not direction:
        raise ValueError("请填写优化方向")
    try:
        duration = float(body.get("duration") or 0)
    except Exception:
        raise ValueError("目标时长需为数字（秒）")
    if duration < 3 or duration > 180:
        raise ValueError("目标时长需在 3~180 秒之间")
    base_url, api_key, model, wire_api = resolve_ai_config(override=body.get("override"), prefer_text_model=True)
    user = (
        f"主题/想法：{theme}\n"
        f"目标时长：{duration:g} 秒\n"
        f"优化方向：{direction}\n"
        f"补充要求：{str(body.get('extra') or '')[:400]}"
    )
    ok, text, meta = call_llm(AUTO_DIRECT_SYSTEM, [{"type": "text", "text": user}],
                              prefer_text_model=True, timeout=120, temperature=0.7)
    parsed = _extract_json(text) if ok else {}
    if not ok or not isinstance(parsed.get("shots"), list) or not parsed["shots"]:
        detail = (text or "空响应").strip()[:500]
        raise LlmUnavailableError(
            f"AI 润色未成功（{detail}）。已停止生成，不使用本地模板冒充 AI。",
            {"model": model, "wireApi": wire_api, "configured": bool(base_url and api_key and model), "raw": meta},
        )
    try:
        timeline, shots = _normalize_shots(parsed["shots"], duration)
    except ValueError as exc:
        raise LlmUnavailableError(f"{exc}。原始返回：{str(text)[:240]}", {"model": model})
    raw_pkg = parsed.get("package") if isinstance(parsed.get("package"), dict) else {}
    concept = str(_get_in(raw_pkg, "concept", default=theme))[:220]
    package = {}
    for cn, en in PACKAGE_FIELDS:
        val = str(_get_in(raw_pkg, en, cn, default="")).strip()[:400]
        if not val:
            val = str(_local_package(theme)[en])
        if en == "concept":
            val = concept
        package[en] = val
    settings = _resolve_auto_settings(parsed.get("autoSettings") or {}, duration, direction)
    settings["template"] = str((parsed.get("autoSettings") or {}).get("template") or settings["template"])
    if settings["template"] not in TEMPLATES:
        settings["template"] = "black_gold_fable"
    intent_check = parsed.get("intentCheck") if isinstance(parsed.get("intentCheck"), list) else []
    intent_check = [x for x in intent_check if isinstance(x, dict)][:8]
    lines = [x["text"] for x in timeline]
    llm_meta = {"ok": True, "model": model, "wireApi": wire_api,
                "configured": bool(base_url and api_key and model), "source": "llm"}
    idea_rec = aigc.upsert_item("ideas", {
        "idea": theme, "direction": direction, "duration": duration, "source": "llm",
        "model": model, "wireApi": wire_api, "package": package, "autoMode": True,
    }, prefix="idea")
    proj = {
        "id": make_id("proj"),
        "name": theme[:24],
        "idea": theme,
        "direction": direction,
        "targetDuration": duration,
        "autoMode": True,
        "productionState": "awaiting_review",
        "package": package,
        "settings": settings,
        "timeline": timeline,
        "template": settings["template"],
        "awaitScriptApproval": True,
        "scriptApproval": {
            "status": "pending", "lines": lines, "shots": shots,
            "intentSummary": str(_get_in(parsed, "intentSummary", default=theme))[:120],
            "intentCheck": intent_check, "direction": direction, "theme": theme,
            "duration": duration, "llmMeta": llm_meta,
        },
        "stage": "script_review",
        "storyboard": [], "narration": None, "render": None, "beatSync": None,
        "source": "llm", "llmMeta": llm_meta,
    }
    proj = _flush_project(proj)
    idea_rec["projectId"] = proj["id"]
    aigc.upsert_item("ideas", idea_rec, prefix="idea")
    _save_asset({"kind": "idea_run", "ideaId": idea_rec["id"], "projectId": proj["id"],
                 "idea": theme, "direction": direction, "duration": duration,
                 "source": "llm", "package": package})
    return {"ok": True, "idea": idea_rec, "project": proj, "source": "llm",
            "llmOk": True, "llmMeta": llm_meta, "review": proj["scriptApproval"]}


def optimize_idea(body: dict) -> dict:
    """高级五步模式：AI 创意包优化；新主题默认新建项目，API 失败时明报原因。"""
    idea = str(body.get("idea") or body.get("theme") or "").strip()
    if not idea:
        raise ValueError("请输入一句想法或主题")
    base_url, api_key, model, wire_api = resolve_ai_config(override=body.get("override"), prefer_text_model=True)
    keys = "、".join(k for k, _ in PACKAGE_FIELDS)
    system = (
        "你是短视频创意总监，擅长把一句想法优化成可直接落地的 2D AIGC 创意包。"
        "只输出一个合法 JSON 对象，不要 markdown、不要解释，字段固定为："
        f"{keys}。每个字段为简明中文字符串（60 字以内），具体可执行，含镜头/字幕/声音建议。"
    )
    user = f"主题/想法：{idea}\n补充要求：{str(body.get('extra') or '')[:400]}"
    ok, text, meta = call_llm(system, [{"type": "text", "text": user}],
                              prefer_text_model=True, timeout=90, temperature=0.65)
    parsed = _extract_json(text) if ok else {}
    source = "llm"
    if not parsed:
        if not body.get("allowLocalDraft"):
            raise LlmUnavailableError(
                f"AI 创意包生成失败（{(text or '空响应').strip()[:400]}）。已停止生成，不使用本地模板冒充 AI。",
                {"model": model, "wireApi": wire_api, "configured": bool(base_url and api_key and model)},
            )
        parsed = _local_package(idea)
        source = "local_draft"
    package = {}
    for cn, en in PACKAGE_FIELDS:
        package[en] = str(parsed.get(en) or parsed.get(cn) or _local_package(idea)[en]).strip()[:400]
    idea_rec = aigc.upsert_item("ideas", {
        "idea": idea, "extra": str(body.get("extra") or ""), "source": source,
        "model": model, "wireApi": wire_api, "package": package,
    }, prefix="idea")
    settings = dict(DEFAULT_GLOBAL)
    settings.update(body.get("settings") or {})
    count = int(body.get("shotCount") or 6)
    proj = {
        "id": make_id("proj"),
        "name": str(body.get("name") or idea[:24]),
        "idea": idea,
        "package": package,
        "settings": settings,
        "timeline": body.get("timeline") or default_timeline(package, settings, count),
        "template": settings.get("template"),
        "awaitScriptApproval": False,
        "scriptApproval": {"status": "not_required"},
        "stage": "package",
        "storyboard": [],
        "narration": None,
        "render": None,
        "beatSync": None,
        "source": source,
        "llmMeta": {"ok": ok, "model": model, "wireApi": wire_api, "configured": bool(base_url and api_key and model)},
    }
    proj = _flush_project(proj)
    idea_rec["projectId"] = proj["id"]
    aigc.upsert_item("ideas", idea_rec, prefix="idea")
    _save_asset({"kind": "idea_run", "ideaId": idea_rec["id"], "projectId": proj["id"],
                 "idea": idea, "source": source, "package": package})
    return {"ok": True, "idea": idea_rec, "project": proj, "source": source, "llmOk": ok}


def create_project(body: dict) -> dict:
    pid = str(body.get("id") or make_id("proj"))
    settings = dict(DEFAULT_GLOBAL)
    settings.update(body.get("settings") or {})
    package = body.get("package") or _local_package(str(body.get("idea") or body.get("name") or ""))
    proj = {
        "id": pid,
        "name": str(body.get("name") or "未命名脑洞"),
        "idea": str(body.get("idea") or ""),
        "package": package,
        "settings": settings,
        "timeline": body.get("timeline") or default_timeline(package, settings, int(body.get("shotCount") or 6)),
        "awaitScriptApproval": False,
        "scriptApproval": {"status": "not_required"},
        "stage": "package",
        "storyboard": [], "narration": None, "render": None, "beatSync": None,
    }
    return {"ok": True, "project": _flush_project(proj)}


def update_project(pid: str, body: dict) -> dict:
    proj = get_project(pid)
    for key in ("name", "idea", "package", "settings", "timeline", "awaitScriptApproval",
                "scriptApproval", "stage", "template"):
        if key in body:
            proj[key] = body[key]
    if "settings" in body and isinstance(body["settings"], dict):
        proj["settings"] = {**DEFAULT_GLOBAL, **proj.get("settings", {}), **body["settings"]}
    return {"ok": True, "project": _flush_project(proj)}


def duplicate_project(pid: str) -> dict:
    src = get_project(pid)
    new_id = make_id("proj")
    clone = dict(src)
    clone["id"] = new_id
    clone["name"] = str(src.get("name") or "脑洞") + " · 副本"
    clone["createdAt"] = now_iso()
    return {"ok": True, "project": _flush_project(clone)}


def store_voice(body: dict) -> dict:
    name = str(body.get("name") or "自定义音色").strip()[:60]
    b64 = str(body.get("base64") or "").strip()
    ext = str(body.get("ext") or "wav").lower().lstrip(".")
    if ext not in ("wav", "mp3", "m4a", "flac", "ogg"):
        raise ValueError("参考音频仅支持 wav/mp3/m4a/flac/ogg")
    vid = make_id("voice")
    ref_path = ""
    if b64:
        try:
            raw = base64.b64decode(b64, validate=True)
        except Exception:
            raise ValueError("参考音频 base64 无效")
        if len(raw) > 30 * 1024 * 1024:
            raise ValueError("参考音频请控制在 30MB 以内")
        ref_path = str(VOICES_DIR / f"{vid}_ref.{ext}")
        Path(ref_path).write_bytes(raw)
    f5 = R._find_f5_tts()
    engine = "f5-tts" if (f5 and ref_path) else "edge-tts-fallback"
    rec = aigc.upsert_item("voices/voices", {
        "id": vid, "name": name, "referencePath": ref_path,
        "referenceText": str(body.get("referenceText") or "")[:1000],
        "neuralVoice": str(body.get("neuralVoice") or "zh-CN-YunyangNeural"),
        "rate": str(body.get("rate") or "+3%"),
        "engine": engine, "f5Command": f5 if ref_path else "",
        "fallbackReason": "" if engine == "f5-tts" else "本机未安装 SWivid/F5-TTS，使用 edge-tts zh-CN-YunyangNeural 神经旁白兜底",
        "duration": round(R._audio_duration(ref_path), 3) if ref_path else 0,
    }, prefix="voice")
    return {"ok": True, "voice": rec}


def _storyboard_job(jid: str, pid: str, indices: list[int] | None = None, single: dict | None = None) -> dict:
    proj = get_project(pid)
    if single:
        idx = int(single.get("index") or 1) - 1
        shots = [e for e in proj.get("timeline") or [] if e.get("type") in ("shot", "visual")] or proj.get("timeline") or []
        if 0 <= idx < len(shots):
            for k in ("text", "caption", "template", "start", "end"):
                if k in single:
                    shots[idx][k] = single[k]
            _job_update(jid, progress=25, message="时间轴已同步，重绘单镜")
        indices = [idx]
        frames = render_storyboard_frames(proj, _project_dir(pid) / "storyboard", indices)
    else:
        frames = render_storyboard_frames(proj, _project_dir(pid) / "storyboard", indices)
    _job_update(jid, progress=80, message="生成分镜墙")
    wall = storyboard_wall_html(proj, frames)
    (_project_dir(pid) / "storyboard" / "wall.html").write_text(wall, encoding="utf-8")
    proj["storyboard"] = frames
    proj["stage"] = "storyboard"
    _flush_project(proj)
    return {"frames": frames, "wallUrl": f"/api/aigc/projects/{pid}/wall",
            "count": len(frames)}


def start_storyboard(handler, pid: str, body: dict) -> dict:
    proj = get_project(pid)
    if proj.get("awaitScriptApproval"):
        handler.send_json({
            "ok": False, "code": "SCRIPT_APPROVAL_REQUIRED",
            "error": "脚本待主人核对确认：请先调用 /api/aigc/projects/<id>/script/approve 再生成分镜",
            "script": (proj.get("scriptApproval") or {}).get("lines", []),
        }, HTTPStatus.CONFLICT)
        return {}
    single = body.get("single") if isinstance(body.get("single"), dict) else None
    indices = body.get("indices")
    return _start_job(handler, "storyboard", pid,
                      lambda jid: _storyboard_job(jid, pid, indices, single))


def approve_script(pid: str, body: dict) -> dict:
    proj = get_project(pid)
    sa = dict(proj.get("scriptApproval") or {})
    if isinstance(body.get("timeline"), list):
        proj["timeline"] = body["timeline"]
    if isinstance(body.get("settings"), dict):
        proj["settings"] = {**DEFAULT_GLOBAL, **proj.get("settings", {}), **body["settings"]}
    if body.get("script"):
        sa["lines"] = body["script"]
    if isinstance(body.get("shots"), list):
        sa["shots"] = body["shots"]
    if not sa.get("lines") and proj.get("timeline"):
        sa["lines"] = [str(e.get("text") or e.get("caption") or "").strip()
                       for e in proj["timeline"] if e.get("type") in ("shot", "visual") and str(e.get("text") or "").strip()]
    sa["status"] = "approved"
    sa["approvedAt"] = now_iso()
    proj["scriptApproval"] = sa
    proj["awaitScriptApproval"] = False
    proj["productionState"] = "approved"
    proj["stage"] = "script_approved"
    return {"ok": True, "project": _flush_project(proj)}


def rewrite_shot(pid: str, body: dict) -> dict:
    """单镜 AI 重写：忠实主题与优化方向，只重写指定镜头的画面/台词/花字，返回供用户继续核对。"""
    proj = get_project(pid)
    idx = int(body.get("index") or 1) - 1
    shots = [e for e in (proj.get("timeline") or []) if e.get("type") in ("shot", "visual")]
    if not (0 <= idx < len(shots)):
        raise ValueError("镜号超出范围")
    cur = shots[idx]
    theme = str(body.get("theme") or proj.get("idea") or "")
    direction = str(body.get("direction") or proj.get("direction") or "")
    instruction = str(body.get("instruction") or "").strip()[:300]
    system = (
        "你是短视频导演，只重写用户指定的这一镜，让口播更贴合主题与优化方向、更有钩子。"
        "严格只输出合法 JSON：{\"visual\":\"画面内容\",\"narration\":\"真人口播台词\",\"caption\":\"不超过14字屏幕花字\"}。"
        "禁止输出设计说明或风格标签，禁止引入与原主题无关的人物和故事。"
    )
    user = (f"主题：{theme}\n优化方向：{direction}\n"
            f"本镜原画面：{cur.get('visual') or cur.get('text') or ''}\n"
            f"本镜原台词：{cur.get('text') or ''}\n"
            f"本镜原花字：{cur.get('caption') or ''}\n"
            f"修改要求：{instruction or '更自然、更有网感、更贴合主题'}")
    ok, text, meta = call_llm(system, [{"type": "text", "text": user}],
                              prefer_text_model=True, timeout=90, temperature=0.7)
    parsed = _extract_json(text) if ok else {}
    if not ok or not parsed.get("narration"):
        raise LlmUnavailableError(f"AI 重写本镜失败（{(text or '空响应').strip()[:360]}）", {"model": meta.get("model")})
    visual = str(_get_in(parsed, "visual", default=cur.get("visual") or cur.get("text") or ""))[:200]
    narration = str(parsed["narration"]).strip()[:120]
    caption = str(_get_in(parsed, "caption", default=cur.get("caption") or ""))[:48]
    cur["text"] = narration
    cur["caption"] = caption
    cur["visual"] = visual
    cur["prompt"] = visual
    sa = dict(proj.get("scriptApproval") or {})
    if isinstance(sa.get("shots"), list) and idx < len(sa["shots"]):
        sa["shots"][idx].update({"narration": narration, "caption": caption, "visual": visual, "prompt": visual})
    if isinstance(sa.get("lines"), list) and idx < len(sa["lines"]):
        sa["lines"][idx] = narration
    proj["scriptApproval"] = sa
    _flush_project(proj)
    return {"ok": True, "index": idx + 1, "shot": cur, "project": proj}


def replicate_project(pid: str, body: dict) -> dict:
    """对标视频复刻：复用 no_vocals.wav，STFT 10ms 强拍检测吸附切镜，16 句短旁白 + -9dB/0.18s ducking。"""
    proj = get_project(pid)
    bgm = str(body.get("bgm") or proj.get("settings", {}).get("bgm") or R.NO_VOCALS)
    bgm_path = R.ensure_no_vocals(body.get("bgmSource"), AIGC_DIR / "voices")
    if not Path(bgm_path).is_file():
        raise ValueError(f"BGM 不存在: {bgm_path}")
    beats = R.detect_beats(bgm_path)
    peaks = beats["peaks"]
    dur = float(beats["duration"])
    lines = [str(x).strip() for x in (body.get("lines") or []) if str(x).strip()]
    if not lines:
        lines = (proj.get("scriptApproval") or {}).get("lines") or []
    if not lines:
        lines = [str(e.get("text") or "").strip() for e in (proj.get("timeline") or [])
                 if e.get("type") in ("shot", "visual") and str(e.get("text") or "").strip()]
    if not lines:
        raise ValueError("复刻前请先提供本项目的旁白脚本（/script/approve 或 body.lines），不再使用固定示例台词")
    lines = lines[:24]
    shot_count = int(body.get("shotCount") or max(16, len(lines) * 2))
    targets = [round(dur * i / shot_count, 3) for i in range(1, shot_count)]
    snap = R.snap_to_beats(targets, peaks, max_tol=0.25)
    cuts = [0.0] + [c["t"] for c in snap["cuts"]] + [dur]
    timeline = []
    package = proj.get("package") or _local_package(proj.get("idea") or "对标复刻")
    for i in range(shot_count):
        t0, t1 = round(cuts[i], 3), round(cuts[i + 1], 3)
        line_idx = min(len(lines) - 1, int(i * len(lines) / shot_count))
        timeline.append({
            "id": f"el_{i + 1:02d}", "type": "shot", "start": t0, "end": t1,
            "text": (lines[line_idx] if i % 2 == 0 else str(package.get("concept") or ""))[:90],
            "caption": lines[line_idx][:48] if i % 2 == 0 else "",
            "asset": "", "template": proj.get("settings", {}).get("template") or "black_gold_fable",
            "params": {"motion": "impact" if i % 2 == 0 else "drift", "seed": i + 1,
                       "beatStrength": snap["cuts"][i]["strength"] if i < len(snap["cuts"]) else 0},
        })
    beat_sync = {
        "bgm": str(bgm_path), "duration": dur, "sr": beats["sr"], "hopMs": 10,
        "peakCount": len(peaks), "shotCount": shot_count,
        "maxCutError": snap["maxError"], "pass": snap["pass"],
        "duckingDb": -9.0, "duckingFade": 0.18, "lines": len(lines),
    }
    proj["timeline"] = timeline
    proj["settings"] = {**DEFAULT_GLOBAL, **proj.get("settings", {}), "duration": dur, "bgm": str(bgm_path)}
    proj["beatSync"] = beat_sync
    proj["scriptApproval"] = {
        "status": "pending", "lines": lines, "maxCutError": snap["maxError"],
        "beatSync": beat_sync, "duckingDb": -9.0, "duckingFade": 0.18,
    }
    proj["awaitScriptApproval"] = True
    proj["stage"] = "script_review"
    proj["storyboard"] = []
    _flush_project(proj)
    return {"ok": True, "project": proj, "script": lines, "beatSync": beat_sync,
            "gate": "await_script_approval=True，脚本核对前 /api/aigc/storyboard 返回 409"}


def _audio_first_narration(jid: str, pid: str, body: dict, progress_range: tuple[int, int] = (10, 55)) -> dict:
    """Audio-First：先逐句合成实测语音时长，再用真实时长反推每镜起止秒数与字幕轨。"""
    proj = get_project(pid)
    settings = proj.get("settings") or DEFAULT_GLOBAL
    voices = aigc.list_items("voices/voices")
    vid = str(body.get("voiceId") or "")
    voice = next((v for v in voices if v.get("id") == vid), None) or {}
    from .aigc_cinema import select_style_pack
    sp_key = select_style_pack(str(proj.get("idea") or proj.get("name") or ""), str(proj.get("direction") or ""), str(settings.get("stylePack") or ""))
    bgm_prof_key = str(settings.get("bgmProfile") or AUD.select_bgm_profile(str(proj.get("idea") or proj.get("name") or ""), str(proj.get("direction") or ""), sp_key))
    bgm = str(body.get("bgm") or settings.get("bgm") or "")
    if not bgm or not Path(bgm).is_file() or Path(bgm).name == "no_vocals.wav":
        bgm = str(AUD.ensure_profile_bgm(bgm_prof_key, min_duration=max(30.0, float(settings.get("duration") or 12.0) + 6.0)))
    lines = [str(x).strip() for x in (body.get("lines") or []) if str(x).strip()]
    if not lines:
        lines = (proj.get("scriptApproval") or {}).get("lines") or []
    if not lines:
        lines = [str(e.get("text") or e.get("caption") or "").strip() for e in (proj.get("timeline") or [])
                 if e.get("type") in ("shot", "visual")]
        lines = [x for x in lines if x]
    if not lines:
        lines = [str((proj.get("package") or {}).get("concept") or proj.get("idea") or "脑洞片场")]
    lines = lines[:24]
    base_shots = [e for e in (proj.get("timeline") or []) if e.get("type") in ("shot", "visual")]
    audio_dir = _project_dir(pid) / "audio"
    audio_dir.mkdir(parents=True, exist_ok=True)
    p0, p1 = progress_range
    gens = []
    for i, text in enumerate(lines):
        wav = audio_dir / f"line_{i + 1:02d}.wav"
        # 按脚本发展节奏自动微调语速：钩子/高潮略快 +8%，落版金句略缓 -4%
        ratio = i / max(1, len(lines) - 1) if len(lines) > 1 else 0.0
        v_i = dict(voice)
        if not v_i.get("rate"):
            if i == len(lines) - 1 and len(lines) >= 3:
                v_i["rate"] = "-4%"
            elif ratio < 0.2 or (0.55 <= ratio <= 0.85):
                v_i["rate"] = "+8%"
        gen = R.generate_speech(text, wav, v_i)
        gens.append({"text": text, "wav": wav, "duration": max(0.35, float(gen["duration"] or 1.2)),
                     "engine": gen["engine"], "rate": v_i.get("rate", "0%")})
        _job_update(jid, progress=p0 + int((p1 - p0) * 0.7 * (i + 1) / len(lines)),
                    message=f"旁白 {i + 1}/{len(lines)} · 实测 {gen['duration']}s")
    anchors, clips, subtitles, gaps = [], [], [], []
    cur = 0.0
    for i, g in enumerate(gens):
        start = round(cur, 3)
        end = round(start + g["duration"], 3)
        anchors.append(start)
        align = R.align_subtitles(g["wav"], g["text"], start)
        for seg in align["segments"]:
            subtitles.append({"start": seg["start"], "end": seg["end"], "text": seg["text"], "type": "subtitle"})
        clips.append({"start": start, "wav": str(g["wav"]), "text": g["text"],
                      "duration": g["duration"], "alignEngine": align["engine"]})
        g_pause = AUD.shot_pause_seconds(i, len(gens), g["text"]) if i < len(gens) - 1 else 0.0
        gaps.append(g_pause)
        cur = end + g_pause
    total_dur = round(cur, 3)
    bgm_trim = R.prepare_bgm(bgm, total_dur, audio_dir / "bgm_trim.wav")
    bgm_dyn = AUD.apply_script_energy_curve(bgm_trim, total_dur, audio_dir / "bgm_dynamic.wav")
    mix_wav = audio_dir / "voice_mix.wav"
    mix = R.mix_ducked(bgm_dyn, clips, mix_wav,
                       duck_db=float(settings.get("duckingDb") or -9.0),
                       fade=float(settings.get("duckingFade") or 0.18))
    new_shots = []
    for i, clip in enumerate(clips):
        base = dict(base_shots[i]) if i < len(base_shots) else dict(base_shots[-1]) if base_shots else {}
        base.setdefault("params", {})
        base.update({
            "id": f"el_{i + 1:02d}", "type": "shot",
            "start": clip["start"],
            "end": round(clip["start"] + clip["duration"] + gaps[i], 3),
            "text": clip["text"],
            "caption": str(base.get("caption") or clip["text"])[:48],
        })
        new_shots.append(base)
    if new_shots:
        new_shots[-1]["end"] = total_dur
    timeline = sorted(new_shots + subtitles, key=lambda e: float(e.get("start") or 0))
    proj["timeline"] = timeline
    proj["settings"] = {**settings, "duration": total_dur}
    proj["narration"] = {
        "wav": str(mix_wav), "url": f"/api/aigc/file/projects/{pid}/audio/voice_mix.wav",
        "engine": ",".join(sorted({g["engine"] for g in gens})),
        "voiceId": vid, "voiceName": voice.get("name") or "默认神经旁白",
        "lines": clips, "subtitles": subtitles, "mix": mix,
        "timingMode": "audio-first", "gap": round(sum(gaps) / max(1, len(gaps)), 3), "duration": total_dur,
    }
    proj["stage"] = "narration"
    _flush_project(proj)
    _job_update(jid, progress=p1, message=f"Audio-First 时间轴完成 · {total_dur:.2f}s / {len(clips)} 镜")
    return {"narration": proj["narration"], "subtitleCount": len(subtitles),
            "duration": total_dur, "shotCount": len(new_shots)}


def _narration_job(jid: str, pid: str, body: dict) -> dict:
    return _audio_first_narration(jid, pid, body, progress_range=(10, 75))


def _render_video(proj: dict, pid: str, on_progress=None) -> dict:
    """按项目画幅渲染最终 MP4（优先 Headless Chrome 30fps 真 2.5D 动画引擎，严格跟随 settings.width/height）。"""
    settings = proj.get("settings") or DEFAULT_GLOBAL
    frames = proj.get("storyboard") or []
    if not frames:
        frames = render_storyboard_frames(proj, _project_dir(pid) / "storyboard")
        proj["storyboard"] = frames
    audio = Path((proj.get("narration") or {}).get("wav") or "")
    from .aigc_cinema import select_style_pack
    sp_key = select_style_pack(str(proj.get("idea") or proj.get("name") or ""), str(proj.get("direction") or ""), str(settings.get("stylePack") or ""))
    bgm_prof_key = str(settings.get("bgmProfile") or AUD.select_bgm_profile(str(proj.get("idea") or proj.get("name") or ""), str(proj.get("direction") or ""), sp_key))
    bgm_prof = AUD.BGM_PROFILES.get(bgm_prof_key) or AUD.BGM_PROFILES["dark_tension"]
    if not audio.is_file():
        dur_t = float(settings.get("duration") or 12.0)
        bgm_src = AUD.ensure_profile_bgm(bgm_prof_key, min_duration=dur_t + 4.0)
        trimmed = R.prepare_bgm(bgm_src, dur_t, _project_dir(pid) / "audio" / "bgm_trim.wav")
        audio = AUD.apply_script_energy_curve(trimmed, dur_t, _project_dir(pid) / "audio" / "bgm_dynamic.wav")
        settings["bgm"] = str(bgm_src)
        settings["bgmProfile"] = bgm_prof_key
        settings["bgmProfileName"] = bgm_prof["name"]
    w, h = aspect_size(settings)
    if settings.get("width") and settings.get("height"):
        w, h = int(settings["width"]), int(settings["height"])
    out = _project_dir(pid) / "renders" / f"{pid}_2d.mp4"
    asset_info = P.resolve_shot_assets(proj, _project_dir(pid))
    paced_tl, pacing_splits = P.apply_auto_pacing(proj.get("timeline") or [], max_shot_dur=4.6)
    res = R.render_mp4(frames, paced_tl, audio, out,
                       _project_dir(pid) / "render_tmp", fps=int(settings.get("fps") or 60),
                       width=w, height=h, beat_synced=bool(proj.get("beatSync")),
                       project=proj, on_progress=on_progress)
    res["pacingSplits"] = pacing_splits
    res["assetRouting"] = asset_info
    res["bgmProfile"] = bgm_prof_key
    res["bgmProfileName"] = bgm_prof["name"]
    probe = R.ffprobe_summary(out)
    from .aigc_cinema import build_cinema_payload
    qc_payload = build_cinema_payload(proj, timeline_override=paced_tl)
    qc_report = P.run_auto_qc(out, proj, qc_payload)
    proj["qcReport"] = qc_report
    proj["render"] = {"path": str(out), "url": f"/api/aigc/file/projects/{pid}/renders/{out.name}",
                      "result": res, "ffprobe": probe, "qc": qc_report, "createdAt": now_iso()}
    proj["stage"] = "rendered"
    P.record_stage(proj, "QC_PASSED" if qc_report["passed"] else "RENDER_DONE",
                   f"Auto-QC {qc_report['passedCount']}/{qc_report['totalCount']} ({qc_report['score']}分)",
                   {"stylePack": qc_report.get("stylePack"), "passed": qc_report["passed"]})
    _flush_project(proj)
    _save_asset({"kind": "render", "projectId": pid, "path": str(out), "url": proj["render"]["url"],
                 "ffprobe": probe, "qc": qc_report})
    return proj["render"]


def _render_job(jid: str, pid: str, body: dict) -> dict:
    proj = get_project(pid)
    frames = proj.get("storyboard") or []
    if not frames:
        _job_update(jid, progress=10, message="生成 2.5D 高光分镜关键帧")
        frames = render_storyboard_frames(proj, _project_dir(pid) / "storyboard")
        proj["storyboard"] = frames
    _job_update(jid, progress=20, message="启动 Headless Chrome 30fps 真 2.5D 逐帧渲染")
    def _prog(done, total, pct):
        _job_update(jid, progress=20 + int(pct * 0.72), message=f"2.5D 逐帧渲染 {done}/{total} ({pct}%)")
    return _render_video(proj, pid, on_progress=_prog)


def _auto_produce_job(jid: str, pid: str, body: dict) -> dict:
    """脚本定稿后一键全自动：Audio-First 配音排轴 → 2.5D 高光分镜墙 → Chrome 30fps 真 2.5D 合成 MP4。"""
    proj = get_project(pid)
    if proj.get("awaitScriptApproval"):
        raise ConflictError("脚本尚未核对确认，请先确认分镜与脚本", "SCRIPT_APPROVAL_REQUIRED")
    _job_update(jid, progress=6, message="Audio-First：逐句合成语音并实测时长")
    audio_info = _audio_first_narration(jid, pid, body, progress_range=(10, 46))
    _job_update(jid, progress=50, message="生成 2.5D 电影级分镜墙关键帧")
    proj = get_project(pid)
    frames = render_storyboard_frames(proj, _project_dir(pid) / "storyboard")
    wall = storyboard_wall_html(proj, frames)
    (_project_dir(pid) / "storyboard" / "wall.html").write_text(wall, encoding="utf-8")
    proj["storyboard"] = frames
    proj["stage"] = "storyboard"
    _flush_project(proj)
    _job_update(jid, progress=60, message=f"2.5D 逐帧渲染合成 MP4（{len(frames)} 镜）")
    def _prog(done, total, pct):
        _job_update(jid, progress=60 + int(pct * 0.36), message=f"2.5D 30fps 渲染 {done}/{total} ({pct}%)")
    render = _render_video(proj, pid, on_progress=_prog)
    proj = get_project(pid)
    proj["productionState"] = "done"
    _flush_project(proj)
    return {"render": render, "duration": audio_info["duration"],
            "shots": audio_info["shotCount"], "subtitleCount": audio_info["subtitleCount"],
            "timingMode": "audio-first", "engine": (render.get("result") or {}).get("engine", "")}


def _safe_aigc_file(rel: str) -> Path:
    target = (AIGC_DIR / unquote(rel)).resolve()
    root = AIGC_DIR.resolve()
    if root not in target.parents and target != root:
        raise LookupError("越界文件访问")
    if not target.is_file():
        raise LookupError("文件不存在")
    return target


def list_projects(q: str = "", stage: str = "") -> list[dict]:
    """项目检索：关键词匹配项目名/主题/优化方向，状态匹配 script_review/script_approved/rendered 等。"""
    items = aigc.list_items("projects")
    kw = str(q or "").strip().lower()
    st = str(stage or "").strip().lower()
    out = []
    for p in items:
        if st and str(p.get("stage") or "").lower() != st and str(p.get("productionState") or "").lower() != st:
            continue
        if kw:
            hay = " ".join(str(p.get(k) or "") for k in ("name", "idea", "direction", "id", "stage")).lower()
            if kw not in hay:
                continue
        out.append(p)
    return out


def delete_project(pid: str) -> dict:
    """完整删除：渲染中拦截 → projects.json → 项目目录 → 关联 idea_run/render/job 资产 → ideas 历史。"""
    get_project(pid)
    running = [x.get("id") for x in aigc.list_items("assets")
               if x.get("projectId") == pid and x.get("status") == "running"]
    if running:
        raise ConflictError(f"项目正在执行任务 {', '.join(running[:2])}，请等待完成后再删除", "PROJECT_BUSY")
    aigc.delete_item("projects", pid)
    pdir = PROJECTS_DIR / pid
    removed_files = 0
    if pdir.is_dir():
        removed_files = sum(1 for _ in pdir.rglob("*") if _.is_file())
        shutil.rmtree(pdir, ignore_errors=True)
    assets = aigc.list_items("assets")
    for a in assets:
        if a.get("projectId") == pid:
            aigc.delete_item("assets", a.get("id"))
    for idea in aigc.list_items("ideas"):
        if idea.get("projectId") == pid:
            aigc.delete_item("ideas", idea.get("id"))
    return {"ok": True, "deleted": pid, "removedFiles": removed_files}


def batch_delete_projects(ids: list[str]) -> dict:
    deleted, failed = [], []
    for pid in ids:
        try:
            delete_project(str(pid))
            deleted.append(str(pid))
        except Exception as exc:
            failed.append({"id": str(pid), "error": str(exc)})
    return {"ok": True, "deleted": deleted, "failed": failed}


def handle_aigc(handler, method: str, path: str) -> bool:
    """由 server.py 的 do_GET / do_POST / do_DELETE 分发。"""
    if not (path == "/api/aigc" or path.startswith("/api/aigc/")):
        return False
    try:
        if method == "GET":
            if path in ("/api/aigc/health", "/api/aigc/capabilities"):
                from .aigc_cinema import SCENE_CATALOG, STYLE_PACKS, FX_PRESETS, TRANSITION_PRESETS, CAMERA_PRESETS
                return handler.send_json({
                    "ok": True, "service": "aigc-creative", "name": "🎲 脑洞片场",
                    "dependencies": R.probe_dependencies(), "templates": list(TEMPLATES),
                    "scenes": [{"key": k, "label": lbl, "desc": desc} for k, lbl, desc in SCENE_CATALOG],
                    "stylePacks": [{"key": k, "name": v["name"], "desc": v["desc"]} for k, v in STYLE_PACKS.items()],
                    "bgmProfiles": [{"key": k, "name": v["name"], "bpm": v["bpm"]} for k, v in AUD.BGM_PROFILES.items()],
                    "fxPresets": FX_PRESETS, "transitionPresets": TRANSITION_PRESETS, "cameraPresets": CAMERA_PRESETS,
                    "pipelineStages": P.PIPELINE_STAGES,
                })
            if path == "/api/aigc/ideas":
                return handler.send_json({"ok": True, "items": aigc.list_items("ideas")})
            if path == "/api/aigc/projects":
                qs = parse_qs(urlparse(handler.path).query)
                return handler.send_json({"ok": True, "items": list_projects(
                    (qs.get("q") or [""])[0], (qs.get("stage") or [""])[0])})
            if path == "/api/aigc/voices":
                return handler.send_json({"ok": True, "items": aigc.list_items("voices/voices")})
            if path == "/api/aigc/assets":
                return handler.send_json({"ok": True, "items": aigc.list_items("assets")})
            if path == "/api/aigc/jobs":
                return handler.send_json({"ok": True, "items": [x for x in aigc.list_items("assets") if x.get("kind") == "job"]})
            m = re.fullmatch(r"/api/aigc/jobs/([\w-]+)", path)
            if m:
                job = _job(m[1])
                if not job:
                    raise LookupError("任务不存在")
                return handler.send_json({"ok": True, "job": job})
            m = re.fullmatch(r"/api/aigc/projects/([\w-]+)/wall", path)
            if m:
                proj = get_project(m[1])
                wall = _project_dir(m[1]) / "storyboard" / "wall.html"
                wall.parent.mkdir(parents=True, exist_ok=True)
                wall.write_text(storyboard_wall_html(proj, proj.get("storyboard") or []), encoding="utf-8")
                return handler.send_file(wall)
            m = re.fullmatch(r"/api/aigc/projects/([\w-]+)/storyboard", path)
            if m:
                proj = get_project(m[1])
                return handler.send_json({"ok": True, "frames": proj.get("storyboard") or [],
                                          "wallUrl": f"/api/aigc/projects/{m[1]}/wall",
                                          "awaitScriptApproval": bool(proj.get("awaitScriptApproval"))})
            m = re.fullmatch(r"/api/aigc/projects/([\w-]+)", path)
            if m:
                return handler.send_json({"ok": True, "project": get_project(m[1])})
            if path.startswith("/api/aigc/file/"):
                rel = path[len("/api/aigc/file/"):]
                return handler.send_file(_safe_aigc_file(rel))
            raise LookupError("AIGC 地址不存在")

        if method == "POST":
            body = handler.read_json() or {}
            if path == "/api/aigc/ideas/auto-direct":
                return handler.send_json(auto_direct_idea(body))
            if path == "/api/aigc/ideas/optimize":
                return handler.send_json(optimize_idea(body))
            if path == "/api/aigc/projects":
                return handler.send_json(create_project(body))
            if path == "/api/aigc/projects/batch-delete":
                return handler.send_json(batch_delete_projects(body.get("ids") or []))
            if path == "/api/aigc/voices":
                return handler.send_json(store_voice(body))
            if path in ("/api/aigc/storyboard", "/api/aigc/projects/storyboard"):
                pid = str(body.get("projectId") or body.get("id") or "")
                if not pid:
                    raise ValueError("缺少 projectId")
                return start_storyboard(handler, pid, body)
            m = re.fullmatch(r"/api/aigc/projects/([\w-]+)/duplicate", path)
            if m:
                return handler.send_json(duplicate_project(m[1]))
            m = re.fullmatch(r"/api/aigc/projects/([\w-]+)/script/approve", path)
            if m:
                return handler.send_json(approve_script(m[1], body))
            m = re.fullmatch(r"/api/aigc/projects/([\w-]+)/script/rewrite-shot", path)
            if m:
                return handler.send_json(rewrite_shot(m[1], body))
            m = re.fullmatch(r"/api/aigc/projects/([\w-]+)/auto-produce", path)
            if m:
                pid = m[1]
                proj = get_project(pid)
                if proj.get("awaitScriptApproval"):
                    raise ConflictError("脚本尚未核对确认，请先确认分镜与脚本", "SCRIPT_APPROVAL_REQUIRED")
                return _start_job(handler, "auto_produce", pid, lambda jid: _auto_produce_job(jid, pid, body))
            m = re.fullmatch(r"/api/aigc/projects/([\w-]+)/replicate", path)
            if m:
                return handler.send_json(replicate_project(m[1], body))
            m = re.fullmatch(r"/api/aigc/projects/([\w-]+)/storyboard", path)
            if m:
                return start_storyboard(handler, m[1], body)
            m = re.fullmatch(r"/api/aigc/projects/([\w-]+)/narration", path)
            if m:
                pid = m[1]
                get_project(pid)
                return _start_job(handler, "narration", pid, lambda jid: _narration_job(jid, pid, body))
            m = re.fullmatch(r"/api/aigc/projects/([\w-]+)/render", path)
            if m:
                pid = m[1]
                get_project(pid)
                return _start_job(handler, "render", pid, lambda jid: _render_job(jid, pid, body))
            m = re.fullmatch(r"/api/aigc/projects/([\w-]+)", path)
            if m:
                return handler.send_json(update_project(m[1], body))
            raise LookupError("AIGC 地址不存在")

        if method in ("PATCH", "DELETE"):
            body = handler.read_json() if method == "PATCH" else {}
            m = re.fullmatch(r"/api/aigc/projects/([\w-]+)", path)
            if m:
                if method == "DELETE":
                    return handler.send_json(delete_project(m[1]))
                return handler.send_json(update_project(m[1], body or {}))
            raise LookupError("AIGC 地址不存在")

        handler.send_json({"ok": False, "error": "方法不支持"}, HTTPStatus.METHOD_NOT_ALLOWED)
        return True
    except LlmUnavailableError as exc:
        handler.send_json({
            "ok": False, "code": "LLM_UNAVAILABLE", "error": str(exc),
            "hint": "请前往「API 配置中心」更换可用的对话 LLM（Base URL / API Key / 模型名），未润色前不会自动生成视频",
            "meta": exc.meta,
        }, HTTPStatus.BAD_GATEWAY)
        return True
    except ConflictError as exc:
        handler.send_json({"ok": False, "code": exc.code, "error": str(exc)}, HTTPStatus.CONFLICT)
        return True
    except LookupError as exc:
        handler.send_json({"ok": False, "error": str(exc)}, HTTPStatus.NOT_FOUND)
        return True
    except ValueError as exc:
        handler.send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
        return True
    except Exception as exc:
        handler.send_json({"ok": False, "error": str(exc)}, HTTPStatus.INTERNAL_SERVER_ERROR)
        return True
