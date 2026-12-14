"""本地混剪片段池与异步 FFmpeg 批量出片。"""
from __future__ import annotations
import itertools
import base64
import json
import random
import re
import shutil
import subprocess
import sys
import threading
import time
import uuid
import zipfile
from pathlib import Path

from .ai_client import call_llm

from .config import CLOUD_VAULT_DIR, DATA_DIR, GENERATED_IMAGES_DIR, GENERATED_VIDEOS_DIR
from .cloud_vault import QIANCHUAN_DATA_DIR
from .rea_adapter import load_raw_breakdown, resolve_safe_asset
from .store import make_id, now_iso, store

OUT_DIR = DATA_DIR / "remix_outputs"
OUT_DIR.mkdir(parents=True, exist_ok=True)
FFMPEG = next((p for p in ("/Users/a11/b/bin/ffmpeg", shutil.which("ffmpeg")) if p and Path(p).is_file()), "")
JY_ROOT = Path("/Users/a11/.codex/skills/jianying-editor-skill")
SLOTS = {"hook", "pain", "demo", "scene", "contrast", "cta"}
SLOT_LABELS = {"hook": "钩子", "pain": "痛点", "demo": "核心卖点", "scene": "使用场景", "contrast": "对比背书", "cta": "结尾"}
_LOCK = threading.Lock()

def _media_path(value: str) -> Path:
    p = Path(value).expanduser().resolve()
    roots = [CLOUD_VAULT_DIR.resolve(), GENERATED_IMAGES_DIR.resolve(), GENERATED_VIDEOS_DIR.resolve(), OUT_DIR.resolve(), QIANCHUAN_DATA_DIR.resolve()]
    if not any(p == root or root in p.parents for root in roots) or not p.is_file():
        raise ValueError("素材路径不存在或不在媒体库中")
    return p

def list_clips(slot: str = "") -> list[dict]:
    clips = store.list_items("remix_clips")
    return [c for c in clips if not slot or c.get("slot") == slot]

def import_job(job_id: str, slot_hint: str = "") -> list[dict]:
    bd = load_raw_breakdown(job_id)
    if not bd: raise ValueError("拆片 breakdown.json 不存在")
    src = bd.get("source") or {}
    video = resolve_safe_asset(job_id, str(src.get("filename") or src.get("file") or ""))
    if not video:
        # rea-video 的 source.path 指向 jobs/<id>/ 根目录，而拆解资产位于 out/。
        jobs_root = Path(str(store.get_settings().get("reaJobsDir") or "")).expanduser().resolve()
        job_root = (jobs_root / job_id).resolve()
        candidate = Path(str(src.get("path") or "")).expanduser().resolve()
        if job_root in candidate.parents and candidate.is_file(): video = candidate
    if not video: raise ValueError("拆片源视频不存在")
    shots = bd.get("shots") or []
    result = []
    for i, shot in enumerate(shots, 1):
        base = shot.get("base") or {}
        start = float(shot.get("start") or base.get("start") or 0)
        end = float(shot.get("end") or base.get("end") or start + float(shot.get("duration") or 1))
        if end <= start: continue
        slot = slot_hint if slot_hint in SLOTS else str(shot.get("remixSlot") or "")
        if slot not in SLOTS: slot = _clip_slot(str(shot.get("title") or ""), i - 1)
        if slot_hint in SLOTS: slot = slot_hint
        if slot not in SLOTS: slot = "demo"
        out = OUT_DIR / "clips" / job_id
        out.mkdir(parents=True, exist_ok=True)
        target = out / ("shot_%03d.mp4" % i)
        cmd = [FFMPEG, "-y", "-ss", str(start), "-i", str(video), "-t", str(end-start), "-an", "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p", str(target)]
        if not FFMPEG: raise RuntimeError("FFmpeg 未安装")
        run = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
        if run.returncode: raise RuntimeError(run.stderr[-1200:])
        result.append(store.upsert_item("remix_clips", {"title": str(shot.get("title") or "%s 镜头 %d" % (job_id, i)), "slot": slot, "mediaPath": str(target), "mediaKind": "video", "duration": round(end-start, 2), "sourceRef": job_id, "tags": [], "start": start, "end": end}, prefix="clip"))
    return result

