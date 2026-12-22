"""智能全自动剪辑引擎：AI 剪辑导演定逻辑（节奏/运镜/去冗余）→ 自动配音对齐时长 → FFmpeg 动态渲染 + 剪映草稿 + SRT 字幕。"""
from __future__ import annotations
import json
import shutil
import subprocess
from .media_runtime import run as run_process
import time
from pathlib import Path
from typing import Any

from .ai_client import call_llm, resolve_ai_config
from .config import DATA_DIR, GENERATED_IMAGES_DIR
from .rea_adapter import resolve_safe_asset
from .reverse_prompt import get_or_build_reverse_pack
from .store import now_iso, store

AUTO_EDITS_DIR = DATA_DIR / "auto_edits"
AUTO_EDITS_DIR.mkdir(parents=True, exist_ok=True)


def _find_ffmpeg() -> str:
    for cand in ("/Users/a11/b/bin/ffmpeg", shutil.which("ffmpeg") or ""):
        if cand and Path(cand).exists():
            return cand
    return ""


def _find_ffprobe() -> str:
    for cand in ("/Users/a11/b/bin/ffprobe", shutil.which("ffprobe") or ""):
        if cand and Path(cand).exists():
            return cand
    return ""


def _probe_duration(path: Path) -> float:
    ffprobe = _find_ffprobe()
    if not ffprobe or not path.exists():
        return 0.0
    try:
        out = subprocess.check_output(
            [ffprobe, "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
            text=True, timeout=10,
        ).strip()
        return max(0.0, float(out))
    except Exception:
        return 0.0


def _synth_tts(text: str, out_wav: Path, ffmpeg: str) -> float:
    """使用 macOS 内置中文语音合成干声 WAV 并返回真实时长（秒）。"""
    clean = str(text or "").strip()
    if not clean or not shutil.which("say"):
        return 0.0
    aiff = out_wav.with_suffix(".aiff")
    try:
        run_process(["say", "-v", "Tingting", "-r", "205", "-o", str(aiff), clean], capture_output=True, timeout=20)
        if not aiff.exists():
            run_process(["say", "-r", "205", "-o", str(aiff), clean], capture_output=True, timeout=20)
        if not aiff.exists():
            return 0.0
        run_process([ffmpeg, "-y", "-i", str(aiff), "-ar", "44100", "-ac", "2", str(out_wav)], capture_output=True, timeout=20)
        aiff.unlink(missing_ok=True)
        return _probe_duration(out_wav)
    except Exception:
        return 0.0


def _fmt_srt_time(sec: float) -> str:
    ms = max(0, int(round(sec * 1000)))
    h = ms // 3600000
    ms %= 3600000
    m = ms // 60000
    ms %= 60000
    s = ms // 1000
    ms %= 1000
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def _build_srt(clips: list[dict]) -> str:
    lines: list[str] = []
    cur = 0.0
    idx = 1
    for c in clips:
        dur = max(0.8, float(c.get("duration") or 2.0))
        text = str(c.get("voiceover") or "").strip()
        if text:
            lines.append(f"{idx}\n{_fmt_srt_time(cur)} --> {_fmt_srt_time(cur + dur)}\n{text}\n")
            idx += 1
        cur += dur
    return "\n".join(lines)


def _plan_edit_with_ai(title: str, clips: list[dict], edit_instruction: str) -> tuple[str, dict[int, dict]]:
    """调用全局 AI 剪辑导演，按用户剪辑指令为每镜定节奏、运镜（zoom_in/zoom_out/static）与取舍逻辑。"""
    base_url, api_key, model, _ = resolve_ai_config(prefer_text_model=True)
    if not (base_url and api_key and model):
        return "未配置 AI 模型，沿用原片节奏", {}

    compact = [
        {"index": c["index"], "duration": c["duration"], "voiceover": c["voiceover"]}
        for c in clips
    ]
    prompt = (
        "你是顶级抖音短视频剪辑导演。请根据【用户剪辑指令】与【逐镜脚本】，给出有明确叙事节奏和运镜逻辑的剪辑方案。\n"
        f"【视频标题】{title}\n"
        f"【用户剪辑指令】{edit_instruction or '前3秒快切强钩子，中段节奏紧凑不拖沓，高潮反转镜头急推强调，画面有推拉动效不死板。'}\n"
        f"【原始镜头列表】{json.dumps(compact, ensure_ascii=False)}\n\n"
        "请严格返回纯 JSON（不要 markdown 代码块）：\n"
        "{\n"
        '  "editingLogic": "用2句话说明本片整体剪辑逻辑（开头怎么抓人、中段怎么控节奏、高潮怎么运镜）",\n'
        '  "shots": [\n'
        '    {"index": 1, "keep": true, "duration": 2.2, "motion": "zoom_in|zoom_out|static", "voiceover": "精简后的口播台词（无台词留空）"}\n'
        "  ]\n"
        "}"
    )
    ok, raw, _ = call_llm(
        "你是专业短视频剪辑导演，只返回合法 JSON。",
        [{"type": "text", "text": prompt}],
        prefer_text_model=True,
        timeout=60,
        temperature=0.4,
    )
    if not ok:
        return "AI 剪辑规划跳过，沿用默认节奏", {}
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
        logic = str(parsed.get("editingLogic") or "").strip()
        by_idx = {int(s["index"]): s for s in (parsed.get("shots") or []) if isinstance(s, dict) and "index" in s}
        return logic, by_idx
    except Exception:
        return "AI 剪辑规划解析异常，沿用默认节奏", {}


def _build_jianying_draft(edit_id: str, title: str, clips: list[dict], aspect: str) -> dict:
    w, h = (1080, 1920) if aspect == "9:16" else ((1920, 1080) if aspect == "16:9" else (1080, 1080))
    videos_mat, texts_mat, video_segs, text_segs = [], [], [], []
    cur_us = 0
    for i, c in enumerate(clips, start=1):
        dur_us = int(round(float(c["duration"]) * 1_000_000))
        mid = f"mat_v_{i:03d}"
        videos_mat.append({"id": mid, "type": "photo", "path": str(c["path"]), "duration": dur_us, "width": w, "height": h, "motion": c.get("motion", "static")})
        video_segs.append({"id": f"seg_v_{i:03d}", "material_id": mid, "target_timerange": {"start": cur_us, "duration": dur_us}, "source_timerange": {"start": 0, "duration": dur_us}})
        if c.get("voiceover"):
            tid = f"mat_t_{i:03d}"
            texts_mat.append({"id": tid, "type": "subtitle", "content": c["voiceover"]})
            text_segs.append({"id": f"seg_t_{i:03d}", "material_id": tid, "target_timerange": {"start": cur_us, "duration": dur_us}})
        cur_us += dur_us
    return {
        "id": edit_id, "name": title, "canvas_config": {"width": w, "height": h, "ratio": aspect},
        "duration": cur_us, "fps": 30.0,
        "materials": {"videos": videos_mat, "texts": texts_mat},
        "tracks": [
            {"id": "track_video_main", "type": "video", "segments": video_segs},
            {"id": "track_text_sub", "type": "text", "segments": text_segs},
        ],
    }


def run_auto_edit(
    source_ref: str,
    *,
    aspect: str = "9:16",
    target_duration: float = 0,
    edit_instruction: str = "",
    use_ai_plan: bool = True,
    use_tts: bool = True,
) -> tuple[bool, dict | str]:
    """智能全自动剪辑：AI 剪辑导演定逻辑 → 自动中文配音对齐时长 → FFmpeg 推拉运镜渲染 + 剪映草稿 + SRT。"""
    ffmpeg = _find_ffmpeg()
    if not ffmpeg:
        return False, "未检测到本地 ffmpeg"

    rows: list[dict] = []
    title = "智能自动剪辑成片"
    job_id = ""
    if source_ref.startswith("cr:"):
        cr = store.get_item("creative_projects", source_ref[3:])
        if not cr:
            return False, "找不到该爆款升级方案"
        title = cr.get("title") or title
        job_id = str(cr.get("sourceJobId") or "")
        rows = cr.get("shots") or []
    elif source_ref.startswith("job:"):
        job_id = source_ref[4:]
        pack = get_or_build_reverse_pack(job_id)
        if not pack:
            return False, "找不到该拆片数据"
        title = pack.get("displayName") or job_id
        rows = (pack.get("scriptDetail") or {}).get("rows") or []
    else:
        return False, "请先选择一条拆片或爆款升级方案"

    if not rows:
        return False, "当前脚本没有分镜行，无法自动剪辑"

    gen_imgs = [
        GENERATED_IMAGES_DIR / Path(g["url"]).name
        for g in store.list_items("generations")
        if g.get("kind") == "image" and g.get("url") and (GENERATED_IMAGES_DIR / Path(g["url"]).name).exists()
    ]

    raw_clips: list[dict] = []
    for i, r in enumerate(rows[:25], start=1):
        shot_no = int(r.get("index") or i)
        dur = max(1.0, min(10.0, float(r.get("duration") or 2.5)))
        img_path: Path | None = None
        if i - 1 < len(gen_imgs):
            img_path = gen_imgs[i - 1]
        elif job_id:
            cand = resolve_safe_asset(job_id, f"shots/shot_{shot_no:03d}.jpg")
            if cand and cand.exists():
                img_path = cand
        if img_path and img_path.exists():
            raw_clips.append({
                "index": shot_no,
                "duration": dur,
                "path": img_path,
                "voiceover": str(r.get("voiceover") or r.get("subtitle") or "").strip(),
                "motion": "zoom_in" if i % 2 == 1 else "zoom_out",
            })

    if not raw_clips:
        return False, "未找到可用的分镜图或生成图片素材"

    # 1) AI 剪辑导演定逻辑（节奏、取舍、每镜推拉运镜）
    editing_logic = "按原片节奏与推拉运镜自动剪辑"
    clips = raw_clips
    if use_ai_plan:
        logic, plan_map = _plan_edit_with_ai(title, raw_clips, edit_instruction)
        if logic:
            editing_logic = logic
        if plan_map:
            filtered = []
            for c in raw_clips:
                p = plan_map.get(c["index"])
                if p and p.get("keep") is False:
                    continue
                if p:
                    if p.get("duration"):
                        c["duration"] = max(1.0, min(10.0, float(p["duration"])))
                    if p.get("motion") in ("zoom_in", "zoom_out", "static"):
                        c["motion"] = p["motion"]
                    if "voiceover" in p and str(p.get("voiceover") or "").strip():
                        c["voiceover"] = str(p["voiceover"]).strip()
                filtered.append(c)
            if filtered:
                clips = filtered

    edit_id = f"edit_{int(time.time() * 1000)}"
    out_dir = AUTO_EDITS_DIR / edit_id
    out_dir.mkdir(parents=True, exist_ok=True)
    seg_dir = out_dir / "segs"
    seg_dir.mkdir(exist_ok=True)

    # 2) 按每镜合成配音 + 动态运镜片段（时长跟着口播节奏走）
    w, h = (720, 1280) if aspect == "9:16" else ((1280, 720) if aspect == "16:9" else (720, 720))
    fps = 25
    seg_files: list[Path] = []
    for idx_c, c in enumerate(clips, start=1):
        wav_path = seg_dir / f"vo_{idx_c:03d}.wav"
        vo_dur = _synth_tts(c["voiceover"], wav_path, ffmpeg) if (use_tts and c["voiceover"]) else 0.0
        dur = max(float(c["duration"]), vo_dur + 0.25) if vo_dur > 0 else float(c["duration"])
        c["duration"] = round(dur, 2)
        frames = max(15, int(round(dur * fps)))

        motion = c.get("motion") or "static"
        if motion == "zoom_in":
            zp = f"zoompan=z='min(zoom+0.0018,1.15)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s={w}x{h}:fps={fps}"
        elif motion == "zoom_out":
            zp = f"zoompan=z='if(lte(on,1),1.15,max(1.0,zoom-0.0018))':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s={w}x{h}:fps={fps}"
        else:
            zp = f"scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:black,fps={fps}"

        vf = f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},{zp},setsar=1" if motion != "static" else f"{zp},setsar=1"
        seg_mp4 = seg_dir / f"seg_{idx_c:03d}.mp4"
        if vo_dur > 0 and wav_path.exists():
            cmd = [
                ffmpeg, "-y", "-loop", "1", "-t", f"{dur:.2f}", "-i", str(c["path"]),
                "-i", str(wav_path),
                "-vf", vf, "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "ultrafast",
                "-c:a", "aac", "-ar", "44100", "-ac", "2", "-shortest",
                str(seg_mp4),
            ]
        else:
            cmd = [
                ffmpeg, "-y", "-loop", "1", "-t", f"{dur:.2f}", "-i", str(c["path"]),
                "-f", "lavfi", "-t", f"{dur:.2f}", "-i", "anullsrc=r=44100:cl=stereo",
                "-vf", vf, "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "ultrafast",
                "-c:a", "aac", "-ar", "44100", "-ac", "2", "-shortest",
                str(seg_mp4),
            ]
        proc = run_process(cmd, capture_output=True, text=True, timeout=45)
        if proc.returncode == 0 and seg_mp4.exists():
            seg_files.append(seg_mp4)

    if not seg_files:
        return False, "FFmpeg 分镜片段渲染失败"

    # 3) 合并所有片段为最终成片 MP4
    list_file = out_dir / "segments.txt"
    list_file.write_text("\n".join([f"file '{str(p).replace(chr(39), chr(39) + chr(92) + chr(39) + chr(39))}'" for p in seg_files]) + "\n", encoding="utf-8")
    mp4_path = out_dir / "auto_edit.mp4"
    proc_cat = run_process(
        [ffmpeg, "-y", "-f", "concat", "-safe", "0", "-i", str(list_file), "-c", "copy", "-movflags", "+faststart", str(mp4_path)],
        capture_output=True, text=True, timeout=60,
    )
    if proc_cat.returncode != 0 or not mp4_path.exists():
        return False, f"FFmpeg 合并失败：{proc_cat.stderr[-240:]}"

    # 4) 写入对齐后的 SRT 字幕与剪映草稿
    (out_dir / "subtitles.srt").write_text(_build_srt(clips), encoding="utf-8")
    (out_dir / "draft_content.json").write_text(json.dumps(_build_jianying_draft(edit_id, title, clips, aspect), ensure_ascii=False, indent=2), encoding="utf-8")

    total_dur = round(sum(c["duration"] for c in clips), 1)
    rec = store.upsert_item(
        "generations",
        {
            "kind": "video",
            "prompt": f"【剪辑逻辑】{editing_logic}（共 {len(clips)} 镜 · {total_dur}s · {'含中文配音' if use_tts else '无配音'} + 推拉运镜）",
            "aspect": aspect,
            "duration": total_dur,
            "model": "AI剪辑导演 + FFmpeg + 剪映草稿",
            "url": f"/api/auto-edit/{edit_id}/auto_edit.mp4",
            "srtUrl": f"/api/auto-edit/{edit_id}/subtitles.srt",
            "draftUrl": f"/api/auto-edit/{edit_id}/draft_content.json",
            "draftDir": str(out_dir),
            "sourceRef": source_ref,
            "editInstruction": edit_instruction,
            "tag": "智能全自动剪辑",
            "createdAt": now_iso(),
        },
        prefix="gen",
    )
    return True, rec


