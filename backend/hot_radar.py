"""External JSON/CSV feed adapters and incremental discovery, with traceable source data."""
from __future__ import annotations
import csv
import hashlib
import io
import json
import math
import re
import urllib.error
import urllib.parse
import urllib.request
from .store import store, now_iso

CATEGORIES = {
    '家居日用': ['保鲜袋/锁鲜袋', '真空压缩袋', '收纳整理', '免打孔挂钩', '厨卫清洁', '晾晒衣架', '拖把工具', '居家百货'],
    '滋补保健': ['传统滋补', '养生茶饮', '益生菌', '胶原蛋白', '营养膳食', '轻食代餐'],
    '美妆个护': ['面部护肤', '身体洗护', '洗脸巾', '彩妆香氛', '口腔护理'],
    '食品饮料': ['休闲零食', '肉蛋生鲜', '冲饮咖啡', '茶饮乳品', '粮油调味'],
    '3C数码': ['厨房小电', '生活家电', '个护小电', '手机配件', '电脑办公'],
    '服饰鞋包': ['男装', '女装', '内衣家居服', '鞋靴', '箱包配饰'],
    '母婴宠物': ['婴童食品', '童装童鞋', '母婴用品', '宠物食品', '宠物用品'],
    '运动户外': ['运动服饰', '健身器材', '露营出行', '户外装备'],
    '汽车用品': ['车载电器', '汽车内饰', '汽车清洁'],
    '图书文教': ['图书音像', '文具教具', '教育用品'],
    '珠宝配饰': ['珠宝首饰', '钟表眼镜', '时尚配饰'],
    '鲜花园艺': ['鲜花绿植', '园艺工具'],
}
PLATFORMS = {'douyin': '抖音（巨量创意 / 考古加）'}
CAT_ALIASES = {'健康滋补':'滋补保健', '食品生鲜':'食品饮料', '数码家电':'3C数码', '母婴童装':'母婴宠物'}

# 爆款素材判定界限（满足任一硬指标即认定为爆款；含抖音点赞/评论/收藏与千川投放指标）
VIRAL_THRESHOLDS = {
    'minDigg': 5000,         # 点赞 >= 5,000
    'minCollect': 500,       # 收藏 >= 500
    'minComment': 200,       # 评论 >= 200
    'minInteract': 6000,     # 综合互动(点赞 + 收藏*2 + 评论*2) >= 6,000
    'minCost': 5000.0,       # 投流消耗 >= 5,000 元
    'minHeat': 50000.0,      # 热度/播放 >= 50,000
    'minRoi': 2.0,           # ROI >= 2.0（且消耗 >= 1,000 元）
    'minRoiCost': 1000.0,
    'minPlay3s': 0.35,       # 3秒完播率 >= 35%
}


def _rate(value):
    n = number(value)
    if n is None:
        return None
    return n / 100.0 if n > 1.0 else n


def evaluate_viral(item):
    """依据点赞/评论/收藏及投流指标判定是否为爆款，返回 (is_viral, reasons)。"""
    digg = number(item.get('diggCount'))
    comment = number(item.get('commentCount'))
    collect = number(item.get('collectCount'))
    cost = number(item.get('qcCost'))
    heat = number(item.get('heat'))
    roi = number(item.get('qcRoi'))
    play3s = _rate(item.get('qcPlay3s'))
    reasons = []
    if digg is not None and digg >= VIRAL_THRESHOLDS['minDigg']:
        reasons.append(f'点赞≥{VIRAL_THRESHOLDS["minDigg"]}')
    if collect is not None and collect >= VIRAL_THRESHOLDS['minCollect']:
        reasons.append(f'收藏≥{VIRAL_THRESHOLDS["minCollect"]}')
    if comment is not None and comment >= VIRAL_THRESHOLDS['minComment']:
        reasons.append(f'评论≥{VIRAL_THRESHOLDS["minComment"]}')
    if any(x is not None for x in (digg, collect, comment)):
        score = (digg or 0) + (collect or 0) * 2 + (comment or 0) * 2
        if score >= VIRAL_THRESHOLDS['minInteract'] and not reasons:
            reasons.append(f'综合互动≥{VIRAL_THRESHOLDS["minInteract"]}')
    if cost is not None and cost >= VIRAL_THRESHOLDS['minCost']:
        reasons.append(f'消耗≥{int(VIRAL_THRESHOLDS["minCost"])}')
    if heat is not None and heat >= VIRAL_THRESHOLDS['minHeat']:
        reasons.append(f'热度≥{int(VIRAL_THRESHOLDS["minHeat"])}')
    if roi is not None and roi >= VIRAL_THRESHOLDS['minRoi'] and (cost is None or cost >= VIRAL_THRESHOLDS['minRoiCost']):
        reasons.append(f'ROI≥{VIRAL_THRESHOLDS["minRoi"]}')
    if play3s is not None and play3s >= VIRAL_THRESHOLDS['minPlay3s']:
        reasons.append(f'3秒完播≥{int(VIRAL_THRESHOLDS["minPlay3s"]*100)}%')
    has_any_metric = any(x is not None for x in (digg, comment, collect, cost, heat, roi, play3s))
    return bool(reasons), (reasons if reasons else (['未达爆款要求'] if has_any_metric else ['缺少互动/消耗指标']))


