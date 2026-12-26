const $=id=>document.getElementById(id);
const palette=['#2563eb','#7c3aed','#059669','#d97706','#0891b2','#db2777'];
export function renderDashboard(data,{esc,metric}) {
  if(!data||!$('analyticsKpis'))return;
  const rows=data.templates||[],counts=data.counts||{},qcSync=data.qianchuanSync||{};
  $('analyticsKpis').className='handoff-kpis';
  const topCost=rows.length&&rows[0].costAvg!=null?rows[0].costAvg:null;
  const categories=data.categoryTemplates||[];
  const money=v=>v==null?'—':'¥'+Number(v).toLocaleString('zh-CN',{minimumFractionDigits:2,maximumFractionDigits:2});
  if($('analyticsSubtitle')){
    const syncText=qcSync.totalSynced?` · 千川已同步 ${qcSync.totalSynced} 条（有消耗 ${qcSync.paidSynced||0} 条${qcSync.lastPeriod?' · '+qcSync.lastPeriod:''}）`:' · 尚未同步千川素材';
    $('analyticsSubtitle').textContent='我的素材库平均消耗 Top 3 认定爆款模板'+syncText;
  }
  $('analyticsKpis').innerHTML=[['爆款模板（均耗 Top 3）',rows.length],['Top 1 模板均耗',money(topCost)],['平均千川 ROI',metric(counts.roiAvg)],['有消耗 / 我的素材库',(counts.paidAssets??0)+' / '+(counts.cloudAssets??0)]].map(([k,v])=>`<div class="handoff-kpi"><small>${k}</small><strong>${v}</strong></div>`).join('');
  const chart=categories.slice(0,10),maxRoi=Math.max(1,...chart.map(x=>Number(x.roiAvg)||0)),W=700,H=270,base=220;
  const step=620/Math.max(1,chart.length),points=[];
  let svg=`<svg class="analytics-category-chart" viewBox="0 0 ${W} ${H}" role="img" aria-label="爆款模板指数与平均ROI"><line x1="42" x2="676" y1="${base}" y2="${base}" stroke="#e5e7eb"/>`;
  [0,25,50,75,100].forEach(n=>{const y=base-n*1.75;svg+=`<line x1="42" x2="676" y1="${y}" y2="${y}" stroke="#f1f5f9"/><text x="8" y="${y+4}" font-size="10" fill="#9ca3af">${n}</text>`;});
  chart.forEach((x,i)=>{const cx=50+step*(i+.5),h=x.indexAvg==null?0:Math.max(0,x.indexAvg)*1.75;svg+=`<g><rect x="${cx-step*.25}" y="${base-h}" width="${Math.max(8,step*.5)}" height="${h}" rx="4" fill="#93b4f8"><title>${esc(x.category)} · 均耗 ${money(x.costAvg)} · 指数 ${metric(x.indexAvg,1)} · ROI ${metric(x.roiAvg)} · 有消耗 ${x.paidSamples??x.samples} 条</title></rect><text x="${cx}" y="242" text-anchor="middle" font-size="10" fill="#6b7280">${esc(x.category.slice(0,7))}</text></g>`;if(x.roiAvg!=null)points.push([cx,base-x.roiAvg/maxRoi*175,x]);});
  if(points.length)svg+=`<polyline points="${points.map(x=>x[0]+','+x[1]).join(' ')}" stroke="#f59e0b" fill="none" stroke-width="2.5"/>`+points.map(([x,y,item])=>`<circle cx="${x}" cy="${y}" r="4" fill="#f59e0b"><title>${esc(item.category)} · ROI ${metric(item.roiAvg)}</title></circle>`).join('');
  svg+='</svg><div class="analytics-legend"><span><i class="legend-blue"></i>爆款指数（0–100）</span><span><i class="legend-gold"></i>平均 ROI（右轴 0–'+metric(maxRoi)+'）</span></div>';
  $('analyticsTrend').innerHTML=chart.length?svg+(points.length?'':'<small class="muted">模板未关联 ROI 明细，折线暂不绘制。</small>'):'<div class="empty-box">我的素材库暂无有消耗的千川素材；点击右上角「🔄 同步千川数据」后展示。</div>';
  const templates=rows.slice(0,3),maxTopCost=Math.max(1,...templates.map(x=>Number(x.costAvg)||0));
  const medals=['🥇 Top 1','🥈 Top 2','🥉 Top 3'];
  const medalBorders=['#f59e0b','#94a3b8','#d97706'];
  $('analyticsTop').innerHTML=templates.length
    ? '<div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:10px">'+templates.map((x,i)=>`<div class="card" style="padding:12px;border-top:3px solid ${medalBorders[i%3]};display:flex;flex-direction:column;gap:6px"><div class="row-gap" style="justify-content:space-between"><span class="badge blue">${medals[i]||('Top '+(i+1))}</span><span class="badge ok">${esc(x.roiStatus||'爆款模板')}</span></div><b title="${esc(x.formula)}" style="font-size:13.5px">${esc(x.formula)}</b><div style="font-size:18px;font-weight:700;color:#1d4ed8">均耗 ${money(x.costAvg)}</div><div class="analytics-share-track"><i style="width:${Math.max(6,Math.min(100,(Number(x.costAvg)||0)/maxTopCost*100))}%;background:${palette[i%palette.length]}"></i></div><small class="muted">有消耗 ${x.paidSamples??x.samples} 条 · 最高 ${money(x.costMax)} · 均 ROI ${metric(x.roiAvg)}</small><div class="row-gap" style="margin-top:auto;padding-top:6px"><button class="btn small primary" data-template-use="upgrade" data-index="${i}">🚀 升级脚本</button><button class="btn small" data-template-use="remix" data-index="${i}">✂️ 一键混剪</button></div></div>`).join('')+'</div>'
    : '<div class="empty-box">暂无满足条件的高消耗爆款模板，请先同步千川素材数据。</div>';
  const distribution=Object.entries(data.distribution||{}),max=Math.max(1,...distribution.map(([,v])=>v));
  $('analyticsDistribution').textContent=`我的素材库 ${counts.cloudAssets??0} 条（有消耗 ${counts.paidAssets??0} 条）`;
  $('analyticsDistributionBars').innerHTML=distribution.map(([k,v])=>{const cm=data.categoryMetrics?.[k]||{};return `<div class="distribution-row"><span class="ellipsis" title="${esc(k)}">${esc(k)}</span><div><i style="width:${v/max*100}%"></i></div><b>${v}</b><small class="muted">均耗 ${money(cm.costAvg)} · ROI≥2 ${metric(cm.roi2Share,1)}%</small></div>`;}).join('')||'<span class="muted">暂无分类指标</span>';
  $('analyticsFormula').textContent=data.formula||'';
  const category=$('analyticsCategory'),prior=category.value;
  const catOptions=[...new Set([...(data.videoCategories||[]),...rows.map(x=>x.category)])].filter(Boolean);
  category.innerHTML='<option value="">全部类目</option>'+catOptions.map(x=>'<option>'+esc(x)+'</option>').join('');
  if([...category.options].some(x=>x.value===prior))category.value=prior;
  const account=$('analyticsAccount'),old=account.value;account.innerHTML='<option value="">全部账户</option>'+(arguments[1].state.cloudAccounts||[]).map(a=>'<option value="'+esc(a.id)+'">'+esc(a.name)+'</option>').join('');if([...account.options].some(x=>x.value===old))account.value=old;
  $('analyticsTemplates').innerHTML=rows.map((t,i)=>{
    const topAssetsHtml=(t.topAssets||[]).length?'<div style="margin:6px 0"><small class="muted">代表高消耗素材（我的素材库）：</small><ol>'+t.topAssets.map(a=>`<li>${esc(a.title)} · <b>消耗 ${money(a.qcCost)}</b>${a.qcRoi!=null?' · ROI '+metric(a.qcRoi):''}</li>`).join('')+'</ol></div>':'';
    return `<details class="tpl-fold" open><summary><span class="badge blue">Top ${t.rank||i+1}</span><b title="${esc(t.formula)}">${esc(t.formula)}</b><span class="badge ok">均耗 ${money(t.costAvg)}</span><span class="badge">ROI ${metric(t.roiAvg)}</span><span class="badge">${esc(t.roiStatus||'爆款模板')}</span><span class="fold-arrow">展开 ▾</span></summary><div class="tpl-fold-body"><div class="formula-highlight">${esc(t.formula)}</div><div class="metric-grid"><span>有消耗样本 ${t.paidSamples??t.samples}/${t.samples}</span><span>平均消耗 ${money(t.costAvg)}</span><span>最高消耗 ${money(t.costMax)}</span><span>均 ROI ${metric(t.roiAvg)}</span><span>3s ${metric(t.play3sAvg)}</span><span>5s ${metric(t.play5sAvg)}</span></div>${topAssetsHtml}${(t.structure||[]).length?'<ol>'+t.structure.map(x=>'<li>'+esc(typeof x==='string'?x:JSON.stringify(x))+'</li>').join('')+'</ol>':''}<div class="row-gap"><button class="btn small" data-template-use="upgrade" data-index="${i}">套用此模板去升级</button><button class="btn small" data-template-use="remix" data-index="${i}">套用混剪</button></div><small class="muted">周期明确 ${t.periodKnownSamples}/${t.samples}；按我的素材库平均消耗排名前 3 入选爆款模板</small></div></details>`;
  }).join('')||'<div class="empty-box">我的素材库暂无有真实消耗的爆款模板，请点击右上角「🔄 同步千川数据」。</div>';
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
      const findings=(c.findings||[]).map(f=>{
        const alts=(f.safeReplacements||[]).length?'<div style="margin-top:4px;font-size:12px;color:#0f766e"><b>过审替代表达（保转化）：</b>'+f.safeReplacements.map(x=>'<span class="badge ok" style="margin-right:4px">'+esc(x)+'</span>').join('')+'</div>':'';
        return '<article class="compliance-find '+(f.severity==='high'?'high':'')+'"><small>'+esc(f.location||'素材文本')+'</small><p><mark class="audit-quote">'+esc(f.quote||'')+'</mark></p><b>'+esc(f.rule||f.title||'规则命中')+'</b><p>'+esc(f.reason||'')+'</p><div class="audit-fix">改写方向：'+esc(f.suggestion||'')+'</div>'+alts+'</article>';
      }).join('')||'<p class="muted">未发现规则词命中；画面、字幕或音频证据不足时会标为需复核。</p>';
      const semantic=c.semanticReview?'<div class="truth-banner blue"><b>'+esc(c.semanticReview.status||'模型复核')+'</b>'+((c.semanticReview.items||[]).map(f=>'<p>'+esc(f.quote||'')+' · '+esc(f.reason||'')+'<br>过审改写：'+esc((f.rewriteOptions||[]).join(' / ')||f.suggestion||'')+'</p>').join(''))+(c.semanticReview.detail?'<small>'+esc(c.semanticReview.detail)+'</small>':'')+'</div>':'';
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
    const localIds=(state.auditTempAssets||[]).map(x=>String(x.id)).filter(Boolean);
    const selected=(ids&&ids.length)?ids:localIds;
    if(!selected.length)return toast('请先通过上方按钮上传本地待检视频');
    const platform=$('compliancePlatform')?.value||'douyin';
    busy=true;$('btnBatchAudit').disabled=true;
    try{const r=await api('/api/compliance/batch-audit',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({assetIds:selected,platform,deepReview:true})});runId=r.runId;localStorage.setItem('director.audit.lastRun',runId);await poll();}catch(e){busy=false;$('btnBatchAudit').disabled=false;toast(e.message,6000);}
  }
  if($('complianceAssets'))installSmartPicker('complianceAssets','待检测素材');
  fillAuditAssets();batchSummary();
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

  const PLATFORM_TO_PROVIDER={douyin:'douyin'};
  const VALID_PROVIDERS=new Set(['douyin','qianchuan','kaogujia','chanmama','custom']);
  function syncProviderFromPlatform(platformValue){
    const sel=$('radarBrowserProvider');if(!sel)return;
    if(!VALID_PROVIDERS.has(sel.value))sel.value='douyin';
    const wrap=$('radarCustomUrlWrap');if(wrap)wrap.hidden=sel.value!=='custom';
  }
  function singleUrl(){
    const url=($('radarCustomUrl')?.value||'').trim();
    if(!/^https?:\/\/[^\s]+$/i.test(url))throw new Error('请先填写以 http:// 或 https:// 开头的单网址');
    return url;
  }
  $('radarBrowserProvider')?.addEventListener('change',()=>syncProviderFromPlatform(''));
  async function loadRadarMeta() {
    const d=await api('/api/hot-radar/sources');
    const category=$('radarCategory'),prior=category.value;category.innerHTML='<option value="">全部类目</option>'+Object.keys(d.categories).map(k=>'<option>'+esc(k)+'</option>').join('');if([...category.options].some(o=>o.value===prior))category.value=prior;
    ctx.setRadarTaxonomy(d.categories);
    $('radarPlatform').value='douyin';
    const draw=()=>{$('radarPlatforms').innerHTML=`<button type="button" class="active" data-platform="douyin">抖音（仅采集抖音）</button>`;};draw();
    $('radarPlatforms').onclick=e=>{if(!e.target.closest('[data-platform]'))return;$('radarPlatform').value='douyin';syncProviderFromPlatform('douyin');loadRadar();};
  }
  $('btnRadarOpenQuick')?.addEventListener('click',async()=>{
    const b=$('btnRadarOpenQuick');b.disabled=true;
    try{
      await api('/api/hot-radar/browser-ensure',{method:'POST',headers:{'Content-Type':'application/json'},body:'{}'});
      const provider=$('radarBrowserProvider')?.value||'douyin';
      if(provider==='custom'){
        const url=singleUrl();
        const r=await api('/api/hot-radar/browser-open',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({provider:'custom',url,headless:false})});
        toast('已打开单网址：'+url+'，请在弹出窗口登录',6000);
        return;
      }
      const keyword=$('radarKeyword')?.value||'';
      const r=await api('/api/hot-radar/browser-open',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({provider,keyword})});
      toast('已打开：'+r.name+'，请在弹出窗口扫码登录',6000);
      $('btnRadarBrowserStatus')?.click();
    }catch(e){toast(e.message,5000);}
    finally{b.disabled=false;}
  });
  $('btnRadarRefresh').addEventListener('click',async()=>{
    const b=$('btnRadarRefresh');b.disabled=true;b.textContent='抓取中…';
    try{
      const limit=$('radarLimit').value==='custom'?($('radarLimitCustom')?.value||20):$('radarLimit').value;
      const basePayload={category:$('radarCategory').value,subcategory:$('radarSubcategory')?.value||'',period:$('radarPeriod').value,keyword:$('radarKeyword').value,limit};
      await api('/api/hot-radar/browser-ensure',{method:'POST',headers:{'Content-Type':'application/json'},body:'{}'});
      const provider=VALID_PROVIDERS.has($('radarBrowserProvider')?.value)?$('radarBrowserProvider').value:'douyin';
      if(provider==='custom'){
        const url=singleUrl();
        const r=await api('/api/hot-radar/browser-capture',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({provider:'custom',url,...basePayload})});
        await loadRadarMeta();await loadRadar();
        toast(r.message||('单网址抓取完成：'+Number(r.captured||0)+' 条'),7000);
        return;
      }
      let currentStatus=await api('/api/hot-radar/browser-status');
      let p=(currentStatus.providers||[]).find(x=>x.id===provider);
      if(!p||!p.open){
        await api('/api/hot-radar/browser-open',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({provider,headless:false,keyword:basePayload.keyword})});
        currentStatus=await api('/api/hot-radar/browser-status');
        p=(currentStatus.providers||[]).find(x=>x.id===provider);
      }
      if(p&&p.state==='login_required'){
        await api('/api/hot-radar/browser-open',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({provider,headless:false,keyword:basePayload.keyword})});
        toast('当前板块需要登录：已弹出窗口，请扫码登录「'+(p.name||provider)+'」后再点抓取',8000);
        return;
      }
      const r=await api('/api/hot-radar/browser-capture',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({provider,...basePayload})});
      await loadRadarMeta();await loadRadar();
      $('btnRadarBrowserStatus')?.click();
      const capEl=$('radarCaptureResult');
      const msg=r.message||('抓取完成：'+Number(r.captured||0)+' 条');
      if(capEl)capEl.innerHTML=esc(msg)+' <button type="button" class="btn small primary" style="margin-left:8px" onclick="document.getElementById(\'btnCaptureGoRadar\')?.click()">去热点素材榜筛选 →</button>';
      toast(msg,7000);
    }catch(e){toast(e.message,6000);}
    finally{b.disabled=false;b.textContent='🚀 抓取当前板块';}
  });
  document.addEventListener('workbench:view',e=>{if(e.detail==='radar'||e.detail==='radar-capture'){loadRadarMeta().catch(err=>toast(err.message));if(e.detail==='radar')loadRadar().catch(err=>toast(err.message));}});loadRadarMeta().catch(err=>toast(err.message));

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
