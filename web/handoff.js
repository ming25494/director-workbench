const $=id=>document.getElementById(id);
const palette=['#2563eb','#7c3aed','#059669','#d97706','#0891b2','#db2777'];
export function renderDashboard(data,{esc,metric}) {
  if(!data||!$('analyticsKpis'))return;
  const rows=data.templates||[],counts=data.counts||{};
  $('analyticsKpis').className='handoff-kpis';
  const highest=rows.filter(x=>x.index!=null).reduce((v,x)=>Math.max(v,x.index),0);
  const categories=data.categoryTemplates||[];
  $('analyticsKpis').innerHTML=[['沉淀爆款模板',rows.length],['最高爆款指数',rows.some(x=>x.index!=null)?metric(highest,1):'—'],['平均千川 ROI',metric(counts.roiAvg)],['覆盖二级类目',categories.filter(x=>x.category!=='未细分').length]].map(([k,v])=>`<div class="handoff-kpi"><small>${k}</small><strong>${v}</strong></div>`).join('');
  const chart=categories.slice(0,10),maxRoi=Math.max(1,...chart.map(x=>Number(x.roiAvg)||0)),W=700,H=270,base=220;
  const step=620/Math.max(1,chart.length),points=[];
  let svg=`<svg class="analytics-category-chart" viewBox="0 0 ${W} ${H}" role="img" aria-label="二级类目爆款指数与平均ROI"><line x1="42" x2="676" y1="${base}" y2="${base}" stroke="#e5e7eb"/>`;
  [0,25,50,75,100].forEach(n=>{const y=base-n*1.75;svg+=`<line x1="42" x2="676" y1="${y}" y2="${y}" stroke="#f1f5f9"/><text x="8" y="${y+4}" font-size="10" fill="#9ca3af">${n}</text>`;});
  chart.forEach((x,i)=>{const cx=50+step*(i+.5),h=x.indexAvg==null?0:Math.max(0,x.indexAvg)*1.75;svg+=`<g><rect x="${cx-step*.25}" y="${base-h}" width="${Math.max(8,step*.5)}" height="${h}" rx="4" fill="#93b4f8"><title>${esc(x.category)} · 指数 ${metric(x.indexAvg,1)} · ROI ${metric(x.roiAvg)} · ${x.samples} 个样本</title></rect><text x="${cx}" y="242" text-anchor="middle" font-size="10" fill="#6b7280">${esc(x.category.slice(0,7))}</text></g>`;if(x.roiAvg!=null)points.push([cx,base-x.roiAvg/maxRoi*175,x]);});
  if(points.length)svg+=`<polyline points="${points.map(x=>x[0]+','+x[1]).join(' ')}" stroke="#f59e0b" fill="none" stroke-width="2.5"/>`+points.map(([x,y,item])=>`<circle cx="${x}" cy="${y}" r="4" fill="#f59e0b"><title>${esc(item.category)} · ROI ${metric(item.roiAvg)}</title></circle>`).join('');
  svg+='</svg><div class="analytics-legend"><span><i class="legend-blue"></i>爆款指数（0–100）</span><span><i class="legend-gold"></i>平均 ROI（右轴 0–'+metric(maxRoi)+'）</span></div>';
  $('analyticsTrend').innerHTML=chart.length?svg+(points.length?'':'<small class="muted">模板未关联 ROI 明细，折线暂不绘制。</small>'):'<div class="empty-box">暂无有类目归属的模板记录；归档真实爆点后展示。</div>';
  const templates=rows.slice(0,6);
  $('analyticsTop').innerHTML=templates.map((x,i)=>`<div class="analytics-top-row"><span class="analytics-rank">${i+1}</span><div class="analytics-top-main"><div class="row-gap"><b title="${esc(x.formula)}">${esc(x.formula)}</b><span class="badge blue">指数 ${metric(x.index,1)}</span></div><div class="analytics-share-track"><i style="width:${Math.max(0,Math.min(100,x.sampleShare||0))}%;background:${palette[i%palette.length]}"></i></div><div class="row-gap"><small class="muted">样本占比 ${metric(x.sampleShare,1)}% · ${x.samples} 条</small><button class="btn small" data-template-use="upgrade" data-index="${i}">套用模板</button></div></div></div>`).join('')||'<div class="empty-box">暂无模板</div>';
  const distribution=Object.entries(data.distribution||{}),max=Math.max(1,...distribution.map(([,v])=>v));
  $('analyticsDistribution').textContent='真实归档 '+counts.cloudAssets+' 条';
  $('analyticsDistributionBars').innerHTML=distribution.map(([k,v])=>`<div class="distribution-row"><span class="ellipsis" title="${esc(k)}">${esc(k)}</span><div><i style="width:${v/max*100}%"></i></div><b>${v}</b><small class="muted">ROI≥2 ${metric(data.categoryMetrics?.[k]?.roi2Share,1)}%</small></div>`).join('')||'<span class="muted">暂无分类指标</span>';
  $('analyticsFormula').textContent=data.formula||'';
  const category=$('analyticsCategory'),prior=category.value;category.innerHTML='<option value="">全部类目</option>'+[...new Set(rows.map(x=>x.category))].map(x=>'<option>'+esc(x)+'</option>').join('');if([...category.options].some(x=>x.value===prior))category.value=prior;
  const account=$('analyticsAccount'),old=account.value;account.innerHTML='<option value="">全部账户</option>'+(arguments[1].state.cloudAccounts||[]).map(a=>'<option value="'+esc(a.id)+'">'+esc(a.name)+'</option>').join('');if([...account.options].some(x=>x.value===old))account.value=old;
  $('analyticsTemplates').innerHTML=rows.map((t,i)=>`<details class="tpl-fold"><summary><span class="badge blue">指数 ${metric(t.index,1)}</span><b title="${esc(t.formula)}">${esc(t.formula)}</b><span class="badge">${esc(t.categoryL2||t.category)}</span><span class="badge ok">ROI ${metric(t.roiAvg)}</span><span class="fold-arrow">展开 ▾</span></summary><div class="tpl-fold-body"><div class="formula-highlight">${esc(t.formula)}</div><div class="metric-grid"><span>关联样本 ${t.samples}</span><span>样本占比 ${metric(t.sampleShare,1)}%</span><span>均耗 ${metric(t.costAvg)}</span><span>均 ROI ${metric(t.roiAvg)}</span><span>3s ${metric(t.play3sAvg)}</span><span>5s ${metric(t.play5sAvg)}</span></div>${(t.structure||[]).length?'<ol>'+t.structure.map(x=>'<li>'+esc(typeof x==='string'?x:JSON.stringify(x))+'</li>').join('')+'</ol>':'<p class="muted">源记录未单独标记分段结构；沿用已归档的母公式。</p>'}<div class="row-gap"><button class="btn small" data-template-use="upgrade" data-index="${i}">套用此模板去升级</button><button class="btn small" data-template-use="remix" data-index="${i}">套用混剪</button></div><small class="muted">周期明确 ${t.periodKnownSamples}/${t.samples}；其余为累计样本</small></div></details>`).join('')||'<div class="empty-box">尚未沉淀模板</div>';
}

