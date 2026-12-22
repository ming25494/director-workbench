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
PLATFORMS = {'douyin': '抖音·巨量创意', 'xiaohongshu': '小红书聚光', 'kuaishou': '快手', 'channels': '视频号', 'tiktok': 'TikTok'}
CAT_ALIASES = {'健康滋补':'滋补保健', '食品生鲜':'食品饮料', '数码家电':'3C数码', '母婴童装':'母婴宠物'}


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


def list_radar(category='', period='7d', limit=20, keyword='', platform='', subcategory='', only_new=False):
    period=period if period in ('7d','30d') else '7d'
    try:
        limit=max(1,min(500,int(limit or 20)))
    except (TypeError,ValueError):
        limit=20
    selected_platforms={platform_id(x) for x in str(platform).split(',') if x and x!='all'}
    category=CAT_ALIASES.get(category,category)
    library=store.list_items('cloud_assets')
    known_keys=set().union(*(identities(x) for x in library)) if library else set()
    known_titles={fingerprint(x) for x in library if fingerprint(x)}
    rows=[]; seen=set()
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
        metric=number(item.get('heat') if item.get('heat') is not None else item.get('qcCost'))
        key=item.get('sourceKey') or item['id']
        if key in seen:
            continue
        seen.add(key)
        exists=bool(identities(item)&known_keys or fingerprint(item) in known_titles)
        if only_new and exists:
            continue
        rows.append(dict(item,heat=metric,alreadyInLibrary=exists,categoryL1=cat1,categoryL2=cat2,periodVerified=item.get('period')==period))
    rows.sort(key=lambda x:(x['heat'] is not None,x['heat'] or 0),reverse=True)
    return {'ok':True,'items':[dict(x,rank=i+1) for i,x in enumerate(rows[:limit])],'total':len(rows),'dataStatus':'ok' if rows else 'empty','categories':CATEGORIES,'platforms':PLATFORMS,'sources':list_sources(),'message':'外部同步 / 导入真实记录，按来源热度或消耗排序；缺失指标显示 —，未带周期记录为累计样本。'}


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


_PROMO_TITLE = re.compile(r'快速建店|免费试用|官网|立即体验|了解更多|扫码下载|下载APP|登录注册|首页导航|直播带货 短视频带货')

def _is_promo_banner(item):
    """过滤平台宣传/导航 banner，避免把站点 UI 图误当榜单素材入库。"""
    title = str(item.get('title') or '')
    if _PROMO_TITLE.search(title):
        return True
    cover = str(item.get('coverUrl') or item.get('thumbUrl') or '')
    if not item.get('videoUrl') and not item.get('previewUrl') and re.search(r'/public/|/static/|/assets/|/logo', cover, re.I):
        return True
    return False


def import_rows(payload):
    raw=_parse(payload.get('rows'))
    if not isinstance(raw,list) or len(raw)>10000:
        raise ValueError('榜单需为最多 10000 行的 JSON/CSV')
    existing={x.get('sourceKey'):x for x in store.list_items('hot_radar') if x.get('sourceKey')}
    saved=[]
    for row in raw:
        if not isinstance(row,dict):
            continue
        item={k:row[k] for k in ('title','coverUrl','thumbUrl','videoUrl','previewUrl','downloadUrl','themeCategory','topicCategory','categoryL1','categoryL2','categoryL3','subcategory','platform','qcCost','qcRoi','qcPlay3s','qcPlay5s','heat','period','sourceUrl','assetId','sourceId','sourceKey','jobId','reusableFormula','duration','growth','observedAt') if k in row}
        if not str(item.get('title') or '').strip():
            continue
        if _is_promo_banner(item):
            continue
        item['platform']=platform_id(item.get('platform') or payload.get('platform') or 'douyin')
        for key in ('qcCost','qcRoi','qcPlay3s','qcPlay5s','heat','duration','growth'):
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
    copy.update(vault='local_uploads',kind='video',mediaKind='video',previewUrl=url,downloadUrl=url,posterUrl=item.get('thumbUrl') or item.get('coverUrl') or '',clipCategory='原始素材',reviewStatus='待审核',syncStatus='外部热点引用')
    return store.upsert_item('cloud_assets',copy,'cv')
