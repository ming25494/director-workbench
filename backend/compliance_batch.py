"""Asynchronous preflight and evidence-based visual/text/rhythm similarity; stdlib only."""
from __future__ import annotations

import base64
import hashlib
import math
import re
import threading
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .compliance_audit import audit
from .edit_media import FFMPEG, media_path, probe
from .media_runtime import run as run_media
from .store import make_id, now_iso, store

_ACTIVE = set()
_LOCK = threading.Lock()
COLLECTIONS = ('cloud_assets', 'generations', 'post_sources', 'remix_clips', 'storyboard_pool', 'audit_temp_assets')


def assets():
    result = {}
    for collection in COLLECTIONS:
        for item in store.list_items(collection):
            if item.get('id'):
                result.setdefault(str(item['id']), dict(item, _collection=collection))
    for batch in store.list_items('remix_batches'):
        for output in batch.get('items') or []:
            key='remix_output_'+batch['id']+'_'+str(output.get('index'))
            result[key]={'id':key,'title':str(batch.get('name') or '混剪')+' · '+str(output.get('mp4')),'previewUrl':'/api/remix/file/'+batch['id']+'/'+str(output.get('mp4')),'kind':'video','_collection':'remix_outputs'}
    for canvas in store.list_items('canvas_graphs'):
        for node in canvas.get('nodes') or []:
            if node.get('outputUrl'):
                key='canvas_output_'+canvas['id']+'_'+node['id']
                result[key]={'id':key,'title':node.get('title') or key,'previewUrl':node['outputUrl'],'kind':node.get('outputKind') or 'image','_collection':'canvas_graphs'}
    return result


def account_for(item):
    if item.get('accountId'):
        return str(item['accountId'])
    key=str(item.get('sourceKey') or '')
    if key.startswith('qc:'):
        from .cloud_vault import DEFAULT_QC_ACCOUNT_ID
        pieces=key.split(':')
        return pieces[1] if len(pieces)>=3 else DEFAULT_QC_ACCOUNT_ID
    return ''


def shot_rows(item):
    value=item.get('shots') or item.get('segments') or []
    return value if isinstance(value,list) else []


def transcript(item):
    parts = [str(item[k]) for k in ('transcript', 'voiceover', 'subtitle', 'text', 'scriptText') if isinstance(item.get(k), str)]
    for shot in shot_rows(item):
        if isinstance(shot, dict):
            parts.extend(str(shot[k]) for k in ('voiceover', 'subtitle', 'text') if isinstance(shot.get(k), str))
    return '\n'.join(dict.fromkeys(parts))[:30000]


def tokens(text):
    cleaned = ''.join(re.findall(r'[\w\u4e00-\u9fff]+', clean_text(text).lower()))
    return Counter(cleaned[i:i + 2] for i in range(max(0, len(cleaned) - 1)))


def text_score(left, right):
    a, b = tokens(left), tokens(right)
    if not a or not b:
        return None
    return round(100 * sum(v * b.get(k, 0) for k, v in a.items()) / math.sqrt(sum(v * v for v in a.values()) * sum(v * v for v in b.values())), 1)


# ---- 文本清洗 / 权重分层 ----
CTA_WORDS = ['点击小黄车', '小黄车', '点赞关注', '点赞', '关注', '评论', '转发', '私信', '下单', '购买', '链接', '橱窗', '主页', '领红包', '扣1', '扣一', '点关注']
FILLER_WORDS = ['这个', '那个', '然后', '就是', '所以说', '家人们', '姐妹们', '兄弟们', '其实', '非常', '特别', '给大家', '告诉大家', '啊']


def clean_text(text):
    t = str(text or '')
    t = re.sub(r'[^\w\u4e00-\u9fff，。！？、；：,.!?;:\s]', ' ', t)
    for w in FILLER_WORDS:
        t = t.replace(w, ' ')
    return re.sub(r'\s+', ' ', t).strip()


def split_text(text):
    """区分核心钩子/卖点文案与通用 CTA，避免通用促单句拉高相似度。

    同一句里既有核心内容又有 CTA 时，剥离 CTA 词后把剩余内容保留为核心。
    """
    t = clean_text(text)
    lines = [x.strip() for x in re.split(r'[\n。！？!?；;]+', t) if x.strip()]
    core_lines, cta_lines = [], []
    for line in lines:
        hit = [w for w in CTA_WORDS if w in line]
        if hit:
            cta_lines.append(line)
            rest = line
            for w in hit:
                rest = rest.replace(w, ' ')
            rest = re.sub(r'\s+', ' ', rest).strip()
            if rest:
                core_lines.append(rest)
        else:
            core_lines.append(line)
    return ' '.join(core_lines), ' '.join(cta_lines), core_lines[:3]