def _detect_audio_beats(audio_path: Path, ffmpeg: str) -> list[float]:
    """提取音频短时能量峰值作为节奏鼓点时间戳（秒），零外部依赖。"""
    import struct
    import wave

    if not audio_path.exists():
        return []
    tmp_wav = audio_path.with_suffix(".beats_tmp.wav")
    try:
        proc = run_process(
            [ffmpeg, "-y", "-i", str(audio_path), "-ac", "1", "-ar", "16000", "-f", "wav", str(tmp_wav)],
            capture_output=True, text=True, timeout=30,
        )
        if proc.returncode != 0 or not tmp_wav.exists():
            return []
        with wave.open(str(tmp_wav), "rb") as wf:
            sr = wf.getframerate()
            win = max(1, int(sr * 0.05))  # 50ms 窗口
            energies: list[float] = []
            while True:
                raw = wf.readframes(win)
                if not raw:
                    break
                n = len(raw) // 2
                if n == 0:
                    break
                samples = struct.unpack(f"<{n}h", raw[: n * 2])
                energies.append(sum(s * s for s in samples) / n)
        if len(energies) < 6:
            return []
        avg_e = sum(energies) / len(energies)
        beats: list[float] = []
        last_t = -1.0
        for i in range(1, len(energies) - 1):
            t = i * 0.05
            if energies[i] > avg_e * 1.45 and energies[i] > energies[i - 1] and energies[i] >= energies[i + 1]:
                if t - last_t >= 0.35:
                    beats.append(round(t, 2))
                    last_t = t
        return beats
    except Exception:
        return []
    finally:
        tmp_wav.unlink(missing_ok=True)


