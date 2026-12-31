"""External JSON/CSV feed adapters and incremental discovery, with traceable source data."""
from __future__ import annotations
import csv
import datetime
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
    '家居日用': ['保鲜袋/锁鲜袋', '厨房收纳', '真空压缩袋', '收纳整理', '清洁工具', '免打孔挂钩', '厨卫清洁', '晾晒衣架', '拖把工具', '居家百货'],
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


def _matches_publish_period(item, period: str) -> bool:
    """按发布日期过滤：支持 1d / 3d / 7d / 30d / all。"""
    p = str(period or 'all').strip().lower()
    if p == 'all' or p not in ('1d', '3d', '7d', '30d'):
        return True
    days = {'1d': 1, '3d': 3, '7d': 7, '30d': 30}[p]
    raw_ts = str(item.get('publishedAt') or item.get('observedAt') or item.get('importedAt') or item.get('createdAt') or '').strip()
    if raw_ts:
        try:
            dt = datetime.datetime.fromisoformat(raw_ts.replace('Z', '+00:00'))
            if dt.tzinfo is not None:
                now_dt = datetime.datetime.now(dt.tzinfo)
            else:
                now_dt = datetime.datetime.now()
            return (now_dt - dt).total_seconds() <= days * 86400
        except Exception:
            try:
                d = datetime.date.fromisoformat(raw_ts[:10])
                return (datetime.date.today() - d).days <= days
            except Exception:
                pass
    item_p = str(item.get('period') or '').strip().lower()
    if item_p in ('1d', '3d', '7d', '30d'):
        order = {'1d': 1, '3d': 3, '7d': 7, '30d': 30}
        return order[item_p] <= days
    return True


def account_identity(item):
    """返回素材的作者/账号唯一键（优先 authorId，其次 accountName / author）。"""
    for k in ('authorId', 'accountName', 'author'):
        v = str(item.get(k) or '').strip()
        if v:
            return v.lower()
    return ''


def diversify_by_accounts(rows, target_accounts: int = 0, limit: int = 50):
    """按不同账号分散采样：优先从不同账号各取高赞/高消耗爆款，避免单一账号霸榜。"""
    try:
        target_accounts = max(0, int(target_accounts or 0))
    except (TypeError, ValueError):
        target_accounts = 0
    try:
        limit = max(1, min(500, int(limit or 50)))
    except (TypeError, ValueError):
        limit = 50
    if target_accounts <= 0 or not rows:
        return list(rows[:limit])
    buckets = []
    bucket_map = {}
    for idx, row in enumerate(rows):
        akey = account_identity(row) or f'__anon_{row.get("sourceKey") or row.get("id") or idx}'
        if akey not in bucket_map:
            bucket_map[akey] = []
            buckets.append(bucket_map[akey])
        bucket_map[akey].append(row)
    selected_buckets = buckets[:target_accounts]
    out = []
    round_idx = 0
    while len(out) < limit:
        added_this_round = False
        for b in selected_buckets:
            if round_idx < len(b):
                out.append(b[round_idx])
                added_this_round = True
                if len(out) >= limit:
                    break
        if not added_this_round:
            break
        round_idx += 1
    return out


def count_distinct_accounts(rows) -> int:
    """统计结果列表覆盖的不同账号数（有作者字段按作者去重；无作者字段的条目不合并为同一账号）。"""
    seen = set()
    for idx, row in enumerate(rows or []):
        akey = account_identity(row)
        seen.add(akey if akey else f'__anon_{row.get("sourceKey") or row.get("id") or idx}')
    return len(seen)