def _frame(path, at, crop=False):
    vf = 'crop=iw*0.85:ih*0.85,scale=9:8,format=gray' if crop else 'scale=9:8,format=gray'
    args = [FFMPEG, '-v', 'error', '-threads', '1', '-ss', str(at), '-i', str(path), '-frames:v', '1', '-vf', vf, '-f', 'rawvideo', '-']
    out = run_media(args, capture_output=True, timeout=25)
    raw = out.stdout
    if out.returncode or len(raw) != 72:
        raise ValueError('关键帧读取失败')
    dhash = sum(int(raw[y * 9 + x] > raw[y * 9 + x + 1]) << (y * 8 + x) for y in range(8) for x in range(8))
    mean = sum(raw) / len(raw)
    ahash = sum(int(raw[y * 9 + x] > mean) << (y * 8 + x) for y in range(8) for x in range(8))
    return {'dhash': str(dhash), 'ahash': str(ahash), 'mean': round(mean, 2), 'contrast': max(raw) - min(raw)}


def _frame_pair(path, at):
    """原图 + 中心 85% 裁剪双 dHash，提升对微裁切/轻度缩放/加框的鲁棒性。"""
    full = _frame(path, at, crop=False)
    cropped = _frame(path, at, crop=True)
    return {
        'dhash': full['dhash'], 'ahash': full['ahash'], 'mean': full['mean'], 'contrast': full['contrast'],
        'cdhash': cropped['dhash'], 'cahash': cropped['ahash'], 'ccontrast': cropped['contrast'],
    }


def signature(item):
    result = {
        'id': str(item.get('id') or ''), 'text': transcript(item), 'frames': [], 'hookFrames': [],
        'coreText': '', 'ctaText': '', 'hookText': '', 'rhythm': [], 'notes': [], 'digest': '',
    }
    if item.get('_script'):
        result['notes'].append('脚本输入未提供画面')
        return result
    try:
        path = media_path(item)
        stat = path.stat()
        sidecars=[path.with_suffix('.srt'),path.with_suffix('.vtt'),path.with_name(path.stem+'_subtitles.srt')]
        sidecar=next((p for p in sidecars if p.is_file()),None)
        sidecar_key=str(sidecar.stat().st_mtime_ns) if sidecar else ''
        cache_id = 'sig_' + hashlib.sha256(('v3|' + str(path.resolve()) + '|' + str(stat.st_size) + '|' + str(stat.st_mtime_ns) + '|' + sidecar_key + '|' + str(shot_rows(item))).encode()).hexdigest()[:32]
        cached = store.get_item('media_signatures', cache_id)
        if cached:
            return dict(cached['signature'], id=result['id'], text=result['text'] or cached['signature'].get('text', ''))
        info = probe(path)
        duration = info['duration']
        result['duration'] = round(duration, 3)
        hasher = hashlib.sha256()
        with path.open('rb') as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b''):
                hasher.update(chunk)
        result['digest'] = hasher.hexdigest()
        image = (item.get('kind') or item.get('mediaKind')) == 'image' or path.suffix.lower() in ('.jpg', '.png', '.jpeg', '.webp')
        if image:
            result['frames'] = [_frame_pair(path, 0)]
        else:
            # 前 3s 钩子专项抽帧（0.3/1.0/2.0/2.8s）+ 全片多点关键帧（6~12 帧）
            hook_times = [t for t in (0.3, 1.0, 2.0, 2.8) if t < duration]
            result['hookFrames'] = [_frame_pair(path, t) for t in hook_times]
            n = min(12, max(6, int(duration) or 6))
            result['frames'] = [_frame_pair(path, duration * (i + 0.5) / n) for i in range(n)]
        if not result['text']:
            if sidecar:
                result['text'] = re.sub(r'\d{2}:\d{2}:\d{2}[,.]\d{3}\s*-->[^\n]+|^\d+\s*$', '', sidecar.read_text(encoding='utf-8-sig', errors='replace'), flags=re.M)[:30000]
        core, cta, hook_lines = split_text(result['text'])
        result['coreText'] = core
        result['ctaText'] = cta
        result['hookText'] = ' '.join(hook_lines)
        beats = []
        for shot in shot_rows(item):
            if not isinstance(shot, dict):
                continue
            try:
                value = float(shot.get('duration') or float(shot.get('outSec', shot.get('end', 0))) - float(shot.get('inSec', shot.get('start', 0))))
                if value > 0:
                    beats.append(value)
            except (TypeError, ValueError):
                continue
        if not beats and not image and duration > 0:
            scan = min(90, duration)
            out = run_media([FFMPEG, '-hide_banner', '-threads', '1', '-i', str(path), '-t', str(scan), '-vf', "scale=160:-2,fps=6,select='gt(scene,0.32)',showinfo", '-an', '-f', 'null', '-'], capture_output=True, text=True, timeout=70)
            if out.returncode == 0:
                cuts = [0.] + sorted(set(float(x) for x in re.findall(r'pts_time:([0-9.]+)', out.stderr) if 0 < float(x) < scan)) + [scan]
                beats = [round(b - a, 3) for a, b in zip(cuts, cuts[1:]) if b - a > .05]
                if duration > 90:
                    result['notes'].append('节奏只检测前 90 秒')
        result['rhythm'] = beats
        if not result['text']:
            result['notes'].append('没有可读取字幕或口播文本；文本相似度维度缺失（未做语音转写/OCR），请在结果卡查看真实状态')
        if not beats:
            result['notes'].append('分镜节奏未取得')
        store.upsert_item('media_signatures', {'id': cache_id, 'signature': result}, 'sig')
    except Exception as exc:
        result['notes'].append('媒体证据未完成：' + str(exc)[:180])
    return result


