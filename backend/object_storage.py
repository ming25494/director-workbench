"""S3 / OSS / COS signed streaming PUT and verified publication (stdlib)."""
from __future__ import annotations
import hashlib
import hmac
import http.client
import json
import mimetypes
import ssl
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from .store import store


def _hash_file(path):
    digest=hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda:stream.read(65536),b''): digest.update(chunk)
    return digest.hexdigest()


def upload_file(path, key='', settings=None):
    s=settings or store.get_settings(); path=Path(path)
    if s.get('cloudProvider','local_vault')=='local_vault': return {'uploaded':False,'reason':'local_vault'}
    endpoint=str(s.get('cloudEndpoint') or '').rstrip('/'); bucket=str(s.get('cloudBucket') or '')
    access=str(s.get('cloudAccessKey') or ''); secret=str(s.get('cloudSecretKey') or '')
    public=str(s.get('cloudPublicBaseUrl') or '').rstrip('/')
    if not all((endpoint,bucket,access,secret,public)): raise ValueError('云存储需配置 Endpoint、Bucket、Access/Secret Key 和可访问公网域名')
    u=urllib.parse.urlsplit(endpoint)
    if u.scheme not in ('https','http') or not u.hostname: raise ValueError('存储 Endpoint 无效')
    key=key or 'workbench/'+path.name
    provider=s.get('cloudProvider','s3')
    native=provider in ('aliyun_oss','tencent_cos')
    path_style=bool(s.get('cloudPathStyle',True)) and not native
    host=u.netloc if path_style or u.hostname.startswith(bucket+'.') else bucket+'.'+u.netloc
    raw_path=urllib.parse.unquote(u.path.rstrip('/'))+('/'+bucket if path_style else '')+'/'+key.lstrip('/')
    # Decode only the endpoint prefix, never a literal % sequence in an object key.
    uri=urllib.parse.quote(raw_path,safe='/-_.~')
    now=datetime.now(timezone.utc); stamp=now.strftime('%Y%m%dT%H%M%SZ'); day=now.strftime('%Y%m%d')
    region=str(s.get('cloudRegion') or 'auto'); scope=day+'/'+region+'/s3/aws4_request'
    digest=_hash_file(path); signed='host;x-amz-content-sha256;x-amz-date'
    canonical='PUT\n'+uri+'\n\n'+'host:'+host+'\nx-amz-content-sha256:'+digest+'\nx-amz-date:'+stamp+'\n\n'+signed+'\n'+digest
    to_sign='AWS4-HMAC-SHA256\n'+stamp+'\n'+scope+'\n'+hashlib.sha256(canonical.encode()).hexdigest()
    sign=lambda key,msg:hmac.new(key,msg.encode(),hashlib.sha256).digest()
    signing=sign(sign(sign(sign(('AWS4'+secret).encode(),day),region),'s3'),'aws4_request')
    signature=hmac.new(signing,to_sign.encode(),hashlib.sha256).hexdigest()
    headers={'Host':host,'x-amz-content-sha256':digest,'x-amz-date':stamp,'Content-Length':str(path.stat().st_size),'Content-Type':mimetypes.guess_type(path.name)[0] or 'application/octet-stream','Authorization':'AWS4-HMAC-SHA256 Credential='+access+'/'+scope+', SignedHeaders='+signed+', Signature='+signature}
    if provider=='aliyun_oss':
        # OSS V4 uses a bucket-qualified resource even for virtual-host URLs.
        region=str(s.get('cloudRegion') or '').removeprefix('oss-')
        if region in ('','auto'):
            region=next((part[4:] for part in u.hostname.split('.') if part.startswith('oss-')),'')
        if not region:raise ValueError('OSS 需填写区域，例如 cn-hangzhou')
        scope=day+'/'+region+'/oss/aliyun_v4_request'
        resource=urllib.parse.quote('/'+bucket+'/'+key.lstrip('/'),safe='/-_.~')
        canonical_headers='content-type:'+headers['Content-Type']+'\nx-oss-content-sha256:UNSIGNED-PAYLOAD\nx-oss-date:'+stamp+'\n'
        # OSS SDK V4 includes both the canonical-header separator and the
        # empty AdditionalHeaders line. No AdditionalHeaders header is required.
        canonical='PUT\n'+resource+'\n\n'+canonical_headers+'\n\nUNSIGNED-PAYLOAD'
        string_to_sign='OSS4-HMAC-SHA256\n'+stamp+'\n'+scope+'\n'+hashlib.sha256(canonical.encode()).hexdigest()
        signing=sign(sign(sign(sign(('aliyun_v4'+secret).encode(),day),region),'oss'),'aliyun_v4_request')
        signature=hmac.new(signing,string_to_sign.encode(),hashlib.sha256).hexdigest()
        headers={k:v for k,v in headers.items() if not k.startswith('x-amz-')}
        headers.update({'x-oss-content-sha256':'UNSIGNED-PAYLOAD','x-oss-date':stamp,'Authorization':'OSS4-HMAC-SHA256 Credential='+access+'/'+scope+', Signature='+signature})
    elif provider=='tencent_cos':
        sign_time=str(int(time.time())-60)+';'+str(int(time.time())+900)
        sign_key=hmac.new(secret.encode(),sign_time.encode(),hashlib.sha1).hexdigest()
        http_string='put\n'+urllib.parse.unquote(uri)+'\n\nhost='+urllib.parse.quote(host.lower(),safe='-_.~')+'\n'
        string_to_sign='sha1\n'+sign_time+'\n'+hashlib.sha1(http_string.encode()).hexdigest()+'\n'
        signature=hmac.new(sign_key.encode(),string_to_sign.encode(),hashlib.sha1).hexdigest()
        headers={k:v for k,v in headers.items() if not k.startswith('x-amz-')}
        headers['Authorization']='q-sign-algorithm=sha1&q-ak='+urllib.parse.quote(access,safe='')+'&q-sign-time='+sign_time+'&q-key-time='+sign_time+'&q-header-list=host&q-url-param-list=&q-signature='+signature
    conn=(http.client.HTTPSConnection if u.scheme=='https' else http.client.HTTPConnection)(host,timeout=300)
    try:
        conn.putrequest('PUT',uri,skip_host=True)
        for k,v in headers.items(): conn.putheader(k,v)
        conn.endheaders()
        with path.open('rb') as stream:
            for chunk in iter(lambda:stream.read(65536),b''): conn.send(chunk)
        response=conn.getresponse(); response.read(65536)
        if response.status not in (200,201,204): raise RuntimeError('对象存储上传返回 HTTP '+str(response.status))
    finally: conn.close()
    url=public+'/'+urllib.parse.quote(key,safe='/-_.~')
    # Never remove a local copy until the public URL has a matching Content-Length.
    req=urllib.request.Request(url,method='HEAD')
    with urllib.request.urlopen(req,timeout=30) as response:
        remote_size=int(response.headers.get('Content-Length') or -1)
        if remote_size!=path.stat().st_size: raise RuntimeError('上传后公网地址文件大小校验未通过，本地文件保留')
    return {'uploaded':True,'cloudUrl':url,'objectKey':key,'sha256':digest,'bytes':remote_size,'verified':True}