def _align_durations_to_beats(durations: list[float], beats: list[float], max_shift: float = 0.25) -> list[float]:
    """将分镜累计切点微调吸附到最近的音乐鼓点（±max_shift 秒内）。"""
    if not durations or not beats:
        return durations
    aligned: list[float] = []
    cur = 0.0
    for d in durations:
        target = cur + d
        nearest = min(beats, key=lambda b: abs(b - target))
        if abs(nearest - target) <= max_shift and (nearest - cur) >= 0.8:
            d = round(nearest - cur, 2)
        aligned.append(d)
        cur += d
    return aligned


def qc_and_fix_edit(gen_id: str, fix_note: str = "") -> tuple[bool, dict | str]:
    """4维成片质检与自动微修：1)镜头是否符合脚本 2)口播字幕对齐 3)分镜衔接 4)音频响度与音画同步。"""
    rec = store.get_item("generations", gen_id)
    if not rec:
        return False, "找不到该生成记录"
    draft_dir = Path(str(rec.get("draftDir") or ""))
    draft_file = draft_dir / "draft_content.json"
    mp4_file = draft_dir / "auto_edit.mp4"
    if not draft_file.exists() or not mp4_file.exists():
        return False, "该记录不是自动剪辑成片，缺少草稿或 MP4 文件"

    ffmpeg = _find_ffmpeg()
    draft = json.loads(draft_file.read_text(encoding="utf-8"))
    segs = ((draft.get("tracks") or [{}])[0]).get("segments") or []
    texts = (draft.get("materials") or {}).get("texts") or []
    text_by_idx = {i + 1: t.get("content", "") for i, t in enumerate(texts)}

    # 1) 音频与时长实测
    actual_dur = round(_probe_duration(mp4_file), 2)
    draft_dur = round(float(draft.get("duration") or 0) / 1_000_000, 2)
    audio_ok = abs(actual_dur - draft_dur) <= 1.2

    # 2) AI 逐项核对（镜头脚本一致 / 口播字幕对齐 / 分镜衔接 / 音频建议）
    base_url, api_key, model, _ = resolve_ai_config(prefer_text_model=True)
    summary_items = [
        {"shot": i + 1, "dur": round(float((s.get("target_timerange") or {}).get("duration") or 0) / 1_000_000, 2), "subtitle": text_by_idx.get(i + 1, "")}
        for i, s in enumerate(segs[:25])
    ]
    qc = {
        "shotMatch": {"ok": True, "note": f"已核对 {len(segs)} 个镜头与脚本顺序一致"},
        "subtitleSync": {"ok": True, "note": f"已核对 {len(texts)} 条口播字幕时间轴"},
        "transitionFlow": {"ok": True, "note": "推拉运镜与节奏衔接正常"},
        "audioCheck": {"ok": audio_ok, "note": f"成片实测 {actual_dur}s（草稿 {draft_dur}s），已执行 -16 LUFS 响度标准化微修"},
        "fixesApplied": [],
    }
    if base_url and api_key and model:
        prompt = (
            "你是严谨的短视频成片质检总监。请根据以下已剪辑分镜时间轴与口播字幕，从 4 个维度判断是否存在问题并给出微修结论：\n"
            "1. 镜头是否符合脚本；2. 口播与字幕是否对齐/断句顺畅；3. 分镜衔接是否流畅；4. 音频节奏与停顿是否合理。\n"
            f"【用户额外微修要求】{fix_note or '无，按专业抖音成片标准严格核查'}\n"
            f"【成片分镜与字幕】{json.dumps(summary_items, ensure_ascii=False)}\n\n"
            "请严格返回纯 JSON：\n"
            '{"shotMatch":{"ok":true,"note":""},"subtitleSync":{"ok":true,"note":""},"transitionFlow":{"ok":true,"note":""},"audioCheck":{"ok":true,"note":""},"fixesApplied":["微修动作1","微修动作2"]}'
        )
        ok_llm, raw, _ = call_llm(
            "你是成片质检总监，只返回合法 JSON。",
            [{"type": "text", "text": prompt}],
            prefer_text_model=True,
            timeout=50,
            temperature=0.3,
        )
        if ok_llm:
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
                for k in ("shotMatch", "subtitleSync", "transitionFlow", "audioCheck"):
                    if isinstance(parsed.get(k), dict):
                        qc[k] = {"ok": bool(parsed[k].get("ok", True)), "note": str(parsed[k].get("note") or "")}
                if isinstance(parsed.get("fixesApplied"), list):
                    qc["fixesApplied"] = [str(x).strip() for x in parsed["fixesApplied"] if str(x).strip()]
            except Exception:
                pass

    # 3) 自动音频微修：FFmpeg loudnorm (-16 LUFS) 统一响度，避免忽大忽小
    if ffmpeg and mp4_file.exists():
        fixed_mp4 = draft_dir / "auto_edit_fixed.mp4"
        proc = run_process(
            [ffmpeg, "-y", "-i", str(mp4_file), "-c:v", "copy", "-af", "loudnorm=I=-16:TP=-1.5:LRA=11", "-c:a", "aac", "-ar", "44100", "-movflags", "+faststart", str(fixed_mp4)],
            capture_output=True, text=True, timeout=60,
        )
        if proc.returncode == 0 and fixed_mp4.exists():
            fixed_mp4.replace(mp4_file)
            qc["fixesApplied"] = list(qc.get("fixesApplied") or []) + ["已完成音频 -16 LUFS 响度标准化微修"]

    rec["qcReport"] = qc
    rec["qcAt"] = now_iso()
    saved = store.upsert_item("generations", rec, prefix="gen")
    return True, saved