def list_radar(category='', period='all', limit=20, keyword='', platform='douyin', subcategory='', only_new=False, viral_only=False, capture_date='', has_video=False, distinct_accounts=0):
    period = str(period or 'all').strip().lower()
    if period not in ('1d', '3d', '7d', '30d', 'all'):
        period = 'all'
    try:
        limit=max(1,min(500,int(limit or 20)))
    except (TypeError,ValueError):
        limit=20
    try:
        distinct_accounts=max(0,min(500,int(distinct_accounts or 0)))
    except (TypeError,ValueError):
        distinct_accounts=0
    # 当前阶段仅采集与展示抖音平台素材
    selected_platforms={'douyin'}
    category=CAT_ALIASES.get(category,category)
    wanted_date=str(capture_date or '').strip()[:10]
    library=store.list_items('cloud_assets')
    known_keys=set().union(*(identities(x) for x in library)) if library else set()
    known_titles={fingerprint(x) for x in library if fingerprint(x)}
    topic_packs=[p for p in store.list_items('reverse_packs') if p.get('archivedAt') or (p.get('viralAnalysis') or {}).get('topicCategory')]
    topic_keys=set().union(*(identities(x) for x in topic_packs)) if topic_packs else set()
    topic_radar_ids={str(p.get('radarId') or '') for p in topic_packs if p.get('radarId')}
    topic_titles={fingerprint({'title': p.get('displayName') or (p.get('viralAnalysis') or {}).get('title') or ''}) for p in topic_packs}
    topic_titles.discard('')
    rows=[]; seen=set()
    # 自动清理超过 24 小时且未保存到素材库/爆点库的旧热点素材
    purge_expired_unsaved_radar(24.0)
    # Discovery rows exclusively originate in imported/synchronized external records.
    for item in store.list_items('hot_radar'):
        if _is_promo_banner(item):
            continue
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
        if not _matches_publish_period(item, period):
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
        in_topics=bool(str(item.get('id') or '') in topic_radar_ids or (identities(item)&topic_keys) or fingerprint(item) in topic_titles)
        if only_new and exists:
            continue
        is_viral, viral_reasons = evaluate_viral(item)
        if viral_only and not is_viral:
            continue
        rows.append(dict(item,heat=metric,alreadyInLibrary=exists,alreadyInTopics=in_topics,isViral=is_viral,viralReasons=viral_reasons,categoryL1=cat1,categoryL2=cat2,periodVerified=item.get('period')==period))
    rows.sort(key=lambda x:(x['isViral'], x['heat'] is not None, x['heat'] or 0),reverse=True)
    picked = diversify_by_accounts(rows, distinct_accounts, limit) if distinct_accounts > 0 else rows[:limit]
    distinct_cnt = count_distinct_accounts(picked)
    return {'ok':True,'items':[dict(x,rank=i+1) for i,x in enumerate(picked)],'total':len(rows),'shown':len(picked),'distinctAccountCount':distinct_cnt,'targetDistinctAccounts':distinct_accounts,'viralCount':sum(1 for x in rows if x['isViral']),'viralThresholds':VIRAL_THRESHOLDS,'dataStatus':'ok' if picked else 'empty','categories':CATEGORIES,'platforms':PLATFORMS,'sources':list_sources(),'message':'爆款界限：点赞≥5000 / 收藏≥500 / 评论≥200 / 消耗≥5000 / 3秒完播≥35%；未保存进素材库/爆点库的素材满 24 小时或下一轮抓取时自动清理。'}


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


_PROMO_TITLE = re.compile(
    r'快速建店|免费试用|官网|立即体验|了解更多|扫码下载|下载APP|登录注册|首页导航|'
    r'直播带货 短视频带货|重磅上线即创平台|Seedance|'
    r'商务合作|产品建议|联系客服|关于我们|用户协议|隐私政策|帮助中心|意见反馈|版权所有|ICP备|营业执照|服务条款|客服热线|加入我们'
)

def _has_valid_metrics(item):
    return any(number(item.get(k)) not in (None, 0) for k in ('diggCount', 'commentCount', 'collectCount', 'shareCount', 'qcCost', 'heat', 'qcPlay3s', 'qcRoi'))