def _frame_similarity(x, y):
    if min(x.get('contrast', 0), y.get('contrast', 0)) < 12:
        return None

    def ham(k):
        a, b = x.get(k), y.get(k)
        if not a or not b:
            return 32
        return bin(int(a) ^ int(b)).count('1')

    full = max(0., 100 - (ham('dhash') * .65 + ham('ahash') * .35) / 64 * 100 - abs(x.get('mean', 0) - y.get('mean', 0)) / 255 * 20)
    crop = max(0., 100 - (ham('cdhash') * .65 + ham('cahash') * .35) / 64 * 100)
    return round(max(full, crop), 1)


def _rhythm_score(left, right):
    """归一化 + LCS 对齐，并强调前缀钩子节奏，避免插入 1 镜导致整条归零。"""
    if not left or not right or len(left) < 2 or len(right) < 2:
        return None
    na = [x / sum(left) for x in left]
    nb = [x / sum(right) for x in right]
    la = [round(x, 1) for x in na]
    lb = [round(x, 1) for x in nb]
    m, n = len(la), len(lb)
    dp = [[0] * (n + 1) for _ in range(m + 1)]
    for i in range(1, m + 1):
        for j in range(1, n + 1):
            dp[i][j] = dp[i - 1][j - 1] + 1 if abs(la[i - 1] - lb[j - 1]) <= 0.02 else max(dp[i - 1][j], dp[i][j - 1])
    coverage = 2 * dp[m][n] / (m + n)
    hook_boost = max(0., 1 - abs(na[0] - nb[0]) * 3)
    return round(max(0., 100 * (0.6 * coverage + 0.4 * hook_boost)), 1)


def _grade(exact, hook, visual, core, cta, rhythm):
    strong = lambda v: v is not None and v >= 75
    mid = lambda v: v is not None and v >= 55
    if exact or (strong(visual) and strong(core)):
        return '原片搬运'
    if strong(hook) and (strong(visual) or strong(core)):
        return '前 3s 撞车'
    if mid(hook) or mid(visual) or mid(core) or mid(rhythm):
        return '同模板二创'
    return '无显著相似'