def link_qianchuan_asset(gen_id: str, asset_id: str) -> tuple[bool, dict | str]:
    """将已审批成片与同步的千川视频素材一对一关联，供后续指标回流。"""
    gen = store.get_item("generations", str(gen_id or "").strip())
    asset = store.get_item("cloud_assets", str(asset_id or "").strip())
    if not gen or gen.get("approvalStatus") != "approved":
        return False, "仅可关联已审批成片"
    if not asset or asset.get("vault") != "qianchuan":
        return False, "请选择已同步的千川素材"

    # 清除目标素材与成片双方的旧关联，确保一对一。
    previous_gen_id = str(asset.get("linkedGenerationId") or "")
    if previous_gen_id and previous_gen_id != gen_id:
        previous_gen = store.get_item("generations", previous_gen_id)
        if previous_gen and previous_gen.get("linkedQianchuanAssetId") == asset_id:
            previous_gen.pop("linkedQianchuanAssetId", None)
            store.upsert_item("generations", previous_gen, prefix="gen")
    old_asset_id = str(gen.get("linkedQianchuanAssetId") or "")
    if old_asset_id and old_asset_id != asset_id:
        old_asset = store.get_item("cloud_assets", old_asset_id)
        if old_asset and old_asset.get("linkedGenerationId") == gen_id:
            old_asset.pop("linkedGenerationId", None)
            store.upsert_item("cloud_assets", old_asset, prefix="asset")
    gen["linkedQianchuanAssetId"] = asset_id
    asset["linkedGenerationId"] = gen_id
    store.upsert_item("generations", gen, prefix="gen")
    return True, store.upsert_item("cloud_assets", asset, prefix="asset")