def _is_promo_banner(item):
    """过滤平台宣传/导航/页脚噪音，避免把站点 UI 文本误当榜单素材入库。"""
    title = str(item.get('title') or '').strip()
    if not title or _PROMO_TITLE.search(title):
        return True
    cover = str(item.get('coverUrl') or item.get('thumbUrl') or '')
    has_video = bool(str(item.get('videoUrl') or '').strip())
    if not has_video and not item.get('previewUrl') and re.search(r'/public/|/static/|/assets/|/logo', cover, re.I):
        return True
    if not has_video and not _has_valid_metrics(item) and len(title) <= 12 and not cover:
        return True
    return False


def _saved_radar_references():
    """返回已入云端素材库或已进爆点库(reverse_packs)的标识集合，用于 24h 清理与覆盖保护。"""
    cloud = store.list_items('cloud_assets')
    topics = [p for p in store.list_items('reverse_packs') if p.get('archivedAt') or (p.get('viralAnalysis') or {}).get('topicCategory')]
    combined = cloud + topics
    known_keys = set().union(*(identities(x) for x in combined)) if combined else set()
    known_titles = {fingerprint(x) for x in cloud if fingerprint(x)}
    for p in topics:
        for t in (p.get('displayName'), (p.get('viralAnalysis') or {}).get('title')):
            fp = fingerprint({'title': t or ''})
            if fp:
                known_titles.add(fp)
    saved_radar_ids = {str(p.get('radarId') or '') for p in topics if p.get('radarId')}
    return known_keys, known_titles, saved_radar_ids


def purge_expired_unsaved_radar(max_age_hours: float = 24.0) -> int:
    """自动清理超过 24 小时且未保存到素材库(cloud_assets)或爆点库(reverse_packs)的热点素材。"""
    if not hasattr(store, 'delete_item'):
        return 0
    import time
    cutoff = time.time() - max(0.0, float(max_age_hours)) * 3600.0
    known_keys, known_titles, saved_radar_ids = _saved_radar_references()
    removed = 0
    for item in list(store.list_items('hot_radar')):
        saved = bool(str(item.get('id') or '') in saved_radar_ids or (identities(item) & known_keys) or fingerprint(item) in known_titles)
        if saved:
            continue
        raw_ts = str(item.get('observedAt') or item.get('importedAt') or item.get('createdAt') or item.get('updatedAt') or '').strip()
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
    """下一轮抓取前，删除所有尚未保存到素材库(cloud_assets)或爆点库(reverse_packs)的旧热点素材。"""
    known_keys, known_titles, saved_radar_ids = _saved_radar_references()
    removed = 0
    for item in list(store.list_items('hot_radar')):
        saved = bool(str(item.get('id') or '') in saved_radar_ids or (identities(item) & known_keys) or fingerprint(item) in known_titles)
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
        item={k:row[k] for k in ('title','coverUrl','thumbUrl','videoUrl','previewUrl','downloadUrl','themeCategory','topicCategory','categoryL1','categoryL2','categoryL3','subcategory','platform','qcCost','qcRoi','qcPlay3s','qcPlay5s','heat','diggCount','commentCount','collectCount','shareCount','period','sourceUrl','assetId','sourceId','sourceKey','jobId','reusableFormula','duration','growth','observedAt','publishedAt','author','accountName','authorId') if k in row}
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


