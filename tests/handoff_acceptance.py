"""Reproducible handoff acceptance. Creates labeled fixtures and removes only those metadata rows."""
from __future__ import annotations
import json
import shutil
import subprocess
import threading
import time
import urllib.request
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from backend.store import store

ROOT=Path(__file__).resolve().parents[1]
ART=ROOT/'data/backups/handoff_20261217/verification'
ART.mkdir(parents=True,exist_ok=True)
BASE='http://127.0.0.1:8767'
rows=[]; source_ids=[]; radar_ids=[]; cloud_ids=[]
report={}

def request(path,body=None):
    request=urllib.request.Request(BASE+path,data=json.dumps(body,ensure_ascii=False).encode() if body is not None else None,headers={'Content-Type':'application/json'})
    with urllib.request.urlopen(request,timeout=40) as response:
        return json.loads(response.read())


def command(args):
    result=subprocess.run(args,capture_output=True,text=True,timeout=60)
    assert result.returncode==0,result.stderr[-1200:]
    return result


def main():
    initial={k:{x['id'] for x in store.list_items(k)} for k in ('cloud_assets','post_sources','products')}
    server=None
    try:
        ffmpeg='/Users/a11/b/bin/ffmpeg'
        a=ART/'audit_a.mp4'; b=ART/'audit_b.mp4'; c=ART/'audit_c.mp4'
        command([ffmpeg,'-y','-v','error','-f','lavfi','-i','testsrc2=size=320x240:rate=12:duration=1','-f','lavfi','-i','smptebars=size=320x240:rate=12:duration=1','-f','lavfi','-i','testsrc=size=320x240:rate=12:duration=1','-filter_complex','[0:v][1:v][2:v]concat=n=3:v=1:a=0[v]','-map','[v]','-c:v','libx264','-pix_fmt','yuv420p',str(a)])
        shutil.copy2(a,b)
        command([ffmpeg,'-y','-v','error','-f','lavfi','-i','smptebars=size=320x240:rate=12','-t','3','-c:v','libx264','-pix_fmt','yuv420p',str(c)])
        command([ffmpeg,'-y','-v','error','-i',str(a),'-frames:v','1',str(ART/'poster.jpg')])
        for name,text in [('audit_a','喝一周治失眠，增强免疫力，100%有效。'),('audit_b','喝一周治失眠，增强免疫力，100%有效。'),('audit_c','双层密封设计，适合厨房日常分装。')]:
            (ART/(name+'.srt')).write_text('1\n00:00:00,000 --> 00:00:03,000\n'+text+'\n')
            item=store.upsert_item('post_sources',{'id':'handoff_test_'+name,'title':'验收样例 '+name,'kind':'video','mediaKind':'video','mediaPath':str(ART/(name+'.mp4')),'duration':3,'shots':[{'duration':1},{'duration':1},{'duration':1}]},'test');rows.append(item['id'])
        start=request('/api/compliance/batch-audit',{'assetIds':rows,'category':'健康滋补普通食品','accountId':'handoff_acceptance','deepReview':False})
        report['batchStart']=start
        for _ in range(400):
            batch=request('/api/compliance/batches/'+start['runId'])['batch']
            if batch['status'] in ('done','failed','interrupted'):break
            time.sleep(.4)
        assert batch['status']=='done',batch
        assert len(batch['items'])==3
        first=next(x for x in batch['items'] if x['assetId']==rows[0])
        assert first['compliance']['counts']['high']>=2,first
        assert first['duplicate']['score']==100,first['duplicate']
        assert all(first['duplicate']['dimensions'][k]==100 for k in ('visual','text','structure')),first['duplicate']
        report['batch']={'runId':start['runId'],'summary':batch['summary'],'sample':first}
        print('batch passed',batch['summary'],flush=True)
        class Handler(SimpleHTTPRequestHandler):
            def log_message(self,*args):pass
        server=ThreadingHTTPServer(('127.0.0.1',0),partial(Handler,directory=str(ART)))
        threading.Thread(target=server.serve_forever,daemon=True).start();port=server.server_port
        existing_title=store.list_items('cloud_assets')[0]['title']
        feed=[{'title':existing_title,'assetId':'handoff_test_existing','platform':'douyin','categoryL1':'家居日用','categoryL2':'保鲜袋/锁鲜袋','heat':97,'videoUrl':'http://127.0.0.1:'+str(port)+'/audit_a.mp4','coverUrl':'http://127.0.0.1:'+str(port)+'/poster.jpg','period':'7d'}, {'title':'验收数据源 · 库外新视频（测试）','assetId':'handoff_test_new','platform':'xiaohongshu','categoryL1':'家居日用','categoryL2':'真空压缩袋','heat':88,'videoUrl':'http://127.0.0.1:'+str(port)+'/audit_c.mp4','coverUrl':'http://127.0.0.1:'+str(port)+'/poster.jpg','period':'7d'}]
        (ART/'feed.json').write_text(json.dumps(feed,ensure_ascii=False))
        source=request('/api/hot-radar/sources',{'name':'验收数据源（测试）','url':'http://127.0.0.1:'+str(port)+'/feed.json','platform':'douyin'})['item'];source_ids.append(source['id'])
        synced=request('/api/hot-radar/sync',{'platform':'douyin'});assert synced['synced']==2,synced
        synced_again=request('/api/hot-radar/sync',{'platform':'douyin'});assert synced_again['synced']==2,synced_again
        imported=[x for x in store.list_items('hot_radar') if x.get('dataSource')=='验收数据源（测试）'];radar_ids.extend(x['id'] for x in imported);assert len(imported)==2
        new=request('/api/hot-radar?platform=douyin,xiaohongshu&onlyNew=1&limit=500');test_new=[x for x in new['items'] if x['id'] in radar_ids];assert len(test_new)==1,new
        assert test_new[0]['assetId']=='handoff_test_new'
        cloud=request('/api/hot-radar/add-cloud',{'id':test_new[0]['id']})['item'];cloud_ids.append(cloud['id'])
        assert not [x for x in request('/api/hot-radar?onlyNew=1&limit=500')['items'] if x['id']==test_new[0]['id']]
        report['radar']={'externalSync':synced,'idempotentRows':len(imported),'newOnlyBeforeArchive':len(test_new),'newOnlyAfterArchive':0,'platforms':request('/api/hot-radar/sources')['platforms']}
        report['routes']={}
        for path in ('/api/health','/api/canvases','/api/products','/api/cloud/assets','/api/compliance/rules','/api/analytics/templates','/api/post/sources','/api/remix/batches'):
            result=request(path);assert result.get('ok'),(path,result);report['routes'][path]='200'
        print('external feed, multi-platform dedup, routes passed',flush=True)
    finally:
        if server:server.shutdown();server.server_close()
        for collection,ids in [('post_sources',rows),('hot_radar_sources',source_ids),('hot_radar',radar_ids),('cloud_assets',cloud_ids)]:
            for item_id in ids:store.delete_item(collection,item_id)
        for collection,before in initial.items():
            after={x['id'] for x in store.list_items(collection)}
            assert before==after,(collection,before-after,after-before)
        report['originalIdsPreserved']=True
        (ART/'api_acceptance.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))

if __name__=='__main__':main()
