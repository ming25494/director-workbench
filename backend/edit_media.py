"""Shared, standard-library-only media inspection for editing workflows."""
from __future__ import annotations

import base64
import hashlib
import json
import math
import re
import shutil
import subprocess
from .media_runtime import run as run_process
from pathlib import Path
from urllib.parse import urlparse, unquote
import urllib.request
import os

from .config import DATA_DIR, CLOUD_VAULT_DIR, GENERATED_IMAGES_DIR, GENERATED_VIDEOS_DIR
from .cloud_vault import QIANCHUAN_DATA_DIR
from .store import store

FFMPEG = next((p for p in ('/Users/a11/b/bin/ffmpeg', shutil.which('ffmpeg')) if p and Path(p).is_file()), '')
FFPROBE = next((p for p in ('/Users/a11/b/bin/ffprobe', shutil.which('ffprobe')) if p and Path(p).is_file()), '')
INPUT_DIR = DATA_DIR / 'edit_inputs'
INPUT_DIR.mkdir(exist_ok=True)
VIDEO_EXTS = {'.mp4', '.mov', '.mkv', '.m4v', '.webm'}
IMAGE_EXTS = {'.jpg', '.jpeg', '.png', '.webp'}

def run_media(args, timeout=180):
    result = run_process([str(a) for a in args], capture_output=True, text=True, timeout=timeout)
    if result.returncode:
        raise RuntimeError('媒体处理失败：' + result.stderr[-1600:])
    return result

def number(value, default=0.0):
    try:
        out = float(value)
    except (TypeError, ValueError):
        return default
    return out if math.isfinite(out) else default

def probe(path):
    if not FFPROBE: raise RuntimeError('未找到 FFprobe')
    data = json.loads(run_media([FFPROBE, '-v', 'error', '-show_streams', '-show_format', '-of', 'json', path], 30).stdout)
    streams = data.get('streams', [])
    video = next((s for s in streams if s.get('codec_type') == 'video'), {})
    audio = next((s for s in streams if s.get('codec_type') == 'audio'), {})
    return {'duration': number(data.get('format', {}).get('duration')), 'width': video.get('width', 0), 'height': video.get('height', 0), 'hasAudio': bool(audio), 'videoCodec': video.get('codec_name'), 'audioCodec': audio.get('codec_name'), 'fps': video.get('r_frame_rate'), 'streams': streams}

def all_assets():
    return {str(x['id']): x for coll in ('remix_clips', 'generations', 'cloud_assets', 'post_sources', 'storyboard_pool') for x in store.list_items(coll) if x.get('id')}

def media_path(item):
    local=item.get('mediaPath') or item.get('localPath')
    if local and Path(str(local)).is_file():
        candidate=Path(str(local)).resolve()
        roots=(DATA_DIR.resolve(),QIANCHUAN_DATA_DIR.resolve())
        if any(root in candidate.parents for root in roots):return candidate
    remote=str(item.get('cloudUrl') or item.get('videoUrl') or item.get('downloadUrl') or item.get('previewUrl') or item.get('url') or '')
    if remote.startswith(('http://','https://')):
        identity=hashlib.sha256(remote.encode()).hexdigest(); ext=Path(urlparse(remote).path).suffix.lower()
        if ext not in VIDEO_EXTS|IMAGE_EXTS|{'.mp3','.wav','.m4a'}: ext='.mp4' if item.get('kind','video')=='video' else '.png'
        cache=DATA_DIR/'media_cache'; cache.mkdir(exist_ok=True); target=cache/(identity+ext)
        if not target.is_file():
            temp=target.with_suffix(ext+'.tmp.'+str(os.getpid())+'.'+str(__import__('threading').get_ident()))
            headers={'User-Agent':'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36'}
            ref=str(item.get('sourceUrl') or '')
            if ref.startswith(('http://','https://')):
                headers['Referer']=ref
            try:
                req=urllib.request.Request(remote,headers=headers)
                with urllib.request.urlopen(req,timeout=120) as response,temp.open('wb') as output:
                    size=0
                    while True:
                        chunk=response.read(65536)
                        if not chunk: break
                        size+=len(chunk)
                        if size>500*1048576: raise ValueError('远程素材超过 500MB')
                        output.write(chunk)
                if not temp.stat().st_size: raise ValueError('远程素材为空')
                os.replace(temp,target)
            finally: temp.unlink(missing_ok=True)
        return target
    value = item.get('mediaPath')
    if value:
        candidate = Path(str(value)).expanduser().resolve()
    else:
        url = unquote(urlparse(str(item.get('downloadUrl') or item.get('previewUrl') or item.get('url') or '')).path)
        mapping = {'/api/cloud/file/': CLOUD_VAULT_DIR, '/api/generated-image/': GENERATED_IMAGES_DIR, '/api/generated-video/': GENERATED_VIDEOS_DIR, '/api/studio/image/': GENERATED_IMAGES_DIR, '/api/studio/video/': GENERATED_VIDEOS_DIR, '/api/remix/file/': DATA_DIR/'remix_outputs', '/api/post/file/': DATA_DIR/'post_edits'}
        candidate = None
        for prefix, root in mapping.items():
            if url.startswith(prefix):
                candidate = (root / url[len(prefix):]).resolve()
                if root.resolve() not in candidate.parents: raise ValueError('媒体地址越界')
                break
        if candidate is None and url.startswith('/api/cloud/qc-media/'):
            m = re.fullmatch(r'/api/cloud/qc-media/([\w-]+)/((?:a|b|c|timeline)\.jpg|v\.mp4)', url)
            if m: candidate = (QIANCHUAN_DATA_DIR/'frames'/m.group(1)/m.group(2)).resolve()
        if candidate is None:
            name = Path(url).name
            candidate = next((root/name for root in (CLOUD_VAULT_DIR, GENERATED_IMAGES_DIR, GENERATED_VIDEOS_DIR) if name and (root/name).is_file()), None)
    roots = (CLOUD_VAULT_DIR, GENERATED_IMAGES_DIR, GENERATED_VIDEOS_DIR, DATA_DIR/'remix_outputs', DATA_DIR/'post_edits', INPUT_DIR, QIANCHUAN_DATA_DIR)
    if candidate is None or not candidate.is_file() or not any(root.resolve() in candidate.parents for root in roots):
        raise ValueError('素材没有可读取的本地文件：' + str(item.get('title') or item.get('id') or ''))
    return candidate