def number(value):
    try:
        n=float(str(value).replace(',','').replace('%',''))
        return n if math.isfinite(n) else None
    except (ValueError,TypeError):
        return None


def platform_id(value):
    text=str(value or '').lower()
    for key, words in {'douyin':('douyin','抖音','巨量'), 'xiaohongshu':('xiaohongshu','小红书','聚光'), 'kuaishou':('kuaishou','快手'), 'channels':('channels','视频号','微信'), 'tiktok':('tiktok',)}.items():
        if any(x in text for x in words):
            return key
    return text


def fingerprint(item):
    return ''.join(ch for ch in str(item.get('title') or '').lower() if ch.isalnum())


def identities(item):
    platform=platform_id(item.get('platform') or 'douyin')
    keys={str(item[k]) for k in ('sourceKey','sourceUrl','videoUrl','previewUrl') if item.get(k)}
    for name in ('assetId','sourceId','materialId'):
        if item.get(name):
            keys.add(platform+':'+str(item[name]))
    source=str(item.get('sourceKey') or '')
    if source.startswith('qc:'):
        keys.add('douyin:'+source.rsplit(':',1)[-1])
    return keys


def list_radar(category='', period='7d', limit=20, keyword='', platform='douyin', subcategory='', only_new=False, viral_only=False, capture_date='', has_video=False):
    period=period if period in ('7d','30d') else '7d'
    try:
        limit=max(1,min(500,int(limit or 20)))
    except (TypeError,ValueError):
        limit=20
    # 当前阶段仅采集与展示抖音平台素材
    selected_platforms={'douyin'}
    category=CAT_ALIASES.get(category,category)
    wanted_date=str(capture_date or '').strip()[:10]
    library=store.list_items('cloud_assets')
    known_keys=set().union(*(identities(x) for x in library)) if library else set()
    known_titles={fingerprint(x) for x in library if fingerprint(x)}
    rows=[]; seen=set()
    # 自动清理超过 24 小时且未保存到素材库/爆点库的旧热点素材
    purge_expired_unsaved_radar(24.0)
    # Discovery rows exclusively originate in imported/synchronized external records.
    for item in store.list_items('hot_radar'):
        cat1=CAT_ALIASES.get(str(item.get('categoryL1') or item.get('themeCategory') or ''),str(item.get('categoryL1') or item.get('themeCategory') or ''))
        cat2=str(item.get('categoryL2') or item.get('subcategory') or '')
        if category and category not in ('全部','自定义') and category!=cat1:
            continue
        if subcategory:
            # 二级细类筛选：多字段匹配 + 别名拆分（兼容"保鲜袋/锁鲜袋"与数据里只写"保鲜袋"）
            hay = ' '.join(str(item.get(k) or '') for k in (
                'categoryL2', 'subcategory', 'categoryL3', 'themeCategory', 'topicCategory', 'reusableFormula', 'title',
            )).lower()
            wanted = [x.strip().lower() for x in re.split(r'[/、,，]+', str(subcategory)) if x.strip()]
            if wanted and not any(w in hay for w in wanted):
                continue
        if selected_platforms and platform_id(item.get('platform')) not in selected_platforms:
            continue
        if keyword:
            # 三级品类词：逗号/空格/顿号/斜杠分隔，任一命中即保留（OR）
            kws=[k for k in re.split(r'[,，、\s/|]+',str(keyword).strip()) if k]
            blob=json.dumps(item,ensure_ascii=False).lower()
            if kws and not any(k.lower() in blob for k in kws):
                continue
        if item.get('period') and item['period']!=period:
            continue
        if wanted_date:
            imp=str(item.get('importedAt') or item.get('observedAt') or item.get('createdAt') or '')[:10]
            if imp!=wanted_date:
                continue
        if has_video and not str(item.get('videoUrl') or '').strip():
            continue
        metric=number(item.get('heat') if item.get('heat') is not None else item.get('qcCost'))
        key=item.get('sourceKey') or item['id']
        if key in seen:
            continue
        seen.add(key)
        exists=bool(identities(item)&known_keys or fingerprint(item) in known_titles)
        if only_new and exists:
            continue
        is_viral, viral_reasons = evaluate_viral(item)
        if viral_only and not is_viral:
            continue
        rows.append(dict(item,heat=metric,alreadyInLibrary=exists,isViral=is_viral,viralReasons=viral_reasons,categoryL1=cat1,categoryL2=cat2,periodVerified=item.get('period')==period))
    rows.sort(key=lambda x:(x['isViral'], x['heat'] is not None, x['heat'] or 0),reverse=True)
    return {'ok':True,'items':[dict(x,rank=i+1) for i,x in enumerate(rows[:limit])],'total':len(rows),'viralCount':sum(1 for x in rows if x['isViral']),'viralThresholds':VIRAL_THRESHOLDS,'dataStatus':'ok' if rows else 'empty','categories':CATEGORIES,'platforms':PLATFORMS,'sources':list_sources(),'message':'爆款界限：点赞≥5000 / 收藏≥500 / 评论≥200 / 消耗≥5000 / 3秒完播≥35%；未保存进素材库/爆点库的素材满 24 小时或下一轮抓取时自动清理。'}