def import_cloud(ids: list[str], slot: str) -> list[dict]:
    if slot and slot not in SLOTS: raise ValueError("无效槽位")
    assets = {x["id"]: x for x in store.list_items("cloud_assets")}
    assets.update({x["id"]: x for x in store.list_items("generations")})
    out = []
    for asset_id in ids:
        a = assets.get(str(asset_id))
        if not a: continue
        url = str(a.get("downloadUrl") or a.get("previewUrl") or a.get("url") or "")
        name = url.rsplit("/", 1)[-1]
        roots = [CLOUD_VAULT_DIR, GENERATED_IMAGES_DIR, GENERATED_VIDEOS_DIR]
        path = next((root / name for root in roots if (root / name).is_file()), None)
        if not path:
            qc = re.fullmatch(r"/api/cloud/qc-media/([\w-]+)/v\.mp4", url)
            if qc:
                candidate = (QIANCHUAN_DATA_DIR / "frames" / qc.group(1) / "v.mp4").resolve()
                if QIANCHUAN_DATA_DIR.resolve() in candidate.parents and candidate.is_file(): path = candidate
        if not path: continue
        kind = a.get("mediaKind") or a.get("kind") or ("image" if path.suffix.lower() in (".png",".jpg",".jpeg",".webp") else "video")
        if kind == "video":
            out.extend(import_cloud_video(str(asset_id), slot))
            continue
        target_slot = slot or _clip_slot(str(a.get("title") or name))
        out.append(store.upsert_item("remix_clips", {"title": a.get("title") or a.get("tag") or name, "slot": target_slot, "mediaPath": str(path), "mediaKind": kind, "duration": float(a.get("duration") or 4), "sourceRef": asset_id, "tags": ["素材库导入"]}, prefix="clip"))
    return out


def _scene_timestamps(path: Path) -> list[float]:
    if not FFMPEG:
        raise RuntimeError("FFmpeg 未安装")
    proc = subprocess.run(
        [FFMPEG, "-hide_banner", "-i", str(path), "-vf", "select='gt(scene,0.28)',showinfo", "-an", "-f", "null", "-"],
        capture_output=True, text=True, timeout=240,
    )
    times = []
    for match in re.finditer(r"pts_time:([0-9.]+).*?scene:\s*([0-9.]+)", proc.stderr):
        try:
            value, score = float(match.group(1)), float(match.group(2))
            if score >= 0.28:
                times.append(value)
        except ValueError:
            continue
    return times


def _clip_slot(title: str, index: int = 0) -> str:
    text = title.lower()
    patterns = [
        ("cta", ("下单", "购买", "点击", "小黄车", "优惠", "领券", "带走", "限时", "立即", "链接")),
        ("contrast", ("对比", "之前", "现在", "效果", "背书", "认证", "实验", "测试")),
        ("pain", ("问题", "痛点", "烦恼", "困扰", "担心", "难", "油污", "异味", "浪费", "旧")),
        ("demo", ("功能", "卖点", "演示", "实测", "展示", "打开", "使用", "产品", "材料")),
        ("scene", ("厨房", "家庭", "办公", "场景", "日常", "旅行", "客厅", "外出")),
        ("hook", ("开场", "钩子", "惊讶", "反转", "居然", "竟然", "注意", "千万")),
    ]
    for slot, words in patterns:
        if any(word in text for word in words):
            return slot
    return ("hook", "pain", "demo", "scene", "contrast", "cta")[index % 6]