def add_to_topics(radar_id):
    """将热点素材一键收藏到爆点收集库（reverse_packs.json），标记 source='hot_radar'。"""
    item = store.get_item('hot_radar', radar_id)
    if not item:
        raise ValueError('榜单素材不存在')
    pack_id = f'radar_{radar_id}'
    existing = store.get_item('reverse_packs', pack_id)
    if existing and existing.get('archivedAt'):
        return existing
    is_viral, viral_reasons = evaluate_viral(item)
    title = str(item.get('title') or radar_id).strip()[:160]
    cat = str(item.get('topicCategory') or item.get('categoryL1') or '其他选题').strip() or '其他选题'
    formula = str(item.get('reusableFormula') or '').strip()
    if not formula:
        bits = [b for b in (item.get('categoryL1'), item.get('categoryL2'), item.get('dataSource')) if b]
        formula = (' · '.join(str(b) for b in bits) + ' · ' if bits else '') + title[:48]
    now = now_iso()
    pack = dict(existing or {})
    pack.update(
        id=pack_id,
        jobId=pack_id,
        radarId=str(radar_id),
        source='hot_radar',
        sourceKey=str(item.get('sourceKey') or f'radar:{radar_id}'),
        sourceUrl=str(item.get('sourceUrl') or ''),
        displayName=title,
        videoUrl=str(item.get('videoUrl') or ''),
        thumbUrl=str(item.get('thumbUrl') or item.get('coverUrl') or ''),
        duration=item.get('duration'),
        qcPlay3s=item.get('qcPlay3s'),
        qcRoi=item.get('qcRoi'),
        qcCost=item.get('qcCost'),
        analyzedWithVision=False,
        archivedAt=now,
        updatedAt=now,
        viralAnalysis={
            'title': title,
            'topicCategory': cat,
            'topicTags': [x for x in (item.get('categoryL1'), item.get('categoryL2'), item.get('categoryL3')) if x],
            'grade': 'S' if is_viral else 'A',
            'targetTrack': str(item.get('categoryL2') or item.get('categoryL1') or ''),
            'hookMechanism': title,
            'emotionalTriggers': viral_reasons,
            'retentionDrivers': f"3s完播 {item.get('qcPlay3s')}" if item.get('qcPlay3s') is not None else '',
            'commentBait': f"评论 {item.get('commentCount')}" if item.get('commentCount') is not None else '',
            'reusableFormula': formula,
            'whyItWorks': f"来自热点素材榜（{item.get('dataSource') or '抖音'}）：{' · '.join(viral_reasons)}",
            'status': 'hot_radar_saved',
        },
        scriptDetail=pack.get('scriptDetail') or {
            'coreHook': title,
            'pacingSummary': '来自热点素材榜一键收藏（如需逐镜脚本，可点击「查看原片拆解」或先去拆片）',
            'fullVoiceoverText': '',
            'rows': [],
        },
        shotPrompts=pack.get('shotPrompts') or [],
    )
    return store.upsert_item('reverse_packs', pack, prefix='rp')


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


def _select_commonality_items(payload: dict) -> list[dict]:
    """根据传入 ids / items / filters 选择参与多账号共性对比的热点素材（默认优先 5~10 个不同账号）。"""
    all_radar = store.list_items('hot_radar')
    by_id = {str(it.get('id') or ''): it for it in all_radar if it.get('id')}

    raw_ids = payload.get('ids') or []
    if isinstance(raw_ids, str):
        raw_ids = [raw_ids]
    selected: list[dict] = []
    seen_ids: set[str] = set()
    for rid in raw_ids:
        k = str(rid or '').strip()
        if k and k not in seen_ids and k in by_id:
            selected.append(by_id[k])
            seen_ids.add(k)

    if selected:
        return selected[:15]

    raw_items = payload.get('items') or []
    if isinstance(raw_items, list) and raw_items:
        candidates: list[dict] = []
        for it in raw_items:
            if not isinstance(it, dict):
                continue
            rid = str(it.get('id') or '').strip()
            candidates.append(by_id.get(rid) or it)
    else:
        f = payload.get('filters') if isinstance(payload.get('filters'), dict) else {}
        listed = list_radar(
            category=str(f.get('category') or ''),
            period=str(f.get('period') or 'all'),
            limit=50,
            keyword=str(f.get('keyword') or ''),
            platform=str(f.get('platform') or 'douyin'),
            subcategory=str(f.get('subcategory') or ''),
        )
        candidates = listed.get('items') or all_radar

    # 优先挑选不同账号的爆款素材（5~10 条）
    picked: list[dict] = []
    seen_acc: set[str] = set()
    remainder: list[dict] = []
    for it in candidates:
        acc = account_identity(it)
        if acc and acc not in seen_acc:
            seen_acc.add(acc)
            picked.append(it)
            if len(picked) >= 10:
                break
        else:
            remainder.append(it)
    if len(picked) < 5:
        for it in remainder:
            picked.append(it)
            if len(picked) >= min(10, len(candidates)):
                break
    return picked[:10]