def _parse(raw):
    if isinstance(raw,str):
        raw=raw.lstrip('\ufeff').strip()
        if raw.startswith(('{','[')):
            data=json.loads(raw)
            if isinstance(data,list):
                return data
            for key in ('items','rows','list','data'):
                if isinstance(data.get(key),list):
                    return data[key]
                if isinstance(data.get(key),dict):
                    for sub in ('items','list','rows'):
                        if isinstance(data[key].get(sub),list):
                            return data[key][sub]
            raise ValueError('JSON 需要 items / rows / list / data 数组')
        return list(csv.DictReader(io.StringIO(raw)))
    return raw


_PROMO_TITLE = re.compile(r'快速建店|免费试用|官网|立即体验|了解更多|扫码下载|下载APP|登录注册|首页导航|直播带货 短视频带货|重磅上线即创平台|Seedance')

def _is_promo_banner(item):
    """过滤平台宣传/导航 banner，避免把站点 UI 图误当榜单素材入库。"""
    title = str(item.get('title') or '')
    if _PROMO_TITLE.search(title):
        return True
    cover = str(item.get('coverUrl') or item.get('thumbUrl') or '')
    if not item.get('videoUrl') and not item.get('previewUrl') and re.search(r'/public/|/static/|/assets/|/logo', cover, re.I):
        return True
    return False


def purge_expired_unsaved_radar(max_age_hours: float = 24.0) -> int:
    """自动清理超过 24 小时且未保存到素材库(cloud_assets)或爆点库(topics)的热点素材。"""
    import time
    cutoff = time.time() - max(0.0, float(max_age_hours)) * 3600.0
    library = store.list_items('cloud_assets') + store.list_items('topics')
    known_keys = set().union(*(identities(x) for x in library)) if library else set()
    known_titles = {fingerprint(x) for x in library if fingerprint(x)}
    removed = 0
    for item in list(store.list_items('hot_radar')):
        saved = bool(identities(item) & known_keys or fingerprint(item) in known_titles)
        if saved:
            continue
        raw_ts = str(item.get('observedAt') or item.get('createdAt') or item.get('updatedAt') or '').strip()
        if not raw_ts:
            continue
        try:
            ts = datetime.datetime.fromisoformat(raw_ts.replace('Z', '+00:00')).timestamp()
        except Exception:
            continue
        if ts < cutoff:
            store.delete_item('hot_radar', item['id'])
            removed += 1
    return removed