def _classify_slots(paths: list[Path], title: str) -> dict[int, str]:
    prompt = '按画面内容为按序分镜截图标注一个槽位，返回纯 JSON：{"slots":[{"index":1,"slot":"hook|pain|demo|scene|contrast|cta"}]}。hook吸睛开头，pain痛点场景，demo卖点实测，scene使用场景，contrast对比背书，cta促单收口。源视频标题：' + title
    parts = [{"type": "text", "text": prompt}]
    for i, path in enumerate(paths, 1):
        frame = path.with_suffix(".jpg")
        proc = subprocess.run([FFMPEG, "-y", "-i", str(path), "-frames:v", "1", "-vf", "scale=512:-2", "-q:v", "8", str(frame)], capture_output=True, text=True, timeout=30)
        if proc.returncode or not frame.is_file():
            continue
        parts.append({"type": "text", "text": "分镜序号 " + str(i)})
        parts.append({"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(frame.read_bytes()).decode("ascii")}})
    if len(parts) == 1:
        return {}
    ok, raw, _ = call_llm("你是短视频投流剪辑师，只根据画面分类。仅返回 JSON。", parts, prefer_text_model=True, timeout=90, temperature=0.1, max_tokens=1200)
    if not ok:
        return {}
    try:
        marker = chr(96) * 3
        payload = str(raw).strip().removeprefix(marker + "json").removesuffix(marker).strip()
        parsed = json.loads(payload[payload.find("{"):payload.rfind("}") + 1])
        return {int(row["index"]): str(row["slot"]) for row in parsed.get("slots", []) if int(row.get("index") or 0) > 0 and row.get("slot") in SLOTS}
    except Exception:
        return {}


def import_cloud_video(asset_id: str, slot_hint: str = "") -> list[dict]:
    assets = {x["id"]: x for x in store.list_items("cloud_assets")}
    assets.update({x["id"]: x for x in store.list_items("generations")})
    asset = assets.get(str(asset_id))
    if not asset:
        raise ValueError("素材库视频不存在")
    url = str(asset.get("downloadUrl") or asset.get("previewUrl") or "")
    name = url.rsplit("/", 1)[-1]
    candidates = [CLOUD_VAULT_DIR / name, GENERATED_VIDEOS_DIR / name]
    if name:
        candidates.append(GENERATED_IMAGES_DIR / name)
    qc = re.fullmatch(r"/api/cloud/qc-media/([\w-]+)/v\.mp4", url)
    if qc:
        candidates.append(QIANCHUAN_DATA_DIR / "frames" / qc.group(1) / "v.mp4")
    source = next((p.resolve() for p in candidates if p.is_file()), None)
    if not source:
        raise ValueError("该素材没有可读的本地 MP4 文件")
    try:
        ffprobe = next((p for p in ("/Users/a11/b/bin/ffprobe", shutil.which("ffprobe")) if p and Path(p).is_file()), "")
        if not ffprobe: raise RuntimeError("FFprobe 未安装")
        probe = subprocess.run(
            [ffprobe, "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(source)],
            capture_output=True, text=True, timeout=12, check=True,
        )
        total = float(probe.stdout.strip())
    except Exception:
        total = float(asset.get("duration") or 0)
    if total <= 0:
        raise ValueError("无法读取素材时长")
    cuts = sorted(set([0.0] + [t for t in _scene_timestamps(source) if 0.7 <= t < total] + [total]))
    refined = [cuts[0]]
    for stop in cuts[1:]:
        while stop - refined[-1] > 12:
            refined.append(refined[-1] + 12)
        refined.append(stop)
    result = []
    title = str(asset.get("title") or source.stem)
    for index, (start, end) in enumerate(zip(refined, refined[1:]), 1):
        if end - start < 0.45:
            continue
        slot = slot_hint if slot_hint in SLOTS else _clip_slot(title, index - 1)
        target_dir = OUT_DIR / "clips" / str(asset_id)
        target_dir.mkdir(parents=True, exist_ok=True)
        target = target_dir / f"scene_{index:03d}.mp4"
        proc = subprocess.run(
            [FFMPEG, "-y", "-ss", f"{start:.3f}", "-i", str(source), "-t", f"{end-start:.3f}", "-map", "0:v:0", "-map", "0:a?", "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", str(target)],
            capture_output=True, text=True, timeout=240,
        )
        if proc.returncode:
            raise RuntimeError(proc.stderr[-1000:])
        result.append(store.upsert_item("remix_clips", {
            "title": f"{title} · 分镜 {index:02d}", "slot": slot, "mediaPath": str(target), "mediaKind": "video",
            "duration": round(end-start, 2), "sourceRef": str(asset_id), "tags": ["自动分镜", "场景切点"], "start": start, "end": end,
        }, prefix="clip"))
    if not slot_hint:
        labels = _classify_slots([Path(item["mediaPath"]) for item in result], title)
        if labels:
            result = [store.upsert_item("remix_clips", dict(item, slot=labels.get(i, item["slot"]), tags=["自动分镜", "画面AI分类"]), prefix="clip") for i, item in enumerate(result, 1)]
    return result

def _srt_time(s: float) -> str:
    ms = int(max(0, s)*1000); h, ms = divmod(ms, 3600000); m, ms = divmod(ms, 60000); sec, ms = divmod(ms,1000)
    return f"{h:02d}:{m:02d}:{sec:02d},{ms:03d}"

def _draft(batch: str, idx: int, picks: list[dict], aspect: str) -> dict:
    return {"id": str(uuid.uuid4()).upper(), "name": f"混剪 {idx:03d}", "canvas": {"width": 1080, "height": 1920} if aspect == "9:16" else {"width":1920,"height":1080}, "tracks": [{"type": "video", "segments": [{"material_id": c["id"], "source": c["mediaPath"], "duration": c["duration"]} for c in picks]}], "materials": [{"id":c["id"],"path":c["mediaPath"]} for c in picks], "batch_id": batch}


def _build_editable_draft(out: Path, idx: int, segment_paths: list[Path], durations: list[float], aspect: str) -> Path:
    scripts = JY_ROOT / "scripts"
    if not (scripts / "jy_wrapper.py").is_file():
        raise RuntimeError("剪映草稿引擎未安装：" + str(scripts))
    if str(scripts) not in sys.path:
        sys.path.insert(0, str(scripts))
    from jy_wrapper import JyProject
    width, height = (1080, 1920) if aspect == "9:16" else ((1920, 1080) if aspect == "16:9" else (1080, 1080))
    draft_root = out / ("draft_work_%03d" % idx)
    project = JyProject("混剪_%03d" % idx, width=width, height=height, drafts_root=str(draft_root), overwrite=True)
    for path, duration in zip(segment_paths, durations):
        project.add_clip(str(path), 0, "%.3fs" % duration, "视频轨")
    saved = project.save()
    draft_dir = Path(str(saved.get("draft_path") or ""))
    if not draft_dir.is_dir():
        raise RuntimeError("剪映草稿保存路径未生成")
    package = out / ("v_%03d_jianying_draft.zip" % idx)
    with zipfile.ZipFile(package, "w", zipfile.ZIP_DEFLATED) as archive:
        for file in draft_dir.rglob("*"):
            if file.is_file():
                archive.write(file, file.relative_to(draft_dir.parent))
    shutil.rmtree(draft_root, ignore_errors=True)
    return package

def _render_one(out: Path, idx: int, picks: list[dict], payload: dict) -> dict:
    work = out / (".work_%03d" % idx); work.mkdir()
    w,h = (1080,1920) if payload.get("aspect","9:16") == "9:16" else (1920,1080)
    concat=[]; concat_durations=[]; srt=[]; elapsed=0.0; voice = payload.get("voiceoverPool") or []
    for n,c in enumerate(picks):
        src=_media_path(c["mediaPath"]); dur=max(0.5,min(float(c.get("duration") or 3),15))
        seg=work/("seg_%02d.mp4"%n); args=[FFMPEG,"-y"]
        if c.get("mediaKind")=="image": args += ["-loop","1","-t",str(dur)]
        args += ["-i",str(src)]
        dedup = payload.get("dedupLevel", False)
        scale=random.uniform(1.02,1.06) if dedup in (True,"light","standard") else 1.0
        speed=random.uniform(.98,1.02) if dedup in (True,"light","standard") else 1.0
        bright=random.uniform(-0.02,0.02) if dedup in (True,"standard") else 0.0
        sat=random.uniform(0.98,1.02) if dedup in (True,"standard") else 1.0
        vf=f"scale={int(w*scale)}:{int(h*scale)}:force_original_aspect_ratio=increase,crop={w}:{h},eq=brightness={bright:.4f}:saturation={sat:.4f},setpts=(PTS-STARTPTS)/{speed:.4f},tpad=stop_mode=clone:stop_duration={dur},fps=30,setsar=1"
        text=str(voice[n%len(voice)] if voice else c.get("title") or "").strip()
        tts=bool(payload.get("useTts") and text and shutil.which("say"))
        if tts:
            aiff=work/("voice_%02d.aiff"%n)
            spoken=subprocess.run([shutil.which("say"),"-v","Ting","-o",str(aiff),text],capture_output=True,text=True,timeout=60)
            if spoken.returncode: raise RuntimeError(spoken.stderr[-500:] or "macOS say 配音失败")
            cmd=args+["-i",str(aiff),"-t",str(dur),"-vf",vf,"-af",f"apad,atrim=duration={dur}","-map","0:v:0","-map","1:a:0","-c:a","aac","-b:a","128k","-c:v","libx264","-preset","veryfast","-pix_fmt","yuv420p","-r","30",str(seg)]
        else:
            cmd=args+["-f","lavfi","-t",str(dur),"-i","anullsrc=r=44100:cl=stereo","-t",str(dur),"-vf",vf,"-map","0:v:0","-map","1:a:0","-c:a","aac","-b:a","128k","-c:v","libx264","-preset","veryfast","-pix_fmt","yuv420p","-r","30",str(seg)]
        r=subprocess.run(cmd,capture_output=True,text=True,timeout=240)
        if r.returncode: raise RuntimeError(r.stderr[-1200:])
        concat.append(seg)
        concat_durations.append(dur)
        if text: srt.extend([str(len(srt)//4+1),f"{_srt_time(elapsed)} --> {_srt_time(elapsed+dur)}",text,""])
        elapsed += dur/speed
    listing=work/"concat.txt"; listing.write_text("".join("file '%s'\n"%str(p).replace("'","'\\'") for p in concat),encoding="utf-8")
    mp4=out/("v_%03d.mp4"%idx)
    r=subprocess.run([FFMPEG,"-y","-f","concat","-safe","0","-i",str(listing),"-c:v","libx264","-preset","veryfast","-pix_fmt","yuv420p","-r","30","-c:a","aac","-b:a","128k","-movflags","+faststart",str(mp4)],capture_output=True,text=True,timeout=600)
    if r.returncode: raise RuntimeError(r.stderr[-1200:])
    srt_path=out/("v_%03d_subtitles.srt"%idx); srt_path.write_text("\n".join(srt),encoding="utf-8")
    draft=_build_editable_draft(out,idx,concat,concat_durations,payload.get("aspect","9:16"))
    shutil.rmtree(work,ignore_errors=True)
    return {"index":idx,"mp4":mp4.name,"srt":srt_path.name,"draft":draft.name,"duration":round(elapsed,2)}

def _run_batch(batch: str, payload: dict, combinations: list[list[dict]]) -> None:
    out=OUT_DIR/batch; out.mkdir(parents=True,exist_ok=True); state={"id":batch,"name":payload.get("name") or "筷子混剪","status":"running","done":0,"total":len(combinations),"items":[],"createdAt":now_iso()}
    with _LOCK: store.upsert_item("remix_batches",state,prefix="remix")
    for i,picks in enumerate(combinations,1):
        try: state["items"].append(_render_one(out,i,picks,payload)); state["done"]+=1
        except Exception as exc: state.setdefault("errors",[]).append({"index":i,"error":str(exc)})
        state["updatedAt"]=now_iso()
        with _LOCK: store.upsert_item("remix_batches",state,prefix="remix")
    state["status"]="done" if state["done"]==state["total"] else "partial"
    with _LOCK: store.upsert_item("remix_batches",state,prefix="remix")

def generate(payload: dict) -> dict:
    if not FFMPEG: raise RuntimeError("FFmpeg 未安装")
    order=[s for s in payload.get("slotsOrder") or list(SLOTS) if s in SLOTS]
    mapping=payload.get("slotClipIds") or {}; pools=[]
    for slot in order:
        ids=mapping.get(slot) or []
        if ids: pools.append([c for c in list_clips(slot) if c["id"] in ids])
    if not pools or any(not p for p in pools): raise ValueError("每个启用槽位至少选择一个片段")
    combos=list(itertools.product(*pools)); random.shuffle(combos); unique=[]; seen=set()
    for combo in combos:
        sig=tuple(c["id"] for c in combo)
        if sig not in seen: seen.add(sig); unique.append(list(combo))
    count=max(1,min(100,int(payload.get("count") or 5)))
    if len(unique)<count: raise ValueError(f"不重复的镜头组合只有 {len(unique)} 条，请增加候选片段或减少产出条数")
    batch=make_id("remix"); threading.Thread(target=_run_batch,args=(batch,payload,unique[:count]),daemon=True).start()
    return {"ok":True,"batchId":batch,"total":count}

def batches() -> list[dict]: return store.list_items("remix_batches")