def publish(path,key='',preserve_local=True):
    result=upload_file(path,key)
    if result.get('uploaded') and store.get_settings().get('autoCleanLocal') and not preserve_local:
        # Caller must persist remote metadata first; cleanup is an explicit second step.
        result['cleanupEligible']=True
    return result


def upload_asset(asset_id):
    from .edit_media import media_path
    item=store.get_item('cloud_assets',asset_id)
    if not item: raise LookupError('云库素材不存在')
    path=media_path(item); result=upload_file(path)
    if not result.get('uploaded'): return dict(item,uploadMessage='当前为本地云仓模式')
    item.update(cloudUrl=result['cloudUrl'],previewUrl=result['cloudUrl'],downloadUrl=result['cloudUrl'],storageVerified=True,objectKey=result['objectKey'],localPath=str(path),syncStatus='已验证云存储')
    item=store.upsert_item('cloud_assets',item,prefix='cv')
    # Only disposable downloaded caches may be deleted here; all source/draft media remain.
    if store.get_settings().get('autoCleanLocal'):
        local_url='/api/cloud/file/'+path.name
        referenced=any(local_url in json.dumps(x,ensure_ascii=False) or str(path) in json.dumps(x,ensure_ascii=False) for coll in ('generations','remix_clips','canvas_graphs','post_sources') for x in store.list_items(coll))
        if not referenced and ('media_cache' in path.parts or path.name.startswith('up_')):path.unlink(missing_ok=True)
    return item


def publish_generated(path,local_url):
    if store.get_settings().get('cloudProvider','local_vault')=='local_vault':return {'url':local_url}
    try:
        result=upload_file(path)
        return {'url':result['cloudUrl'],'cloudUrl':result['cloudUrl'],'storageVerified':True,'localPath':str(path),'objectKey':result['objectKey']}
    except Exception as exc:return {'url':local_url,'storageWarning':str(exc),'localPath':str(path)}