def purge_unsaved_radar():
    """下一轮抓取前，删除所有尚未保存到素材库(cloud_assets)的旧热点素材。"""
    library = store.list_items('cloud_assets')
    known_keys = set().union(*(identities(x) for x in library)) if library else set()
    known_titles = {fingerprint(x) for x in library if fingerprint(x)}
    removed = 0
    for item in list(store.list_items('hot_radar')):
        saved = bool(identities(item) & known_keys or fingerprint(item) in known_titles)
        if not saved:
            store.delete_item('hot_radar', item['id'])
            removed += 1
    return removed


def supplement_video_link(radar_id, video_url=''):
    """为缺少视频地址或播放失效的素材补充可播放视频链接。"""
    item = store.get_item('hot_radar', radar_id)
    if not item:
        raise ValueError('榜单素材不存在')
    url = str(video_url or '').strip()
    if not url:
        raise ValueError('请输入有效的视频播放地址（http(s)://...）')
    if not url.startswith(('https://', 'http://', '/api/')):
        raise ValueError('视频地址必须以 http://、https:// 或 /api/ 开头')
    item['videoUrl'] = url
    item['previewUrl'] = url
    item['downloadUrl'] = url
    item['linkUpdatedAt'] = now_iso()
    return store.upsert_item('hot_radar', item, prefix='radar')


def import_rows(payload):
    raw=_parse(payload.get('rows'))
    if not isinstance(raw,list) or len(raw)>10000:
        raise ValueError('榜单需为最多 10000 行的 JSON/CSV')
    if payload.get('replaceUnsaved', True):
        purge_unsaved_radar()
    existing={x.get('sourceKey'):x for x in store.list_items('hot_radar') if x.get('sourceKey')}
    saved=[]
    for row in raw:
        if not isinstance(row,dict):
            continue
        item={k:row[k] for k in ('title','coverUrl','thumbUrl','videoUrl','previewUrl','downloadUrl','themeCategory','topicCategory','categoryL1','categoryL2','categoryL3','subcategory','platform','qcCost','qcRoi','qcPlay3s','qcPlay5s','heat','diggCount','commentCount','collectCount','shareCount','period','sourceUrl','assetId','sourceId','sourceKey','jobId','reusableFormula','duration','growth','observedAt') if k in row}
        if not str(item.get('title') or '').strip():
            continue
        if _is_promo_banner(item):
            continue
        item['platform']=platform_id(item.get('platform') or payload.get('platform') or 'douyin')
        for key in ('qcCost','qcRoi','qcPlay3s','qcPlay5s','heat','diggCount','commentCount','collectCount','shareCount','duration','growth'):
            if key in item:
                item[key]=number(item[key])
        key=str(item.get('sourceKey') or item['platform']+':'+str(item.get('assetId') or item.get('sourceId') or hashlib.sha256((str(item.get('sourceUrl') or item.get('videoUrl') or '')+'|'+fingerprint(item)).encode()).hexdigest()[:24]))
        previous=existing.get(key,{})
        item=dict(previous,**item)
        item.update(sourceKey=key,dataSource=str(payload.get('sourceName') or '手动导入'),importedAt=now_iso())
        saved_item=store.upsert_item('hot_radar',item,prefix='radar')
        existing[key]=saved_item
        saved.append(saved_item)
    return saved


def list_sources():
    return [{k:v for k,v in x.items() if k not in ('headers',)} for x in store.list_items('hot_radar_sources')]


def save_source(body):
    url=str(body.get('url') or '').strip()
    parsed=urllib.parse.urlsplit(url)
    if parsed.scheme not in ('http','https') or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError('请输入 HTTP(S) JSON/CSV 数据源地址')
    platform=platform_id(body.get('platform'))
    if platform not in PLATFORMS:
        raise ValueError('请选择来源平台')
    source_id=str(body.get('id') or 'feed_'+hashlib.sha256((platform+'|'+url).encode()).hexdigest()[:20])
    existing=store.get_item('hot_radar_sources',source_id) or {}
    return store.upsert_item('hot_radar_sources',dict(existing,id=source_id,name=str(body.get('name') or PLATFORMS[platform]+' 数据源')[:100],url=url,platform=platform,enabled=bool(body.get('enabled',True)),format='json/csv',status='待同步'),'feed')