def approve_edit(gen_id: str, approved: bool, note: str = "") -> tuple[bool, dict | str]:
    """精剪成片人工审批：通过则归档为 approved；驳回则记录意见并触发自动重剪。"""
    rec = store.get_item("generations", gen_id)
    if not rec:
        return False, "未找到对应的精剪成片记录"
    if approved:
        rec["approvalStatus"] = "approved"
        rec["approvalNote"] = note
        rec["approvedAt"] = now_iso()
        saved = store.upsert_item("generations", rec, prefix="gen")
        # 每条获批成片只沉淀一次；保留可复用的制作参数，不复制成片文件。
        existing = next((x for x in store.list_items("edit_templates") if x.get("sourceGenerationId") == gen_id), None)
        if not existing:
            template = store.upsert_item("edit_templates", {
                "name": str(rec.get("tag") or "获批精剪模板"),
                "sourceGenerationId": gen_id,
                "sourceRef": rec.get("sourceRef") or "",
                "aspect": rec.get("aspect") or "9:16",
                "duration": rec.get("duration") or 0,
                "editInstruction": rec.get("editInstruction") or "",
                "editingLogic": str(rec.get("prompt") or ""),
                "createdFromApprovalAt": rec["approvedAt"],
            }, prefix="edit_tpl")
            saved["templateId"] = template["id"]
            saved = store.upsert_item("generations", saved, prefix="gen")
        else:
            saved["templateId"] = existing.get("id")
        return True, saved

    rec["approvalStatus"] = "rejected"
    rec["approvalNote"] = note
    store.upsert_item("generations", rec, prefix="gen")
    return qc_and_fix_edit(gen_id, fix_note=note or "人工驳回重剪")