def compare(a, b):
    exact = bool(a.get('digest') and a['digest'] == b.get('digest'))
    # 1) 前 3s 钩子专项
    hook = None
    if a.get('hookFrames') and b.get('hookFrames'):
        vals = [_frame_similarity(x, y) for x, y in zip(a['hookFrames'], b['hookFrames'])]
        measured = [v for v in vals if v is not None]
        if measured:
            hook = round(sum(measured) / len(measured), 1)
    # 2) 全片多点 + 双 dHash
    visual = None
    if exact:
        visual = 100.
    elif a.get('frames') and b.get('frames'):
        vals = []
        for i, x in enumerate(a['frames']):
            y = b['frames'][min(len(b['frames']) - 1, round(i * (len(b['frames']) - 1) / max(1, len(a['frames']) - 1)))]
            vals.append(_frame_similarity(x, y))
        measured = [v for v in vals if v is not None]
        if measured:
            visual = round(sum(measured) / len(measured), 1)
    # 3) 文本权重分层
    core = text_score(a.get('coreText'), b.get('coreText')) if a.get('coreText') and b.get('coreText') else None
    cta = text_score(a.get('ctaText'), b.get('ctaText')) if a.get('ctaText') and b.get('ctaText') else None
    if core is None:
        core = text_score(a.get('text'), b.get('text'))
    # 4) 节奏对齐
    rhythm = _rhythm_score(a.get('rhythm'), b.get('rhythm'))
    dimensions = {'visual': visual, 'coreText': core, 'ctaText': cta, 'structure': rhythm, 'hook': hook}
    values = [(v, w) for v, w in (
        (hook, .25), (visual, .3), (core, .3), (cta, .05), (rhythm, .1),
    ) if v is not None]
    score = 100. if exact else (round(sum(v * w for v, w in values) / sum(w for _, w in values), 1) if values else None)
    grade = _grade(exact, hook, visual, core, cta, rhythm)
    return {
        'score': score, 'dimensions': dimensions, 'hookSimilarity': hook,
        'coreTextSimilarity': core, 'ctaSimilarity': cta, 'grade': grade,
        'exactFileMatch': exact, 'evidenceCount': len(values),
    }


def start_batch(body):
    ids = body.get('assetIds') or []
    scripts = body.get('scripts') or []
    if not isinstance(ids, list) or not isinstance(scripts, list) or not 1 <= len(ids) + len(scripts) <= 50:
        raise ValueError('请选择 1–50 条素材或脚本')
    all_items = assets()
    missing = [str(x) for x in ids if str(x) not in all_items]
    if missing:
        raise ValueError('素材不存在：' + '、'.join(missing[:3]))
    selected = [all_items[key] for key in dict.fromkeys(str(x) for x in ids)]
    for i, script in enumerate(scripts):
        if isinstance(script, str):
            script = {'text': script}
        if not isinstance(script, dict):
            raise ValueError('脚本需为文本或对象')
        selected.append(dict(script, id='script_' + str(i + 1), title=str(script.get('title') or '脚本 %s' % (i + 1)), _script=True))
    # A preflight compares against the complete library regardless of the selected asset's account.
    references = [x for x in all_items.values() if x['_collection'] in ('cloud_assets','post_sources','generations','remix_clips','storyboard_pool','remix_outputs','canvas_graphs')]
    run_id = make_id('audit')
    record = {'id': run_id, 'status': 'queued', 'total': len(selected), 'done': 0, 'referenceTotal': len(references), 'items': [], 'createdAt': now_iso()}
    with _LOCK:
        if len(_ACTIVE) >= 2:
            raise ValueError('已有两个批次正在检测，请完成后重试')
        _ACTIVE.add(run_id)
    store.upsert_item('compliance_runs', record, 'audit')
    threading.Thread(target=_run, args=(record, selected, references, body), daemon=True).start()
    return {'ok': True, 'runId': run_id, 'status': 'queued', 'total': len(selected)}