def _extract_json_block(text: str) -> dict | None:
    raw = str(text or '').strip()
    if not raw:
        return None
    if '```' in raw:
        m = re.search(r'```(?:json)?\s*(\{[\s\S]*?\})\s*```', raw, re.IGNORECASE)
        if m:
            raw = m.group(1).strip()
    start = raw.find('{')
    end = raw.rfind('}')
    if start >= 0 and end > start:
        try:
            obj = json.loads(raw[start:end + 1])
            if isinstance(obj, dict):
                return obj
        except Exception:
            return None
    return None


def _fallback_extract_commonality(items: list[dict], accounts: list[str], category_summary: str) -> dict:
    """当 LLM 未配置或不可用时的本地关键词/高频句式兜底提炼，确保接口稳定返回 200。"""
    titles = [str(it.get('title') or '').strip() for it in items if str(it.get('title') or '').strip()]
    joined = ' '.join(titles)

    # 提取高频 #标签 与 规格数字
    tag_counts: dict[str, int] = {}
    for m in re.findall(r'#([^\s#，。！!？?]{2,14})', joined):
        tag_counts[m] = tag_counts.get(m, 0) + 1
    top_tags = [k for k, _ in sorted(tag_counts.items(), key=lambda kv: (-kv[1], kv[0]))[:6]]

    spec_matches = re.findall(r'\d+(?:\.\d+)?(?:只|个|片|抽|装|斤|克|g|ml|L|年|套|盒|袋|种规格)', joined, re.IGNORECASE)
    unique_specs: list[str] = []
    for sp in spec_matches:
        if sp not in unique_specs:
            unique_specs.append(sp)

    # 高频卖点/痛点词扫描
    domain_lexicon = [
        ('密封', '普通袋子封不严易漏气串味，换双筋加厚密封款一按锁鲜'),
        ('加厚', '薄袋一扯就破装重物就漏，加厚材质拉扯承重更耐用'),
        ('锁鲜', '食材放冰箱两天就蔫发黄，密封锁鲜更能保住新鲜口感'),
        ('串味', '冰箱肉菜混放串味严重，独立分装密封彻底告别串味'),
        ('大中小', '大中小三种规格配齐，囤肉装菜水果零食一盒全搞定'),
        ('三种规格', '大中小三种规格配齐，从零散配菜到大块生鲜全能装'),
        ('保鲜', '日常保鲜别再用普通薄袋，专业保鲜锁水防潮更省心'),
        ('收纳', '厨房台面冰箱杂乱难找，分类收纳整齐又省空间'),
        ('性价比', '大份量囤货装算下来几分钱一个，家里常备闭眼囤不心疼'),
        ('太香', '这规格配这价格真的太香了，家里用完立刻复购'),
        ('囤肉', '买回来的生鲜鲜肉直接分装冷冻，随吃随取不粘连'),
        ('防漏', '装汤水酱料也不怕滴漏，双层封口倒置实测滴水不漏'),
        ('便携', '出门带水果零食或出差收纳，轻便密封随手就能带'),
    ]
    matched_terms: list[str] = []
    matched_pains: list[str] = []
    for kw, phrase in domain_lexicon:
        if kw in joined:
            matched_terms.append(kw)
            matched_pains.append(phrase)

    core_subject = (top_tags[0] if top_tags else (category_summary.split('·')[-1].strip() if category_summary else '这款爆款好物'))
    spec_hint = ' / '.join(unique_specs[:2]) if unique_specs else '多规格大份量'

    pain_scripts: list[str] = []
    for p in matched_pains[:3]:
        if p not in pain_scripts:
            pain_scripts.append(p)
    if len(pain_scripts) < 2:
        pain_scripts.append(f'还在为{core_subject}不好用、消耗快发愁？试试这款{spec_hint}升级款，一次解决日常痛点')
    if len(pain_scripts) < 3:
        pain_scripts.append(f'别再花冤枉钱买单薄小包装了，{spec_hint}配齐算下来超划算，家里常备闭眼冲')
    pain_scripts = pain_scripts[:3]

    visual_hooks = [
        f'前 3 秒特写实测动作：双手拉扯/密封闭合「{core_subject}」，配合清脆封口声或倒置防漏演示建立信任',
        f'规格与份量强视觉冲击：桌面铺开展示{spec_hint}对比普通款，一眼看出厚实度与大容量性价比',
        '真实高频场景快切：冰箱分层收纳/囤肉装菜/随手抽取特写，结尾弹窗或手势强引导点击左下角',
    ]

    kw_text = '、'.join((matched_terms or top_tags)[:5]) or core_subject
    summary = (
        f'综合 {len(accounts) or len(items)} 个不同账号的 {len(items)} 条热卖素材，高频共性集中在「{kw_text}」'
        f'与「{spec_hint}」两大强转化锚点：先用强痛点/高份量感留人，再靠直观实测画面打消顾虑，最后用性价比促单。'
    )
    opening_suggestion = (
        f'【画面】前 2 秒近景特写展示{core_subject}核心实测动作 + 整盒/多规格铺开；'
        f'【口播】“{pain_scripts[0]}！{spec_hint}一次配齐，这价格真的太香了！”'
    )
    reusable_formula = f'痛点/份量钩子（{spec_hint}）→ 核心实测特写（{kw_text}）→ 真实使用场景 → 性价比逼单'
    return {
        'painPointScripts': pain_scripts,
        'visualHooks': visual_hooks,
        'summary': summary,
        'openingSuggestion': opening_suggestion,
        'reusableFormula': reusable_formula,
        'topicCategory': category_summary or '热卖爆款共性',
        'tags': (top_tags or matched_terms)[:6],
    }


