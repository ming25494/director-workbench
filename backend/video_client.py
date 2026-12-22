"""OpenAI-compatible asynchronous video job submission/poll/download."""
from __future__ import annotations
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from .config import GENERATED_VIDEOS_DIR
from .store import make_id,store
from .protocol_config import configured_request, endpoint_url

def generate_video(prompt,image_data_url='',aspect='9:16',duration=5,tag='AI生视频',timeout=180,override=None,record=True):
    s=dict(store.get_settings());s.update(override or {});base=str(s.get('vidBaseUrl') or '').rstrip('/');key=str(s.get('vidApiKey') or '');model=str(s.get('vidModel') or '')
    if not(base and key and model): raise ValueError('请先配置生视频 Base URL、Key、模型')
    header='Authorization'
    headers={'Content-Type':'application/json','Accept':'application/json'}
    headers[header]='Bearer '+key
    protocol=str(s.get('vidWireApi') or 'openai_videos')
    endpoint=base if base.endswith('/videos/generations') else base+'/videos/generations'
    payload={'model':model,'prompt':prompt,'aspect_ratio':aspect,'duration':int(duration)}
    if image_data_url: payload['image_url']=image_data_url
    if protocol=='seedance_native':
        endpoint=base+'/contents/generations/tasks';payload={'model':model,'content':[{'type':'text','text':prompt}],'ratio':aspect,'duration':int(duration)}
        if image_data_url:payload['content'].append({'type':'image_url','image_url':{'url':image_data_url},'role':'first_frame'})
    elif protocol=='minimax_native':
        endpoint=endpoint_url(base,'/v1/video_generation');payload={'model':model,'prompt':prompt,'duration':int(duration)}
        if image_data_url:payload['first_frame_image']=image_data_url
    elif protocol=='kling_native':
        endpoint=endpoint_url(base,('/v1/videos/image2video' if image_data_url else '/v1/videos/text2video'));payload={'model_name':model,'prompt':prompt,'duration':str(duration),'aspect_ratio':aspect,'mode':'std'}
        if image_data_url:payload['image']=image_data_url.split(',',1)[-1] if image_data_url.startswith('data:') else image_data_url
    elif protocol=='veo_native':
        for suffix in ('/v1beta','/v1'):
            if base.endswith(suffix):base=base[:-len(suffix)]
        headers.pop(header,None);headers['x-goog-api-key']=key
        endpoint=base+'/v1beta/models/'+urllib.parse.quote(model,safe='')+':predictLongRunning';instance={'prompt':prompt}
        if image_data_url and image_data_url.startswith('data:'):
            pre,raw=image_data_url.split(',',1);instance['image']={'bytesBase64Encoded':raw,'mimeType':pre[5:].split(';')[0]}
        payload={'instances':[instance],'parameters':{'aspectRatio':aspect,'durationSeconds':int(duration)}}
    def request(url,body=None):
        req=configured_request(url,kind='vid',key=key,settings=s,apply_endpoint=body is not None,data=json.dumps(body).encode() if body is not None else None,headers=headers,method='POST' if body is not None else 'GET')
        with urllib.request.urlopen(req,timeout=timeout) as resp:return json.loads(resp.read().decode()),resp.status
    try: data,_=request(endpoint,payload)
    except urllib.error.HTTPError as exc: raise RuntimeError('视频任务提交 HTTP %d: %s'%(exc.code,exc.read(500).decode(errors='replace')))
    def unwrap(data):
        if isinstance(data.get('data'),list):return (data['data'] or [{}])[0]
        return data.get('data') if isinstance(data.get('data'),dict) else data
    def get_url(item,data):
        url=item.get('url') or item.get('video_url') or item.get('output_url') or (item.get('content') or {}).get('video_url') or ''
        videos=(item.get('task_result') or {}).get('videos') or []
        if videos:url=videos[0].get('url') or url
        generated=((data.get('response') or {}).get('generateVideoResponse') or {}).get('generatedSamples') or []
        if generated:url=(generated[0].get('video') or {}).get('uri') or url
        return url
    item=unwrap(data)
    url=get_url(item,data)
    task=str(item.get('id') or item.get('task_id') or data.get('id') or data.get('task_id') or data.get('name') or '')
    status=str(item.get('task_status') or item.get('status') or data.get('status') or '').lower()
    polls=max(1,min(180,int(s.get('vidPollAttempts') or 90)));interval=max(1,min(60,int(s.get('vidPollSeconds') or 8)))
    if not url and task:
        template=str(s.get('vidStatusPath') or '/videos/generations/{task_id}')
        if protocol=='seedance_native':template='/contents/generations/tasks/{task_id}'
        elif protocol=='minimax_native':template='/v1/query/video_generation?task_id={task_id}'
        elif protocol=='kling_native':template=('/v1/videos/image2video/' if image_data_url else '/v1/videos/text2video/')+'{task_id}'
        elif protocol=='veo_native':template='/v1beta/{task_id}'
        custom_status=str(s.get('vidStatusPath') or '')
        if custom_status and custom_status!='/videos/generations/{task_id}':template=custom_status
        status_url=endpoint_url(base,template.replace('{task_id}',urllib.parse.quote(task,safe='/' if protocol=='veo_native' else '')))
        for _ in range(polls):
            if status in ('failed','error','cancelled','fail'): raise RuntimeError('视频任务状态：'+status+' '+str(item.get('error') or data.get('error') or ''))
            time.sleep(interval)
            try: data,_=request(status_url)
            except urllib.error.HTTPError as exc: raise RuntimeError('视频任务查询 HTTP %d: %s'%(exc.code,exc.read(400).decode(errors='replace')))
            item=unwrap(data)
            if data.get('error'):raise RuntimeError('视频任务失败：'+str(data['error'])[:500])
            url=get_url(item,data)
            if protocol=='minimax_native' and item.get('file_id'):
                file_data,_=request(endpoint_url(base,'/v1/files/retrieve?file_id='+urllib.parse.quote(str(item['file_id']),safe='')))
                url=(file_data.get('file') or {}).get('download_url') or ''
            status=str(item.get('task_status') or item.get('status') or data.get('status') or '').lower()
            if url: break
        if not url: raise RuntimeError('视频任务未在轮询上限内返回视频地址；任务 ID '+task+'；最新状态 '+status)
    if not url or not str(url).startswith(('https://','http://')): raise RuntimeError('视频服务响应缺少有效播放地址')
    target=GENERATED_VIDEOS_DIR/(make_id('video')+'.mp4')
    try:
        media_request=urllib.request.Request(url,headers={'x-goog-api-key':key} if protocol=='veo_native' and urllib.parse.urlparse(url).hostname=='generativelanguage.googleapis.com' else {})
        with urllib.request.urlopen(media_request,timeout=timeout) as source,target.open('wb') as out:
            size=0
            while True:
                chunk=source.read(65536)
                if not chunk:break
                size+=len(chunk)
                if size>500*1048576:raise ValueError('生成视频超过 500MB')
                out.write(chunk)
        if not target.stat().st_size:raise RuntimeError('下载的视频为空')
    except Exception:
        target.unlink(missing_ok=True);raise
    local='/api/generated-video/'+target.name
    item={'kind':'video','prompt':prompt,'aspect':aspect,'duration':duration,'model':model,'url':local,'remoteUrl':url,'taskId':task,'status':status or 'completed','tag':tag}
    from .object_storage import publish_generated
    item.update(publish_generated(target,local))
    return store.upsert_item('generations',item,prefix='gen') if record else item