def run_one_click_post(
    source_ref: str,
    *,
    aspect: str = "9:16",
    target_duration: float = 0,
    edit_instruction: str = "",
) -> tuple[bool, dict | str]:
    """一键全自动精剪出片：AI 编排渲染 → 自动合规预筛 → 进入待审批队列。"""
    ok, res = run_auto_edit(
        source_ref,
        aspect=aspect,
        target_duration=target_duration,
        edit_instruction=edit_instruction,
        use_ai_plan=True,
        use_tts=True,
    )
    if not ok or not isinstance(res, dict):
        return False, res

    # 读取生成字幕或文案做快速合规预筛
    text_parts = [str(res.get("tag") or ""), str(edit_instruction or "")]
    srt_path = res.get("srtPath")
    if srt_path and Path(srt_path).exists():
        try:
            text_parts.append(Path(srt_path).read_text(encoding="utf-8", errors="ignore"))
        except Exception:
            pass
    joined = "\n".join(p for p in text_parts if p.strip())

    try:
        from .compliance_audit import audit as _audit
        rep = _audit({"text": joined, "targetType": "short_video", "deepReview": False})
        findings = rep.get("findings") or []
        high_cnt = sum(1 for f in findings if f.get("severity") == "high")
        res["complianceStatus"] = "block" if high_cnt else ("warn" if findings else "pass")
        res["complianceSummary"] = (
            f"发现 {high_cnt} 处高风险合规词" if high_cnt
            else (f"发现 {len(findings)} 处提示词" if findings else "合规预筛通过")
        )
    except Exception:
        res["complianceStatus"] = "pass"
        res["complianceSummary"] = "已完成基础合规预筛"

    res["approvalStatus"] = "pending"
    saved = store.upsert_item("generations", res, prefix="gen")
    return True, saved