def sync_sources(body):
    selected={platform_id(x) for x in str(body.get('platform') or '').split(',') if x and x!='all'}
    sources=[x for x in store.list_items('hot_radar_sources') if x.get('enabled',True) and (not selected or x['platform'] in selected)]
    if not sources:
        return {'ok':True,'synced':0,'sources':[],'message':'未配置外部 JSON/CSV 数据源。请直接用顶部「① 启动抓取浏览器 → ③ 打开榜单 → ④ 采集当前榜单」抓取真实榜单，或在下方添加已授权数据源 / 导入榜单。'}
    reports=[]
    for source in sources:
        try:
            # Only pass explicitly supported template parameters, never execute feed content.
            substitutions={k:urllib.parse.quote(str(body.get(k) or ''),safe='') for k in ('category','subcategory','period','limit','keyword')}
            url=source['url']
            for key,value in substitutions.items():
                url=url.replace('{'+key+'}',value)
            req=urllib.request.Request(url,headers={'Accept':'application/json,text/csv','User-Agent':'DirectorWorkbench/1.0'})
            with urllib.request.urlopen(req,timeout=25) as response:
                raw=response.read(10*1024*1024+1)
                if len(raw)>10*1024*1024:
                    raise ValueError('数据源响应超过 10MB')
                data=raw.decode('utf-8-sig')
            rows=import_rows({'rows':data,'platform':source['platform'],'sourceName':source['name']})
            report={'id':source['id'],'name':source['name'],'ok':True,'count':len(rows),'status':'同步成功'}
            source.update(lastSyncAt=now_iso(),status='同步成功',lastCount=len(rows),lastError='')
        except Exception as exc:
            code=getattr(exc,'code',None)
            message='来源需要登录或授权，请通过官方导出后导入' if code in (401,403) else str(exc)[:250]
            report={'id':source['id'],'name':source['name'],'ok':False,'error':message,'status':'同步失败'}
            source.update(status='同步失败',lastError=message)
        store.upsert_item('hot_radar_sources',source,'feed')
        reports.append(report)
    return {'ok':True,'synced':sum(x.get('count',0) for x in reports),'sources':reports,'message':'已完成真实数据源同步；失败来源见明细。'}


def add_to_cloud(radar_id):
    item=store.get_item('hot_radar',radar_id)
    if not item:
        raise ValueError('榜单素材不存在')
    url=str(item.get('videoUrl') or item.get('previewUrl') or '')
    if not url.startswith(('https://','http://','/api/')):
        raise ValueError('该记录缺少可播放的视频地址，请补充数据源')
    for existing in store.list_items('cloud_assets'):
        if identities(existing)&identities(item) or fingerprint(existing)==fingerprint(item):
            return existing
    copy={k:v for k,v in item.items() if k not in ('id','createdAt','updatedAt','alreadyInLibrary')}
    local_saved=False
    local_url=url
    if url.startswith(('https://','http://')) and item.get('videoUrl'):
        try:
            import shutil
            from .edit_media import media_path, CLOUD_VAULT_DIR
            src=media_path(item)
            CLOUD_VAULT_DIR.mkdir(parents=True,exist_ok=True)
            fname=f"{radar_id}.mp4"
            dest=CLOUD_VAULT_DIR/fname
            if not dest.exists():
                shutil.copy2(src,dest)
            local_url=f"/api/cloud/file/{fname}"
            copy['localPath']=str(dest)
            local_saved=True
        except Exception:
            local_url=url
    copy.update(
        vault='hot_radar',
        kind='video',
        mediaKind='video',
        videoUrl=local_url,
        previewUrl=local_url,
        downloadUrl=local_url,
        remoteVideoUrl=str(item.get('videoUrl') or ''),
        localSaved=local_saved,
        posterUrl=item.get('thumbUrl') or item.get('coverUrl') or '',
        clipCategory='热点素材',
        reviewStatus='待审核',
        syncStatus='热点素材库 · 已保存本地' if local_saved else '热点素材库',
    )
    return store.upsert_item('cloud_assets',copy,'cv')


def delete_radar_items(ids):
    """按 ID 批量或单条删除热点素材榜记录。"""
    if isinstance(ids, str):
        ids = [ids]
    deleted = []
    seen = set()
    for raw_id in (ids or []):
        rid = str(raw_id or '').strip()
        if not rid or rid in seen:
            continue
        seen.add(rid)
        if store.delete_item('hot_radar', rid):
            deleted.append(rid)
    return {'ok': True, 'deleted': len(deleted), 'ids': deleted}