def extract_radar_commonality(payload: dict | None = None) -> dict:
    """多账号爆款雷达共性提炼：优先调用全局已配置 LLM，不可用时自动走本地关键词兜底。"""
    body = payload if isinstance(payload, dict) else {}
    selected = _select_commonality_items(body)
    if not selected:
        raise ValueError('当前暂无可对比的热点素材，请先抓取或筛选素材')

    accounts: list[str] = []
    seen_acc: set[str] = set()
    cats: list[str] = []
    for it in selected:
        acc_label = str(it.get('accountName') or it.get('author') or it.get('authorId') or '').strip()
        acc_key = account_identity(it)
        if acc_label and acc_key not in seen_acc:
            seen_acc.add(acc_key)
            accounts.append(acc_label)
        c1 = str(it.get('categoryL1') or '').strip()
        c2 = str(it.get('categoryL2') or '').strip()
        cat_str = ' · '.join(x for x in (c1, c2) if x)
        if cat_str and cat_str not in cats:
            cats.append(cat_str)

    distinct_cnt = count_distinct_accounts(selected) or len(accounts) or 1
    category_summary = cats[0] if cats else '全品类热点'

    # 组织精炼素材清单给 LLM
    lines = []
    for idx, it in enumerate(selected, 1):
        acc = str(it.get('accountName') or it.get('author') or '未知账号').strip()
        title = str(it.get('title') or '').strip()[:160]
        c_lbl = ' / '.join(x for x in (it.get('categoryL1'), it.get('categoryL2')) if x)
        metrics = []
        if number(it.get('diggCount')) is not None:
            metrics.append(f"点赞{int(number(it.get('diggCount')) or 0)}")
        if number(it.get('commentCount')) is not None:
            metrics.append(f"评论{int(number(it.get('commentCount')) or 0)}")
        if number(it.get('collectCount')) is not None:
            metrics.append(f"收藏{int(number(it.get('collectCount')) or 0)}")
        if number(it.get('qcCost')) is not None:
            metrics.append(f"消耗¥{int(number(it.get('qcCost')) or 0)}")
        if number(it.get('qcRoi')) is not None:
            metrics.append(f"ROI {number(it.get('qcRoi')):.2f}")
        if number(it.get('heat')) is not None:
            metrics.append(f"热度{int(number(it.get('heat')) or 0)}")
        m_str = '，'.join(metrics) if metrics else '热门上榜'
        lines.append(f'{idx}. 账号：{acc}｜类目：{c_lbl or "未分类"}｜指标：{m_str}｜标题：{title}')

    system_prompt = (
        '你是资深抖音电商与巨量千川爆款编导总监。请横向对比多个不同账号的同品类爆款素材，'
        '提炼可直接照抄落地的共性痛点话术、必中画面动作与开场建议。'
        '严格只输出一个合法 JSON 对象，不要输出任何额外解释或 Markdown。'
    )
    user_text = (
        f'以下是 {distinct_cnt} 个不同账号的 {len(selected)} 条爆款素材：\n'
        + '\n'.join(lines)
        + '\n\n请输出严格 JSON，字段如下：\n'
        '{\n'
        '  "painPointScripts": ["共同高频痛点话术1（口语化可直接读）", "痛点话术2", "痛点话术3"],\n'
        '  "visualHooks": ["共同必中画面动作/视觉钩子1（具象可执行）", "画面动作2", "画面动作3"],\n'
        '  "summary": "多账号爆款共性总结（1-2句，指出为什么这些账号都能爆）",\n'
        '  "openingSuggestion": "可直接复用的前3秒开场建议（包含画面+口播）",\n'
        '  "reusableFormula": "一句话可复用爆款结构公式",\n'
        '  "topicCategory": "所属品类/细分赛道",\n'
        '  "tags": ["关键词1", "关键词2", "关键词3"]\n'
        '}'
    )

    mode = 'local_fallback'
    model_used = 'local-keyword-engine'
    fallback_reason = ''
    parsed: dict | None = None

    try:
        from .ai_client import call_llm
        ok, text, meta = call_llm(
            system_prompt,
            [{'type': 'text', 'text': user_text}],
            prefer_text_model=True,
            timeout=35,
            temperature=0.35,
            max_tokens=900,
        )
        if ok:
            candidate = _extract_json_block(text)
            if candidate and (candidate.get('painPointScripts') or candidate.get('visualHooks')):
                parsed = candidate
                mode = 'llm'
                model_used = str((meta or {}).get('model') or 'llm')
            else:
                fallback_reason = '模型输出非结构化 JSON，已自动切换本地关键词提炼'
        else:
            fallback_reason = str(text or 'LLM 暂不可用')[:120]
    except Exception as exc:
        fallback_reason = str(exc)[:120]

    if not parsed:
        parsed = _fallback_extract_commonality(selected, accounts, category_summary)

    pain_scripts = [str(x).strip() for x in (parsed.get('painPointScripts') or []) if str(x).strip()][:3]
    visual_hooks = [str(x).strip() for x in (parsed.get('visualHooks') or []) if str(x).strip()][:3]
    if not pain_scripts or not visual_hooks:
        fb = _fallback_extract_commonality(selected, accounts, category_summary)
        pain_scripts = pain_scripts or fb['painPointScripts']
        visual_hooks = visual_hooks or fb['visualHooks']

    summary = str(parsed.get('summary') or '').strip()
    opening_suggestion = str(parsed.get('openingSuggestion') or '').strip()
    reusable_formula = str(parsed.get('reusableFormula') or '').strip()
    topic_category = str(parsed.get('topicCategory') or category_summary or '热卖爆款共性').strip()
    tags = [str(x).strip() for x in (parsed.get('tags') or []) if str(x).strip()][:6]

    remix_instruction = (
        f'【多账号爆款共性提炼 · 对比 {distinct_cnt} 个账号 {len(selected)} 条爆款】\n'
        f'开场建议：{opening_suggestion}\n'
        f'必中画面动作：{"；".join(visual_hooks)}\n'
        f'高频痛点话术：{" / ".join(pain_scripts)}\n'
        f'爆款结构：{reusable_formula}'
    ).strip()

    return {
        'ok': True,
        'mode': mode,
        'model': model_used,
        'fallbackReason': fallback_reason,
        'itemCount': len(selected),
        'distinctAccountCount': distinct_cnt,
        'accounts': accounts[:10],
        'selectedIds': [str(it.get('id') or '') for it in selected if it.get('id')],
        'categorySummary': category_summary,
        'topicCategory': topic_category,
        'painPointScripts': pain_scripts,
        'visualHooks': visual_hooks,
        'summary': summary,
        'openingSuggestion': opening_suggestion,
        'reusableFormula': reusable_formula,
        'remixInstruction': remix_instruction,
        'tags': tags,
        'createdAt': now_iso(),
    }