def _run(record, selected, references, body):
    def save(**patch):
        record.update(patch)
        store.upsert_item('compliance_runs', record, 'audit')
    try:
        save(status='fingerprinting', message='读取全部账户云库、本地素材、历史成片与本批视频的媒体证据')
        pool_items = {x['id']: x for x in references + selected}
        signatures = {}
        with ThreadPoolExecutor(max_workers=3) as pool:
            for i, sig in enumerate(pool.map(signature, pool_items.values())):
                signatures[sig['id']] = sig
                save(fingerprintsDone=i + 1, fingerprintsTotal=len(pool_items))
        save(status='auditing', message='合规规则与三维查重联合检测')
        def review(item):
            sig = signatures[item['id']]
            frames = []
            if body.get('deepReview', True) and not item.get('_script'):
                try:
                    from .edit_media import FFMPEG, media_path, probe
                    if FFMPEG and (item.get('kind') or item.get('mediaKind') or 'video') == 'video':
                        import tempfile
                        path = media_path(item)
                        duration = float(probe(path).get('duration') or 0)
                        if duration > 0:
                            with tempfile.TemporaryDirectory(prefix='audit_visual_') as folder:
                                for i, ratio in enumerate((0.08, 0.5, 0.9), 1):
                                    target = Path(folder) / ('frame_%d.jpg' % i)
                                    proc = run_media([FFMPEG, '-v', 'error', '-threads', '1', '-ss', '%.3f' % (duration * ratio), '-i', str(path), '-frames:v', '1', '-vf', 'scale=640:-2', '-q:v', '5', str(target)], capture_output=True, timeout=35)
                                    if proc.returncode == 0 and target.is_file():
                                        frames.append('data:image/jpeg;base64,' + base64.b64encode(target.read_bytes()).decode('ascii'))
                except Exception:
                    pass
            deep_review = bool(body.get('deepReview', True))
            platform = str(body.get('platform') or 'douyin').strip().lower()
            report = audit({'targetType': 'script' if item.get('_script') else 'video', 'platform': platform, 'category': body.get('category') or item.get('category') or item.get('videoCategory') or '', 'productId': body.get('productId') or item.get('productId') or '', 'text': sig['text'] or str(item.get('title') or ''), 'location': '口播/字幕文本' if sig['text'] else '素材标题（未取得口播）', 'shots': shot_rows(item), 'deepReview': deep_review, 'frameUrls': frames})
            matches = []
            for other in {x['id']:x for x in references + selected}.values():
                if other['id'] == item['id']:
                    continue
                comparison = compare(sig, signatures[other['id']])
                if comparison['score'] is not None:
                    matches.append(dict(comparison, sourceId=other['id'], sourceTitle=other.get('title') or other.get('tag') or other['id']))
            matches.sort(key=lambda x: x['score'], reverse=True)
            top = matches[0] if matches else {
                'score': None, 'dimensions': {'visual': None, 'coreText': None, 'ctaText': None, 'structure': None, 'hook': None},
                'sourceId': '', 'sourceTitle': '', 'evidenceCount': 0, 'grade': '无显著相似', 'hookSimilarity': None,
            }
            grade = top.get('grade') or '无显著相似'
            grade_suggestion = {
                '原片搬运': '全片高度相似，按原片搬运处理：需实质性重制画面与口播后再送审。',
                '前 3s 撞车': '前 3s 钩子撞车：建议只替换开头钩子镜头与首句口播，中后段可保留。',
                '同模板二创': '仅结构/节奏相似，属同模板二创，可结合规则层结果自行判断。',
                '无显著相似': '当前证据未达到提醒阈值；缺失维度仍需补齐。',
            }.get(grade, '当前证据未达到提醒阈值；缺失维度仍需补齐。')
            duplicate = dict(
                top, matches=matches[:5],
                comparedCount=len(references) - int(any(x['id'] == item['id'] for x in references)),
                notes=sig['notes'], grade=grade, hookSimilarity=top.get('hookSimilarity'),
                coreTextSimilarity=top.get('coreTextSimilarity'), ctaSimilarity=top.get('ctaSimilarity'),
                suggestion=grade_suggestion,
            )
            semantic = report.get('semanticReview') or {}
            unresolved = bool(report['counts']['medium'] or (deep_review and not semantic.get('available')) or (not sig['text'] and not frames and not shot_rows(item)))
            can_upload = False if report['counts']['high'] else (None if unresolved else True)
            upload_decision = '❌ 高风险拦截' if can_upload is False else ('⚠️ 需补证/微修' if can_upload is None else '✅ 预筛通过，可正常上传')
            row = {'assetId': item['id'], 'title': item.get('title') or item.get('tag') or item['id'], 'compliance': report, 'duplicate': duplicate, 'text': sig['text'], 'evidenceNotes': sig['notes'], 'canUpload': can_upload, 'uploadDecision': upload_decision}
            if item.get('_collection') == 'audit_temp_assets':
                row['temporary'] = True
            if item.get('_collection') == 'cloud_assets':
                fresh = store.get_item('cloud_assets', item['id'])
                if fresh:
                    store.upsert_item('cloud_assets', dict(fresh, complianceAudit=report, duplicateAudit=duplicate, auditRunId=record['id']), 'cv')
            return row
        with ThreadPoolExecutor(max_workers=3) as pool:
            for result in pool.map(review, selected):
                record['items'].append(result)
                save(done=len(record['items']))
        high = sum(x['compliance']['counts']['high'] > 0 for x in record['items'])
        duplicate = sum(x['duplicate']['score'] is not None and x['duplicate']['score'] >= 70 for x in record['items'])
        front3 = sum(x['duplicate'].get('grade') == '前 3s 撞车' for x in record['items'])
        clear = sum(x.get('canUpload') is True and (x['duplicate']['score'] is None or x['duplicate']['score'] < 70) for x in record['items'])
        save(status='done', message='检测完成；相似度是本地证据指标，不代表平台审核结论', summary={'total': len(selected), 'high': high, 'duplicate': duplicate, 'front3Collision': front3, 'clear': clear, 'review': len(selected) - clear}, finishedAt=now_iso())
    except Exception as exc:
        save(status='failed', error=str(exc)[:600])
    finally:
        with _LOCK:
            _ACTIVE.discard(record['id'])


