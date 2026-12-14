"""五段式精剪渲染、SRT 与可编辑剪映分轨草稿。"""
from __future__ import annotations
import json
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path
from .cloud_vault import QIANCHUAN_DATA_DIR
from .ai_client import call_llm
from .config import CLOUD_VAULT_DIR, DATA_DIR, GENERATED_IMAGES_DIR, GENERATED_VIDEOS_DIR
from .store import make_id, now_iso, store

OUT_DIR = DATA_DIR / "post_edits"
OUT_DIR.mkdir(parents=True, exist_ok=True)
FFMPEG = next((p for p in ("/Users/a11/b/bin/ffmpeg", shutil.which("ffmpeg")) if p and Path(p).is_file()), "")
FFPROBE = next((p for p in ("/Users/a11/b/bin/ffprobe", shutil.which("ffprobe")) if p and Path(p).is_file()), "")
SKILL_ROOT = Path(os.environ.get("JY_SKILL_ROOT") or "/Users/a11/.codex/skills/jianying-editor-skill").expanduser()
SLOTS = {"hook", "pain", "demo", "scene", "contrast", "cta"}
MOTIONS = {"急推强调", "快切卡点", "慢动作特写", "平稳推拉", "静音停顿"}


def _assets():
    return {str(x.get("id")): x for name in ("remix_clips", "generations", "cloud_assets") for x in store.list_items(name) if x.get("id")}


def _path(item):
    value = str(item.get("mediaPath") or "")
    if not value:
        url = str(item.get("downloadUrl") or item.get("previewUrl") or item.get("url") or "")
        name = url.rsplit("/", 1)[-1]
        candidates = [CLOUD_VAULT_DIR / name, GENERATED_IMAGES_DIR / name, GENERATED_VIDEOS_DIR / name]
        if url.startswith("/api/cloud/qc-media/"):
            parts = url.split("/")
            if len(parts) >= 6 and parts[-1] == "v.mp4": candidates.append(QIANCHUAN_DATA_DIR / "frames" / parts[-2] / "v.mp4")
        value = str(next((x for x in candidates if x.is_file()), ""))
    path = Path(value).expanduser().resolve()
    roots = [CLOUD_VAULT_DIR.resolve(), GENERATED_IMAGES_DIR.resolve(), GENERATED_VIDEOS_DIR.resolve(), (DATA_DIR / "remix_outputs").resolve(), QIANCHUAN_DATA_DIR.resolve()]
    if not path.is_file() or not any(path == root or root in path.parents for root in roots): raise ValueError("素材文件不存在或不在工作台素材库")
    return path