def save_commonality_to_topics(payload: dict | None = None) -> dict:
    """将多账号爆款共性提炼结果一键存入爆点收集库（reverse_packs.json）。"""
    body = payload if isinstance(payload, dict) else {}
    pain_scripts = [str(x).strip() for x in (body.get('painPointScripts') or []) if str(x).strip()]
    visual_hooks = [str(x).strip() for x in (body.get('visualHooks') or []) if str(x).strip()]
    summary = str(body.get('summary') or '').strip()
    opening = str(body.get('openingSuggestion') or '').strip()
    formula = str(body.get('reusableFormula') or '').strip()
    distinct_cnt = int(body.get('distinctAccountCount') or len(body.get('accounts') or []) or 1)
    item_cnt = int(body.get('itemCount') or len(body.get('selectedIds') or []) or 1)
    cat = str(body.get('topicCategory') or body.get('categorySummary') or '多账号共性提炼').strip()
    tags = [str(x).strip() for x in (body.get('tags') or []) if str(x).strip()]

    if not (pain_scripts or visual_hooks or summary):
        raise ValueError('缺少可保存的共性提炼内容')

    now = now_iso()
    digest = hashlib.md5(f'{cat}|{summary}|{"|".join(pain_scripts[:2])}'.encode('utf-8')).hexdigest()[:8]
    pack_id = f'radar_common_{digest}'
    title = f'【多账号共性 · {distinct_cnt}账号{item_cnt}爆款】{cat}'
    pack = {
        'id': pack_id,
        'jobId': pack_id,
        'source': 'hot_radar_commonality',
        'sourceKey': f'radar_common:{digest}',
        'displayName': title,
        'analyzedWithVision': False,
        'archivedAt': now,
        'updatedAt': now,
        'viralAnalysis': {
            'title': title,
            'topicCategory': cat,
            'topicTags': tags or [cat, '多账号共性'],
            'grade': 'S',
            'targetTrack': cat,
            'hookMechanism': opening or (pain_scripts[0] if pain_scripts else summary),
            'emotionalTriggers': pain_scripts[:3],
            'retentionDrivers': '；'.join(visual_hooks[:3]),
            'reusableFormula': formula or summary,
            'whyItWorks': summary,
            'status': 'hot_radar_commonality_saved',
        },
        'scriptDetail': {
            'coreHook': opening or (pain_scripts[0] if pain_scripts else ''),
            'pacingSummary': summary,
            'fullVoiceoverText': '\n'.join(pain_scripts),
            'rows': [
                {'shot': i + 1, 'visual': vh, 'voiceover': pain_scripts[i] if i < len(pain_scripts) else ''}
                for i, vh in enumerate(visual_hooks)
            ],
        },
        'shotPrompts': [],
    }
    saved = store.upsert_item('reverse_packs', pack, prefix='rp')
    return {'ok': True, 'item': saved}