def scan_directory(directory, images=False, limit=300):
    root = Path(str(directory)).expanduser().resolve()
    if not root.is_dir(): raise ValueError('本地素材目录不存在')
    allowed = VIDEO_EXTS | IMAGE_EXTS if images else VIDEO_EXTS
    paths = sorted(p for p in root.rglob('*') if p.is_file() and p.suffix.lower() in allowed and not p.is_symlink())
    if not paths: raise ValueError('该目录内没有支持的素材')
    if len(paths) > limit: raise ValueError('目录包含 %d 个素材，单次上限 %d 个，请缩小目录范围' % (len(paths), limit))
    return paths

def import_post_directory(directory):
    records=[]
    for src in scan_directory(directory, images=True, limit=10):
        stat=src.stat(); identity=hashlib.sha256((str(src)+str(stat.st_mtime_ns)+str(stat.st_size)).encode()).hexdigest()[:24]
        target=INPUT_DIR/(identity+src.suffix.lower())
        if not target.exists(): shutil.copy2(src,target)
        for suffix in ('.srt', '.vtt'):
            if src.with_suffix(suffix).is_file(): shutil.copy2(src.with_suffix(suffix),target.with_suffix(suffix))
        kind='image' if src.suffix.lower() in IMAGE_EXTS else 'video'
        records.append(store.upsert_item('post_sources', {'id':'local_'+identity, 'title':src.name, 'kind':kind, 'mediaKind':kind, 'mediaPath':str(target), 'duration':probe(target)['duration'] if kind=='video' else 0}, prefix='postsrc'))
    return records

def inspect_assets(items, work):
    """Three timestamped frames per video, actual subtitle text, objective quality signals."""
    work=Path(work); work.mkdir(parents=True,exist_ok=True)
    summaries=[]; parts=[]
    for index, item in enumerate(items):
        path=media_path(item); info=probe(path); image=path.suffix.lower() in IMAGE_EXTS
        row={'clipId':str(item['id']), 'title':str(item.get('title') or item.get('tag') or path.name), 'kind':'image' if image else 'video', 'duration':round(info['duration'],3), 'width':info['width'], 'height':info['height'], 'hasAudio':info['hasAudio'], 'frames':[], 'transcript':'', 'audioContentStatus':'未做语音转写；禁止声称已听懂原声'}
        if not image and info['duration'] <= 0: raise ValueError('素材时长无效：'+row['title'])
        for at in ([0.0] if image else [info['duration']*.1, info['duration']*.5, info['duration']*.9]):
            frame=work/('%03d_%03d.jpg'%(index,len(row['frames'])))
            args=[FFMPEG,'-y']
            if not image: args += ['-ss','%.4f'%at]
            run_media(args+['-i',path,'-frames:v','1','-vf','scale=512:512:force_original_aspect_ratio=decrease','-q:v','7',frame],45)
            row['frames'].append(round(at,3))
            parts += [{'type':'text','text':'素材ID %s；时间点 %.3fs'%(item['id'],at)}, {'type':'image_url','image_url':{'url':'data:image/jpeg;base64,'+base64.b64encode(frame.read_bytes()).decode('ascii')}}]
        subtitles = next((path.with_suffix(ext) for ext in ('.srt','.vtt') if path.with_suffix(ext).is_file()),None)
        if subtitles: row['transcript']=subtitles.read_text(encoding='utf-8-sig',errors='replace')[:10000]
        elif any(s.get('codec_type')=='subtitle' for s in info['streams']):
            result=run_process([FFMPEG,'-v','error','-i',str(path),'-map','0:s:0','-f','srt','-'],capture_output=True,text=True,timeout=40)
            if result.returncode==0: row['transcript']=result.stdout[:10000]
        if not image:
            measured=run_process([FFMPEG,'-hide_banner','-i',str(path),'-t','30','-vf','blackdetect=d=0.25:pix_th=0.08','-an','-f','null','-'],capture_output=True,text=True,timeout=60)
            row['qualitySignals']={'blackIntervals':re.findall(r'black_start:[0-9.]+ black_end:[0-9.]+ black_duration:[0-9.]+',measured.stderr), 'measurementSeconds':min(30,info['duration']), 'shakeStatus':'仅关键帧抽样，抖动判断待连续画面复核'}
        if row['transcript']: row['audioContentStatus']='提供实际字幕文本；未验证字幕与原声逐字对应'
        summaries.append(row)
    return summaries,parts

def parse_json(raw):
    text=str(raw).strip(); start=text.find('{'); end=text.rfind('}')
    if start<0 or end<start: raise ValueError('AI 未返回 JSON 对象')
    value=json.loads(text[start:end+1])
    if not isinstance(value,dict): raise ValueError('AI JSON 必须为对象')
    return value

def atempo_chain(ratio):
    ratio=max(.01,number(ratio,1)); filters=[]
    while ratio>2: filters.append('atempo=2'); ratio/=2
    while ratio<.5: filters.append('atempo=0.5'); ratio/=.5
    return ','.join(filters+['atempo=%.8f'%ratio])
