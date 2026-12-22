"""五段式精剪渲染、SRT 与可编辑剪映分轨草稿。"""
from __future__ import annotations
import json
import shutil
from .media_runtime import run as run_process
from pathlib import Path
from .ai_client import call_llm
from .config import DATA_DIR
from .store import make_id, now_iso, store

OUT_DIR = DATA_DIR / "post_edits"
OUT_DIR.mkdir(parents=True, exist_ok=True)
FFMPEG = next((p for p in ("/Users/a11/b/bin/ffmpeg", shutil.which("ffmpeg")) if p and Path(p).is_file()), "")
FFPROBE = next((p for p in ("/Users/a11/b/bin/ffprobe", shutil.which("ffprobe")) if p and Path(p).is_file()), "")
SLOT_ORDER = ("hook", "pain", "demo", "contrast", "scene", "cta")
SLOTS = set(SLOT_ORDER)
MOTIONS = {"急推强调", "快切卡点", "慢动作特写", "平稳推拉", "静音停顿"}
TRANSITIONS = {"hard", "fade", "slideleft", "wipeleft", "fadeblack"}
XFADE_DURATION = 0.25
HARD_CUT_DURATION = 0.04


def _assets():
    return {str(x.get("id")): x for name in ("remix_clips", "generations", "cloud_assets", "post_sources", "storyboard_pool") for x in store.list_items(name) if x.get("id")}

def _path(item):
    from .edit_media import media_path
    return media_path(item)