def test_connection(override=None):
    s=dict(store.get_settings());s.update({k:v for k,v in (override or {}).items() if v!=''})
    base=str(s.get('vidBaseUrl') or '').rstrip('/');key=str(s.get('vidApiKey') or '');protocol=s.get('vidWireApi','openai_videos')
    if not base:raise ValueError('请填写视频 Base URL')
    suffix='/models';headers={'Authorization':'Bearer '+key}
    if protocol=='veo_native':
        base=base.removesuffix('/v1beta').removesuffix('/v1');suffix='/v1beta/models';headers={'x-goog-api-key':key}
    elif protocol=='seedance_native':suffix='/contents/generations/tasks/workbench-connection-test'
    elif protocol=='minimax_native':suffix='/v1/query/video_generation?task_id=workbench-connection-test'
    elif protocol=='kling_native':suffix='/v1/videos/text2video/workbench-connection-test'
    req=configured_request(endpoint_url(base,suffix),kind='vid',key=key,settings=s,apply_endpoint=False,headers=headers,method='GET')
    try:
        with urllib.request.urlopen(req,timeout=20) as response:status=response.status;raw=json.loads(response.read(65536).decode())
        failure=raw.get('base_resp') or {};app_code=raw.get('code') if protocol=='kling_native' else failure.get('status_code',0)
        return {'ok':not bool(app_code),'reachable':True,'httpStatus':status,'authVerified':False,'message':'已收到接口响应；此测试未创建生成任务。模型生视频能力仍需实际任务验证。','protocol':protocol}
    except urllib.error.HTTPError as exc:
        return {'ok':False,'reachable':True,'httpStatus':exc.code,'authVerified':False,'message':'接口返回 HTTP %d；未发起付费生成。404 表示测试路径无资源，尚未验证认证或模型。'%exc.code,'protocol':protocol}