def get_run(run_id):
    record = store.get_item('compliance_runs', run_id)
    if record and record['status'] not in ('done', 'failed', 'interrupted'):
        with _LOCK:
            active = run_id in _ACTIVE
        if not active:
            record.update(status='interrupted', error='服务重启使此批检测中断，请重新检测')
    return record


def auto_audit_item(collection: str, item_id: str, platform: str = 'douyin') -> dict | None:
    """对单条云端素材或混剪分镜执行确定性合规检验，自动打标「已过审」或「有风险」并记录问题与过审替代表达。"""
    item = store.get_item(collection, str(item_id))
    if not item:
        return None
    text_parts = [
        str(item.get(k) or '').strip()
        for k in ('title', 'topicTag', 'contentSummary', 'transcript', 'subtitleText', 'ocrText', 'reviewNote')
    ]
    combined = ' '.join(p for p in text_parts if p)
    use_platform = platform or ('douyin' if item.get('vault') == 'qianchuan' else 'all')
    report = audit({
        'targetType': 'video',
        'platform': use_platform,
        'category': item.get('categoryL2') or item.get('videoCategory') or '',
        'text': combined,
        'location': '素材标题与文案',
        'shots': shot_rows(item),
        'deepReview': False,
    })
    counts = report.get('counts') or {}
    high_n = int(counts.get('high') or 0)
    med_n = int(counts.get('medium') or 0)
    risk_findings = [f for f in (report.get('findings') or []) if f.get('severity') in ('high', 'medium')]
    if high_n == 0 and med_n == 0:
        item['reviewStatus'] = '已过审'
        item['complianceStatus'] = 'pass'
        item['complianceSummary'] = '审核通过'
        item['complianceIssues'] = []
    else:
        item['reviewStatus'] = '有风险'
        item['complianceStatus'] = 'risk'
        item['complianceSummary'] = f'有风险（{high_n} 高 / {med_n} 中）'
        item['complianceIssues'] = [
            {
                'quote': str(f.get('quote') or ''),
                'severity': str(f.get('severity') or 'medium'),
                'title': str(f.get('title') or ''),
                'reason': str(f.get('reason') or ''),
                'suggestion': str(f.get('suggestion') or ''),
                'safeReplacements': list(f.get('safeReplacements') or [])[:4],
            }
            for f in risk_findings[:5]
        ]
    item['compliancePlatform'] = use_platform
    item['complianceCheckedAt'] = now_iso()
    prefix = 'cv' if collection == 'cloud_assets' else 'shot'
    return store.upsert_item(collection, item, prefix=prefix)


def auto_audit_cloud_and_storyboard(platform: str = 'douyin', missing_only: bool = True) -> dict:
    """批量自动检验云端视频库与混剪素材库分镜，通过打「已过审」，有风险写入具体问题与过审替代表达。"""
    checked = passed = risked = 0
    for col in ('cloud_assets', 'storyboard_pool'):
        for item in list(store.list_items(col)):
            iid = str(item.get('id') or '')
            if not iid:
                continue
            if missing_only and item.get('complianceCheckedAt') and item.get('complianceStatus') in ('pass', 'risk'):
                continue
            use_plat = platform if platform and platform != 'auto' else ('douyin' if item.get('vault') == 'qianchuan' else 'all')
            saved = auto_audit_item(col, iid, platform=use_plat)
            if not saved:
                continue
            checked += 1
            if saved.get('complianceStatus') == 'pass':
                passed += 1
            else:
                risked += 1
    return {'ok': True, 'checked': checked, 'passed': passed, 'risked': risked}