def _probe(path):
    if not FFPROBE: return 0.0
    try:
        p = run_process([FFPROBE, "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(path)], capture_output=True, text=True, timeout=15)
        return max(0.0, float(p.stdout.strip())) if p.returncode == 0 else 0.0
    except Exception: return 0.0


def _has_audio(path):
    if not FFPROBE: return False
    try:
        p=run_process([FFPROBE,"-v","error","-select_streams","a:0","-show_entries","stream=index","-of","csv=p=0",str(path)],capture_output=True,text=True,timeout=15)
        return p.returncode==0 and bool(p.stdout.strip())
    except Exception: return False


def _srt_time(value):
    ms=max(0,int(round(value*1000))); h,ms=divmod(ms,3600000); m,ms=divmod(ms,60000); s,ms=divmod(ms,1000)
    return "%02d:%02d:%02d,%03d"%(h,m,s,ms)


def _ass_time(s):
    cs=int(max(0,s)*100); h,cs=divmod(cs,360000); m,cs=divmod(cs,6000); sec,cs=divmod(cs,100)
    return "%d:%02d:%02d.%02d"%(h,m,sec,cs)


def _filter_path(p):
    return str(p).replace("\\","\\\\").replace(":","\\:").replace("'","\\'")


def _build_ass(work, segments, title=""):
    """ASS 动态高亮字幕 + 可选顶部标题花字条，时间码与精剪时间轴一致。"""
    lines=["[Script Info]","ScriptType: v4.00+","PlayResX: 1080","PlayResY: 1920","WrapStyle: 2","",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        "Style: Sub,&H00FFFFFF,&H000000FF,&H00000000,&H80000000,-1,0,0,0,100,100,2,0,1,3,2,2,40,40,140,1",
        "Style: Title,&H00FFE08C,&H000000FF,&H00000000,&H90000000,-1,0,0,0,100,100,1,0,1,4,3,8,40,40,60,1",
        "", "[Events]", "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text"]
    for seg in segments:
        text=str(seg.get("subtitle") or seg.get("voiceover") or "").strip().replace("\n","\\N")
        if not text: continue
        start=float(seg.get("timelineStart") or 0); end=start+float(seg.get("duration") or 3)
        lines.append("Dialogue: 0,%s,%s,Sub,,0,0,0,,{\\fad(120,120)}%s"%(_ass_time(start),_ass_time(end),text))
        if title:
            lines.append("Dialogue: 1,%s,%s,Title,,0,0,0,,{\\fad(200,200)}%s"%(_ass_time(start),_ass_time(start+min(2.0,end-start)),title))
    if len(lines)<=10: return None
    path=work/"subtitles.ass"; path.write_text("\n".join(lines),encoding="utf-8-sig")
    return path


def _transition_plan(segments, global_transition="fade"):
    """按每段的入场转场计算接缝方案。

    返回 [(xfade_type, duration), ...]，下标 i 对应 segments[i+1] 与前一段的接缝。
    hard 用极短叠化近似硬切，保证 xfade 链连续；时长与 tpad 补帧逐接缝对应，
    因此成片总时长始终等于各段时长之和，不会因转场而错位。
    """
    default = global_transition if global_transition in TRANSITIONS and global_transition != "hard" else "fade"
    plan = []
    for seg in segments[1:]:
        t = seg.get("transition") or default
        if t not in TRANSITIONS:
            t = default
        plan.append(("fade", HARD_CUT_DURATION) if t == "hard" else (t, XFADE_DURATION))
    return plan


def _normalize_structure(decisions, top_hook_ids=None):
    """Preserve evidence-backed story order; slots are labels, not a fixed formula."""
    allowed_hooks = {str(x) for x in (top_hook_ids or []) if str(x)}
    kept = []
    dropped = []
    for item in decisions:
        if not item.get("keep"):
            dropped.append(item)
            continue
        slot = str(item.get("slot") or "demo")
        if slot not in SLOTS:
            slot = "demo"
            item["slot"] = slot
        if slot == "hook" and allowed_hooks and str(item.get("clipId") or "") not in allowed_hooks:
            dropped.append(dict(item, keep=False, reason="非千川消耗 Top5 开头素材，已自动拦截"))
            continue
        kept.append(item)
    # Repeated roles and non-canonical ordering are valid only when the semantic audit
    # finds an advancing, evidence-backed connection; never reorder before that audit.
    return kept + dropped


def _transcribe_for_editorial_review(asset_rows, selected):
    """Add actual speech text when local Whisper is available; never invent audio evidence."""
    try:
        from . import local_asr
        if not local_asr.is_available():
            return
    except Exception:
        return
    by_id = {str(x.get("id")): x for x in selected}
    for row in asset_rows:
        if row.get("kind") == "image" or str(row.get("transcript") or "").strip():
            continue
        source = by_id.get(str(row.get("clipId")))
        if not source:
            continue
        try:
            spans = local_asr.transcribe_segments(_path(source), timeout=45)
            text = " ".join(str(x.get("text") or "").strip() for x in spans if str(x.get("text") or "").strip())
            if text:
                row["transcript"] = text[:12000]
                row["transcriptSource"] = "local_whisper"
                row["audioContentStatus"] = "本机 Whisper 自动转写；文本需复核，不等同于人工逐字稿"
            else:
                row["transcriptSource"] = "unavailable_or_no_speech"
        except Exception as exc:
            row["transcriptSource"] = "asr_error"
            row["transcriptError"] = str(exc)[:240]


def _review_edit_plan(asset_rows, shots, instruction=""):
    """Independent semantic pass for transitions, closure, sentence ends, and claim evidence."""
    prompt = (
        "你是第二位独立审片导演，只做质检，不重写成片。不要把槽位清单当固定公式；判断相邻镜头是否有明确语义关系、"
        "叙事是否收束、句子结束与观点闭环是否被混为一谈，并把商品功效/促销声明证据单独检查。"
        "只能引用提供的画面、字幕、转写和剪辑理由；没有证据的口播/画外音不能当成已经发生。"
        '输出纯 JSON：{"summary":"","continuityPass":true,"endingStatus":"closed|cta|open|uncertain",'
        '"issues":[{"clipId":"输入ID","type":"link|sentence|ending|claim","detail":"具体问题","repair":"可执行修复"}],'
        '"claimEvidence":[{"clipId":"输入ID","status":"supported|needs_brief|unsupported|none","claim":"声明","evidence":"依据或缺项"}]}。'
        "hook 是开头吸引注意的机制（冲突/疑问/利益/风险/视觉异常），不是必须排第一的标签；痛点、方案、实证、场景、对比和 CTA 可按材料取舍/调整。"
        "只有最后一个意思真正完成、或 CTA 已明确收口才算闭环；一句话有句号不代表观点说完。口播未被字幕或 ASR 覆盖时标 uncertain，不推断。"
        "用户要求：" + str(instruction)[:800] + "\n素材证据：" + json.dumps(asset_rows, ensure_ascii=False)[:18000]
        + "\n候选时间线：" + json.dumps(shots, ensure_ascii=False)[:12000]
    )
    try:
        ok, raw, meta = call_llm(
            "你是独立的短视频精剪质检员。严格按实际证据评审，不迎合方案作者，只返回 JSON。",
            [{"type": "text", "text": prompt}], prefer_text_model=True, timeout=45, temperature=.1, max_tokens=1600,
        )
        if not ok:
            raise RuntimeError(str(raw)[:300])
        from .edit_media import parse_json
        data = parse_json(raw)
        valid_ids = {str(x.get("clipId")) for x in shots}
        issues = [x for x in data.get("issues", []) if isinstance(x, dict) and str(x.get("clipId") or "") in valid_ids]
        claims = [x for x in data.get("claimEvidence", []) if isinstance(x, dict) and str(x.get("clipId") or "") in valid_ids]
        ending = data.get("endingStatus") if data.get("endingStatus") in ("closed", "cta", "open", "uncertain") else "uncertain"
        return {"status": "reviewed", "summary": str(data.get("summary") or ""),
                "continuityPass": bool(data.get("continuityPass")) and not any(x.get("type") == "link" for x in issues),
                "endingStatus": ending, "issues": issues[:20], "claimEvidence": claims[:20],
                "model": str(meta.get("model") or "")}
    except Exception as exc:
        return {"status": "not_run", "summary": "独立质检未完成；不能据此判定叙事已通过。", "continuityPass": False,
                "endingStatus": "uncertain", "issues": [], "claimEvidence": [], "error": str(exc)[:300]}


def _snap_out_to_pause(src, start, end, src_total):
    """Snap an explicit out-point to the nearest detected speech pause so cuts finish the sentence."""
    if not FFMPEG or not src_total or end <= start:
        return end
    win_start = max(start + 0.3, end - 0.8)
    win_end = min(src_total, end + 1.2)
    win_dur = max(0.2, win_end - win_start)
    try:
        proc = run_process(
            [FFMPEG, "-hide_banner", "-ss", "%.3f" % win_start, "-t", "%.3f" % win_dur, "-i", str(src),
             "-af", "silencedetect=n=-32dB:d=0.18", "-f", "null", "-"],
            capture_output=True, text=True, timeout=15,
        )
        text = (proc.stderr or "") + "\n" + (proc.stdout or "")
        import re
        pauses = [win_start + float(m) for m in re.findall(r"silence_start:\s*([0-9.]+)", text)]
        if not pauses:
            return end
        # Prefer the earliest pause at or after end (let the sentence finish); otherwise nearest before end.
        after = [p for p in pauses if p >= end - 0.05]
        target = min(after) if after else max(pauses)
        return max(start + 0.5, min(src_total, round(target, 3)))
    except Exception:
        return end


def _validate_target_duration(actual, target, tolerance=10.0):
    target = float(target or 0)
    if target <= 0:
        return True
    if abs(float(actual) - target) > float(tolerance):
        raise ValueError("时间线 %.1f 秒，超出目标 %.1f 秒 ±%.0f 秒；请调整镜头时长后再渲染" % (float(actual), target, tolerance))
    return True


def analyze(payload):
    from .edit_media import inspect_assets, parse_json
    assets=_assets(); ids=[str(x) for x in payload.get("sourceIds") or []][:10]
    selected=[assets[x] for x in ids if x in assets]
    if not selected: raise ValueError("请选择 1–10 个有效素材")
    with __import__("tempfile").TemporaryDirectory(prefix="post_review_") as temp:
        asset_rows,parts=inspect_assets(selected,Path(temp))
    _transcribe_for_editorial_review(asset_rows, selected)
    instruction=str(payload.get("instruction") or "")[:1200]
    top_hooks=[str(x) for x in (payload.get("topHookClipIds") or payload.get("hookClipIds") or []) if str(x)][:5]
    hook_rule="若提供千川高消耗 Top5，可作为优先候选，但只有其开头画面/语义确实具备注意力机制时才标为 hook；" if top_hooks else "hook 只按注意力机制判定，不凭素材排名或标签推断；"
    instruction+="\n用户调整意见："+str(payload.get("feedback") or "")[:1500]+"\n此前方案："+json.dumps(payload.get("previousPlan") or {},ensure_ascii=False)[:14000]
    if top_hooks:
        instruction+="\n允许作为 hook 的千川消耗 Top5 素材ID："+",".join(top_hooks)
    prompt=("你是自主判断素材取舍的短视频剪辑师。看完每段素材的多个关键帧，并参考确有的字幕、客观黑场测量。按最终剪辑时间线顺序输出，严格遵守单向不重复结构 hook -> pain -> demo -> contrast -> scene -> cta，每个槽位最多保留 1 段（严禁痛点接痛点、卖点接卖点或倒序）；"+hook_rule+"每个镜头的入出点（inSec/outSec）必须落在自然句尾或气口处，确保一句话完整说完再切镜头，严禁话说到一半硬切；未使用素材单独给 keep=false 的删除理由。输出纯JSON：{\"summary\":\"剪辑总思路\",\"structure\":[\"节拍结构\"],\"musicArc\":\"BGM情绪曲线\",\"shots\":[{\"clipId\":\"必须使用输入ID\",\"keep\":true,\"reason\":\"基于画面/字幕/测量的理由\",\"inSec\":0,\"outSec\":2.5,\"duration\":2.5,\"slot\":\"hook|pain|demo|scene|contrast|cta\",\"motion\":\"快切卡点\",\"subtitle\":\"仅引用字幕或留空\",\"voiceover\":\"口播建议\",\"transition\":\"fade|hard|slideleft|wipeleft|fadeblack\",\"soundEffectHint\":\"仅基于画面节奏/运镜/字幕的音效建议，不臆测音频内容\"}]}。unknown image-only temporal action cannot be inferred from stills; choose spans supported by supplied keyframes, keep/delete every input, no claims of audio understanding without transcript; transition is the per-shot in-point transition from the previous shot (hard=fresh cut), soundEffectHint must be derived from visible rhythm/motion/caption only. User direction: "+instruction+"\nEvidence: "+json.dumps(asset_rows,ensure_ascii=False))
    prompt=prompt.replace("按最终剪辑时间线输出，严格遵守单向不重复结构 hook -> pain -> demo -> contrast -> scene -> cta，每个槽位最多保留 1 段（严禁痛点接痛点、卖点接卖点或倒序）；", "按叙事语义保序输出；槽位可缺省、重复或调整，不强制固定顺序；")
    prompt += "\n精剪O规则：hook是注意力机制而非固定第一段；按语义因果编排，可缺省槽位，不为凑公式强塞素材。每个相邻镜头必须说明关联依据；句子说完整不等于观点闭环。最后一个镜头必须完整收束或明确CTA。商品功效/比较/权威/价格/促销声明与叙事连贯性分开审查；证据不足标记待brief核实，不臆造。若有本机ASR转写，只把它作为可复核证据。"
    prompt = ("新增精剪O规则：hook 是注意力机制而非固定第一段；按语义因果和观众理解顺序编排，槽位可缺省、重复或调整，不为凑公式强塞素材。"
        "每个相邻镜头写明关联依据；句子说完整不等于观点闭环，尾句必须真正收束或明确 CTA。"
        "商品功效/比较/权威/价格/促销声明与叙事连贯性分开审查；证据不足标记待 brief 核实，不臆造。"
        "使用多时点画面、真实字幕；若本机 ASR 可用则引用其转写并标记需复核。没有 transcript 时不可声称听懂原声。"
        "still 无法推断时间动作；入出点优先在可信句尾/气口，不能为了完整留下无关尾巴。保持输入顺序。"
        "输出 JSON 对象，包含 summary、structure、musicArc、shots 数组。shots 每项含 clipId、keep、reason、linkFromPrevious、linkToNext、sentenceStatus(complete|open|unknown)、endingStatus(closed|cta|open|uncertain)、claimEvidenceStatus(supported|needs_brief|unsupported|none)、hookMechanism(具体注意力机制/none)、inSec、outSec、duration、slot、motion、subtitle、voiceover、transition、soundEffectHint。未用素材单独 keep=false。"
        + hook_rule + " 用户要求：" + instruction + "\n证据：" + json.dumps(asset_rows, ensure_ascii=False))
    ok,raw,meta=call_llm("你是短视频剪辑导演，真实观察多模态关键帧，给出素材取舍并仅返回合法JSON。",parts+[{"type":"text","text":prompt}],prefer_text_model=False,timeout=120,temperature=.2,max_tokens=3200)
    if not ok: raise RuntimeError("多模态素材分析失败："+str(raw)[:500])
    data=parse_json(raw); valid={x["clipId"]:x for x in asset_rows}; decisions=[]
    for shot in data.get("shots",[]):
        if not isinstance(shot,dict) or str(shot.get("clipId")) not in valid: continue
        row=valid[str(shot["clipId"])]; duration=float(row.get("duration") or 0); image=row.get("kind")=="image"
        start=max(0,float(shot.get("inSec") or 0)); end=max(0,float(shot.get("outSec") or 0))
        if image: start,end=0,0
        elif duration>0: start=min(start,duration-.1); end=max(start+.1,min(end or min(duration,start+3),duration))
        slot=shot.get("slot") if shot.get("slot") in SLOTS else "demo"
        motion=shot.get("motion") if shot.get("motion") in MOTIONS else "快切卡点"
        transition=shot.get("transition") if shot.get("transition") in TRANSITIONS else "fade"
        sfx_hint=str(shot.get("soundEffectHint") or "")[:200].strip()
        sentence_status=shot.get("sentenceStatus") if shot.get("sentenceStatus") in ("complete","open","unknown") else "unknown"
        ending_status=shot.get("endingStatus") if shot.get("endingStatus") in ("closed","cta","open","uncertain") else "uncertain"
        claim_status=shot.get("claimEvidenceStatus") if shot.get("claimEvidenceStatus") in ("supported","needs_brief","unsupported","none") else "needs_brief"
        decisions.append(dict(shot,inSec=start,outSec=end,duration=max(.5,min(30,float(shot.get("duration") or (end-start if end>start else 3)))),slot=slot,motion=motion,transition=transition,soundEffectHint=sfx_hint,title=row["title"],keep=bool(shot.get("keep")),sentenceStatus=sentence_status,endingStatus=ending_status,claimEvidenceStatus=claim_status,hookMechanism=str(shot.get("hookMechanism") or "none")[:160],linkFromPrevious=str(shot.get("linkFromPrevious") or "")[:300],linkToNext=str(shot.get("linkToNext") or "")[:300],audioContentStatus=row.get("audioContentStatus"),qualitySignals=row.get("qualitySignals"),evidenceFrames=row.get("frames",[])))
    for row in asset_rows:
        if not any(x["clipId"]==row["clipId"] for x in decisions): decisions.append(dict(clipId=row["clipId"],title=row["title"],keep=False,reason="AI 未返回该素材判断；默认不排入时间线",inSec=0,outSec=0,duration=0,slot="demo",motion="快切卡点",transition="fade",soundEffectHint="",audioContentStatus=row.get("audioContentStatus"),qualitySignals=row.get("qualitySignals"),evidenceFrames=row.get("frames",[])))
    decisions=_normalize_structure(decisions, top_hook_ids=top_hooks)
    kept=[x for x in decisions if x.get("keep")]
    editorial_review=_review_edit_plan(asset_rows, kept, instruction)
    return {"ok":True,"analysisSource":"多模态关键帧 + 可用时本机 ASR","assets":asset_rows,"summary":str(data.get("summary") or ""),"structure":[str(x.get("slot") or "") for x in kept],"musicArc":str(data.get("musicArc") or ""),"shots":decisions,"editorialReview":editorial_review,"model":meta.get("model","")}


def diagnose(segments, instruction=""):
    by={str(x.get("slot")):x for x in segments}
    checks=[]
    hook=next((x for x in segments if x.get("hookMechanism") not in (None,"","none") or x.get("slot")=="hook"),{})
    hook_ok=bool(hook.get("clipId") and float(hook.get("duration") or 0)<=3.5)
    checks.append({"title":"前 3 秒注意力机制（Hook）","pass":hook_ok,"detail":"已标出注意力机制且时长合适" if hook_ok else "Hook 机制未证实或超过 3.5 秒；不能只凭槽位名判通过","suggestion":"用具体冲突、疑问、风险、利益或视觉异常解释为什么会停留","slot":"hook","field":"duration","value":"3"})
    pd=bool(by.get("pain",{}).get("clipId") and by.get("demo",{}).get("clipId"))
    checks.append({"title":"痛点到卖点衔接（语义，不是槽位凑齐）","pass":True,"detail":"该结构非必选；有痛点/卖点时由相邻镜头语义链接审查" if pd else "未配置；不自动补素材或判结构失败","suggestion":"只有后镜头明确回应前镜的问题时才算衔接"})
    demo=bool(by.get("demo",{}).get("clipId")); checks.append({"title":"卖点画面实证","pass":demo,"detail":"已选择实测或演示镜头" if demo else "卖点段缺少画面实证","suggestion":"选择产品特写、实测或对比镜头","slot":"demo"})
    scene=bool(by.get("scene",{}).get("clipId")); checks.append({"title":"使用场景与受众（可选）","pass":True,"detail":"已配置真实使用场景" if scene else "未配置场景；不因缺少可选槽位判定失败","suggestion":"若产品需要代入感，再补目标用户的真实使用场景","slot":"scene"})
    cta=by.get("cta",{}); cta_ok=bool(cta.get("clipId") and (cta.get("voiceover") or cta.get("subtitle")))
    checks.append({"title":"节奏与结尾 CTA","pass":cta_ok,"detail":"结尾素材与行动文案齐全" if cta_ok else "结尾素材或行动文案缺失","suggestion":"补充明确的点击、评论或购买指令","slot":"cta","field":"voiceover","value":"点击下方商品卡，立即了解"})
    joins_ok=all(bool(segments[i].get("linkFromPrevious") or segments[i-1].get("linkToNext")) for i in range(1,len(segments)))
    checks.append({"title":"逐镜叙事衔接","pass":joins_ok,"detail":"每处相邻镜头都有明确关联依据" if joins_ok else "至少一处相邻镜头没有说明为何接上；句子完整不能代替语义连接","suggestion":"写清问题→方案、主张→证据、对比→结论或场景→行动中的具体关系"})
    final=segments[-1] if segments else {}
    final_text=str(final.get("voiceover") or final.get("subtitle") or "")
    ending_status=str(final.get("endingStatus") or "uncertain")
    ending_ok=ending_status in ("closed","cta") or (str(final.get("slot") or "")=="cta" and bool(final_text))
    checks.append({"title":"结尾收束 / CTA","pass":ending_ok,"detail":"最后观点或行动已收束" if ending_ok else "句子可能完整，但最后一个观点或行动未确认收束","suggestion":"补完整结论或明确点击/购买/领取动作；不要只因有句号就判通过"})
    checks.append({"title":"句子完整 ≠ 叙事闭环","pass":True,"detail":"本项只提示风险；需要独立语义质检确认相邻镜头关系与声明证据","suggestion":"逐镜写明‘前镜提出什么，后镜回应什么’，功效/促销声明另列证据状态"})
    result={"ok":True,"checks":checks,"instruction":str(instruction)[:1000]}
    compact=[{"slot":x.get("slot"),"clipId":x.get("clipId"),"duration":x.get("duration"),"motion":x.get("motion"),"voiceover":x.get("voiceover"),"subtitle":x.get("subtitle")} for x in segments]
    prompt=("按抖音带货短视频剪辑导演标准，诊断钩子、痛点到卖点衔接、卖点实证、场景受众、节奏和 CTA。只基于输入，不臆测画面内容。返回纯 JSON：{\"summary\":\"总评\",\"advice\":[{\"slot\":\"hook|pain|demo|scene|cta\",\"suggestion\":\"具体可执行建议\",\"field\":\"duration|voiceover\",\"value\":\"采纳值\"}]}。剪辑要求："+str(instruction)[:800]+"\n轨道："+json.dumps(compact,ensure_ascii=False))
    prompt=prompt.replace("按抖音带货短视频剪辑导演标准，诊断钩子、痛点到卖点衔接、卖点实证、场景受众、节奏和 CTA。", "按精剪O规则审查注意力机制、逐镜语义衔接、结尾观点收束/CTA；句子完整不等于叙事闭环，声明证据单独审查。槽位可缺省或重复，不凑公式。")
    ok,raw,_=call_llm("你是短视频剪辑思维审片导演，只返回合法 JSON。",[{"type":"text","text":prompt}],prefer_text_model=True,timeout=35,temperature=.2,max_tokens=900)
    if ok:
        try:
            text=str(raw).strip(); start=text.find("{"); end=text.rfind("}")+1
            data=json.loads(text[start:end]); result["aiSummary"]=str(data.get("summary") or ""); result["aiSuggestions"]=[x for x in data.get("advice",[]) if isinstance(x,dict) and x.get("slot") in ("hook","pain","demo","scene","cta") and x.get("field") in ("duration","voiceover")][:8]
        except Exception: result["aiSummary"]="AI 诊断结果格式未能解析，已保留五项规则诊断。"
    else: result["aiSummary"]="AI 模型调用未成功，当前显示五项规则诊断。"
    return result


def save_to_remix_library(generation_id):
    """Explicitly save a rendered post-studio video to the curated remix library."""
    generation_id=str(generation_id or "").strip()
    item=store.get_item("generations",generation_id)
    if not item or item.get("kind")!="video":
        raise ValueError("精剪成片不存在")
    existing_id=str(item.get("savedRemixClipId") or "")
    if existing_id:
        existing=store.get_item("remix_clips",existing_id)
        if existing:
            return existing
    import re
    match=re.fullmatch(r"/api/post/file/([\w.-]+)/final\.mp4",str(item.get("url") or ""))
    if not match:
        raise ValueError("只支持精剪工作台生成的 MP4 保存到混剪素材库")
    edit_id=match.group(1)
    media=(OUT_DIR/edit_id/"final.mp4").resolve()
    if OUT_DIR.resolve() not in media.parents or not media.is_file():
        raise ValueError("精剪视频文件不存在")
    duration=_probe(media) or float(item.get("duration") or 0)
    clip_id="post_final_"+generation_id
    clip=store.upsert_item("remix_clips",{
        "id":clip_id,"title":str(item.get("tag") or "精剪成片"),"slot":"demo",
        "mediaPath":str(media),"mediaKind":"video","duration":round(duration,2),
        "sourceRef":generation_id,"tags":["用户精选","精剪成片"],
        "productId":str(item.get("productId") or ""),"savedAt":now_iso(),
    },prefix="clip")
    item["savedRemixClipId"]=clip["id"]
    store.upsert_item("generations",item,prefix="gen")
    return clip


def _say(text, wav, ffmpeg):
    say=shutil.which("say")
    if not say or not text.strip(): return 0.0
    from .voice_config import load_voice_profile, synthesize_speech
    aiff=wav.with_suffix(".aiff")
    try:
        ok,err=synthesize_speech(text,aiff,load_voice_profile())
        if not ok or not aiff.is_file(): p=run_process([say,"-r","210","-o",str(aiff),text],capture_output=True,text=True,timeout=90)
        if not aiff.is_file(): raise RuntimeError(err or "macOS 中文配音失败")
        p=run_process([ffmpeg,"-y","-i",str(aiff),"-ar","44100","-ac","2",str(wav)],capture_output=True,text=True,timeout=90)
        if p.returncode: raise RuntimeError(p.stderr[-500:] or "配音格式转换失败")
        return _probe(wav)
    finally: aiff.unlink(missing_ok=True)


def _make_jy_draft(name, root, segments, bgm, aspect):
    from .jianying_draft import DraftProject

    w,h=(1080,1920) if aspect=="9:16" else ((1920,1080) if aspect=="16:9" else (1080,1080))
    project=DraftProject(name,width=w,height=h,drafts_root=str(root),overwrite=True)
    project.ensure_track("video","视频轨")
    for track_name in ("人声轨","原声轨","音效轨","BGM轨"):
        project.ensure_track("audio",track_name)
    project.ensure_track("text","字幕轨")
    cursor=0.0
    for seg in segments:
        added=project.add_clip(str(seg["renderPath"]),"0s","%.3fs"%seg["duration"],target_start="%.3fs"%cursor,track_name="视频轨")
        if added is None: raise RuntimeError("剪映视频轨添加失败")
        if seg.get("voicePath"): project.add_media_safe(str(seg["voicePath"]),"%.3fs"%cursor,"%.3fs"%seg["duration"],track_name="人声轨")
        if seg.get("sourceAudioPath"): project.add_media_safe(str(seg["sourceAudioPath"]),"%.3fs"%cursor,"%.3fs"%seg["duration"],track_name="原声轨")
        if seg.get("soundPath"): project.add_media_safe(str(seg["soundPath"]),"%.3fs"%cursor,"2s",track_name="音效轨")
        text=str(seg.get("subtitle") or seg.get("voiceover") or "").strip()
        if text: project.add_text_simple(text,"%.3fs"%cursor,"%.3fs"%seg["duration"],"字幕轨")
        cursor+=seg["duration"]
    if bgm: project.add_media_safe(str(bgm),"0s","%.3fs"%cursor,track_name="BGM轨")
    return project.save()


def render(payload):
    if not FFMPEG: raise RuntimeError("FFmpeg 未安装")
    aspect=str(payload.get("aspect") or "9:16")
    if aspect not in ("9:16","16:9","1:1"): raise ValueError("画幅仅支持 9:16 / 16:9 / 1:1")
    assets=_assets(); rows=payload.get("segments") or []
    if not rows: raise ValueError("精剪轨为空")
    edit_id=make_id("post"); out=OUT_DIR/edit_id; work=out/"work"; work.mkdir(parents=True)
    w,h=(1080,1920) if aspect=="9:16" else ((1920,1080) if aspect=="16:9" else (1080,1080))
    segments=[]; srt=[]; concat=[]; cursor=0.0
    try:
        for i,row in enumerate(rows,1):
            slot=str(row.get("slot") or "demo"); item=assets.get(str(row.get("clipId") or ""))
            if not item: raise ValueError("第 %d 段没有有效素材"%i)
            src=_path(item); image=(item.get("mediaKind") or item.get("kind"))=="image"
            start=max(0,float(row.get("inSec") or 0)); end=max(0,float(row.get("outSec") or 0)); wanted=max(.5,min(30,float(row.get("duration") or 3)))
            src_total=0 if image else _probe(src)
            if src_total and start>=src_total: raise ValueError("第 %d 段入点超出素材时长"%i)
            if src_total and end>src_total+.05: raise ValueError("第 %d 段出点超出素材时长"%i)
            use_tts=bool(payload.get("useTts"))
            if not use_tts and not image and src_total and end > start:
                end = _snap_out_to_pause(src, start, end, src_total)
            source_len=max(.1,end-start) if end>start else ((min(30,src_total-start) if (not use_tts and src_total) else (min(wanted,src_total-start) if src_total else wanted)))
            voice_text=str(row.get("voiceover") or "").strip(); voice_path=work/("voice_%03d.wav"%i)
            voice_duration=_say(voice_text,voice_path,FFMPEG) if use_tts and voice_text else 0
            # 原声模式下严格对齐真实说话片段时长，既不截短也不拉长补静帧
            duration=min(30,max(wanted,voice_duration+.15) if voice_duration else (source_len if (not use_tts and not image and src_total) else wanted))
            motion=str(row.get("motion") or "快切卡点"); zoom={"急推强调":1.08,"慢动作特写":1.04,"平稳推拉":1.03}.get(motion,1.02)
            speed=duration/source_len
            vf="scale=%d:%d:force_original_aspect_ratio=increase,crop=%d:%d,scale=trunc(iw*%.3f/2)*2:trunc(ih*%.3f/2)*2,crop=%d:%d,setsar=1,fps=30,setpts=(PTS-STARTPTS)*%.6f,tpad=stop_mode=clone:stop_duration=%.3f,trim=duration=%.3f"%(w,h,w,h,zoom,zoom,w,h,speed,duration,duration)
            seg_path=work/("segment_%03d.mp4"%i); cmd=[FFMPEG,"-y"]
            if image: cmd += ["-loop","1","-t","%.3f"%source_len,"-i",str(src)]
            else: cmd += ["-ss","%.3f"%start,"-i",str(src)]
            if image: cmd += ["-t","%.3f"%duration]
            else: cmd += ["-t","%.3f"%duration]
            cmd += ["-vf",vf,"-an","-c:v","libx264","-preset","veryfast","-pix_fmt","yuv420p","-r","30","-movflags","+faststart",str(seg_path)]
            proc=run_process(cmd,capture_output=True,text=True,timeout=300)
            if proc.returncode or not seg_path.is_file(): raise RuntimeError("第 %d 段渲染失败：%s"%(i,proc.stderr[-900:]))
            source_audio=None
            if not image and _has_audio(src) and motion!="静音停顿":
                source_audio=work/("source_audio_%03d.m4a"%i)
                from .edit_media import atempo_chain
                # 原声是主音轨，不做重复衰减；变速用 atempo 对齐画面，结尾极短淡出避免硬切爆音
                audio_proc=run_process([FFMPEG,"-y","-ss","%.3f"%start,"-i",str(src),"-t","%.3f"%duration,"-map","0:a:0","-af",atempo_chain(source_len/duration)+",apad,atrim=duration=%.3f,afade=t=out:st=%.3f:d=0.04"%(duration,max(0,duration-0.04)),"-c:a","aac","-b:a","128k",str(source_audio)],capture_output=True,text=True,timeout=120)
                if audio_proc.returncode or not source_audio.is_file(): source_audio=None
            fx_path=None
            fx_id=str(row.get("soundEffect") or "")
            if fx_id:
                fx_item=assets.get(fx_id)
                if not fx_item: raise ValueError("第 %d 段音效素材不存在"%i)
                fx_path=_path(fx_item)
                if (fx_item.get("mediaKind") or fx_item.get("kind"))!="audio": raise ValueError("第 %d 段音效素材必须是音频"%i)
            seg={"slot":slot,"clipId":item["id"],"renderPath":seg_path,"voicePath":voice_path if voice_path.is_file() else None,"sourceAudioPath":source_audio,"soundPath":fx_path,"duration":duration,"timelineStart":cursor,"inSec":start,"outSec":end,"motion":motion,"voiceover":voice_text,"subtitle":str(row.get("subtitle") or ""),"soundEffect":fx_id}
            caption=seg["subtitle"] or voice_text
            if caption: srt.append("%d\n%s --> %s\n%s\n"%(len(srt)+1,_srt_time(cursor),_srt_time(cursor+duration),caption))
            segments.append(seg); concat.append(seg_path); cursor+=duration
        if not segments: raise ValueError("至少为一个剪辑段选择有效素材")
        target_duration=float(payload.get("targetDuration") or 0)
        _validate_target_duration(cursor,target_duration,10.0)
        listing=work/"concat.txt"; listing.write_text("".join("file '%s'\n"%str(x).replace("'","'\\''") for x in concat),encoding="utf-8")
        video=out/"video_track.mp4"
        transition=str(payload.get("transition") or "fade")
        plan=_transition_plan(segments, transition)
        all_hard=all(d<=HARD_CUT_DURATION for _,d in plan)
        merged=None
        if len(concat)>=2 and not all_hard:
            try:
                cmd=[FFMPEG,"-y"]
                for s in concat: cmd += ["-i",str(s)]
                filters=[]
                # xfade consumes d seconds at each join; tpad holds the outgoing
                # frame so the planned total duration stays exact. Each join uses
                # its own duration so a hard cut (tiny d) cannot stretch the timeline.
                filters.append("[0:v]tpad=stop_mode=clone:stop_duration=%.3f[p0]"%plan[0][1])
                last="p0"
                for i in range(1,len(concat)):
                    xfade_t,xfade_d=plan[i-1]
                    offset=max(0.1,sum(float(s["duration"]) for s in segments[:i]))
                    label="x%d"%i
                    filters.append("[%s][%d:v]xfade=transition=%s:duration=%.3f:offset=%.3f[%s]"%(last,i,xfade_t,xfade_d,offset,label))
                    last=label
                    if i < len(concat)-1:
                        padded="p%d"%i
                        filters.append("[%s]tpad=stop_mode=clone:stop_duration=%.3f[%s]"%(last,plan[i][1],padded))
                        last=padded
                cmd += ["-filter_complex",";".join(filters),"-map","[%s]"%last,"-c:v","libx264","-preset","veryfast","-pix_fmt","yuv420p","-r","30","-an",str(work/"xfade.mp4")]
                xr=run_process(cmd,capture_output=True,text=True,timeout=600)
                if xr.returncode==0 and (work/"xfade.mp4").is_file(): merged=work/"xfade.mp4"
            except Exception:
                merged=None
        if merged is None:
            proc=run_process([FFMPEG,"-y","-f","concat","-safe","0","-i",str(listing),"-c:v","libx264","-preset","veryfast","-pix_fmt","yuv420p","-r","30","-an",str(video)],capture_output=True,text=True,timeout=600)
            if proc.returncode: raise RuntimeError("视频轨合并失败："+proc.stderr[-900:])
        else:
            shutil.copyfile(merged, video)
        # ASS 动态高亮字幕 + 顶部花字烧录（时间码与精剪时间轴一致）
        ass=_build_ass(work, segments, str(payload.get("titleText") or ""))
        if ass:
            try:
                br=run_process([FFMPEG,"-y","-i",str(video),"-vf","ass=%s"%_filter_path(ass),"-c:v","libx264","-preset","veryfast","-pix_fmt","yuv420p","-an",str(work/"burned.mp4")],capture_output=True,text=True,timeout=600)
                if br.returncode==0 and (work/"burned.mp4").is_file(): shutil.copyfile(work/"burned.mp4", video)
            except Exception:
                pass
        bgm=None
        if payload.get("useBgm") and payload.get("bgmId"):
            bgm_item=assets.get(str(payload["bgmId"]))
            if not bgm_item: raise ValueError("所选背景音乐不存在")
            bgm=_path(bgm_item)
            if bgm.suffix.lower() in (".mp4",".mov",".m4v"): raise ValueError("背景音乐需选择音频素材")
        audio_tracks=[]
        for seg in segments:
            has_tts=bool(seg.get("voicePath"))
            if has_tts: audio_tracks.append((seg["voicePath"],seg["timelineStart"],1.0))
            if seg.get("sourceAudioPath"): audio_tracks.append((seg["sourceAudioPath"],seg["timelineStart"],0.22 if has_tts else 0.9))
            if seg.get("soundPath"): audio_tracks.append((seg["soundPath"],seg["timelineStart"],0.75))
        audio=out/"audio_mix.m4a"; acmd=[FFMPEG,"-y"]; filters=[]; labels=[]
        # 相邻段原声做 60ms 交叉淡化：后段提前 60ms 开始 + 首尾渐变，消除切点音量突变
        XF=0.06
        seg_sources=[(seg["timelineStart"],seg["duration"],seg.get("sourceAudioPath")) for seg in segments]
        for idx,(path,offset,volume) in enumerate(audio_tracks):
            acmd += ["-i",str(path)]; delay=int(offset*1000)
            # 判断该音轨是否为原声且无 TTS、且不是最后一段 → 做交叉淡化
            is_src=any(p and str(p)==str(path) for _,_,p in seg_sources)
            xf=is_src and not payload.get("useTts") and idx < len(audio_tracks)-1
            if xf:
                dur=next((d for s,d,p in seg_sources if p and str(p)==str(path)),3.0)
                fi=min(XF,dur/3); fo=min(XF,dur/3)
                filters.append("[%d:a]volume=%.3f,afade=t=in:st=0:d=%.3f,afade=t=out:st=%.3f:d=%.3f,adelay=%d|%d,apad,atrim=duration=%.3f[v%d]"%(idx,volume,fi,max(0,dur-fo),fo,delay,delay,cursor,idx))
            else:
                filters.append("[%d:a]volume=%.3f,adelay=%d|%d,apad,atrim=duration=%.3f[v%d]"%(idx,volume,delay,delay,cursor,idx))
            labels.append("[v%d]"%idx)
        if bgm and not labels:
            idx=len(audio_tracks); acmd += ["-stream_loop","-1","-i",str(bgm)]
            filters.append("[%d:a]volume=0.22,atrim=duration=%.3f,loudnorm=I=-14:TP=-1.5:LRA=11[aout]"%(idx,cursor))
            acmd += ["-filter_complex",";".join(filters),"-map","[aout]"]
        elif bgm and labels:
            idx=len(audio_tracks); acmd += ["-stream_loop","-1","-i",str(bgm)]
            filters.append("%samix=inputs=%d:duration=longest:normalize=0[vmix]"%("".join(labels),len(labels)))
            filters.append("[vmix]asplit=2[vmain][vmkey]")
            filters.append("[%d:a]volume=0.22,atrim=duration=%.3f,asplit=2[bgmain][bgkey]"%(idx,cursor))
            filters.append("[bgkey][vmkey]sidechaincompress=threshold=0.03:ratio=8:attack=20:release=300[bgduck]")
            filters.append("[vmain][bgduck]amix=inputs=2:duration=first:normalize=0,loudnorm=I=-14:TP=-1.5:LRA=11[aout]")
            acmd += ["-filter_complex",";".join(filters),"-map","[aout]"]
        elif labels:
            expr=";".join(filters+["%samix=inputs=%d:duration=longest:normalize=0,loudnorm=I=-14:TP=-1.5:LRA=11[aout]"%("".join(labels),len(labels))])
            acmd += ["-filter_complex",expr,"-map","[aout]"]
        else:
            acmd += ["-f","lavfi","-t","%.3f"%cursor,"-i","anullsrc=r=44100:cl=stereo","-map","0:a"]
        acmd += ["-c:a","aac","-b:a","192k","-t","%.3f"%cursor,str(audio)]
        proc=run_process(acmd,capture_output=True,text=True,timeout=300)
        if proc.returncode: raise RuntimeError("人声/BGM 轨合成失败："+proc.stderr[-900:])
        mp4=out/"final.mp4"; proc=run_process([FFMPEG,"-y","-i",str(video),"-i",str(audio),"-map","0:v:0","-map","1:a:0","-c:v","copy","-c:a","aac","-movflags","+faststart",str(mp4)],capture_output=True,text=True,timeout=300)
        if proc.returncode: raise RuntimeError("精剪成片封装失败："+proc.stderr[-900:])
        measured_duration=_probe(mp4) or cursor
        _validate_target_duration(measured_duration,target_duration,10.0)
        srt_path=out/"subtitles.srt"; srt_path.write_text("\n".join(srt),encoding="utf-8")
        draft_root=out/"jianying"; draft_result=_make_jy_draft("精剪_"+edit_id,draft_root,segments,bgm,aspect)
        draft_dir=Path(str(draft_result.get("draft_path") or "")); draft_files=sorted(x.name for x in draft_dir.glob("*.json")) if draft_dir.is_dir() else []
        draft_zip=out/"jianying_draft.zip"
        from .draft_package import package_draft
        package_draft(draft_dir, draft_zip)
        draft_files=sorted(x.name for x in draft_dir.glob("*.json"))
        manifest={"id":edit_id,"name":"精剪与后期","duration":round(cursor,2),"draftDir":str(draft_dir),"draftFiles":draft_files,"tracks":["视频轨","人声轨","原声轨","音效轨","BGM轨","字幕轨"],"createdAt":now_iso(),"segments":rows,"instruction":str(payload.get("instruction") or "")}
        (out/"manifest.json").write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding="utf-8")
        rec=store.upsert_item("generations",{"kind":"video","tag":"精剪成片","url":"/api/post/file/%s/final.mp4"%edit_id,"srtUrl":"/api/post/file/%s/subtitles.srt"%edit_id,"draftUrl":"/api/post/file/%s/jianying_draft.zip"%edit_id,"trackUrls":{"video":"/api/post/file/%s/video_track.mp4"%edit_id,"audio":"/api/post/file/%s/audio_mix.m4a"%edit_id},"draftDir":str(draft_dir),"duration":round(measured_duration,2),"targetDuration":round(target_duration,2) if target_duration else 0,"productId":str(payload.get("productId") or ""),"aspect":aspect,"sourceRef":"post_timeline","model":"FFmpeg + JianYing Editor","segments":len(segments),"createdAt":now_iso()},prefix="gen")
        from .cloud_vault import archive_generated_asset
        cloud_asset=archive_generated_asset(mp4,"AI精剪 · "+edit_id,"AI精剪",str(payload.get("storageTarget") or "local"),str(payload.get("accountId") or ""),str(payload.get("videoCategory") or "其他"),str(payload.get("aiTag") or "实拍+AI穿插"),str(payload.get("topicTag") or payload.get("instruction") or "")[:240],"/api/post/file/%s/final.mp4"%edit_id,"/api/post/file/%s/final.mp4"%edit_id,cursor)
        rec["cloudAssetId"]=cloud_asset["id"];store.upsert_item("generations",rec,prefix="gen")
        from .object_storage import publish_generated
        published=publish_generated(mp4,rec['url'])
        if published.get('cloudUrl') or published.get('storageWarning'):
            rec.update(published);rec=store.upsert_item('generations',rec,prefix='gen')
        shutil.rmtree(work,ignore_errors=True); return rec
    except Exception:
        shutil.rmtree(work,ignore_errors=True); raise