def _probe(path):
    if not FFPROBE: return 0.0
    try:
        p = subprocess.run([FFPROBE, "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(path)], capture_output=True, text=True, timeout=15)
        return max(0.0, float(p.stdout.strip())) if p.returncode == 0 else 0.0
    except Exception: return 0.0


def _has_audio(path):
    if not FFPROBE: return False
    try:
        p=subprocess.run([FFPROBE,"-v","error","-select_streams","a:0","-show_entries","stream=index","-of","csv=p=0",str(path)],capture_output=True,text=True,timeout=15)
        return p.returncode==0 and bool(p.stdout.strip())
    except Exception: return False


def _srt_time(value):
    ms=max(0,int(round(value*1000))); h,ms=divmod(ms,3600000); m,ms=divmod(ms,60000); s,ms=divmod(ms,1000)
    return "%02d:%02d:%02d,%03d"%(h,m,s,ms)


def diagnose(segments, instruction=""):
    by={str(x.get("slot")):x for x in segments}
    checks=[]
    hook=by.get("hook",{}); hook_ok=bool(hook.get("clipId") and float(hook.get("duration") or 0)<=3.5)
    checks.append({"title":"前 3 秒强钩子","pass":hook_ok,"detail":"钩子素材及时长合适" if hook_ok else "钩子素材缺失或超过 3.5 秒","suggestion":"钩子段建议控制 2–3.5 秒","slot":"hook","field":"duration","value":"3"})
    pd=bool(by.get("pain",{}).get("clipId") and by.get("demo",{}).get("clipId"))
    checks.append({"title":"痛点到卖点衔接","pass":pd,"detail":"痛点和卖点镜头均已配置" if pd else "需要补齐痛点或卖点镜头","suggestion":"先呈现旧方案痛点，再接产品实测卖点"})
    demo=bool(by.get("demo",{}).get("clipId")); checks.append({"title":"卖点画面实证","pass":demo,"detail":"已选择实测或演示镜头" if demo else "卖点段缺少画面实证","suggestion":"选择产品特写、实测或对比镜头","slot":"demo"})
    scene=bool(by.get("scene",{}).get("clipId")); checks.append({"title":"使用场景与受众","pass":scene,"detail":"已配置真实使用场景" if scene else "使用场景素材缺失","suggestion":"选择目标用户的家庭、办公或日常画面","slot":"scene"})
    cta=by.get("cta",{}); cta_ok=bool(cta.get("clipId") and (cta.get("voiceover") or cta.get("subtitle")))
    checks.append({"title":"节奏与结尾 CTA","pass":cta_ok,"detail":"结尾素材与行动文案齐全" if cta_ok else "结尾素材或行动文案缺失","suggestion":"补充明确的点击、评论或购买指令","slot":"cta","field":"voiceover","value":"点击下方商品卡，立即了解"})
    result={"ok":True,"checks":checks,"instruction":str(instruction)[:1000]}
    compact=[{"slot":x.get("slot"),"clipId":x.get("clipId"),"duration":x.get("duration"),"motion":x.get("motion"),"voiceover":x.get("voiceover"),"subtitle":x.get("subtitle")} for x in segments]
    prompt=("按抖音带货短视频剪辑导演标准，诊断钩子、痛点到卖点衔接、卖点实证、场景受众、节奏和 CTA。只基于输入，不臆测画面内容。返回纯 JSON：{\"summary\":\"总评\",\"advice\":[{\"slot\":\"hook|pain|demo|scene|cta\",\"suggestion\":\"具体可执行建议\",\"field\":\"duration|voiceover\",\"value\":\"采纳值\"}]}。剪辑要求："+str(instruction)[:800]+"\n轨道："+json.dumps(compact,ensure_ascii=False))
    ok,raw,_=call_llm("你是短视频剪辑思维审片导演，只返回合法 JSON。",[{"type":"text","text":prompt}],prefer_text_model=True,timeout=35,temperature=.2,max_tokens=900)
    if ok:
        try:
            text=str(raw).strip(); start=text.find("{"); end=text.rfind("}")+1
            data=json.loads(text[start:end]); result["aiSummary"]=str(data.get("summary") or ""); result["aiSuggestions"]=[x for x in data.get("advice",[]) if isinstance(x,dict) and x.get("slot") in ("hook","pain","demo","scene","cta") and x.get("field") in ("duration","voiceover")][:8]
        except Exception: result["aiSummary"]="AI 诊断结果格式未能解析，已保留五项规则诊断。"
    else: result["aiSummary"]="AI 模型调用未成功，当前显示五项规则诊断。"
    return result


def _say(text, wav, ffmpeg):
    say=shutil.which("say")
    if not say or not text.strip(): return 0.0
    aiff=wav.with_suffix(".aiff")
    try:
        p=subprocess.run([say,"-v","Tingting","-r","210","-o",str(aiff),text],capture_output=True,text=True,timeout=90)
        if p.returncode or not aiff.is_file(): p=subprocess.run([say,"-r","210","-o",str(aiff),text],capture_output=True,text=True,timeout=90)
        if p.returncode or not aiff.is_file(): raise RuntimeError(p.stderr[-500:] or "macOS 中文配音失败")
        p=subprocess.run([ffmpeg,"-y","-i",str(aiff),"-ar","44100","-ac","2",str(wav)],capture_output=True,text=True,timeout=90)
        if p.returncode: raise RuntimeError(p.stderr[-500:] or "配音格式转换失败")
        return _probe(wav)
    finally: aiff.unlink(missing_ok=True)


def _make_jy_draft(name, root, segments, bgm, aspect):
    scripts=SKILL_ROOT/"scripts"
    if not (scripts/"jy_wrapper.py").is_file(): raise RuntimeError("剪映草稿引擎未安装："+str(scripts))
    if str(scripts) not in sys.path: sys.path.insert(0,str(scripts))
    from jy_wrapper import JyProject
    import pyJianYingDraft as draft
    w,h=(1080,1920) if aspect=="9:16" else ((1920,1080) if aspect=="16:9" else (1080,1080))
    project=JyProject(name,width=w,height=h,drafts_root=str(root),overwrite=True)
    cursor=0.0
    for seg in segments:
        project.add_clip(str(seg["renderPath"]),0,"%.3fs"%seg["duration"],"视频轨")
        if seg.get("voicePath"): project.add_audio_safe(str(seg["voicePath"]),"%.3fs"%cursor,"%.3fs"%seg["duration"],"人声轨")
        if seg.get("sourceAudioPath"): project.add_audio_safe(str(seg["sourceAudioPath"]),"%.3fs"%cursor,"%.3fs"%seg["duration"],"原声轨")
        if seg.get("soundPath"): project.add_audio_safe(str(seg["soundPath"]),"%.3fs"%cursor,"2s","音效轨")
        text=str(seg.get("subtitle") or seg.get("voiceover") or "").strip()
        if text: project.add_text_simple(text,"%.3fs"%cursor,"%.3fs"%seg["duration"],"字幕轨")
        cursor+=seg["duration"]
    if bgm: project.add_audio_safe(str(bgm),"0s","%.3fs"%cursor,"BGM轨")
    for name in ("人声轨","原声轨","音效轨","BGM轨"):
        if name not in project.script.tracks: project.script.add_track(draft.TrackType.audio,name)
    if "字幕轨" not in project.script.tracks: project.script.add_track(draft.TrackType.text,"字幕轨")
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
            if slot not in SLOTS or not item: continue
            src=_path(item); image=(item.get("mediaKind") or item.get("kind"))=="image"
            start=max(0,float(row.get("inSec") or 0)); end=max(0,float(row.get("outSec") or 0)); wanted=max(.5,min(30,float(row.get("duration") or 3)))
            src_total=0 if image else _probe(src)
            if src_total and start>=src_total: raise ValueError("第 %d 段入点超出素材时长"%i)
            source_len=max(.25,end-start) if end>start else (min(wanted,src_total-start) if src_total else wanted)
            voice_text=str(row.get("voiceover") or "").strip(); voice_path=work/("voice_%03d.wav"%i)
            voice_duration=_say(voice_text,voice_path,FFMPEG) if payload.get("useTts") and voice_text else 0
            duration=min(30,max(wanted,voice_duration+.15) if voice_duration else wanted)
            motion=str(row.get("motion") or "快切卡点"); zoom={"急推强调":1.08,"慢动作特写":1.04,"平稳推拉":1.03}.get(motion,1.02)
            speed=source_len/duration
            vf="scale=%d:%d:force_original_aspect_ratio=increase,crop=%d:%d,scale=trunc(iw*%.3f/2)*2:trunc(ih*%.3f/2)*2,crop=%d:%d,setsar=1,fps=30,setpts=(PTS-STARTPTS)*%.6f,tpad=stop_mode=clone:stop_duration=%.3f,trim=duration=%.3f"%(w,h,w,h,zoom,zoom,w,h,speed,duration,duration)
            seg_path=work/("segment_%03d.mp4"%i); cmd=[FFMPEG,"-y"]
            if image: cmd += ["-loop","1","-t","%.3f"%source_len,"-i",str(src)]
            else: cmd += ["-ss","%.3f"%start,"-i",str(src)]
            cmd += ["-t","%.3f"%source_len,"-vf",vf,"-an","-c:v","libx264","-preset","veryfast","-pix_fmt","yuv420p","-r","30","-movflags","+faststart",str(seg_path)]
            proc=subprocess.run(cmd,capture_output=True,text=True,timeout=300)
            if proc.returncode or not seg_path.is_file(): raise RuntimeError("第 %d 段渲染失败：%s"%(i,proc.stderr[-900:]))
            source_audio=None
            if not image and _has_audio(src):
                source_audio=work/("source_audio_%03d.m4a"%i)
                speed=max(.5,min(2.0,source_len/duration))
                audio_proc=subprocess.run([FFMPEG,"-y","-ss","%.3f"%start,"-i",str(src),"-t","%.3f"%source_len,"-map","0:a:0","-af","atempo=%.5f,apad,atrim=duration=%.3f,volume=0.35"%(speed,duration),"-c:a","aac","-b:a","128k",str(source_audio)],capture_output=True,text=True,timeout=120)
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
        listing=work/"concat.txt"; listing.write_text("".join("file '%s'\n"%str(x).replace("'","'\\''") for x in concat),encoding="utf-8")
        video=out/"video_track.mp4"
        proc=subprocess.run([FFMPEG,"-y","-f","concat","-safe","0","-i",str(listing),"-c:v","libx264","-preset","veryfast","-pix_fmt","yuv420p","-r","30","-an","-movflags","+faststart",str(video)],capture_output=True,text=True,timeout=600)
        if proc.returncode: raise RuntimeError("视频轨合并失败："+proc.stderr[-900:])
        bgm=None
        if payload.get("useBgm") and payload.get("bgmId"):
            bgm_item=assets.get(str(payload["bgmId"]))
            if not bgm_item: raise ValueError("所选背景音乐不存在")
            bgm=_path(bgm_item)
            if bgm.suffix.lower() in (".mp4",".mov",".m4v"): raise ValueError("背景音乐需选择音频素材")
        audio_tracks=[]
        for seg in segments:
            if seg.get("voicePath"): audio_tracks.append((seg["voicePath"],seg["timelineStart"],1.0))
            if seg.get("sourceAudioPath"): audio_tracks.append((seg["sourceAudioPath"],seg["timelineStart"],0.55))
            if seg.get("soundPath"): audio_tracks.append((seg["soundPath"],seg["timelineStart"],0.75))
        audio=out/"audio_mix.m4a"; acmd=[FFMPEG,"-y"]; filters=[]; labels=[]
        for idx,(path,offset,volume) in enumerate(audio_tracks):
            acmd += ["-i",str(path)]; delay=int(offset*1000)
            filters.append("[%d:a]volume=%.3f,adelay=%d|%d,apad,atrim=duration=%.3f[v%d]"%(idx,volume,delay,delay,cursor,idx)); labels.append("[v%d]"%idx)
        if bgm:
            idx=len(audio_tracks); acmd += ["-stream_loop","-1","-i",str(bgm)]
            filters.append("[%d:a]volume=0.22,atrim=duration=%.3f,loudnorm=I=-16:TP=-1.5:LRA=11[bgm]"%(idx,cursor)); labels.append("[bgm]")
        if labels:
            expr=";".join(filters+["%samix=inputs=%d:duration=longest:normalize=0,loudnorm=I=-16:TP=-1.5:LRA=11[aout]"%("".join(labels),len(labels))])
            acmd += ["-filter_complex",expr,"-map","[aout]"]
        else:
            acmd += ["-f","lavfi","-t","%.3f"%cursor,"-i","anullsrc=r=44100:cl=stereo","-map","0:a"]
        acmd += ["-c:a","aac","-b:a","192k","-t","%.3f"%cursor,str(audio)]
        proc=subprocess.run(acmd,capture_output=True,text=True,timeout=300)
        if proc.returncode: raise RuntimeError("人声/BGM 轨合成失败："+proc.stderr[-900:])
        mp4=out/"final.mp4"; proc=subprocess.run([FFMPEG,"-y","-i",str(video),"-i",str(audio),"-map","0:v:0","-map","1:a:0","-c:v","copy","-c:a","aac","-movflags","+faststart",str(mp4)],capture_output=True,text=True,timeout=300)
        if proc.returncode: raise RuntimeError("精剪成片封装失败："+proc.stderr[-900:])
        srt_path=out/"subtitles.srt"; srt_path.write_text("\n".join(srt),encoding="utf-8")
        draft_root=out/"jianying"; draft_result=_make_jy_draft("精剪_"+edit_id,draft_root,segments,bgm,aspect)
        draft_dir=Path(str(draft_result.get("draft_path") or "")); draft_files=sorted(x.name for x in draft_dir.glob("*.json")) if draft_dir.is_dir() else []
        draft_zip=out/"jianying_draft.zip"
        with zipfile.ZipFile(draft_zip,"w",zipfile.ZIP_DEFLATED) as archive:
            for file in draft_dir.rglob("*"):
                if file.is_file(): archive.write(file,file.relative_to(draft_dir.parent))
        manifest={"id":edit_id,"name":"精剪与后期","duration":round(cursor,2),"draftDir":str(draft_dir),"draftFiles":draft_files,"tracks":["视频轨","人声轨","BGM轨","字幕轨"],"createdAt":now_iso()}
        (out/"manifest.json").write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding="utf-8")
        rec=store.upsert_item("generations",{"kind":"video","tag":"精剪成片","url":"/api/post/file/%s/final.mp4"%edit_id,"srtUrl":"/api/post/file/%s/subtitles.srt"%edit_id,"draftUrl":"/api/post/file/%s/jianying_draft.zip"%edit_id,"trackUrls":{"video":"/api/post/file/%s/video_track.mp4"%edit_id,"audio":"/api/post/file/%s/audio_mix.m4a"%edit_id},"draftDir":str(draft_dir),"duration":round(cursor,2),"aspect":aspect,"sourceRef":"post_timeline","model":"FFmpeg + JianYing Editor","segments":len(segments),"createdAt":now_iso()},prefix="gen")
        shutil.rmtree(work,ignore_errors=True); return rec
    except Exception:
        shutil.rmtree(work,ignore_errors=True); raise
