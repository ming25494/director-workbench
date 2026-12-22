"""Provider-specific image generation adapters, using only urllib/JSON."""
from __future__ import annotations
import base64
import copy
import json
import time
import urllib.parse
import urllib.request
from .store import store
from .protocol_config import configured_request, endpoint_url


def generate(protocol,base,key,model,prompt,aspect,references,override=None,timeout=180):
    s=dict(store.get_settings());s.update(override or {})
    headers={'Content-Type':'application/json','Authorization':'Bearer '+key}
    def request(url,payload=None,extra=None):
        req=configured_request(url,kind='img',key=key,settings=s,apply_endpoint=payload is not None,data=json.dumps(payload).encode() if payload is not None else None,headers=dict(headers,**(extra or {})),method='POST' if payload is not None else 'GET')
        with urllib.request.urlopen(req,timeout=timeout) as response:return json.loads(response.read().decode())
    def download(url):
        with urllib.request.urlopen(url,timeout=timeout) as response:return response.read(30*1024*1024)
    refs=['data:'+mime+';base64,'+base64.b64encode(raw).decode() for mime,raw in references]
    if protocol=='seedream':
        payload={'model':model,'prompt':prompt,'size':{'9:16':'1440x2560','16:9':'2560x1440','1:1':'2048x2048'}.get(aspect,'2048x2048'),'response_format':'url','watermark':False}
        if refs:payload['image']=refs if len(refs)>1 else refs[0]
        data=request(base.rstrip('/')+'/images/generations',payload)
        first=(data.get('data') or [{}])[0]
        if first.get('b64_json'):return base64.b64decode(first['b64_json'])
        if first.get('url'):return download(first['url'])
        raise ValueError('Seedream 未返回图片')
    if protocol=='dashscope_async':
        if refs:raise ValueError('万相此适配器使用文生图；参考图请选用支持图像编辑的协议')
        payload={'model':model,'input':{'prompt':prompt},'parameters':{'size':{'9:16':'720*1280','16:9':'1280*720','1:1':'1024*1024'}.get(aspect,'1024*1024'),'n':1}}
        data=request(base.rstrip('/')+'/api/v1/services/aigc/text2image/image-synthesis',payload,{'X-DashScope-Async':'enable'})
        task=(data.get('output') or {}).get('task_id')
        if not task:raise ValueError('万相提交失败：'+str(data.get('message') or data.get('code') or '没有 task_id'))
        for _ in range(90):
            data=request(base.rstrip('/')+'/api/v1/tasks/'+urllib.parse.quote(str(task),safe=''))
            out=data.get('output') or {};status=str(out.get('task_status') or '')
            if status=='SUCCEEDED':
                results=out.get('results') or []
                if results and results[0].get('url'):return download(results[0]['url'])
                raise ValueError('万相任务完成但没有图片')
            if status in ('FAILED','CANCELED','UNKNOWN'):raise ValueError('万相任务 '+status+': '+str(out.get('message') or ''))
            time.sleep(3)
        raise TimeoutError('万相任务轮询超时：'+str(task))
    if protocol=='comfyui':
        raw=s.get('comfyWorkflow')
        workflow=json.loads(raw) if isinstance(raw,str) and raw.strip() else raw
        if not isinstance(workflow,dict) or not workflow:raise ValueError('请填写 ComfyUI API 格式 workflow JSON，提示词位置使用 {{prompt}}')
        def substitute(value):
            if isinstance(value,str):return value.replace('{{prompt}}',prompt).replace('{{model}}',model)
            if isinstance(value,list):return [substitute(x) for x in value]
            if isinstance(value,dict):return {k:substitute(v) for k,v in value.items()}
            return value
        if refs:raise ValueError('ComfyUI 参考图需在 workflow 内配置已上传素材节点')
        data=request(base.rstrip('/')+'/prompt',{'prompt':substitute(workflow)})
        task=data.get('prompt_id')
        if not task:raise ValueError('ComfyUI 未返回 prompt_id：'+str(data)[:300])
        for _ in range(120):
            result=request(base.rstrip('/')+'/history/'+urllib.parse.quote(str(task),safe='')).get(task) or {}
            if (result.get('status') or {}).get('status_str')=='error':raise ValueError('ComfyUI 工作流执行失败：'+str(result.get('status'))[:300])
            for output in (result.get('outputs') or {}).values():
                if output.get('images'):
                    image=output['images'][0];query=urllib.parse.urlencode({'filename':image['filename'],'subfolder':image.get('subfolder',''),'type':image.get('type','output')})
                    return download(base.rstrip('/')+'/view?'+query)
            time.sleep(2)
        raise TimeoutError('ComfyUI 任务超时：'+str(task))
    raise ValueError('未知生图协议 '+protocol)