export function initHandoff(ctx) {
  const {state,api,esc,toast,switchView,refreshAll,installSmartPicker,loadRadar,runSingleUploadJob,openUnifiedStudio,renderStudioSources,getCanvas}=ctx;
  let pollTimer=null,runId='',busy=false;
  const engineNav=document.querySelector('[data-view="settings"]'),apiNav=document.querySelector('[data-view="api"]');
  if(engineNav&&apiNav){engineNav.hidden=true;engineNav.style.display='none';apiNav.querySelector('span:nth-child(2)').textContent='API与引擎设置';const button=document.createElement('button');button.type='button';button.className='btn small';button.id='handoffOpenEngine';button.textContent='引擎设置';button.onclick=()=>switchView('settings');document.querySelector('#view-api .card-head')?.append(button);const back=document.createElement('button');back.className='btn small';back.textContent='返回 API 配置';back.onclick=()=>switchView('api');document.querySelector('#view-settings .card-head')?.append(back);}

  const encode=encodeURIComponent;
  const percent=n=>n==null?'未取得':Number(n).toFixed(1)+'%';
  const batchSummary=s=>{
    $('batchAuditKpis').innerHTML=[['本次批量检测',s?.total||0,''],['高风险命中',s?.high||0,'red'],['查重 ≥70%',s?.duplicate||0,'amber'],['证据齐全且未命中',s?.clear||0,'green']].map(([k,v,c])=>`<div class="handoff-kpi ${c}"><small>${k}</small><strong>${v}</strong></div>`).join('');
  };
  function fillAuditAssets(chosen=[]) {
    if(ctx.renderComplianceAssetOptions)ctx.renderComplianceAssetOptions(chosen);
  }
  function renderBatch(batch) {
    const terminal=['done','failed','interrupted'].includes(batch.status);
    $('batchAuditProgress').textContent=(batch.message||batch.error||batch.status)+' · '+batch.done+'/'+batch.total+(batch.fingerprintsTotal?' · 指纹 '+(batch.fingerprintsDone||0)+'/'+batch.fingerprintsTotal:'');
    $('btnBatchAudit').disabled=!terminal;
    batchSummary(batch.summary||{total:batch.total});
    $('batchAuditResults').innerHTML=(batch.items||[]).map(item=>{
      const c=item.compliance||{},d=item.duplicate||{},high=(c.counts||{}).high>0,collision=d.score!=null&&d.score>=70;
      const decision=item.uploadDecision||'⚠️ 需复核';
      const dims=[['画面指纹',(d.dimensions||{}).visual],['口播文本',(d.dimensions||{}).text],['分镜节奏',(d.dimensions||{}).structure]];
      const findings=(c.findings||[]).map(f=>'<article class="compliance-find '+(f.severity==='high'?'high':'')+'"><small>'+esc(f.location||'素材文本')+'</small><p><mark class="audit-quote">'+esc(f.quote||'')+'</mark></p><b>'+esc(f.rule||f.title||'规则命中')+'</b><p>'+esc(f.reason||'')+'</p><div class="audit-fix">改写方向：'+esc(f.suggestion||'')+'</div></article>').join('')||'<p class="muted">未发现规则词命中；画面、字幕或音频证据不足时会标为需复核。</p>';
      const semantic=c.semanticReview?'<div class="truth-banner blue"><b>'+esc(c.semanticReview.status||'模型复核')+'</b>'+((c.semanticReview.items||[]).map(f=>'<p>'+esc(f.quote||'')+' · '+esc(f.reason||'')+'<br>方向：'+esc(f.suggestion||'')+'</p>').join(''))+(c.semanticReview.detail?'<small>'+esc(c.semanticReview.detail)+'</small>':'')+'</div>':'';
      const notes=(item.evidenceNotes||[]).map(n=>'<div class="truth-banner warn">'+esc(n)+'</div>').join('');
      const safeToStore=item.temporary&&item.canUpload===true&&(d.score==null||d.score<70);
      const storeButton=safeToStore?'<button class="btn small" data-audit-store="'+esc(item.assetId)+'" data-audit-run="'+esc(runId)+'">➕ 存入本地库</button>':'';
      return '<article class="card audit-result-card"><div class="card-head"><div><span class="badge '+(high?'warn':item.canUpload===true?'ok':'blue')+'">'+esc(decision)+'</span> <b>'+esc(item.title||item.assetId)+'</b></div><span class="badge '+(collision?'warn':'blue')+'">查重 '+percent(d.score)+(collision?' · 高相似':'')+'</span></div><div class="audit-dimensions">'+dims.map(([k,v])=>'<div><small>'+k+'</small><b>'+percent(v)+'</b></div>').join('')+'</div><p><b>最高相似来源：</b>'+esc(d.sourceTitle||'没有可比较的证据')+'<br>'+esc(d.suggestion||'')+'</p><small class="muted">全库对比 '+(d.comparedCount||0)+' 条 · 本批互相比对 · 取得 '+(d.evidenceCount||0)+'/3 维</small>'+findings+semantic+notes+storeButton+'</article>';
    }).join('');
    state.currentAuditBatch=batch;
  }
  async function poll() {
    if(!runId)return;
    try{const r=await api('/api/compliance/batches/'+encode(runId));renderBatch(r.batch);if(!['done','failed','interrupted'].includes(r.batch.status))pollTimer=setTimeout(poll,1500);else{busy=false;toast(r.batch.status==='done'?'批量检测已完成':'检测已结束：'+(r.batch.error||r.batch.status),5000);if(r.batch.status==='done'){await refreshAll();fillAuditAssets();}}}catch(e){busy=false;$('btnBatchAudit').disabled=false;$('batchAuditProgress').textContent='检测状态读取失败：'+e.message;}
  }
  async function startAudit(ids) {
    if(busy)return toast('当前批次仍在检测');
    const selected=ids||[...$('complianceAssets').selectedOptions].map(x=>x.value);
    if(!selected.length)return toast('请先添加或选择待审核视频');
    busy=true;$('btnBatchAudit').disabled=true;
    try{const r=await api('/api/compliance/batch-audit',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({assetIds:selected,deepReview:true})});runId=r.runId;localStorage.setItem('director.audit.lastRun',runId);await poll();}catch(e){busy=false;$('btnBatchAudit').disabled=false;toast(e.message,6000);}
  }
  installSmartPicker('complianceAssets','待检测素材');fillAuditAssets();batchSummary();
  $('btnBatchAudit').addEventListener('click',()=>startAudit());
  $('complianceTempUpload')?.addEventListener('change',async e=>{
    const files=[...(e.target.files||[])];e.target.value='';if(!files.length)return;
    const stateEl=$('complianceUploadState'),button=$('btnBatchAudit');button.disabled=true;
    const added=[];
    try{
      for(let i=0;i<files.length;i++){
        const file=files[i];if(file.size>500*1024*1024)throw new Error(file.name+' 超过 500MB');
        stateEl.textContent=`正在添加 ${i+1}/${files.length}：${file.name}`;
        const item=await api('/api/compliance/upload-temp',{method:'POST',headers:{'Content-Type':file.type||'application/octet-stream','X-Filename':encode(file.name)},body:file});
        added.push(item.item.id);
      }
      await refreshAll();fillAuditAssets(added);stateEl.textContent=`已添加 ${added.length} 个待检视频；选择完成后点「一键审核」。`;
    }catch(err){stateEl.textContent='添加失败：'+err.message;toast(err.message,6000);}
    finally{button.disabled=busy;}
  });
  $('batchAuditResults').addEventListener('click',async e=>{
    const button=e.target.closest('[data-audit-store]');if(!button)return;button.disabled=true;
    try{await api('/api/compliance/temp-assets/'+encode(button.dataset.auditStore)+'/store',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({runId:button.dataset.auditRun})});await refreshAll();toast('审核通过的素材已存入本地库');}
    catch(err){toast(err.message,6000);button.disabled=false;}
  });
  document.addEventListener('workbench:view',e=>{if(e.detail==='compliance'){fillAuditAssets();if(!runId){runId=localStorage.getItem('director.audit.lastRun')||'';if(runId)poll();}}});

  async function loadSources() {
    const d=await api('/api/hot-radar/sources');state.radarSources=d.items;
    const category=$('radarCategory'),prior=category.value;category.innerHTML='<option value="">全部类目</option>'+Object.keys(d.categories).map(k=>'<option>'+esc(k)+'</option>').join('');if([...category.options].some(o=>o.value===prior))category.value=prior;
    ctx.setRadarTaxonomy(d.categories);
    $('radarSourcePlatform').innerHTML=Object.entries(d.platforms).map(([k,v])=>`<option value="${k}">${esc(v)}</option>`).join('');
    let selected=new Set(($('radarPlatform').value||'all').split(','));
    const draw=()=>{$('radarPlatforms').innerHTML=[['all','全部平台'],...Object.entries(d.platforms)].map(([k,v])=>`<button type="button" class="${selected.has(k)?'active':''}" data-platform="${k}">${esc(v)}</button>`).join('');};draw();
    $('radarPlatforms').onclick=e=>{const b=e.target.closest('[data-platform]');if(!b)return;const key=b.dataset.platform;if(key==='all')selected=new Set(['all']);else{selected.delete('all');selected.has(key)?selected.delete(key):selected.add(key);if(!selected.size)selected.add('all');}$('radarPlatform').value=[...selected].join(',');draw();loadRadar();};
    $('radarSourceStatus').textContent=d.items.length?'已配置 '+d.items.length+' 个真实数据源':'尚未配置外部实时数据源；可在下方添加数据源或导入真实榜单。';
    $('radarSources').innerHTML=d.items.map(x=>`<div class="row-gap"><b>${esc(x.name)}</b><span class="badge">${esc(x.status||'待同步')}</span><small class="muted">${esc(x.lastError||x.lastSyncAt||'')}</small></div>`).join('');
  }
  $('btnSaveRadarSource').onclick=async()=>{try{await api('/api/hot-radar/sources',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({name:$('radarSourceName').value,platform:$('radarSourcePlatform').value,url:$('radarSourceUrl').value})});await loadSources();toast('数据源已保存');}catch(e){toast(e.message,5000);}};
  $('btnRadarRefresh').addEventListener('click',async()=>{
    const b=$('btnRadarRefresh');b.disabled=true;b.textContent='采集中…';
    try{
      const provider=$('radarBrowserProvider')?.value||'giant';
      const limit=$('radarLimit').value==='custom'?($('radarLimitCustom')?.value||20):$('radarLimit').value;
      const payload={provider,category:$('radarCategory').value,subcategory:$('radarSubcategory')?.value||'',period:$('radarPeriod').value,keyword:$('radarKeyword').value,limit};
      // 1) 确保专用调试浏览器已启动（已启动则空操作）
      await api('/api/hot-radar/browser-ensure',{method:'POST',headers:{'Content-Type':'application/json'},body:'{}'});
      // 2) 确认目标平台榜单页已打开且已登录
      const st=await api('/api/hot-radar/browser-status');
      const p=(st.providers||[]).find(x=>x.id===provider);
      if(!p||!p.open){
        await api('/api/hot-radar/browser-open',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({provider})});
        toast('已打开榜单页，首次使用请扫码登录，然后再次点「立即抓取」',7000);
        return;
      }
      if(p.state==='login_required'){
        toast('榜单页需要登录，请在打开的浏览器窗口扫码登录后再次点「立即抓取」',7000);
        return;
      }
      // 3) 走 CDP 网络响应拦截 + DOM 兜底采集真实榜单
      const r=await api('/api/hot-radar/browser-capture',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});
      toast(r.message+' 新增/更新 '+r.captured+' 条',6000);
      await loadSources();await loadRadar();
    }catch(e){toast(e.message,6000);}
    finally{b.disabled=false;b.textContent='🚀 立即抓取';}
  });
  document.addEventListener('workbench:view',e=>{if(e.detail==='radar')loadSources().catch(err=>toast(err.message));});loadSources().catch(err=>toast(err.message));

  async function goAsset(item,action) {
    if(action==='audit'){switchView('compliance');fillAuditAssets([item.id]);await startAudit([item.id]);return;}
    let job=item.jobId||(String(item.sourceKey||'').startsWith('job:')?String(item.sourceKey).slice(4):'');
    if(!job){switchView('jobs');const url=item.videoUrl||item.previewUrl||item.downloadUrl;if(!url)throw new Error('素材缺少可读取的视频地址');const response=await fetch('/api/media-source/'+encode(item.id));if(!response.ok)throw new Error('视频读取失败 '+response.status);await runSingleUploadJob(new File([await response.blob()],(item.title||item.id||'source').slice(0,100)+'.mp4',{type:'video/mp4'}),item.title||'素材拆解');job=state.liveJobId;await refreshAll();}
    if(action==='upgrade'){$('crSourceJob').value=job;$('crSourceJob').dispatchEvent(new Event('change',{bubbles:true}));switchView('creative');}
    else if(action==='replicate'){switchView('studio');renderStudioSources();const select=$('stSourceSelect'),option=[...select.options].find(x=>x.value==='job:'+job);if(!option)throw new Error('拆片尚未产出可用画布来源');select.value=option.value;select.dispatchEvent(new Event('change',{bubbles:true}));await getCanvas().autoBuild();}
    else await openUnifiedStudio(job);
  }
  document.addEventListener('click',async e=>{const b=e.target.closest('[data-handoff]');if(!b)return;b.disabled=true;try{
    const action=b.dataset.handoff;
    if(action==='topic-remix'){const topic=(state.topics||[]).find(x=>x.jobId===b.dataset.jobId);$('remixInstruction').value=topic?.reusableFormula||'';switchView('remix');return;}
    let item=[...(state.cloudAssets||[]),...(state.generations||[]),...(state.postSources||[])].find(x=>x.id===b.dataset.assetId);
    if(b.dataset.outputUrl)item=item||[...(state.cloudAssets||[]),...(state.generations||[])].find(x=>(x.previewUrl||x.url)===b.dataset.outputUrl);
    if(!item&&b.dataset.outputUrl){for(const batch of state.remixBatches||[]){const out=(batch.items||[]).find(x=>'/api/remix/file/'+batch.id+'/'+x.mp4===b.dataset.outputUrl);if(out)item={id:'remix_output_'+batch.id+'_'+out.index,title:batch.name};}}
    if(!item&&b.dataset.canvasNode){await getCanvas().flush();item={id:'canvas_output_'+state.canvas.id+'_'+b.dataset.canvasNode,title:'画布成片'};}
    if(!item)throw new Error('素材尚未保存，请保存后检测');await goAsset(item,action);
  }catch(err){toast(err.message,7000);}finally{b.disabled=false;}});
  // Keep every non-cloud output collapsed; hidden video elements release their source buffer.
  document.addEventListener('toggle',e=>{if(!e.target.matches('details.finished-fold,details.remix-output-fold'))return;e.target.querySelectorAll('video').forEach(v=>{if(e.target.open){if(v.dataset.lazySrc&&!v.getAttribute('src')){v.src=v.dataset.lazySrc;v.load();}}else{v.pause();if(v.getAttribute('src'))v.dataset.lazySrc=v.getAttribute('src');v.removeAttribute('src');v.load();}});},true);
  const observer=new MutationObserver(()=>{$('remixBatches')?.querySelectorAll('article.remix-output').forEach(card=>{if(card.parentElement.classList.contains('remix-output-fold'))return;const fold=document.createElement('details');fold.className='tpl-fold remix-output-fold';const title=card.querySelector('b')?.textContent||'混剪成片',url=card.querySelector('video')?.getAttribute('src')||'';fold.innerHTML=`<summary><span class="badge blue">切片混剪</span><b>${esc(title)}</b><span class="fold-arrow">展开 ▾</span></summary>`;card.before(fold);fold.append(card);const button=document.createElement('button');button.className='btn small';button.textContent='🛡️ 合规+查重';button.dataset.handoff='audit';button.dataset.outputUrl=url;card.append(button);card.querySelectorAll('video').forEach(v=>{v.dataset.lazySrc=v.getAttribute('src')||'';v.removeAttribute('src');});});});
  observer.observe($('remixBatches'),{childList:true,subtree:true});
  return {startAudit,goAsset,fillAuditAssets};
}
