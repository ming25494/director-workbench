"""Self-contained Jianying plaintext draft writer; Python stdlib and FFprobe only."""
from __future__ import annotations

import copy
import hashlib
import json
import math
import shutil
import time
import uuid
from pathlib import Path

from .edit_media import probe


def _id():
    return uuid.uuid4().hex


def _micros(value):
    text = str(value)
    seconds = float(text[:-1]) if text.endswith('s') else float(value) / 1000000
    if not math.isfinite(seconds) or seconds < 0:
        raise ValueError('草稿时间必须是非负有限数')
    return round(seconds * 1000000)


class DraftProject:
    """Write the tracks used by remix/post without a host-specific skill path."""

    def __init__(self, name, width, height, drafts_root, overwrite=False):
        if not name or Path(name).name != name:
            raise ValueError('草稿名称应为单个目录名')
        self.path = Path(drafts_root).resolve() / name
        self.path.mkdir(parents=True, exist_ok=True)
        if (self.path / 'draft_content.json').exists() and not overwrite:
            raise FileExistsError(str(self.path))
        self.template = json.loads(Path(__file__).with_name('jianying_template.json').read_text(encoding='utf-8'))
        self.document = copy.deepcopy(self.template['document'])
        self.document.update(id=str(uuid.uuid4()).upper(), name=name, duration=0,
                             create_time=int(time.time()*1000), update_time=int(time.time()*1000))
        self.document['canvas_config'].update(width=int(width), height=int(height))
        self.tracks = {}
        self.asset_cache = {}

    def ensure_track(self, kind, name):
        if name not in self.tracks:
            track = copy.deepcopy(self.template['tracks'][kind])
            track.update(id=_id(), name=name, segments=[])
            self.tracks[name] = track
            self.document['tracks'].append(track)
        elif self.tracks[name]['type'] != kind:
            raise ValueError('同名轨道类型不同：' + name)
        return self.tracks[name]

    def _material(self, source, kind):
        source = Path(source).resolve()
        if not source.is_file():
            raise FileNotFoundError(str(source))
        cache_key = (str(source), kind)
        if cache_key in self.asset_cache:
            return self.asset_cache[cache_key]
        info = probe(source)
        directory = self.path / 'materials'
        directory.mkdir(exist_ok=True)
        target = directory / (hashlib.sha256(str(source).encode()).hexdigest()[:24] + source.suffix.lower())
        if source != target:
            shutil.copy2(source, target)
        group = 'videos' if kind == 'video' else 'audios'
        material = copy.deepcopy(self.template['materials'][group])
        mid = _id()
        material.update(id=mid, path=str(target), local_material_id=target.stem,
                        duration=max(1, round(info['duration']*1000000)))
        if kind == 'video':
            material.update(material_id=mid, material_name=target.name,
                            width=info['width'], height=info['height'])
        else:
            material.update(music_id=mid, name=target.name)
        self.document['materials'][group].append(material)
        self.asset_cache[cache_key] = material
        return material

    def _segment(self, kind, name, mid, start, duration, source_start=0):
        track = self.ensure_track(kind, name)
        if duration <= 0:
            raise ValueError('草稿片段时长必须大于零')
        for old in track['segments']:
            span = old['target_timerange']
            if start < span['start']+span['duration'] and start+duration > span['start']:
                raise ValueError('草稿片段重叠：' + name)
        seg = copy.deepcopy(self.template['segments'][kind])
        seg.update(id=_id(), material_id=mid, target_timerange={'start':start,'duration':duration},
                   source_timerange=None if kind == 'text' else {'start':source_start,'duration':duration})
        if kind in ('video', 'audio'):
            speed = copy.deepcopy(self.template['materials']['speeds'])
            speed.update(id=_id(), speed=1.0)
            self.document['materials']['speeds'].append(speed)
            seg['extra_material_refs'] = [speed['id']]
        track['segments'].append(seg)
        track['segments'].sort(key=lambda s:s['target_timerange']['start'])
        self.document['duration'] = max(self.document['duration'], start+duration)
        return seg

    def add_clip(self, media_path, source_start, duration, target_start='0s', track_name='视频轨'):
        material = self._material(media_path, 'video')
        source_us = _micros(source_start)
        available = material['duration']-source_us
        duration_us = min(_micros(duration), available)
        return self._segment('video', track_name, material['id'], _micros(target_start), duration_us, source_us)

    def add_media_safe(self, media_path, start_time='0s', duration=None, track_name='人声轨'):
        material = self._material(media_path, 'audio')
        duration_us = material['duration'] if duration is None else min(_micros(duration),material['duration'])
        return self._segment('audio', track_name, material['id'], _micros(start_time), duration_us)

    def add_text_simple(self, text, start_time='0s', duration='3s', track_name='字幕轨'):
        material = copy.deepcopy(self.template['materials']['texts'])
        content = json.loads(material['content'])
        content['text'] = str(text)
        for style in content['styles']:
            style['range'] = [0,len(str(text).encode('utf-16-le'))//2]
        material.update(id=_id(), content=json.dumps(content,ensure_ascii=False))
        self.document['materials']['texts'].append(material)
        return self._segment('text', track_name, material['id'], _micros(start_time), _micros(duration))

    def save(self):
        raw = json.dumps(self.document,ensure_ascii=False,indent=2)
        for name in ('draft_content.json','draft_info.json'):
            (self.path/name).write_text(raw,encoding='utf-8')
        meta = {'draft_id':self.document['id'],'draft_name':self.path.name,
                'draft_fold_path':str(self.path),'draft_root_path':str(self.path.parent),
                'draft_cover':'','draft_materials':[{'type':t,'value':[]} for t in (0,1,2,3,6,7,8)],
                'tm_duration':self.document['duration'],'tm_draft_modified':int(time.time()*1000000)}
        (self.path/'draft_meta_info.json').write_text(json.dumps(meta,ensure_ascii=False,indent=2),encoding='utf-8')
        return {'status':'SUCCESS','draft_path':str(self.path)}
