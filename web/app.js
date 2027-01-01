import { initHandoff, renderDashboard } from './handoff.js';
import { initCanvasStudio } from './canvas.js';

const $ = (id) => document.getElementById(id);

function installSmartPicker(selectId, label, searchId='') {
  const select=$(selectId);if(!select||select.dataset.smartPicker==='1')return;
  select.dataset.smartPicker='1';
  if(select.multiple){
    if(select.parentElement.tagName==='LABEL') { const old=select.parentElement,field=document.createElement('div');field.className='field '+(old.classList.contains('full')?'full':'');while(old.firstChild)field.append(old.firstChild);old.replaceWith(field); }
    const root=document.createElement('div');root.className='media-picker';
    const search=searchId?$(searchId):document.createElement('input');
    if(!searchId){search.className='input smart-picker-search';search.type='search';search.placeholder='搜索'+label;search.setAttribute('aria-label','搜索'+label);}
    const list=document.createElement('div');list.className='media-pick-list';list.setAttribute('role','listbox');list.setAttribute('aria-label',label);list.setAttribute('aria-multiselectable','true');
    const foot=document.createElement('div');foot.className='media-pick-foot';const count=document.createElement('small');count.className='muted smart-picker-count';
    const actions=document.createElement('span');actions.innerHTML='<button type="button" class="picker-link" data-pick-all>全选当前</button><button type="button" class="picker-link" data-pick-clear>清空</button>';
    foot.append(count,actions);root.append(list,foot);if(!searchId)root.prepend(search);select.before(root);select.hidden=true;
    let shown=20;
    const assetFor=id=>[...(state.cloudAssets||[]),...(state.auditTempAssets||[]),...(state.remixClips||[]),...(state.generations||[]),...(state.postSources||[]),...(state.jobs||[]),...(state.products||[])].find(x=>String(x.id)===String(id));
    const visible=()=>{const words=search.value.trim().toLocaleLowerCase().split(/\s+/).filter(Boolean);return [...select.options].filter(o=>!o.hidden&&(!words.length||words.every(w=>o.textContent.toLocaleLowerCase().includes(w))));};
    const change=()=>select.dispatchEvent(new Event('change',{bubbles:true}));
    const draw=()=>{
      const options=visible();list.innerHTML='';
      options.slice(0,shown).forEach(option=>{
        const asset=assetFor(option.value)||{},product=(state.products||[]).some(x=>String(x.id)===option.value),image=(asset.mediaKind||asset.kind)==='image';
        const img=asset.thumbUrl||asset.coverUrl||asset.thumbnail||asset.posterUrl||asset.poster||asset.image||asset.imageUrl||asset.img||(!product&&((asset.mediaKind||asset.kind)==='video'||image)?'/api/media-thumb/'+encodeURIComponent(option.value):'');
        const row=document.createElement('div');row.className='media-pick-row'+(option.selected?' is-selected':'');row.setAttribute('role','option');row.setAttribute('aria-selected',String(option.selected));row.tabIndex=0;row.title=option.textContent;
        const source=product?['产品库',asset.price!=null?'¥'+asset.price:'',asset.category].filter(Boolean).join(' · '):[asset.vault==='qianchuan'?'千川素材':asset.vault==='local_uploads'?'本地素材':asset.canvasId?'画布资产':asset.filename?'拆片任务':asset.source||asset.kind||'素材',asset.shotCount?asset.shotCount+' 镜':'',asset.videoCategory||''].filter(Boolean).join(' · ');
        row.innerHTML='<input type="checkbox" tabindex="-1" aria-label="'+esc(option.textContent)+'" '+(option.selected?'checked':'')+'><span class="media-pick-thumb '+(product?'square':'')+'">'+(img?'<img loading="lazy" src="'+esc(img)+'" alt="">':(product?'📦':image?'🖼️':'▶'))+'</span><span class="media-pick-copy"><b>'+esc(option.textContent)+'</b><small>'+esc(source)+'</small></span>';
        row.querySelector('img')?.addEventListener('error',e=>{e.currentTarget.replaceWith(document.createTextNode(product?'📦':image?'🖼️':'▶'));},{once:true});
        const toggle=e=>{e.preventDefault();e.stopPropagation();option.selected=!option.selected;change();};row.addEventListener('click',toggle);row.addEventListener('keydown',e=>{if(e.key===' '||e.key==='Enter')toggle(e);});list.append(row);
      });
      if(!options.length)list.innerHTML='<div class="picker-empty">未找到匹配项</div>';
      if(options.length>shown){const more=document.createElement('button');more.type='button';more.className='picker-load';more.textContent='再显示 20 项';more.onclick=e=>{e.preventDefault();shown+=20;draw();};list.append(more);}
      const selected=[...select.selectedOptions];count.textContent='已选 '+selected.length+' 项 · 共 '+select.options.length+' 项'+(options.length!==select.options.length?' · 匹配 '+options.length:'');count.title=selected.map(o=>o.textContent).join('、');
    };
    actions.querySelector('[data-pick-all]').onclick=e=>{e.preventDefault();visible().forEach(o=>o.selected=true);change();};actions.querySelector('[data-pick-clear]').onclick=e=>{e.preventDefault();[...select.options].forEach(o=>o.selected=false);change();};
    search.addEventListener('input',()=>{shown=20;if(searchId)[...select.options].forEach(o=>o.hidden=false);draw();});select.addEventListener('change',draw);new MutationObserver(draw).observe(select,{childList:true});draw();return;
  }
  if(searchId||select.previousElementSibling?.matches('input[type="search"],.smart-picker-search'))return;
  const search=document.createElement('input');search.className='input smart-picker-search';search.type='search';search.placeholder='搜索'+label;search.setAttribute('aria-label','搜索'+label);select.before(search);
  const update=()=>{const words=search.value.trim().toLocaleLowerCase().split(/\s+/).filter(Boolean);[...select.options].forEach(option=>option.hidden=!!words.length&&!words.every(word=>option.textContent.toLocaleLowerCase().includes(word)));};search.addEventListener('input',update);new MutationObserver(update).observe(select,{childList:true});
}

queueMicrotask(()=>{[['postSourceAssets','素材'],['remixAutoCloudAssets','云库素材'],['remixCloudAssets','云库素材'],['bwJobs','拆片源'],['crMultiJobs','拆片源']].forEach(([id,label])=>installSmartPicker(id,label));installSmartPicker('bwProducts','产品','bwProdSearch');installSmartPicker('crMultiProducts','产品','crMultiProdSearch');});

const VIEW_META = {
  home: ['0. 场景首页', '选择下方场景直接开始，右上角可随时切换极简/专业模式与三套主题'],
  radar: ['1. 热点素材榜', '抓取热点素材、人工筛选删除，并一键存入云端「热点素材库」'],
  analytics: ['2. 爆款模板统计', '真实归档聚合 · 类目指数与 ROI · 框架占比'],
  hub: ['3. 爆点库与导出', '爆点归档、结构复用与执行单导出'],
  jobs: ['4. 拆片任务池', '上传视频拆解，查看任务与逐镜产物'],
  reverse: ['5. 拆解与反推', '逐镜画面、爆点分析、人物与场景资产'],
  creative: ['6. 单视频爆款升级', '单条源素材与产品的深度改写'],
  studio: ['7. AI 创作画布', '节点资产生成与连线流转'],
  remix: ['8. 千川一键混剪', '选择千川账户、成片时长和视频条数，无需手选分镜，一键智能混剪成片'],
  post: ['8. 千川一键混剪', '选择千川账户、成片时长和视频条数，无需手选分镜，一键智能混剪成片'],
  dedup: ['9. 去重与去水印', '本地 FFmpeg 多维视觉/音频/MD5 去重 · 预设与自定义去水印'],
  ecom: ['10. 电商主图与详情页', 'AI 优化产品卖点 → 人工确认 → 按平台风格批量生图'],
  aigc: ['11. 脑洞片场', '想法 → 创意包 → 全局设定与脚本门禁 → 分镜预演与多轨时间轴 → 音色配音 → 2D 成片与复刻'],
  cloud: ['12. 云端视频库', '封面直显、真实投放指标与审片归档'],
  compliance: ['13. 合规与查重', '批量预筛 · 画面、口播与分镜节奏三维查重'],
  products: ['14. 产品 Brief', '8768 货盘同步 · 真实保本 ROI · 竞品差评反击脚本'],
  api: ['15. API与引擎设置', '一次保存永久沿用，全局通用（支持 Codex /responses 与标准 OpenAI 协议）'],
  settings: ['15. API与引擎设置 · 引擎路径', '配置本地 8766 rea-video 引擎地址与产物目录'],
  batch: ['多视频批量升级', '多素材 × 多产品批量裂变与灰度抽检'],
};

const VIEW_STAGE = {
  home: '总览',
  radar: '阶段一 · 找爆款',
  analytics: '阶段一 · 找爆款',
  hub: '阶段一 · 找爆款',
  jobs: '阶段二 · 拆与写',
  reverse: '阶段二 · 拆与写',
  creative: '阶段二 · 拆与写',
  studio: '阶段三 · 生与剪',
  post: '阶段三 · 生与剪',
  remix: '阶段三 · 生与剪',
  dedup: '阶段三 · 生与剪',
  ecom: '阶段三 · 生与剪',
  aigc: '阶段三 · 生与剪',
  batch: '阶段三 · 生与剪',
  cloud: '阶段四 · 管与审',
  compliance: '阶段四 · 管与审',
  products: '系统配置',
  api: '系统配置',
  settings: '系统配置',
};

const state = {
  health: null,
  jobs: [],
  topics: [],
  topicCategories: [],
  topicFilter: '全部',
  topicGradeFilter: '全部',
  topicSearch: '',
  suggestedThemes: [],
  creatives: [],
  products: [],
  generations: [],
  batches: [],
  cloudAssets: [],
  auditTempAssets: [],
  cloudAccounts: [],
  cloudAccountId: localStorage.getItem('director.cloud.accountId') || '1870961139812364',
  cloudVault: 'qianchuan',
  cloudPage: 1,
  cloudSelection: new Set(),
  pendingAuditIds: [],
  remixClips: [],
  remixBatches: [],
  remixSelected: new Set(),
  remixLearning: null,
  remixSources: [],
  remixUnmapped: 0,
  postSources: [],
  editTemplates: [],
  canvasProjects: [],
  postEdits: [],
  radarItems: [],
  analyticsData: null,
  studioMode: 'image',
  currentBd: null,
  currentReversePack: null,
  currentBdTab: 'shots',
  currentCreative: null,
  currentCrTab: 'concept',
  currentProductId: '',
  currentSheetKind: 'shooting',
  currentSheets: null,
  currentFullMd: '',
  pickedFile: null,
  pickedFiles: [],
  liveJobId: null,
  pollTimer: null,
};

let canvasStudio = null;

function toast(msg, ms = 3000) {
  const el = $('toast');
  el.textContent = msg;
  el.hidden = false;
  clearTimeout(toast._t);
  toast._t = setTimeout(() => { el.hidden = true; }, ms);
}

function esc(s) {
  return String(s == null ? '' : s)
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
}

async function copyText(text, label = '内容') {
  if (!text || !String(text).trim()) return toast(`${label}为空`);
  await navigator.clipboard.writeText(String(text));
  toast(`已复制：${label}`);
}

// Native disclosure menus retain keyboard access and close after choosing an action.
document.addEventListener('click', (event) => {
  document.querySelectorAll('details.more-menu[open]').forEach((menu) => {
    if (!menu.contains(event.target) || event.target.closest('button, a')) menu.open = false;
  });
});
document.addEventListener('keydown', (event) => {
  if (event.key !== 'Escape') return;
  document.querySelectorAll('details.more-menu[open]').forEach((menu) => {
    menu.open = false;
    menu.querySelector('summary')?.focus();
  });
});

async function api(path, opts = {}) {
  const r = await fetch(path, opts);
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.error || `HTTP ${r.status}`);
  return data;
}

function switchView(name) {
  const currentView = document.querySelector('.view.active')?.id?.replace(/^view-/, '');
  if (name === 'studio' && currentView && currentView !== 'studio') state.canvasReturnView = currentView;
  document.body.classList.toggle('canvas-fullscreen', name === 'studio');
  const navTarget=name==='post'?'remix':name;
  document.querySelectorAll('.nav-item').forEach((b) => b.classList.toggle('active', b.dataset.view === navTarget || (name==='settings' && b.dataset.view==='api')));
  document.querySelectorAll('.view').forEach((v) => v.classList.toggle('active', v.id === `view-${name}`));
  const activeStage = document.querySelector('.nav-item.active')?.closest('.nav-stage');
  if (activeStage) activeStage.classList.remove('collapsed');
  const [title, sub] = VIEW_META[name] || ['编导工作台', ''];
  const isSimple = document.documentElement.getAttribute('data-ui-mode') === 'simple';
  const activeNavBtn = document.querySelector(`.nav-item[data-view="${navTarget}"]`);
  const simpleTitle = isSimple ? activeNavBtn?.querySelector('.nav-simple')?.textContent?.trim() : '';
  if ($('pageStagePill')) $('pageStagePill').textContent = VIEW_STAGE[name] || '工作台';
  $('pageTitle').textContent = simpleTitle || title;
  $('pageSub').textContent = sub;
  if(name==='compliance'&&typeof renderComplianceAssetOptions==='function')renderComplianceAssetOptions();
  document.dispatchEvent(new CustomEvent('workbench:view',{detail:name}));
}
document.addEventListener('click',e=>{const back=e.target.closest('[data-canvas-back]');if(back){switchView(state.canvasReturnView||'jobs');return;}const tab=e.target.closest('[data-editing-mode]');if(tab)switchView(tab.dataset.editingMode);});

function switchBdTab(tabName) {
  state.currentBdTab = tabName;
  const advancedNames = { global: '全局与负面词', characters: '人物资产', scenes: '场景资产' };
  if ($('bdAdvancedSummary')) $('bdAdvancedSummary').textContent = advancedNames[tabName] ? '⋯ ' + advancedNames[tabName] : '⋯ 制作资产（高级）';
  document.querySelectorAll('#bdSubTabs .tab').forEach((t) => t.classList.toggle('active', t.dataset.bdtab === tabName));
  document.querySelectorAll('.bd-subview').forEach((v) => v.classList.toggle('active', v.id === `bdsub-${tabName}`));
}

function switchCrTab(name) {
  state.currentCrTab = name;
  const advancedNames = { global: '全局与负面词', characters: '人物资产', scenes: '场景资产' };
  if ($('crAdvancedSummary')) $('crAdvancedSummary').textContent = advancedNames[name] ? '⋯ ' + advancedNames[name] : '⋯ 制作资产（高级）';
  document.querySelectorAll('#crSubTabs .tab').forEach((t) => t.classList.toggle('active', t.dataset.crtab === name));
  document.querySelectorAll('.cr-subview').forEach((v) => v.classList.toggle('active', v.id === `crsub-${name}`));
}

// ---------------- Boot & Refresh ----------------
async function refreshAll() {
  try {
    // 每个数据源独立降级：单个接口失败不再让 Promise.all 整体 reject，
    // 否则 renderHealth 不会执行，侧栏状态会一直停在初始的「检测中…」。
    let health = null;
    try {
      health = await api('/api/health');
      state.health = health;
    } catch (err) {
      setStatusUnavailable('服务健康检查失败：' + err.message);
    }
    const [jobsRes, topicsRes, crRes, prodRes, setRes, genRes, batchRes, cloudRes, remixRes, remixBatchRes, canvasListRes, postSourcesRes, radarRes, analyticsRes, tempAuditRes, editTemplatesRes, remixSourceRes] = await Promise.all([
      api('/api/rea/jobs').catch(() => ({ jobs: [], _error: true })),
      api('/api/topics').catch(() => ({ items: [], categories: [], _error: true })),
      api('/api/creatives').catch(() => ({ items: [], _error: true })),
      api('/api/products').catch(() => ({ items: [], _error: true })),
      api('/api/settings').catch(() => ({ settings: {}, presets: [], _error: true })),
      api('/api/studio/generations').catch(() => ({ items: [], _error: true })),
      api('/api/workflow/batches').catch(() => ({ items: [], _error: true })),
      api('/api/cloud/assets').catch(() => ({ items: [], accounts: [], _error: true })),
      api('/api/remix/clips').catch(() => ({ items: [], _error: true })),
      api('/api/remix/batches').catch(() => ({ items: [], _error: true })),
      api('/api/canvases').catch(() => ({ items: [], _error: true })),
      api('/api/post/sources').catch(() => ({ items: [], _error: true })),
      api('/api/hot-radar?period=all&limit=50').catch(() => ({ items: [], total: 0, _error: true })),
      api('/api/analytics/templates?'+new URLSearchParams({category:$('analyticsCategory')?.value||'',period:$('analyticsPeriod')?.value||'30d',accountId:(state.cloudAccountId&&state.cloudAccountId!=='all'?state.cloudAccountId:''),aiTag:$('analyticsAiTag')?.value||'',sourceScope:$('analyticsSourceScope')?.value||'qianchuan'})).catch(() => ({ categoryTemplates: [], templates: [], _error: true })),
      api('/api/compliance/temp-assets').catch(() => ({ items: [], _error: true })),
      api('/api/post/edit-templates').catch(() => ({ items: [], _error: true })),
      api('/api/remix/source-usage').catch(() => ({ sources: [], unmapped: 0, _error: true })),
    ]);
    state.jobs = jobsRes.jobs || [];
    state.topics = topicsRes.items || [];
    state.topicCategories = topicsRes.categories || [];
    state.creatives = crRes.items || [];
    state.products = prodRes.items || [];
    state.generations = genRes.items || [];
    state.batches = batchRes.items || [];
    state.cloudAssets = cloudRes.items || [];
    state.auditTempAssets = tempAuditRes.items || [];
    state.cloudAccounts = cloudRes.accounts || [];
    state.remixClips = remixRes.items || [];
    state.remixBatches = remixBatchRes.items || [];
    state.remixLearning = remixBatchRes.learning || null;
    state.remixSources = remixSourceRes.sources || [];
    state.remixUnmapped = remixSourceRes.unmapped || 0;
    state.postSources = postSourcesRes.items || [];
    state.editTemplates = editTemplatesRes.items || [];
    state.radarItems = radarRes.items || []; state.radarStatus = radarRes; state.analyticsData = analyticsRes;
    renderComplianceAssetOptions();
    if (!state.cloudAccountId && cloudRes.defaultAccountId) state.cloudAccountId = cloudRes.defaultAccountId;
    state.canvasProjects = canvasListRes.items || [];
    if (!state.canvasLoaded) {
      const chosen = state.canvasProjects.find(x => x.id === state.canvas?.id) || state.canvasProjects[0];
      if (chosen) { const full = await api(`/api/canvases/${encodeURIComponent(chosen.id)}`); state.canvas = full.canvas; state.canvasLoaded = true; }
    }

    if (health) renderHealth(health);
    renderRadar(); renderAnalytics(); if (typeof renderDedupAssetOptions === 'function') renderDedupAssetOptions(); if (typeof loadEcomProjects === 'function') loadEcomProjects();
    renderJobs();
    renderJobSelects();
    renderProductSelects();
    renderTopicArchive();
    renderCreativesList();
    renderStudioSources();
    renderCanvas();
    renderCanvasProjects();
    renderPostStudio();
    renderBatchView();
    renderCloudVault();
    renderRemix();
    renderProducts();
    renderApiCenter(setRes.settings || {}, setRes.presets || [], health, setRes.imgPresets || [], setRes.vidPresets || [], setRes.cloudPresets || []);
    renderSettings(setRes.settings || {});
    renderSheetSelect();
  } catch (err) {
    setStatusUnavailable('刷新失败：' + err.message);
  }
}

// 健康检查失败时的显式状态：避免侧栏永远停在初始的「检测中…」。
function setStatusUnavailable(message) {
  const rea = $('dotRea'), reaText = $('txtRea'), ai = $('dotAi'), aiText = $('txtAi');
  if (rea) rea.className = 'dot';
  if (reaText) reaText.textContent = '8766 状态未知';
  if (ai) ai.className = 'dot warn';
  if (aiText) aiText.textContent = 'API 状态未知';
  const pill = $('pillApi');
  if (pill) { pill.className = 'nav-pill warn'; pill.textContent = '未验'; }
  if (message) toast(message, 5000);
}

function renderHealth(h) {
  const rea = h.rea || {};
  $('dotRea').className = 'dot ' + (rea.online ? 'on' : '');
  $('txtRea').textContent = rea.online ? '8766 在线' : '8766 离线';
  $('dotAi').className = 'dot ' + (h.aiConfigured ? 'on' : 'warn');
  $('txtAi').textContent = h.aiConfigured ? `API: ${h.aiModel}` : 'API 未配置';
  const pill = $('pillApi');
  if (pill) {
    pill.className = 'nav-pill ' + (h.aiConfigured ? 'ok' : 'warn');
    pill.textContent = h.aiConfigured ? '已通' : '未配';
  }
  $('optVlm').disabled = !rea.vlm_configured;
  if (!rea.vlm_configured) $('optVlm').checked = false;

  $('cntJobs').textContent = String(state.jobs.length);
  if($('cntTopics'))$('cntTopics').textContent = String(state.topics.length);
  $('cntCreatives').textContent = String(state.creatives.length);
  if ($('cntGens')) $('cntGens').textContent = String(state.generations.length);
  if ($('cntBatches')) $('cntBatches').textContent = String(state.batches.length);
  if ($('cntCloud')) $('cntCloud').textContent = String(state.cloudAssets.length);
  $('cntProducts').textContent = String(state.products.length);

  if ($('homeCntTopics')) $('homeCntTopics').textContent = String(state.topics.length);
  if ($('homeCntJobs')) $('homeCntJobs').textContent = String(state.jobs.length);
  if ($('homeCntCreatives')) $('homeCntCreatives').textContent = String(state.creatives.length);
  if ($('homeCntGens')) $('homeCntGens').textContent = String(state.generations.length);
  if ($('homeCntCloud')) $('homeCntCloud').textContent = String(state.cloudAssets.length);
  if ($('homeCntProducts')) $('homeCntProducts').textContent = String(state.products.length);
}

// ---------------- 1. 拆片任务池 ----------------
function renderJobs() {
  $('jobListMeta').textContent = `${state.jobs.length} 条`;
  const wrap = $('jobList');
  if (!state.jobs.length) {
    wrap.innerHTML = '<div class="empty-box">暂无拆片记录，请在左侧上传视频。</div>';
    return;
  }
  const validJobs = (state.jobs || []).filter((j) => j.hasBreakdown && j.status !== 'error');
  wrap.innerHTML = validJobs.map((j) => {
    const title = j.displayName || j.ocrTitle || j.filename;
    const meta = [
      j.duration ? `${Number(j.duration).toFixed(1)}s` : null,
      j.shots != null ? `${j.shots} 镜` : null,
      j.vlmActive ? 'VLM' : '信号+OCR',
    ].filter(Boolean).join(' · ');
    return `
      <div class="job-card">
        ${j.thumbUrl ? `<img class="job-thumb" src="${esc(j.thumbUrl)}" alt="">` : '<div class="job-thumb"></div>'}
        <div>
          <div class="job-title">${esc(title)}</div>
          <div class="muted">${esc(meta || j.id)}</div>
        </div>
        <div class="row-gap">
          ${j.hasBreakdown ? `<button class="btn small" data-open-rev="${esc(j.id)}">拆解与反推</button>` : ''}
          <button class="btn small danger ghost" data-del-job="${esc(j.id)}">删</button>
        </div>
      </div>
    `;
  }).join('');

  wrap.querySelectorAll('[data-open-rev]').forEach((b) => b.addEventListener('click', () => openUnifiedStudio(b.dataset.openRev)));
  wrap.querySelectorAll('[data-del-job]').forEach((b) => b.addEventListener('click', async () => {
    const id = b.dataset.delJob;
    if (!confirm(`确定删除拆片 ${id} 吗？`)) return;
    await api(`/api/rea/job/${encodeURIComponent(id)}`, { method: 'DELETE' });
    await refreshAll();
    toast('已删除拆片');
  }));
}

function renderJobSelects() {
  const done = state.jobs.filter((j) => j.hasBreakdown);
  const opts = done.length
    ? done.map((j) => `<option value="${esc(j.id)}">${esc(j.displayName || j.ocrTitle || j.filename)}（${j.shots || 0}镜 · ${Number(j.duration || 0).toFixed(0)}s）</option>`).join('')
    : '<option value="">— 暂无已完成拆片 —</option>';
  ['revJobSelect', 'crSourceJob'].forEach((id) => {
    const el = $(id);
    if (!el) return;
    const prev = el.value;
    el.innerHTML = opts;
    if (prev && done.some((j) => j.id === prev)) el.value = prev;
  });
}

function takeFiles(fileList) {
  const arr = Array.from(fileList || []).filter(Boolean);
  if (!arr.length) return;
  state.pickedFiles = arr;
  state.pickedFile = arr[0];
  $('pickedFile').hidden = false;
  if (arr.length === 1) {
    $('pickedFile').textContent = `${arr[0].name}（${(arr[0].size / 1048576).toFixed(2)} MB）`;
    if ($('jobCustomTitle')) $('jobCustomTitle').hidden = false;
    $('btnStartJob').textContent = '上传并拆解';
  } else {
    const totalMb = (arr.reduce((s, f) => s + f.size, 0) / 1048576).toFixed(1);
    $('pickedFile').textContent = `已选 ${arr.length} 条视频（共 ${totalMb} MB）：${arr.map((f) => f.name).slice(0, 3).join('、')}${arr.length > 3 ? '…' : ''}`;
    if ($('jobCustomTitle')) $('jobCustomTitle').hidden = true;
    $('btnStartJob').textContent = `批量上传并依次拆解（${arr.length} 条）`;
  }
  $('btnStartJob').disabled = false;
}

async function runSingleUploadJob(file, customTitle = '') {
  $('liveJobBox').hidden = false;
  $('btnCancelJob').hidden = false;
  $('liveJobName').textContent = customTitle || file.name;
  $('liveJobState').textContent = 'uploading';
  $('liveJobLog').textContent = '上传中…';
  const upRes = await fetch('/api/rea/upload', {
    method: 'POST',
    headers: { 'Content-Type': 'application/octet-stream', 'X-Filename': encodeURIComponent(file.name) },
    body: file,
  });
  const up = await upRes.json();
  if (!upRes.ok) throw new Error(up.error || '上传失败');
  state.liveJobId = up.id;
  if (customTitle) {
    await api(`/api/rea/job/${encodeURIComponent(up.id)}/meta`, {
      method: 'PUT', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ displayName: customTitle }),
    }).catch(() => {});
  }
  await api('/api/rea/run', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      id: up.id,
      opts: {
        vlm: $('optVlm').checked && !$('optVlm').disabled,
        no_ocr: !$('optOcr').checked,
        no_packaging: !$('optPack').checked,
        no_stems: !$('optStems').checked,
        no_asr: !$('optAsr').checked,
        lang: 'zh', ocr_lang: 'zh',
      },
    }),
  });
  return new Promise((resolve) => {
    clearInterval(state.pollTimer);
    state.pollTimer = setInterval(async () => {
      try {
        const st = await api(`/api/rea/job/${encodeURIComponent(up.id)}`);
        $('liveJobState').textContent = st.state || 'running';
        $('liveJobElapsed').textContent = `${st.elapsed || 0}s`;
        $('liveJobLog').textContent = (st.log || []).slice(-25).join('\n');
        if (['done', 'error', 'cancelled'].includes(st.state)) {
          clearInterval(state.pollTimer);
          resolve(st.state);
        }
      } catch {
        clearInterval(state.pollTimer);
        resolve('error');
      }
    }, 1500);
  });
}

async function startUploadAndRun() {
  const files = state.pickedFiles?.length ? state.pickedFiles : (state.pickedFile ? [state.pickedFile] : []);
  if (!files.length) return;
  $('btnStartJob').disabled = true;
  const customTitle = files.length === 1 ? ($('jobCustomTitle')?.value.trim() || '') : '';
  try {
    let okCount = 0;
    for (let i = 0; i < files.length; i++) {
      if (files.length > 1) toast(`正在拆解第 ${i + 1} / ${files.length} 条：${files[i].name}`);
      const finalState = await runSingleUploadJob(files[i], i === 0 ? customTitle : '');
      if (finalState === 'done') okCount++;
      await refreshAll();
    }
    if ($('jobCustomTitle')) $('jobCustomTitle').value = '';
    if (okCount === 0) {
      toast('❌ 拆片失败：未生成分镜数据，请检查全局 API 配置或 8766 拆片引擎日志', 6000);
    } else {
      toast(files.length === 1 ? '拆片完成！' : `批量拆片结束：成功 ${okCount} / ${files.length} 条`);
    }
  } catch (err) {
    $('liveJobState').textContent = 'error';
    $('liveJobLog').textContent = err.message;
  } finally {
    $('btnStartJob').disabled = false;
    $('btnCancelJob').hidden = true;
    state.pickedFiles = [];
    state.pickedFile = null;
    $('pickedFile').hidden = true;
    $('btnStartJob').textContent = '上传并拆解';
  }
}

function pollLiveJob(id) {
  clearTimeout(state.pollTimer);
  const tick = async () => {
    try {
      const j = await api('/api/rea/job/' + encodeURIComponent(id));
      $('liveJobState').textContent = j.state;
      $('liveJobElapsed').textContent = `${j.elapsed || 0}s`;
      $('liveJobLog').textContent = (j.log || []).join('\n') || '拆解中…';
      $('liveJobLog').scrollTop = $('liveJobLog').scrollHeight;
      if (j.state === 'done' || j.state === 'error') {
        $('btnCancelJob').hidden = true;
        $('btnStartJob').disabled = false;
        await refreshAll();
        if (j.state === 'done') {
          toast('拆片完成！');
          openUnifiedStudio(id);
        }
        return;
      }
    } catch (err) {
      $('liveJobLog').textContent = err.message;
    }
    state.pollTimer = setTimeout(tick, 1500);
  };
  tick();
}

// ---------------- 2. 拆解与反推（合二为一） ----------------
async function openUnifiedStudio(jobId) {
  const targetId = jobId || $('revJobSelect').value || state.jobs.find((j) => j.hasBreakdown)?.id || '';
  if (!targetId) {
    $('revEmpty').hidden = false;
    $('revWorkspace').hidden = true;
    switchView('reverse');
    return;
  }
  try {
    const [bdRes, rpRes] = await Promise.all([
      api('/api/rea/breakdown/' + encodeURIComponent(targetId)),
      api('/api/rea/reverse-prompt/' + encodeURIComponent(targetId)),
    ]);
    state.currentBd = bdRes.breakdown;
    state.currentReversePack = rpRes.pack;
    $('revJobSelect').value = targetId;
    $('revEmpty').hidden = true;
    $('revWorkspace').hidden = false;
    renderBreakdownShots();
    renderReversePack();
    switchView('reverse');
  } catch (err) {
    toast('加载失败：' + err.message);
  }
}

function renderBreakdownShots() {
  const bd = state.currentBd;
  if (!bd) return;
  $('bdReportLink').href = bd.assets.reportUrl || '#';
  const prov = bd.provenance || {};
  const aiCnt = bd.shots.filter((s) => ['ai_video', 'avatar', 'cg_3d'].includes(s.label)).length;
  const realCnt = bd.shots.filter((s) => ['live_action', 'film_footage', 'screen_capture'].includes(s.label)).length;
  const mixTag = aiCnt && realCnt ? `穿插混合（真实${realCnt}镜 + AI${aiCnt}镜）` : aiCnt ? 'AI生成' : realCnt ? '真实实拍' : '混合';
  const kpis = [
    ['时长', `${bd.source.duration}s`],
    ['镜头', `${bd.summary.shotCount} 镜`],
    ['画面构成', mixTag],
    ['BPM', bd.summary.bpm ? `${Number(bd.summary.bpm).toFixed(1)}` : '—'],
  ];
  $('bdKpis').innerHTML = kpis.map(([k, v]) => `<div class="kpi"><div class="k">${k}</div><div class="v">${esc(v)}</div></div>`).join('');

  $('bdTruthBanner').hidden = true;

  const links = [];
  if (bd.assets.storyboardUrl) links.push(`<a href="${esc(bd.assets.storyboardUrl)}" target="_blank">🖼️ 故事板</a>`);
  if (bd.assets.audioUrl) links.push(`<a href="${esc(bd.assets.audioUrl)}" target="_blank">🎵 音频图</a>`);
  if (bd.assets.vocalsUrl) links.push(`<a href="${esc(bd.assets.vocalsUrl)}" target="_blank">🗣️ 人声轨</a>`);
  if (bd.assets.musicUrl) links.push(`<a href="${esc(bd.assets.musicUrl)}" target="_blank">🎶 配乐轨</a>`);
  $('bdAssets').innerHTML = links.join('');

  const shortShotTag = (sh) => {
    if (['ai_video', 'avatar'].includes(sh.label)) return ['AI生成', 'blue'];
    if (['live_action', 'film_footage'].includes(sh.label)) return ['真实实拍', 'ok'];
    if (sh.label === 'code_render' || sh.label === 'screen_capture') return ['录屏/模板', ''];
    if (sh.label === 'cg_3d' || sh.label === 'anim_2d') return ['AI/动画', 'blue'];
    return [sh.labelZh || '实拍+AI穿插', 'warn'];
  };

  $('bdShots').innerHTML = bd.shots.map((sh, idx) => {
    const [modeLabel, modeCls] = shortShotTag(sh);
    return `
      <article class="shot-card${idx === 0 ? ' selected' : ''}" data-shot-idx="${idx}">
        ${sh.thumbUrl ? `<img class="shot-img" src="${esc(sh.thumbUrl)}" alt="" loading="lazy">` : ''}
        <div class="shot-body">
          <div class="shot-top">
            <span class="badge blue">#${sh.index} · ${sh.start}–${sh.end}s</span>
            <span class="badge ${modeCls}">${esc(modeLabel)}</span>
          </div>
          <div class="shot-kv"><b>字幕：</b>${esc(sh.subtitle || '—')}</div>
          ${sh.overlay ? `<div class="shot-kv"><b>花字：</b>${esc(sh.overlay)}</div>` : ''}
          ${sh.cameraNote ? `<div class="muted">${esc(sh.cameraNote)}</div>` : ''}
        </div>
      </article>
    `;
  }).join('');

  const updatePreview = (idx) => {
    const sh = bd.shots[idx];
    if (!sh) return;
    const [modeLabel, modeCls] = shortShotTag(sh);
    if ($('bdPreviewBadge')) $('bdPreviewBadge').textContent = `#${sh.index} · ${sh.start}–${sh.end}s`;
    if ($('bdPreviewMedia')) {
      $('bdPreviewMedia').innerHTML = sh.thumbUrl
        ? `<img src="${esc(sh.thumbUrl)}" alt="镜头 #${sh.index}">`
        : '<div class="muted">该镜头暂无预览帧</div>';
    }
    if ($('bdPreviewInfo')) {
      $('bdPreviewInfo').innerHTML = `
        <div class="row-gap" style="margin-bottom:6px">
          <span class="badge blue">镜头 #${sh.index}</span>
          <span class="badge ${modeCls}">${esc(modeLabel)}</span>
          <span class="muted">${sh.start}s – ${sh.end}s</span>
        </div>
        <div class="shot-kv"><b>字幕口播：</b>${esc(sh.subtitle || '—')}</div>
        ${sh.overlay ? `<div class="shot-kv" style="margin-top:4px"><b>画面花字：</b>${esc(sh.overlay)}</div>` : ''}
        ${sh.cameraNote ? `<div class="muted" style="margin-top:6px"><b>镜头备注：</b>${esc(sh.cameraNote)}</div>` : ''}
      `;
    }
  };
  if (bd.shots.length) updatePreview(0);
  $('bdShots').querySelectorAll('[data-shot-idx]').forEach((card) => {
    card.addEventListener('click', () => {
      $('bdShots').querySelectorAll('.shot-card.selected').forEach((el) => el.classList.remove('selected'));
      card.classList.add('selected');
      updatePreview(Number(card.dataset.shotIdx));
    });
  });
}

function renderReversePack() {
  const pack = state.currentReversePack;
  if (!pack) return;
  const gs = pack.globalSpec || {};
  const np = pack.negativePrompts || {};
  const sd = pack.scriptDetail || {};
  const va = pack.viralAnalysis || {};
  const rb = pack.replicationBlueprint || {};

  // 1) 爆点分析
  const cats = pack.topicCategories || state.topicCategories || [];
  $('rpViralBox').innerHTML = `
    <div class="card viral-analysis">
      <div class="card-head">
        <h2>🔥 爆点分析与选题归类</h2>
        <div class="row-gap"><button class="btn small" id="btnViralEdit">✏️ 编辑内容</button><button class="btn primary small" id="btnArchiveTopic">📥 归档到爆点库</button></div>
      </div>
      <section class="viral-hero"><div class="viral-grade"><strong>${esc(va.grade || '—')}</strong><span>评级</span></div><div class="viral-meta"><div><span class="badge blue">${esc(va.topicCategory || '未分类')}</span><span class="badge">${esc(va.targetTrack || '未设赛道')}</span></div><h2>${esc(va.whyItWorks || '尚无一句话爆款结论')}</h2><div class="viral-formula"><small>可复用爆款母公式</small><strong id="viralFormulaText">${esc(va.reusableFormula || '等待分析生成母公式')}</strong><button class="btn small" id="btnCopyViralFormula">复制公式</button></div></div></section>
      <div class="viral-highlights"><article><h3>⚡ 前 3 秒钩子</h3><p>${esc(va.hookMechanism || '暂无钩子机制记录')}</p></article><article><h3>🎯 情绪与爽点</h3><div class="viral-tags">${(va.emotionalTriggers || []).map(x => '<span class="badge blue">'+esc(x)+'</span>').join('') || '<span class="muted">暂无标签</span>'}</div></article><article><h3>📈 留存与互动</h3><p><b>中段留存</b> · ${esc(va.retentionDrivers || va.retentionDriver || va.retentionMechanism || '待补充')}</p><p><b>评论转发</b> · ${esc(va.commentBait || va.interactionHook || va.commentHook || '待补充')}</p></article></div>
      <div class="form-grid">
        <label>
          <span>爆款选题分类 *</span>
          <select class="select" style="width:100%" id="vaCategory">
            <option value="">— 选择分类 —</option>
            ${cats.map((c) => `<option value="${esc(c)}" ${va.topicCategory === c ? 'selected' : ''}>${esc(c)}</option>`).join('')}
          </select>
        </label>
        <label>
          <span>评级</span>
          <select class="select" style="width:100%" id="vaGrade">
            <option value="">— 评级 —</option>
            ${['S', 'A', 'B'].map((g) => `<option value="${g}" ${va.grade === g ? 'selected' : ''}>${g} 级</option>`).join('')}
          </select>
        </label>
        <label><span>细分标签</span><input class="input" id="vaTags" placeholder="逗号分隔" value="${esc((va.topicTags || []).join(', '))}"></label>
        <label><span>适配赛道</span><input class="input" id="vaTrack" value="${esc(va.targetTrack || '')}"></label>
        <label class="full"><span>一句话爆点总结</span><input class="input" id="vaWhy" value="${esc(va.whyItWorks || '')}"></label>
        <label class="full"><span>前 3 秒钩子机制</span><textarea class="textarea" rows="2" id="vaHook">${esc(va.hookMechanism || '')}</textarea></label>
        <label class="full"><span>情绪爽点 / 冲突点（每行一条）</span><textarea class="textarea" rows="3" id="vaEmotions">${esc((va.emotionalTriggers || []).join('\n'))}</textarea></label>
        <label class="full"><span>可复制同类型母公式</span><input class="input" id="vaFormula" value="${esc(va.reusableFormula || '')}"></label>
        <label class="full"><span>中段留存驱动</span><input class="input" id="vaRetention" value="${esc(va.retentionDrivers||'')}"></label><label class="full"><span>评论/转发互动钩子</span><input class="input" id="vaCommentBait" value="${esc(va.commentBait||'')}"></label>
      </div>
    </div>
  `;
  const syncVa = () => {
    const v = state.currentReversePack.viralAnalysis;
    v.topicCategory = $('vaCategory').value;
    v.grade = $('vaGrade').value;
    v.topicTags = $('vaTags').value.split(/[,，、]/).map((x) => x.trim()).filter(Boolean);
    v.targetTrack = $('vaTrack').value.trim();
    v.whyItWorks = $('vaWhy').value.trim();
    v.hookMechanism = $('vaHook').value.trim();
    v.emotionalTriggers = $('vaEmotions').value.split('\n').map((x) => x.trim()).filter(Boolean);
    v.reusableFormula = $('vaFormula').value.trim();
    v.retentionDrivers = $('vaRetention').value.trim();
    v.commentBait = $('vaCommentBait').value.trim();
  };
  ['vaCategory', 'vaGrade', 'vaTags', 'vaTrack', 'vaWhy', 'vaHook', 'vaEmotions', 'vaFormula', 'vaRetention', 'vaCommentBait'].forEach((id) => {
    $(id).addEventListener('input', syncVa);
    $(id).addEventListener('change', syncVa);
  });
  $('btnArchiveTopic').addEventListener('click', async () => {
    syncVa();
    const v = state.currentReversePack.viralAnalysis;
    if (!v.topicCategory) return toast('请先选择爆款选题分类');
    const res = await api(`/api/rea/reverse-prompt/${encodeURIComponent(state.currentReversePack.jobId)}/archive`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(v),
    });
    state.currentReversePack = res.pack;
    await refreshAll();
    toast(`已收入「3. 爆点库与导出」→ ${v.topicCategory}`);
  });

  $('rpViralBox').classList.add('viral-readonly');
  $('btnViralEdit').addEventListener('click',async()=>{const box=$('rpViralBox');if(box.classList.contains('viral-readonly')){box.classList.remove('viral-readonly');$('btnViralEdit').textContent='保存并退出编辑';}else{syncVa();try{const res=await api('/api/rea/reverse-prompt/'+encodeURIComponent(state.currentReversePack.jobId),{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify(state.currentReversePack)});state.currentReversePack=res.pack;renderReversePack();toast('爆点分析已保存');}catch(err){toast(err.message,5000);}}});
  $('btnCopyViralFormula').addEventListener('click',async()=>{try{await navigator.clipboard.writeText(va.reusableFormula||'');toast('母公式已复制');}catch(_){toast('复制失败');}});

  // 2) 全局与负面词（已移除 1:1 思路）
  $('rpGlobalBox').innerHTML = `
    <div class="card">
      <div class="card-head">
        <h2>🧭 全局设定</h2>
        <button class="btn small" id="btnCopyPrefix">复制中/英前缀</button>
      </div>
      <div class="form-grid">
        <label><span>画幅与规格</span><input class="input" data-gs="format" value="${esc(gs.format || '')}"></label>
        <label><span>剪辑节奏</span><input class="input" data-gs="rhythm" value="${esc(gs.rhythm || '')}"></label>
        <label class="full"><span>视觉与光影</span><textarea class="textarea" rows="2" data-gs="lightingSpecZh">${esc(gs.lightingSpecZh || '')}</textarea></label>
        <label class="full"><span>声音与节拍</span><input class="input" data-gs="soundSpecZh" value="${esc(gs.soundSpecZh || '')}"></label>
        <label class="full"><span>全局正向风格前缀（中文）</span><textarea class="textarea" rows="2" data-gs="globalPromptPrefixZh">${esc(gs.globalPromptPrefixZh || '')}</textarea></label>
        <label class="full"><span>Global Style Anchor（EN）</span><textarea class="textarea" rows="2" data-gs="globalPromptPrefixEn">${esc(gs.globalPromptPrefixEn || '')}</textarea></label>
      </div>
    </div>
    <div class="card">
      <div class="card-head">
        <h2>🚫 全局负面提示词</h2>
        <button class="btn small" id="btnCopyNeg">复制中/英负面词</button>
      </div>
      <div class="form-grid">
        <label class="full"><span>中文负面提示词</span><textarea class="textarea" rows="3" id="rpNegZh">${esc(np.combinedZh || '')}</textarea></label>
        <label class="full"><span>English Negative Prompt</span><textarea class="textarea" rows="3" id="rpNegEn">${esc(np.combinedEn || '')}</textarea></label>
      </div>
    </div>
  `;
  $('rpGlobalBox').querySelectorAll('[data-gs]').forEach((el) => el.addEventListener('input', () => { state.currentReversePack.globalSpec[el.dataset.gs] = el.value; }));
  $('rpNegZh').addEventListener('input', (e) => { state.currentReversePack.negativePrompts.combinedZh = e.target.value; });
  $('rpNegEn').addEventListener('input', (e) => { state.currentReversePack.negativePrompts.combinedEn = e.target.value; });
  $('btnCopyPrefix').addEventListener('click', () => copyText([gs.globalPromptPrefixZh, gs.globalPromptPrefixEn].filter(Boolean).join('\n\n'), '全局前缀'));
  $('btnCopyNeg').addEventListener('click', () => copyText([np.combinedZh, np.combinedEn].filter(Boolean).join('\n\n'), '全局负面词'));

  // 4) 人物资产（主角锁/单次客串免锁）
  const chars = pack.characters || [];
  $('rpCharList').innerHTML = chars.length ? chars.map((c, idx) => {
    const needLock = c.needConsistency !== false;
    const tierCls = c.tier === 'protagonist' ? 'ok' : c.tier === 'recurring' ? 'blue' : 'warn';
    return `
    <div class="rp-card" data-char-idx="${idx}">
      <div class="row-gap">
        <span class="badge ${tierCls}">${esc(c.tierLabel || (needLock ? '需锁定' : '单次客串·免锁'))}</span>
        <span class="muted">出镜 ${(c.shotIndices || []).length} 镜</span>
        <button class="btn small danger ghost" data-del-char="${idx}" style="margin-left:auto">删</button>
      </div>
      ${(c.refFrames || []).length ? `<div class="ref-strip">${c.refFrames.map((u) => `<img loading="lazy" src="${esc(u)}" alt="">`).join('')}</div>` : ''}
      <div class="form-grid">
        <label><span>名称</span><input class="input" data-cf="name" value="${esc(c.name || '')}"></label>
        <label><span>级别</span>
          <select class="select" style="width:100%" data-char-protag="${idx}">
            <option value="protagonist" ${c.tier === 'protagonist' ? 'selected' : ''}>主角（必做一致性）</option>
            <option value="recurring" ${c.tier === 'recurring' ? 'selected' : ''}>常驻配角（建议锁定）</option>
            <option value="cameo" ${c.tier === 'cameo' ? 'selected' : ''}>单次客串（免一致性）</option>
          </select>
        </label>
        <label class="full"><span>外貌与穿搭</span><input class="input" data-cf="appearance" value="${esc(c.appearance || '')}"></label>
        ${needLock ? `
          <label class="full"><span>一致性锁定 Prompt（ZH）</span><textarea class="textarea" rows="2" data-cf="consistencyPromptZh">${esc(c.consistencyPromptZh || '')}</textarea></label>
          <label class="full"><span>Character Lock（EN）</span><textarea class="textarea" rows="2" data-cf="consistencyPromptEn">${esc(c.consistencyPromptEn || '')}</textarea></label>
        ` : '<div class="muted full">✅ 单次客串，无需制定跨镜一致性锁定词。</div>'}
      </div>
    </div>`;
  }).join('') : '<div class="empty-box">暂无人物资产</div>';
  $('rpCharList').querySelectorAll('[data-char-idx]').forEach((card) => {
    const idx = Number(card.dataset.charIdx);
    card.querySelectorAll('[data-cf]').forEach((inp) => inp.addEventListener('input', () => { state.currentReversePack.characters[idx][inp.dataset.cf] = inp.value; }));
  });
  $('rpCharList').querySelectorAll('[data-char-protag]').forEach((sel) => sel.addEventListener('change', () => {
    const ch = state.currentReversePack.characters[Number(sel.dataset.charProtag)];
    const v = sel.value;
    ch.tier = v; ch.isProtagonist = v === 'protagonist'; ch.needConsistency = v !== 'cameo';
    ch.tierLabel = v === 'protagonist' ? '主角 · 必做一致性锁定' : v === 'recurring' ? '常驻配角 · 建议锁定' : '单次客串 · 无需一致性锁定';
    if (v === 'cameo') { ch.consistencyPromptZh = ''; ch.consistencyPromptEn = ''; }
    renderReversePack();
  }));
  $('rpCharList').querySelectorAll('[data-del-char]').forEach((b) => b.addEventListener('click', () => {
    state.currentReversePack.characters.splice(Number(b.dataset.delChar), 1); renderReversePack();
  }));

  // 5) 场景资产
  const scenes = pack.scenes || [];
  $('rpSceneList').innerHTML = scenes.length ? scenes.map((sc, idx) => `
    <div class="rp-card" data-scene-idx="${idx}">
      <div class="row-gap">
        <span class="badge blue">${esc(sc.unitId || sc.id)}</span>
        <span class="muted">${esc(sc.timeRange || '')}</span>
        <button class="btn small danger ghost" data-del-scene="${idx}" style="margin-left:auto">删</button>
      </div>
      ${(sc.refFrames || []).length ? `<div class="ref-strip">${sc.refFrames.map((u) => `<img loading="lazy" src="${esc(u)}" alt="">`).join('')}</div>` : ''}
      <div class="form-grid">
        <label class="full"><span>场景名称</span><input class="input" data-sf="name" value="${esc(sc.name || '')}"></label>
        <label class="full"><span>环境与道具</span><input class="input" data-sf="environment" value="${esc(sc.environment || '')}"></label>
        <label class="full"><span>场景锁定词（ZH）</span><textarea class="textarea" rows="2" data-sf="scenePromptZh">${esc(sc.scenePromptZh || '')}</textarea></label>
      </div>
    </div>
  `).join('') : '<div class="empty-box">暂无场景资产</div>';
  $('rpSceneList').querySelectorAll('[data-scene-idx]').forEach((card) => {
    const idx = Number(card.dataset.sceneIdx);
    card.querySelectorAll('[data-sf]').forEach((inp) => inp.addEventListener('input', () => { state.currentReversePack.scenes[idx][inp.dataset.sf] = inp.value; }));
  });
  $('rpSceneList').querySelectorAll('[data-del-scene]').forEach((b) => b.addEventListener('click', () => {
    state.currentReversePack.scenes.splice(Number(b.dataset.delScene), 1); renderReversePack();
  }));

  // 6) 脚本细节（逐镜自动关联 @人物、@场景、说话人、画面动作、口播 + 顶部 1:1 完整 AI 生成提示词）
  const charsList = pack.characters || [];
  const scenesList = pack.scenes || [];
  const shotCharTags = (idx) => charsList
    .filter((c) => (c.shotIndices || []).map(Number).includes(Number(idx)))
    .map((c) => `@${c.name || c.id}`);
  const shotSceneTags = (idx) => scenesList
    .filter((sc) => (sc.shotIndices || []).map(Number).includes(Number(idx)))
    .map((sc) => `@${sc.name || sc.id}`);

  const buildFull1to1Prompt = () => {
    const rows = state.currentReversePack?.scriptDetail?.rows || [];
    const header = [
      `【1:1 完全复刻 · 完整 AI 生成提示词｜${pack.displayName || pack.jobId}】`,
      gs.globalPromptPrefixZh ? `全局视觉与风格：${gs.globalPromptPrefixZh}` : '',
      gs.cameraSpecZh ? `镜头语言：${gs.cameraSpecZh}` : '',
      gs.lightingSpecZh ? `光影基调：${gs.lightingSpecZh}` : '',
      gs.consistencyRules ? `一致性约束：${gs.consistencyRules}` : '',
      '花字与字幕规范：全局常驻标题、花字与字幕统一在后期剪辑软件添加，AI 生成画面全程保持干净无文字。',
      '',
      '【逐镜 1:1 执行序列（含 @人物 / @场景 / 画面动作 / 说话人与口播）】',
    ].filter((x) => x !== '');

    const body = rows.map((r) => {
      const cTags = shotCharTags(r.index);
      const sTags = shotSceneTags(r.index);
      const spk = r.speaker || (r.voiceover ? (cTags[0] || '旁白/画外音') : '无口播（纯画面）');
      const action = (r.actionDesc || '').trim() || (r.cameraNote || '').trim() || '按原片实拍构图与运镜执行';
      const vo = (r.voiceover || '').trim();
      const parts = [
        `镜#${r.index}（${r.start}–${r.end}s，${r.duration}s）`,
        cTags.length ? `人物：${cTags.join(' ')}` : '',
        sTags.length ? `场景：${sTags.join(' ')}` : '',
        `画面与镜头怎么做：${action}`,
        vo ? `${spk}说：「${vo}」` : '（本镜无说话，以画面动作与运镜推进）',
        r.sfx ? `音效：${r.sfx}` : '',
      ].filter(Boolean);
      return parts.join(' ｜ ');
    });

    const footer = np.combinedZh ? ['', `【全局负面约束】${np.combinedZh}`] : [];
    return [...header, ...body, ...footer].join('\n');
  };

  $('rpScriptBox').innerHTML = `
    <div class="card">
      <div class="card-head">
        <h2>🤖 完整 AI 生成提示词（1:1 完全复刻 · 含 @人物 / @场景 / 说了什么 / 做了什么）</h2>
        <button class="btn small primary" id="btnCopyFull1to1">一键复制完整 AI 提示词</button>
      </div>
      <textarea class="textarea" rows="10" id="full1to1PromptBox" readonly>${esc(buildFull1to1Prompt())}</textarea>
    </div>
    <div class="card">
      <div class="card-head">
        <h2>逐镜脚本表（${(sd.rows || []).length} 镜 · 无口播镜头也写清怎么拍；花字统一后期剪辑加）</h2>
        <button class="btn small" id="btnCopyShotScript">复制逐镜脚本</button>
      </div>
      <div class="script-table-wrap">
        <table class="script-table">
          <thead><tr><th>镜</th><th>时间</th><th>@人物</th><th>@场景</th><th>画面与动作/镜头怎么做</th><th>说话人</th><th>口播内容</th><th>音效</th></tr></thead>
          <tbody>
            ${(sd.rows || []).map((r, rIdx) => {
              const cTags = shotCharTags(r.index);
              const sTags = shotSceneTags(r.index);
              const spk = r.speaker || (r.voiceover ? (cTags[0] || '旁白/画外音') : '');
              const act = (r.actionDesc || '').trim() || (r.cameraNote || '').trim();
              return `<tr>
                <td><b>#${r.index}</b></td>
                <td style="white-space:nowrap">${r.start}–${r.end}s</td>
                <td>${cTags.length ? cTags.map((t) => `<span class="badge blue">${esc(t)}</span>`).join(' ') : '<span class="muted">—</span>'}</td>
                <td>${sTags.length ? sTags.map((t) => `<span class="badge">${esc(t)}</span>`).join(' ') : '<span class="muted">—</span>'}</td>
                <td><textarea class="textarea" rows="2" style="min-width:190px;padding:4px 6px;font-size:12px" data-row-act="${rIdx}" placeholder="写清本镜画面、动作与运镜（无说话时也要写）">${esc(act)}</textarea></td>
                <td><input class="input" style="min-width:90px;padding:4px 6px;font-size:12px" data-row-speaker="${rIdx}" placeholder="说话人/无" value="${esc(spk)}"></td>
                <td><textarea class="textarea" rows="2" style="min-width:180px;padding:4px 6px;font-size:12px" data-row-vo="${rIdx}" placeholder="无口播留空">${esc(r.voiceover || '')}</textarea></td>
                <td>${esc(r.sfx || '—')}</td>
              </tr>`;
            }).join('')}
          </tbody>
        </table>
      </div>
    </div>
  `;
  const refreshFullPrompt = () => { const box = $('full1to1PromptBox'); if (box) box.value = buildFull1to1Prompt(); };
  $('btnCopyFull1to1').addEventListener('click', () => copyText($('full1to1PromptBox').value, '完整 1:1 AI 生成提示词'));
  $('btnCopyShotScript').addEventListener('click', () => copyText(buildFull1to1Prompt(), '完整逐镜脚本'));
  $('rpScriptBox').querySelectorAll('[data-row-act]').forEach((inp) => {
    inp.addEventListener('input', () => {
      const i = Number(inp.dataset.rowAct);
      if (state.currentReversePack?.scriptDetail?.rows?.[i]) {
        state.currentReversePack.scriptDetail.rows[i].actionDesc = inp.value;
        refreshFullPrompt();
      }
    });
  });
  $('rpScriptBox').querySelectorAll('[data-row-speaker]').forEach((inp) => {
    inp.addEventListener('input', () => {
      const i = Number(inp.dataset.rowSpeaker);
      if (state.currentReversePack?.scriptDetail?.rows?.[i]) {
        state.currentReversePack.scriptDetail.rows[i].speaker = inp.value;
        refreshFullPrompt();
      }
    });
  });
  $('rpScriptBox').querySelectorAll('[data-row-vo]').forEach((inp) => {
    inp.addEventListener('input', () => {
      const i = Number(inp.dataset.rowVo);
      if (state.currentReversePack?.scriptDetail?.rows?.[i]) {
        state.currentReversePack.scriptDetail.rows[i].voiceover = inp.value;
        refreshFullPrompt();
      }
    });
  });

  // 7) AI 故事本生成（自动根据拆片生成，一键按钮开关）
  if (!pack.storyBookMeta) pack.storyBookMeta = { storySpine: '', pacingFlow: '', continuationGuide: '', fullPromptZh: '', fullPromptEn: '' };
  const sbm = pack.storyBookMeta;
  const hasStoryBook = Boolean((sbm.fullPromptZh || '').trim());
  $('rpPromptList').innerHTML = `
    <div class="card">
      <div class="card-head">
        <h2>📖 AI 故事本（按拆片顺序联通 · 告诉 AI 延续思路）</h2>
        <div class="row-gap">
          <button class="btn small primary" id="btnGenStoryBook">${hasStoryBook ? '🔄 重新生成故事本' : '📖 生成 AI 故事本'}</button>
          ${hasStoryBook ? '<button class="btn small" id="btnCopyWholeStoryBook">复制中文故事本</button><button class="btn small" id="btnCopyWholeStoryBookEn">复制英文版</button>' : ''}
        </div>
      </div>
      ${hasStoryBook ? `
      ${(sbm.assetMentions || []).length ? `<div class="row-gap" style="flex-wrap:wrap;margin-bottom:10px"><span class="muted">已 @ 一致性资产：</span>${(sbm.assetMentions || []).map((t) => `<span class="badge blue">${esc(t)}</span>`).join('')}</div>` : ''}
      <div class="form-grid">
        <label class="full"><span>故事主线（开端 → 递进 → 反转高潮 → 收口）</span><textarea class="textarea" rows="2" id="sbSpine">${esc(sbm.storySpine || '')}</textarea></label>
        <label><span>节奏与情绪推进</span><input class="input" id="sbPacing" value="${esc(sbm.pacingFlow || '')}"></label>
        <label><span>AI 延续思路（如何按顺序自然承接不跑偏）</span><input class="input" id="sbCont" value="${esc(sbm.continuationGuide || sbm.continuityLogic || '')}"></label>
        <label class="full"><span>整张 AI 故事本图片提示词（中文 · 已 @ 人物与场景资产保证一致性，按顺序执行）</span><textarea class="textarea" rows="14" id="sbFullZh">${esc(sbm.fullPromptZh || '')}</textarea></label>
        <label class="full"><span>Full AI StoryBook Image Prompt (English)</span><textarea class="textarea" rows="6" id="sbFullEn">${esc(sbm.fullPromptEn || '')}</textarea></label>
      </div>` : `
      <div class="empty-box">尚未生成故事本。点击右上角 <b>「📖 生成 AI 故事本」</b>，系统将自动根据当前拆片的时间轴、台词与画面生成整篇联通的 AI 故事本提示词。</div>`}
    </div>
  `;

  $('btnGenStoryBook').addEventListener('click', async () => {
    const btn = $('btnGenStoryBook');
    btn.disabled = true;
    btn.textContent = '正在根据拆片生成故事本…';
    try {
      const res = await api(`/api/rea/reverse-prompt/${encodeURIComponent(pack.jobId)}/storybook`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({}),
      });
      state.currentReversePack = res.pack;
      renderReversePrompt();
      toast('AI 故事本已生成');
    } catch (e) {
      toast('生成失败：' + e.message);
      btn.disabled = false;
      btn.textContent = hasStoryBook ? '🔄 重新生成故事本' : '📖 生成 AI 故事本';
    }
  });
  if (hasStoryBook) {
    $('sbSpine').addEventListener('input', (e) => { state.currentReversePack.storyBookMeta.storySpine = e.target.value; });
    $('sbPacing').addEventListener('input', (e) => { state.currentReversePack.storyBookMeta.pacingFlow = e.target.value; });
    $('sbCont').addEventListener('input', (e) => { state.currentReversePack.storyBookMeta.continuationGuide = e.target.value; });
    $('sbFullZh').addEventListener('input', (e) => { state.currentReversePack.storyBookMeta.fullPromptZh = e.target.value; });
    $('sbFullEn').addEventListener('input', (e) => { state.currentReversePack.storyBookMeta.fullPromptEn = e.target.value; });
    $('btnCopyWholeStoryBook').addEventListener('click', () => {
      const m = state.currentReversePack.storyBookMeta || {};
      const blocks = [
        `【AI 故事本 · ${pack.displayName || pack.jobId}】`,
        m.storySpine ? `故事主线：${m.storySpine}` : '',
        m.pacingFlow ? `节奏推进：${m.pacingFlow}` : '',
        (m.continuationGuide || m.continuityLogic) ? `AI 延续思路：${m.continuationGuide || m.continuityLogic}` : '',
        gs.globalPromptPrefixZh ? `全局视觉风格：${gs.globalPromptPrefixZh}` : '',
        '',
        m.fullPromptZh || '',
        '',
        np.combinedZh ? `全局负面约束：${np.combinedZh}` : '',
      ].filter((x) => x !== '');
      copyText(blocks.join('\n'), '整篇 AI 故事本提示词');
    });
    $('btnCopyWholeStoryBookEn').addEventListener('click', () => {
      const m = state.currentReversePack.storyBookMeta || {};
      const txt = [
        gs.globalPromptPrefixEn ? `Global Style: ${gs.globalPromptPrefixEn}` : '',
        m.fullPromptEn || '',
        np.combinedEn ? `Negative: ${np.combinedEn}` : '',
      ].filter(Boolean).join('\n\n');
      copyText(txt, 'English StoryBook Prompt');
    });
  }
  loadFiveDim(pack.jobId, pack.fiveDim, false);
  const btnAnalyze = $('btnAnalyzeFiveDim');
  if (btnAnalyze) btnAnalyze.onclick = () => loadFiveDim(pack.jobId, null, true);
  const btnUpgrade = $('btnFiveDimUpgrade');
  if (btnUpgrade) btnUpgrade.onclick = () => {
    state.fiveDimConstraints = state.fiveDim || pack.fiveDim || null;
    switchView('creative');
    toast('已带入五维声景/运镜约束，可继续做爆款升级');
  };
}

async function loadFiveDim(jobId, cached = null, force = false) {
  if (!jobId) return;
  const body = $('fiveDimDiagnosisBody');
  const badge = $('fiveDimEngineBadge');
  let data = (!force && cached && cached.fiveDimShots && cached.fiveDimShots.length) ? cached : null;
  if (!data) {
    if (body) body.textContent = '正在精拆原片声景与运镜（约数秒）…';
    try {
      data = await api(`/api/rea/analyze-5d/${encodeURIComponent(jobId)}`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}',
      });
    } catch (e) {
      if (body) body.textContent = '五维精拆暂不可用：' + e.message;
      return;
    }
  }
  if (!data || !data.ok) {
    if (body) body.textContent = (data && data.error) || '五维精拆未产出有效结果';
    return;
  }
  state.fiveDim = data;
  if (badge) badge.textContent = '引擎：' + (data.soundscapeProfile?.engine || 'offline');
  const ss = data.soundscapeProfile || {};
  const bgm = ss.bgmProfile || {};
  const pacing = data.pacingSummary || {};
  if (body) body.innerHTML = `
    <div style="display:flex;flex-wrap:wrap;gap:8px;margin-bottom:6px">
      <span class="badge blue">${esc(data.diagnosis || '')}</span>
      <span class="badge">底乐 ${bgm.hasContinuousBgm ? '连续' : '无'} · ${esc(bgm.avgLufs ?? '—')} LUFS</span>
      <span class="badge">Ducking ${esc(bgm.recommendedDuckingDb ?? -10)} dB</span>
      <span class="badge">人声段 ${(ss.vocalSegments || []).length} · 卡点 ${(ss.sfxCuePoints || []).length}</span>
      <span class="badge">前3秒 ${pacing.first3sCuts ?? 0} 切 · 共 ${pacing.totalShots ?? 0} 镜</span>
    </div>
    <div><b>复刻混音策略：</b>${esc(ss.replicationAdvice || '—')}</div>
  `;
  const box = $('fiveDimBox');
  if (!box) return;
  const rows = (data.fiveDimShots || []).map((r) => {
    const s5 = r.dimension5Soundscape || {};
    return `<tr>
      <td><b>#${r.shotIndex}</b><br>${esc(r.dimension1Timeline)}</td>
      <td>${esc(r.dimension2Camera)}</td>
      <td>${esc(r.dimension3Subject)}</td>
      <td>${esc(r.dimension4Dialogue)}</td>
      <td>BGM：${esc(s5.bgm)}<br>SFX：${esc(s5.sfx)}<br>Ducking：${esc(s5.duckingDb)} dB · ${esc(s5.vocal)}</td>
    </tr>`;
  }).join('');
  box.innerHTML = `<div class="card">
    <div class="card-head"><h2>📋 五维分镜表（0.1s 精度）</h2><span class="muted">① 时间轴 · ② 景别+运镜 · ③ 主体动作 · ④ 台词气口 · ⑤ 三层声景</span></div>
    <div style="overflow-x:auto"><table class="table" style="min-width:900px;width:100%">
      <thead><tr><th>① 时间轴</th><th>② 景别 + 运镜指令</th><th>③ 画面主体与动作</th><th>④ 台词 + 气口停顿</th><th>⑤ 三层声景（BGM/SFX/Ducking）</th></tr></thead>
      <tbody>${rows || '<tr><td colspan="5" class="muted">暂无镜头数据</td></tr>'}</tbody>
    </table></div>
  </div>`;
}

// ---------------- 3. AI 爆款升级 ----------------
function renderCreativesList() {
  const wrap = $('creativeList');
  const filter = $('creativeProductFilter');
  if (filter) {
    const prev = filter.value;
    filter.innerHTML = '<option value="">全部产品</option>' + (state.products || []).map((p) => '<option value="'+esc(p.id)+'">'+esc(p.name || p.id)+'</option>').join('');
    if ([...filter.options].some((o) => o.value === prev)) filter.value = prev;
  }
  const productId = filter?.value || '';
  const rows = state.creatives.filter((c) => !productId || String(c.productId || '') === productId);
  if (!rows.length) {
    wrap.innerHTML = state.creatives.length ? '<div class="empty-box">当前产品筛选下没有升级方案。</div>' : '<div class="empty-box">暂无方案，在上方输入爆款选题生成。</div>';
    return;
  }
  const activeId = state.currentCreative?.id || '';
  wrap.innerHTML = rows.map((c) => `
    <div class="list-row ${c.id === activeId ? 'active' : ''}" data-cr-id="${esc(c.id)}">
      <div class="t">${esc(c.title)}</div>
      <div class="s">${esc((state.products || []).find((p) => p.id === c.productId)?.name || '未绑定产品')} · ${(c.shots || []).length}镜 · ${c.totalDuration || 0}s</div>
    </div>
  `).join('');
  wrap.querySelectorAll('[data-cr-id]').forEach((el) => el.addEventListener('click', () => openCreative(el.dataset.crId)));
}

function openCreative(id) {
  const found = state.creatives.find((x) => x.id === id);
  if (!found) return;
  state.currentCreative = structuredClone(found);
  renderCreativeDetail();
  renderCreativesList();
}

function renderCreativeDetail() {
  const cr = state.currentCreative;
  if (!cr) {
    $('creativeEmpty').hidden = false;
    $('creativeDetail').hidden = true;
    return;
  }
  $('creativeEmpty').hidden = true;
  $('creativeDetail').hidden = false;
  $('crDetailTitle').textContent = cr.title || '未命名方案';
  $('crDetailMeta').textContent = `参考源：${cr.sourceName || cr.sourceJobId} ｜ ${(cr.shots || []).length} 镜 · ${cr.totalDuration || 0}s`;

  const hits = cr.tabooHits || [];
  $('crTabooAlert').hidden = !hits.length;
  if (hits.length) $('crTabooAlert').textContent = `⚠️ 违禁词命中：` + hits.map((h) => `#${h.shot}「${h.word}」`).join('、');

  const fdc = cr.fiveDimConstraints || (cr.sourceJobId === state.fiveDim?.jobId ? state.fiveDim : null);
  const fdb = $('crFiveDimBanner');
  if (fdb) {
    fdb.hidden = !fdc;
    if (fdc) fdb.innerHTML = `<b>🎚️ 已带入五维约束</b> · ${esc(fdc.diagnosis || '')} · 声景 Ducking ${esc(fdc.soundscapeProfile?.bgmProfile?.recommendedDuckingDb ?? -10)} dB · 共 ${(fdc.fiveDimShots || []).length} 镜五维分镜约束`;
  }

  const cp = cr.concept || {};
  const gs = cr.globalSpec || {};
  const np = cr.negativePrompts || {};

  $('crsub-concept').innerHTML = `
    <div class="form-grid">
      <label class="full"><span>标题</span><input class="input" data-crtop="title" value="${esc(cr.title || '')}"></label>
      <label class="full"><span>一句话高概念</span><input class="input" data-crcp="logline" value="${esc(cp.logline || '')}"></label>
      <label class="full"><span>前 3 秒新 Hook</span><textarea class="textarea" rows="2" data-crcp="coreHook">${esc(cp.coreHook || '')}</textarea></label>
      <label class="full"><span>剧情梗概</span><textarea class="textarea" rows="4" data-crcp="synopsis">${esc(cp.synopsis || '')}</textarea></label>
    </div>
  `;
  $('crsub-concept').querySelectorAll('[data-crtop]').forEach((el) => el.addEventListener('input', () => { state.currentCreative[el.dataset.crtop] = el.value; }));
  $('crsub-concept').querySelectorAll('[data-crcp]').forEach((el) => el.addEventListener('input', () => { state.currentCreative.concept[el.dataset.crcp] = el.value; }));

  $('crsub-global').innerHTML = `
    <div class="form-grid">
      <label><span>画幅与规格</span><input class="input" data-crgs="format" value="${esc(gs.format || '')}"></label>
      <label><span>声音与音乐</span><input class="input" data-crgs="soundSpecZh" value="${esc(gs.soundSpecZh || '')}"></label>
      <label class="full"><span>全局风格前缀（中文）</span><textarea class="textarea" rows="2" data-crgs="globalPromptPrefixZh">${esc(gs.globalPromptPrefixZh || '')}</textarea></label>
      <label class="full"><span>Global Style（EN）</span><textarea class="textarea" rows="2" data-crgs="globalPromptPrefixEn">${esc(gs.globalPromptPrefixEn || '')}</textarea></label>
      <label class="full"><span>全局负面词（中文）</span><textarea class="textarea" rows="2" id="crNegZh">${esc(np.combinedZh || '')}</textarea></label>
      <label class="full"><span>Global Negative（EN）</span><textarea class="textarea" rows="2" id="crNegEn">${esc(np.combinedEn || '')}</textarea></label>
    </div>
  `;
  $('crsub-global').querySelectorAll('[data-crgs]').forEach((el) => el.addEventListener('input', () => { state.currentCreative.globalSpec[el.dataset.crgs] = el.value; }));
  $('crNegZh').addEventListener('input', (e) => { state.currentCreative.negativePrompts.combinedZh = e.target.value; });
  $('crNegEn').addEventListener('input', (e) => { state.currentCreative.negativePrompts.combinedEn = e.target.value; });

  const chars = cr.characters || [];
  $('crsub-characters').innerHTML = `<div class="rp-asset-grid">${chars.length ? chars.map((c, idx) => {
    const needLock = c.needConsistency !== false;
    return `<div class="rp-card" data-crchar="${idx}">
      <div class="row-gap"><strong>${esc(c.name || '角色')}</strong><span class="badge ${needLock ? 'ok' : 'warn'}">${esc(c.tierLabel || (needLock ? '需锁定' : '单次客串·免锁'))}</span></div>
      <div class="muted">${esc([c.appearance, c.outfit].filter(Boolean).join(' · ') || '—')}</div>
      ${needLock ? `<textarea class="textarea" rows="2" data-f="consistencyPromptZh">${esc(c.consistencyPromptZh || '')}</textarea>` : '<div class="muted">✅ 单次客串，无需跨镜一致性锁定</div>'}
    </div>`;
  }).join('') : '<div class="empty-box">暂无人物</div>'}</div>`;

  const scenes = cr.scenes || [];
  $('crsub-scenes').innerHTML = `<div class="rp-asset-grid">${scenes.length ? scenes.map((sc) => `
    <div class="rp-card">
      <strong>${esc(sc.name || '场景')}</strong>
      <div class="muted">${esc([sc.environment, sc.props, sc.lightingMeasured].filter(Boolean).join(' · ') || '—')}</div>
      <div class="muted"><b>锁定词：</b>${esc(sc.scenePromptZh || '—')}</div>
    </div>
  `).join('') : '<div class="empty-box">暂无场景</div>'}</div>`;

  $('crsub-shots').innerHTML = `<div class="rp-stack">${(cr.shots || []).map((s, idx) => `
    <div class="rp-card" data-crshot="${idx}">
      <div class="row-gap">
        <span class="badge blue">#${s.index} · ${s.duration || 0}s</span>
        <span class="badge">${esc(s.narrativeRole || '分镜')}</span>
        <span class="muted">${esc([s.character, s.scene].filter(Boolean).join(' @ '))}</span>
        <button class="btn small primary" data-cr-copy="${idx}" style="margin-left:auto">复制本镜 Prompt</button>
      </div>
      <div class="form-grid">
        <label class="full"><span>画面动作</span><textarea class="textarea" rows="2" data-f="actionDesc">${esc(s.actionDesc || '')}</textarea></label>
        <label class="full"><span>口播台词</span><textarea class="textarea" rows="2" data-f="voiceover">${esc(s.voiceover || '')}</textarea></label>
        <label><span>首帧生图 Prompt</span><textarea class="textarea" rows="2" data-f="imagePromptZh">${esc(s.imagePromptZh || '')}</textarea></label>
        <label><span>视频动态 Prompt</span><textarea class="textarea" rows="2" data-f="videoPromptZh">${esc(s.videoPromptZh || '')}</textarea></label>
      </div>
    </div>
  `).join('')}</div>`;
  $('crsub-shots').querySelectorAll('[data-crshot]').forEach((card) => {
    const idx = Number(card.dataset.crshot);
    card.querySelectorAll('[data-f]').forEach((inp) => inp.addEventListener('input', () => { state.currentCreative.shots[idx][inp.dataset.f] = inp.value; }));
  });
  $('crsub-shots').querySelectorAll('[data-cr-copy]').forEach((b) => b.addEventListener('click', () => {
    const s = state.currentCreative.shots[Number(b.dataset.crCopy)];
    copyText(`【镜 #${s.index} · ${s.duration}s】\n[全局] ${gs.globalPromptPrefixZh || ''}\n[首帧] ${s.imagePromptZh || ''}\n[视频] ${s.videoPromptZh || ''}\n[负面] ${[np.combinedZh, s.shotNegativeZh].filter(Boolean).join('，')}`, `第 #${s.index} 镜 Prompt`);
  }));
}

// ---------------- 3. 爆点库与导出 ----------------
function filteredArchivedTopics() {
  const category = state.topicFilter || '全部';
  const grade = String(state.topicGradeFilter || '全部').toUpperCase();
  const query = String(state.topicSearch || '').trim().toLowerCase();
  return (state.topics || []).filter((topic) => {
    if (category !== '全部' && topic.topicCategory !== category) return false;
    const itemGrade = String(topic.grade || '').toUpperCase();
    if (grade !== '全部' && !itemGrade.startsWith(grade)) return false;
    if (query) {
      const hay = [topic.title, topic.displayName, topic.topicCategory, topic.targetTrack, topic.hookMechanism, topic.whyItWorks, topic.retentionDrivers, topic.commentBait, topic.reusableFormula, topic.fullVoiceoverText, ...(topic.topicTags || []), ...(topic.emotionalTriggers || [])].filter(Boolean).join(' ').toLowerCase();
      if (!query.split(/\s+/).every((word) => hay.includes(word))) return false;
    }
    return true;
  });
}

function topicPercent(value) {
  if (value == null || value === '') return '—';
  let number = Number(value);
  if (!Number.isFinite(number)) return '—';
  if (number >= 0 && number <= 1) number *= 100;
  return number.toFixed(1) + '%';
}

function renderTopicArchive() {
  const categoryEl = $('topicCategoryFilter');
  if (categoryEl) {
    const categories = ['全部', ...(state.topicCategories || [])];
    categoryEl.innerHTML = categories.map((category) => '<option value="' + esc(category) + '">' + esc(category === '全部' ? '全部分类' : category) + '</option>').join('');
    categoryEl.value = categories.includes(state.topicFilter) ? state.topicFilter : '全部';
    categoryEl.onchange = () => { state.topicFilter = categoryEl.value; renderTopicArchive(); };
  }
  const gradeEl = $('topicGradeFilter');
  if (gradeEl) {
    gradeEl.value = state.topicGradeFilter || '全部';
    gradeEl.onchange = () => { state.topicGradeFilter = gradeEl.value; renderTopicArchive(); };
  }
  const searchEl = $('topicSearch');
  if (searchEl) {
    if (searchEl.value !== state.topicSearch) searchEl.value = state.topicSearch || '';
    searchEl.oninput = () => { state.topicSearch = searchEl.value; renderTopicArchive(); };
  }

  const rows = filteredArchivedTopics();
  const wrap = $('topicArchiveGrid');
  if (!wrap) return;
  if ($('topicArchiveCount')) $('topicArchiveCount').textContent = rows.length + ' / ' + state.topics.length + ' 条';
  if (!rows.length) {
    const empty = state.topics.length ? '没有符合筛选条件的爆点，请调整分类、评级或关键词。' : '暂无收集爆点。在「5. 拆解与反推 → 爆点分析」点击「收入爆点收集库」即可沉淀。';
    wrap.innerHTML = '<div class="empty-box">' + empty + '</div>';
    return;
  }

  wrap.innerHTML = rows.map((topic) => {
    const id = esc(String(topic.jobId || ''));
    const title = topic.title || topic.displayName || topic.jobId || '爆点素材';
    const safeTitle = esc(title);
    const emotion = (topic.emotionalTriggers || []).filter(Boolean).join('、') || '—';
    const duration = topic.duration == null ? '—' : metric(topic.duration, 1) + ' 秒';
    const qc3s = topicPercent(topic.qcPlay3s);
    const roi = topic.qcRoi == null ? '—' : metric(topic.qcRoi);
    let media = '<div class="empty-box">该条目没有可用视频预览</div>';
    if (topic.videoUrl) media = '<video controls preload="metadata" src="' + esc(topic.videoUrl) + '" ' + (topic.thumbUrl ? 'poster="' + esc(topic.thumbUrl) + '"' : '') + '></video>';
    else if (topic.thumbUrl) media = '<img loading="lazy" src="' + esc(topic.thumbUrl) + '" alt="' + safeTitle + '">';
    const formula = topic.reusableFormula ? '<div class="formula-highlight">' + esc(topic.reusableFormula) + '</div>' : '';
    const voiceover = topic.fullVoiceoverText ? '<details class="more-opt"><summary>查看完整口播稿</summary><pre class="sheet-pre">' + esc(topic.fullVoiceoverText) + '</pre></details>' : '';
    return '<article class="card topic-archive-card"><div class="media-frame">' + media + '</div>' +
      '<div class="card-head"><div><span class="badge blue">' + esc(topic.grade || '未评级') + '</span> <span class="badge">' + esc(topic.topicCategory || '未分类') + '</span><span class="muted">3 秒 ' + qc3s + ' · ROI ' + roi + ' · ' + Number(topic.shotCount || 0) + ' 镜 · ' + duration + '</span><h3>' + safeTitle + '</h3></div></div>' +
      '<p>' + esc(topic.whyItWorks || '尚无一句话爆款结论。') + '</p>' + formula +
      '<div class="muted topic-usage">' + (topic.analyzedWithVision ? '已做看图反推' : '仅实测拆解') + ' · 已复用 ' + Number(topic.usageCount || 0) + ' 次</div>' +
      '<details class="topic-analysis-fold"><summary>📋 查看分析详情与复制</summary><div class="topic-analysis-body">' +
      '<p><b>前 3 秒钩子：</b>' + esc(topic.hookMechanism || topic.coreHook || '—') + '</p>' +
      '<p><b>情绪爽点：</b>' + esc(emotion) + '</p>' +
      '<p><b>留存驱动：</b>' + esc(topic.retentionDrivers || '—') + '</p>' +
      '<p><b>评论诱因：</b>' + esc(topic.commentBait || '—') + '</p>' +
      '<p><b>节奏概括：</b>' + esc(topic.pacingSummary || '—') + '</p>' + voiceover +
      '<div class="row-gap"><button class="btn small" data-copy-topic-summary="' + id + '">复制分析摘要</button></div></div></details>' +
      '<div class="row-gap topic-card-actions"><button class="btn small" data-copy-topic-formula="' + id + '">📋 复制公式</button><button class="btn small" data-exp-topic="' + id + '">📤 导出</button><button class="btn primary small" data-cr-topic="' + id + '">🚀 套用做同款</button>' +
      '<details class="more-menu"><summary>⋯ 更多</summary><div class="more-menu-panel"><button class="btn small" data-open-topic="' + id + '">查看原片拆解</button><button class="btn small" data-handoff="topic-remix" data-job-id="' + id + '">套用混剪</button><button class="btn small" data-edit-topic-title="' + id + '">修改标题</button><button class="btn small danger ghost" data-del-topic="' + id + '">从爆点库移除</button></div></details></div></article>';
  }).join('');

  wrap.querySelectorAll('[data-open-topic]').forEach((button) => button.addEventListener('click', () => openUnifiedStudio(button.dataset.openTopic)));
  wrap.querySelectorAll('[data-cr-topic]').forEach((button) => button.addEventListener('click', () => {
    $('crSourceJob').value = button.dataset.crTopic;
    $('crSourceJob').dispatchEvent(new Event('change', { bubbles: true }));
    switchView('creative');
  }));
  wrap.querySelectorAll('[data-exp-topic]').forEach((button) => button.addEventListener('click', async () => {
    try {
      const result = await api('/api/topics/' + encodeURIComponent(button.dataset.expTopic) + '/report');
      downloadMd(result.markdown || '', '爆点分析报告_' + button.dataset.expTopic + '.md');
    } catch (err) { toast('导出分析失败：' + err.message, 5000); }
  }));
  wrap.querySelectorAll('[data-copy-topic-summary]').forEach((button) => button.addEventListener('click', async () => {
    const topic = state.topics.find((item) => String(item.jobId) === String(button.dataset.copyTopicSummary));
    if (!topic) return;
    const triggers = (topic.emotionalTriggers || []).filter(Boolean).join('、') || '—';
    const text = ['【' + (topic.title || topic.displayName || topic.jobId) + '】', '钩子：' + (topic.hookMechanism || topic.coreHook || '—'), '爆点：' + (topic.whyItWorks || '—'), '情绪：' + triggers, '留存：' + (topic.retentionDrivers || '—'), '评论：' + (topic.commentBait || '—'), '母公式：' + (topic.reusableFormula || '—')].join('\n');
    await copyText(text, '分析摘要');
  }));
  wrap.querySelectorAll('[data-copy-topic-formula]').forEach((button) => button.addEventListener('click', async () => {
    const topic = state.topics.find((item) => String(item.jobId) === String(button.dataset.copyTopicFormula));
    await copyText(topic?.reusableFormula || '', '母公式');
  }));
  wrap.querySelectorAll('[data-edit-topic-title]').forEach((button) => button.addEventListener('click', async () => {
    const topic = state.topics.find((item) => String(item.jobId) === String(button.dataset.editTopicTitle));
    const title = prompt('编辑爆点标题', topic?.title || topic?.displayName || '');
    if (title == null) return;
    if (!title.trim()) return toast('标题不能为空');
    try {
      await api('/api/topics/' + encodeURIComponent(button.dataset.editTopicTitle), { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ title: title.trim() }) });
      await refreshAll(); toast('爆点标题已保存并锁定');
    } catch (err) { toast('标题保存失败：' + err.message, 6000); }
  }));
  wrap.querySelectorAll('[data-del-topic]').forEach((button) => button.addEventListener('click', async () => {
    if (!confirm('从爆点收集库移除这条记录吗？（不会删除原拆片视频）')) return;
    await api('/api/topics/' + encodeURIComponent(button.dataset.delTopic), { method: 'DELETE' });
    await refreshAll(); toast('已从爆点库移除');
  }));
}

function exportTopicCompare() {
  const rows = filteredArchivedTopics();
  if (!rows.length) return toast('当前列表没有可导出的爆点');
  const cols = [
    ['标题', 'title'], ['评级', 'grade'], ['分类', 'topicCategory'], ['赛道', 'targetTrack'],
    ['3s播放率', 'qcPlay3s'], ['ROI', 'qcRoi'], ['消耗', 'qcCost'], ['前3秒钩子', 'hookMechanism'],
    ['情绪触发', 'emotionalTriggers'], ['留存驱动', 'retentionDrivers'], ['评论诱因', 'commentBait'],
    ['母公式', 'reusableFormula'], ['镜数', 'shotCount'], ['时长秒', 'duration'], ['视觉反推', 'analyzedWithVision'], ['复用次数', 'usageCount'],
  ];
  const format = $('topicExportFormat')?.value || 'csv';
  let body;
  const valueFor = (row, key) => key === 'qcPlay3s' ? topicPercent(row[key]) : (Array.isArray(row[key]) ? row[key].join('；') : (key === 'analyzedWithVision' ? (row[key] ? '已完成' : '未完成') : (row[key] ?? '')));
  if (format === 'md') {
    const cell = (value) => String(value ?? '—').replace(/\|/g, '／').replace(/[\r\n]+/g, ' ');
    body = '| ' + cols.map((col) => col[0]).join(' | ') + ' |\n| ' + cols.map(() => '---').join(' | ') + ' |\n' + rows.map((row) => '| ' + cols.map((col) => cell(valueFor(row, col[1]))).join(' | ') + ' |').join('\n');
    downloadMd(body, '爆点横向对比.md');
  } else {
    const quote = (value) => '"' + String(value ?? '').replace(/"/g, '""') + '"';
    body = '\ufeff' + [cols.map((col) => quote(col[0])).join(','), ...rows.map((row) => cols.map((col) => quote(valueFor(row, col[1]))).join(','))].join('\r\n');
    const link = document.createElement('a');
    link.href = URL.createObjectURL(new Blob([body], { type: 'text/csv;charset=utf-8' }));
    link.download = '爆点横向对比.csv'; link.click(); setTimeout(() => URL.revokeObjectURL(link.href), 1000);
  }
  toast('已导出当前 ' + rows.length + ' 条爆点对比表');
}
$('btnExportTopicCompare')?.addEventListener('click', exportTopicCompare);

function downloadMd(text, filename) {
  const blob = new Blob([text], { type: 'text/markdown;charset=utf-8' });
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = filename;
  a.click();
}

function renderSheetSelect() {
  const el = $('sheetScriptSelect');
  const prev = el.value || state.currentCreative?.id || '';
  el.innerHTML = ['<option value="">— 选择爆款升级方案 —</option>']
    .concat(state.creatives.map((c) => `<option value="${esc(c.id)}">${esc(c.title)}（${(c.shots || []).length}镜）</option>`))
    .join('');
  if (prev && state.creatives.some((c) => c.id === prev)) el.value = prev;
}

async function loadSheets(creativeId) {
  const copyBtn = $('btnCopySheet'), dlBtn = $('btnDownloadSheet');
  if (!creativeId) {
    state.currentSheets = null;
    state.currentFullMd = '';
    if (copyBtn) copyBtn.disabled = true;
    if (dlBtn) dlBtn.disabled = true;
    $('sheetTabooAlert').hidden = true;
    $('sheetPreview').textContent = '先在「6. 单视频爆款升级」生成方案，再在此选择执行单。';
    return;
  }
  try {
    const [shRes, expRes] = await Promise.all([
      api(`/api/creatives/${encodeURIComponent(creativeId)}/sheets`),
      api(`/api/creatives/${encodeURIComponent(creativeId)}/export`),
    ]);
    state.currentSheets = shRes.sheets;
    state.currentFullMd = expRes.markdown || '';
    if (copyBtn) copyBtn.disabled = false;
    if (dlBtn) dlBtn.disabled = false;
    const hits = shRes.sheets.tabooHits || [];
    $('sheetTabooAlert').hidden = !hits.length;
    if (hits.length) $('sheetTabooAlert').textContent = `⚠️ 违禁词命中：` + hits.map((h) => `#${h.shot}「${h.word}」`).join('、');
    renderSheetPreview();
  } catch (err) {
    if (copyBtn) copyBtn.disabled = true;
    if (dlBtn) dlBtn.disabled = true;
    toast('加载导出内容失败：' + err.message);
  }
}

function renderSheetPreview() {
  if (!state.currentSheets) return;
  $('sheetPreview').textContent = state.currentSheetKind === 'full'
    ? state.currentFullMd
    : (state.currentSheets[state.currentSheetKind] || '');
}

// ---------------- 5. 产品 Brief ----------------
function matchProductKeyword(p, kw) {
  const q = (kw || '').trim().toLowerCase();
  if (!q) return true;
  const hay = [
    p.name, p.category, p.price, p.audience,
    ...(p.sellingPoints || []), ...(p.painPoints || []),
  ].filter(Boolean).join(' ').toLowerCase();
  return q.split(/\s+/).every((tok) => hay.includes(tok));
}

function renderProductSelects() {
  const crEl = $('crProduct');
  if (crEl) {
    const prev = crEl.value;
    const kw = $('crProductSearch')?.value || '';
    const filtered = state.products.filter((p) => matchProductKeyword(p, kw));
    const head = kw.trim()
      ? `<option value="">— 匹配 ${filtered.length} 个产品（不绑定） —</option>`
      : '<option value="">— 不绑定产品 —</option>';
    crEl.innerHTML = [head].concat(filtered.map((p) => `<option value="${esc(p.id)}">${esc(p.name)}${p.price ? ` (${esc(p.price)})` : ''}</option>`)).join('');
    if (prev && filtered.some((p) => p.id === prev)) {
      crEl.value = prev;
    } else if (kw.trim() && filtered.length) {
      crEl.value = filtered[0].id;
    }
  }
  const anEl = $('analyticsProduct');
  if (anEl) {
    const prev = anEl.value;
    anEl.innerHTML = '<option value="">保本 ROI：全局设置</option>' + (state.products || []).map((p) =>
      `<option value="${esc(p.id)}">${esc(p.name)} · 保本 ${p.breakevenRoi || p.breakEvenRoi || '—'}</option>`
    ).join('');
    if (prev && (state.products || []).some((p) => p.id === prev)) anEl.value = prev;
  }
  const promoEl = $('promoProduct');
  if (promoEl) {
    const prev = promoEl.value;
    promoEl.innerHTML = '<option value="">选择产品 Brief（可不带图）</option>' + (state.products || []).map((p) =>
      `<option value="${esc(p.id)}">${esc(p.name)} · 保本 ${p.breakevenRoi || '—'}</option>`
    ).join('');
    if (prev && (state.products || []).some((p) => p.id === prev)) promoEl.value = prev;
  }
}

function bindPromoCard(root = document) {
  const btn = root?.querySelector('#btnRenderPromo');
  if (!btn || btn.dataset.promoBound) return;
  btn.dataset.promoBound = '1';
  btn.addEventListener('click', async () => {
    const box = root.querySelector('#promoResult');
    btn.disabled = true;
    const old = btn.textContent;
    btn.textContent = '渲染中…';
    if (box) { box.hidden = true; box.innerHTML = ''; }
    try {
      const res = await api('/api/canvas/render-promo-card', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          productId: root.querySelector('#promoProduct')?.value || '',
          template: root.querySelector('#promoTemplate')?.value || 'lab_contrast',
          priceMechanism: root.querySelector('#promoPrice')?.value?.trim() || '',
          sellingPoints: (root.querySelector('#promoPoints')?.value || '').split(/\n/).map(x => x.trim()).filter(Boolean),
        }),
      });
      if (!res.ok) throw new Error(res.error || '渲染失败');
      if (box) {
        box.hidden = false;
        box.innerHTML = `<b>✅ ${esc(res.templateLabel)} · ${esc(res.duration)}s · ${esc(res.engine)}</b><div style="margin-top:6px">保本 ROI ${esc(res.breakevenRoi)} · 配音 ${esc(res.voice?.engine || '—')}</div>` +
          `<div class="media-frame" style="max-width:240px;margin-top:8px"><video controls preload="none" src="${esc(res.videoUrl)}"></video></div>` +
          `<div class="row-gap" style="margin-top:8px"><a class="btn small primary" download href="${esc(res.videoUrl)}">下载测款 MP4</a></div>`;
      }
      toast('竖屏测款短片生成完成 · ' + res.templateLabel, 5000);
    } catch (err) { toast('测款短片生成失败：' + err.message, 6000); }
    finally { btn.disabled = false; btn.textContent = old; }
  });
}
bindPromoCard(document);

function renderProducts() {
  const wrap = $('productList');
  const kw = $('prodListSearch')?.value || '';
  const list = state.products.filter((p) => matchProductKeyword(p, kw));
  if (!list.length) {
    wrap.innerHTML = `<div class="empty-box">${kw.trim() ? '无匹配产品' : '暂无产品'}</div>`;
    return;
  }
  wrap.innerHTML = list.map((p) => `
    <div class="list-row ${p.id === state.currentProductId ? 'active' : ''}" data-prod="${esc(p.id)}">
      <div class="t">${esc(p.name)}</div>
      <div class="s">${esc([p.roleLabel, p.category, p.price, p.breakevenRoi ? '保本 ROI ' + p.breakevenRoi : ''].filter(Boolean).join(' · '))}</div>
      <button type="button" class="btn small ghost" data-prod-counter="${esc(p.id)}" title="把竞品差评痛点与保本线带入「6. 单视频爆款升级」">🧪 按差评痛点生成反击脚本</button>
    </div>
  `).join('');
  wrap.querySelectorAll('[data-prod-counter]').forEach((btn) => btn.addEventListener('click', (e) => {
    e.stopPropagation();
    openCounterScript(btn.dataset.prodCounter);
  }));
  wrap.querySelectorAll('[data-prod]').forEach((el) => el.addEventListener('click', () => loadProductForm(el.dataset.prod)));
}

function loadProductForm(id) {
  state.currentProductId = id || '';
  const p = state.products.find((x) => x.id === id);
  $('prodFormTitle').textContent = p ? `编辑：${p.name}` : '新建产品 Brief';
  $('btnDeleteProduct').hidden = !p;
  $('pName').value = p?.name || '';
  $('pCategory').value = p?.category || '';
  $('pPrice').value = p?.price || '';
  $('pAudience').value = p?.audience || '';
  $('pProductType').value = p?.productType || '';
  $('pHealthRegistration').value = p?.healthRegistration || '';
  $('pPains').value = (p?.painPoints || []).join('\n');
  $('pSelling').value = (p?.sellingPoints || []).join('\n');
  $('pTaboos').value = (p?.taboos || []).join('\n');
  const banner = $('p8768Banner');
  if (banner) {
    if (p?.source === '8768 选品与定价工作台') {
      banner.hidden = false;
      banner.innerHTML = `<b>📦 8768 货盘同步</b> · 角色 ${esc(p.roleLabel || '—')} · 目标售价 ${esc(p.price || '—')} · 毛利率 ${esc(p.marginRate ?? '—')}% · 真实保本 ROI <b>${esc(p.breakevenRoi ?? '—')}</b>` +
        (p.competitorContrast?.length ? `<div style="margin-top:6px">${p.competitorContrast.slice(0, 3).map(r => `对手差评「${esc(r.painPoint)}」→ 我方「${esc(r.ourSellingPoint)}」`).join('<br>')}</div>` : '') +
        `<div style="margin-top:8px"><button type="button" class="btn small primary" id="btnBriefCounter">🧪 按差评痛点生成反击脚本</button></div>`;
      $('btnBriefCounter')?.addEventListener('click', () => openCounterScript(p.id));
    } else banner.hidden = true;
  }
  renderProducts();
}

// ---------------- 6. API 配置 & 7. 引擎设置 ----------------
function renderApiCenter(s, presets, health, imgPresets, vidPresets, cloudPresets) {
  const bar = $('apiPresetBar');
  bar.innerHTML = (presets || []).map((p) => `
    <button type="button" class="preset-chip ${s.aiProvider === p.id ? 'active' : ''}"
      data-preset-id="${esc(p.id)}" data-preset-url="${esc(p.baseUrl)}"
      data-preset-model="${esc(p.sampleModel)}" data-preset-wire="${esc(p.wireApi || 'auto')}">
      ${esc(p.name)}
    </button>
  `).join('');
  bar.querySelectorAll('.preset-chip').forEach((btn) => btn.addEventListener('click', () => {
    bar.querySelectorAll('.preset-chip').forEach((x) => x.classList.remove('active'));
    btn.classList.add('active');
    if (btn.dataset.presetUrl) $('apiBaseUrl').value = btn.dataset.presetUrl;
    if (btn.dataset.presetModel) $('apiModel').value = btn.dataset.presetModel;
    if (btn.dataset.presetWire) $('apiWireApi').value = btn.dataset.presetWire;
    bar.dataset.selectedProvider = btn.dataset.presetId;
  }));
  bar.dataset.selectedProvider = s.aiProvider || 'codex_relay';

  $('apiWireApi').value = s.aiWireApi || 'responses';
  $('apiBaseUrl').value = s.aiBaseUrl || '';
  $('apiModel').value = s.aiModel || '';
  $('apiKey').value = '';
  $('apiKeyHint').textContent = s.hasAiApiKey ? `（已存：${s.aiApiKeyMasked}）` : '（未配置）';
  if ($('apiFallbackWireApi')) $('apiFallbackWireApi').value = s.aiFallbackWireApi || 'auto';
  if ($('apiFallbackBaseUrl')) $('apiFallbackBaseUrl').value = s.aiFallbackBaseUrl || '';
  if ($('apiFallbackModel')) $('apiFallbackModel').value = s.aiFallbackModel || '';
  if ($('apiFallbackKey')) $('apiFallbackKey').value = '';
  if ($('apiFallbackKeyHint')) $('apiFallbackKeyHint').textContent = s.aiFallbackApiKey ? '（已存）' : '（未配置）';
  $('apiSyncVlm').checked = s.syncToReaVlm !== false;

  const pSel = $('apiPresetSelect');
  if (pSel && presets && !pSel.dataset.bound) {
    pSel.dataset.bound = '1';
    const renderPresetOpts = (ccList = []) => {
      const ccOpts = ccList.map((c) => `<option value="cc:${esc(c.id)}" data-cc-id="${esc(c.id)}">[CC] ${esc(c.name)} (${esc(c.keyMasked)})</option>`).join('');
      const stdOpts = presets.map((p) => `<option value="${esc(p.id)}" data-url="${esc(p.baseUrl)}" data-model="${esc(p.sampleModel)}" data-wire="${esc(p.wireApi || 'auto')}">${esc(p.name)}</option>`).join('');
      pSel.innerHTML = '<option value="">-- 选择 CC 服务商或常用预设 --</option>' + (ccOpts ? `<optgroup label="本机 CC-Switch 已配置">${ccOpts}</optgroup>` : '') + `<optgroup label="常用预设">${stdOpts}</optgroup>`;
    };
    renderPresetOpts([]);
    api('/api/ai/cc-providers?verified=1').then((r) => {
      if (r && r.providers) {
        renderPresetOpts(r.providers);
        const fbSel = $('apiFallbackCcSelect');
        if (fbSel && !fbSel.dataset.bound) {
          fbSel.dataset.bound = '1';
          const ccOpts = r.providers.map((c) => `<option value="cc:${esc(c.id)}" data-cc-id="${esc(c.id)}">[CC] ${esc(c.name)} (${esc(c.keyMasked)})</option>`).join('');
          const stdOpts = (presets || []).map((p) => `<option value="${esc(p.id)}" data-url="${esc(p.baseUrl)}" data-model="${esc(p.sampleModel)}" data-wire="${esc(p.wireApi || 'auto')}">${esc(p.name)}</option>`).join('');
          fbSel.innerHTML = '<option value="">-- 选择 CC 服务商或常用预设 --</option>' +
            (ccOpts ? `<optgroup label="本机 CC-Switch 已配置">${ccOpts}</optgroup>` : '') +
            `<optgroup label="常用预设">${stdOpts}</optgroup>`;
          fbSel.addEventListener('change', async () => {
            const opt = fbSel.selectedOptions[0];
            if (!opt || !opt.value) return;
            if (opt.dataset.ccId) {
              try {
                const res = await api('/api/ai/sync-cc', {
                  method: 'POST', headers: { 'Content-Type': 'application/json' },
                  body: JSON.stringify({ target: 'fallback', providerId: opt.dataset.ccId }),
                });
                await refreshAll();
                toast(`备用渠道已导入 ${res.source || 'CC'} (${res.aiModel || ''})`);
                $('btnFetchFallbackModels')?.click();
              } catch (err) { toast(err.message, 4500); }
              return;
            }
            if (opt.dataset.url) $('apiFallbackBaseUrl').value = opt.dataset.url;
            if (opt.dataset.model) $('apiFallbackModel').value = opt.dataset.model;
            if (opt.dataset.wire) $('apiFallbackWireApi').value = opt.dataset.wire;
          });
        }
      }
    }).catch(() => {});

    pSel.addEventListener('change', async () => {
      const opt = pSel.selectedOptions[0];
      if (!opt || !opt.value) return;
      if (opt.dataset.ccId) {
        try {
          const res = await api('/api/ai/sync-cc', {
            method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ target: 'primary', providerId: opt.dataset.ccId }),
          });
          await refreshAll();
          toast(`已同步 ${res.source || 'CC'} (${res.aiModel || ''})`);
          $('btnFetchModels')?.click();
        } catch (err) { toast(err.message, 4500); }
        return;
      }
      if (opt.dataset.url) $('apiBaseUrl').value = opt.dataset.url;
      if (opt.dataset.model) $('apiModel').value = opt.dataset.model;
      if (opt.dataset.wire) $('apiWireApi').value = opt.dataset.wire;
      bar.dataset.selectedProvider = opt.value;
    });
  }

  // 真实探测当前主渠道额度（抓不到则隐藏）
  api('/api/ai/quota', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' }).then((q) => {
    const badge = $('apiQuotaBadge');
    if (!badge) return;
    if (q && q.ok) {
      const parts = [];
      if (q.remaining !== undefined && q.remaining !== null) parts.push(`余额 $${q.remaining}`);
      if (q.usedPercent !== undefined && q.usedPercent !== null) parts.push(`已用 ${q.usedPercent}%`);
      badge.textContent = parts.join(' · ') || '额度正常';
      badge.className = 'badge ok';
      badge.hidden = false;
    } else {
      badge.hidden = true;
    }
  }).catch(() => { if ($('apiQuotaBadge')) $('apiQuotaBadge').hidden = true; });

  document.querySelectorAll('#apiTabs .api-tab-btn').forEach((btn) => {
    if (btn.dataset.bound) return;
    btn.dataset.bound = '1';
    btn.addEventListener('click', () => {
      document.querySelectorAll('#apiTabs .api-tab-btn').forEach((b) => b.classList.remove('active'));
      document.querySelectorAll('#view-api .api-tab-pane').forEach((p) => p.classList.remove('active'));
      btn.classList.add('active');
      const pane = $(btn.dataset.apiTab);
      if (pane) pane.classList.add('active');
    });
  });

  const imgBar = $('imgPresetBar');
  if (imgBar) {
    imgBar.innerHTML = (imgPresets || []).map((p) => `
      <button type="button" class="preset-chip ${s.imgProvider === p.id ? 'active' : ''}"
        data-ip-id="${esc(p.id)}" data-ip-url="${esc(p.baseUrl)}"
        data-ip-model="${esc(p.sampleModel)}" data-ip-wire="${esc(p.wireApi || 'openai_images')}">
        ${esc(p.name)}
      </button>
    `).join('');
    imgBar.querySelectorAll('.preset-chip').forEach((btn) => btn.addEventListener('click', () => {
      imgBar.querySelectorAll('.preset-chip').forEach((x) => x.classList.remove('active'));
      btn.classList.add('active');
      if (btn.dataset.ipUrl) $('imgBaseUrl').value = btn.dataset.ipUrl;
      if (btn.dataset.ipModel) $('imgModel').value = btn.dataset.ipModel;
      if (btn.dataset.ipWire) $('imgWireApi').value = btn.dataset.ipWire;
      imgBar.dataset.selectedProvider = btn.dataset.ipId;
    }));
    imgBar.dataset.selectedProvider = s.imgProvider || 'nano_banana_gemini';
    $('imgWireApi').value = s.imgWireApi || 'gemini_native';
    $('imgBaseUrl').value = s.imgBaseUrl || '';
    $('imgModel').value = s.imgModel || '';
    $('imgAspect').value = s.imgAspect || '9:16';
    $('imgApiKey').value = '';
    if($('comfyWorkflow'))$('comfyWorkflow').value=s.comfyWorkflow||'';
    $('imgKeyHint').textContent = s.hasImgApiKey ? `（已存：${s.imgApiKeyMasked}）` : '（未配置）';
  }

  const vidBar = $('vidPresetBar');
  if (vidBar) {
    vidBar.innerHTML = (vidPresets || []).map((p) => `
      <button type="button" class="preset-chip ${s.vidProvider === p.id ? 'active' : ''}"
        data-vp-id="${esc(p.id)}" data-vp-url="${esc(p.baseUrl)}" data-vp-model="${esc(p.sampleModel)}">
        ${esc(p.name)}
      </button>
    `).join('');
    vidBar.querySelectorAll('.preset-chip').forEach((btn) => btn.addEventListener('click', () => {
      vidBar.querySelectorAll('.preset-chip').forEach((x) => x.classList.remove('active'));
      btn.classList.add('active');
      if (btn.dataset.vpUrl) $('vidBaseUrl').value = btn.dataset.vpUrl;
      if (btn.dataset.vpModel) $('vidModel').value = btn.dataset.vpModel;
      vidBar.dataset.selectedProvider = btn.dataset.vpId;
    }));
    vidBar.dataset.selectedProvider = s.vidProvider || 'seedance_relay';
    $('vidBaseUrl').value = s.vidBaseUrl || '';
    if($('vidWireApi'))$('vidWireApi').value=s.vidWireApi||'openai_videos';
    $('vidModel').value = s.vidModel || '';
    $('vidDuration').value = String(s.vidDuration || '5');
    $('vidApiKey').value = '';
    $('vidKeyHint').textContent = s.hasVidApiKey ? `（已存：${s.vidApiKeyMasked}）` : '（未配置）';
  }

  const cBar = $('cloudPresetBar');
  if (cBar) {
    cBar.innerHTML = (cloudPresets || []).map((p) => `
      <button type="button" class="preset-chip ${s.cloudProvider === p.id ? 'active' : ''}" data-cp-id="${esc(p.id)}" data-cp-ep="${esc(p.endpoint)}">${esc(p.name)}</button>
    `).join('');
    cBar.querySelectorAll('.preset-chip').forEach((btn) => btn.addEventListener('click', () => {
      cBar.querySelectorAll('.preset-chip').forEach((x) => x.classList.remove('active'));
      btn.classList.add('active');
      $('cloudEndpoint').value = btn.dataset.cpEp || '';
      cBar.dataset.selectedProvider = btn.dataset.cpId;
    }));
    cBar.dataset.selectedProvider = s.cloudProvider || 'local_vault';
    $('cloudEndpoint').value = s.cloudEndpoint || '';
    $('cloudBucket').value = s.cloudBucket || '';
    $('cloudRegion').value=s.cloudRegion||'auto';$('cloudPathStyle').checked=s.cloudPathStyle!==false;$('autoCleanLocal').checked=!!s.autoCleanLocal;
    $('cloudPublicBaseUrl').value = s.cloudPublicBaseUrl || '';
    $('cloudAccessKey').value = '';
    $('cloudSecretKey').value = '';
    $('cloudKeyHint').textContent = s.hasCloudSecretKey ? `（已存：${s.cloudSecretKeyMasked}）` : '（本地模式免填）';
  }

  const aiReady = Boolean(health?.aiConfigured);
  const vlmReady = Boolean(health?.rea?.vlm_configured);
  const imgReady = Boolean(health?.imgConfigured);
  const vidReady = Boolean(health?.vidConfigured);
  $('apiScopeBoard').innerHTML = [
    ['拆解与反推 · AI 看图反推', aiReady, aiReady ? s.aiModel : '未配'],
    ['AI 爆款升级 · 二创生成', aiReady, aiReady ? s.aiModel : '未配'],
    ['8766 拆片引擎 · VLM', vlmReady, vlmReady ? (health?.rea?.vlm_model || s.aiModel) : '未配'],
    ['🎨 生图引擎 · 故事本图 / @资产图', imgReady, imgReady ? (health?.imgModel || s.imgModel) : '待配置'],
    ['🎬 生视频引擎 · 首帧图生视频', vidReady, vidReady ? (health?.vidModel || s.vidModel) : '待配置'],
  ].map(([t, ok, b]) => `<div class="scope-item"><b>${esc(t)}</b><span class="badge ${ok ? 'ok' : 'warn'}">${esc(b)}</span></div>`).join('');
}

function renderSettings(s) {
  $('sReaUrl').value = s.reaBaseUrl || '';
  $('sReaJobsDir').value = s.reaJobsDir || '';
}

const REMIX_SLOTS = [['hook','钩子'],['pain','痛点'],['demo','核心卖点'],['scene','使用场景'],['contrast','对比背书'],['cta','结尾']];
const REMIX_FORMULAS = {standard:['hook','pain','demo','scene','contrast','cta'],fast:['hook','demo','scene','cta'],proof:['hook','pain','demo','contrast','cta']};
state.remixDisabledSlots = state.remixDisabledSlots || [];
const POST_SLOTS = [['hook','① 钩子（前 3 秒拉停）'],['pain','② 痛点（场景戳心）'],['demo','③ 核心卖点（实测 / 演示）'],['scene','④ 使用场景（真实代入）'],['cta','⑤ 结束（强收口 / CTA）']];
state.postSegments = state.postSegments || [];
state.postDiagnosis = null;
function activeRemixOrder() {
  const key = $('remixFormula')?.value || 'standard';
  if (key.startsWith('creative:')) {
    const c = state.creatives.find(x => x.id === key.slice(9));
    const order = [...new Set((c?.shots || []).map(s => s.remixSlot || s.slot).filter(s => REMIX_SLOTS.some(x => x[0] === s)))];
    return (order.length ? order : REMIX_FORMULAS.standard).filter(slot=>!state.remixDisabledSlots.includes(slot));
  }
  if (key.startsWith('topic:')) {
    const t = state.topics.find(x => String(x.jobId || x.id) === key.slice(6));
    const words = (t?.title || '') + ' ' + (t?.topicCategory || t?.topic || '') + ' ' + (t?.reusableFormula || '');
    return (/测评|实验|认证|对比/.test(words) ? REMIX_FORMULAS.proof : /剧情|反转|快/.test(words) ? REMIX_FORMULAS.fast : REMIX_FORMULAS.standard).filter(slot=>!state.remixDisabledSlots.includes(slot));
  }
  return (REMIX_FORMULAS[key] || REMIX_FORMULAS.standard).filter(slot=>!state.remixDisabledSlots.includes(slot));
}
// Patch in place: polling must not detach a live video or reset its seek state.
function updateRemixBatches(root, html) {
  const template = document.createElement('template');
  template.innerHTML = html;
  const key = node => node.nodeType === 1 ? node.getAttribute('data-remix-key') : null;
  const compatible = (a, b) => a && a.nodeType === b.nodeType && a.nodeName === b.nodeName;
  function patch(parent, desired) {
    const previous = [...parent.childNodes];
    const keyed = new Map(previous.filter(key).map(n => [key(n), n]));
    const retained = new Set();
    let cursor = parent.firstChild;
    for (const incoming of [...desired.childNodes]) {
      const id = key(incoming);
      let node = id ? keyed.get(id) : (cursor && !key(cursor) ? cursor : null);
      if (!compatible(node, incoming)) node = incoming.cloneNode(true);
      retained.add(node);
      // Remove obsolete status text before a keyed subtree instead of moving
      // that subtree (moving an ancestor disconnects its live video).
      if (id && node.parentNode === parent) {
        while (cursor && cursor !== node && !key(cursor)) {
          const next = cursor.nextSibling;
          cursor.remove();
          cursor = next;
        }
      }
      if (node !== cursor) parent.insertBefore(node, cursor);
      if (node.nodeType === 1) {
        for (const attr of [...node.attributes]) if (!incoming.hasAttribute(attr.name)) node.removeAttribute(attr.name);
        for (const attr of [...incoming.attributes]) if (node.getAttribute(attr.name) !== attr.value) node.setAttribute(attr.name, attr.value);
        if (node.nodeName !== 'VIDEO') patch(node, incoming);
        if (node.nodeName === 'INPUT' && node.type === 'checkbox') node.checked = incoming.checked;
      } else if (node.nodeValue !== incoming.nodeValue) node.nodeValue = incoming.nodeValue;
      cursor = node.nextSibling;
    }
    for (const node of previous) if (!retained.has(node)) node.remove();
  }
  patch(root, template.content);
}

function renderRemix() {
  if (!$('remixSlots')) return;
  const formula = $('remixFormula');
  if (formula) {
    const prev = formula.value || 'standard';
    formula.innerHTML = '<optgroup label="标准拼剪结构"><option value="standard">标准转化：钩子 → 痛点 → 卖点 → 场景 → 背书 → 结尾</option><option value="fast">强钩子快转化：钩子 → 卖点 → 场景 → 结尾</option><option value="proof">实测背书：钩子 → 痛点 → 卖点 → 对比背书 → 结尾</option></optgroup>' +
      (state.creatives.length ? '<optgroup label="爆款升级方案">' + state.creatives.map(x=>'<option value="creative:'+esc(x.id)+'">🚀 '+esc(x.title || x.id)+'</option>').join('') + '</optgroup>' : '') +
      (state.topics.length ? '<optgroup label="爆点库思路">' + state.topics.map(x=>'<option value="topic:'+esc(x.jobId || x.id)+'">🔥 '+esc(x.title || x.displayName || x.jobId || x.id)+'</option>').join('') + '</optgroup>' : '');
    if ([...formula.options].some(o=>o.value===prev)) formula.value=prev;
  }
  $('remixJob').innerHTML = (state.jobs || []).map(j => '<option value="'+esc(j.id)+'">'+esc(j.displayName || j.filename || j.id)+'</option>').join('');
  const autoAssets=$('remixAutoCloudAssets');
  if(autoAssets){const chosen=new Set([...autoAssets.selectedOptions].map(x=>x.value));autoAssets.innerHTML=(state.cloudAssets||[]).filter(x=>(x.mediaKind||x.kind||'video')==='video').map(x=>'<option value="'+esc(x.id)+'" '+(chosen.has(x.id)?'selected':'')+'>'+esc((x.vault==='qianchuan'?'千川':'本地')+' · '+(x.title||x.id))+'</option>').join('');}
  const filter = $('remixVaultFilter')?.value || 'all';
  let remixSources = (state.cloudAssets || []).filter(a => (a.mediaKind || a.kind || 'video') === 'video');
  remixSources = remixSources.filter(a => filter==='all' || (filter==='canvas' ? (a.assetType==='画布资产' || String(a.sourceKey||'').startsWith('canvas_')) : (a.vault || 'qianchuan')===filter));
  if (filter==='canvas') remixSources.push(...(state.generations || []).filter(a => a.kind==='video' && a.canvasId));
  remixSources.sort((a,b)=>Number(b.qcRoi||0)-Number(a.qcRoi||0));
  $('remixCloudAssets').innerHTML = remixSources.map(a => '<option value="'+esc(a.id)+'">'+(a.vault==='local_uploads'?'📁 本地':a.vault==='qianchuan'?'📊 千川':'🎨 画布')+' · '+esc(a.title || a.tag || a.prompt || a.id)+(a.qcRoi?' · ROI '+Number(a.qcRoi).toFixed(2):'')+'</option>').join('');
  const active = activeRemixOrder();
  $('remixSlots').innerHTML = REMIX_SLOTS.map(([slot,label]) => {
    const clips = state.remixClips.filter(c => c.slot === slot);
    return '<div class="card remix-slot-card '+(active.includes(slot)?'':'inactive')+'" style="padding:10px;margin-top:10px"><div class="row-gap"><label class="chk"><input type="checkbox" data-remix-enable="'+slot+'" '+(active.includes(slot)?'checked':'')+'><b>'+label+'（'+clips.length+'）</b></label><span class="muted" style="margin-left:auto">'+(active.includes(slot)?'参与组合':'已关闭')+'</span></div><div>'+clips.map(c => '<label class="chk" style="display:flex;flex-direction:row;gap:6px;margin-top:5px"><input type="checkbox" data-remix-slot="'+slot+'" value="'+esc(c.id)+'" checked><span style="flex:1">'+esc(c.title)+'</span><select data-remix-move="'+esc(c.id)+'" class="select">'+REMIX_SLOTS.map(([key,name])=>'<option value="'+key+'" '+(key===slot?'selected':'')+'>'+name+'</option>').join('')+'</select></label>').join('') || '<span class="muted">暂无片段</span>'+'</div></div>';
  }).join('');
  const pools = active.map(slot => [...document.querySelectorAll('[data-remix-slot="'+slot+'"]:checked')].length).filter(n => n);
  const upper = pools.reduce((a,b)=>a*b,1);
  $('remixComboCount').textContent = '当前可组合上限：'+(active.length?upper:0)+' 条';
  const statusLabel = s => ({ running: '混剪中', paused: '已暂停', stopped: '已停止', done: '已完成', partial: '部分完成', failed: '失败' }[s] || s);
  const allKeys = new Set();
  (state.remixBatches || []).forEach(b => (b.items || []).forEach(it => allKeys.add(b.id + '|' + it.mp4)));
  state.remixSelected = state.remixSelected instanceof Set ? new Set([...state.remixSelected].filter(k => allKeys.has(k))) : new Set();
  const selAll = $('remixSelectAll');
  if (selAll) {
    selAll.checked = allKeys.size > 0 && state.remixSelected.size === allKeys.size;
    selAll.indeterminate = state.remixSelected.size > 0 && state.remixSelected.size < allKeys.size;
  }
  const learnEl = $('remixLearningBanner');
  if (learnEl) {
    const lp = state.remixLearning || {};
    const pref = Object.entries(lp.bucketScores || {}).filter(([,v]) => Number(v) > 0).sort((a,b) => Number(b[1]) - Number(a[1])).slice(0, 3).map(([k]) => k);
    const lastLesson = (lp.recentLessons || []).slice(-1)[0] || '';
    const comp = Number(lp.durationErrorAvg || 0);
    learnEl.textContent = '剪辑自优化：累计完成 ' + Number(lp.batchesCompleted || 0) + ' 批 / ' + Number(lp.outputsGenerated || 0) + ' 条 · 保留 ' + Number(lp.keptCount || 0) + ' / 删除 ' + Number(lp.deletedCount || 0) + (pref.length ? ' · 偏好分类：' + pref.join('、') : '') + (Math.abs(comp) > 0.05 ? ' · 时长补偿 ' + (comp >= 0 ? '+' : '') + comp.toFixed(2) + 's' : '') + (lastLesson ? ' · 最新：' + lastLesson : '');
  }
  const srcFilter = $('remixSourceFilter');
  if (srcFilter) {
    const prev = srcFilter.value || '';
    const srcs = state.remixSources || [];
    srcFilter.innerHTML = '<option value="">选择素材来源…</option>' + srcs.map(s => '<option value="' + esc(s.id) + '">' + esc(s.title || s.id) + ' · ' + s.count + ' 条' + (s.buckets && s.buckets.length ? ' [' + esc(s.buckets.join('/')) + ']' : '') + '</option>').join('');
    if ([...srcFilter.options].some(o => o.value === prev)) srcFilter.value = prev;
    const hint = $('remixSourceHint');
    if (hint) hint.textContent = srcs.length ? '共 ' + srcs.length + ' 个素材来源' + (state.remixUnmapped ? ' · ' + state.remixUnmapped + ' 条无来源信息（旧批次）' : '') : '尚无带来源信息的成片';
  }
  updateRemixBatches($('remixBatches'), state.remixBatches.map(b => {
    const errText = (b.errors || []).map(x => x.error || '').filter(Boolean).join('；');
    const ctrl = (b.status === 'running' || b.status === 'paused') ? '<span class="row-gap" style="margin-left:8px">' + (b.status === 'paused' ? '<button class="btn small" data-remix-ctrl="resume" data-batch="'+esc(b.id)+'">▶ 继续</button>' : '<button class="btn small" data-remix-ctrl="pause" data-batch="'+esc(b.id)+'">⏸ 暂停</button>') + '<button class="btn small danger ghost" data-remix-ctrl="stop" data-batch="'+esc(b.id)+'">⏹ 停止</button></span>' : '';
    return '<div class="card remix-batch-card" data-remix-key="batch-'+esc(b.id)+'"><div class="card-head"><b>'+esc(b.name)+'</b><span>'+esc(statusLabel(b.status))+(b.planningWarning?' · '+esc(b.planningWarning):'')+' · '+(b.done||0)+'/'+(b.total||0)+' 条</span>'+ctrl+'</div><div class="remix-progress-wrap"><progress value="'+(b.progress!=null?b.progress:((b.done||0)/(b.total||1)*100))+'" max="100" style="width:100%"></progress><span class="remix-progress-pct">'+(b.progress!=null?Math.round(b.progress):Math.round((b.done||0)/(b.total||1)*100))+'%</span></div>'+(b.stage?'<div class="muted" style="font-size:11px;margin-top:4px">'+esc(b.stage)+'</div>':'')+(b.instructionSource==='auto'?'<div style="font-size:11px;margin-top:6px;padding:6px 8px;background:#eef6ff;border-radius:6px;color:#1e40af"><b>🧠 AI 自动生成剪辑思路</b>（爆款模板统计 + 自优化学习档案，非人工填写）<div style="margin-top:3px;color:#334155">'+esc(b.instruction||'')+'</div></div>':'')+(errText?'<div class="muted" style="color:#dc2626;margin-top:8px;font-size:12px">'+esc(errText)+'</div>':'')+'<div class="tpl-grid remix-output-grid" data-remix-key="outputs">'+(b.items||[]).map(it=>{const key=b.id+'|'+it.mp4;const checked=state.remixSelected.has(key);const dur=Number(it.actualDuration||it.duration||0).toFixed(1);return '<article class="card remix-output" data-remix-key="'+esc(key)+'"><div class="row-gap" style="justify-content:space-between;margin-bottom:6px"><label class="chk" style="display:flex;flex-direction:row;align-items:center;gap:6px;font-size:12px;cursor:pointer"><input type="checkbox" data-remix-select="'+esc(key)+'" '+(checked?'checked':'')+'><b>成片 '+String(it.index).padStart(3,'0')+'</b></label>'+(it.deliveryMeta?'<button class="badge '+(it.deliveryMeta.readyToLaunch?'ok':'warn')+'" data-remix-qc="'+esc(key)+'" title="查看投前四维质检详情">🛡️ 质检 '+esc(it.deliveryMeta.qcTotalScore)+'分</button>':'<button class="badge" data-remix-qc="'+esc(key)+'" title="运行投前四维质检">🛡️ 投前质检</button>')+(it.addedToLocal?'<span class="badge ok">已入本地库</span>':'<span class="muted" style="font-size:12px">'+dur+'s '+esc(it.warning||'')+'</span>')+'</div><div class="media-frame"><video controls preload="none" src="/api/remix/file/'+encodeURIComponent(b.id)+'/'+encodeURIComponent(it.mp4)+'"></video></div><div class="remix-shot-track" data-remix-timeline="'+esc(key)+'" data-timeline-file="'+esc(it.timeline||'')+'"><span class="muted" style="font-size:11px">分镜轨道加载中…</span></div><div class="row-gap" style="flex-wrap:wrap;margin-top:8px"><a class="btn small" download href="/api/remix/file/'+encodeURIComponent(b.id)+'/'+encodeURIComponent(it.mp4)+'">下载 MP4</a><a class="btn small" href="/api/remix/file/'+encodeURIComponent(b.id)+'/'+encodeURIComponent(it.srt)+'">SRT 字幕</a><a class="btn small" href="/api/remix/file/'+encodeURIComponent(b.id)+'/'+encodeURIComponent(it.draft)+'">剪映草稿</a>'+(it.addedToLocal?'':'<button class="btn small primary" data-remix-add-local="'+esc(key)+'">添加到本地库</button>')+'<button class="btn small" data-remix-qc="'+esc(key)+'">🛡️ 质检详情</button><button class="btn small" data-remix-export-draft="'+esc(key)+'">🎬 导出剪映草稿包</button><button class="btn small" data-remix-head-swap="'+esc(b.id)+'">🩹 换头续命裂变</button><button class="btn small accent" data-remix-sim-launch="'+esc(key)+'" title="本地沙箱模拟投放，不会改动真实千川素材与计划">🚀 模拟一键上传千川</button><button class="btn small danger ghost" data-remix-delete-one="'+esc(key)+'">删除</button></div></article>';}).join('')+'</div></div>';
  }).join('') || '<div class="empty-box">在下方选好千川账户、时长与视频条数，点击「🥢 一键智能混剪」，进度与成片会显示在这里。</div>');
  const hasRunningRemix = (state.remixBatches || []).some(b => b.status === 'running' || b.status === 'paused');
  if (hasRunningRemix && !state._remixPollTimer) {
    state._remixPollTimer = setTimeout(async () => {
      state._remixPollTimer = null;
      try { await refreshAll(); } catch (_) {}
    }, 3000);
  } else if (!hasRunningRemix && state._remixPollTimer) {
    clearTimeout(state._remixPollTimer);
    state._remixPollTimer = null;
  }
  loadRemixTimelines();
}

async function loadRemixTimelines() {
  const nodes = [...document.querySelectorAll('[data-remix-timeline]')].filter(n => n.dataset.timelineFile);
  await Promise.all(nodes.map(async (node) => {
    const key = node.dataset.remixTimeline || '';
    if (node.dataset.loaded === key) return;
    const [batchId, mp4] = key.split('|');
    try {
      const res = await fetch('/api/remix/file/' + encodeURIComponent(batchId) + '/' + encodeURIComponent(node.dataset.timelineFile));
      if (!res.ok) throw new Error('时间线文件不可用');
      const tl = await res.json();
      const segs = tl.segments || [];
      const total = Number(tl.duration || segs.reduce((a, s) => a + Number(s.duration || 0), 0)) || 1;
      if (!segs.length) { node.innerHTML = '<span class="muted" style="font-size:11px">暂无分镜轨道</span>'; return; }
      node.innerHTML = '<div class="muted" style="font-size:11px;margin-bottom:4px">🎞️ 分镜轨道（点击单镜可局部换素材 / 改台词重配）</div><div class="remix-shot-blocks">' + segs.map((s, i) => {
        const dur = Number(s.duration || 0);
        const pct = Math.max(6, Math.round(dur / total * 100));
        return '<button type="button" class="remix-shot-block" data-remix-shot="' + esc(key) + '" data-shot-index="' + i + '" style="flex:' + pct + ' 0 0" title="' + esc((s.voiceover || s.subtitle || '镜头 ' + (i + 1)).slice(0, 40)) + ' · ' + dur.toFixed(1) + 's"><b>#' + (i + 1) + '</b><span>' + dur.toFixed(1) + 's</span></button>';
      }).join('') + '</div>';
      node.dataset.loaded = key;
      node._timeline = tl;
    } catch (_) {
      node.innerHTML = '<span class="muted" style="font-size:11px">该成片无分镜轨道（旧批次）</span>';
    }
  }));
}

function postAssetRows() {
  const rows = [...(state.remixClips||[]).map(x=>({id:x.id,title:x.title,kind:x.mediaKind||'video',duration:x.duration||0,slot:x.slot,source:'片段池'})),
    ...(state.postSources||[]).filter(x=>['image','video'].includes(x.kind||'video')).map(x=>({id:x.id,title:x.title,kind:x.kind||'video',duration:x.duration||0,source:x.source||'本地素材'})),
    ...(state.generations||[]).filter(x=>['video','image'].includes(x.kind)).map(x=>({id:x.id,title:x.tag||x.kind,kind:x.kind,duration:x.duration||0,source:'创作画布'})),
    ...(state.cloudAssets||[]).filter(x=>['video','image'].includes(x.mediaKind||x.kind)).map(x=>({id:x.id,title:x.title||x.id,kind:x.mediaKind||x.kind,duration:x.duration||0,source:x.vault==='local_uploads'?'本地上传库':'千川素材库'}))];
  return [...new Map(rows.map(x=>[x.id,x])).values()];
}

function renderSharedPool(){
  const grid=$('poolGrid');if(!grid)return;
  const rows=postAssetRows();
  const af=$('poolAccountFilter'),sf=$('poolSourceFilter'),sl=$('poolSlotFilter');
  const uniq=k=>[...new Set(rows.map(x=>String(x[k]||'')).filter(Boolean))];
  const fill=(el,label,vals)=>{const p=el.value;el.innerHTML='<option value="">'+label+'</option>'+vals.slice(0,80).map(v=>'<option value="'+esc(v)+'">'+esc(v)+'</option>').join('');if(vals.includes(p))el.value=p;};
  if(af)fill(af,'全部账号',uniq('source'));
  if(sf)fill(sf,'全部来源文件',uniq('title'));
  const list=rows.filter(x=>(!af||!af.value||x.source===af.value)&&(!sf||!sf.value||x.title===sf.value)&&(!sl||!sl.value||x.slot===sl.value));
  grid.innerHTML=list.slice(0,120).map(x=>'<article class="card pool-shot '+(String(state.selectedPoolClipId)===String(x.id)?'active':'')+'" data-pool-id="'+esc(x.id)+'" style="padding:6px;cursor:pointer;'+(String(state.selectedPoolClipId)===String(x.id)?'border:2px solid var(--primary,#3370ff)':'')+'"><div class="media-frame" style="height:52px;background:rgba(0,0,0,.04)"></div><div style="font-size:11px;margin-top:4px">'+esc(x.title)+'</div><div class="muted" style="font-size:10px">'+esc(x.slot||'demo')+' · '+Number(x.duration||0).toFixed(1)+'s · '+esc(x.source||'')+'</div></article>').join('')||'<span class="muted">暂无分镜，先导入素材或混剪切片</span>';
  grid.querySelectorAll('[data-pool-id]').forEach(el=>el.addEventListener('click',()=>{
    state.selectedPoolClipId=el.dataset.poolId;
    grid.querySelectorAll('.pool-shot').forEach(x=>{x.classList.remove('active');x.style.border='';});
    el.classList.add('active');el.style.border='2px solid var(--primary,#3370ff)';
    const x=rows.find(r=>String(r.id)===String(state.selectedPoolClipId));
    const hint=$('poolSelectedHint');if(hint)hint.textContent='已选：'+(x?x.title:'')+'（'+(x?x.slot||'demo':'')+'）· 可在时间轴前/后插入或替换当前镜头';
  }));
}
function renderPostTimeline() {
  const wrap=$('postTimeline'); if(!wrap)return;
  const assets=postAssetRows();
  const audioAssets=[...(state.cloudAssets||[]),...(state.generations||[]),...(state.postSources||[])].filter(x=>(x.mediaKind||x.kind)==='audio');
  const fmt=s=>{const v=Math.max(0,Number(s)||0);return String(Math.floor(v/60)).padStart(2,'0')+':'+String(Math.floor(v%60)).padStart(2,'0')+'.'+String(Math.floor((v%1)*10));};
  let acc=0;
  wrap.innerHTML=state.postSegments.map((seg,i)=>{
    const start=acc; acc+=Number(seg.duration||3);
    const meta=POST_SLOTS.find(x=>x[0]===seg.slot)||[seg.slot,seg.slot];
    const opts='<option value="">选择镜头素材</option>'+assets.map(a=>'<option value="'+esc(a.id)+'" '+(a.id===seg.clipId?'selected':'')+'>'+esc(a.source+' · '+a.title+' · '+a.kind)+'</option>').join('');
    return '<article class="card post-segment-card" draggable="true" data-post-index="'+i+'"><div class="card-head"><div><b>'+esc(meta[1])+'</b><span class="muted post-drag-hint"> · '+fmt(start)+'–'+fmt(acc)+' · 拖动排序</span>'+(seg.reason?'<div class="muted" style="font-size:11px">'+esc(seg.reason)+'</div>':'')+'</div><div class="row-gap"><button class="btn small" data-post-insert="before" data-post-index="'+i+'">＋ 前插入池内镜头</button><button class="btn small" data-post-insert="after" data-post-index="'+i+'">＋ 后插入池内镜头</button><button class="btn small" data-post-replace="'+i+'">🔄 替换当前镜头</button><button class="btn small ghost danger" data-post-remove="'+i+'">删除</button></div></div><div class="post-segment-grid"><label class="full"><span>画面镜头</span><select class="select" data-post-index="'+i+'" data-post-field="clipId">'+opts+'</select></label><label><span>转场</span><select class="select" data-post-index="'+i+'" data-post-field="transition">'+['hard','fade','slideleft','wipeleft','fadeblack'].map(t=>'<option value="'+t+'" '+(seg.transition===t?'selected':'')+'>'+t+'</option>').join('')+'</select></label><label><span>入点（秒）</span><input class="input" type="number" min="0" step="0.1" value="'+Number(seg.inSec||0)+'" data-post-index="'+i+'" data-post-field="inSec"></label><label><span>出点（秒；0=自动）</span><input class="input" type="number" min="0" step="0.1" value="'+Number(seg.outSec||0)+'" data-post-index="'+i+'" data-post-field="outSec"></label><label><span>成片时长（秒）</span><input class="input" type="number" min="0.5" max="30" step="0.1" value="'+Number(seg.duration||3)+'" data-post-index="'+i+'" data-post-field="duration"></label><label><span>节奏 / 运镜</span><select class="select" data-post-index="'+i+'" data-post-field="motion">'+['急推强调','快切卡点','慢动作特写','平稳推拉','静音停顿'].map(m=>'<option '+(seg.motion===m?'selected':'')+'>'+m+'</option>').join('')+'</select></label><label class="full"><span>本段口播</span><textarea class="textarea" rows="2" data-post-index="'+i+'" data-post-field="voiceover" placeholder="本段配音文案">'+esc(seg.voiceover||'')+'</textarea></label><label><span>转场 / 强调音效素材</span><select class="select" data-post-index="'+i+'" data-post-field="soundEffect"><option value="">无</option>'+audioAssets.map(a=>'<option value="'+esc(a.id)+'" '+(seg.soundEffect===a.id?'selected':'')+'>'+esc(a.title||a.tag||a.id)+'</option>').join('')+'</select>'+(seg.soundEffectHint?'<div class="muted" style="font-size:10px;margin-top:2px">AI 音效建议：'+esc(seg.soundEffectHint)+'</div>':'')+'</label><label><span>字幕 / 花字文案</span><input class="input" value="'+esc(seg.subtitle||'')+'" data-post-index="'+i+'" data-post-field="subtitle"></label></div></article>';
  }).join('');
  wrap.querySelectorAll('[data-post-insert]').forEach(button=>button.addEventListener('click',()=>{
    const index=Number(button.dataset.postIndex);
    const clipId=state.selectedPoolClipId||'';
    if(!clipId)return toast('请先在左侧共享分镜收纳池点选一个分镜');
    const asset=assets.find(item=>String(item.id)===String(clipId)),slot=asset?.slot||'demo';
    const segment={slot,clipId,inSec:0,outSec:0,duration:Math.max(.5,Math.min(30,Number(asset?.duration)||3)),motion:'快切卡点',voiceover:'',soundEffect:'',soundEffectHint:'',subtitle:'',transition:'fade'};
    state.postSegments.splice(index+(button.dataset.postInsert==='after'?1:0),0,segment);renderPostTimeline();
    toast('已插入池内镜头：'+(asset?.title||clipId));
  }));
  wrap.querySelectorAll('[data-post-replace]').forEach(b=>b.addEventListener('click',()=>{
    const i=Number(b.dataset.postReplace),clipId=state.selectedPoolClipId;
    if(!clipId)return toast('请先在左侧共享分镜收纳池点选一个分镜');
    const asset=assets.find(x=>String(x.id)===String(clipId));
    if(!state.postSegments[i])return;
    state.postSegments[i].clipId=clipId;
    if(asset&&asset.slot)state.postSegments[i].slot=asset.slot;
    state.postSegments[i].reason='手动替换为池内镜头：'+(asset?.title||clipId);
    renderPostTimeline();toast('已替换当前镜头');
  }));
  wrap.querySelectorAll('[data-post-remove]').forEach(b=>b.addEventListener('click',()=>{state.postSegments.splice(Number(b.dataset.postRemove),1);renderPostTimeline();}));
  wrap.querySelectorAll('.post-segment-card').forEach(card=>{
    card.addEventListener('dragstart',e=>{e.dataTransfer.setData('text/plain',card.dataset.postIndex);e.dataTransfer.effectAllowed='move';});
    card.addEventListener('dragover',e=>{e.preventDefault();card.classList.add('drag-over');});
    card.addEventListener('dragleave',()=>card.classList.remove('drag-over'));
    card.addEventListener('drop',e=>{e.preventDefault();card.classList.remove('drag-over');const from=Number(e.dataTransfer.getData('text/plain')),to=Number(card.dataset.postIndex);if(from===to||!Number.isInteger(from))return;const [item]=state.postSegments.splice(from,1);state.postSegments.splice(to,0,item);renderPostTimeline();});
  });
}

function renderPostStudio() {
  renderSharedPool();
  renderPostTimeline();
  const editTemplateSelect=$('postEditTemplate');
  if(editTemplateSelect){const prev=editTemplateSelect.value;editTemplateSelect.innerHTML='<option value="">选择已审批模板…</option>'+(state.editTemplates||[]).map(t=>'<option value="'+esc(t.id)+'">'+esc(t.name||'获批精剪模板')+' · '+esc(t.aspect||'9:16')+' · '+Number(t.duration||0)+'s</option>').join('');if([...editTemplateSelect.options].some(o=>o.value===prev))editTemplateSelect.value=prev;}
  const sourceSelect=$('postSourceAssets');
  if(sourceSelect){const prev=new Set([...sourceSelect.selectedOptions].map(x=>x.value));const rows=postAssetRows();sourceSelect.innerHTML=rows.map(a=>'<option value="'+esc(a.id)+'" '+(prev.has(a.id)?'selected':'')+'>'+esc(a.source+' · '+a.title+' · '+a.kind)+'</option>').join('');}
  const bgm=$('postBgm');
  if(bgm){const prev=bgm.value;const audio=[...(state.cloudAssets||[]),...(state.generations||[]),...(state.postSources||[])].filter(x=>(x.mediaKind||x.kind)==='audio');bgm.innerHTML='<option value="">不使用背景音乐</option>'+audio.map(x=>'<option value="'+esc(x.id)+'">'+esc(x.title||x.tag||x.id)+'</option>').join('');if([...bgm.options].some(o=>o.value===prev))bgm.value=prev;}
  const edits = state.generations.filter(x => String(x.url || '').includes('/api/auto-edit/') || String(x.url||'').includes('/api/remix/file/') || String(x.url||'').includes('/api/post/file/'));
  const cards = edits.map(x => {
    const st = x.approvalStatus || 'pending';
    const stBadge = st === 'approved' ? '<span class="badge ok">✅ 已通过</span>' : (st === 'rejected' ? '<span class="badge warn">🔄 已驳回重剪</span>' : '<span class="badge">⏳ 待审批</span>');
    const compBadge = x.complianceStatus === 'block' ? '<span class="badge warn">⚠️ 高风险词</span>' : (x.complianceSummary ? '<span class="badge ok">🛡️ ' + esc(x.complianceSummary) + '</span>' : '');
    const templateBadge = x.templateId ? '<span class="badge blue">📌 已沉淀模板</span>' : '';
    const linkedAsset=(state.cloudAssets||[]).find(a=>a.id===x.linkedQianchuanAssetId);
    const qcMetrics=linkedAsset?'<div class="truth-banner blue">投放回流：消耗 ¥'+metric(linkedAsset.qcCost)+' · ROI '+metric(linkedAsset.qcRoi)+' · 3s '+(linkedAsset.qcPlay3s==null?'—':metric(Number(linkedAsset.qcPlay3s)<=1?Number(linkedAsset.qcPlay3s)*100:linkedAsset.qcPlay3s,1)+'%')+' · '+esc(linkedAsset.title||linkedAsset.id)+'</div>':'';
    const qianchuanOptions=(state.cloudAssets||[]).filter(a=>a.vault==='qianchuan'&&(a.mediaKind||a.kind)==='video').map(a=>'<option value="'+esc(a.id)+'" '+(a.id===x.linkedQianchuanAssetId?'selected':'')+'>'+esc(a.title||a.id)+' · ROI '+metric(a.qcRoi)+'</option>').join('');
    const linkControls=x.approvalStatus==='approved'&&qianchuanOptions?'<div class="row-gap" style="margin-top:8px"><select class="select" data-qc-link-select="'+esc(x.id)+'"><option value="">选择对应千川素材…</option>'+qianchuanOptions+'</select><button class="btn small" data-qc-link="'+esc(x.id)+'">关联/更新投放数据</button></div>':'';
    const saveRemixControl=String(x.url||'').startsWith('/api/post/file/')?(x.savedRemixClipId?'<span class="badge ok">已保存到混剪素材库</span>':'<button class="btn small primary" data-save-post-remix="'+esc(x.id)+'">保存到混剪素材库</button>'):'';
    return '<article class="card"><div class="row-gap" style="justify-content:space-between;margin-bottom:6px"><div class="row-gap" style="gap:4px">' + stBadge + compBadge + templateBadge + '</div><button class="btn small" data-handoff="audit" data-asset-id="'+esc(x.id)+'">🛡️ 合规+查重</button></div><div class="media-frame"><video controls preload="none" src="'+esc(x.url)+'"></video></div><b>'+esc(x.tag || '后期成片')+'</b>'+qcMetrics+linkControls+'<div class="row-gap" style="flex-wrap:wrap;margin-top:8px"><button class="btn small primary" data-post-approve="'+esc(x.id)+'">✅ 审批通过</button><button class="btn small danger ghost" data-post-reject="'+esc(x.id)+'">🔄 驳回重剪</button><a class="btn small" download href="'+esc(x.url)+'">下载成片</a>'+(x.draftUrl?'<a class="btn small" download href="'+esc(x.draftUrl)+'">剪映分轨草稿</a>':'')+(x.srtUrl?'<a class="btn small" href="'+esc(x.srtUrl)+'">SRT</a>':'')+saveRemixControl+'</div></article>';
  });
  $('postGallery').innerHTML = cards.map(card=>'<details class="card finished-fold"><summary>✂️ 精剪成片 · 展开预览与审批</summary><div class="finished-fold-body">'+card+'</div></details>').join('') || '<div class="empty-box">配置剪辑轨后，渲染成片、SRT 与分轨剪映草稿会显示在这里。</div>';
  $('postGallery').querySelectorAll('[data-save-post-remix]').forEach((b)=>b.addEventListener('click',async()=>{b.disabled=true;try{const r=await api('/api/post/save-to-remix',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({genId:b.dataset.savePostRemix})});await refreshAll();toast('已保存到混剪素材库：'+(r.item?.title||r.item?.id||''));}catch(err){toast(err.message,5000);b.disabled=false;}}));
  $('postGallery').querySelectorAll('[data-post-approve]').forEach((b) => b.addEventListener('click', async () => {
    try {
      await api('/api/post/approve', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ genId: b.dataset.postApprove, approved: true }) });
      await refreshAll(); toast('✅ 已审批通过');
    } catch (err) { toast(err.message); }
  }));
  $('postGallery').querySelectorAll('[data-qc-link]').forEach((b)=>b.addEventListener('click',async()=>{const select=Array.from($('postGallery').querySelectorAll('[data-qc-link-select]')).find(x=>x.dataset.qcLinkSelect===b.dataset.qcLink);if(!select?.value)return toast('请先选择对应的千川素材');try{await api('/api/post/link-qianchuan',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({genId:b.dataset.qcLink,assetId:select.value})});await refreshAll();toast('已关联，后续同步千川数据会更新该成片 ROI');}catch(err){toast(err.message,5000);}}));
  $('postGallery').querySelectorAll('[data-post-reject]').forEach((b) => b.addEventListener('click', async () => {
    const note = prompt('请输入驳回/重剪意见（可选）：', '');
    if (note === null) return;
    try {
      toast('正在按意见自动重剪…');
      await api('/api/post/approve', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ genId: b.dataset.postReject, approved: false, note }) });
      await refreshAll(); toast('🔄 已完成自动重剪');
    } catch (err) { toast(err.message, 5000); }
  }));
  if(state.postDiagnosis){$('postDiagnosis').innerHTML=(state.postDiagnosis.aiSummary?'<div class="truth-banner blue"><b>AI 剪辑诊断</b><div>'+esc(state.postDiagnosis.aiSummary)+'</div></div>':'')+state.postDiagnosis.checks.map(c=>'<div class="truth-banner '+(c.pass?'ok':'warn')+'"><b>'+esc(c.title)+'</b> · '+esc(c.detail)+(c.suggestion?'<div>'+esc(c.suggestion)+'</div>':'')+(c.field?'<button class="btn small" data-post-adopt="'+esc(c.slot)+'|'+esc(c.field)+'|'+esc(c.value||'')+'">采纳建议</button>':'')+'</div>').join('')+(state.postDiagnosis.aiSuggestions||[]).map(a=>'<div class="truth-banner blue"><b>AI 建议 · '+esc(a.slot)+'</b><div>'+esc(a.suggestion||'')+'</div>'+(a.field?'<button class="btn small" data-post-adopt="'+esc(a.slot)+'|'+esc(a.field)+'|'+esc(a.value||'')+'">采纳建议</button>':'')+'</div>').join('');}
  if(state.postAiAnalysis?.editorialReview){const r=state.postAiAnalysis.editorialReview;const issues=(r.issues||[]).map(x=>'<div class="truth-banner warn"><b>'+esc(x.type||'issue')+' · '+esc(x.clipId||'')+'</b><div>'+esc(x.detail||'')+'</div><small>修复：'+esc(x.repair||'')+'</small></div>').join('');const claims=(r.claimEvidence||[]).map(x=>'<div class="truth-banner '+(x.status==='supported'||x.status==='none'?'ok':'warn')+'"><b>声明证据 · '+esc(x.status||'uncertain')+' · '+esc(x.clipId||'')+'</b><div>'+esc(x.claim||'无显式声明')+'</div><small>'+esc(x.evidence||'未提供证据')+'</small></div>').join('');$('postAiPlan').innerHTML+= '<div class="truth-banner '+(r.continuityPass?'ok':'warn')+'"><b>独立叙事质检 · '+esc(r.status||'unknown')+'</b><div>'+esc(r.summary||'')+'</div><small>结尾：'+esc(r.endingStatus||'uncertain')+'；声明证据与叙事连贯性分开审查</small></div>'+issues+claims;}
  if(state.postAiAnalysis){const a=state.postAiAnalysis;$('postAiPlan').innerHTML='<div class="truth-banner blue"><b>剪辑总思路</b><div>'+esc(a.summary||'')+'</div><div>'+esc((a.structure||[]).join(' → '))+'</div><small>'+esc(a.musicArc||'')+'</small></div><div class="post-decisions">'+(a.shots||[]).map(s=>'<article class="truth-banner '+(s.keep?'ok':'warn')+'"><b>'+(s.keep?'保留':'建议删除')+' · '+esc(s.title||s.clipId)+'</b><div>'+esc(s.reason||'')+'</div><small>'+Number(s.inSec||0).toFixed(1)+'–'+Number(s.outSec||0).toFixed(1)+'s · '+esc(s.slot||'')+' · 句子 '+esc(s.sentenceStatus||'unknown')+' · 结尾 '+esc(s.endingStatus||'uncertain')+' · 声明证据 '+esc(s.claimEvidenceStatus||'needs_brief')+(s.hookMechanism&&s.hookMechanism!=='none'?' · Hook机制 '+esc(s.hookMechanism):'')+(s.linkFromPrevious?' · 接上镜：'+esc(s.linkFromPrevious):'')+(s.transition?' · 转场 '+esc(s.transition):'')+(s.soundEffectHint?' · 音效建议 '+esc(s.soundEffectHint):'')+'</small></article>').join('')+'</div>';}
}
// ---------------- Wire Events ----------------
document.querySelectorAll('.nav-item').forEach((btn) => btn.addEventListener('click', () => {
  const v = btn.dataset.view;
  if (v === 'reverse') return openUnifiedStudio(state.currentReversePack?.jobId || '');
  switchView(v);
  if (v === 'hub') {
    const cid = $('sheetScriptSelect').value || state.currentCreative?.id || state.creatives[0]?.id || '';
    if (cid) { $('sheetScriptSelect').value = cid; loadSheets(cid); }
  }
}));

$('btnRefresh').addEventListener('click', refreshAll);
document.addEventListener('change', async (e) => {
  if (e.target.matches('[data-remix-slot]')) renderRemix();
  if (e.target.matches('[data-remix-enable]')) { const slot=e.target.dataset.remixEnable; state.remixDisabledSlots=e.target.checked?state.remixDisabledSlots.filter(x=>x!==slot):[...new Set([...state.remixDisabledSlots,slot])]; renderRemix(); }
  if (e.target.id==='remixFormula' || e.target.id==='remixVaultFilter') renderRemix();
  if (e.target.matches('[data-remix-move]')) { const id=e.target.dataset.remixMove; try { await api('/api/remix/clips/'+encodeURIComponent(id),{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify({slot:e.target.value})}); await refreshAll(); } catch(err) { toast(err.message,5000); } }
  if (e.target.matches('[data-post-field]')) { const i=Number(e.target.dataset.postIndex), field=e.target.dataset.postField; if(state.postSegments[i])state.postSegments[i][field]=['inSec','outSec','duration'].includes(field)?Number(e.target.value||0):e.target.value; }
});
document.addEventListener('input',e=>{if(e.target.matches('[data-post-field]')){const i=Number(e.target.dataset.postIndex),field=e.target.dataset.postField;if(state.postSegments[i])state.postSegments[i][field]=['inSec','outSec','duration'].includes(field)?Number(e.target.value||0):e.target.value;}});
$('btnRemixImportJob')?.addEventListener('click',async()=>{try{const hint=$('remixJobSlot').value;const r=await api('/api/remix/clips/import-job',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({jobId:$('remixJob').value,slot:hint==='auto'?'':hint})});toast('已切片入池 '+r.items.length+' 段');await refreshAll();}catch(e){toast(e.message,5000);}});
$('btnRemixImportCloud')?.addEventListener('click',async()=>{try{const assetIds=[...$('remixCloudAssets').selectedOptions].map(o=>o.value);const r=await api('/api/remix/clips/import-cloud',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({assetIds,slot:$('remixImportSlot').value})});toast('已完成场景切片并入池 '+r.items.length+' 段');await refreshAll();}catch(e){toast(e.message,5000);}});
$('btnRemixGenerate')?.addEventListener('click',async()=>{try{const slotClipIds={};REMIX_SLOTS.forEach(([slot])=>slotClipIds[slot]=[...document.querySelectorAll('[data-remix-slot="'+slot+'"]:checked')].map(x=>x.value));const slotsOrder=activeRemixOrder().filter(slot=>slotClipIds[slot]?.length);if(!slotsOrder.length)throw new Error('所选公式没有启用镜头槽位');const count=Number($('remixCount').value),cap=slotsOrder.reduce((n,slot)=>n*slotClipIds[slot].length,1);if(count>cap)throw new Error('当前可组合上限为 '+cap+' 条');const r=await api('/api/remix/generate',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({name:'筷子混剪',slotsOrder,slotClipIds,count,aspect:'9:16',dedupLevel:$('remixDedup').value,useSourceAudio:$('remixVoiceLocked')?.checked===true?false:$('remixSourceAudio')?.checked!==false,muteOutput:$('remixMuteOutput')?.checked===true,useTts:$('remixVoiceLocked')?.checked===true?true:$('remixTts').checked,voiceLocked:$('remixVoiceLocked')?.checked===true,voice:$('remixVoiceName')?.value||'',duckingDb:-11,targetLufs:-16,voiceoverPool:$('remixVoice').value.split(/\n/).map(x=>x.trim()).filter(Boolean)})});toast('混剪批次已启动：'+r.batchId);await refreshAll();}catch(e){toast(e.message,5000);}});
$('remixSourceAudio')?.addEventListener('change',e=>{const tts=$('remixTts');if(tts){if(e.target.checked){tts.checked=false;tts.disabled=true;}else{tts.disabled=false;}}});
$('remixTts')?.addEventListener('change',e=>{const src=$('remixSourceAudio');if(e.target.checked&&src){src.checked=false;}});
$('remixMuteOutput')?.addEventListener('change',e=>{const src=$('remixSourceAudio'),tts=$('remixTts');if(e.target.checked){if(src){src.checked=false;src.disabled=true;}if(tts){tts.checked=false;tts.disabled=true;}}else{if(src)src.disabled=false;if(tts&&!src?.checked)tts.disabled=false;}});
$('btnRemixRefresh')?.addEventListener('click',refreshAll);
$('btnRemixDeleteBySource')?.addEventListener('click',async()=>{const sel=$('remixSourceFilter');const sid=sel?.value||'';if(!sid)return toast('请先选择要删除的素材来源');const src=(state.remixSources||[]).find(x=>x.id===sid);if(!confirm('确定删除所有使用「'+(src?.title||sid)+'」素材的混剪成片吗？共 '+((src?.count)||0)+' 条，删除反馈会用于优化后续剪辑逻辑。'))return;try{const r=await api('/api/remix/outputs/delete-by-source',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({sourceIds:[sid]})});state.remixSelected.clear();state.remixLearning=r.learning||state.remixLearning;toast('已删除 '+((r.deleted||[]).length)+' 条该素材相关成片');await refreshAll();}catch(err){toast(err.message,6000);}});
function _selectedRemixItems(){return [...(state.remixSelected||[])].map(k=>{const [batchId,mp4]=k.split('|');return {batchId,mp4};}).filter(x=>x.batchId&&x.mp4);}
$('remixSelectAll')?.addEventListener('change',e=>{state.remixSelected=new Set();if(e.target.checked)(state.remixBatches||[]).forEach(b=>(b.items||[]).forEach(it=>state.remixSelected.add(b.id+'|'+it.mp4)));renderRemix();});
document.addEventListener('change',e=>{if(e.target.matches('[data-remix-select]')){state.remixSelected=state.remixSelected instanceof Set?state.remixSelected:new Set();const key=e.target.dataset.remixSelect;if(e.target.checked)state.remixSelected.add(key);else state.remixSelected.delete(key);const allCount=(state.remixBatches||[]).reduce((n,b)=>n+(b.items||[]).length,0);const selAll=$('remixSelectAll');if(selAll){selAll.checked=allCount>0&&state.remixSelected.size===allCount;selAll.indeterminate=state.remixSelected.size>0&&state.remixSelected.size<allCount;}}});
$('btnRemixAddLocal')?.addEventListener('click',async()=>{const items=_selectedRemixItems();if(!items.length)return toast('请先勾选要添加到本地素材库的视频');try{const r=await api('/api/remix/outputs/add-local',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({items})});state.remixLearning=r.learning||state.remixLearning;toast('已添加到本地素材库 '+((r.added||[]).length)+' 条'+((r.already||[]).length?'（'+r.already.length+' 条已在库中）':'')+'，并已优化剪辑权重');await refreshAll();}catch(err){toast(err.message,6000);}});
$('btnRemixDeleteSelected')?.addEventListener('click',async()=>{const items=_selectedRemixItems();if(!items.length)return toast('请先勾选要删除的视频');if(!confirm('确定删除选中的 '+items.length+' 条混剪成片吗？删除反馈会用于优化后续剪辑逻辑。'))return;try{const r=await api('/api/remix/outputs/delete',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({items})});state.remixSelected.clear();state.remixLearning=r.learning||state.remixLearning;toast('已删除 '+((r.deleted||[]).length)+' 条成片，并已优化剪辑权重');await refreshAll();}catch(err){toast(err.message,6000);}});
document.addEventListener('click',async e=>{
  const addBtn=e.target.closest('[data-remix-add-local]');if(addBtn){const [batchId,mp4]=addBtn.dataset.remixAddLocal.split('|');try{const r=await api('/api/remix/outputs/add-local',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({items:[{batchId,mp4}]})});state.remixLearning=r.learning||state.remixLearning;toast('已添加到本地素材库，并已上调对应素材权重');await refreshAll();}catch(err){toast(err.message,6000);}return;}
  const ctrlBtn=e.target.closest('[data-remix-ctrl]');if(ctrlBtn){const action=ctrlBtn.dataset.remixCtrl,batchId=ctrlBtn.dataset.batch;if(!confirm((action==='stop'?'确定停止':'确定'+ (action==='pause'?'暂停':'继续') )+'该批次混剪吗？'+(action==='stop'?'停止后未完成的成片将不再生成。':'')))return;try{const r=await api('/api/remix/batch/control',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({batchId,action})});toast('已'+({pause:'暂停',resume:'继续',stop:'停止'}[action]||'更新')+'批次混剪');await refreshAll();}catch(err){toast(err.message,6000);}return;}
  const delBtn=e.target.closest('[data-remix-delete-one]');if(delBtn){const [batchId,mp4]=delBtn.dataset.remixDeleteOne.split('|');if(!confirm('确定删除这条混剪成片吗？'))return;try{const r=await api('/api/remix/outputs/delete',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({items:[{batchId,mp4}]})});state.remixSelected.delete(batchId+'|'+mp4);state.remixLearning=r.learning||state.remixLearning;toast('已删除成片，并已下调对应素材权重');await refreshAll();}catch(err){toast(err.message,6000);}return;}
});
$('remixAutoDuration')?.addEventListener('change',()=>{const custom=$('remixAutoDurationCustom');if(custom)custom.hidden=$('remixAutoDuration').value!=='custom';});
$('btnRemixAuto')?.addEventListener('click',async()=>{const b=$('btnRemixAuto');const qianchuanAccountId=$('remixSourceAccount')?.value||'';if(!qianchuanAccountId)return toast('请先选择千川素材账户');const countRaw=Number($('remixOneClickCount')?.value);if(!Number.isInteger(countRaw)||countRaw<1||countRaw>20)return toast('视频条数请填写 1 到 20 之间的整数');const htcRaw=Number($('remixHookTypeCount')?.value||3);const htc=Math.min(htcRaw,countRaw);if(htcRaw>countRaw)toast('开头类型数超过视频条数，已收敛为 '+htc+' 种（每条至多一种开头）');if($('remixHookTypeCount'))$('remixHookTypeCount').value=htc;const durationSelect=$('remixAutoDuration');const targetDuration=durationSelect?.value==='custom'?Number($('remixAutoDurationCustom')?.value):Number(durationSelect?.value||25);if(!Number.isFinite(targetDuration)||targetDuration<5||targetDuration>180)return toast('成片目标时长请填写 5–180 秒');b.disabled=true;b.textContent='正在分析账户素材并智能混剪…';try{const r=await api('/api/remix/generate-directory',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({qianchuanAccountId,targetDuration,count:countRaw,hookTypeCount:htc,maxOverlap:Number($('remixMaxOverlap')?.value||0.8),instruction:$('remixOneClickInstruction')?.value.trim()||'',useHighlight:$('remixUseHighlight')?.checked!==false,useSourceAudio:$('remixVoiceLocked')?.checked===true?false:$('remixSourceAudio')?.checked!==false,muteOutput:$('remixMuteOutput')?.checked===true,useTts:$('remixVoiceLocked')?.checked===true?true:($('remixTts')?.checked||false),voiceLocked:$('remixVoiceLocked')?.checked===true,voice:$('remixVoiceName')?.value||'',duckingDb:-11,targetLufs:-16})});toast('目标 '+targetDuration+' 秒（±10 秒）· '+htc+' 种开头 · 混剪已启动（'+r.total+' 条）');await refreshAll();}catch(err){toast(err.message,6000);}finally{b.disabled=false;b.textContent='🥢 一键智能混剪';}});
$('btnPostImportFolder')?.addEventListener('click',async()=>{const b=$('btnPostImportFolder');b.disabled=true;b.textContent='导入素材中…';try{const r=await api('/api/post/sources/import-folder',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({directory:$('postSourceDirectory').value.trim()})});state.postSources=r.items||[];renderPostStudio();toast('已导入 '+r.items.length+' 个素材');}catch(err){toast(err.message,6000);}finally{b.disabled=false;b.textContent='导入此目录素材';}});
document.addEventListener('click',async e=>{
 const publish=e.target.closest('[data-remix-publish]');if(publish){const [batch,file]=publish.dataset.remixPublish.split('|');try{await api('/api/remix/publish/'+batch+'/'+file,{method:'POST'});toast('成片已推送云端审片');await refreshAll();}catch(err){toast(err.message,5000);}return;}
 const toPost=e.target.closest('[data-remix-to-post]');if(toPost){const [batch,file]=toPost.dataset.remixToPost.split('|');try{const r=await api('/api/remix/to-post',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({batchId:decodeURIComponent(batch),filename:decodeURIComponent(file)})});const item=r.item;state.remixClips.push(item);const segs=r.segments||[];state.postSegments||=[];if(segs.length)state.postSegments=segs;else state.postSegments.unshift({slot:'demo',clipId:item.id,inSec:0,outSec:0,duration:item.duration||3,motion:'快切卡点'});renderPostStudio();switchView('post');toast(segs.length?'已加载可编辑 Timeline（'+segs.length+' 段），可逐镜换画面/插镜头':'混剪成片已加入精剪片段池');}catch(err){toast(err.message,5000);}return;}
 const adopt=e.target.closest('[data-post-adopt]');if(adopt){const [slot,field,value]=adopt.dataset.postAdopt.split('|');const i=state.postSegments.findIndex(x=>x.slot===slot);if(i>=0){state.postSegments[i][field]=field==='duration'?Number(value):value;renderPostTimeline();toast('已采纳剪辑建议');}}
});
$('btnPostAddSegment')?.addEventListener('click',()=>{state.postSegments.push({slot:'demo',clipId:'',inSec:0,outSec:0,duration:3,motion:'快切卡点',voiceover:'',soundEffect:'',soundEffectHint:'',transition:'fade',subtitle:''});renderPostTimeline();});
$('btnPostDiagnose')?.addEventListener('click',async()=>{const b=$('btnPostDiagnose');b.disabled=true;b.textContent='诊断中…';try{state.postDiagnosis=await api('/api/studio/post/diagnose',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({segments:state.postSegments,instruction:$('postInstruction').value})});renderPostStudio();}catch(err){toast(err.message,6000);}finally{b.disabled=false;b.textContent='🧠 AI 剪辑思维诊断';}});
$('btnPostAnalyze')?.addEventListener('click',async()=>{const b=$('btnPostAnalyze');const sourceIds=[...$('postSourceAssets').selectedOptions].map(x=>x.value);if(!sourceIds.length)return toast('请选择素材');b.disabled=true;b.textContent='正在观察关键帧并形成方案…';try{const analysis=await api('/api/post/analyze',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({sourceIds,instruction:$('postInstruction').value,feedback:$('postInstruction').value,previousPlan:state.postAiAnalysis||null})});state.postAiAnalysis=analysis;state.postSegments=analysis.shots.filter(x=>x.keep).map(x=>({slot:x.slot,clipId:x.clipId,inSec:Number(x.inSec||0),outSec:Number(x.outSec||0),duration:Number(x.duration||3),motion:x.motion||'快切卡点',voiceover:x.voiceover||'',soundEffect:'',soundEffectHint:x.soundEffectHint||'',transition:x.transition||'fade',reason:x.reason||'',subtitle:x.subtitle||'',linkFromPrevious:x.linkFromPrevious||'',linkToNext:x.linkToNext||'',sentenceStatus:x.sentenceStatus||'unknown',endingStatus:x.endingStatus||'uncertain',claimEvidenceStatus:x.claimEvidenceStatus||'needs_brief',hookMechanism:x.hookMechanism||'none'}));renderPostStudio();toast('AI 阅片方案与独立语义质检完成');}catch(err){toast(err.message,7000);}finally{b.disabled=false;b.textContent='👁 AI 自主阅片并编排';}});
$('btnPostEdit')?.addEventListener('click',async()=>{const b=$('btnPostEdit');b.disabled=true;b.textContent='精剪渲染中…';try{const accountId=$('postStorageTarget').value==='account'?$('postStorageAccount').value:'';const r=await api('/api/studio/post/render',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({segments:state.postSegments,targetDuration:Number($('postTargetDuration')?.value||0),aspect:$('postAspect').value,instruction:$('postInstruction').value,transition:$('postTransition')?.value||'hard',titleText:$('postTitleText')?.value.trim()||'',useTts:$('postTts').checked,useBgm:$('postUseBgm').checked,bgmId:$('postBgm').value,storageTarget:accountId?'account':'local',accountId,clipCategory:$('postClipCategory').value,topicTag:$('postTopicTag').value})});await refreshAll();toast('精剪成片已归档：'+r.item.id);}catch(err){toast(err.message,7000);}finally{b.disabled=false;b.textContent='✂️ 渲染精剪成片 + 剪映分轨草稿';}});
$('btnPostRefresh')?.addEventListener('click',refreshAll);
['poolAccountFilter','poolSourceFilter','poolSlotFilter'].forEach(id=>$(id)?.addEventListener('change',renderSharedPool));
$('dropzone').addEventListener('click', () => $('fileInput').click());
$('fileInput').addEventListener('change', (e) => takeFiles(e.target.files));
['dragenter', 'dragover'].forEach((ev) => $('dropzone').addEventListener(ev, (e) => { e.preventDefault(); $('dropzone').classList.add('hot'); }));
['dragleave', 'drop'].forEach((ev) => $('dropzone').addEventListener(ev, (e) => { e.preventDefault(); $('dropzone').classList.remove('hot'); }));
$('dropzone').addEventListener('drop', (e) => takeFiles(e.dataTransfer.files));
$('btnStartJob').addEventListener('click', startUploadAndRun);
$('btnCancelJob').addEventListener('click', async () => { if (state.liveJobId) await api('/api/rea/cancel/' + encodeURIComponent(state.liveJobId), { method: 'POST' }); });

// 2. Reverse Studio
$('revJobSelect').addEventListener('change', (e) => openUnifiedStudio(e.target.value));
document.querySelectorAll('#bdSubTabs .tab').forEach((t) => t.addEventListener('click', () => switchBdTab(t.dataset.bdtab)));
$('btnSaveReversePack').addEventListener('click', async () => {
  if (!state.currentReversePack?.jobId) return;
  const res = await api(`/api/rea/reverse-prompt/${encodeURIComponent(state.currentReversePack.jobId)}`, {
    method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(state.currentReversePack),
  });
  state.currentReversePack = res.pack;
  toast('已保存');
});
$('btnAiReversePack').addEventListener('click', async () => {
  const jid = state.currentReversePack?.jobId || $('revJobSelect').value;
  if (!jid) return toast('请先选择视频');
  const btn = $('btnAiReversePack');
  btn.disabled = true; btn.textContent = '反推中…';
  try {
    const res = await api(`/api/rea/reverse-prompt/${encodeURIComponent(jid)}/ai-analyze`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({}),
    });
    state.currentReversePack = res.pack;
    renderReversePack();
    switchBdTab('viral');
    toast('✨ AI 看图反推完成！');
  } catch (err) {
    const msg = `拆解失败：${err.message || '未知错误'}`;
    toast('❌ ' + msg, 6000);
    const box = $('rpViralBox');
    if (box) {
      box.innerHTML = `<div class="api-test-box" style="border-color:#ef4444;color:#b91c1c;background:#fef2f2"><b>❌ ${esc(msg)}</b><div class="muted" style="margin-top:4px">拆解未成功，已阻止写入分镜池或其他板块，请检查 API 配置或素材后重试。</div></div>`;
    }
  }
  finally { btn.disabled = false; btn.textContent = '✨ AI 看图反推'; }
});
$('btnGoCreative').addEventListener('click', () => {
  if (state.currentReversePack?.jobId) $('crSourceJob').value = state.currentReversePack.jobId;
  switchView('creative');
});
$('btnAddCharacter').addEventListener('click', () => {
  if (!state.currentReversePack) return;
  state.currentReversePack.characters.push({ id: `char_${state.currentReversePack.characters.length + 1}`, name: '新角色', tier: 'cameo', isProtagonist: false, needConsistency: false, tierLabel: '单次客串 · 无需一致性锁定', shotIndices: [], appearance: '' });
  renderReversePack();
});
$('btnAddScene').addEventListener('click', () => {
  if (!state.currentReversePack) return;
  state.currentReversePack.scenes.push({ id: `scene_${state.currentReversePack.scenes.length + 1}`, name: '新场景', shotIndices: [], environment: '', scenePromptZh: '' });
  renderReversePack();
});

// 6. 单视频升级；批量升级统一使用第 7 页。
document.querySelectorAll('#crSubTabs .tab').forEach((t) => t.addEventListener('click', () => switchCrTab(t.dataset.crtab)));
$('crDuration').addEventListener('change', (e) => {
  $('crDurationCustom').hidden = e.target.value !== 'custom';
});
async function syncMinggeProducts(btn) {
  const orig = btn.textContent;
  btn.disabled = true; btn.textContent = '抓取中…';
  try {
    const res = await api('/api/products/sync-mingge', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' });
    await refreshAll();
    toast(`已从鸣哥起号工作台抓取 ${res.imported} 个产品`);
  } catch (err) {
    const msg = `拆解失败：${err.message || '未知错误'}`;
    toast('❌ ' + msg, 6000);
    const box = $('rpViralBox');
    if (box) {
      box.innerHTML = `<div class="api-test-box" style="border-color:#ef4444;color:#b91c1c;background:#fef2f2"><b>❌ ${esc(msg)}</b><div class="muted" style="margin-top:4px">拆解未成功，已阻止写入分镜池或其他板块，请检查 API 配置或素材后重试。</div></div>`;
    }
  }
  finally { btn.disabled = false; btn.textContent = orig; }
}
$('btnSyncMinggeCr')?.addEventListener('click', () => syncMinggeProducts($('btnSyncMinggeCr')));
$('btnSyncMinggeProd')?.addEventListener('click', () => syncMinggeProducts($('btnSyncMinggeProd')));
$('btnSync8768Prod')?.addEventListener('click', async () => {
  const btn = $('btnSync8768Prod');
  btn.disabled = true;
  const old = btn.textContent;
  btn.textContent = '同步中…';
  try {
    const res = await api('/api/briefs/sync-from-8768', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' });
    state.products = res.items || state.products;
    renderProducts();
    renderProductSelects();
    toast(`8768 货盘同步成功：${res.imported} 条 Brief · ${res.competitorCount} 个竞品差评对照`, 5000);
  } catch (err) { toast('8768 同步失败：' + err.message, 6000); }
  finally { btn.disabled = false; btn.textContent = old; }
});
function openCounterScript(prodId) {
  const p = (state.products || []).find(x => x.id === prodId);
  if (!p) return toast('产品 Brief 不存在');
  const rows = p.competitorContrast || [];
  const lines = [p.counterScript || `【差评反击 · ${p.name}】`, ...rows.slice(0, 3).map(r => `对手差评「${r.painPoint}」→ 我方「${r.ourSellingPoint}」`)];
  if ($('crProduct')) $('crProduct').value = p.id;
  if ($('crTheme')) $('crTheme').value = `差评反击 · ${p.name}`;
  if ($('crDirection')) $('crDirection').value = [...new Set(lines)].join('\n') + (p.breakevenRoi ? `\n保本 ROI ${p.breakevenRoi}` : '');
  switchView('creative');
  toast('已把差评痛点与保本线带入「6. 单视频爆款升级」', 5000);
}
$('crProductSearch')?.addEventListener('input', () => renderProductSelects());
$('crProduct')?.addEventListener('change', () => { const filter = $('creativeProductFilter'); if (filter && $('crProduct').value) filter.value = $('crProduct').value; renderCreativesList(); });
$('creativeProductFilter')?.addEventListener('change', renderCreativesList);
$('prodListSearch')?.addEventListener('input', () => renderProducts());
// ---- AI 批量选题通用能力（单视频 / 多视频 / 批量工作流共用） ----
function callSuggestThemes(payload) {
  return api('/api/creatives/suggest-themes', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload) });
}
function renderThemeCards(container, items) {
  container.innerHTML = items.map((it, i) => `
    <div class="theme-card" data-hook="${esc(it.hookType || '')}" data-sjid="${esc(it.sourceJobId || '')}" data-pid="${esc(it.productId || '')}" style="border:1px solid var(--line);border-radius:6px;padding:6px;min-width:170px;max-width:250px">
      <label class="chk" style="flex-direction:row;align-items:center;gap:4px"><input type="checkbox" class="tc-check" checked><span class="muted" style="font-size:11px">${esc(it.hookType || '钩子')}</span></label>
      <input class="input tc-text" value="${esc(it.theme)}" style="margin-top:4px;font-size:12px">
      <div class="muted" style="font-size:11px;margin-top:2px">${esc(it.angle || '')}</div>
      <button type="button" class="btn small tc-del" style="margin-top:4px">删除</button>
    </div>`).join('');
  container.querySelectorAll('.tc-del').forEach((d) => d.addEventListener('click', () => d.closest('.theme-card').remove()));
}
function collectThemeCards(container) {
  return Array.from(container.querySelectorAll('.theme-card'))
    .filter((c) => c.querySelector('.tc-check')?.checked)
    .map((c) => ({ theme: c.querySelector('.tc-text')?.value.trim() || '', hookType: c.dataset.hook || '', sourceJobId: c.dataset.sjid || '', productId: c.dataset.pid || '' }))
    .filter((x) => x.theme);
}
function writeThemes(textarea, cards, mode, stateKey) {
  const items = collectThemeCards(cards);
  if (!items.length) return toast('请先生成并勾选至少 1 条选题');
  const lines = items.map((x) => x.theme);
  textarea.value = mode === 'cover' ? lines.join('\n') : (textarea.value.trim() ? textarea.value.trim() + '\n' : '') + lines.join('\n');
  state[stateKey] = items;
  toast('已' + (mode === 'cover' ? '覆盖' : '追加') + ' ' + lines.length + ' 条选题');
}

async function aiSuggestSingle(avoid) {
  const sourceJobId = $('crSourceJob').value;
  if (!sourceJobId) return toast('请先选拆片源视频');
  const btn = $('btnAiSuggestThemes');
  btn.disabled = true; btn.textContent = '推荐中…';
  try {
    const dirPreset = $('crDirectionPreset').value.trim();
    const dirManual = $('crDirection').value.trim();
    const creativeDirection = [dirPreset, dirManual].filter(Boolean).join('；');
    let anglePreset = '';
    if (/反转/.test(dirPreset)) anglePreset = '反转';
    else if (/带货/.test(dirPreset)) anglePreset = '强带货';
    else if (/AI|想象力|电影感/.test(dirPreset)) anglePreset = 'AI奇观';
    const res = await callSuggestThemes({
      sourceJobId, creativeDirection, productId: $('crProduct').value,
      count: Number($('crThemeCount').value || 5), anglePreset, avoidThemes: avoid || [],
    });
    const items = res.items || [];
    if (!items.length) { toast('未生成候选选题，请重试'); return; }
    state.suggestedThemes = items;
    const box = $('crThemeChips');
    box.hidden = false;
    box.innerHTML = items.map((it) => `
      <button type="button" class="preset-chip" data-pick-theme="${esc(it.theme)}" title="${esc(it.angle || '')}" style="text-align:left;white-space:normal;line-height:1.35">
        <b>${esc(it.theme)}</b>${it.angle ? `<span class="muted" style="display:block;font-size:11px">${esc(it.angle)}</span>` : ''}
      </button>`).join('');
    box.querySelectorAll('[data-pick-theme]').forEach((b) => b.addEventListener('click', () => {
      $('crTheme').value = b.dataset.pickTheme;
      box.querySelectorAll('[data-pick-theme]').forEach((x) => x.classList.remove('active'));
      b.classList.add('active');
      toast('已填入选题，可直接微调或点击生成');
    }));
    if ($('btnThemeToBatch')) $('btnThemeToBatch').hidden = false;
    toast('已生成 ' + items.length + ' 条，点选一条填入，或一键追加到批量队列');
  } catch (err) {
    const msg = `拆解失败：${err.message || '未知错误'}`;
    toast('❌ ' + msg, 6000);
    const box = $('rpViralBox');
    if (box) {
      box.innerHTML = `<div class="api-test-box" style="border-color:#ef4444;color:#b91c1c;background:#fef2f2"><b>❌ ${esc(msg)}</b><div class="muted" style="margin-top:4px">拆解未成功，已阻止写入分镜池或其他板块，请检查 API 配置或素材后重试。</div></div>`;
    }
  }
  finally { btn.disabled = false; btn.textContent = state.suggestedThemes?.length ? '🔄 换一批' : '✨ AI 推荐选题'; }
}
$('btnAiSuggestThemes').addEventListener('click', () => {
  const avoid = (state.suggestedThemes || []).map((x) => x.theme);
  aiSuggestSingle(avoid);
});
function resetSingleSuggestions() {
  state.suggestedThemes = [];
  if ($('btnAiSuggestThemes')) $('btnAiSuggestThemes').textContent = '✨ AI 推荐选题';
  if ($('crThemeChips')) { $('crThemeChips').hidden = true; $('crThemeChips').innerHTML = ''; }
  if ($('btnThemeToBatch')) $('btnThemeToBatch').hidden = true;
}
$('crSourceJob')?.addEventListener('change', resetSingleSuggestions);
$('crProduct')?.addEventListener('change', resetSingleSuggestions);
$('btnGoBatchUpgrade')?.addEventListener('click', () => switchView('batch'));
$('btnThemeToBatch')?.addEventListener('click', async () => {
  const items = state.suggestedThemes || [];
  if (!items.length) return toast('请先 AI 推荐选题');
  const jid = $('crSourceJob').value;
  const pid = $('crProduct').value;
  try {
    await api('/api/workflow/batches', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        mode: 'batch_upgrade', sourceJobIds: [jid], pairingMode: 'zip',
        themes: items.map((x) => ({ theme: x.theme, sourceJobId: x.sourceJobId || jid, productId: x.productId || pid })),
        creativeDirection: $('crDirection').value.trim(), pilotLimit: 2,
      }),
    });
    await refreshAll(); switchView('batch');
    toast('已将 ' + items.length + ' 条选题一键追加到批量升级队列');
  } catch (err) {
    const msg = `拆解失败：${err.message || '未知错误'}`;
    toast('❌ ' + msg, 6000);
    const box = $('rpViralBox');
    if (box) {
      box.innerHTML = `<div class="api-test-box" style="border-color:#ef4444;color:#b91c1c;background:#fef2f2"><b>❌ ${esc(msg)}</b><div class="muted" style="margin-top:4px">拆解未成功，已阻止写入分镜池或其他板块，请检查 API 配置或素材后重试。</div></div>`;
    }
  }
});

$('btnGenCreativeAi').addEventListener('click', async () => {
  const sourceJobId = $('crSourceJob').value;
  if (!sourceJobId) return toast('请先选拆片源视频');
  const newTheme = $('crTheme').value.trim();
  if (!newTheme && !$('crProduct').value) return toast('请填写爆款选题');
  const durSel = $('crDuration').value;
  const targetDuration = durSel === 'custom' ? $('crDurationCustom').value.trim() : durSel;
  const dirPreset = $('crDirectionPreset').value.trim();
  const dirManual = $('crDirection').value.trim();
  const creativeDirection = [dirPreset ? `【升级方向】${dirPreset}` : '', dirManual ? `【人工补充需求】${dirManual}` : ''].filter(Boolean).join('；');
  const btn = $('btnGenCreativeAi');
  btn.disabled = true; btn.textContent = '生成中（约 20–60 秒）…';
  try {
    const res = await api('/api/creatives', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        mode: 'ai', sourceJobId, newTheme, targetDuration,
        productId: $('crProduct').value, targetEngine: $('crEngine').value,
        targetPlatform: $('crPlatform')?.value || 'douyin',
        targetShots: Number($('crTargetShots').value || 0), creativeDirection,
      }),
    });
    await refreshAll();
    openCreative(res.item.id);
    switchCrTab('concept');
    toast('✨ 爆款升级方案已生成！');
  } catch (err) {
    const msg = `拆解失败：${err.message || '未知错误'}`;
    toast('❌ ' + msg, 6000);
    const box = $('rpViralBox');
    if (box) {
      box.innerHTML = `<div class="api-test-box" style="border-color:#ef4444;color:#b91c1c;background:#fef2f2"><b>❌ ${esc(msg)}</b><div class="muted" style="margin-top:4px">拆解未成功，已阻止写入分镜池或其他板块，请检查 API 配置或素材后重试。</div></div>`;
    }
  }
  finally { btn.disabled = false; btn.textContent = '✨ AI 生成爆款升级方案'; }
});
$('btnSaveCreative').addEventListener('click', async () => {
  if (!state.currentCreative?.id) return;
  const res = await api(`/api/creatives/${encodeURIComponent(state.currentCreative.id)}`, {
    method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(state.currentCreative),
  });
  state.currentCreative = res.item;
  await refreshAll();
  renderCreativeDetail();
  toast('已保存');
});
function switchHubTab(tabKey) {
  const key = tabKey === 'sheets' ? 'sheets' : 'topics';
  document.querySelectorAll('#hubMainTabs [data-hub-tab]').forEach((b) => b.classList.toggle('active', b.dataset.hubTab === key));
  if ($('hubTabTopics')) $('hubTabTopics').hidden = key !== 'topics';
  if ($('sheetExportPanel')) $('sheetExportPanel').hidden = key !== 'sheets';
}
$('hubMainTabs')?.addEventListener('click', (e) => {
  const btn = e.target.closest('[data-hub-tab]');
  if (btn) switchHubTab(btn.dataset.hubTab);
});
$('btnCreativeToSheets').addEventListener('click', async () => {
  if (!state.currentCreative?.id) return;
  $('sheetScriptSelect').value = state.currentCreative.id;
  await loadSheets(state.currentCreative.id);
  switchView('hub');
  switchHubTab('sheets');
});
$('btnDeleteCreative').addEventListener('click', async () => {
  if (!state.currentCreative?.id || !confirm('确定删除这条方案吗？')) return;
  await api(`/api/creatives/${encodeURIComponent(state.currentCreative.id)}`, { method: 'DELETE' });
  state.currentCreative = null;
  await refreshAll();
  renderCreativeDetail();
  toast('已删除');
});

// 3. 爆点库与导出
$('sheetScriptSelect').addEventListener('change', (e) => loadSheets(e.target.value));
document.querySelectorAll('#sheetTabs .tab').forEach((t) => t.addEventListener('click', () => {
  document.querySelectorAll('#sheetTabs .tab').forEach((x) => x.classList.remove('active'));
  t.classList.add('active');
  state.currentSheetKind = t.dataset.sheet;
  renderSheetPreview();
}));
$('btnCopySheet').addEventListener('click', () => {
  if (!state.currentSheets) return toast('请先选择一条爆款升级方案');
  copyText($('sheetPreview').textContent, '当前导出内容');
});
$('btnDownloadSheet').addEventListener('click', () => {
  if (!state.currentSheets) return toast('请先选择一条爆款升级方案');
  const txt = $('sheetPreview').textContent || '';
  if (txt) downloadMd(txt, `编导导出_${state.currentSheetKind}_${new Date().toISOString().slice(0, 10)}.md`);
});

// 5. Products
$('btnNewProduct').addEventListener('click', () => loadProductForm(''));
$('btnSaveProduct').addEventListener('click', async () => {
  const lines = (s) => String(s || '').split('\n').map((x) => x.trim()).filter(Boolean);
  const payload = {
    id: state.currentProductId || undefined, name: $('pName').value.trim(), category: $('pCategory').value.trim(),
    price: $('pPrice').value.trim(), audience: $('pAudience').value.trim(),
    productType: $('pProductType').value, healthRegistration: $('pHealthRegistration').value.trim(),
    painPoints: lines($('pPains').value), sellingPoints: lines($('pSelling').value), taboos: lines($('pTaboos').value),
  };
  if (!payload.name) return toast('请填产品名称');
  const res = state.currentProductId
    ? await api(`/api/products/${encodeURIComponent(state.currentProductId)}`, { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload) })
    : await api('/api/products', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload) });
  state.currentProductId = res.item.id;
  await refreshAll(); loadProductForm(res.item.id); toast('已保存');
});
$('btnDeleteProduct').addEventListener('click', async () => {
  if (!state.currentProductId) return;
  await api(`/api/products/${encodeURIComponent(state.currentProductId)}`, { method: 'DELETE' });
  state.currentProductId = ''; await refreshAll(); loadProductForm(''); toast('已删除');
});

// 6. API & Settings
$('btnSaveApi').addEventListener('click', async () => {
  try {
    await api('/api/settings', {
      method: 'PUT', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        aiProvider: $('apiPresetBar').dataset.selectedProvider || 'codex_relay',
        aiWireApi: $('apiWireApi').value, aiBaseUrl: $('apiBaseUrl').value.trim(),
        aiApiKey: $('apiKey').value.trim(), aiModel: $('apiModel').value.trim(),
        aiFallbackWireApi: $('apiFallbackWireApi')?.value || 'auto',
        aiFallbackBaseUrl: $('apiFallbackBaseUrl')?.value.trim() || '',
        aiFallbackApiKey: $('apiFallbackKey')?.value.trim() || '',
        aiFallbackModel: $('apiFallbackModel')?.value.trim() || '',
        syncToReaVlm: $('apiSyncVlm').checked,
      }),
    });
    await refreshAll(); toast('API 已永久保存并全局生效');
  } catch (err) { toast(err.message); }
});
$('btnClearApiKey').addEventListener('click', async () => {
  if (!confirm('确定清空已存 API Key 吗？')) return;
  await api('/api/settings', { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ clearApiKey: true }) });
  await refreshAll(); toast('已清空');
});
const _fillModelSelect = (selId, listId, inputId, models) => {
  const list = $(listId);
  if (list) list.innerHTML = (models || []).map((m) => `<option value="${esc(m)}"></option>`).join('');
  const sel = $(selId);
  if (sel) {
    sel.innerHTML = '<option value="">选择模型</option>' + (models || []).map((m) => `<option value="${esc(m)}">${esc(m)}</option>`).join('');
    if (!sel.dataset.bound) {
      sel.dataset.bound = '1';
      sel.addEventListener('change', () => { if (sel.value && $(inputId)) $(inputId).value = sel.value; });
    }
  }
};
$('btnFetchModels').addEventListener('click', async () => {
  try {
    const res = await api('/api/ai/models', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ aiBaseUrl: $('apiBaseUrl').value.trim(), aiApiKey: $('apiKey').value.trim() }) });
    _fillModelSelect('apiModelSelect', 'remoteModelsList', 'apiModel', res.models || []);
    toast(`已拉取 ${(res.models || []).length} 个模型`);
  } catch (err) { toast(err.message, 4500); }
});
const _humanizeApiErr = (raw) => {
  const s = String(raw || '');
  if (!s) return '连接失败，请检查网络或配置';
  if (/401|INVALID_API_KEY|Invalid API key|Incorrect API key/i.test(s)) return 'API Key 无效或已过期，请重新填写或更换服务商';
  if (/403|Forbidden|1010/i.test(s)) return '无权访问（被服务商或防火墙拦截，请检查 Key 权限）';
  if (/404|Not Found/i.test(s)) return '接口地址路径不对（请检查 Base URL 是否多写了后缀，通常只需填到 /v1）';
  if (/timeout|timed out/i.test(s)) return '连接超时，服务商响应过慢或网络不可达';
  if (/NameResolutionError|nodename|Connection refused/i.test(s)) return '无法连接到服务器，请检查 Base URL 域名是否正确';
  return s;
};
const _runApiTest = async (payload, box, labelPrefix) => {
  box.hidden = false;
  box.textContent = `${labelPrefix}测试中…`;
  try {
    const resp = await fetch('/api/ai/test', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    const res = await resp.json().catch(() => ({}));
    const t = res.text || {};
    const v = res.vision || {};
    const tMsg = t.ok ? `✅ ${t.latencyMs}ms (${esc(t.reply)})` : `❌ ${_humanizeApiErr(t.reply || res.error || `状态码 ${resp.status}`)}`;
    const vMsg = v.ok ? `✅ ${v.latencyMs}ms (${esc(v.reply)})` : `⚠️ ${_humanizeApiErr(v.reply || '当前模型不支持看图')}`;
    box.innerHTML = `<div><b>${labelPrefix}文本：</b>${tMsg}</div><div><b>${labelPrefix}看图：</b>${vMsg}</div>`;
  } catch (err) {
    box.innerHTML = `<div><b>${labelPrefix}测试失败：</b>❌ ${_humanizeApiErr(err.message)}</div>`;
  }
};
$('btnTestApi').addEventListener('click', () => {
  _runApiTest({
    aiWireApi: $('apiWireApi').value,
    aiBaseUrl: $('apiBaseUrl').value.trim(),
    aiApiKey: $('apiKey').value.trim(),
    aiModel: $('apiModel').value.trim(),
    testVision: true,
  }, $('apiTestResult'), '主渠道');
});
$('btnPostApplyTemplate')?.addEventListener('click',()=>{const t=(state.editTemplates||[]).find(x=>x.id===$('postEditTemplate')?.value);if(!t)return toast('请先选择已审批模板');if($('postAspect'))$('postAspect').value=t.aspect||'9:16';if($('postTargetDuration'))$('postTargetDuration').value=Number(t.duration||0);if($('postInstruction'))$('postInstruction').value=t.editInstruction||'';toast('已套用模板参数；仍需选择本次素材/分镜来源');});
$('btnPostAutoPipeline')?.addEventListener('click', async () => {
  const btn = $('btnPostAutoPipeline');
  const picked = [...($('postSourceAssets')?.selectedOptions || [])].map((o) => o.value).filter(Boolean);
  const sourceRef = picked[0] || $('postSourceDirectory')?.value.trim() || state.jobs.find((j) => j.hasBreakdown)?.id || '';
  if (!sourceRef) return toast('请先选择素材、导入文件夹或完成一条拆片');
  btn.disabled = true; btn.textContent = '全自动剪辑与合规预筛中…';
  try {
    const res = await api('/api/post/auto-pipeline', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        sourceRef,
        aspect: $('postAspect')?.value || '9:16',
        targetDuration: Number($('postTargetDuration')?.value || 0),
        editInstruction: $('postInstruction')?.value.trim() || '',
      }),
    });
    await refreshAll();
    toast(`✅ 已出片（${res.item?.complianceSummary || '待审批'}）`);
  } catch (err) { toast('❌ ' + err.message, 6000); }
  finally { btn.disabled = false; btn.textContent = '⚡ 一键全自动出片（含合规预筛）'; }
});
$('btnSyncCcApi')?.addEventListener('click', async () => {
  try {
    const hint = $('apiPresetSelect')?.value || '';
    const res = await api('/api/ai/sync-cc', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ target: 'primary', providerHint: hint }),
    });
    await refreshAll();
    toast(`主渠道已从 ${res.source || 'CC'} 同步 (${res.aiModel || ''})`);
  } catch (err) { toast(err.message, 4500); }
});
$('btnSyncCcFallback')?.addEventListener('click', async () => {
  try {
    const payload = {
      aiFallbackWireApi: $('apiWireApi').value,
      aiFallbackBaseUrl: $('apiBaseUrl').value.trim(),
      aiFallbackModel: $('apiModel').value.trim(),
    };
    const key = $('apiKey').value.trim();
    if (key) payload.aiFallbackApiKey = key;
    await api('/api/settings', {
      method: 'PUT', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    await refreshAll();
    toast('已复制主渠道配置到备用');
  } catch (err) { toast(err.message, 4500); }
});
$('btnFetchFallbackModels')?.addEventListener('click', async () => {
  try {
    const res = await api('/api/ai/models', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ aiBaseUrl: $('apiFallbackBaseUrl').value.trim(), aiApiKey: $('apiFallbackKey').value.trim() }),
    });
    _fillModelSelect('apiFallbackModelSelect', 'fallbackModelsList', 'apiFallbackModel', res.models || []);
    toast(`备用渠道已拉取 ${(res.models || []).length} 个模型`);
  } catch (err) { toast(err.message, 4500); }
});
$('btnSavePrimaryApi')?.addEventListener('click', () => $('btnSaveApi')?.click());
$('btnSaveFallbackApi')?.addEventListener('click', () => $('btnSaveApi')?.click());
$('btnClearFallbackApi')?.addEventListener('click', async () => {
  if (!confirm('确定清空备用 API 渠道配置吗？')) return;
  await api('/api/settings', { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ clearFallbackApiKey: true }) });
  await refreshAll();
  if ($('apiFallbackTestResult')) $('apiFallbackTestResult').hidden = true;
  toast('已清空备用 API 渠道');
});
$('btnTestFallbackApi')?.addEventListener('click', () => {
  _runApiTest({
    testTarget: 'fallback',
    aiFallbackWireApi: $('apiFallbackWireApi')?.value || 'auto',
    aiFallbackBaseUrl: $('apiFallbackBaseUrl')?.value.trim() || '',
    aiFallbackApiKey: $('apiFallbackKey')?.value.trim() || '',
    aiFallbackModel: $('apiFallbackModel')?.value.trim() || '',
    testVision: true,
  }, $('apiFallbackTestResult'), '备用渠道');
});
$('btnSaveSettings').addEventListener('click', async () => {
  await api('/api/settings', { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ reaBaseUrl: $('sReaUrl').value.trim(), reaJobsDir: $('sReaJobsDir').value.trim() }) });
  await refreshAll(); toast('已保存');
});

$('btnSaveImgApi')?.addEventListener('click', async () => {
  const payload = {
    imgProvider: $('imgPresetBar')?.dataset.selectedProvider || 'nano_banana_gemini',
    imgWireApi: $('imgWireApi').value,
    imgBaseUrl: $('imgBaseUrl').value.trim(),
    imgModel: $('imgModel').value.trim(),
    imgAspect: $('imgAspect').value,
    comfyWorkflow: $('comfyWorkflow')?.value || '',
  };
  if ($('imgApiKey').value.trim()) payload.imgApiKey = $('imgApiKey').value.trim();
  await api('/api/settings', { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload) });
  await refreshAll();
  toast('生图 API 配置已保存');
});
$('btnTestImgApi')?.addEventListener('click', async () => {
  const box = $('imgTestResult');
  box.hidden = false; box.className = 'api-test-box'; box.textContent = '正在测试生图接口…';
  try {
    const payload = {
      imgWireApi: $('imgWireApi').value,
      imgBaseUrl: $('imgBaseUrl').value.trim(),
      imgModel: $('imgModel').value.trim(),
      imgAspect: $('imgAspect').value,
    comfyWorkflow: $('comfyWorkflow')?.value || '',
    };
    if ($('imgApiKey').value.trim()) payload.imgApiKey = $('imgApiKey').value.trim();
    const res = await api('/api/settings/test-image-api', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload) });
    box.className = 'api-test-box ok';
    box.textContent = `✅ 生图连通成功（${res.model} · ${res.latencyMs}ms · ${res.bytes} bytes）`;
  } catch (err) {
    box.className = 'api-test-box err';
    box.textContent = '❌ ' + err.message;
  }
});
$('btnClearImgKey')?.addEventListener('click', async () => {
  if (!confirm('确定清空已保存的生图 API Key？')) return;
  await api('/api/settings', { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ clearImgApiKey: true }) });
  await refreshAll();
  toast('已清空生图 Key');
});
$('btnSaveVidApi')?.addEventListener('click', async () => {
  const payload = {
    vidProvider: $('vidPresetBar')?.dataset.selectedProvider || 'seedance_relay',
    vidWireApi: $('vidWireApi')?.value || 'openai_videos',
    vidBaseUrl: $('vidBaseUrl').value.trim(),
    vidModel: $('vidModel').value.trim(),
    vidDuration: $('vidDuration').value,
  };
  if ($('vidApiKey').value.trim()) payload.vidApiKey = $('vidApiKey').value.trim();
  await api('/api/settings', { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload) });
  await refreshAll();
  toast('生视频 API 配置已保存');
});
$('btnClearVidKey')?.addEventListener('click', async () => {
  if (!confirm('确定清空已保存的视频 API Key？')) return;
  await api('/api/settings', { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ clearVidApiKey: true }) });
  await refreshAll();
  toast('已清空视频 Key');
});

// ---------------- 4. AI 创作画布（LibTV 风格节点连线 · 资产一步步流转） ----------------
state.studioPackCache = {};
state.canvas = { id: 'default', sourceRef: '', nodes: [], edges: [] };
state.canvasLoaded = false;
state.canvasLinkingFrom = null;
state.canvasSelectedNodes = state.canvasSelectedNodes || [];
const canvasUndoStack = [];
const canvasRedoStack = [];
function pushCanvasHistory() {
  canvasUndoStack.push(JSON.stringify(state.canvas));
  if (canvasUndoStack.length > 60) canvasUndoStack.shift();
  canvasRedoStack.length = 0;
}
function setCanvasNodeSelection(ids) {
  state.canvasSelectedNodes = [...new Set(ids)];
  document.querySelectorAll('#canvasNodes [data-node-id]').forEach(el => el.classList.toggle('selected', state.canvasSelectedNodes.includes(el.dataset.nodeId)));
}
function restoreCanvasHistory(from, to) {
  if (!from.length) return false;
  to.push(JSON.stringify(state.canvas));
  state.canvas = JSON.parse(from.pop());
  state.canvasSelectedNodes = [];
  renderCanvas();
  return true;
}

function renderStudioSources() {
  const sel = $('stSourceSelect');
  if (!sel) return;
  const prev = sel.value || state.canvas?.sourceRef || '';
  const opts = [];
  state.jobs.filter((j) => j.hasBreakdown).forEach((j) => {
    opts.push(`<option value="job:${esc(j.id)}">🎬 拆片：${esc(j.displayName || j.ocrTitle || j.filename)}（${j.shots || 0}镜）</option>`);
  });
  state.creatives.forEach((c) => {
    opts.push(`<option value="cr:${esc(c.id)}">🚀 爆款升级：${esc(c.title)}（${(c.shots || []).length}镜）</option>`);
  });
  sel.innerHTML = opts.length ? opts.join('') : '<option value="">— 暂无拆片或升级方案 —</option>';
  if (prev && opts.some((o) => o.includes(`value="${esc(prev)}"`))) sel.value = prev;
}

async function getSelectedStudioSourceData() {
  const val = $('stSourceSelect')?.value || '';
  if (!val) return null;
  if (val.startsWith('cr:')) {
    const cr = state.creatives.find((x) => x.id === val.slice(3));
    return cr ? { type: 'creative', data: cr } : null;
  }
  const jid = val.slice(4);
  if (state.currentReversePack?.jobId === jid) state.studioPackCache[jid] = state.currentReversePack;
  if (!state.studioPackCache[jid]) {
    try {
      const res = await api(`/api/rea/reverse-prompt/${encodeURIComponent(jid)}`);
      state.studioPackCache[jid] = res.pack;
    } catch { return null; }
  }
  return { type: 'job', data: state.studioPackCache[jid] };
}

const NODE_META = {
  source: { icon: '🎬', label: '拆片 / 升级源', badge: 'blue', canRun: 'source' },
  character: { icon: '🧑', label: '@人物资产', badge: 'blue', canRun: 'image' },
  scene: { icon: '🏠', label: '@场景资产', badge: 'blue', canRun: 'image' },
  storybook: { icon: '📖', label: 'AI 故事本', badge: 'ok', canRun: 'image' },
  image: { icon: '🎨', label: 'AI 生图', badge: 'ok', canRun: 'image' },
  video: { icon: '🎬', label: 'AI 生视频', badge: 'warn', canRun: 'video' },
};

function renderCanvasEdges() {
  const svg = $('canvasSvg');
  if (!svg) return;
  const nodesMap = Object.fromEntries((state.canvas.nodes || []).map((n) => [n.id, n]));
  svg.innerHTML = (state.canvas.edges || []).map((e, idx) => {
    const a = nodesMap[e.from];
    const b = nodesMap[e.to];
    if (!a || !b) return '';
    const x1 = (a.x || 0) + 268;
    const y1 = (a.y || 0) + 26;
    const x2 = (b.x || 0);
    const y2 = (b.y || 0) + 26;
    const dx = Math.max(60, Math.abs(x2 - x1) * 0.5);
    const d = `M ${x1} ${y1} C ${x1 + dx} ${y1}, ${x2 - dx} ${y2}, ${x2} ${y2}`;
    return `<path class="canvas-edge" data-edge-idx="${idx}" d="${d}"></path>`;
  }).join('');
  if (state.canvasLinkingFrom && state.canvasPointer) {
    const a=nodesMap[state.canvasLinkingFrom];
    if(a){const x1=(a.x||0)+280,y1=(a.y||0)+26,x2=state.canvasPointer.x,y2=state.canvasPointer.y,dx=Math.max(60,Math.abs(x2-x1)*.5);const path=document.createElementNS('http://www.w3.org/2000/svg','path');path.setAttribute('d','M '+x1+' '+y1+' C '+(x1+dx)+' '+y1+', '+(x2-dx)+' '+y2+', '+x2+' '+y2);path.setAttribute('class','canvas-edge canvas-edge-live');svg.appendChild(path);}
  }
  svg.querySelectorAll('[data-edge-idx]').forEach((p) => p.addEventListener('click', () => {
    state.canvas.edges.splice(Number(p.dataset.edgeIdx), 1);
    renderCanvasEdges();
    toast('已断开连线');
  }));
}

function collectUpstreamContext(nodeId) {
  const nodesMap = Object.fromEntries((state.canvas.nodes || []).map((n) => [n.id, n]));
  const incoming = (state.canvas.edges || []).filter((e) => e.to === nodeId).map((e) => nodesMap[e.from]).filter(Boolean);
  const prompts = [];
  let firstRefImg = '';
  incoming.forEach((up) => {
    if (up.title) prompts.push(`[上游 ${up.title}]`);
    if (up.prompt) prompts.push(up.prompt);
    if (!firstRefImg && up.outputUrl && up.outputKind === 'image') firstRefImg = location.origin + up.outputUrl;
  });
  return { upstreamText: prompts.join('\n'), refImageUrl: firstRefImg };
}

function renderCanvasProjects() {
  if (canvasStudio) { canvasStudio.renderProjects(); return; }
  const sel = $('canvasProjectSelect');
  if (!sel) return;
  sel.innerHTML = state.canvasProjects.map(p => `<option value="${esc(p.id)}">${esc(p.name || '未命名画布')} · ${Number(p.nodeCount || 0)} 节点</option>`).join('');
  sel.value = state.canvas?.id || '';
}
function applyCanvasViewport() {
  const board = $('canvasBoard'), shell = $('canvasShell'), v = state.canvas.viewport || {x:30,y:30,zoom:1};
  board.style.transform = `scale(${v.zoom || 1})`; board.style.transformOrigin = '0 0';
  shell.scrollLeft = Math.max(0, -(v.x || 0)); shell.scrollTop = Math.max(0, -(v.y || 0));
}
function autoArrangeCanvas() {
  const nodes = state.canvas.nodes || [], edges = state.canvas.edges || [], byId = Object.fromEntries(nodes.map(n => [n.id,n]));
  const degree = Object.fromEntries(nodes.map(n=>[n.id,0])), out = Object.fromEntries(nodes.map(n=>[n.id,[]]));
  edges.forEach(e=>{if(byId[e.from]&&byId[e.to]){degree[e.to]++;out[e.from].push(e.to);}});
  const q=nodes.filter(n=>degree[n.id]===0).map(n=>n.id), depth=Object.fromEntries(nodes.map(n=>[n.id,0]));
  while(q.length){const id=q.shift();for(const t of out[id]){depth[t]=Math.max(depth[t],depth[id]+1);degree[t]--;if(!degree[t])q.push(t);}}
  const cols={}; nodes.forEach(n=>(cols[depth[n.id]] ||= []).push(n));
  Object.entries(cols).forEach(([col,arr])=>arr.forEach((n,i)=>{n.x=45+Number(col)*360;n.y=45+i*300;}));
  renderCanvas();
}

function renderCanvas() {
  if (canvasStudio) { canvasStudio.render(); return; }
  const wrap = $('canvasNodes');
  if (!wrap) return;
  const nodes = state.canvas.nodes || [];
  if (!nodes.length) {
    wrap.innerHTML = '<div class="empty-box" style="position:absolute;left:50%;top:180px;transform:translateX(-50%);width:480px;background:#fff">画布为空。点击上方 <b>「✨ 一键搭建全资产连线流」</b>，自动把当前拆片的 @人物、@场景、AI 故事本、生图、生视频按步骤连线排好。</div>';
    renderCanvasEdges(); applyCanvasViewport();
    return;
  }

  wrap.innerHTML = nodes.map((n) => {
    const m = NODE_META[n.type] || NODE_META.image;
    const isLinking = state.canvasLinkingFrom === n.id;
    return `
      <div class="node-card ${isLinking ? 'linking' : ''} ${n.status === 'error' ? 'node-error' : ''}" data-node-id="${esc(n.id)}" style="left:${n.x || 40}px;top:${n.y || 40}px">
        <div class="node-port in" title="点此接入连线" data-port-in="${esc(n.id)}"></div>
        <div class="node-port out ${isLinking ? 'hot' : ''}" title="点此拉出连线到下游节点" data-port-out="${esc(n.id)}"></div>
        <div class="node-head" data-drag-node="${esc(n.id)}">
          <span>${m.icon} ${esc(n.title || m.label)}</span>
          <button class="btn ghost small" style="padding:1px 6px" data-del-node="${esc(n.id)}" title="删除节点">×</button>
        </div>
        <div class="node-body">
          ${n.status === 'error' ? `<div class="truth-banner err">${esc(n.error || '节点执行失败')}</div>` : n.status === 'running' ? '<span class="badge warn">执行中…</span>' : ''}
          ${n.type === 'source' ? `<div class="muted">来源：${esc(n.sourceRef || state.canvas.sourceRef || '未选择')}<br>${esc(n.prompt || '')}</div>` : ''}
          <textarea class="textarea" rows="3" style="font-size:11.5px" data-node-prompt="${esc(n.id)}" placeholder="节点提示词 / 资产描述…">${esc(n.prompt || '')}</textarea>
          ${['character','scene'].includes(n.type) ? `<label class="btn small" style="text-align:center">上传参考图<input type="file" accept="image/png,image/jpeg,image/webp" data-node-upload="${esc(n.id)}" hidden></label>` : ''}
          ${n.outputUrl ? `
            <div class="node-preview">
              ${n.outputKind === 'video'
                ? `<video src="${esc(n.outputUrl)}" controls preload="none"></video>`
                : `<img loading="lazy" src="${esc(n.outputUrl)}" alt="" loading="lazy">`
              }
            </div>
          ` : ''}
          <div class="row-gap" style="justify-content:space-between;gap:6px">
            <select class="select" style="height:28px;min-width:74px;font-size:11px;padding:2px 22px 2px 6px" data-node-aspect="${esc(n.id)}">
              ${['9:16', '16:9', '1:1'].map((a) => `<option value="${a}" ${(n.aspect || '9:16') === a ? 'selected' : ''}>${a}</option>`).join('')}
            </select>
            ${n.type === 'video' ? `<select class="select" data-node-duration="${esc(n.id)}"><option value="5" ${Number(n.duration||5)===5?'selected':''}>5s</option><option value="10" ${Number(n.duration)===10?'selected':''}>10s</option></select>` : ''}
            ${n.type === 'source' ? '' : `<button class="btn small primary" data-run-node="${esc(n.id)}">↻ ${m.canRun === 'video' ? '生成视频' : '生成图片'}</button>`}
          </div>
          ${n.outputUrl ? `<div class="row-gap" style="flex-wrap:wrap"><button class="btn small" data-node-export="${esc(n.id)}|cloud">→ 推送到云端视频库</button><button class="btn small" data-node-export="${esc(n.id)}|post">→ 送入剪辑后期池</button>${n.outputKind==='video'?'<button class="btn small" data-node-export="'+esc(n.id)+'|remix">→ 送入混剪片段池</button>':''}</div>` : ''}
        </div>
      </div>
    `;
  }).join('');

  renderCanvasEdges();
  applyCanvasViewport();

  wrap.querySelectorAll('[data-drag-node]').forEach((head) => {
    head.addEventListener('mousedown', (ev) => {
      if (ev.target.closest('button')) return;
      const id = head.dataset.dragNode;
      const node = state.canvas.nodes.find((x) => x.id === id);
      const card = wrap.querySelector(`[data-node-id="${CSS.escape(id)}"]`);
      if (!node || !card) return;
      const startX = ev.clientX, startY = ev.clientY;
      const origX = node.x || 0, origY = node.y || 0;
      const onMove = (e) => {
        node.x = Math.max(12, Math.round(origX + e.clientX - startX));
        node.y = Math.max(12, Math.round(origY + e.clientY - startY));
        card.style.left = node.x + 'px';
        card.style.top = node.y + 'px';
        renderCanvasEdges();
      };
      const onUp = () => {
        window.removeEventListener('mousemove', onMove);
        window.removeEventListener('mouseup', onUp);
      };
      window.addEventListener('mousemove', onMove);
      window.addEventListener('mouseup', onUp);
    });
  });

  wrap.querySelectorAll('[data-port-out]').forEach((p) => p.addEventListener('mousedown', (e) => {
    e.stopPropagation();
    e.preventDefault();
    const fromId = p.dataset.portOut;
    state.canvasLinkingFrom = fromId;
    renderCanvas();
    const move=ev=>{const rect=$('canvasBoard').getBoundingClientRect(),zoom=state.canvas.viewport?.zoom||1;state.canvasPointer={x:(ev.clientX-rect.left)/zoom,y:(ev.clientY-rect.top)/zoom};renderCanvasEdges();};
    const up=ev=>{const target=document.elementFromPoint(ev.clientX,ev.clientY)?.closest('[data-port-in]');if(target&&target.dataset.portIn!==fromId&&!state.canvas.edges.some(x=>x.from===fromId&&x.to===target.dataset.portIn))state.canvas.edges.push({from:fromId,to:target.dataset.portIn});state.canvasLinkingFrom=null;state.canvasPointer=null;window.removeEventListener('mousemove',move);window.removeEventListener('mouseup',up);renderCanvas();};
    window.addEventListener('mousemove',move);window.addEventListener('mouseup',up);
  }));
  wrap.querySelectorAll('[data-port-in]').forEach((p) => p.addEventListener('click', (e) => {
    e.stopPropagation();
    const toId = p.dataset.portIn;
    if (!state.canvasLinkingFrom || state.canvasLinkingFrom === toId) return;
    const exists = state.canvas.edges.some((ed) => ed.from === state.canvasLinkingFrom && ed.to === toId);
    if (!exists) state.canvas.edges.push({ from: state.canvasLinkingFrom, to: toId });
    state.canvasLinkingFrom = null;
    renderCanvas();
    toast('已建立资产连线');
  }));

  wrap.querySelectorAll('[data-node-prompt]').forEach((ta) => ta.addEventListener('input', () => {
    const n = state.canvas.nodes.find((x) => x.id === ta.dataset.nodePrompt);
    if (n) n.prompt = ta.value;
  }));
  wrap.querySelectorAll('[data-node-aspect]').forEach((sel) => sel.addEventListener('change', () => {
    const n = state.canvas.nodes.find((x) => x.id === sel.dataset.nodeAspect);
    if (n) n.aspect = sel.value;
  }));
  wrap.querySelectorAll('[data-node-duration]').forEach((sel) => sel.addEventListener('change', () => { const n=state.canvas.nodes.find(x=>x.id===sel.dataset.nodeDuration); if(n)n.duration=Number(sel.value); }));
  wrap.querySelectorAll('[data-node-upload]').forEach((input) => input.addEventListener('change', async () => {
    const file=input.files?.[0]; if(!file)return; if(file.size>20*1024*1024)return toast('参考图需小于 20MB');
    try { const b64=await new Promise((resolve,reject)=>{const r=new FileReader();r.onload=()=>resolve(String(r.result).split(',')[1]);r.onerror=reject;r.readAsDataURL(file);});
      const res=await api(`/api/canvases/${encodeURIComponent(state.canvas.id)}/nodes/${encodeURIComponent(input.dataset.nodeUpload)}/upload`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({base64:b64})}); state.canvas=res.canvas; renderCanvas(); toast('参考图已接入节点');
    } catch(err){toast(err.message,5000);} input.value='';
  }));
  wrap.querySelectorAll('[data-node-export]').forEach(b=>b.addEventListener('click',async()=>{const [id,destination]=b.dataset.nodeExport.split('|');try{const res=await api(`/api/canvases/${encodeURIComponent(state.canvas.id)}/nodes/${encodeURIComponent(id)}/export`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({destination:destination==='cloud'?'cloud':'post',slot:'demo'})});toast(destination==='cloud'?'已推送云端视频库':destination==='remix'?'已送入混剪片段池':'已送入剪辑后期池 / 混剪片段池');}catch(err){toast(err.message,5000);}}));
  wrap.querySelectorAll('[data-del-node]').forEach((b) => b.addEventListener('click', () => {
    const id = b.dataset.delNode;
    state.canvas.nodes = state.canvas.nodes.filter((x) => x.id !== id);
    state.canvas.edges = state.canvas.edges.filter((ed) => ed.from !== id && ed.to !== id);
    renderCanvas();
  }));
  wrap.querySelectorAll('[data-run-node]').forEach((b) => b.addEventListener('click', async () => {
    const id = b.dataset.runNode;
    const node = state.canvas.nodes.find((x) => x.id === id);
    if (!node) return;
    b.disabled = true; b.textContent = '生成中…';
    try {
      const res=await api(`/api/canvases/${encodeURIComponent(state.canvas.id)}/nodes/${encodeURIComponent(id)}/run`,{method:'POST',headers:{'Content-Type':'application/json'},body:'{}'});
      state.canvas=res.canvas; renderCanvas(); toast(`✅ 节点「${node.title}」生成完成`);
    } catch (err) {
      toast(err.message, 5000); try { state.canvas=(await api('/api/canvases/'+encodeURIComponent(state.canvas.id))).canvas; renderCanvas(); } catch (_) { refreshAll(); }
    }
  }));
}

async function saveCanvasNow() {
  state.canvas.sourceRef = $('stSourceSelect')?.value || '';
  state.canvas.viewport = state.canvas.viewport || {x:30,y:30,zoom:1};
  await api(`/api/canvases/${encodeURIComponent(state.canvas.id)}`, { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(state.canvas) });
  state.canvasProjects = (await api('/api/canvases')).items || []; renderCanvasProjects();
  toast('💾 画布连线已保存');
}

$('btnGoImgApi')?.addEventListener('click', () => switchView('api'));
$('btnCanvasSave')?.addEventListener('click', () => saveCanvasNow());
$('btnCanvasClear')?.addEventListener('click', () => {
  if (!confirm('确定清空当前画布节点和连线？')) return;
  state.canvas.nodes = [];
  state.canvas.edges = [];
  renderCanvas();
});
$('canvasProjectSelect')?.addEventListener('change', async e => { try { const r=await api(`/api/canvases/${encodeURIComponent(e.target.value)}`); state.canvas=r.canvas; state.canvasLoaded=true; state.canvasLinkingFrom=null; renderCanvas(); } catch(err){toast(err.message,5000);} });
$('btnCanvasNew')?.addEventListener('click', async()=>{try{const sourceRef=$('stSourceSelect')?.value||'';const name=prompt('新画布名称',`创作画布 ${new Date().toLocaleDateString()}`);if(!name)return;const r=await api('/api/canvases',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({name,sourceRef,nodes:[],edges:[],viewport:{x:30,y:30,zoom:1}})});state.canvas=r.canvas;state.canvasLoaded=true;state.canvasProjects=(await api('/api/canvases')).items||[];renderCanvasProjects();renderCanvas();}catch(err){toast(err.message,5000);}});
$('btnCanvasDelete')?.addEventListener('click',async()=>{if(state.canvas.id==='default')return toast('默认画布不可删除；可清空节点或切换项目');try{await api(`/api/canvases/${encodeURIComponent(state.canvas.id)}`,{method:'DELETE'});state.canvasProjects=(await api('/api/canvases')).items||[];const first=state.canvasProjects[0];state.canvas= (await api(`/api/canvases/${encodeURIComponent(first.id)}`)).canvas;renderCanvasProjects();renderCanvas();}catch(err){toast(err.message,5000);}});
$('btnCanvasArrange')?.addEventListener('click',async()=>{autoArrangeCanvas();await saveCanvasNow();});
$('btnCanvas100')?.addEventListener('click',()=>{state.canvas.viewport={...(state.canvas.viewport||{}),zoom:1};applyCanvasViewport();});
$('btnCanvasFit')?.addEventListener('click',()=>{const shell=$('canvasShell'),nodes=state.canvas.nodes||[];const maxX=Math.max(600,...nodes.map(n=>(n.x||0)+300)),maxY=Math.max(500,...nodes.map(n=>(n.y||0)+280));const z=Math.max(.5,Math.min(1.5,(shell.clientWidth-60)/maxX,(shell.clientHeight-60)/maxY));state.canvas.viewport={x:0,y:0,zoom:z};applyCanvasViewport();});
$('btnCanvasRunFlow')?.addEventListener('click',async()=>{const nodes=state.canvas.nodes||[],edges=state.canvas.edges||[],deg=Object.fromEntries(nodes.map(n=>[n.id,0])),out=Object.fromEntries(nodes.map(n=>[n.id,[]]));edges.forEach(e=>{if(deg[e.to]!==undefined){deg[e.to]++;out[e.from].push(e.to);}});const q=nodes.filter(n=>deg[n.id]===0).map(n=>n.id),order=[];while(q.length){const id=q.shift();order.push(id);for(const t of out[id]){deg[t]--;if(!deg[t])q.push(t);}}if(order.length!==nodes.length)return toast('连线存在环路，请修复后执行');for(const id of order){const n=state.canvas.nodes.find(x=>x.id===id);if(n.status==='done'&&n.outputUrl)continue;try{const r=await api(`/api/canvases/${encodeURIComponent(state.canvas.id)}/nodes/${encodeURIComponent(id)}/run`,{method:'POST',headers:{'Content-Type':'application/json'},body:'{}'});state.canvas=r.canvas;renderCanvas();}catch(err){await refreshAll();toast(`节点「${n.title}」失败：${err.message}`,7000);return;}}await refreshAll();toast('整条资产流执行完成');});
document.querySelectorAll('#canvasAddMenu [data-add-node]').forEach((b) => b.addEventListener('click', () => {
  const type = b.dataset.addNode;
  const m = NODE_META[type] || NODE_META.image;
  const idx = (state.canvas.nodes || []).length;
  state.canvas.nodes.push({
    id: `n_${Date.now()}_${idx}`,
    type,
    title: `${m.label} #${idx + 1}`,
    x: 60 + (idx % 4) * 320,
    y: 50 + Math.floor(idx / 4) * 260,
    prompt: '',
    aspect: '9:16',
    outputUrl: '',
    outputKind: m.canRun,
    status: 'idle',
  });
  $('canvasAddMenu')?.removeAttribute('open');
  renderCanvas();
}));
let canvasSpacePan=false; document.addEventListener('keydown',e=>{if(e.code==='Space'&&!['INPUT','TEXTAREA','SELECT'].includes(document.activeElement.tagName)){canvasSpacePan=true;e.preventDefault();} if((e.key==='Delete'||e.key==='Backspace')&&state.canvasSelectedEdge!=null&&!['INPUT','TEXTAREA','SELECT'].includes(document.activeElement.tagName)){state.canvas.edges.splice(state.canvasSelectedEdge,1);state.canvasSelectedEdge=null;renderCanvas();}}); document.addEventListener('keyup',e=>{if(e.code==='Space')canvasSpacePan=false;});
$('canvasShell')?.addEventListener('wheel',e=>{e.preventDefault();const v=state.canvas.viewport||{x:0,y:0,zoom:1};v.zoom=Math.max(.5,Math.min(1.5,v.zoom*(e.deltaY<0?1.08:.92)));state.canvas.viewport=v;applyCanvasViewport();},{passive:false});
$('canvasShell')?.addEventListener('mousedown',e=>{if(e.target.closest('.node-card')||e.target.closest('.canvas-edge'))return;if(e.button!==1&&!(e.button===0&&canvasSpacePan))return;const shell=e.currentTarget,x=e.clientX,y=e.clientY,l=shell.scrollLeft,t=shell.scrollTop;const move=ev=>{shell.scrollLeft=l-(ev.clientX-x);shell.scrollTop=t-(ev.clientY-y);state.canvas.viewport={...(state.canvas.viewport||{}),x:-shell.scrollLeft,y:-shell.scrollTop};};const up=()=>{window.removeEventListener('mousemove',move);window.removeEventListener('mouseup',up);};window.addEventListener('mousemove',move);window.addEventListener('mouseup',up);});
$('btnCanvasAutoFlow')?.addEventListener('click', async () => {
  const src = await getSelectedStudioSourceData();
  if (!src) return toast('请先在左侧选择一条拆片或爆款升级方案');
  const d = src.data;
  const gs = d.globalSpec || {};
  const chars = (d.characters || []).slice(0, 2);
  while (chars.length < 2) chars.push({ name: '人物资产 ' + (chars.length + 1), appearance: '补充第 ' + (chars.length + 1) + ' 位人物的外貌、穿搭与表演特征' });
  const scenes = (d.scenes || []).slice(0, 2);
  const sbPrompt = d.storyBookMeta?.fullPromptZh || d.concept?.synopsis || '按拆片顺序串联的连贯故事本分镜图（@人物 + @场景）';

  const nodes = [];
  const edges = [];
  let yAsset = 40;
  const assetIds = [];
  const sourceId='n_source';
  nodes.push({id:sourceId,type:'source',title:src.type==='job'?'拆片源 · '+(d.displayName||d.source?.filename||'视频'):'升级源 · '+(d.title||'方案'),sourceRef:$('stSourceSelect')?.value||'',x:40,y:40,aspect:'9:16',prompt:d.concept?.synopsis||d.storyBookMeta?.storySpine||'上游拆片 / 爆款升级内容来源',status:'done'});

  (chars.length ? chars : [{ name: '主角', appearance: '待补充主角外貌与穿搭' }]).forEach((c, i) => {
    const id = `n_char_${i + 1}`;
    assetIds.push(id);
    nodes.push({
      id, type: 'character', title: `@${c.name || '主角'}`, x: 400, y: yAsset, aspect: '1:1',
      prompt: [c.appearance, c.outfit, c.consistencyPromptZh, gs.globalPromptPrefixZh].filter(Boolean).join('；'),
    });
    yAsset += 240;
  });
  (scenes.length ? scenes : [{ name: '主场景', environment: '待补充主场景空间与光影' }]).forEach((sc, i) => {
    const id = `n_scene_${i + 1}`;
    assetIds.push(id);
    nodes.push({
      id, type: 'scene', title: `@${sc.name || '主场景'}`, x: 400, y: yAsset, aspect: '16:9',
      prompt: [sc.environment, sc.props, sc.lightingMeasured, sc.scenePromptZh].filter(Boolean).join('；'),
    });
    yAsset += 240;
  });

  const sbId = 'n_storybook';
  const imgId = 'n_keyframe';
  const vidId = 'n_video';
  nodes.push({ id: sbId, type: 'storybook', title: '📖 AI 故事本分镜图', x: 800, y: 150, aspect: '16:9', prompt: sbPrompt });
  nodes.push({ id: imgId, type: 'image', title: '🎨 首帧关键画面生图', x: 1160, y: 150, aspect: '9:16', prompt: `基于上游故事本与 @人物/@场景 资产生成高清首帧画面。${gs.globalPromptPrefixZh || ''}` });
  nodes.push({ id: vidId, type: 'video', title: '🎬 首帧图生视频', x: 1520, y: 150, aspect: '9:16', prompt: '承接上游首帧画面，按故事本节奏平滑推镜与人物自然表演。' });

  assetIds.forEach((aid) => { edges.push({from:sourceId,to:aid}); edges.push({ from: aid, to: sbId }); });
  edges.push({ from: sbId, to: imgId });
  edges.push({ from: imgId, to: vidId });

  state.canvas = { ...state.canvas, name:state.canvas.name||'创作画布', sourceRef: $('stSourceSelect')?.value || '', nodes, edges, viewport:{x:0,y:0,zoom:1} };
  renderCanvas();
  await saveCanvasNow();
  toast('✨ 双人物资产流已搭建；执行整条流时两个人物会分别生成资产');
});

// ---------------- 5. 批量工作流 ----------------
function renderBatchView() {
  const jSel = $('bwJobs');
  if (jSel) {
    const selected = new Set(Array.from(jSel.selectedOptions || []).map((o) => o.value));
    const done = state.jobs.filter((j) => j.hasBreakdown);
    jSel.innerHTML = done.map((j, i) => `<option value="${esc(j.id)}" ${selected.has(j.id) || (!selected.size && i === 0) ? 'selected' : ''}>${esc(j.displayName || j.ocrTitle || j.filename)}（${j.shots || 0}镜）</option>`).join('');
  }
  const pSel = $('bwProducts');
  if (pSel) {
    const kw = $('bwProdSearch')?.value || '';
    const selected = new Set(Array.from(pSel.selectedOptions || []).map((o) => o.value));
    pSel.innerHTML = state.products.map((p) => `<option value="${esc(p.id)}" ${selected.has(p.id) ? 'selected' : ''} ${matchProductKeyword(p, kw) ? '' : 'hidden'}>${esc(p.name)}${p.price ? ` (${esc(p.price)})` : ''}</option>`).join('');
  }
  const box = $('batchQueueList');
  if (!box) return;
  if (!state.batches.length) {
    box.innerHTML = '<div class="empty-box">暂无批量任务。在左侧选好拆片源 + 多选产品（或填多行选题），点击「🚀 启动批量工作流」即可异步排队执行。</div>';
    return;
  }
  const stLabel = { running: '运行中…', paused_pilot: '⏸ 试产已暂停（待确认放量）', done: '✅ 全部完成', done_with_errors: '⚠️ 完成（含失败项）' };
  box.innerHTML = state.batches.map((b) => {
    const items = b.items || [];
    const doneCnt = items.filter((x) => x.status === 'done').length;
    const failCnt = items.filter((x) => x.status === 'failed').length;
    return `
      <div class="card">
        <div class="card-head">
          <div>
            <b>${esc(b.name)}</b>
            <span class="badge ${b.status === 'done' ? 'ok' : (b.status === 'paused_pilot' ? 'warn' : 'blue')}" style="margin-left:8px">${esc(stLabel[b.status] || b.status)}</span>
            <span class="muted" style="margin-left:8px">${doneCnt}/${items.length} 完成${failCnt ? ` · ${failCnt} 失败` : ''}</span>
          </div>
          <div class="row-gap">
            ${b.status === 'paused_pilot' ? `<button class="btn small primary" data-bw-cont="${esc(b.id)}">▶ 抽检OK，继续跑剩余全部</button>` : ''}
            ${failCnt ? `<button class="btn small" data-bw-retry="${esc(b.id)}">🔄 仅重试失败项</button>` : ''}
            <button class="btn small danger ghost" data-bw-del="${esc(b.id)}">删</button>
          </div>
        </div>
        <div style="display:flex;flex-direction:column;gap:4px;font-size:12px">
          ${items.map((it) => `
            <div class="row-gap" style="justify-content:space-between;padding:4px 8px;border-radius:6px;background:rgba(255,255,255,.03)">
              <span>${esc(it.label)}</span>
              <span class="badge ${it.status === 'done' ? 'ok' : (it.status === 'failed' ? 'warn' : 'blue')}">${esc(it.status)}${it.error ? `: ${esc(it.error.slice(0, 40))}` : ''}</span>
            </div>
          `).join('')}
        </div>
      </div>
    `;
  }).join('');

  box.querySelectorAll('[data-bw-cont]').forEach((b) => b.addEventListener('click', async () => {
    await api(`/api/workflow/batches/${encodeURIComponent(b.dataset.bwCont)}/continue`, { method: 'POST' });
    await refreshAll(); toast('已继续执行剩余任务');
  }));
  box.querySelectorAll('[data-bw-retry]').forEach((b) => b.addEventListener('click', async () => {
    await api(`/api/workflow/batches/${encodeURIComponent(b.dataset.bwRetry)}/retry`, { method: 'POST' });
    await refreshAll(); toast('已重新排队失败项');
  }));
  box.querySelectorAll('[data-bw-del]').forEach((b) => b.addEventListener('click', async () => {
    await api(`/api/workflow/batches/${encodeURIComponent(b.dataset.bwDel)}`, { method: 'DELETE' });
    await refreshAll(); toast('已删除批量记录');
  }));
}

$('bwMode')?.addEventListener('change', (e) => { if ($('bwUpgradeOpts')) $('bwUpgradeOpts').hidden = e.target.value !== 'batch_upgrade'; });
$('bwProdSearch')?.addEventListener('input', () => renderBatchView());
async function aiGenerateBwThemes() {
  const sourceJobIds = Array.from($('bwJobs')?.selectedOptions || []).map((o) => o.value).filter(Boolean);
  if (!sourceJobIds.length) return toast('请至少选择 1 条拆片源视频');
  const productIds = Array.from($('bwProducts')?.selectedOptions || []).map((o) => o.value).filter(Boolean);
  const existing = ($('bwThemes')?.value || '').split('\n').map((x) => x.trim()).filter(Boolean);
  const btn = $('btnBwAiThemes');
  btn.disabled = true; btn.textContent = '生成中…';
  try {
    const res = await callSuggestThemes({
      sourceJobIds, productIds, count: Number($('bwThemeCount').value || 10),
      anglePreset: $('bwThemeAngle').value, creativeDirection: $('bwDirection').value.trim(), avoidThemes: existing,
    });
    const items = res.items || [];
    if (!items.length) return toast('未生成选题，请重试');
    renderThemeCards($('bwThemeCards'), items);
    state.bwThemeItems = items;
    toast('已生成 ' + items.length + ' 条批量选题，可勾选/改字/删除后写入下方');
  } catch (err) {
    const msg = `拆解失败：${err.message || '未知错误'}`;
    toast('❌ ' + msg, 6000);
    const box = $('rpViralBox');
    if (box) {
      box.innerHTML = `<div class="api-test-box" style="border-color:#ef4444;color:#b91c1c;background:#fef2f2"><b>❌ ${esc(msg)}</b><div class="muted" style="margin-top:4px">拆解未成功，已阻止写入分镜池或其他板块，请检查 API 配置或素材后重试。</div></div>`;
    }
  }
  finally { btn.disabled = false; btn.textContent = '✨ AI 批量生成选题'; }
}
$('btnBwAiThemes')?.addEventListener('click', aiGenerateBwThemes);
$('btnBwThemeCover')?.addEventListener('click', () => writeThemes($('bwThemes'), $('bwThemeCards'), 'cover', 'bwThemeItems'));
$('btnBwThemeAppend')?.addEventListener('click', () => writeThemes($('bwThemes'), $('bwThemeCards'), 'append', 'bwThemeItems'));
$('bwThemes')?.addEventListener('input', () => { state.bwThemeItems = []; });
$('btnRefreshBatch')?.addEventListener('click', () => refreshAll());
$('btnStartBatch')?.addEventListener('click', async () => {
  const sourceJobIds = Array.from($('bwJobs')?.selectedOptions || []).map((o) => o.value).filter(Boolean);
  const productIds = Array.from($('bwProducts')?.selectedOptions || []).map((o) => o.value).filter(Boolean);
  const hasThemeItems = (state.bwThemeItems || []).length > 0;
  const themes = hasThemeItems ? state.bwThemeItems : ($('bwThemes')?.value || '').split('\n').map((x) => x.trim()).filter(Boolean);
  if (!sourceJobIds.length) return toast('请至少选择 1 条拆片源视频');
  try {
    await api('/api/workflow/batches', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        mode: $('bwMode').value,
        sourceJobIds,
        productIds,
        themes,
        pairingMode: hasThemeItems ? 'zip' : 'product_x_theme',
        creativeDirection: $('bwDirection')?.value.trim() || '',
        pilotLimit: Number($('bwPilot')?.value || 0),
        autoEdit: Boolean($('bwAutoEdit')?.checked),
      }),
    });
    await refreshAll();
    toast('🚀 批量工作流已启动，点「刷新进度」可随时查看');
  } catch (err) {
    const msg = `拆解失败：${err.message || '未知错误'}`;
    toast('❌ ' + msg, 6000);
    const box = $('rpViralBox');
    if (box) {
      box.innerHTML = `<div class="api-test-box" style="border-color:#ef4444;color:#b91c1c;background:#fef2f2"><b>❌ ${esc(msg)}</b><div class="muted" style="margin-top:4px">拆解未成功，已阻止写入分镜池或其他板块，请检查 API 配置或素材后重试。</div></div>`;
    }
  }
});

// ---------------- 6. 云端视频管理平台（双库分离 + 千川多账户隔离 + 主题类型框架 + 是否AI + 周期同步） ----------------
function renderCloudAccounts() {
  const sel = $('cloudAccountSelect');
  const globalSel = $('globalQcAccount');
  const roleSel = $('globalQcRole');
  if (roleSel && !state._qcRoleInit) {
    state._qcRoleInit = true;
    const savedRole = localStorage.getItem('director.cloud.accountRole') || 'shop';
    roleSel.value = (savedRole === 'talent' || savedRole === 'shop') ? savedRole : 'shop';
  }
  const qcAssets = (state.cloudAssets || []).filter((x) => {
    const v = x.vault || (String(x.sourceKey || '').startsWith('upload:') ? 'local_uploads' : 'qianchuan');
    return v === 'qianchuan';
  });
  const countByAid = new Map();
  for (const x of qcAssets) {
    const aid = String(x.accountId || (String(x.sourceKey || '').startsWith('qc:') ? '1870961139812364' : ''));
    if (aid) countByAid.set(aid, (countByAid.get(aid) || 0) + 1);
  }
  const activeRole = roleSel?.value || localStorage.getItem('director.cloud.accountRole') || 'shop';
  const allAccounts = state.cloudAccounts || [];
  const roleFiltered = allAccounts.filter((a) => (a.role || 'shop') === activeRole);
  const visibleAccounts = roleFiltered.length ? roleFiltered : allAccounts;
  const opts = [`<option value="all">全部账户（汇总 · ${qcAssets.length} 条）</option>`].concat(
    visibleAccounts.map((a) => {
      const cnt = countByAid.get(String(a.id)) || 0;
      const roleTag = a.role === 'talent' ? '[达人]' : '[店铺]';
      return `<option value="${esc(a.id)}">${roleTag} ${esc(a.name)} · ${cnt} 条（${esc(a.id.slice(-6))}）</option>`;
    })
  );
  const target = state.cloudAccountId || '1870961139812364';
  [sel, globalSel].forEach((el) => {
    if (!el) return;
    el.innerHTML = opts.join('');
    el.value = [...el.options].some((o) => o.value === target) ? target : ((visibleAccounts?.[0]?.id) || 'all');
  });
  if (globalSel) state.cloudAccountId = globalSel.value;
  else if (sel) state.cloudAccountId = sel.value;
  ['postStorageAccount','remixStorageAccount','remixSourceAccount'].forEach(id=>{
    const el=$(id);
    if(!el)return;
    el.innerHTML=visibleAccounts.map(a=>`<option value="${esc(a.id)}">${esc(a.name)} · ${esc(a.id)}</option>`).join('')||'<option value="">暂无千川账户</option>';
    if(state.cloudAccountId&&state.cloudAccountId!=='all'&&[...el.options].some(o=>o.value===state.cloudAccountId))el.value=state.cloudAccountId;
  });
  ['postStorageAccount','remixStorageAccount'].forEach(id=>{const accountSelect=$(id);if(!accountSelect)return;const prior=accountSelect.value;accountSelect.innerHTML=(state.cloudAccounts||[]).map(a=>`<option value="${esc(a.id)}">${esc(a.name)} · ${esc(a.id)}</option>`).join('')||'<option value="">暂无千川账户</option>';if(prior&&[...accountSelect.options].some(o=>o.value===prior))accountSelect.value=prior;});
  const sourceSelect=$('remixSourceAccount');if(sourceSelect){const prior=sourceSelect.value;sourceSelect.innerHTML=(state.cloudAccounts||[]).map(a=>'<option value="'+esc(a.id)+'">'+esc(a.name)+' · '+esc(a.id)+'</option>').join('')||'<option value="">暂无千川账户</option>';if(prior&&[...sourceSelect.options].some(o=>o.value===prior))sourceSelect.value=prior;else if(state.cloudAccountId&&[...sourceSelect.options].some(o=>o.value===state.cloudAccountId))sourceSelect.value=state.cloudAccountId;}
}
['postStorageTarget','remixStorageTarget'].forEach(id=>$(id)?.addEventListener('change',()=>{const account=$(id==='postStorageTarget'?'postStorageAccount':'remixStorageAccount');if(account)account.hidden=$(id).value!=='account';}));

const STORYBOARD_SLOT_LABELS={hook:'钩子',pain:'痛点',demo:'核心卖点',scene:'使用场景',contrast:'对比背书',cta:'结尾'};
function renderStoryboardVault(){
  const grid=$('cloudAssetGrid'),items=(state.remixClips||[]).filter(x=>(x.mediaKind||x.kind||'video')==='video');
  if(!grid)return;
  $('cloudAccountSelect').hidden=true;$('cloudPeriodBar').hidden=true;$('cloudFilterDrawer').hidden=true;$('btnToggleCloudFilters').hidden=true;$('btnCloudPrimaryAction').hidden=true;$('cloudBatchToolbar').hidden=false;$('storyboardFilters').hidden=false;$('cloudPager').hidden=true;
  state.storyboardSelection = state.storyboardSelection || new Set();
  const accountSel=$('storyboardAccountFilter'),sourceSel=$('storyboardSourceFilter');
  const accounts=[...new Set(items.map(x=>x.accountName||'未归属账户'))].sort();const sources=[...new Set(items.map(x=>x.sourceFileName||'来源文件未记录'))].sort();
  const oldAccount=accountSel.value,oldSource=sourceSel.value;
  accountSel.innerHTML='<option value="">全部账号</option>'+accounts.map(x=>'<option>'+esc(x)+'</option>').join('');
  sourceSel.innerHTML='<option value="">全部来源文件</option>'+sources.map(x=>'<option>'+esc(x)+'</option>').join('');
  if(accounts.includes(oldAccount))accountSel.value=oldAccount;if(sources.includes(oldSource))sourceSel.value=oldSource;
  const term=($('cloudSearch')?.value||'').trim().toLowerCase(),slot=$('storyboardSlotFilter').value,account=accountSel.value,source=sourceSel.value;
  const filtered=items.filter(x=>(!account||(x.accountName||'未归属账户')===account)&&(!source||(x.sourceFileName||'来源文件未记录')===source)&&(!slot||x.slot===slot)&&(!term||[x.title,x.accountName,x.sourceFileName,x.slot].join(' ').toLowerCase().includes(term)));
  $('cloudKpis').innerHTML=[['混剪素材',items.length],['千川账号',new Set(items.map(x=>x.accountName).filter(Boolean)).size],['来源文件',new Set(items.map(x=>x.sourceFileName).filter(Boolean)).size],['可用槽位',new Set(items.map(x=>x.slot)).size]].map(([l,v])=>'<div class="kpi"><div class="v">'+v+'</div><div class="l">'+l+'</div></div>').join('');
  if(!filtered.length){grid.innerHTML='<div class="empty-box" style="grid-column:1/-1">暂无符合条件的混剪素材。精剪后点「保存到混剪素材库」或在混剪工作台切镜入池后，素材会按卡片网格展示在这里。</div>';return;}
  grid.innerHTML=filtered.map(x=>{
    const slotLabel=STORYBOARD_SLOT_LABELS[x.slot]||x.slot||'核心卖点';
    const accLabel=x.accountName||'未归属账户';
    const srcLabel=x.sourceFileName||'精剪保存素材';
    const title=x.title||x.id;
    const sbAuditBadge=x.complianceStatus==='pass'||x.reviewStatus==='已过审'?'<span class="badge ok">✅ 审核通过</span>':(x.complianceStatus==='risk'||x.reviewStatus==='有风险'?'<span class="badge warn">⚠️ 有风险</span>':'<span class="badge">待检验</span>');
    const sbRiskBox=(x.complianceIssues||[]).length?'<div class="truth-banner warn" style="font-size:11.5px;margin:4px 0">'+x.complianceIssues.map(is=>'<div><b>⚠️ '+esc(is.quote||is.title)+'</b>：'+esc(is.reason||is.suggestion)+(is.safeReplacements?.length?'<br><span style="color:#0f766e">可替换为：'+esc(is.safeReplacements.join(' / '))+'</span>':'')+'</div>').join('')+'</div>':'';
    return `<details class="card cloud-asset-fold" data-shot-card="${esc(x.id)}" open>
      <summary class="cloud-asset-summary">
        <input type="checkbox" data-shot-select="${esc(x.id)}" ${state.storyboardSelection.has(String(x.id))?'checked':''} onclick="event.stopPropagation()" aria-label="选择素材">
        <span class="badge blue">${esc(slotLabel)}</span>
        ${sbAuditBadge}
        <span class="badge ok">${esc(accLabel)}</span>
        <span class="badge" title="${esc(srcLabel)}">${esc(srcLabel.slice(0,22))}</span>
        <b title="${esc(title)}">${esc(title)}</b>
        <span class="fold-arrow">展开 ▾</span>
      </summary>
      <div class="cloud-asset-detail">
        <div class="media-frame"><video controls preload="none" src="/api/media-source/${encodeURIComponent(x.id)}" poster="/api/media-thumb/${encodeURIComponent(x.id)}"></video></div>
        ${sbRiskBox}
        <b style="font-size:13px">${esc(title)}</b>
        <div class="form-grid" style="grid-template-columns:1fr 1fr">
          <label><span>槽位</span><select class="select" data-shot-slot>${Object.entries(STORYBOARD_SLOT_LABELS).map(([k,v])=>`<option value="${k}" ${x.slot===k?'selected':''}>${v}</option>`).join('')}</select></label>
          <label><span>素材名称</span><input class="input" data-shot-title value="${esc(x.title||'')}"></label>
          <label><span>入点（秒）</span><input class="input" type="number" min="0" step="0.1" data-shot-start value="${Number(x.start??x.inSec??0)}"></label>
          <label><span>出点（秒）</span><input class="input" type="number" min="0" step="0.1" data-shot-end value="${Number(x.end??x.outSec??0)}"></label>
        </div>
        <div class="row-gap" style="flex-wrap:wrap">
          <button class="btn small primary" data-shot-save="${esc(x.id)}">保存素材</button>
          <button class="btn small" data-shot-post="${esc(x.id)}">送入精剪</button>
          <button class="btn small" data-shot-remix="${esc(x.id)}">在混剪中使用</button>
          <button class="btn small danger ghost" data-shot-delete="${esc(x.id)}">删除素材</button>
        </div>
      </div>
    </details>`;
  }).join('');
  grid.querySelectorAll('[data-shot-select]').forEach((box)=>box.addEventListener('change',()=>{const id=String(box.dataset.shotSelect);if(box.checked)state.storyboardSelection.add(id);else state.storyboardSelection.delete(id);syncCloudSelectionUi();}));
  grid.querySelectorAll('[data-shot-save]').forEach(b=>b.addEventListener('click',async()=>{const card=b.closest('[data-shot-card]');try{await api('/api/remix/clips/'+encodeURIComponent(b.dataset.shotSave),{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify({title:card.querySelector('[data-shot-title]').value,slot:card.querySelector('[data-shot-slot]').value,start:Number(card.querySelector('[data-shot-start]').value||0),end:Number(card.querySelector('[data-shot-end]').value||0)})});await refreshAll();toast('混剪素材信息已保存');}catch(e){toast(e.message,5000);}}));
  grid.querySelectorAll('[data-shot-delete]').forEach(b=>b.addEventListener('click',async()=>{if(!confirm('删除这个混剪素材？来源原视频保留。'))return;try{await api('/api/remix/clips/'+encodeURIComponent(b.dataset.shotDelete),{method:'DELETE'});state.storyboardSelection.delete(String(b.dataset.shotDelete));await refreshAll();toast('混剪素材已删除');}catch(e){toast(e.message,5000);}}));
  grid.querySelectorAll('[data-shot-post]').forEach(b=>b.addEventListener('click',()=>{const x=items.find(v=>String(v.id)===String(b.dataset.shotPost));if(!x)return;state.postSegments||=[];state.postSegments.push({slot:x.slot||'demo',clipId:x.id,inSec:0,outSec:0,duration:Number(x.duration||3),motion:'快切卡点',voiceover:'',soundEffect:'',soundEffectHint:'',transition:'fade',subtitle:''});renderPostStudio();switchView('post');toast('混剪素材已插入精剪时间轴');}));
  grid.querySelectorAll('[data-shot-remix]').forEach(b=>b.addEventListener('click',()=>{switchView('remix');toast('素材已在混剪槽位池中，可勾选参与批次');}));
  syncCloudSelectionUi();
}

function syncCloudSelectionUi() {
  const isSb = state.cloudVault === 'storyboard';
  const toggle = $('cloudSelectPage');
  const boxes = [...document.querySelectorAll(isSb ? '#cloudAssetGrid [data-shot-select]' : '#cloudAssetGrid [data-cv-select]')];
  const selSet = isSb ? (state.storyboardSelection = state.storyboardSelection || new Set()) : state.cloudSelection;
  const selectedOnPage = boxes.filter((box) => box.checked).length;
  if (toggle) {
    toggle.disabled = boxes.length === 0;
    toggle.checked = boxes.length > 0 && selectedOnPage === boxes.length;
    toggle.indeterminate = selectedOnPage > 0 && selectedOnPage < boxes.length;
  }
  if ($('cloudSelectionCount')) $('cloudSelectionCount').textContent = '已选 ' + selSet.size + ' 条';
  if ($('btnCloudBatchDelete')) $('btnCloudBatchDelete').disabled = selSet.size === 0;
  if ($('btnCloudBatchAudit')) { $('btnCloudBatchAudit').hidden = isSb; $('btnCloudBatchAudit').disabled = selSet.size === 0; }
}

function renderCloudVault() {
  const grid = $('cloudAssetGrid');
  if (!grid) return;
  renderCloudAccounts();
  const vault = state.cloudVault || 'qianchuan';
  document.querySelectorAll('#cloudVaultTabs .tab').forEach((t) => t.classList.toggle('active', t.dataset.vault === vault));
  if(vault==='storyboard'){renderStoryboardVault();return;}
  if (vault === 'creative_plans') {
    $('storyboardFilters').hidden = true; $('cloudBatchToolbar').hidden = true; $('cloudAccountSelect').hidden = true; $('btnCloudPrimaryAction').hidden = true; $('btnToggleCloudFilters').hidden = true;
    const list = [...(state.creatives || [])].sort((a, b) => String(b.updatedAt || b.createdAt || '').localeCompare(String(a.updatedAt || a.createdAt || '')));
    if (!list.length) {
      grid.innerHTML = '<div class="empty-box" style="grid-column:1/-1">暂无升级方案，在「单视频爆款升级」生成 AI 故事脚本后会自动保存并标注时间。</div>';
      return;
    }
    const formatPlanTime = (c) => String(c.updatedAt || c.createdAt || '').replace('T', ' ').slice(0, 16) || '时间未记录';
    const extractPlanScript = (c) => {
      const parts = [];
      if (c.hook) parts.push('【开场钩子】' + c.hook);
      if (c.story || c.script || c.fullScript || c.voiceover) parts.push(String(c.story || c.script || c.fullScript || c.voiceover));
      const shots = Array.isArray(c.shots) ? c.shots : (Array.isArray(c.storyboard) ? c.storyboard : (Array.isArray(c.segments) ? c.segments : []));
      if (shots.length) {
        parts.push(shots.map((s, idx) => `${idx + 1}. [${s.role || s.slot || '镜头'}] ${s.voiceover || s.copy || s.subtitle || s.description || s.visual || ''}`).join('\n'));
      }
      if (!parts.length && (c.direction || c.summary || c.upgradeNotes)) {
        parts.push(String(c.direction || c.summary || c.upgradeNotes));
      }
      return parts.filter(Boolean).join('\n\n') || '（点击下方「查看方案详情」查看完整 AI 升级脚本）';
    };
    grid.innerHTML = list.map((c) => `
      <details class="card cloud-asset-fold" open>
        <summary class="cloud-asset-summary">
          <span class="badge blue">${esc(c.category || c.targetEngine || 'AI 升级方案')}</span>
          <span class="badge">🕒 ${esc(formatPlanTime(c))}</span>
          <b title="${esc(c.title || '未命名升级方案')}">${esc(c.title || '未命名升级方案')}</b>
          <span class="fold-arrow">展开 ▾</span>
        </summary>
        <div class="cloud-asset-detail">
          <div class="muted" style="font-size:12px">选题：${esc(c.theme || c.topic || '—')}</div>
          <pre style="margin:4px 0;padding:10px;border-radius:8px;background:#f8fafc;border:1px solid var(--line);font-size:12px;line-height:1.55;white-space:pre-wrap;max-height:220px;overflow:auto;font-family:inherit">${esc(extractPlanScript(c))}</pre>
          <div class="row-gap">
            <button type="button" class="btn small primary" data-open-cr="${esc(c.id)}">查看方案详情</button>
          </div>
        </div>
      </details>
    `).join('');
    grid.querySelectorAll('[data-open-cr]').forEach((btn) => btn.addEventListener('click', () => {
      const found = list.find((x) => x.id === btn.dataset.openCr);
      if (found) { state.currentCreative = found; renderCreativesList(); renderCreativeDetail(); switchView('creative'); }
    }));
    return;
  }
  $('storyboardFilters').hidden=true;$('cloudBatchToolbar').hidden=false;$('cloudAccountSelect').hidden=false;$('btnCloudPrimaryAction').hidden=false;$('btnToggleCloudFilters').hidden=false;
  if($('cloudSelectionCount'))$('cloudSelectionCount').textContent='已选 '+state.cloudSelection.size+' 条';
  if ($('cloudPeriodBar')) $('cloudPeriodBar').hidden = vault !== 'qianchuan';
  if ($('cloudAccountSelect')) $('cloudAccountSelect').hidden = vault !== 'qianchuan';
  if ($('btnCloudPrimaryAction') && !state.cloudSyncing) {
    const activeAidBtn = state.cloudAccountId || '1870961139812364';
    $('btnCloudPrimaryAction').textContent = vault === 'local_uploads'
      ? '⬆️ 批量上传到本地库'
      : (activeAidBtn === 'all' ? '🔄 同步全部账号' : '🔄 同步当前账号');
  }

  const activeAid = state.cloudAccountId || '1870961139812364';
  const kw = ($('cloudSearch')?.value || '').trim().toLowerCase();
  const themeFilter = $('cloudThemeFilter')?.value || '全部';
  const aiFilter = $('cloudAiFilter')?.value || '全部';
  const rFilter = $('cloudReviewFilter')?.value || '全部';
  const complianceFilter = $('cloudComplianceFilter')?.value || '全部';
  const minCost = Number($('cloudMinCost')?.value || 0);
  const minRoi = Number($('cloudMinRoi')?.value || 0);
  const min3s = Number($('cloudMin3s')?.value || 0);
  const min5s = Number($('cloudMin5s')?.value || 0);
  const sortBy = $('cloudSortBy')?.value || 'cost_desc';

  const allInVault = (state.cloudAssets || []).filter((x) => {
    const v = x.vault || (String(x.sourceKey || '').startsWith('upload:') ? 'local_uploads' : 'qianchuan');
    if (v !== vault) return false;
    if (vault === 'qianchuan' && activeAid && activeAid !== 'all') {
      const itemAid = String(x.accountId || (String(x.sourceKey || '').startsWith('qc:') ? '1870961139812364' : ''));
      if (itemAid && itemAid !== activeAid) return false;
      if (!itemAid && activeAid !== '1870961139812364') return false;
    }
    return true;
  });
  const kpi = $('cloudKpis');
  if (kpi) {
    const passN = allInVault.filter((x) => x.reviewStatus === '已过审').length;
    const reworkN = allInVault.filter((x) => x.reviewStatus === '需返工').length;
    const aiN = allInVault.filter((x) => x.aiTag === '纯AI视频' || x.aiTag === '实拍+AI穿插').length;
    kpi.innerHTML = [
      [vault === 'local_uploads' ? '本地上传库总数' : (vault === 'hot_radar' ? '热点素材库总数' : '千川与工作台云库'), allInVault.length],
      ['🤖 含AI元素', aiN],
      ['✅ 已过审', passN],
      ['🔁 需返工', reworkN],
    ].map(([l, v]) => `<div class="kpi"><div class="v">${v}</div><div class="l">${l}</div></div>`).join('');
  }

  const list = allInVault.filter((it) => {
    if (themeFilter !== '全部' && (it.videoCategory || '其他') !== themeFilter) return false;
    if (aiFilter !== '全部' && (it.aiTag || '待标记') !== aiFilter) return false;
    if (rFilter !== '全部' && it.reviewStatus !== rFilter) return false;
    const audit = it.complianceAudit;
    const issues = it.complianceIssues || [];
    const isChecked = Boolean(audit || it.complianceStatus === 'pass' || it.complianceStatus === 'risk' || it.complianceCheckedAt);
    const hasHigh = Boolean((audit?.counts?.high > 0) || issues.some((x) => x.severity === 'high'));
    const hasMedium = Boolean((audit?.counts?.medium > 0) || audit?.status === 'review' || issues.some((x) => x.severity === 'medium'));
    const isPass = Boolean(it.complianceStatus === 'pass' || (audit && !hasHigh && !hasMedium));
    if (complianceFilter === '未审' && isChecked) return false;
    if (complianceFilter === '高风险' && !hasHigh) return false;
    if (complianceFilter === '需复核' && !(hasMedium || (it.complianceStatus === 'risk' && !hasHigh))) return false;
    if (complianceFilter === '未发现' && !isPass) return false;
    if (minCost > 0 && Number(it.qcCost || 0) < minCost) return false;
    if (minRoi > 0 && Number(it.qcRoi || 0) < minRoi) return false;
    if (min3s > 0 && Number(it.qcPlay3s || 0) < min3s) return false;
    if (min5s > 0 && Number(it.qcPlay5s || 0) < min5s) return false;
    if (kw) {
      const hay = [it.title, it.videoCategory, it.aiTag, it.shopTag, it.productName, it.topicTag, it.reviewNote].filter(Boolean).join(' ').toLowerCase();
      if (!kw.split(/\s+/).every((tok) => hay.includes(tok))) return false;
    }
    return true;
  });
  if (sortBy === 'cost_desc') list.sort((a, b) => Number(b.qcCost || 0) - Number(a.qcCost || 0));
  else if (sortBy === 'roi_desc') list.sort((a, b) => Number(b.qcRoi || 0) - Number(a.qcRoi || 0));
  else if (sortBy === 'p3_desc') list.sort((a, b) => Number(b.qcPlay3s || 0) - Number(a.qcPlay3s || 0));
  else if (sortBy === 'p5_desc') list.sort((a, b) => Number(b.qcPlay5s || 0) - Number(a.qcPlay5s || 0));

  if (!list.length) {
    grid.innerHTML = `<div class="empty-box" style="grid-column:1/-1">${vault === 'local_uploads' ? '本地上传库暂无素材。点击右上角「⬆️ 上传到本地上传库」上传你自己的视频或图片。' : (vault === 'hot_radar' ? '热点素材库暂无素材。请在「1. 热点素材榜」勾选或点击「📥 加热点库」存入这里，存入后会自动进入「2. 爆款模板统计」。' : '暂无匹配素材。可调整上方筛选条件或点「📥 同步千川素材」。')}</div>`;
    if ($('cloudPager')) $('cloudPager').hidden = true;
    syncCloudSelectionUi();
    return;
  }

  const pageSize = Math.max(1, Number($('cloudPageSize')?.value || 12));
  const totalPages = Math.max(1, Math.ceil(list.length / pageSize));
  if (state.cloudPage > totalPages) state.cloudPage = totalPages;
  if (state.cloudPage < 1) state.cloudPage = 1;
  const start = (state.cloudPage - 1) * pageSize;
  const pageItems = list.slice(start, start + pageSize);

  const pager = $('cloudPager');
  if (pager) {
    pager.hidden = totalPages <= 1;
    $('cloudPageInfo').textContent = `第 ${state.cloudPage} / ${totalPages} 页（共 ${list.length} 条）`;
    $('btnCloudPrev').disabled = state.cloudPage <= 1;
    $('btnCloudNext').disabled = state.cloudPage >= totalPages;
  }

  grid.innerHTML = pageItems.map((it) => {
    const rCls = it.reviewStatus === '已过审' ? 'ok' : (it.reviewStatus === '需返工' ? 'warn' : 'blue');
    const aiTag = it.aiTag || '待标记';
    const aiCls = aiTag === '纯AI视频' ? 'warn' : (aiTag === '实拍+AI穿插' ? 'blue' : 'ok');
    const accountName=it.vault==='local_uploads'?'本地库':(it.vault==='hot_radar'?'热点素材库':(it.accountName||(state.cloudAccounts||[]).find(a=>String(a.id)===String(it.accountId))?.name||'千川账户'));
    const complianceDetails=(it.complianceAudit?.findings||[]).map(f=>'<article class="compliance-find '+(f.severity==='high'?'high':'')+'"><small>'+esc(f.location||'素材文本')+' · '+esc(f.severity==='high'?'高风险':'需复核')+'</small><div class="quote">“'+esc(f.quote||'')+'”</div><b>'+esc(f.title||'规则命中')+'</b><p><b>规则：</b>'+esc(f.rule||'')+'<br><b>原因：</b>'+esc(f.reason||'')+'<br><b>建议：</b>'+esc(f.suggestion||'')+'</p></article>').join('');
    const displayTitle = String(it.title || it.topicTag || it.productName || (it.filename||'').replace(/\.[^.]+$/,'') || it.id).trim();
    const catLabel = it.clipCategory || it.videoCategory || '素材';
    return `
      <details class="card tpl-card cloud-asset-card" data-cv-card="${esc(it.id)}" open>
        <summary class="cloud-card-head">
          <div class="cloud-card-badges"><span class="badge blue">${esc(catLabel)}</span><span class="badge ${aiCls}">${esc(aiTag)}</span><span class="badge ${rCls}">${esc(it.reviewStatus || '待审核')}</span><span class="badge">${esc(accountName)}</span></div>
          <div class="cloud-card-summary-title" title="${esc(displayTitle)}">${esc(displayTitle)}</div>
          <span class="muted" style="font-size:11px">收起 ∧</span>
        </summary>
        <div class="cloud-card-body">
          <div class="media-frame">
            ${it.previewUrl || it.downloadUrl
              ? (it.mediaKind === 'video'
                ? `<video src="/api/media-source/${encodeURIComponent(it.id)}" poster="/api/media-thumb/${encodeURIComponent(it.id)}" controls preload="none"></video>`
                : (it.mediaKind === 'audio'
                  ? `<audio src="/api/media-source/${encodeURIComponent(it.id)}" controls preload="none"></audio>`
                  : `<img loading="lazy" src="/api/media-source/${encodeURIComponent(it.id)}" alt="">`))
              : '<div class="empty-box" style="border:0;height:100%;display:grid;place-items:center">无预览</div>'}
          </div>
          <div class="card-title-2" title="${esc(displayTitle)}">${esc(displayTitle)}</div>
          ${(it.complianceIssues || []).length ? `<div class="truth-banner warn" style="font-size:11.5px;margin:4px 0">${it.complianceIssues.map((is) => `<div><b>⚠️ ${esc(is.quote || is.title)}</b>：${esc(is.reason || is.suggestion)}${is.safeReplacements?.length ? `<br><span style="color:#0f766e">过审可替换为：${esc(is.safeReplacements.join(' / '))}</span>` : ''}</div>`).join('')}</div>` : ''}
          <div class="cloud-metrics-4">${[['消耗',it.qcCost==null?'—':'¥'+metric(it.qcCost)],['ROI',metric(it.qcRoi)],['3s完播',it.qcPlay3s==null?'—':metric(Number(it.qcPlay3s)<=1?Number(it.qcPlay3s)*100:it.qcPlay3s,1)+'%'],['5s完播',it.qcPlay5s==null?'—':metric(Number(it.qcPlay5s)<=1?Number(it.qcPlay5s)*100:it.qcPlay5s,1)+'%']].map(([k,v])=>`<div><span>${k}</span><b>${v}</b></div>`).join('')}</div>
          ${it.qcMetricSource?`<small class="muted">完播率来源：${esc(it.qcMetricSource)}</small>`:''}
          ${it.topicTag ? `<div class="card-tags-1" title="${esc(it.topicTag)}">${esc(it.topicTag)}</div>` : ''}
          <div class="row-gap" style="flex-wrap:wrap;margin-top:8px;padding-top:8px;border-top:1px solid var(--line);gap:6px">
            <button class="btn small" data-cv-review="已过审" data-cv-id="${esc(it.id)}">过审</button>
            <button class="btn small" data-cv-review="需返工" data-cv-id="${esc(it.id)}">返工</button>
            ${it.downloadUrl ? `<a class="btn small ghost" href="/api/media-source/${encodeURIComponent(it.id)}" download>下载</a>` : ''}
            <button class="btn small danger" data-cv-del="${esc(it.id)}">删除素材</button>
            <button class="btn small" data-handoff="audit" data-asset-id="${esc(it.id)}">🛡️ 合规+查重</button>
          </div>
          <div class="cloud-quick-actions"><button class="btn small" data-handoff="analyze" data-asset-id="${esc(it.id)}">拆解</button><button class="btn small" data-handoff="upgrade" data-asset-id="${esc(it.id)}">升级</button><button class="btn small" data-handoff="replicate" data-asset-id="${esc(it.id)}">复刻进画布</button></div>
          ${complianceDetails ? `<details class="cloud-compliance-detail"><summary>合规命中详情 · ${it.complianceAudit.findings.length} 项</summary>${complianceDetails}</details>` : ''}
          <details class="more-menu" style="margin-top:8px">
            <summary>⋯ 更多设置</summary>
            <div class="more-menu-panel" style="min-width:210px;padding:8px;gap:6px">
              <select class="select" style="width:100%;font-size:12px" data-cv-f="aiTag">
                ${['纯AI视频', '实拍+AI穿插', '纯实拍', '待标记'].map((t) => `<option value="${t}" ${aiTag === t ? 'selected' : ''}>${t}</option>`).join('')}
              </select>
              <select class="select" style="width:100%;font-size:12px" data-cv-target><option value="local">转入本地成品库</option>${(state.cloudAccounts||[]).map(a=>'<option value="account:'+esc(a.id)+'">转入 '+esc(a.name)+'</option>').join('')}</select>
              <select class="select" style="width:100%;font-size:12px" data-cv-category><option>切片混剪</option><option>AI精剪</option><option>复刻成片</option><option>升级成片</option><option>原始素材</option></select>
              <select class="select" style="width:100%;font-size:12px" data-cv-theme>${['功能演示','开箱展示','情景剧情','真人口播','混剪切片','实验测评','UGC素人','剧情反转','痛点对比','干货科普','其他'].map(t=>'<option '+((it.videoCategory||'')===t?'selected':'')+'>'+t+'</option>').join('')}</select>
              <button class="btn small" data-cv-relocate="${esc(it.id)}">保存归类与存放</button>
              <input class="input" style="font-size:12px" data-cv-f="reviewNote" placeholder="审片备注…" value="${esc(it.reviewNote || '')}">
              <button class="btn small" data-cv-autotag="${esc(it.id)}">✨ AI 识别标题与打标</button>
            </div>
          </details>
        </div>
      </details>
    `;
  }).join('');

  grid.querySelectorAll('.cloud-asset-card').forEach(card=>{const box=document.createElement('input');box.type='checkbox';box.setAttribute('aria-label','选择素材');box.dataset.cvSelect=card.dataset.cvCard;box.checked=state.cloudSelection.has(String(card.dataset.cvCard));box.addEventListener('click',e=>e.stopPropagation());card.querySelector('.cloud-card-badges')?.prepend(box);});
  grid.querySelectorAll('[data-cv-select]').forEach(input=>input.addEventListener('change',()=>{const id=String(input.dataset.cvSelect);if(input.checked)state.cloudSelection.add(id);else state.cloudSelection.delete(id);syncCloudSelectionUi();}));
  syncCloudSelectionUi();
  grid.querySelectorAll('[data-cv-autotag]').forEach((btn) => btn.addEventListener('click', async () => {
    const orig = btn.textContent;
    btn.disabled = true; btn.textContent = '识别中…';
    try {
      await api(`/api/cloud/assets/${encodeURIComponent(btn.dataset.cvAutotag)}/auto-tag`, { method: 'POST' });
      await refreshAll();
      toast('✨ 已自动识别标题、主题类型、AI属性与标签');
    } catch (err) { toast(err.message, 5000); btn.disabled = false; btn.textContent = orig; }
  }));
  grid.querySelectorAll('[data-cv-compliance]').forEach(btn=>btn.addEventListener('click',async()=>{btn.disabled=true;btn.textContent='预筛中…';try{const r=await api('/api/cloud/assets/'+encodeURIComponent(btn.dataset.cvCompliance)+'/compliance-audit',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({deepReview:false})});await refreshAll();toast('合规预筛完成：'+r.report.status);}catch(e){toast(e.message,6000);btn.disabled=false;btn.textContent='🛡️ 重新预筛';}}));
  grid.querySelectorAll('[data-cv-review]').forEach((btn) => btn.addEventListener('click', async () => {
    const id = btn.dataset.cvId;
    const card = grid.querySelector(`[data-cv-card="${CSS.escape(id)}"]`);
    const aiTag = card?.querySelector('[data-cv-f="aiTag"]')?.value || '待标记';
    const reviewNote = card?.querySelector('[data-cv-f="reviewNote"]')?.value.trim() || '';
    await api(`/api/cloud/assets/${encodeURIComponent(id)}`, {
      method: 'PUT', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ reviewStatus: btn.dataset.cvReview, aiTag, reviewNote }),
    });
    await refreshAll();
    toast(`已保存：${btn.dataset.cvReview} · ${aiTag}`);
  }));
  grid.querySelectorAll('[data-cv-del]').forEach((btn) => btn.addEventListener('click', async () => {
    await api(`/api/cloud/assets/${encodeURIComponent(btn.dataset.cvDel)}`, { method: 'DELETE' });
    await refreshAll();
    toast('已移除');
  }));
  grid.querySelectorAll('[data-cv-relocate]').forEach(btn=>btn.addEventListener('click',async()=>{const card=grid.querySelector('[data-cv-card="'+CSS.escape(btn.dataset.cvRelocate)+'"]');const target=card?.querySelector('[data-cv-target]')?.value||'local';const category=card?.querySelector('[data-cv-category]')?.value||'未分类';try{await api('/api/cloud/assets/'+encodeURIComponent(btn.dataset.cvRelocate)+'/relocate',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({target,clipCategory:category,videoCategory:card?.querySelector('[data-cv-theme]')?.value||'其他',aiTag:card?.querySelector('[data-cv-f="aiTag"]')?.value||'待标记',topicTag:card?.querySelector('[data-cv-f="reviewNote"]')?.value||''})});await refreshAll();toast('已复制到目标目录并更新归类');}catch(err){toast(err.message,6000);}}));
}

async function syncQianchuanByPeriod(manualTrigger = true) {
  if (state.cloudSyncing) return toast('千川素材正在同步中，请稍候…');
  const accountId = state.cloudAccountId || '1870961139812364';
  const accObj = (state.cloudAccounts || []).find((a) => String(a.id) === String(accountId));
  const accLabel = accountId === 'all' ? '全部千川账户' : (accObj?.name || accountId);
  const period = $('cloudPeriod')?.value || '7d';
  const startDate = $('cloudStartDate')?.value || '';
  const endDate = $('cloudEndDate')?.value || '';
  const maxCount = manualTrigger ? Number($('cloudSyncLimit')?.value || 100) : 100;
  if (period === 'custom' && (!startDate || !endDate)) return toast('请选择自定义起止日期');
  const notice = $('cloudPeriodNotice');
  const primaryBtn = $('btnCloudPrimaryAction');
  state.cloudSyncing = true;
  if (primaryBtn) { primaryBtn.disabled = true; primaryBtn.textContent = '⏳ 同步中…'; }
  if (notice) notice.textContent = `正在抓取【${accLabel}】· ${period}（上限 ${maxCount} 条）…`;
  try {
    const res = await api('/api/cloud/sync-qianchuan', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ accountId, period, startDate, endDate, maxCount }),
    });
    if (notice) notice.textContent = res.notice || `已同步 ${res.periodLabel}`;
    await refreshAll();
    toast(res.live ? `✅ ${res.notice || ('已实时同步 ' + res.periodLabel + '（共 ' + res.total + ' 条）')}` : (res.notice || '已刷新'), 5000);
  } catch (err) {
    if (notice) notice.textContent = err.message;
    toast(err.message, 5000);
  } finally {
    state.cloudSyncing = false;
    if (primaryBtn) primaryBtn.disabled = false;
    renderCloudVault();
  }
}

document.querySelectorAll('#cloudVaultTabs .tab').forEach((t) => t.addEventListener('click', () => {
  state.cloudVault = t.dataset.vault;
  state.cloudPage = 1;
  renderCloudVault();
}));
$('storyboardAccountFilter')?.addEventListener('change',renderCloudVault);
$('storyboardSourceFilter')?.addEventListener('change',renderCloudVault);
$('storyboardSlotFilter')?.addEventListener('change',renderCloudVault);
$('cloudSelectPage')?.addEventListener('change',()=>{
  const isSb=state.cloudVault==='storyboard';
  const selSet=isSb?(state.storyboardSelection=state.storyboardSelection||new Set()):state.cloudSelection;
  document.querySelectorAll(isSb?'#cloudAssetGrid [data-shot-select]':'#cloudAssetGrid [data-cv-select]').forEach(input=>{
    const id=String(isSb?input.dataset.shotSelect:input.dataset.cvSelect);
    input.checked=$('cloudSelectPage').checked;
    if(input.checked)selSet.add(id);else selSet.delete(id);
  });
  syncCloudSelectionUi();
});
$('btnCloudBatchDelete')?.addEventListener('click',async()=>{
  if(state.cloudVault==='storyboard'){
    const ids=[...(state.storyboardSelection||[])];
    if(!ids.length)return toast('先勾选要删除的混剪素材');
    if(!confirm('确定批量删除已选的 '+ids.length+' 条混剪素材？来源原视频保留。'))return;
    const button=$('btnCloudBatchDelete');button.disabled=true;
    let okN=0;
    try{
      for(const id of ids){
        await api('/api/remix/clips/'+encodeURIComponent(id),{method:'DELETE'}).then(()=>{okN++;state.storyboardSelection.delete(id);}).catch(()=>{});
      }
      await refreshAll();
      toast('已批量删除 '+okN+' 条混剪素材');
    }finally{button.disabled=false;syncCloudSelectionUi();}
    return;
  }
  const ids=[...state.cloudSelection];if(!ids.length)return toast('先勾选要删除的素材');if(!confirm('将从云库移除 '+ids.length+' 条素材，并清理未被其他素材引用的本地缓存文件。继续？'))return;const button=$('btnCloudBatchDelete');button.disabled=true;try{const result=await api('/api/cloud/assets/batch-delete',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({ids,deleteLocalFile:true})});state.cloudSelection.clear();await refreshAll();toast('已删除 '+result.deletedCount+' 条，释放 '+result.freedMB+' MB');}catch(e){toast(e.message,6000);}finally{button.disabled=false;}
});
$('btnCloudBatchAudit')?.addEventListener('click',()=>{const ids=[...state.cloudSelection];if(!ids.length)return toast('先勾选要审核的素材');state.pendingAuditIds=ids;switchView('compliance');});
$('cloudSearch')?.addEventListener('input', () => { state.cloudPage = 1; renderCloudVault(); });
function setGlobalQianchuanAccount(accountId, { autoSyncIfEmpty = true } = {}) {
  state.cloudAccountId = accountId || 'all';
  localStorage.setItem('director.cloud.accountId', state.cloudAccountId);
  state.cloudSelection.clear();
  state.cloudPage = 1;
  if ($('globalQcAccount')) $('globalQcAccount').value = state.cloudAccountId;
  if ($('cloudAccountSelect')) $('cloudAccountSelect').value = state.cloudAccountId;
  ['remixSourceAccount', 'remixStorageAccount', 'postStorageAccount'].forEach((id) => {
    const el = $(id);
    if (el && state.cloudAccountId !== 'all' && [...el.options].some((o) => o.value === state.cloudAccountId)) {
      el.value = state.cloudAccountId;
    }
  });
  renderCloudVault();
  if (typeof checkGlobalQcStatus === 'function') checkGlobalQcStatus(false);
  if (typeof loadAnalytics === 'function') loadAnalytics();
  if (autoSyncIfEmpty && state.cloudAccountId && state.cloudAccountId !== 'all') {
    const hasLocal = (state.cloudAssets || []).some((x) => {
      const v = x.vault || (String(x.sourceKey || '').startsWith('upload:') ? 'local_uploads' : 'qianchuan');
      return v === 'qianchuan' && String(x.accountId || '') === String(state.cloudAccountId);
    });
    if (!hasLocal) {
      toast('已全局切换千川账号，正在自动抓取该账号素材…', 3500);
      syncQianchuanByPeriod(false);
    }
  }
}

async function checkGlobalQcStatus(showToast = false) {
  const pill = $('globalQcStatusPill');
  const btn = $('btnGlobalQcStatus');
  const role = $('globalQcRole')?.value || 'shop';
  const aid = state.cloudAccountId && state.cloudAccountId !== 'all' ? state.cloudAccountId : '';
  if (btn) btn.disabled = true;
  if (pill) { pill.textContent = '检测中…'; pill.className = 'badge blue'; }
  try {
    const res = await api('/api/cloud/qianchuan-status?' + new URLSearchParams({ role, accountId: aid }));
    if (pill) {
      if (res.loggedIn) {
        pill.textContent = '已登录';
        pill.className = 'badge ok';
      } else if (res.status === 'browser_off') {
        pill.textContent = '未启动';
        pill.className = 'badge warn';
      } else {
        pill.textContent = '未登录';
        pill.className = 'badge warn';
      }
      pill.title = res.message || '';
    }
    if (showToast) toast(res.message || (res.loggedIn ? '千川已登录' : '千川未登录'), 4500);
    return res;
  } catch (err) {
    if (pill) { pill.textContent = '检测失败'; pill.className = 'badge warn'; }
    if (showToast) toast(err.message, 4500);
    return null;
  } finally {
    if (btn) btn.disabled = false;
  }
}

$('globalQcRole')?.addEventListener('change', (e) => {
  localStorage.setItem('director.cloud.accountRole', e.target.value);
  renderCloudAccounts();
  setGlobalQianchuanAccount($('globalQcAccount')?.value || 'all', { autoSyncIfEmpty: false });
  toast('已切换登录类型：' + (e.target.value === 'talent' ? '达人账号' : '店铺账号') + '，已同步筛选千川户列表');
});
$('btnGlobalQcStatus')?.addEventListener('click', () => checkGlobalQcStatus(true));
$('globalQcAccount')?.addEventListener('change', (e) => setGlobalQianchuanAccount(e.target.value, { autoSyncIfEmpty: true }));
$('cloudAccountSelect')?.addEventListener('change', (e) => setGlobalQianchuanAccount(e.target.value, { autoSyncIfEmpty: true }));
$('btnGlobalQcLogin')?.addEventListener('click', async () => {
  const role = $('globalQcRole')?.value || 'shop';
  const roleLabel = role === 'talent' ? '达人账号' : '店铺账号';
  const aid = state.cloudAccountId && state.cloudAccountId !== 'all' ? state.cloudAccountId : '';
  try {
    const res = await api('/api/cloud/qianchuan-login', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ role, accountId: aid }) });
    toast(res.alreadyRunning ? `千川登录窗口已就绪（${roleLabel}），完成后点「🩺 检测登录态」或「🔍 筛选千川户」` : `已打开千川登录窗口（${roleLabel}），扫码登录后点「🔍 筛选千川户」即可`, 5500);
  } catch (err) { toast(err.message, 5000); }
});
$('btnGlobalQcDiscover')?.addEventListener('click', async () => {
  const btn = $('btnGlobalQcDiscover');
  const role = $('globalQcRole')?.value || 'shop';
  btn.disabled = true;
  const oldText = btn.textContent;
  btn.textContent = '筛选识别中…';
  try {
    const aid = state.cloudAccountId && state.cloudAccountId !== 'all' ? state.cloudAccountId : '';
    const res = await api('/api/cloud/discover-accounts', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ role, accountId: aid }) });
    await refreshAll();
    renderCloudAccounts();
    setGlobalQianchuanAccount($('globalQcAccount')?.value || 'all', { autoSyncIfEmpty: false });
    toast(`✅ ${res.message || ('已识别 ' + (res.discoveredCount || 0) + ' 个千川账户')}`, 5000);
  } catch (err) {
    toast(err.message, 6000);
  } finally {
    btn.disabled = false;
    btn.textContent = oldText;
  }
});
$('btnAddQcAccount')?.addEventListener('click', async () => {
  const id = prompt('请输入新的千川账户 ID（aavid，纯数字）：');
  if (!id || !id.trim()) return;
  const name = prompt('请输入该账户备注名称（如：太力旗舰店-直播）：') || '';
  const res = await api('/api/cloud/accounts', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ id: id.trim(), name: name.trim() }),
  });
  state.cloudAccountId = res.account.id;
  await refreshAll();
  toast(`已添加并切换到账户：${res.account.name}`);
});
$('cloudPeriod')?.addEventListener('change', (e) => {
  const isCustom = e.target.value === 'custom';
  if ($('cloudStartDate')) $('cloudStartDate').hidden = !isCustom;
  if ($('cloudEndDate')) $('cloudEndDate').hidden = !isCustom;
  if (!isCustom) syncQianchuanByPeriod(false);
});
$('btnToggleCloudFilters')?.addEventListener('click', () => {
  const d = $('cloudFilterDrawer');
  if (!d) return;
  d.hidden = !d.hidden;
  $('btnToggleCloudFilters').classList.toggle('accent', !d.hidden);
});
$('btnQianchuanLogin')?.addEventListener('click', async () => {
  const role = $('globalQcRole')?.value || 'shop';
  const aid = state.cloudAccountId && state.cloudAccountId !== 'all' ? state.cloudAccountId : '';
  try {
    const res = await api('/api/cloud/qianchuan-login', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ role, accountId: aid }) });
    toast(res.alreadyRunning ? '千川登录窗口已就绪，请在 Chrome 中扫码或切换账号' : '已打开千川登录窗口，登录后点「同步千川」即可');
  } catch (err) { toast(err.message); }
});
$('btnCloudPrimaryAction')?.addEventListener('click', () => {
  if (state.cloudVault === 'local_uploads') {
    $('cloudFileInput')?.click();
  } else {
    syncQianchuanByPeriod(true);
  }
});
$('btnSyncPeriod')?.addEventListener('click', () => syncQianchuanByPeriod(true));
['cloudThemeFilter', 'cloudAiFilter', 'cloudReviewFilter', 'cloudComplianceFilter', 'cloudMinCost', 'cloudMinRoi', 'cloudMin3s', 'cloudMin5s', 'cloudSortBy', 'cloudPageSize'].forEach((id) => $(id)?.addEventListener('change', () => { state.cloudPage = 1; renderCloudVault(); }));
$('btnCloudPrev')?.addEventListener('click', () => { if (state.cloudPage > 1) { state.cloudPage -= 1; renderCloudVault(); window.scrollTo({ top: 0, behavior: 'smooth' }); } });
$('btnCloudNext')?.addEventListener('click', () => { state.cloudPage += 1; renderCloudVault(); window.scrollTo({ top: 0, behavior: 'smooth' }); });
$('btnGoCloudCfg')?.addEventListener('click', () => switchView('api'));
$('btnCloudSync')?.addEventListener('click', async () => {
  const res = await api('/api/cloud/sync', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' });
  await refreshAll();
  toast(`已归档 ${res.added} 条新素材`);
});
$('btnCloudSyncQc')?.addEventListener('click', () => syncQianchuanByPeriod());
// ---------------- 电商主图与详情页 ----------------
state.ecomProjects = [];
state.currentEcomProject = null;
state.ecomWhiteImage = null;
state.ecomDetailImages = [];

async function uploadEcomImage(file, role) {
  const r = await fetch('/api/ecom-visual/upload', {
    method: 'POST',
    headers: { 'Content-Type': 'application/octet-stream', 'X-Filename': encodeURIComponent(file.name || 'product.png'), 'X-Role': role },
    body: file,
  });
  const d = await r.json();
  if (!r.ok) throw new Error(d.error || '上传失败');
  return d.image;
}
function renderEcomUploadHints() {
  const w = state.ecomWhiteImage, ds = state.ecomDetailImages || [];
  const wh = $('ecomWhiteHint'), dh = $('ecomDetailHint');
  if (wh) wh.innerHTML = w ? `✅ 白底图已就绪：<img class="ecom-thumb" src="${esc(w.url)}" alt="">${esc(w.filename)}` : '尚未上传白底图（必传）';
  if (dh) dh.innerHTML = ds.length ? `✅ 细节图 ${ds.length} 张：` + ds.map((x) => `<img class="ecom-thumb" src="${esc(x.url)}" alt="">`).join('') : '细节图可省略（上传后作为生图参考）';
}
$('ecomWhiteInput')?.addEventListener('change', async (e) => {
  const file = e.target.files?.[0]; e.target.value = '';
  if (!file) return;
  try { state.ecomWhiteImage = await uploadEcomImage(file, 'white'); renderEcomUploadHints(); toast('✅ 商品白底图已上传'); }
  catch (err) { toast('白底图上传失败：' + err.message, 6000); }
});
$('ecomDetailInput')?.addEventListener('change', async (e) => {
  const files = [...(e.target.files || [])]; e.target.value = '';
  if (!files.length) return;
  try {
    for (const f of files) {
      if ((state.ecomDetailImages || []).length >= 6) { toast('细节图最多 6 张', 4000); break; }
      state.ecomDetailImages.push(await uploadEcomImage(f, 'detail'));
    }
    renderEcomUploadHints(); toast('✅ 细节图已上传（可选参考）');
  } catch (err) { toast('细节图上传失败：' + err.message, 6000); }
});

async function loadEcomProjects() {
  try {
    const res = await api('/api/ecom-visual/projects');
    state.ecomProjects = res.items || [];
    renderEcomProjectList();
  } catch (_) {}
}

function renderEcomProjectList() {
  const box = $('ecomProjectList');
  if (!box) return;
  box.innerHTML = (state.ecomProjects || []).map((p) => `
    <div class="list-item ${state.currentEcomProject?.id === p.id ? 'active' : ''}" data-ecom-open="${esc(p.id)}">
      <b>${esc(p.title || p.id)}</b>
      <small class="muted">${esc((p.updatedAt || p.createdAt || '').slice(0, 16).replace('T', ' '))} · ${p.confirmed ? '已确认' : '待人工确认'}</small>
    </div>
  `).join('') || '<div class="muted" style="font-size:12px">暂无方案</div>';
  box.querySelectorAll('[data-ecom-open]').forEach((el) => el.addEventListener('click', () => {
    const found = (state.ecomProjects || []).find((x) => x.id === el.dataset.ecomOpen);
    if (found) { state.currentEcomProject = found; renderEcomWorkspace(); renderEcomProjectList(); }
  }));
}

function renderEcomWorkspace() {
  const p = state.currentEcomProject;
  if ($('ecomEmpty')) $('ecomEmpty').hidden = Boolean(p);
  if ($('ecomWorkspace')) $('ecomWorkspace').hidden = !p;
  if (!p) return;
  if ($('ecomTitle')) $('ecomTitle').textContent = p.title || '电商主图与详情页方案';
  if ($('ecomMeta')) $('ecomMeta').textContent = `平台：${p.platformName || p.platform} · 主图 ${(p.mainImages || []).length} 张（${p.aspectMain || '3:4'}）· 详情 ${(p.detailSections || []).length} 屏（${p.aspectDetail || '9:16'}）· ${p.confirmed ? '✅ 已确认' : '⏳ 待人工确认后生图'}`;
  if ($('ecomMainHeading')) $('ecomMainHeading').hidden = !(p.mainImages || []).length;
  if ($('ecomDetailHeading')) $('ecomDetailHeading').hidden = !(p.detailSections || []).length;
  const opt = p.optimizedProduct || {};
  if ($('ecomOptimizedBox')) {
    $('ecomOptimizedBox').innerHTML = `
      <div style="font-weight:600;margin-bottom:4px">✨ AI 优化后的产品信息（可直接修改确认）</div>
      <div class="form-grid" style="grid-template-columns:1fr 1fr;gap:8px">
        <label><span>优化短标题</span><input id="ecomOptName" class="input" value="${esc(opt.name || '')}"></label>
        <label><span>核心定位</span><input id="ecomOptPos" class="input" value="${esc(opt.positioning || '')}"></label>
        <label class="full"><span>提炼卖点（用中文顿号「、」分隔）</span><input id="ecomOptPts" class="input" value="${esc((opt.coreSellingPoints || []).join('、'))}"></label>
      </div>
      ${opt.complianceNote ? `<div class="muted" style="font-size:11.5px;margin-top:6px">🛡️ 平台合规提示：${esc(opt.complianceNote)}</div>` : ''}
    `;
  }
  const renderSlotCards = (rows, kind) => (rows || []).map((r) => `
    <article class="card" style="padding:10px;display:flex;flex-direction:column;gap:6px">
      <div class="row-gap" style="justify-content:space-between">
        <b>${esc(r.role || r.sectionTitle || ('#' + r.index))}</b>
        <span class="badge ${r.imageUrl ? 'ok' : ''}">${r.imageUrl ? '已生图' : '待生图'}</span>
      </div>
      ${r.imageUrl ? `<div class="media-frame"><img src="${esc(r.imageUrl)}" alt="" style="width:100%;height:100%;object-fit:cover"></div>` : ''}
      ${kind === 'main'
        ? `<input class="input" data-ecom-field="headline" data-kind="main" data-idx="${r.index}" placeholder="主图大标题" value="${esc(r.headline || '')}"><input class="input" data-ecom-field="subline" data-kind="main" data-idx="${r.index}" placeholder="卖点副标" value="${esc(r.subline || '')}">`
        : `<textarea class="textarea" rows="2" data-ecom-field="copy" data-kind="detail" data-idx="${r.index}" placeholder="本屏文案">${esc(r.copy || '')}</textarea>`
      }
      <textarea class="textarea" rows="3" data-ecom-field="visualPrompt" data-kind="${kind}" data-idx="${r.index}" placeholder="生图提示词">${esc(r.visualPrompt || '')}</textarea>
      <div class="row-gap">
        <button type="button" class="btn small primary" data-ecom-gen="${kind}" data-idx="${r.index}">🎨 ${r.imageUrl ? '重新生图' : '确认并生图'}</button>
        ${r.imageUrl ? `<a class="btn small" download href="${esc(r.imageUrl)}">⬇️ 下载</a>` : ''}
      </div>
    </article>
  `).join('');
  if ($('ecomMainGrid')) $('ecomMainGrid').innerHTML = renderSlotCards(p.mainImages, 'main');
  if ($('ecomDetailGrid')) $('ecomDetailGrid').innerHTML = renderSlotCards(p.detailSections, 'detail');
  document.querySelectorAll('[data-ecom-gen]').forEach((b) => b.addEventListener('click', async () => {
    const kind = b.dataset.ecomGen, idx = Number(b.dataset.idx);
    const promptEl = document.querySelector(`[data-ecom-field="visualPrompt"][data-kind="${kind}"][data-idx="${idx}"]`);
    b.disabled = true; b.textContent = '⏳ 生图中…';
    try {
      const res = await api('/api/ecom-visual/generate-image', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ projectId: p.id, kind, index: idx, prompt: promptEl?.value || '' }),
      });
      state.currentEcomProject = res.project;
      await loadEcomProjects();
      renderEcomWorkspace();
      toast(`✅ 已生成 ${kind === 'main' ? '主图' : '详情第'} #${idx}`);
    } catch (err) { toast(err.message, 6000); b.disabled = false; b.textContent = '🎨 重新生图'; }
  }));
}

$('btnEcomApiCfg')?.addEventListener('click', () => switchView('api'));
$('btnEcomPlan')?.addEventListener('click', async () => {
  if (!state.ecomWhiteImage?.url) return toast('请先上传商品白底图（必传）', 5000);
  const productName = $('ecomProductName')?.value.trim() || '';
  if (!productName) return toast('请先填写产品名称', 5000);
  const btn = $('btnEcomPlan');
  btn.disabled = true; btn.textContent = '⏳ AI 优化产品信息并策划中…';
  try {
    const res = await api('/api/ecom-visual/plan', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        platform: $('ecomPlatform')?.value || 'douyin',
        whiteImageUrl: state.ecomWhiteImage.url,
        detailImageUrls: (state.ecomDetailImages || []).map((x) => x.url),
        genType: $('ecomGenType')?.value || 'both',
        mainCount: Number($('ecomMainCount')?.value || 5),
        detailCount: Number($('ecomDetailCount')?.value || 6),
        size: $('ecomSize')?.value || 'auto',
        productName,
        sellingPoints: $('ecomSellingPoints')?.value.trim() || '',
        specs: $('ecomSpecs')?.value.trim() || '',
        audience: $('ecomAudience')?.value.trim() || '',
        pricePromo: $('ecomPricePromo')?.value.trim() || '',
        extraNote: $('ecomExtraNote')?.value.trim() || '',
      }),
    });
    state.currentEcomProject = res.item;
    await loadEcomProjects();
    renderEcomWorkspace();
    toast(`✅ AI 已优化卖点并生成 ${(res.item.mainImages || []).length} 张主图 + ${(res.item.detailSections || []).length} 屏详情（${res.item.aspectMain} / ${res.item.aspectDetail}），请人工确认后生图`, 5500);
  } catch (err) { toast(err.message, 6000); }
  finally { btn.disabled = false; btn.textContent = '✨ AI 优化卖点并生成方案'; }
});
$('btnEcomConfirmSave')?.addEventListener('click', async () => {
  const p = state.currentEcomProject; if (!p) return;
  const opt = {
    ...(p.optimizedProduct || {}),
    name: $('ecomOptName')?.value.trim() || '',
    positioning: $('ecomOptPos')?.value.trim() || '',
    coreSellingPoints: ($('ecomOptPts')?.value || '').split(/[、,，\n]+/).map((s) => s.trim()).filter(Boolean),
  };
  const collect = (rows, kind) => (rows || []).map((r) => {
    const next = { ...r };
    document.querySelectorAll(`[data-kind="${kind}"][data-idx="${r.index}"]`).forEach((el) => {
      if (el.dataset.ecomField) next[el.dataset.ecomField] = el.value;
    });
    return next;
  });
  try {
    const res = await api('/api/ecom-visual/projects/' + encodeURIComponent(p.id), {
      method: 'PUT', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ optimizedProduct: opt, mainImages: collect(p.mainImages, 'main'), detailSections: collect(p.detailSections, 'detail'), confirmed: true }),
    });
    state.currentEcomProject = res.item;
    await loadEcomProjects();
    renderEcomWorkspace();
    toast('✅ 人工修改已保存并确认，现在可以生图了');
  } catch (err) { toast(err.message, 5000); }
});
$('btnEcomGenAll')?.addEventListener('click', async () => {
  const p = state.currentEcomProject; if (!p) return;
  const btn = $('btnEcomGenAll'); btn.disabled = true; btn.textContent = '⏳ 批量生图中…';
  try {
    for (const m of (p.mainImages || [])) {
      const res = await api('/api/ecom-visual/generate-image', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ projectId: p.id, kind: 'main', index: m.index }) });
      state.currentEcomProject = res.project; renderEcomWorkspace();
    }
    for (const d of (p.detailSections || [])) {
      const res = await api('/api/ecom-visual/generate-image', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ projectId: p.id, kind: 'detail', index: d.index }) });
      state.currentEcomProject = res.project; renderEcomWorkspace();
    }
    toast('✅ 主图与详情页批量生图完成');
  } catch (err) { toast(err.message, 6000); }
  finally { btn.disabled = false; btn.textContent = '🚀 一键批量生图'; }
});

$('btnEcomStitchDetail')?.addEventListener('click', async () => {
  const p = state.currentEcomProject; if (!p) return;
  const btn = $('btnEcomStitchDetail'); btn.disabled = true; btn.textContent = '⏳ 拼接中…';
  try {
    const res = await api('/api/ecom-visual/stitch-detail', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ projectId: p.id }) });
    state.currentEcomProject = res.project;
    renderEcomWorkspace();
    const a = document.createElement('a'); a.href = res.imageUrl; a.download = (p.title || 'detail_long') + '_长图.png'; a.click();
    toast(`✅ 已将 ${res.count} 屏详情图拼接为移动端长图并开始下载`);
  } catch (err) { toast(err.message, 6000); }
  finally { btn.disabled = false; btn.textContent = '📱 拼接详情长图'; }
});
$('btnDedupZip')?.addEventListener('click', async () => {
  const names = (state.dedupLastItems || []).map((x) => x.filename).filter(Boolean);
  if (!names.length) return toast('暂无可打包的去重成片');
  const btn = $('btnDedupZip'); btn.disabled = true; btn.textContent = '📦 打包中…';
  try {
    const r = await fetch('/api/media-tools/zip', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ filenames: names }) });
    if (!r.ok) throw new Error('打包失败');
    const blob = await r.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a'); a.href = url; a.download = 'dedup_outputs.zip'; a.click();
    setTimeout(() => URL.revokeObjectURL(url), 5000);
    toast(`✅ 已打包下载 ${names.length} 份成片 ZIP`);
  } catch (err) { toast(err.message, 5000); }
  finally { btn.disabled = false; btn.textContent = '📦 打包下载 ZIP'; }
});
$('btnAnalyticsExportReport')?.addEventListener('click', () => {
  const d = state.analyticsData;
  if (!d || !(d.templates || []).length) return toast('当前暂无可导出的 Top 3 爆款模板数据');
  const lines = [
    `# 爆款模板复盘周报（${new Date().toISOString().slice(0, 10)}）`,
    '',
    `- 统计周期：${d.period || '30d'}`,
    `- 我的素材库：${d.counts?.cloudAssets ?? 0} 条（有消耗 ${d.counts?.paidAssets ?? 0} 条，平均 ROI ${d.counts?.roiAvg ?? '—'}）`,
    `- 统计口径：${d.formula || ''}`,
    '',
    '## Top 3 高消耗爆款模板',
    '',
  ];
  (d.templates || []).forEach((t, i) => {
    lines.push(`### Top ${t.rank || i + 1}：${t.formula}（${t.roiStatus || '爆款模板'}）`);
    lines.push(`- 平均消耗：¥${t.costAvg ?? '—'} | 最高消耗：¥${t.costMax ?? '—'} | 有消耗样本：${t.paidSamples ?? t.samples} 条 | 均 ROI：${t.roiAvg ?? '—'}`);
    if ((t.topAssets || []).length) {
      lines.push('- 代表高消耗素材：');
      t.topAssets.forEach((a) => lines.push(`  - ${a.title}（消耗 ¥${a.qcCost}${a.qcRoi != null ? ' · ROI ' + a.qcRoi : ''}）`));
    }
    lines.push('');
  });
  downloadMd(lines.join('\n'), `爆款模板复盘周报_${new Date().toISOString().slice(0, 10)}.md`);
  toast('✅ 已导出爆款模板复盘周报（Markdown）');
});

// ---------------- 主题切换（清爽白 / 温暖风 / 暗色风）+ 极简/专业双模式 ----------------
function applyUiTheme(theme) {
  const t = ['light', 'warm', 'dark'].includes(theme) ? theme : 'light';
  document.documentElement.setAttribute('data-theme', t);
  localStorage.setItem('director.ui.theme', t);
  if ($('globalThemeSelect')) $('globalThemeSelect').value = t;
}
function applyUiMode(mode, { navigateHome = false } = {}) {
  const m = mode === 'simple' ? 'simple' : 'pro';
  document.documentElement.setAttribute('data-ui-mode', m);
  localStorage.setItem('director.ui.mode', m);
  const btn = $('btnUiModeToggle');
  if (btn) btn.textContent = m === 'simple' ? '🛠️ 切专业模式' : '✨ 切极简模式';
  const activeNav = document.querySelector('.nav-item.active');
  if (m === 'simple' && (navigateHome || activeNav?.dataset.proOnly === '1')) switchView('home');
  else if (activeNav?.dataset.view) switchView(activeNav.dataset.view);
}
applyUiTheme(localStorage.getItem('director.ui.theme') || 'light');
applyUiMode(localStorage.getItem('director.ui.mode') || 'pro', { navigateHome: true });
$('globalThemeSelect')?.addEventListener('change', (e) => {
  applyUiTheme(e.target.value);
  const labels = { light: '☀️ 清爽白', warm: '🌅 温暖创作风', dark: '🌙 暗色专业风' };
  toast('已切换主题：' + (labels[e.target.value] || e.target.value));
});
$('btnUiModeToggle')?.addEventListener('click', () => {
  const cur = document.documentElement.getAttribute('data-ui-mode') || 'pro';
  const next = cur === 'simple' ? 'pro' : 'simple';
  applyUiMode(next, { navigateHome: next === 'simple' });
  toast(next === 'simple' ? '✨ 已切换到极简模式（7 大场景总览）' : '🛠️ 已切换到专业模式（完整 15 板块）');
});
document.querySelectorAll('#view-home [data-go-view]').forEach((card) => {
  card.addEventListener('click', () => switchView(card.dataset.goView));
});
document.querySelectorAll('#mainNav [data-toggle-stage]').forEach((btn) => {
  btn.addEventListener('click', () => {
    const stage = btn.closest('.nav-stage');
    if (stage) stage.classList.toggle('collapsed');
  });
});

// ---------------- 10. 去重与去水印（支持批量多视频 + 首帧可视化拖拽框选水印） ----------------
state.dedupUploads = [];
state.dedupBoxes = [];

function redrawDedupBoxes(draftBox = null) {
  const canvas = $('dedupFrameCanvas'), img = $('dedupFrameImg');
  if (!canvas || !img) return;
  const rect = img.getBoundingClientRect();
  if (rect.width <= 0 || rect.height <= 0) return;
  canvas.width = Math.round(rect.width);
  canvas.height = Math.round(rect.height);
  const ctx = canvas.getContext('2d');
  ctx.clearRect(0, 0, canvas.width, canvas.height);
  const all = draftBox ? [...state.dedupBoxes, draftBox] : state.dedupBoxes;
  all.forEach((b, idx) => {
    const x = b.x * canvas.width, y = b.y * canvas.height, w = b.w * canvas.width, h = b.h * canvas.height;
    ctx.fillStyle = 'rgba(239, 68, 68, 0.22)';
    ctx.strokeStyle = '#ef4444';
    ctx.lineWidth = 2;
    ctx.fillRect(x, y, w, h);
    ctx.strokeRect(x, y, w, h);
    ctx.fillStyle = '#ef4444';
    ctx.font = 'bold 11px sans-serif';
    ctx.fillText('#' + (idx + 1), x + 4, y + 13);
  });
  const listEl = $('dedupBoxList');
  if (listEl) {
    listEl.textContent = state.dedupBoxes.length
      ? `已框选 ${state.dedupBoxes.length} 处水印：` + state.dedupBoxes.map((b, i) => `#${i + 1}(${Math.round(b.x * 100)}%,${Math.round(b.y * 100)}%,${Math.round(b.w * 100)}%×${Math.round(b.h * 100)}%)`).join(' · ')
      : '暂未框选区域（可直接拖拽画红框，支持多框）';
  }
}

async function loadDedupPreviewFrame(payload) {
  const wrap = $('dedupFrameWrap'), img = $('dedupFrameImg');
  if (!wrap || !img) return;
  try {
    const res = await api('/api/media-tools/preview-frame', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload) });
    if (res?.image) {
      img.onload = () => redrawDedupBoxes();
      img.src = res.image;
      wrap.style.display = 'block';
    }
  } catch (_) {}
}

(() => {
  const canvas = $('dedupFrameCanvas');
  if (!canvas) return;
  let dragging = false, sx = 0, sy = 0;
  const relPos = (ev) => {
    const r = canvas.getBoundingClientRect();
    return { x: Math.max(0, Math.min(1, (ev.clientX - r.left) / Math.max(1, r.width))), y: Math.max(0, Math.min(1, (ev.clientY - r.top) / Math.max(1, r.height))) };
  };
  canvas.addEventListener('mousedown', (ev) => { const p = relPos(ev); dragging = true; sx = p.x; sy = p.y; });
  canvas.addEventListener('mousemove', (ev) => {
    if (!dragging) return;
    const p = relPos(ev);
    redrawDedupBoxes({ x: Math.min(sx, p.x), y: Math.min(sy, p.y), w: Math.abs(p.x - sx), h: Math.abs(p.y - sy) });
  });
  const finish = (ev) => {
    if (!dragging) return;
    dragging = false;
    const p = relPos(ev);
    const w = Math.abs(p.x - sx), h = Math.abs(p.y - sy);
    if (w >= 0.02 && h >= 0.02) state.dedupBoxes.push({ x: Math.min(sx, p.x), y: Math.min(sy, p.y), w, h });
    redrawDedupBoxes();
  };
  canvas.addEventListener('mouseup', finish);
  canvas.addEventListener('mouseleave', finish);
})();
$('btnDedupClearBoxes')?.addEventListener('click', () => { state.dedupBoxes = []; redrawDedupBoxes(); });

function renderDedupAssetOptions() {
  const sel = $('dedupAssetSelect');
  if (!sel) return;
  const selected = new Set([...sel.selectedOptions].map((o) => o.value));
  const all = [...(state.cloudAssets || []), ...(state.remixClips || [])].filter((x) => (x.mediaKind || x.kind || 'video') === 'video' && x.id);
  const unique = [...new Map(all.map((x) => [String(x.id), x])).values()];
  sel.innerHTML = unique.map((x) => {
    const src = x.vault === 'local_uploads' ? '本地库' : (x.vault === 'qianchuan' ? (x.accountName || '千川库').slice(0, 12) : '混剪库');
    return `<option value="${esc(x.id)}" ${selected.has(String(x.id)) ? 'selected' : ''}>[${esc(src)}] ${esc((x.title || x.id).slice(0, 36))}</option>`;
  }).join('');
}
$('dedupAssetSelect')?.addEventListener('change', () => {
  const chosen = [...($('dedupAssetSelect')?.selectedOptions || [])].map((o) => o.value).filter(Boolean);
  if (chosen.length) {
    if ($('dedupUploadHint')) $('dedupUploadHint').textContent = `已选 ${chosen.length} 条素材库视频（可在下方画面框选水印）`;
    loadDedupPreviewFrame({ assetId: chosen[0] });
  }
});
$('dedupFileInput')?.addEventListener('change', async (e) => {
  const files = [...(e.target.files || [])];
  if (!files.length) return;
  const hint = $('dedupUploadHint');
  state.dedupUploads = [];
  for (let i = 0; i < files.length; i++) {
    const f = files[i];
    if (hint) hint.textContent = `正在上传 ${i + 1}/${files.length}：${f.name}…`;
    try {
      const r = await fetch('/api/media-tools/upload', {
        method: 'POST',
        headers: { 'Content-Type': 'application/octet-stream', 'X-Filename': encodeURIComponent(f.name) },
        body: f,
      });
      const d = await r.json();
      if (!r.ok) throw new Error(d.error || '上传失败');
      state.dedupUploads.push(d);
    } catch (err) {
      toast(`${f.name} 上传失败：${err.message}`, 5000);
    }
  }
  if (state.dedupUploads.length) {
    if (hint) hint.textContent = `✅ 已就绪 ${state.dedupUploads.length} 条本地视频（可在下方画面拖拽框选水印）`;
    loadDedupPreviewFrame({ uploadFilename: state.dedupUploads[0].filename });
  }
});
$('btnRunDedup')?.addEventListener('click', async () => {
  const assetIds = [...($('dedupAssetSelect')?.selectedOptions || [])].map((o) => o.value).filter(Boolean);
  const uploadFilenames = (state.dedupUploads || []).map((x) => x.filename);
  if (!uploadFilenames.length && !assetIds.length) return toast('请先上传本地视频，或从素材库选择至少一条视频');
  const btn = $('btnRunDedup');
  const statusEl = $('dedupStatus');
  const grid = $('dedupResults');
  const customRegions = [...(state.dedupBoxes || [])];
  const wx = Number($('dedupWmX')?.value || 0), wy = Number($('dedupWmY')?.value || 0), ww = Number($('dedupWmW')?.value || 0), wh = Number($('dedupWmH')?.value || 0);
  if (ww > 0 && wh > 0) customRegions.push({ x: wx, y: wy, w: ww, h: wh });
  btn.disabled = true; btn.textContent = '⏳ FFmpeg 批量处理中…';
  if (statusEl) statusEl.textContent = `正在处理 ${uploadFilenames.length + assetIds.length} 条视频，请稍候…`;
  try {
    const originalNames = {};
    (state.dedupUploads || []).forEach((x) => { originalNames[x.filename] = x.originalName; });
    const res = await api('/api/media-tools/process', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        uploadFilenames,
        originalNames,
        assetIds,
        dedupLevel: $('dedupLevel')?.value || 'standard',
        copies: Number($('dedupCopies')?.value || 1),
        mirror: Boolean($('dedupMirror')?.checked),
        watermarkPreset: $('dedupWmPreset')?.value || 'none',
        watermarkMode: $('dedupWmMode')?.value || 'delogo',
        customRegions,
      }),
    });
    state.dedupLastItems = res.items || [];
    if ($('btnDedupZip')) $('btnDedupZip').hidden = !state.dedupLastItems.length;
    if (statusEl) statusEl.textContent = `✅ 已处理 ${res.sourceCount || 1} 条原片，共生成 ${res.count} 份独立指纹视频（请人工预览筛选后下载或入库）`;
    if (grid) {
      grid.innerHTML = (res.items || []).map((it) => `
        <article class="card" style="padding:12px;display:flex;flex-direction:column;gap:8px">
          <div class="row-gap" style="justify-content:space-between">
            <b>${esc(it.title)}</b>
            <span class="badge ok">${it.md5Changed ? '新指纹 ✓' : '已处理'}</span>
          </div>
          <div class="media-frame"><video controls preload="none" src="${esc(it.url)}"></video></div>
          <div class="muted" style="font-size:11.5px">时长 ${it.duration}s · ${it.sizeMB} MB · MD5: <code>${esc(it.newMd5.slice(0, 12))}…</code></div>
          <div class="muted" style="font-size:11px">${esc((it.applied || []).join(' · '))}</div>
          <div class="row-gap" style="flex-wrap:wrap">
            <a class="btn small" download href="${esc(it.url)}">⬇️ 下载 MP4</a>
            <button class="btn small primary" type="button" data-dedup-save="${esc(it.filename)}" data-dedup-title="${esc(it.title)}">📁 存入本地上传库</button>
          </div>
        </article>
      `).join('');
      grid.querySelectorAll('[data-dedup-save]').forEach((b) => b.addEventListener('click', async () => {
        b.disabled = true;
        try {
          await api('/api/media-tools/save-local', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ filename: b.dataset.dedupSave, title: b.dataset.dedupTitle }) });
          b.textContent = '✅ 已存入本地库';
          await refreshAll();
          toast('已存入「本地上传库」并自动完成合规检验');
        } catch (err) { toast(err.message, 5000); b.disabled = false; }
      }));
    }
    toast(`✅ 已生成 ${res.count} 份去重/去水印视频`);
  } catch (err) {
    if (statusEl) statusEl.textContent = '❌ 处理失败：' + err.message;
    toast(err.message, 6000);
  } finally {
    btn.disabled = false; btn.textContent = '🪄 开始去重 / 去水印';
  }
});

$('btnCloudAutoTagAll')?.addEventListener('click', async () => {
  const btn = $('btnCloudAutoTagAll');
  btn.disabled = true; btn.textContent = 'AI 批量识别打标中…';
  try {
    const res = await api('/api/cloud/auto-tag-all', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ vault: state.cloudVault || 'qianchuan' }) });
    await refreshAll();
    toast(`✨ 已完成 ${res.tagged}/${res.total} 条素材的标题识别与自动打标`);
  } catch (err) {
    const msg = `拆解失败：${err.message || '未知错误'}`;
    toast('❌ ' + msg, 6000);
    const box = $('rpViralBox');
    if (box) {
      box.innerHTML = `<div class="api-test-box" style="border-color:#ef4444;color:#b91c1c;background:#fef2f2"><b>❌ ${esc(msg)}</b><div class="muted" style="margin-top:4px">拆解未成功，已阻止写入分镜池或其他板块，请检查 API 配置或素材后重试。</div></div>`;
    }
  }
  finally { btn.disabled = false; btn.textContent = '✨ AI 识别标题与打标'; }
});
$('btnCloudReclassifyFirstShot')?.addEventListener('click', async () => {
  const btn = $('btnCloudReclassifyFirstShot'); btn.disabled = true; btn.textContent = '正在排队…';
  try {
    const res = await api('/api/cloud/reclassify-first-shot', {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({vault:state.cloudVault||'all',accountId:state.cloudAccountId==='all'?'':state.cloudAccountId})});
    toast(`已排队 ${res.queued}/${res.scanned} 条视频；手动锁定类型已保留`,6000); await refreshAll();
  } catch(err) { toast(err.message,6000); }
  finally { btn.disabled = false; btn.textContent = '🎬 按首镜类型重算'; }
});
$('btnCloudUpload')?.addEventListener('click', () => $('cloudFileInput')?.click());
$('cloudFileInput')?.addEventListener('change', async (e) => {
  const files = [...(e.target.files || [])];
  if (!files.length) return;
  const singleTitle = files.length === 1
    ? prompt('给这条上传素材起个一眼看懂的标题（留空则用原文件名）：', files[0].name.replace(/\.[^.]+$/, ''))
    : '';
  if (files.length === 1 && singleTitle === null) { e.target.value = ''; return; }
  const btn = $('btnCloudPrimaryAction');
  if (btn) btn.disabled = true;
  let okCount = 0;
  let failCount = 0;
  try {
    for (let i = 0; i < files.length; i++) {
      const f = files[i];
      if (btn) btn.textContent = `⬆️ 上传中 ${i + 1}/${files.length}…`;
      try {
        const r = await fetch('/api/cloud/upload', { method: 'POST', headers: { 'Content-Type': 'application/octet-stream', 'X-Filename': encodeURIComponent(f.name) }, body: f });
        const d = await r.json();
        if (!r.ok) throw new Error(d.error || '上传失败');
        const finalTitle = files.length === 1 ? (singleTitle || '').trim() : '';
        if (finalTitle && d.item?.id && finalTitle !== d.item.title) {
          await api(`/api/cloud/assets/${encodeURIComponent(d.item.id)}`, {
            method: 'PUT', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ title: finalTitle }),
          }).catch(() => {});
        }
        okCount += 1;
      } catch (err) {
        failCount += 1;
      }
    }
    state.cloudVault = 'local_uploads';
    state.cloudPage = 1;
    await refreshAll();
    toast(files.length > 1 ? `✅ 批量上传完成：成功 ${okCount} 条${failCount ? '，失败 ' + failCount + ' 条' : ''}` : `✅ 已上传到「📁 本地上传库」`);
  } finally {
    e.target.value = '';
    if (btn) btn.disabled = false;
    renderCloudVault();
  }
});
$('btnSaveCloudCfg')?.addEventListener('click', async () => {
  const payload = {
    cloudProvider: $('cloudPresetBar')?.dataset.selectedProvider || 'local_vault',
    cloudEndpoint: $('cloudEndpoint').value.trim(),
    cloudBucket: $('cloudBucket').value.trim(),
    cloudRegion: $('cloudRegion').value.trim()||'auto',
    cloudPathStyle: $('cloudPathStyle').checked,
    autoCleanLocal: $('autoCleanLocal').checked,
    cloudPublicBaseUrl: $('cloudPublicBaseUrl').value.trim(),
  };
  if ($('cloudAccessKey').value.trim()) payload.cloudAccessKey = $('cloudAccessKey').value.trim();
  if ($('cloudSecretKey').value.trim()) payload.cloudSecretKey = $('cloudSecretKey').value.trim();
  await api('/api/settings', { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload) });
  await refreshAll();
  toast('云端对象存储配置已保存');
});
$('btnClearCloudKey')?.addEventListener('click', async () => {
  if (!confirm('确定清空云端对象存储 Key？')) return;
  await api('/api/settings', { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ clearCloudKey: true }) });
  await refreshAll();
  toast('已清空云端存储 Key');
});

canvasStudio = initCanvasStudio({
  state,
  api,
  toast,
  esc,
  getSelectedSource: getSelectedStudioSourceData,
  refreshAll,
});
bindPromoCard(document.getElementById('view-studio'));
refreshAll();

// Real-data discovery and transparent template metrics.
function metric(value, digits=2) { return value == null || value === '' ? '—' : Number(value).toFixed(digits); }
function openRadarPreviewModal(item) {
  const modal = $('radarPreviewModal'), video = $('radarPreviewVideo'), titleEl = $('radarPreviewTitle');
  if (!modal || !video) return;
  const src = item?.videoUrl || '';
  if (!src) return toast('该素材缺少可播放的视频地址，请先点「⋯ 更多 → 🔗 补充视频直链」');
  const proxySrc = '/api/media-source/' + encodeURIComponent(item.id);
  if (titleEl) titleEl.textContent = item.title || item.id || '视频预览';
  video.dataset.proxied = '';
  video.onerror = () => {
    if (!video.dataset.proxied) { video.dataset.proxied = '1'; video.src = proxySrc; video.load(); }
  };
  video.poster = item.thumbUrl || item.coverUrl || ('/api/media-thumb/' + encodeURIComponent(item.id));
  video.src = src;
  modal.hidden = false;
  video.play().catch(() => {});
}
function closeRadarPreviewModal() {
  const modal = $('radarPreviewModal'), video = $('radarPreviewVideo');
  if (!modal || !video) return;
  video.pause();
  video.removeAttribute('src');
  video.load();
  modal.hidden = true;
}
$('btnRadarPreviewClose')?.addEventListener('click', closeRadarPreviewModal);
$('radarPreviewModal')?.addEventListener('click', (e) => { if (e.target === $('radarPreviewModal')) closeRadarPreviewModal(); });

function renderRadar(){
  const wrap=$('radarRows'); if(!wrap)return;
  state.radarSelected = state.radarSelected || new Set();
  const distinctCnt = state.radarStatus?.distinctAccountCount ?? 0;
  $('radarStatus').textContent=(state.radarStatus?.message||'当前支持抖音 / 千川 / 考古加 / 蝉妈妈抓拍与免登录抖音公开热榜。')+' · 共 '+(state.radarStatus?.total||0)+' 条 · 当前覆盖 '+distinctCnt+' 个不同账号（达爆款要求 '+(state.radarStatus?.viralCount||0)+' 条）';
  wrap.innerHTML=state.radarItems.map((x,i)=>{
    const viralTag=x.isViral?'<span class="badge ok">🔥 爆款</span>':'<span class="badge">'+(esc((x.viralReasons||[])[0]||'未达标'))+'</span>';
    const reasonText=(x.viralReasons||[]).join(' · ');
    const hasCost = x.qcCost != null && Number(x.qcCost) > 0;
    const rawP3 = x.qcPlay3s ?? x.play3sRate;
    const p3Pct = rawP3 != null && rawP3 !== '' ? (Number(rawP3) <= 1 ? Number(rawP3) * 100 : Number(rawP3)) : null;
    const rate3s = p3Pct != null ? metric(p3Pct, 1) + '%' : (x.duration != null ? metric(x.duration, 1) + 's' : '—');
    const metricPairs = hasCost
      ? [
          ['💰 消耗', Number(x.qcCost).toLocaleString()],
          ['👍 点赞', x.diggCount != null ? Number(x.diggCount).toLocaleString() : '—'],
          ['⭐ 收藏', x.collectCount != null ? Number(x.collectCount).toLocaleString() : '—'],
          [p3Pct != null ? '⚡ 3s完播' : '💬 评论', p3Pct != null ? rate3s : (x.commentCount != null ? Number(x.commentCount).toLocaleString() : '—')],
        ]
      : [
          ['👍 点赞', x.diggCount != null ? Number(x.diggCount).toLocaleString() : '—'],
          ['💬 评论', x.commentCount != null ? Number(x.commentCount).toLocaleString() : '—'],
          ['⭐ 收藏', x.collectCount != null ? Number(x.collectCount).toLocaleString() : '—'],
          [p3Pct != null ? '⚡ 3s完播' : '⏱️ 时长', rate3s],
        ];
    const metricsGrid = metricPairs.map(([k, v]) => `<div><span>${k}</span><b>${v}</b></div>`).join('');
    const hasVideo = Boolean(String(x.videoUrl || '').trim());
    const coverSrc = x.thumbUrl || x.coverUrl || (hasVideo ? '/api/media-thumb/' + encodeURIComponent(x.id) : '');
    const mediaHtml = (coverSrc
      ? '<img loading="lazy" src="'+esc(coverSrc)+'" alt="素材封面" onerror="this.style.display=\'none\'">'
      : '<span class="muted" style="font-size:11px">暂无封面</span>')
      + (hasVideo ? '<button type="button" class="radar-thumb-play" data-radar-preview="'+i+'" title="点击弹窗预览视频">▶</button>' : '');
    const noVideoAttr = hasVideo ? '' : ' disabled title="缺少视频地址，请先点「⋯ 更多 → 🔗 补充视频直链」"';
    const inLibAttr = x.alreadyInLibrary ? ' disabled' : noVideoAttr;
    const inTopicAttr = x.alreadyInTopics ? ' disabled' : '';
    const pubDate = String(x.publishedAt || x.observedAt || x.importedAt || x.createdAt || '').slice(0, 10);
    const authorLabel = String(x.accountName || x.author || '').trim();
    return '<article class="card radar-card-b"><div class="radar-b-top"><div class="radar-b-thumb">'+mediaHtml+'</div><div class="radar-b-info"><div class="radar-b-head"><label class="chk" style="display:flex;align-items:center;gap:5px;min-width:0;flex:1"><input type="checkbox" data-radar-select="'+esc(x.id)+'" '+(state.radarSelected.has(String(x.id))?'checked':'')+'><b class="radar-b-title" title="'+esc(x.title||x.id)+'">#'+(i+1)+' '+esc(x.title||x.id)+'</b></label></div><div class="row-gap" style="gap:4px;flex-wrap:wrap;margin:4px 0">'+viralTag+(authorLabel?'<span class="badge" title="账号：'+esc(authorLabel)+'">👤 '+esc(authorLabel.slice(0,14))+'</span>':'')+'<span class="badge '+(x.alreadyInLibrary?'':'blue')+'">'+(x.alreadyInLibrary?'库内已有':'🆕 新')+'</span>'+(pubDate?'<span class="muted" style="font-size:11px">📅 '+esc(pubDate)+'</span>':'')+'<span class="muted" style="font-size:11px">'+esc(x.dataSource||x.platform)+'</span></div><div class="cloud-metrics-4">'+metricsGrid+'</div></div></div>'+(reasonText?'<div class="muted ellipsis" style="font-size:11px" title="'+esc(reasonText)+'">'+esc(reasonText)+'</div>':'')+'<div class="radar-b-acts"><button class="btn small primary" data-radar="analyze" data-index="'+i+'"'+noVideoAttr+'>🎬 拆解</button><button class="btn small" data-radar="add-topic" data-index="'+i+'"'+inTopicAttr+'>'+(x.alreadyInTopics?'★ 已存爆点':'★ 存爆点')+'</button><details class="more-menu"><summary class="btn small">⋯ 更多</summary><div class="more-menu-panel"><button class="btn small" data-radar="upgrade" data-index="'+i+'"'+noVideoAttr+'>🚀 升级脚本</button><button class="btn small" data-radar="add-cloud" data-index="'+i+'"'+inLibAttr+'>'+(x.alreadyInLibrary?'✅ 已入库':'📥 加素材库')+'</button><button class="btn small" data-radar="dedup" data-index="'+i+'"'+noVideoAttr+'>🪄 去重与去水印</button><button class="btn small" data-radar="supplement" data-index="'+i+'">🔗 补充视频直链</button><button class="btn small danger ghost" data-radar="delete" data-index="'+i+'">🗑️ 删除</button></div></details></div></article>';
  }).join('')||'<div class="empty-box">暂无符合条件的素材。可调整上方「类目 / 品类词 / 发布日期 / 数量」筛选，或点「🔥 抓抖音公开热榜」/「🚀 抓取当前板块」采集新素材。</div>';
  wrap.querySelectorAll('[data-radar-select]').forEach((box)=>box.addEventListener('change',()=>{
    const id=String(box.dataset.radarSelect);
    if(box.checked)state.radarSelected.add(id);else state.radarSelected.delete(id);
  }));
}
$('radarSelectAll')?.addEventListener('change',()=>{
  state.radarSelected = state.radarSelected || new Set();
  const checked=$('radarSelectAll').checked;
  document.querySelectorAll('#radarRows [data-radar-select]').forEach((box)=>{
    box.checked=checked;
    const id=String(box.dataset.radarSelect);
    if(checked)state.radarSelected.add(id);else state.radarSelected.delete(id);
  });
});
$('btnRadarBatchSave')?.addEventListener('click',async()=>{
  const ids=[...(state.radarSelected||[])];
  if(!ids.length)return toast('请先勾选要添加到素材库的热点素材');
  const btn=$('btnRadarBatchSave'); btn.disabled=true; btn.textContent='添加中…';
  let okN=0, failN=0;
  try{
    for(const id of ids){
      await api('/api/hot-radar/add-cloud',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({id})}).then(()=>{okN++;}).catch(()=>{failN++;});
    }
    state.radarSelected.clear();
    if($('radarSelectAll'))$('radarSelectAll').checked=false;
    await refreshAll();
    await loadRadar();
    toast(`✅ 已添加 ${okN}/${ids.length} 条热点素材到云端素材库` + (failN ? `（${failN} 条因缺视频地址跳过）` : ''));
  }finally{btn.disabled=false;btn.textContent='📥 添加到热点素材库';}
});
$('btnRadarBatchDelete')?.addEventListener('click',async()=>{
  const ids=[...(state.radarSelected||[])];
  if(!ids.length)return toast('请先勾选要删除的热点素材');
  if(!confirm(`确认从热点素材榜删除已选中的 ${ids.length} 条素材？（已保存到云端素材库的副本不受影响）`))return;
  const btn=$('btnRadarBatchDelete'); btn.disabled=true; btn.textContent='删除中…';
  try{
    const res=await api('/api/hot-radar/batch-delete',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({ids})});
    state.radarSelected.clear();
    if($('radarSelectAll'))$('radarSelectAll').checked=false;
    await loadRadar();
    toast(`🗑️ 已删除 ${res.deleted||0} 条热点素材`);
  }catch(e){toast(e.message,5000);}
  finally{btn.disabled=false;btn.textContent='🗑️ 删除选中';}
});
const RADAR_SUBCATEGORIES={'家居日用':['保鲜袋/锁鲜袋','厨房收纳','真空压缩袋','收纳整理','清洁工具','免打孔挂钩','厨卫清洁','晾晒衣架','拖把工具','居家百货'],'滋补保健':['传统滋补','养生茶饮','益生菌','胶原蛋白','营养膳食','轻食代餐'],'美妆个护':['面部护肤','身体洗护','洗脸巾','彩妆香氛','口腔护理'],'食品饮料':['休闲零食','肉蛋生鲜','冲饮咖啡','茶饮乳品','粮油调味'],'3C数码':['厨房小电','生活家电','个护小电','手机配件','电脑办公'],'服饰鞋包':['男装','女装','内衣家居服','鞋靴','箱包配饰'],'母婴宠物':['婴童食品','童装童鞋','母婴用品','宠物食品','宠物用品'],'运动户外':['运动服饰','健身器材','露营出行','户外装备'],'汽车用品':['车载电器','汽车内饰','汽车清洁'],'图书文教':['图书音像','文具教具','教育用品'],'珠宝配饰':['珠宝首饰','钟表眼镜','时尚配饰'],'鲜花园艺':['鲜花绿植','园艺工具']};
function syncRadarSubcategories(){
  const s=$('radarSubcategory'); if(!s)return;
  const prior=s.value, items=RADAR_SUBCATEGORIES[$('radarCategory')?.value]||[];
  s.innerHTML='<option value="">全部二级类目</option>'+items.map(x=>'<option>'+esc(x)+'</option>').join('');
  if(items.includes(prior))s.value=prior;
}
function applyRadarTaxonomy(categories){
  if(!categories||typeof categories!=='object')return;
  Object.assign(RADAR_SUBCATEGORIES,categories);
  const names=Object.keys(categories);
  const cat=$('radarCategory');
  if(cat){
    const prior=cat.value;
    cat.innerHTML='<option value="">全部一级类目</option>'+names.map(n=>'<option>'+esc(n)+'</option>').join('');
    if(names.includes(prior))cat.value=prior;
  }
  syncRadarSubcategories();
}
let radarLoadSeq = 0;
async function loadRadar(){
  const reqSeq = ++radarLoadSeq;
  try{
    const limitEl=$('radarLimit');
    const customEl=$('radarLimitCustom');
    const limit=limitEl?.value==='custom'?(customEl?.value||50):(limitEl?.value||50);
    const daEl=$('radarDistinctAccounts');
    const daCustomEl=$('radarDistinctAccountsCustom');
    const distinctAccounts=daEl?.value==='custom'?(daCustomEl?.value||0):(daEl?.value||0);
    const q=new URLSearchParams({
      category:$('radarCategory')?.value??'',
      subcategory:$('radarSubcategory')?.value??'',
      platform:'douyin',
      period:$('radarPeriod')?.value||'all',
      limit,
      distinctAccounts,
      keyword:$('radarKeyword')?.value??'',
    });
    const r=await api('/api/hot-radar?'+q);
    if(reqSeq!==radarLoadSeq)return;
    state.radarItems=r.items||[];
    state.radarStatus=r;
    applyRadarTaxonomy(r.categories);
    renderRadar();
  }catch(e){toast(e.message,5000);}
}
function renderAnalytics(){ renderDashboard(state.analyticsData,{state,esc,metric}); }

async function loadAnalytics(){
  try{
    const accountId=state.cloudAccountId&&state.cloudAccountId!=='all'?state.cloudAccountId:'';
    state.analyticsData=await api('/api/analytics/templates?'+new URLSearchParams({
      category:$('analyticsCategory')?.value||'',
      period:$('analyticsPeriod')?.value||'30d',
      accountId,
      aiTag:$('analyticsAiTag')?.value||'',
      sourceScope:$('analyticsSourceScope')?.value||'qianchuan',
      productId:$('analyticsProduct')?.value||'',
    }));
    renderAnalytics();
  }catch(e){toast(e.message);}
}

$('radarCategory')?.addEventListener('change',()=>{syncRadarSubcategories();loadRadar();});
['radarSubcategory','radarPeriod','radarPlatform'].forEach(id=>$(id)?.addEventListener('change',loadRadar));
$('radarLimit')?.addEventListener('change',e=>{
  const input=$('radarLimitCustom');
  const isCustom=e.target.value==='custom';
  if(input){input.hidden=!isCustom;if(isCustom)input.focus();}
  if(!isCustom || (input && input.value.trim())) loadRadar();
});
$('radarLimitCustom')?.addEventListener('input',loadRadar);
$('radarDistinctAccounts')?.addEventListener('change',e=>{
  const input=$('radarDistinctAccountsCustom');
  const isCustom=e.target.value==='custom';
  if(input){input.hidden=!isCustom;if(isCustom)input.focus();}
  if(!isCustom || (input && input.value.trim())) loadRadar();
});
$('radarDistinctAccountsCustom')?.addEventListener('input',loadRadar);
$('radarKeyword')?.addEventListener('keydown',e=>{if(e.key==='Enter')loadRadar();});
$('btnRadarFilterSearch')?.addEventListener('click',loadRadar);
$('btnRadarFilterReset')?.addEventListener('click',()=>{
  if($('radarCategory'))$('radarCategory').value='';
  if($('radarSubcategory'))$('radarSubcategory').value='';
  if($('radarKeyword'))$('radarKeyword').value='';
  if($('radarPeriod'))$('radarPeriod').value='all';
  if($('radarLimit'))$('radarLimit').value='50';
  if($('radarLimitCustom')){$('radarLimitCustom').value='';$('radarLimitCustom').hidden=true;}
  if($('radarDistinctAccounts'))$('radarDistinctAccounts').value='0';
  if($('radarDistinctAccountsCustom')){$('radarDistinctAccountsCustom').value='';$('radarDistinctAccountsCustom').hidden=true;}
  syncRadarSubcategories();
  loadRadar();
});
const RADAR_STATE_LABEL={browser_off:'调试浏览器未启动',page_closed:'未打开平台榜单页',login_required:'需要登录',ready:'已就绪可抓',unknown:'状态未确认'};
const RADAR_STATE_COLOR={browser_off:'#d93025',page_closed:'#e8912d',login_required:'#e8912d',ready:'#1a7f37',unknown:'#8a94a6'};
async function loadRadarBrowserStatus(){const el=$('radarBrowserStatus');if(!el)return;try{const r=await api('/api/hot-radar/browser-status');const stateMap={logged_in:'已登录',login_required:'需要登录',unknown:'状态未确认',closed:'未打开'};const overall=r.overall||(r.available?'unknown':'browser_off');let html='<span style="color:'+(RADAR_STATE_COLOR[overall]||'#8a94a6')+';font-weight:600">● '+(RADAR_STATE_LABEL[overall]||overall)+'</span>';if(r.available){const providers=r.providers||[];html+='<div style="margin-top:4px">'+providers.map(x=>x.name.split('（')[0]+'：'+(stateMap[x.state]||x.state)+(x.onRanking?' · 榜单页':'')).join(' &nbsp;·&nbsp; ')+'</div>';}else{html+='<div style="margin-top:4px">'+(r.message||'')+'</div>';}el.innerHTML=html;}catch(e){el.textContent=e.message;}}
$('btnRadarBrowserStatus')?.addEventListener('click',loadRadarBrowserStatus);
async function loadRadarLoginState(){const box=$('radarLoginState'),meta=$('radarLoginMeta');if(!box)return;try{const r=await api('/api/hot-radar/login-state');const ps=r.providers||[];box.innerHTML=ps.map(p=>{const color=p.remembered?'#1a7f37':(p.tier==='paid'?'#8a94a6':'#e8912d');const tierTag=p.tier==='paid'?'<small style="color:#6b7280">[付费]</small>':'<small style="color:#2563eb">[免费]</small>';const label=p.remembered?'✅ 已记住登录':(p.tier==='paid'?'⏸ 付费后续再登':'⏳ 待扫码登录');return '<span class="preset-chip" style="font-size:12px;border:1px solid '+color+';padding:4px 8px">'+tierTag+' '+esc(p.name.split('（')[0])+' <b style="color:'+color+'">'+label+'</b></span>';}).join('')||'<span class="muted">暂无平台状态</span>';const freePending=ps.filter(p=>p.tier!=='paid'&&!p.remembered).length;if(meta)meta.textContent=(freePending===0?'✅ 全部免费抖音榜单已记住登录':'还有 '+freePending+' 个免费抖音榜单待扫码：点顶部「🔑 登录」扫码登录')+' · 配置目录：'+r.profile+(r.cookieUpdatedAt?(' · Cookie 更新：'+r.cookieUpdatedAt):'');}catch(e){if(meta)meta.textContent=e.message;}}
document.addEventListener('workbench:view',e=>{if(e.detail==='radar'){loadRadarLoginState().catch(()=>{});}});
loadRadarLoginState().catch(()=>{});
$('btnAnalyticsRefresh')?.addEventListener('click',loadAnalytics);
$('analyticsProduct')?.addEventListener('change',loadAnalytics);
$('btnBackfillFormulas')?.addEventListener('click', async () => {
  const btn = $('btnBackfillFormulas');
  btn.disabled = true;
  try {
    const r = await api('/api/cloud/backfill-formulas', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ limit: Number($('backfillLimit')?.value || 20) }),
    });
    toast(`已补齐 ${r.updatedCount} 条母公式，剩余 ${r.remainingWithoutFormula} 条待补齐`);
    await refreshAll();
  } catch (e) { toast('母公式补齐失败：' + e.message); }
  finally { btn.disabled = false; }
});
$('btnAnalyticsSyncQc')?.addEventListener('click',async()=>{
  const btn=$('btnAnalyticsSyncQc');
  const accountId=(state.cloudAccountId&&state.cloudAccountId!=='all'?state.cloudAccountId:'1870961139812364');
  const rawPeriod=$('analyticsPeriod')?.value||'30d';
  const period=rawPeriod==='all'?'30d':rawPeriod;
  btn.disabled=true;const oldText=btn.textContent;btn.textContent='同步千川中…';
  try{
    const res=await api('/api/cloud/sync-qianchuan',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({accountId,period,maxCount:200})});
    await refreshAll();
    await loadAnalytics();
    toast(res.live?`✅ 已实时同步千川 ${res.periodLabel}（新增 ${res.added} / 更新 ${res.updated}）并刷新 Top 3 爆款模板`:(res.notice||'已刷新'),5000);
  }catch(e){toast(e.message,5000);}
  finally{btn.disabled=false;btn.textContent=oldText;}
});
['analyticsSourceScope','analyticsCategory','analyticsPeriod','analyticsAiTag'].forEach(id=>$(id)?.addEventListener('change',loadAnalytics));
$('btnCleanCache')?.addEventListener('click',async()=>{try{const r=await api('/api/analytics/clean-cache',{method:'POST'});toast(r.message+' 已释放 '+r.freedMB+' MB',6000);await loadAnalytics();}catch(e){toast(e.message);}});
document.addEventListener('click',async e=>{
 const prevBtn=e.target.closest('[data-radar-preview]');if(prevBtn){const x=state.radarItems[Number(prevBtn.dataset.radarPreview)];if(x)openRadarPreviewModal(x);return;}
 const use=e.target.closest('[data-template-use]');if(use){const t=state.analyticsData.templates[Number(use.dataset.index)];if(!t)return;if(t.sourceJobId&&[...$('crSourceJob').options].some(o=>o.value===t.sourceJobId)){$('crSourceJob').value=t.sourceJobId;$('crSourceJob').dispatchEvent(new Event('change',{bubbles:true}));}if(use.dataset.templateUse==='remix'){if($('remixInstruction'))$('remixInstruction').value=t.formula;if($('remixOneClickInstruction'))$('remixOneClickInstruction').value='参考爆款模板：'+t.formula+'（均耗 ¥'+(t.costAvg||0)+'）';switchView('remix');toast('已带入爆款模板到一键混剪：'+t.formula,4500);}else{const themeEl=$('crTheme');if(themeEl)themeEl.value='参考爆款模板：'+t.formula+'（均耗 ¥'+(t.costAvg||0)+'）';const dirEl=$('crDirection');if(dirEl)dirEl.value=t.formula;switchView('creative');themeEl?.focus();toast('已带入爆款模板到「单视频爆款升级」主输入框：'+t.formula,5000);}return;}
 const b=e.target.closest('[data-radar]');if(!b)return;const x=state.radarItems[Number(b.dataset.index)];if(!x)return;b.disabled=true;
 try{if(b.dataset.radar==='add-cloud'){const res=await api('/api/hot-radar/add-cloud',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({id:x.id})});await refreshAll();await loadRadar();toast(res?.item?.localSaved?'✅ 已下载并添加到素材库':'✅ 已添加到云端素材库');}else if(b.dataset.radar==='add-topic'){await api('/api/hot-radar/add-topic',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({id:x.id})});await refreshAll();await loadRadar();toast('★ 已收藏到「3. 爆点库与导出」');}else if(b.dataset.radar==='delete'){if(!confirm('确认从热点素材榜删除「'+(x.title||x.id)+'」？（已保存到素材库的副本不受影响）'))return;await api('/api/hot-radar/'+encodeURIComponent(x.id),{method:'DELETE'});state.radarSelected?.delete(String(x.id));await loadRadar();toast('🗑️ 已从热点素材榜删除');}else if(b.dataset.radar==='dedup'){const res=await api('/api/hot-radar/add-cloud',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({id:x.id})});await refreshAll();if(res?.item?.id&&$('dedupAssetSelect')){$('dedupAssetSelect').value=res.item.id;$('dedupAssetSelect').dispatchEvent(new Event('change'));}switchView('dedup');toast('已载入「去重与去水印」：'+(x.title||x.id),4500);}else if(b.dataset.radar==='supplement'){const url=prompt('请输入该素材的有效视频直链（http(s)://...）：',x.videoUrl||'');if(!url||!url.trim())return;await api('/api/hot-radar/supplement-link',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({id:x.id,videoUrl:url.trim()})});await loadRadar();toast('已补充视频链接');}else await handoffController.goAsset(x,b.dataset.radar);}catch(err){toast(err.message,6500);}finally{b.disabled=false;}
});
// Preserve references to video URLs while releasing inactive buffers.
function releaseHiddenVideos(){document.querySelectorAll('.view:not(.active) video').forEach(v=>{if(v.getAttribute('src')){v.dataset.deferredSrc=v.getAttribute('src');v.pause();v.removeAttribute('src');v.load();}});document.querySelectorAll('.view.active video[data-deferred-src]').forEach(v=>{v.src=v.dataset.deferredSrc;delete v.dataset.deferredSrc;v.preload='none';});}
const navForMedia=$('mainNav');navForMedia?.addEventListener('click',()=>queueMicrotask(releaseHiddenVideos));
// 批量升级已统一至第 7 页，不再在单视频页面复制一套表单。
const advancedKeys=['aiEndpointPath','aiCustomAuthHeader','aiCustomAuthPrefix','imgEndpointPath','imgCustomAuthHeader','imgCustomAuthPrefix','vidEndpointPath','vidAuthHeader','vidAuthPrefix','vidStatusPath','vidPollSeconds','vidPollAttempts'];
const advancedLabels={aiEndpointPath:'对话自定义路径',aiCustomAuthHeader:'对话认证头（Authorization / x-api-key / ?key=）',aiCustomAuthPrefix:'对话认证前缀',imgEndpointPath:'生图自定义路径',imgCustomAuthHeader:'生图认证头',imgCustomAuthPrefix:'生图认证前缀',vidEndpointPath:'视频提交路径',vidAuthHeader:'视频认证头',vidAuthPrefix:'视频认证前缀',vidStatusPath:'视频状态路径（{task_id}）',vidPollSeconds:'视频轮询间隔（秒）',vidPollAttempts:'视频轮询上限'};
$('protocolAdvanced').innerHTML=advancedKeys.map(k=>'<label style="display:block;margin-top:8px"><span>'+advancedLabels[k]+'</span><input class="input" id="advanced_'+k+'"></label>').join('');
async function loadAdvanced(){try{const r=await api('/api/settings');for(const k of advancedKeys)$('advanced_'+k).value=r.settings[k]??'';}catch(e){toast(e.message);}}
loadAdvanced();
$('btnSaveProtocolAdvanced').addEventListener('click',async()=>{try{const body={};for(const k of advancedKeys)body[k]=k==='vidPollSeconds'||k==='vidPollAttempts'?Number($('advanced_'+k).value):$('advanced_'+k).value;await api('/api/settings',{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});toast('高级配置已保存');}catch(e){toast(e.message,5000);}});
$('btnTestVidApi').addEventListener('click',async()=>{const b=$('btnTestVidApi');b.disabled=true;try{const r=await api('/api/settings/test-video-api',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({vidBaseUrl:$('vidBaseUrl').value.trim(),vidApiKey:$('vidApiKey').value.trim(),vidModel:$('vidModel').value.trim(),vidWireApi:$('vidWireApi').value})});toast(r.message,8000);}catch(e){toast(e.message,6000);}finally{b.disabled=false;}});

async function loadComplianceProducts(){const s=$('complianceProduct');if(!s)return;const prior=s.value;s.innerHTML='<option value="">不关联产品</option>'+(state.products||[]).map(p=>'<option value="'+esc(p.id)+'">'+esc(p.name)+' · '+esc(p.category||'未分类')+'</option>').join('');if([...s.options].some(o=>o.value===prior))s.value=prior;}
function renderComplianceAssetOptions(chosen=[]){const select=$('complianceAssets');if(!select)return;const selected=new Set([...select.selectedOptions].map(x=>x.value).concat(chosen,state.pendingAuditIds||[]));const all=[...(state.auditTempAssets||[]),...(state.cloudAssets||[]),...(state.remixClips||[]),...(state.postSources||[]),...(state.generations||[])];const unique=[...new Map(all.filter(x=>(x.mediaKind||x.kind||'video')==='video'&&x.id).map(x=>[String(x.id),x])).values()];select.innerHTML=unique.map(x=>{const source=x.temporary||String(x.id).startsWith('audit_tmp_')?'临时待检':x.vault==='qianchuan'?(x.accountName||'千川账户'):x.vault==='local_uploads'?'本地上传库':x.accountName||x.source||x.sourceCollection||'工作台素材';return '<option value="'+esc(x.id)+'" '+(selected.has(String(x.id))?'selected':'')+'>'+esc(source+' · '+(x.title||x.filename||x.tag||x.id))+'</option>';}).join('');state.pendingAuditIds=[];}
async function loadComplianceRules(){
  try{
    const r=await api('/api/compliance/rules');
    const cats=r.categories||[];
    const filter=$('complianceRuleFilter');
    if(filter&&!filter.dataset.loaded){filter.innerHTML='<option value="">全部类目</option>'+cats.map(c=>'<option value="'+esc(c.id)+'">'+esc(c.name)+'</option>').join('');filter.dataset.loaded='1';}
    const catSel=$('complianceRuleCategory');
    if(catSel&&!catSel.dataset.loaded){catSel.innerHTML=cats.map(c=>'<option value="'+esc(c.id)+'">'+esc(c.name)+'</option>').join('');catSel.dataset.loaded='1';}
    const el=$('complianceRuleList');if(!el)return;
    const f=filter?.value||'';
    const items=(r.items||[]).filter(x=>!f||x.category===f||x.category==='all');
    el.innerHTML=items.map(x=>{
      const sev=x.severity==='high'?'高风险':x.severity==='medium'?'需复核':'提示';
      const color=x.severity==='high'?'#d93025':x.severity==='medium'?'#e8912d':'#8a94a6';
      return '<div class="row-gap" style="padding:6px 0;border-bottom:1px solid var(--line);align-items:flex-start">'+
        '<div style="flex:1;min-width:0"><b>'+esc(x.title)+'</b> <span style="color:'+color+';font-size:11px">['+esc(sev)+']</span> <span class="muted" style="font-size:11px">'+esc(x.categoryName||x.category)+'</span>'+
        '<div class="muted" style="font-size:11px">'+esc((x.terms||[]).slice(0,12).join('、'))+'</div>'+
        (x.legalSource?'<div class="muted" style="font-size:11px">依据：'+esc(x.legalSource)+'</div>':'')+
        (x.safeReplacements&&x.safeReplacements.length?'<div class="muted" style="font-size:11px">安全替换：'+esc(x.safeReplacements.join(' / '))+'</div>':'')+
        '</div><button class="btn small" data-rule-toggle="'+esc(x.id)+'" data-enabled="'+x.enabled+'">'+(x.enabled?'禁用':'启用')+'</button>'+
        (x.custom?'<button class="btn small" data-rule-delete="'+esc(x.id)+'">删除</button>':'')+'</div>';
    }).join('')||'<span class="muted">该类目暂无规则</span>';
    await loadComplianceWhitelist(r.whitelist||[]);
  }catch(e){const el=$('complianceRuleList');if(el)el.textContent='规则列表读取失败：'+e.message;}
}
async function loadComplianceWhitelist(items){const el=$('complianceWhitelistList');if(!el)return;el.innerHTML=(items||[]).map(x=>'<span class="preset-chip" style="font-size:12px">'+esc(x.phrase)+' <button class="btn small" data-wl-delete="'+esc(x.id)+'" style="padding:0 4px">×</button></span>').join('')||'<span class="muted">暂无白名单词</span>';}
function renderComplianceReport(data){const box=$('complianceReport');if(!box)return;const findings=(data.findings||[]).map((f,i)=>{const vLabel=f.verdict==='exempt'?'语境豁免':f.verdict==='block'?'拦截':'复核';const vColor=f.verdict==='exempt'?'#1a7f37':f.verdict==='block'?'#d93025':'#e8912d';return '<article class="compliance-find '+(f.severity==='high'?'high':'')+'"><small>'+esc(f.location)+' · <span style="color:'+vColor+'">'+esc(vLabel)+'</span></small><div class="quote">“'+esc(f.quote)+'”</div><b>'+esc(f.title)+'</b><p><b>规则：</b>'+esc(f.rule)+'<br><b>原因：</b>'+esc(f.reason)+'<br><b>改写方向：</b>'+esc(f.suggestion)+(f.legalSource?'<br><b>依据：</b>'+esc(f.legalSource):'')+(f.safeReplacements&&f.safeReplacements.length?'<br><b>安全替换：</b>'+esc(f.safeReplacements.join(' / ')):'')+'</p><button class="btn small" data-compliance-remove="'+i+'">删除命中表达并重扫</button><button class="btn small" data-compliance-whitelist="'+i+'">加入豁免白名单</button></article>';}).join('');const bulk=(data.counts.high||data.counts.medium)?'<button class="btn small primary" data-compliance-rewrite>✨ AI 改写全文并复核</button>':''+(data.counts.high?'<button class="btn small danger" data-compliance-remove-all>删除正文高风险命中并重扫</button>':'');const undo=window.__complianceUndo?'<button class="btn small" data-compliance-undo>撤回上次修改</button>':'';const warnings='<h3>本类目易踩点</h3><ul>'+(data.warnings||[]).map(x=>'<li>'+esc(x)+'</li>').join('')+'</ul>';const ai=data.semanticReview?'<div class="truth-banner blue"><b>'+esc(data.semanticReview.status)+'</b>'+(data.semanticReview.items||[]).map(x=>'<p>'+esc(x.quote||'')+' · '+esc(x.reason||'')+'<br>建议：'+esc(x.suggestion||'')+'</p>').join('')+(data.semanticReview.detail?'<small>'+esc(data.semanticReview.detail)+'</small>':'')+'</div>':'';box.innerHTML='<div class="truth-banner '+(data.counts.high?'warn':'ok')+'"><b>'+esc(data.status)+'</b><span class="badge blue">预筛分 '+data.score+'</span><div>高风险 '+data.counts.high+' · 需复核 '+data.counts.medium+'</div><small>'+esc(data.reviewNote)+'</small></div>'+(data.productCredentials?'<div class="truth-banner warn">产品资质：'+esc(data.productCredentials.type)+' · 凭证 '+esc(data.productCredentials.registration)+' · '+esc(data.productCredentials.status)+'</div>':'')+bulk+undo+(findings||'<div class="empty-box">未发现内置或产品红线词命中；仍需结合画面、资质和上下文复核。</div>')+warnings+ai;box.dataset.report=JSON.stringify(data);}
function readImageData(file){return new Promise((resolve,reject)=>{const r=new FileReader();r.onload=()=>resolve(String(r.result));r.onerror=()=>reject(new Error('关键帧读取失败'));r.readAsDataURL(file);});}
$('btnComplianceAudit')?.addEventListener('click',async()=>{const b=$('btnComplianceAudit');const text=$('complianceText').value;const files=[...($('complianceFrames')?.files||[])].slice(0,4);if(!text.trim()&&!files.length)return toast('请粘贴待审核内容或添加关键帧');b.disabled=true;b.textContent='正在扫描…';try{const frameUrls=await Promise.all(files.map(readImageData));const data=await api('/api/compliance/audit',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({targetType:$('complianceTarget').value,category:$('complianceCategory').value,productId:$('complianceProduct').value,text,frameUrls,deepReview:$('complianceDeep').checked})});renderComplianceReport(data);}catch(e){toast(e.message,6000);}finally{b.disabled=false;b.textContent='🛡️ 开始合规预筛';}});
$('complianceReport')?.addEventListener('click',async e=>{const input=$('complianceText'),btn=e.target.closest('[data-compliance-rewrite],[data-compliance-remove],[data-compliance-remove-all],[data-compliance-undo],[data-compliance-whitelist]');if(!btn)return;if(btn.hasAttribute('data-compliance-whitelist')){const data=JSON.parse($('complianceReport').dataset.report||'{}');const f=data.findings?.[Number(btn.dataset.complianceWhitelist)];if(!f)return;try{await api('/api/compliance/whitelist',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({phrase:f.quote,note:f.title})});toast('已将「'+f.quote+'」加入白名单，下次预筛自动豁免');}catch(err){toast(err.message,5000);}return;}if(btn.hasAttribute('data-compliance-rewrite')){btn.disabled=true;btn.textContent='改写并复核中…';try{const result=await api('/api/compliance/rewrite',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({category:$('complianceCategory').value,productId:$('complianceProduct').value,text:input.value})});window.__complianceUndo=input.value;input.value=result.text;renderComplianceReport(result.report);toast('改写已写入并重扫；可撤回，送审前请人工核对');}catch(err){toast('改写失败：'+err.message,6000);btn.disabled=false;btn.textContent='✨ AI 改写全文并复核';}return;}if(btn.hasAttribute('data-compliance-undo')){if(window.__complianceUndo){input.value=window.__complianceUndo;window.__complianceUndo='';}else return; }else{const data=JSON.parse($('complianceReport').dataset.report||'{}');let ranges=[];if(btn.hasAttribute('data-compliance-remove-all'))ranges=(data.findings||[]).filter(f=>f.severity==='high'&&f.location==='正文'&&input.value.slice(f.start,f.end)===f.quote).map(f=>[f.start,f.end]);else{const f=data.findings?.[Number(btn.dataset.complianceRemove)];if(!f||f.location!=='正文'||input.value.slice(f.start,f.end)!==f.quote)return toast('该命中位于分镜字段或正文已变更；请在对应字段修改');ranges=[[f.start,f.end]];}window.__complianceUndo=input.value;ranges=[...new Map(ranges.map(([a,b])=>[a+':'+b,[a,b]])).values()];for(const [a,b] of ranges.sort((x,y)=>y[0]-x[0]))input.value=input.value.slice(0,a)+input.value.slice(b);if(!ranges.length)return toast('没有可自动修改的正文高风险命中');}try{const files=[...($('complianceFrames')?.files||[])].slice(0,4),frameUrls=await Promise.all(files.map(readImageData));const data=await api('/api/compliance/audit',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({targetType:$('complianceTarget').value,category:$('complianceCategory').value,productId:$('complianceProduct').value,text:input.value,frameUrls,deepReview:$('complianceDeep').checked})});renderComplianceReport(data);toast('文本已更新并重新扫描；可撤回');}catch(err){toast('已修改，复扫失败：'+err.message,6000);}});
$('btnComplianceAddRule')?.addEventListener('click',async()=>{const title=$('complianceRuleTitle').value.trim(),terms=$('complianceRuleTerms').value.split(/[,，、]/).map(x=>x.trim()).filter(Boolean);if(!title||!terms.length)return toast('请填写规则名称和词条');const split=v=>(v||'').split(/[,，、]/).map(x=>x.trim()).filter(Boolean);try{await api('/api/compliance/rules',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({title,terms,category:$('complianceRuleCategory').value,severity:$('complianceRuleSeverity').value,legalSource:$('complianceRuleLegal').value.trim(),exemptPatterns:split($('complianceRuleExempt').value),safeReplacements:split($('complianceRuleSafe').value)})});['complianceRuleTitle','complianceRuleTerms','complianceRuleExempt','complianceRuleSafe','complianceRuleLegal'].forEach(id=>$(id)&&($(id).value=''));await loadComplianceRules();toast('自定义规则已保存');}catch(e){toast(e.message,5000);}});
$('btnComplianceWhitelistAdd')?.addEventListener('click',async()=>{const phrase=$('complianceWhitelistPhrase').value.trim();if(!phrase)return toast('请输入豁免短语');try{await api('/api/compliance/whitelist',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({phrase})});$('complianceWhitelistPhrase').value='';await loadComplianceRules();toast('已加入白名单');}catch(e){toast(e.message,5000);}});
$('complianceWhitelistList')?.addEventListener('click',async e=>{const b=e.target.closest('[data-wl-delete]');if(!b)return;try{await api('/api/compliance/whitelist/'+encodeURIComponent(b.dataset.wlDelete),{method:'DELETE'});await loadComplianceRules();}catch(err){toast(err.message,5000);}});
$('complianceRuleFilter')?.addEventListener('change',loadComplianceRules);
$('btnComplianceRuleRefresh')?.addEventListener('click',loadComplianceRules);
document.querySelector('[data-view="compliance"]')?.addEventListener('click',()=>{loadComplianceProducts();loadComplianceRules();});
document.getElementById('complianceRuleList')?.addEventListener('click',async e=>{const t=e.target.closest('[data-rule-toggle]'),d=e.target.closest('[data-rule-delete]');try{if(t){await api('/api/compliance/rules/'+encodeURIComponent(t.dataset.ruleToggle),{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify({enabled:t.dataset.enabled!=='true'})});await loadComplianceRules();}else if(d){await api('/api/compliance/rules/'+encodeURIComponent(d.dataset.ruleDelete),{method:'DELETE'});await loadComplianceRules();}}catch(err){toast(err.message,5000);}});
syncRadarSubcategories();

const handoffController = initHandoff({state,api,esc,toast,switchView,refreshAll,installSmartPicker,loadRadar,loadAnalytics,runSingleUploadJob,openUnifiedStudio,renderStudioSources,renderComplianceAssetOptions,getCanvas:()=>canvasStudio,setRadarTaxonomy:dict=>{Object.assign(RADAR_SUBCATEGORIES,dict);syncRadarSubcategories();}});

// 混剪参数联动与剪辑思路持久化（登录板块已暂时移除，后续按需恢复）
(() => {
  // 开头类型数不得超过视频条数：条数变化时动态禁用超限选项，条数=1 时只允许 1 种。
  const syncHookTypeLimit = () => {
    const count = Number($('remixOneClickCount')?.value || 1);
    const sel = $('remixHookTypeCount');
    if (!sel) return;
    [...sel.options].forEach((o) => { o.disabled = Number(o.value) > Math.max(1, count); });
    if (Number(sel.value) > Math.max(1, count)) sel.value = Math.max(1, count);
    const hint = $('remixHookTypeHint');
    if (hint) hint.textContent = '当前视频 ' + count + ' 条，开头类型最多 ' + Math.max(1, count) + ' 种（每条至多一种开头）';
  };
  $('remixOneClickCount')?.addEventListener('input', syncHookTypeLimit);
  $('remixOneClickCount')?.addEventListener('change', syncHookTypeLimit);
  syncHookTypeLimit();

  // 剪辑思路持久化：填过的思路保留在文本框，刷新/重开仍在；清空=删除，重填=替换。
  const INSTR_KEY = 'director.remix.instruction';
  const instrBox = $('remixOneClickInstruction');
  if (instrBox) {
    try { instrBox.value = localStorage.getItem(INSTR_KEY) || ''; } catch (e) {}
    instrBox.addEventListener('input', () => {
      try {
        if (instrBox.value.trim()) localStorage.setItem(INSTR_KEY, instrBox.value);
        else localStorage.removeItem(INSTR_KEY);
      } catch (e) {}
    });
  }
})();

// ===== 功能一：热点素材榜「🧠 一键提炼共性」（多账号爆款雷达对比） =====
(() => {
  let lastCommonality = null;

  function pickRadarIdsForCommonality() {
    const selected = [...(state.radarSelected || [])].filter(Boolean);
    if (selected.length) return selected;
    const list = state.radarItems || [];
    const picked = [];
    const seenAcc = new Set();
    const rest = [];
    for (const it of list) {
      const acc = String(it.authorId || it.accountName || it.author || '').trim().toLowerCase();
      if (acc && !seenAcc.has(acc)) {
        seenAcc.add(acc);
        picked.push(String(it.id));
        if (picked.length >= 10) break;
      } else {
        rest.push(String(it.id));
      }
    }
    if (picked.length < 5) {
      for (const id of rest) {
        if (picked.length >= Math.min(10, list.length)) break;
        picked.push(id);
      }
    }
    return picked;
  }

  function renderCommonalityPanel(data) {
    const panel = $('radarCommonalityPanel');
    if (!panel) return;
    if (!data) {
      panel.hidden = true;
      panel.innerHTML = '';
      return;
    }
    lastCommonality = data;
    const modeLabel = data.mode === 'llm'
      ? ('AI 提炼 · ' + esc(data.model || 'LLM'))
      : '本地关键词提炼（兜底）';
    const accChips = (data.accounts || []).map(a => '<span class="badge" style="font-size:11px">@' + esc(a) + '</span>').join('');
    const painHtml = (data.painPointScripts || []).map((txt, idx) =>
      '<div class="commonality-item">' +
        '<span><b>' + (idx + 1) + '.</b> ' + esc(txt) + '</span>' +
        '<button type="button" class="btn small ghost" data-copy-pain="' + idx + '" style="flex:0 0 auto;padding:2px 8px">📋 复制</button>' +
      '</div>'
    ).join('') || '<div class="muted">暂无痛点话术</div>';
    const hookHtml = (data.visualHooks || []).map((txt, idx) =>
      '<div class="commonality-item"><span><b>' + (idx + 1) + '.</b> ' + esc(txt) + '</span></div>'
    ).join('') || '<div class="muted">暂无画面动作建议</div>';

    panel.innerHTML =
      '<div class="radar-commonality-head">' +
        '<div class="row-gap" style="align-items:center;gap:8px;flex-wrap:wrap">' +
          '<b style="font-size:14px">🧠 多账号爆款共性提炼</b>' +
          '<span class="badge blue">对比 ' + Number(data.distinctAccountCount || 0) + ' 个不同账号 · ' + Number(data.itemCount || 0) + ' 条爆款</span>' +
          '<span class="badge">' + modeLabel + '</span>' +
        '</div>' +
        '<button type="button" class="btn small ghost" id="btnCommonalityClose">✕ 收起</button>' +
      '</div>' +
      (accChips ? '<div class="commonality-accounts">' + accChips + '</div>' : '') +
      '<div class="commonality-grid">' +
        '<div class="commonality-box"><h4>💬 共同高频痛点话术（可直接复制）</h4><div class="commonality-list">' + painHtml + '</div></div>' +
        '<div class="commonality-box"><h4>🎬 共同必中画面动作 / 视觉钩子</h4><div class="commonality-list">' + hookHtml + '</div></div>' +
      '</div>' +
      '<div class="commonality-summary">' +
        '<div><b>📌 共性总结：</b>' + esc(data.summary || '') + '</div>' +
        '<div style="margin-top:6px"><b>⚡ 可复用开场建议：</b>' + esc(data.openingSuggestion || '') + '</div>' +
        (data.reusableFormula ? '<div style="margin-top:6px"><b>🧩 爆款结构公式：</b>' + esc(data.reusableFormula) + '</div>' : '') +
      '</div>' +
      '<div class="commonality-actions">' +
        '<button type="button" class="btn small" id="btnCommonalitySaveTopic">★ 存入爆点库</button>' +
        '<button type="button" class="btn small primary" id="btnCommonalityToRemix">✂️ 送入千川混剪</button>' +
      '</div>';
    panel.hidden = false;
  }

  $('btnRadarExtractCommonality')?.addEventListener('click', async () => {
    const btn = $('btnRadarExtractCommonality');
    const ids = pickRadarIdsForCommonality();
    if (!ids.length && !(state.radarItems || []).length) {
      return toast('当前热点素材榜暂无数据，请先抓取或筛选素材', 4500);
    }
    btn.disabled = true;
    const oldText = btn.textContent;
    btn.textContent = '🧠 提炼共性中…';
    try {
      const filters = {
        category: $('radarCategory')?.value || '',
        subcategory: $('radarSubcategory')?.value || '',
        period: $('radarPeriod')?.value || 'all',
        keyword: $('radarKeyword')?.value || '',
        platform: 'douyin',
      };
      const res = await api('/api/hot-radar/extract-commonality', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ ids, filters }),
      });
      renderCommonalityPanel(res);
      toast('✅ 已提炼 ' + (res.distinctAccountCount || 0) + ' 个不同账号 · ' + (res.itemCount || 0) + ' 条爆款共性', 4500);
    } catch (err) {
      toast('共性提炼失败：' + err.message, 6000);
    } finally {
      btn.disabled = false;
      btn.textContent = oldText;
    }
  });

  $('radarCommonalityPanel')?.addEventListener('click', async (e) => {
    if (e.target.closest('#btnCommonalityClose')) {
      renderCommonalityPanel(null);
      return;
    }
    const copyBtn = e.target.closest('[data-copy-pain]');
    if (copyBtn && lastCommonality) {
      const txt = (lastCommonality.painPointScripts || [])[Number(copyBtn.dataset.copyPain)] || '';
      if (txt) {
        try {
          if (navigator.clipboard?.writeText) await navigator.clipboard.writeText(txt);
          toast('📋 已复制痛点话术：' + txt.slice(0, 28) + (txt.length > 28 ? '…' : ''));
        } catch (_) {
          toast('已选中话术：' + txt.slice(0, 40));
        }
      }
      return;
    }
    if (e.target.closest('#btnCommonalitySaveTopic') && lastCommonality) {
      const btn = e.target.closest('#btnCommonalitySaveTopic');
      btn.disabled = true;
      try {
        await api('/api/hot-radar/save-commonality-topic', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(lastCommonality),
        });
        await refreshAll();
        toast('★ 已将多账号共性存入「3. 爆点库与导出」', 4500);
      } catch (err) {
        toast('存入爆点库失败：' + err.message, 5000);
      } finally {
        btn.disabled = false;
      }
      return;
    }
    if (e.target.closest('#btnCommonalityToRemix') && lastCommonality) {
      const instr = lastCommonality.remixInstruction || (
        '【多账号爆款共性】' + (lastCommonality.openingSuggestion || '') +
        '｜痛点：' + (lastCommonality.painPointScripts || []).join(' / ') +
        '｜画面：' + (lastCommonality.visualHooks || []).join('；')
      );
      const box = $('remixOneClickInstruction');
      if (box) {
        box.value = instr;
        box.dispatchEvent(new Event('input', { bubbles: true }));
      }
      if ($('remixInstruction')) $('remixInstruction').value = instr;
      switchView('remix');
      setTimeout(() => box?.focus(), 60);
      toast('✂️ 已将多账号爆款共性送入「8. 千川一键混剪」思路框', 4500);
    }
  });
})();

// ===== 功能二：千川一键混剪「🚀 模拟一键上传千川投放」（绝对安全沙箱） =====
(() => {
  function getCurrentTopbarQcAccount() {
    const sel = $('globalQcAccount');
    const opt = sel && sel.selectedOptions && sel.selectedOptions[0];
    const id = sel?.value && sel.value !== 'all' ? sel.value : '';
    let name = opt ? String(opt.textContent || '').trim() : '';
    if (!id || !name || name.includes('全部')) {
      const remixSel = $('remixSourceAccount');
      const rOpt = remixSel && remixSel.selectedOptions && remixSel.selectedOptions[0];
      if (remixSel?.value) {
        return { id: remixSel.value, name: String(rOpt?.textContent || remixSel.value).trim() };
      }
      const firstAcc = (state.qcAccounts || [])[0];
      if (firstAcc) return { id: String(firstAcc.id || ''), name: String(firstAcc.name || firstAcc.id || '默认沙箱账户') };
      return { id: 'sim_sandbox_account', name: '默认沙箱模拟账户' };
    }
    return { id, name };
  }

  function makeSimPlanName() {
    const d = new Date();
    const pad = (n) => String(n).padStart(2, '0');
    const stamp = '' + d.getFullYear() + pad(d.getMonth() + 1) + pad(d.getDate()) + '-' + pad(d.getHours()) + pad(d.getMinutes());
    const rand = Math.random().toString(36).slice(2, 6).toUpperCase();
    return 'SIM-TPL-' + stamp + '-' + rand;
  }

  function renderSimHistory(items) {
    const list = Array.isArray(items) ? items : [];
    const html = list.map(it =>
      '<div class="sim-history-item">' +
        '<div>' +
          '<b>' + esc(it.planName || it.receiptId) + '</b> ' +
          '<span class="badge ok" style="font-size:10.5px">沙箱草稿</span> ' +
          '<span class="muted" style="font-size:11px">回执：<code>' + esc(it.receiptId || it.id) + '</code></span>' +
          '<div class="muted" style="font-size:11px;margin-top:2px">' +
            '成片：' + esc(it.videoName || it.mp4 || '-') +
            ' · 账户：' + esc(it.accountName || '-') +
            ' · 目标：' + esc(it.objectiveLabel || it.objective || '成交') +
            ' · 日预算 ¥' + Number(it.dailyBudget || 0).toFixed(0) +
            ' · 出价/ROI ' + Number(it.targetRoi || 0).toFixed(2) +
          '</div>' +
        '</div>' +
        '<div class="muted" style="font-size:11px;text-align:right">' +
          '<div>' + esc((it.createdAt || '').replace('T', ' ')) + '</div>' +
          '<div>素材ID：<code>' + esc(it.simMaterialId || '-') + '</code></div>' +
        '</div>' +
      '</div>'
    ).join('') || '<div class="muted" style="font-size:12px">暂无模拟投放记录</div>';

    const modalList = $('simHistoryList');
    if (modalList) modalList.innerHTML = html;
    const cnt = $('simHistoryCount');
    if (cnt) cnt.textContent = list.length + ' 条';

    const inlineWrap = $('remixSimHistorySection');
    const inlineList = $('remixSimHistoryInline');
    if (inlineList) inlineList.innerHTML = html;
    if (inlineWrap) inlineWrap.hidden = list.length === 0;
  }

  async function loadSimLaunches() {
    try {
      const res = await api('/api/remix/simulate-qianchuan-launches?limit=20');
      renderSimHistory(res.items || []);
    } catch (_) {}
  }

  function openSimModal(opts = {}) {
    const modal = $('remixSimModal');
    if (!modal) return;
    const acc = getCurrentTopbarQcAccount();
    let batchId = opts.batchId || '';
    let mp4 = opts.mp4 || '';
    let videoName = opts.videoName || mp4 || '';

    if (!videoName) {
      const sel = _selectedRemixItems();
      if (sel.length) {
        batchId = sel[0].batchId;
        mp4 = sel[0].mp4;
        videoName = sel[0].mp4;
      } else {
        const firstBatch = (state.remixBatches || []).find(b => (b.items || []).length);
        if (firstBatch) {
          batchId = firstBatch.id;
          mp4 = firstBatch.items[0].mp4;
          videoName = firstBatch.items[0].mp4;
        } else {
          videoName = '混剪成片_沙箱预览_001.mp4';
        }
      }
    }

    if ($('simBatchId')) $('simBatchId').value = batchId;
    if ($('simMp4Name')) $('simMp4Name').value = mp4;
    if ($('simVideoName')) $('simVideoName').value = videoName;
    if ($('simAccountId')) $('simAccountId').value = acc.id;
    if ($('simAccountName')) $('simAccountName').value = acc.name;
    if ($('simPlanName')) $('simPlanName').value = makeSimPlanName();
    if ($('simResultArea')) $('simResultArea').hidden = true;
    modal.hidden = false;
    loadSimLaunches();
  }

  function closeSimModal() {
    const modal = $('remixSimModal');
    if (modal) modal.hidden = true;
  }

  $('btnRemixSimLaunch')?.addEventListener('click', () => openSimModal());
  $('btnSimModalClose')?.addEventListener('click', closeSimModal);
  $('btnSimCancel')?.addEventListener('click', closeSimModal);
  $('btnRemixSimHistoryRefresh')?.addEventListener('click', loadSimLaunches);
  $('remixSimModal')?.addEventListener('click', (e) => {
    if (e.target === $('remixSimModal')) closeSimModal();
  });

  function _ensureFissionModal() {
    let modal = $('headSwapFissionModal');
    if (!modal) {
      modal = document.createElement('div');
      modal.id = 'headSwapFissionModal';
      modal.className = 'radar-preview-modal';
      modal.hidden = true;
      modal.innerHTML = `<div class="sim-modal-dialog card" style="max-width:820px">
        <div class="card-head" style="margin-bottom:10px"><b>🩹 老爆款「锁后段·换前3秒」裂变工坊</b><button type="button" class="btn small ghost" id="btnFissionClose">✕ 关闭</button></div>
        <div class="truth-banner" style="margin-bottom:10px">锁死母片 <b>3.0s ~ 结尾</b> 的核心演示与逼单段原封不动，仅替换前 3 秒钩子；离线批量生成 3~5 条新片并自动运行投前四维质检。</div>
        <div class="sim-form-grid">
          <label><span>高转化母片</span><select id="fissionMother" class="select"></select></label>
          <label><span>锁定后段起点（秒）</span><input id="fissionLockSec" class="input" type="number" min="1" max="5" step="0.5" value="3"></label>
        </div>
        <div class="row-gap" style="margin-top:12px"><button type="button" class="btn primary small" id="btnFissionRun">🩹 批量生成换头新片</button><span class="muted" style="font-size:11px">自动匹配爆点库 / 热点库不同钩子，零线上请求</span></div>
        <div id="fissionResult" style="margin-top:12px"></div>
      </div>`;
      document.body.appendChild(modal);
      $('btnFissionClose').onclick = () => { modal.hidden = true; };
      modal.addEventListener('click', (e) => { if (e.target === modal) modal.hidden = true; });
    }
    const sel = $('fissionMother');
    if (sel && !sel.options.length) {
      const opts = [];
      (state.remixBatches || []).forEach(b => (b.items || []).forEach(it =>
        opts.push({ value: b.id + '|' + it.mp4, label: b.name + ' · 成片 ' + String(it.index).padStart(3, '0') + ' (' + Number(it.actualDuration || it.duration || 0).toFixed(1) + 's)' })));
      sel.innerHTML = opts.map(o => '<option value="' + esc(o.value) + '">' + esc(o.label) + '</option>').join('');
    }
    return modal;
  }

  async function openHeadSwapModal(batchId, mp4) {
    const modal = _ensureFissionModal();
    const key = (batchId && mp4) ? batchId + '|' + mp4 : '';
    const sel = $('fissionMother');
    if (key && [...sel.options].some(o => o.value === key)) sel.value = key;
    $('fissionResult').innerHTML = '';
    modal.hidden = false;
  }

  $('btnFissionRun')?.addEventListener('click', async (e) => {
    const btn = e.currentTarget;
    const key = $('fissionMother')?.value || '';
    const [batchId, mp4] = key.split('|');
    if (!batchId || !mp4) return toast('请先选择一条母片');
    btn.disabled = true;
    const old = btn.textContent;
    btn.textContent = '批量裂变中…';
    try {
      const res = await api('/api/remix/head-swap-fission', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ batchId, mp4, lockSec: Number($('fissionLockSec')?.value || 3) }),
      });
      if (!res.ok) throw new Error(res.error || '裂变失败');
      $('fissionResult').innerHTML = '<div class="truth-banner ok">✅ ' + esc(res.strategy) + ' · 生成 ' + res.variantCount + ' 条换头新片</div>' +
        '<div class="tpl-grid" style="margin-top:10px">' + (res.variants || []).map(v =>
          '<div class="card" style="padding:8px"><b>变体 #' + v.index + ' · ' + esc(v.hookCategory) + '</b>' +
          '<span class="badge ' + (v.readyToLaunch ? 'ok' : 'warn') + '" style="margin-left:6px">🛡️ 质检 ' + esc(v.qcTotalScore) + ' 分</span>' +
          '<div class="media-frame" style="margin-top:6px"><video controls preload="none" src="' + esc(v.videoUrl) + '"></video></div>' +
          '<a class="btn small" download href="' + esc(v.videoUrl) + '">下载 MP4</a></div>').join('') + '</div>';
      toast('换头续命裂变完成：' + res.variantCount + ' 条新片');
    } catch (err) { toast('换头裂变失败：' + err.message, 6000); }
    finally { btn.disabled = false; btn.textContent = old; }
  });

  async function exportJianyingDraft(ctx) {
    const res = await api('/api/export/jianying-draft', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(ctx || {}),
    });
    if (!res.ok) throw new Error(res.error || '草稿导出失败');
    const a = document.createElement('a');
    a.href = res.zipUrl;
    a.download = res.zipName;
    document.body.appendChild(a);
    a.click();
    a.remove();
    const tracks = (res.tracks || []).map(t => `${t.name}(${t.type})=${t.segments}`).join(' · ');
    toast('🎬 剪映草稿包已生成：' + tracks, 6000);
    return res;
  }

  async function openShotEditModal(key, clipIndex, tl) {
    const [batchId, mp4] = String(key || '').split('|');
    if (!batchId || !mp4) return;
    let modal = $('shotEditModal');
    if (!modal) {
      modal = document.createElement('div');
      modal.id = 'shotEditModal';
      modal.className = 'radar-preview-modal';
      modal.hidden = true;
      modal.innerHTML = `<div class="sim-modal-dialog card" style="max-width:680px">
        <div class="card-head" style="margin-bottom:10px"><b id="shotEditTitle">✏️ 单镜局部微调</b><button type="button" class="btn small ghost" id="btnShotEditClose">✕ 关闭</button></div>
        <div id="shotEditInfo" class="muted" style="font-size:12px;margin-bottom:10px"></div>
        <div class="sim-form-grid">
          <label><span>🔄 换候选素材（云端库）</span><select id="shotEditAsset" class="select"></select></label>
          <label><span>✏️ 改这句台词重配（留空则不重配）</span><input id="shotEditText" class="input" placeholder="输入新的单句口播文案"></label>
        </div>
        <div class="row-gap" style="margin-top:12px"><button type="button" class="btn primary small" id="btnShotEditRun">保存该镜并重合成</button><span class="muted" style="font-size:11px">仅重合成该镜，不推倒全片</span></div>
        <div id="shotEditResult" style="margin-top:12px"></div>
      </div>`;
      document.body.appendChild(modal);
      $('btnShotEditClose').onclick = () => { modal.hidden = true; };
      modal.addEventListener('click', (e) => { if (e.target === modal) modal.hidden = true; });
    }
    const seg = (tl?.segments || [])[clipIndex] || {};
    $('shotEditTitle').textContent = `✏️ 单镜局部微调 · 镜头 #${clipIndex + 1}`;
    $('shotEditInfo').textContent = `时间 ${Number(seg.timelineStart || 0).toFixed(1)}s · 时长 ${Number(seg.duration || 0).toFixed(1)}s · 原句：${seg.voiceover || seg.subtitle || '（无台词）'}`;
    $('shotEditText').value = '';
    const assetSel = $('shotEditAsset');
    const videos = (state.cloudAssets || []).filter(a => ['video', 'image'].includes(a.mediaKind || a.kind));
    assetSel.innerHTML = '<option value="">保持原素材</option>' + videos.map(a => '<option value="' + esc(a.id) + '">' + esc((a.vault === 'qianchuan' ? '千川' : '本地') + ' · ' + (a.title || a.id)) + '</option>').join('');
    $('shotEditResult').innerHTML = '';
    $('btnShotEditRun').onclick = async () => {
      const btn = $('btnShotEditRun');
      btn.disabled = true;
      try {
        const res = await api('/api/remix/' + encodeURIComponent(batchId) + '/replace-clip', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            batchId, mp4, clipIndex,
            replacementPath: assetSel.value || '',
            newText: $('shotEditText').value.trim(),
            voice: $('remixVoiceName')?.value || 'zh-CN-XiaoxiaoNeural',
            duckingDb: -11,
          }),
        });
        if (!res.ok) throw new Error(res.error || '局部重合成失败');
        $('shotEditResult').innerHTML = '<div class="truth-banner ok">✅ 单镜已替换 · 新时长 ' + esc(res.newDurationSec) + 's · 质检 ' + esc(res.qcTotalScore) + ' 分</div>' +
          '<div class="media-frame" style="margin-top:8px"><video controls src="' + esc(res.patchedVideoUrl) + '"></video></div>' +
          '<a class="btn small" download href="' + esc(res.patchedVideoUrl) + '">下载局部重合成片</a>';
        toast('单镜微调完成 · 质检 ' + res.qcTotalScore + ' 分');
      } catch (err) { toast('单镜微调失败：' + err.message, 6000); }
      finally { btn.disabled = false; }
    };
    modal.hidden = false;
  }

  $('btnExportDraftSelected')?.addEventListener('click', async () => {
    const item = _selectedRemixItems()[0];
    if (!item) return toast('请先勾选一条混剪成片');
    try { await exportJianyingDraft(item); }
    catch (err) { toast('剪映草稿包导出失败：' + err.message, 6000); }
  });
  $('btnHeadSwapFissionOpen')?.addEventListener('click', async () => {
    const item = _selectedRemixItems()[0] || (state.remixBatches || []).find(b => (b.items || []).length)
      && (() => { const b = (state.remixBatches || []).find(x => (x.items || []).length); return { batchId: b.id, mp4: b.items[0].mp4 }; })();
    await openHeadSwapModal(item?.batchId || '', item?.mp4 || '');
  });
  $('btnExportSheetDraft')?.addEventListener('click', async () => {
    const cr = state.currentCreative || state.creatives?.[0] || {};
    const titles = [...document.querySelectorAll('#sheetPreview')].map(x => (x.textContent || '').trim()).join('\n');
    const subtitles = titles.split(/\n+/).map(x => x.replace(/^[\s#*\-•\d.、]+/, '').trim()).filter(x => x.length >= 4 && x.length <= 60).slice(0, 20)
      .map((text, i) => ({ start: i * 3.0, end: i * 3.0 + 2.6, text }));
    try { await exportJianyingDraft({ name: cr.title || cr.id || '二创执行单', title: cr.title || '', subtitles }); }
    catch (err) { toast('剪映草稿包导出失败：' + err.message, 6000); }
  });

  document.addEventListener('click', async (e) => {
    const shotBtn = e.target.closest('[data-remix-shot]');
    if (shotBtn) {
      const key = String(shotBtn.dataset.remixShot || '');
      const node = shotBtn.closest('[data-remix-timeline]');
      await openShotEditModal(key, Number(shotBtn.dataset.shotIndex || 0), node?._timeline || {});
      return;
    }
    const btn = e.target.closest('[data-remix-sim-launch]');
    if (btn) {
      const [batchId, mp4] = String(btn.dataset.remixSimLaunch || '').split('|');
      openSimModal({ batchId, mp4, videoName: mp4 });
      return;
    }
    const qcBtn = e.target.closest('[data-remix-qc]');
    if (qcBtn) {
      const [batchId, mp4] = String(qcBtn.dataset.remixQc || '').split('|');
      qcBtn.disabled = true;
      try {
        const res = await api('/api/qc-preflight/check', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ batchId, mp4 }),
        });
        showQcDrawer(res, { batchId, mp4 });
      } catch (err) { toast('投前质检失败：' + err.message); }
      finally { qcBtn.disabled = false; }
      return;
    }
    const expBtn = e.target.closest('[data-remix-export-draft]');
    if (expBtn) {
      const [batchId, mp4] = String(expBtn.dataset.remixExportDraft || '').split('|');
      expBtn.disabled = true;
      try { await exportJianyingDraft({ batchId, mp4 }); }
      catch (err) { toast('剪映草稿包导出失败：' + err.message); }
      finally { expBtn.disabled = false; }
      return;
    }
    const hsBtn = e.target.closest('[data-remix-head-swap]');
    if (hsBtn) {
      await openHeadSwapModal(String(hsBtn.dataset.remixHeadSwap || ''));
    }
  });

function showQcDrawer(res, ctx) {
  let drawer = $('qcPreflightDrawer');
  if (!drawer) {
    drawer = document.createElement('div');
    drawer.id = 'qcPreflightDrawer';
    drawer.style.cssText = 'position:fixed;right:0;top:52px;bottom:0;width:420px;max-width:92vw;z-index:9999;background:#fff;border-left:1px solid #dbe2ea;box-shadow:-8px 0 28px rgba(15,23,42,.18);padding:16px;overflow:auto;display:none';
    document.body.appendChild(drawer);
  }
  const dims = res.deliveryMeta?.dimensions || {};
  const rows = [
    ['compliance', '合规违禁词', res.compliance],
    ['hook3s', '前3秒钩子', res.hook3s],
    ['safeZone', '9:16 安全区', res.safeZone],
    ['dedup', '帧哈希去重', res.dedup],
  ].map(([key, label, d]) => `<tr><td><b>${esc(label)}</b></td><td>${esc(d?.score ?? '—')} 分</td><td>${d?.pass ? '✅ 通过' : '⚠️ 待优化'}</td></tr>`).join('');
  const advice = [
    ...(res.compliance?.suggestions || []).map((x) => '合规替换：' + x),
    ...(res.hook3s?.issues || []),
    ...(res.safeZone?.violations || []).map((v) => v.reason + `（X=${v.x}, Y=${v.y}）`),
    res.dedup?.suggestion || '',
  ].filter(Boolean).slice(0, 10).map((x) => `<li>${esc(x)}</li>`).join('');
  drawer.innerHTML = `<div class="card-head" style="margin-bottom:10px"><h2>🛡️ 投前四维质检详情</h2><button class="btn small" id="btnCloseQcDrawer">关闭</button></div>
    <div class="truth-banner ${res.readyToLaunch ? 'ok' : 'warn'}"><b>${res.readyToLaunch ? '✅ 可进入沙箱模拟投放' : '⚠️ 建议先优化再投'}</b><span class="badge blue">总分 ${res.qcTotalScore} / 100</span><div>离线质检 · 0 次线上请求 · 沙箱对接就绪</div></div>
    <table class="table" style="width:100%;margin-top:10px"><thead><tr><th>维度</th><th>得分</th><th>结论</th></tr></thead><tbody>${rows}</tbody></table>
    <h3 style="margin-top:12px">优化建议</h3><ul style="padding-left:18px;font-size:12px;line-height:1.7">${advice || '<li>四维均达标，可直接使用</li>'}</ul>
    <div class="row-gap" style="margin-top:14px"><button class="btn primary small" id="btnQcToSim">🚀 带入沙箱模拟投放</button></div>`;
  drawer.style.display = 'block';
  $('btnCloseQcDrawer').onclick = () => { drawer.style.display = 'none'; };
  $('btnQcToSim').onclick = () => { drawer.style.display = 'none'; openSimModal({ batchId: ctx.batchId, mp4: ctx.mp4, videoName: ctx.mp4 }); };
}

  $('btnSimConfirmLaunch')?.addEventListener('click', async () => {
    const btn = $('btnSimConfirmLaunch');
    const resultArea = $('simResultArea');
    const stepsBox = $('simStepsBox');
    const receiptBox = $('simReceiptBox');
    const videoName = ($('simVideoName')?.value || '').trim() || '混剪成片_沙箱预览.mp4';
    const accountId = ($('simAccountId')?.value || '').trim();
    const accountName = ($('simAccountName')?.value || '').trim();
    const objective = $('simObjective')?.value || 'conversion';
    const dailyBudget = Number($('simDailyBudget')?.value || 500);
    const targetRoi = Number($('simTargetRoi')?.value || 2.5);
    const planName = ($('simPlanName')?.value || '').trim() || makeSimPlanName();
    const batchId = ($('simBatchId')?.value || '').trim();
    const mp4 = ($('simMp4Name')?.value || '').trim();

    btn.disabled = true;
    const oldText = btn.textContent;
    btn.textContent = '模拟投放执行中…';
    if (resultArea) resultArea.hidden = false;
    if (receiptBox) receiptBox.innerHTML = '';
    if (stepsBox) {
      stepsBox.innerHTML =
        '<div class="sim-step-row pending">⏳ ① 本地成片规格校验中…</div>' +
        '<div class="sim-step-row pending">⏳ ② 模拟推送千川素材库（等待中）</div>' +
        '<div class="sim-step-row pending">⏳ ③ 模拟生成草稿计划（等待中）</div>';
    }

    try {
      const res = await api('/api/remix/simulate-qianchuan-upload', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          batchId,
          mp4,
          videoName,
          accountId,
          accountName,
          objective,
          dailyBudget,
          targetRoi,
          planName,
        }),
      });
      const steps = res.steps || [];
      if (stepsBox) {
        stepsBox.innerHTML = steps.map(s =>
          '<div class="sim-step-row done"><span>✅</span><div><b>' + esc(s.title) + '</b><div class="muted" style="font-size:11.5px">' + esc(s.detail) + '</div></div></div>'
        ).join('');
      }
      const rec = res.record || {};
      if (receiptBox) {
        receiptBox.innerHTML =
          '<div><b>🎉 沙箱模拟投放完成（0 次线上接口调用）</b></div>' +
          '<div>模拟回执 ID：<code>' + esc(res.receiptId || rec.receiptId) + '</code> · 模拟素材 ID：<code>' + esc(rec.simMaterialId || '-') + '</code> · 模拟计划 ID：<code>' + esc(rec.simPlanId || '-') + '</code></div>' +
          '<div class="muted" style="margin-top:3px">🛡️ ' + esc(res.safetyNotice || '沙箱模拟 · 不会改动真实千川素材与计划') + ' · 已持久化至本地 data/qc_sim_launches.json</div>';
      }
      renderSimHistory(res.history || []);
      if ($('simPlanName')) $('simPlanName').value = makeSimPlanName();
      toast('🚀 沙箱模拟投放完成 · 回执 ' + (res.receiptId || ''), 5000);
    } catch (err) {
      if (stepsBox) stepsBox.innerHTML = '<div class="sim-step-row" style="color:#dc2626">❌ 模拟投放失败：' + esc(err.message) + '</div>';
      toast('模拟投放失败：' + err.message, 5000);
    } finally {
      btn.disabled = false;
      btn.textContent = oldText;
    }
  });

  document.addEventListener('workbench:view', (e) => {
    if (e.detail === 'remix') loadSimLaunches();
  });
  loadSimLaunches();
})();

// ---------------- 11. 脑洞片场（Gentelella 控制舱 + OpenFilm 五步专业动画演播台） ----------------
(() => {
  const FIELDS = [
    ['创意概念', 'concept', '💡'],
    ['视觉风格', 'visualStyle', '🎨'],
    ['角色设定', 'characters', '🧑'],
    ['场景道具', 'scenes', '🏛️'],
    ['镜头语言', 'camera', '🎥'],
    ['字幕花字', 'captions', '✨'],
    ['声音设计', 'sound', '🔊'],
    ['负面提示词', 'negative', '🚫'],
  ];
  const TEMPLATE_META = {
    black_gold_fable: { name: '黑金寓言', sub: '高对比鎏金', colors: ['#08090C', '#D4AF37', '#8C6A1F'] },
    flat_2d: { name: '2D 扁平卡点', sub: '明快拼色', colors: ['#111827', '#38BDF8', '#F472B6'] },
    data_viz: { name: '数据可视化', sub: '柱状 / 折线', colors: ['#0A0F1E', '#22D3EE', '#F43F5E'] },
    minimal_grid: { name: '极简网格', sub: '杂志留白', colors: ['#F5F3EE', '#111827', '#DC2626'] },
    cyber_neon: { name: '赛博霓虹', sub: '扫描线故障', colors: ['#060714', '#00F0FF', '#FF2E93'] },
    editorial_collage: { name: '杂志拼贴', sub: '撕纸色块', colors: ['#F0EAD6', '#E63946', '#1D3557'] },
    retro_film: { name: '胶片复古', sub: '暗角颗粒', colors: ['#1C1410', '#E9B872', '#9C6644'] },
    ink_wash: { name: '国潮水墨', sub: '留白朱砂', colors: ['#F4F1E8', '#B5342F', '#2B2B2B'] },
  };
  const MOTIONS = ['push', 'pull', 'pan', 'whip', 'pulse', 'shake', 'drift', 'impact'];
  const TRANSITIONS = ['cut', 'fade', 'wipeleft', 'slideleft', 'flash', 'iris'];

  const A = {
    project: null,
    projects: [],
    voices: [],
    templates: Object.keys(TEMPLATE_META),
    deps: null,
    step: 1,
    mode: 'original',
    selectedShotIdx: null,
    slideIdx: 0,
    lbIdx: 0,
    selectedVoiceId: '',
    flow: 'director',
    projectQuery: '',
    producingJob: null,
    get currentId() { return this.project?.id || ''; },
  };
  const a$ = (id) => document.getElementById(id);

  function setFlow(flow) {
    A.flow = flow === 'advanced' ? 'advanced' : 'director';
    const root = a$('view-aigc');
    root?.classList.toggle('aigc-mode-director', A.flow === 'director');
    root?.classList.toggle('aigc-mode-advanced', A.flow === 'advanced');
    const btn = a$('aigcToggleAdvanced');
    if (btn) btn.textContent = A.flow === 'director' ? '⚙️ 高级五步' : '🎯 导演模式';
    if (A.flow === 'director') {
      setStep(1);
      setDirectorStep(A.project ? (A.project.awaitScriptApproval ? 2 : 3) : 1);
    }
    if (A.project) aigcRenderReview(A.project);
  }

  function setDirectorStep(n) {
    const step = Math.min(3, Math.max(1, Number(n) || 1));
    document.querySelectorAll('#aigcDirectorNav [data-dir-step]').forEach(btn => {
      const s = Number(btn.dataset.dirStep);
      btn.classList.toggle('active', s === step);
      btn.classList.toggle('is-done', s < step);
    });
  }

  function setStep(stepNum) {
    const n = Math.min(5, Math.max(1, Number(stepNum) || 1));
    A.step = n;
    document.querySelectorAll('#aigcStepper [data-aigc-step]').forEach(btn => {
      btn.classList.toggle('active', Number(btn.dataset.aigcStep) === n);
    });
    document.querySelectorAll('#view-aigc [data-aigc-pane]').forEach(pane => {
      pane.classList.toggle('active', Number(pane.dataset.aigcPane) === n);
    });
  }

  function setMode(mode) {
    A.mode = mode === 'replicate' ? 'replicate' : 'original';
    document.querySelectorAll('#aigcModeSeg [data-aigc-mode]').forEach(btn => {
      btn.classList.toggle('active', btn.dataset.aigcMode === A.mode);
    });
    a$('aigcCardOriginal')?.classList.toggle('is-focus', A.mode === 'original');
    a$('aigcCardReplicate')?.classList.toggle('is-focus', A.mode === 'replicate');
  }

  function syncAspectUI(aspect) {
    const val = aspect === '9:16' ? '9:16' : '16:9';
    if (a$('aigcAspect')) a$('aigcAspect').value = val;
    document.querySelectorAll('#aigcAspectCards [data-aspect]').forEach(btn => {
      btn.classList.toggle('active', btn.dataset.aspect === val);
    });
    if (a$('aigcKpiAspect')) a$('aigcKpiAspect').textContent = val;
  }

  function renderTemplateCards(activeKey) {
    const select = a$('aigcTemplate');
    const grid = a$('aigcTemplateCards');
    const keys = Array.isArray(A.templates) && A.templates.length ? A.templates : Object.keys(TEMPLATE_META);
    if (select) {
      select.innerHTML = keys.map(k => {
        const meta = TEMPLATE_META[k] || { name: k, sub: '2D 模板' };
        return `<option value="${esc(k)}">${esc(meta.name)}（${esc(meta.sub)}）</option>`;
      }).join('');
      if (activeKey && keys.includes(activeKey)) select.value = activeKey;
    }
    const cur = activeKey || select?.value || 'black_gold_fable';
    if (grid) {
      grid.innerHTML = keys.map(k => {
        const meta = TEMPLATE_META[k] || { name: k, sub: '2D 模板', colors: ['#111827', '#3b82f6', '#64748b'] };
        return `<button type="button" class="aigc-tpl-card ${cur === k ? 'active' : ''}" data-tpl-key="${esc(k)}">
          <div class="aigc-tpl-swatches">${meta.colors.map(c => `<span class="aigc-swatch-dot" style="background:${c}"></span>`).join('')}</div>
          <b>${esc(meta.name)}</b>
          <small>${esc(meta.sub)}</small>
        </button>`;
      }).join('');
    }
    const meta = TEMPLATE_META[cur] || { name: cur };
    if (a$('aigcSummaryTplChip')) a$('aigcSummaryTplChip').textContent = meta.name;
  }

  function aigcRenderPackage(pkg = {}) {
    const box = a$('aigcPackageGrid');
    if (!box) return;
    box.innerHTML = FIELDS.map(([cn, en, ico]) => {
      const val = pkg[en] || '';
      return `<div class="aigc-pkg-card">
        <div class="aigc-pkg-head">
          <span class="aigc-pkg-title"><span class="aigc-pkg-ico">${ico}</span>${cn}</span>
          <span class="aigc-pkg-count" data-pkg-cnt="${en}">${val.length} 字</span>
        </div>
        <textarea class="aigc-pkg-input" rows="2" data-aigc-pkg="${en}" placeholder="输入${cn}…">${esc(val)}</textarea>
      </div>`;
    }).join('');
  }

  function aigcReadPackage() {
    const pkg = {};
    a$('aigcPackageGrid')?.querySelectorAll('[data-aigc-pkg]').forEach(el => { pkg[el.dataset.aigcPkg] = el.value.trim(); });
    return pkg;
  }

  function aigcRenderTimeline(items = []) {
    const body = a$('aigcTimelineBody');
    if (!body) return;
    if (!items.length) {
      body.innerHTML = '<tr><td colspan="10" class="muted" style="text-align:center;padding:18px">暂无分镜/字幕行，点击「＋ 加镜头」开始编排</td></tr>';
      return;
    }
    body.innerHTML = items.map((el, i) => {
      const motionVal = (el.params || {}).motion || 'push';
      const transVal = (el.params || {}).transition || 'cut';
      const mList = MOTIONS.includes(motionVal) ? MOTIONS : [...MOTIONS, motionVal];
      const tList = TRANSITIONS.includes(transVal) ? TRANSITIONS : [...TRANSITIONS, transVal];
      return `<tr data-aigc-row="${i}">
        <td><span class="aigc-row-badge">#${String(i + 1).padStart(2, '0')}</span></td>
        <td><select class="select small" data-f="type"><option value="shot" ${el.type === 'shot' ? 'selected' : ''}>镜头</option><option value="subtitle" ${el.type === 'subtitle' ? 'selected' : ''}>字幕</option><option value="sfx" ${el.type === 'sfx' ? 'selected' : ''}>音效</option><option value="visual" ${el.type === 'visual' ? 'selected' : ''}>画面</option></select></td>
        <td><input class="input small" type="number" step="0.05" data-f="start" value="${Number(el.start || 0)}" style="width:66px"></td>
        <td><input class="input small" type="number" step="0.05" data-f="end" value="${Number(el.end || 0)}" style="width:66px"></td>
        <td><input class="input small" data-f="text" value="${esc(el.text || '')}" style="min-width:170px"></td>
        <td><input class="input small" data-f="caption" value="${esc(el.caption || '')}" style="min-width:130px"></td>
        <td><input class="input small" data-f="template" value="${esc(el.template || '')}" style="width:108px"></td>
        <td><select class="select small" data-f="motion">${mList.map(m => `<option value="${esc(m)}" ${motionVal === m ? 'selected' : ''}>${esc(m)}</option>`).join('')}</select></td>
        <td><select class="select small" data-f="transition">${tList.map(t => `<option value="${esc(t)}" ${transVal === t ? 'selected' : ''}>${esc(t)}</option>`).join('')}</select></td>
        <td><div class="row-gap" style="flex-wrap:nowrap;gap:4px"><button type="button" class="btn small" data-aigc-redraw="${i + 1}" title="单镜重绘">重绘</button><button type="button" class="btn small danger" data-aigc-del="${i}" title="删除本行">✕</button></div></td>
      </tr>`;
    }).join('');
  }

  function aigcReadTimeline() {
    const rows = [...(a$('aigcTimelineBody')?.querySelectorAll('tr[data-aigc-row]') || [])];
    return rows.map((tr, i) => {
      const get = (f) => tr.querySelector(`[data-f="${f}"]`)?.value || '';
      const old = A.project?.timeline?.[i]?.params || {};
      return {
        id: `el_${String(i + 1).padStart(2, '0')}`,
        type: get('type') || 'shot',
        start: Number(get('start') || 0),
        end: Number(get('end') || 0),
        text: get('text'),
        caption: get('caption'),
        template: get('template'),
        params: { ...old, motion: get('motion') || 'push', transition: get('transition') || 'cut', seed: i + 1 },
      };
    });
  }

  function aigcReadGlobal() {
    const aspect = a$('aigcAspect')?.value || '16:9';
    return {
      aspect,
      width: aspect === '9:16' ? 720 : 1280,
      height: aspect === '9:16' ? 1280 : 720,
      duration: Number(a$('aigcDuration')?.value || 12),
      fps: Number(a$('aigcFps')?.value || 30),
      template: a$('aigcTemplate')?.value || 'black_gold_fable',
      style: a$('aigcStyle')?.value || '',
      palette: a$('aigcPalette')?.value || '',
      bgm: a$('aigcBgm')?.value || '',
      voice: a$('aigcVoiceName')?.value || 'zh-CN-YunyangNeural',
      subtitleStyle: a$('aigcSubtitleStyle')?.value || '',
      narration: a$('aigcNarrationText')?.value || '',
    };
  }

  function renderMultiTrack(p) {
    const box = a$('aigcMultiTrack');
    if (!box) return;
    const tl = p?.timeline || [];
    const shots = tl.filter(e => e.type === 'shot' || e.type === 'visual');
    const subs = tl.filter(e => e.type === 'subtitle');
    const maxEnd = Math.max(
      Number(p?.settings?.duration || 0),
      ...tl.map(e => Number(e.end || 0)),
      1
    );
    if (a$('aigcTrackSummary')) {
      a$('aigcTrackSummary').textContent = `${shots.length} 镜 · ${subs.length} 字幕 · ${maxEnd.toFixed(1)}s`;
    }
    const tickCount = 6;
    const ticks = Array.from({ length: tickCount + 1 }, (_, i) => {
      const pct = (i / tickCount) * 100;
      const sec = (maxEnd * i / tickCount).toFixed(1);
      return `<span class="aigc-mt-tick" style="left:${pct}%">${sec}s</span>`;
    }).join('');

    const shotClips = shots.map((sh, i) => {
      const st = Math.max(0, Number(sh.start || 0));
      const en = Math.max(st + 0.1, Number(sh.end || st + 1));
      const left = (st / maxEnd) * 100;
      const width = Math.max(2.2, ((en - st) / maxEnd) * 100);
      const sel = A.selectedShotIdx === i ? 'is-selected' : '';
      return `<button type="button" class="aigc-mt-clip shot ${i % 2 ? 'alt' : ''} ${sel}" data-mt-shot="${i}" style="left:${left.toFixed(2)}%;width:${Math.min(100 - left, width).toFixed(2)}%" title="SHOT #${String(i + 1).padStart(2, '0')} (${st.toFixed(2)}s - ${en.toFixed(2)}s) ${esc(sh.text || '')}">#${String(i + 1).padStart(2, '0')}</button>`;
    }).join('');

    const subClips = subs.map((sb, i) => {
      const st = Math.max(0, Number(sb.start || 0));
      const en = Math.max(st + 0.1, Number(sb.end || st + 1));
      const left = (st / maxEnd) * 100;
      const width = Math.max(2, ((en - st) / maxEnd) * 100);
      return `<div class="aigc-mt-clip sub" style="left:${left.toFixed(2)}%;width:${Math.min(100 - left, width).toFixed(2)}%" title="${st.toFixed(2)}s-${en.toFixed(2)}s ${esc(sb.text || sb.caption || '')}">${esc(sb.text || sb.caption || `字幕 ${i + 1}`)}</div>`;
    }).join('');

    const beatPins = shots.slice(1).map(sh => {
      const pct = (Math.max(0, Number(sh.start || 0)) / maxEnd) * 100;
      return `<span class="aigc-mt-beat-pin" style="left:${pct.toFixed(2)}%" title="强拍切点 ${Number(sh.start || 0).toFixed(2)}s"></span>`;
    }).join('');

    box.innerHTML = `
      <div class="aigc-mt-ruler">${ticks}</div>
      <div class="aigc-mt-row">
        <span class="aigc-mt-label">🎬 画面分镜</span>
        <div class="aigc-mt-lane">${shotClips || '<span class="muted" style="font-size:11px;padding:6px 10px;display:inline-block">暂无分镜轨道</span>'}</div>
      </div>
      <div class="aigc-mt-row">
        <span class="aigc-mt-label">💬 旁白字幕</span>
        <div class="aigc-mt-lane">${subClips || '<span class="muted" style="font-size:11px;padding:6px 10px;display:inline-block">Step 04 生成旁白后自动写入 Whisper 字幕轨</span>'}</div>
      </div>
      <div class="aigc-mt-row">
        <span class="aigc-mt-label">🎵 强拍锚点</span>
        <div class="aigc-mt-lane bgm"><div class="aigc-mt-bgm-wave"></div>${beatPins}</div>
      </div>`;
  }

  function renderShotInspector() {
    const box = a$('aigcShotInspector');
    if (!box || !A.project) return;
    const shots = (A.project.timeline || []).filter(e => e.type === 'shot' || e.type === 'visual');
    if (A.selectedShotIdx == null || !shots[A.selectedShotIdx]) {
      box.hidden = true;
      box.innerHTML = '';
      return;
    }
    const idx = A.selectedShotIdx;
    const sh = shots[idx];
    const motionVal = (sh.params || {}).motion || 'push';
    const transVal = (sh.params || {}).transition || 'cut';
    const mList = MOTIONS.includes(motionVal) ? MOTIONS : [...MOTIONS, motionVal];
    const tList = TRANSITIONS.includes(transVal) ? TRANSITIONS : [...TRANSITIONS, transVal];
    box.hidden = false;
    box.innerHTML = `
      <div class="aigc-ins-head">
        <b>🎯 正在精调 · SHOT #${String(idx + 1).padStart(2, '0')}（${Number(sh.start || 0).toFixed(2)}s – ${Number(sh.end || 0).toFixed(2)}s）</b>
        <div class="row-gap">
          <button type="button" class="btn small primary" id="aigcInsSaveRedraw">💾 保存并重绘本镜</button>
          <button type="button" class="btn small ghost" id="aigcInsClose">收起</button>
        </div>
      </div>
      <div class="aigc-ins-grid">
        <label class="aigc-field" style="grid-column:span 2"><span>画面 / 旁白内容</span><input class="input small" id="aigcInsText" value="${esc(sh.text || '')}"></label>
        <label class="aigc-field" style="grid-column:span 2"><span>字幕花字</span><input class="input small" id="aigcInsCap" value="${esc(sh.caption || '')}"></label>
        <label class="aigc-field"><span>起始(s)</span><input class="input small" type="number" step="0.05" id="aigcInsStart" value="${Number(sh.start || 0)}"></label>
        <label class="aigc-field"><span>结束(s)</span><input class="input small" type="number" step="0.05" id="aigcInsEnd" value="${Number(sh.end || 0)}"></label>
        <label class="aigc-field"><span>运镜方式</span><select class="select small" id="aigcInsMotion">${mList.map(m => `<option value="${esc(m)}" ${motionVal === m ? 'selected' : ''}>${esc(m)}</option>`).join('')}</select></label>
        <label class="aigc-field"><span>转场效果</span><select class="select small" id="aigcInsTrans">${tList.map(t => `<option value="${esc(t)}" ${transVal === t ? 'selected' : ''}>${esc(t)}</option>`).join('')}</select></label>
      </div>`;
    a$('aigcInsClose')?.addEventListener('click', () => {
      A.selectedShotIdx = null;
      highlightSelectedShot();
      renderShotInspector();
    });
    a$('aigcInsSaveRedraw')?.addEventListener('click', async () => {
      sh.text = a$('aigcInsText')?.value || '';
      sh.caption = a$('aigcInsCap')?.value || '';
      sh.start = Number(a$('aigcInsStart')?.value || 0);
      sh.end = Number(a$('aigcInsEnd')?.value || 0);
      sh.params = { ...(sh.params || {}), motion: a$('aigcInsMotion')?.value || 'push', transition: a$('aigcInsTrans')?.value || 'cut' };
      aigcRenderTimeline(A.project.timeline || []);
      await aigcSaveProject({ timeline: A.project.timeline });
      await triggerSingleRedraw(idx + 1, sh);
    });
  }

  function highlightSelectedShot() {
    document.querySelectorAll('#aigcMultiTrack [data-mt-shot]').forEach(el => {
      el.classList.toggle('is-selected', Number(el.dataset.mtShot) === A.selectedShotIdx);
    });
    document.querySelectorAll('#aigcStoryboardWall .aigc-shot').forEach((el, i) => {
      el.classList.toggle('is-selected', i === A.selectedShotIdx);
    });
  }

  function renderMonitor(p) {
    const prev = a$('aigcRenderPreview');
    if (!prev) return;
    const isPortrait = (p?.settings?.aspect || '16:9') === '9:16';
    const vpClass = isPortrait ? 'aigc-viewport is-portrait' : 'aigc-viewport is-landscape';
    const dlBtn = a$('aigcDownloadMp4');
    const modeBadge = a$('aigcMonitorMode');
    const frames = p?.storyboard || [];

    if (p?.render?.url) {
      if (modeBadge) { modeBadge.textContent = '成片已就绪'; modeBadge.className = 'aigc-monitor-badge live'; }
      if (dlBtn) { dlBtn.hidden = false; dlBtn.href = p.render.url; dlBtn.download = `${p.id || 'aigc'}_2d.mp4`; }
      const streams = p.render.ffprobe?.streams || [];
      const vStream = streams.find(s => s.codec_type === 'video');
      const aStream = streams.find(s => s.codec_type === 'audio');
      const chips = [];
      if (vStream) {
        if (vStream.codec_name) chips.push(String(vStream.codec_name).toUpperCase());
        if (vStream.width && vStream.height) chips.push(`${vStream.width}×${vStream.height}`);
        if (vStream.r_frame_rate) {
          const [n, d] = String(vStream.r_frame_rate).split('/').map(Number);
          chips.push(`${d ? Math.round(n / d) : vStream.r_frame_rate} fps`);
        }
      }
      if (aStream) {
        if (aStream.codec_name) chips.push(String(aStream.codec_name).toUpperCase());
        if (aStream.sample_rate) chips.push(`${(Number(aStream.sample_rate) / 1000).toFixed(1)}kHz`);
        if (aStream.channels) chips.push(`${aStream.channels}ch`);
      }
      const rRes = p.render.result || {};
      const qc = p.render.qc || p.qcReport || null;
      if (qc && qc.stylePackName) chips.push(`画风 ${qc.stylePackName}`);
      if (rRes.sfxCount) chips.push(`SFX ${rRes.sfxCount}轨`);
      if (rRes.pacingSplits) chips.push(`节奏切片 +${rRes.pacingSplits}`);
      const qcHtml = qc ? `
        <div class="aigc-qc-panel" style="margin-top:8px;padding:8px 10px;border-radius:8px;background:rgba(255,255,255,.04);border:1px solid ${qc.passed ? 'rgba(52,211,153,.35)' : 'rgba(248,113,113,.45)'};font-size:12px;">
          <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:4px;">
            <strong>${qc.passed ? '✅ Auto-QC 质检通过' : '⚠️ Auto-QC 存在告警'}</strong>
            <span>${qc.passedCount}/${qc.totalCount} · ${qc.score}分</span>
          </div>
          <div style="display:flex;flex-wrap:wrap;gap:6px;">
            ${(qc.checks || []).map(c => `<span title="${esc(c.detail || '')}" style="padding:2px 6px;border-radius:4px;background:${c.passed ? 'rgba(16,185,129,.16)' : 'rgba(239,68,68,.2)'};color:${c.passed ? '#6ee7b7' : '#fca5a5'}">${c.passed ? '✓' : '✗'} ${esc(c.label)}</span>`).join('')}
          </div>
        </div>` : '';
      prev.innerHTML = `
        <div class="${vpClass}">
          <video controls preload="metadata" src="${esc(p.render.url)}"></video>
        </div>
        ${chips.length ? `<div class="aigc-media-specs">${chips.map(c => `<span>${esc(c)}</span>`).join('')}</div>` : ''}
        ${qcHtml}`;
      return;
    }

    if (dlBtn) dlBtn.hidden = true;
    if (frames.length) {
      if (modeBadge) { modeBadge.textContent = `分镜轮播 · ${frames.length} 镜`; modeBadge.className = 'aigc-monitor-badge'; }
      A.slideIdx = ((A.slideIdx % frames.length) + frames.length) % frames.length;
      const cur = frames[A.slideIdx];
      prev.innerHTML = `
        <div class="${vpClass}">
          <img src="${esc(cur.url)}" alt="SHOT ${cur.index}" data-lb-open="${A.slideIdx}" style="cursor:zoom-in">
          <span class="aigc-shot-num">#${String(cur.index).padStart(2, '0')}</span>
          <span class="aigc-shot-tc">${Number(cur.start || 0).toFixed(2)}s – ${Number(cur.end || 0).toFixed(2)}s</span>
        </div>
        <div class="aigc-slide-controls">
          <button type="button" class="btn small" id="aigcSlidePrev">← 上一镜</button>
          <span>第 ${A.slideIdx + 1} / ${frames.length} 镜</span>
          <button type="button" class="btn small" id="aigcSlideNext">下一镜 →</button>
        </div>
        <div class="aigc-slide-caption">${esc(cur.text || cur.caption || '点击大图可进入高清审片灯箱')}</div>`;
      a$('aigcSlidePrev')?.addEventListener('click', () => { A.slideIdx -= 1; renderMonitor(A.project); });
      a$('aigcSlideNext')?.addEventListener('click', () => { A.slideIdx += 1; renderMonitor(A.project); });
      return;
    }

    if (modeBadge) { modeBadge.textContent = '待预演'; modeBadge.className = 'aigc-monitor-badge'; }
    prev.innerHTML = `
      <div class="${vpClass}">
        <div class="aigc-empty-stage">
          <span>🎬</span>
          <b>演播预览区就绪</b>
          <small>在左侧完成「分镜预演」或「2D 渲染」后，<br>成片播放器与分镜轮播将在此实时呈现</small>
        </div>
      </div>`;
  }

  function updateStepperBadges(p) {
    if (!p) return;
    const hasPkg = !!(p.package && Object.values(p.package).some(Boolean));
    const gate = !!p.awaitScriptApproval;
    const approved = p.scriptApproval?.status === 'approved';
    const hasWall = (p.storyboard || []).length > 0;
    const hasAudio = !!p.narration?.url;
    const hasRender = !!p.render?.url;

    const states = {
      1: { done: hasPkg, locked: false },
      2: { done: approved || ((p.timeline || []).length > 0 && !gate), locked: false },
      3: { done: hasWall, locked: gate },
      4: { done: hasAudio, locked: false },
      5: { done: hasRender, locked: gate },
    };
    document.querySelectorAll('#aigcStepper [data-aigc-step]').forEach(btn => {
      const s = Number(btn.dataset.aigcStep);
      const st = states[s] || {};
      btn.classList.toggle('is-done', !!st.done);
      btn.classList.toggle('is-locked', !!st.locked);
      const badge = btn.querySelector('[data-step-badge]');
      if (badge) {
        if (st.locked) badge.textContent = '🔒';
        else if (st.done) badge.textContent = '✓';
        else badge.textContent = String(s).padStart(2, '0');
      }
    });
  }

  function openLightbox(idx) {
    const frames = A.project?.storyboard || [];
    if (!frames.length) return;
    A.lbIdx = ((idx % frames.length) + frames.length) % frames.length;
    const f = frames[A.lbIdx];
    if (a$('aigcLbTitle')) a$('aigcLbTitle').textContent = `SHOT #${String(f.index).padStart(2, '0')}（${A.lbIdx + 1} / ${frames.length}）`;
    if (a$('aigcLbTime')) a$('aigcLbTime').textContent = `${Number(f.start || 0).toFixed(2)}s – ${Number(f.end || 0).toFixed(2)}s`;
    if (a$('aigcLbImg')) a$('aigcLbImg').src = f.url;
    if (a$('aigcLbText')) a$('aigcLbText').textContent = f.text || '—';
    if (a$('aigcLbCap')) a$('aigcLbCap').textContent = f.caption ? `字幕花字：${f.caption}` : '';
    if (a$('aigcLightbox')) a$('aigcLightbox').hidden = false;
  }

  function closeLightbox() {
    if (a$('aigcLightbox')) a$('aigcLightbox').hidden = true;
  }

  function aigcRenderProject(p) {
    A.project = p;
    if (!p) return;
    if (a$('aigcIdea')) a$('aigcIdea').value = p.idea || '';
    aigcRenderPackage(p.package || {});

    const s = p.settings || {};
    syncAspectUI(s.aspect || '16:9');
    if (a$('aigcDuration')) a$('aigcDuration').value = s.duration ?? 12;
    if (a$('aigcFps')) a$('aigcFps').value = s.fps ?? 30;
    renderTemplateCards(s.template || 'black_gold_fable');
    if (a$('aigcStyle')) a$('aigcStyle').value = s.style || '';
    if (a$('aigcPalette')) a$('aigcPalette').value = s.palette || '';
    if (a$('aigcBgm')) a$('aigcBgm').value = s.bgm || '';
    if (a$('aigcVoiceName')) a$('aigcVoiceName').value = s.voice || 'zh-CN-YunyangNeural';
    if (a$('aigcSubtitleStyle')) a$('aigcSubtitleStyle').value = s.subtitleStyle || '';
    if (a$('aigcNarrationText')) a$('aigcNarrationText').value = s.narration || '';
    if (a$('aigcDuckingReadonly')) a$('aigcDuckingReadonly').value = `${s.duckingDb ?? -9} dB / ${s.duckingFade ?? 0.18}s`;

    setMode(p.beatSync ? 'replicate' : 'original');
    aigcRenderTimeline(p.timeline || []);

    // 分镜墙
    const frames = p.storyboard || [];
    const wall = a$('aigcStoryboardWall');
    if (wall) {
      wall.classList.toggle('is-portrait', (s.aspect || '16:9') === '9:16');
      wall.innerHTML = frames.length ? frames.map((f, idx) => `
        <article class="aigc-shot ${A.selectedShotIdx === idx ? 'is-selected' : ''}" data-shot-card="${idx}">
          <div class="aigc-shot-thumb" data-lb-open="${idx}">
            <img src="${esc(f.url)}" alt="SHOT ${f.index}" loading="lazy">
            <span class="aigc-shot-num">#${String(f.index).padStart(2, '0')}</span>
            <span class="aigc-shot-tc">${Number(f.start || 0).toFixed(2)}s – ${Number(f.end || 0).toFixed(2)}s</span>
          </div>
          <div class="aigc-shot-body">
            <div class="aigc-shot-desc" title="${esc(f.text || '')}">${esc(f.text || f.caption || '—')}</div>
            <div class="aigc-shot-actions">
              <button type="button" class="btn small ghost" data-lb-open="${idx}">🔍 大图预览</button>
              <button type="button" class="btn small" data-aigc-redraw="${f.index}">🔄 单镜重绘</button>
            </div>
          </div>
        </article>`).join('') : '<div class="empty-box" style="grid-column:1/-1;text-align:center;padding:28px">尚未生成分镜图，点击右上角「🎨 生成 / 刷新分镜图」先预演每一镜画面。</div>';
    }

    const wallUrl = `/api/aigc/projects/${encodeURIComponent(p.id)}/wall`;
    const link = a$('aigcWallLink');
    if (link) { link.hidden = !frames.length; link.href = wallUrl; }
    const asideLink = a$('aigcAsideWallLink');
    if (asideLink) { asideLink.hidden = !frames.length; asideLink.href = wallUrl; }

    // 脚本门禁横幅与审核列表
    const gate = !!p.awaitScriptApproval;
    const sa = p.scriptApproval || {};
    const banner = a$('aigcGateBanner');
    if (banner) {
      banner.classList.toggle('is-locked', gate);
      banner.classList.toggle('is-approved', !gate && sa.status === 'approved');
    }
    if (a$('aigcGateIcon')) a$('aigcGateIcon').textContent = gate ? '⚠️' : (sa.status === 'approved' ? '✅' : '✓');
    if (a$('aigcGateTitle')) a$('aigcGateTitle').textContent = gate
      ? '脚本待核对（分镜与渲染门禁生效）'
      : (sa.status === 'approved' ? '脚本已定稿（已解锁分镜与成片渲染）' : '脚本状态：自由创作模式');
    if (a$('aigcGateDesc')) a$('aigcGateDesc').textContent = gate
      ? '请核对下方逐句旁白，确认无误后点击右侧按钮解除门禁并进入分镜预演'
      : (sa.status === 'approved'
        ? `已核对 ${(sa.lines || []).length} 句脚本${sa.approvedAt ? ' · 定稿于 ' + sa.approvedAt : ''}`
        : '支持随时增删改时间轴镜头并直接生成分镜预演');
    if (a$('aigcApproveScript')) a$('aigcApproveScript').hidden = !gate;
    if (a$('aigcStep3LockNotice')) a$('aigcStep3LockNotice').hidden = !gate;

    const rev = a$('aigcScriptReview');
    if (rev) {
      rev.hidden = !(gate || (sa.lines && sa.lines.length));
      rev.innerHTML = (sa.lines || []).length
        ? `<b>${gate ? '📋 待核对逐句脚本（共 ' + sa.lines.length + ' 句）' : '✅ 已定稿逐句脚本（共 ' + sa.lines.length + ' 句）'}</b>
           <ol>${sa.lines.map(l => `<li>${esc(l)}</li>`).join('')}</ol>`
        : '';
    }

    // 强拍与复刻信息
    const beat = a$('aigcBeatInfo');
    if (beat) {
      beat.textContent = p.beatSync
        ? `强拍 ${p.beatSync.peakCount} 个 · ${p.beatSync.shotCount} 镜 · 最大卡点误差 ${Number(p.beatSync.maxCutError || 0).toFixed(2)}s · -9dB/0.18s Ducking`
        : '出片前先逐镜审片，支持单镜重绘与高清灯箱大图预览';
    }
    if (a$('aigcBeatErrBadge')) {
      if (p.beatSync) {
        const err = Number(p.beatSync.maxCutError || 0);
        a$('aigcBeatErrBadge').textContent = `实测最大误差 ${err.toFixed(2)}s ${err <= 0.05 ? '≤ 0.05s ✓' : ''}`;
        a$('aigcBeatErrBadge').className = err <= 0.05 ? 'badge ok' : 'badge warn';
      } else {
        a$('aigcBeatErrBadge').textContent = '目标卡点误差 ≤ 0.05s';
        a$('aigcBeatErrBadge').className = 'badge';
      }
    }

    // Step 04 配音产物预览
    const narBox = a$('aigcNarrationAudioBox');
    if (narBox) {
      if (p.narration?.url) {
        narBox.hidden = false;
        narBox.innerHTML = `
          <div><b>🎧 已生成旁白混音</b> <span class="muted">${esc(p.narration.voiceName || '')} · ${(p.narration.subtitles || []).length} 条 Whisper 字幕</span></div>
          <audio controls src="${esc(p.narration.url)}"></audio>`;
      } else {
        narBox.hidden = true;
      }
    }

    // Step 05 规格标签
    const specsBox = a$('aigcRenderSpecs');
    if (specsBox) {
      const resTxt = (s.aspect || '16:9') === '9:16' ? '720×1280 竖屏' : '1280×720 横屏';
      const shotCount = (p.timeline || []).filter(e => e.type === 'shot' || e.type === 'visual').length;
      specsBox.innerHTML = `<span>H.264 ${resTxt}</span><span>${s.fps || 30} fps</span><span>AAC 44.1kHz</span><span>${shotCount} 镜</span>`;
    }

    // 摘要 KPI & 标题
    const shotTotal = frames.length || (p.timeline || []).filter(e => e.type === 'shot' || e.type === 'visual').length;
    if (a$('aigcSummaryTitle')) a$('aigcSummaryTitle').textContent = p.name || p.idea || p.id;
    if (a$('aigcStageHint')) a$('aigcStageHint').textContent = `阶段：${p.stage || 'package'} · ${p.id}`;
    if (a$('aigcKpiDuration')) a$('aigcKpiDuration').textContent = `${Number(s.duration || 0).toFixed(1)}s`;
    if (a$('aigcKpiShots')) a$('aigcKpiShots').textContent = `${shotTotal} 镜`;
    if (a$('aigcKpiGate')) a$('aigcKpiGate').textContent = gate ? '待核对' : (sa.status === 'approved' ? '已定稿' : '自由');
    if (a$('aigcSourceHint')) {
      a$('aigcSourceHint').textContent = p.llmMeta?.model
        ? `${p.llmMeta.model} · ${p.source === 'llm' ? 'LLM 在线' : '本地生成'}`
        : '准备就绪';
    }

    // 折叠 JSON 快照（默认收起，不霸占主界面）
    if (a$('aigcJsonSnapshot')) {
      a$('aigcJsonSnapshot').textContent = JSON.stringify({
        id: p.id, name: p.name, settings: p.settings, package: p.package, timeline: p.timeline,
      }, null, 2);
    }

    // 同步内置音色选中态
    document.querySelectorAll('#aigcBuiltinVoices [data-builtin-voice]').forEach(btn => {
      btn.classList.toggle('active', !A.selectedVoiceId && btn.dataset.builtinVoice === (s.voice || 'zh-CN-YunyangNeural'));
    });

    renderMultiTrack(p);
    renderShotInspector();
    renderMonitor(p);
    updateStepperBadges(p);
    aigcRenderVoiceList();
    aigcRenderReview(p);
  }

  function aigcRenderVoiceList() {
    const box = a$('aigcVoiceList');
    if (!box) return;
    box.innerHTML = A.voices.length ? A.voices.map(v => {
      const sel = A.selectedVoiceId === v.id ? 'is-selected' : '';
      return `<div class="aigc-voice-card ${sel}" data-voice-id="${esc(v.id)}">
        <div class="aigc-vc-head">
          <b>${esc(v.name)}</b>
          <span class="badge ${v.engine === 'f5-tts' ? 'ok' : 'blue'}">${v.engine === 'f5-tts' ? 'F5-TTS 克隆' : 'edge-tts 兜底'}</span>
        </div>
        <small>${esc(v.neuralVoice || 'zh-CN-YunyangNeural')}${v.duration ? ` · 参考时长 ${Number(v.duration).toFixed(1)}s` : ''}</small>
        ${v.referencePath ? `<audio controls src="/api/aigc/file/voices/${encodeURIComponent(v.referencePath.split('/').pop())}"></audio>` : ''}
      </div>`;
    }).join('') : '<div class="muted" style="grid-column:1/-1;font-size:12px;padding:6px 0">暂无自定义克隆音色，当前将自动使用上方选中的内置神经旁白。</div>';
  }

  function aigcRenderJobs(jobs = []) {
    const box = a$('aigcJobs');
    if (a$('aigcJobsCount')) a$('aigcJobsCount').textContent = `${jobs.length} 条记录`;
    if (!box) return;
    box.innerHTML = jobs.slice(0, 12).map(j => {
      const stClass = j.status === 'done' ? 'ok' : (j.status === 'failed' ? 'warn' : 'blue');
      const errFull = j.error ? String(j.error) : '';
      const errShort = errFull.length > 72 ? errFull.slice(0, 72) + '…' : errFull;
      return `<div class="aigc-job-row">
        <div class="aigc-job-left">
          <span class="badge ${stClass}">${esc(j.status)} ${j.progress ?? 0}%</span>
          <b>${esc(j.jobType || j.kind)}</b>
          <span class="muted">${esc(j.message || '')}</span>
          ${errFull ? `<span class="badge warn" title="${esc(errFull)}" style="max-width:340px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">❌ ${esc(errShort)}</span>` : ''}
        </div>
        <code>${esc(j.id)}</code>
      </div>`;
    }).join('') || '<p class="muted">暂无渲染与生成任务记录</p>';
  }

  function aigcReviewSource(p) {
    const shots = (p?.timeline || []).filter(e => e.type === 'shot' || e.type === 'visual');
    const metas = (p?.scriptApproval || {}).shots || [];
    return shots.map((sh, i) => {
      const m = metas[i] || {};
      const pr = sh.params || {};
      return {
        visual: sh.visual || m.visual || sh.text || '',
        narration: sh.text || m.narration || '',
        caption: sh.caption || m.caption || '',
        shotType: sh.shotType || m.shotType || pr.tag || '中景',
        scene: pr.scene || m.scene || '',
        variant: pr.variant || m.variant || '',
        layout: pr.layout || m.layout || 'wide',
        art: pr.art || m.art || 'halo',
        sceneData: pr.sceneData || null,
        motion: pr.motion || m.motion || 'push',
        transition: pr.transition || m.transition || 'cut',
        start: Number(sh.start || 0),
        end: Number(sh.end || 0),
        prompt: sh.prompt || m.prompt || '',
      };
    });
  }

  const CINEMA_SCENE_OPTIONS = [
    ['', '🤖 智能匹配场景'],
    ['tarot_fan', '🃏 悬念牌阵翻牌'],
    ['council_table', '🪑 群像长桌全景'],
    ['crowd_pressure', '👥 群情压迫正打'],
    ['hero_closeup', '🎭 主角孤立反打'],
    ['metric_chart', '📈 动态数据大屏'],
    ['redlines_converge', '🕸️ 多方红线汇聚'],
    ['stamp_notice', '🔏 红头通知盖章'],
    ['ledger_breakdown', '📊 利润对比拆解表'],
    ['flow_compare', '🔀 三段真相链路'],
    ['vote_checks', '☑️ 多票连勾表决'],
    ['phone_alert', '📱 手机群聊弹窗'],
    ['snow_walk', '❄️ 雪夜独行远景'],
    ['finale_card', '✨ 黑底鎏金落版'],
    ['media_showcase', '🖼️ 素材底图运镜'],
  ];

  function aigcRenderReview(p) {
    const card = a$('aigcReviewCard');
    const prod = a$('aigcProductionCard');
    if (!card || !prod || !p) return;
    const sa = p.scriptApproval || {};
    const pending = !!p.awaitScriptApproval || sa.status === 'pending';
    const hasReview = pending || (Array.isArray(sa.lines) && sa.lines.length > 0) || !!p.autoMode;
    card.hidden = !hasReview;
    if (hasReview) {
      const meta = p.settings || {};
      const tplName = (TEMPLATE_META[meta.template] || {}).name || meta.template || '自动选择';
      if (a$('aigcReviewSummary')) {
        a$('aigcReviewSummary').textContent = `${sa.intentSummary || p.idea || ''} · 方向：${p.direction || sa.direction || '自定义'} · ${Number(meta.duration || 0).toFixed(1)}s · ${meta.aspect || '9:16'} · ${tplName} · ${meta.voice || '自动音色'}。核对下方逐镜画面、台词与花字后再开始制作。`;
      }
      if (a$('aigcReviewGateBadge')) {
        a$('aigcReviewGateBadge').textContent = pending ? '🔒 待你确认' : '✅ 已定稿';
        a$('aigcReviewGateBadge').className = pending ? 'badge warn' : 'badge ok';
      }
      const checks = a$('aigcIntentCheck');
      if (checks) {
        checks.innerHTML = [
          `<span class="aigc-intent-chip">原意：${esc(sa.intentSummary || p.idea || '')}</span>`,
          ...(sa.intentCheck || []).map(c => `<span class="aigc-intent-chip">${c.covered === false ? '⚠️' : '✓'} ${esc(c.point || '')}</span>`),
        ].join('');
      }
      const rows = aigcReviewSource(p);
      const body = a$('aigcReviewShots');
      if (body) {
        body.innerHTML = rows.map((r, i) => `
          <tr data-ri="${i}">
            <td><span class="aigc-row-badge">#${String(i + 1).padStart(2, '0')}</span>
              <input type="hidden" data-rf="start" value="${r.start}"><input type="hidden" data-rf="end" value="${r.end}"></td>
            <td class="muted">${Math.max(0, r.end - r.start).toFixed(2)}s</td>
            <td data-col="shot">
              <select class="select small" data-rf="scene" title="2.5D 电影级动画场景">${CINEMA_SCENE_OPTIONS.map(([k, lbl]) => `<option value="${k}" ${r.scene === k ? 'selected' : ''}>${lbl}</option>`).join('')}</select>
              <input type="hidden" data-rf="variant" value="${esc(r.variant || '')}">
              <input type="hidden" data-rf="layout" value="${esc(r.layout || 'wide')}">
              <input type="hidden" data-rf="art" value="${esc(r.art || 'halo')}">
              <select class="select small" data-rf="shotType">${['特写', '近景', '中景', '全景', '分屏', '落版'].map(x => `<option value="${x}" ${r.shotType === x ? 'selected' : ''}>${x}</option>`).join('')}</select>
              <select class="select small" data-rf="motion">${['push', 'pull', 'pan', 'whip', 'pulse', 'shake', 'impact', 'drift'].map(x => `<option value="${x}" ${r.motion === x ? 'selected' : ''}>${x}</option>`).join('')}</select>
              <select class="select small" data-rf="transition">${['cut', 'fade', 'wipeleft', 'slideleft', 'flash'].map(x => `<option value="${x}" ${r.transition === x ? 'selected' : ''}>${x}</option>`).join('')}</select>
            </td>
            <td data-col="visual"><textarea class="textarea small" rows="2" data-rf="visual">${esc(r.visual)}</textarea></td>
            <td data-col="narration"><textarea class="textarea small" rows="2" data-rf="narration">${esc(r.narration)}</textarea></td>
            <td data-col="caption"><textarea class="textarea small" rows="2" data-rf="caption">${esc(r.caption)}</textarea></td>
            <td><button type="button" class="btn small" data-aigc-rewrite-shot="${i + 1}" title="让 AI 只重写这一镜">✨ AI 重写</button></td>
          </tr>`).join('') || '<tr><td colspan="7" class="muted" style="text-align:center;padding:16px">暂无分镜，请重新润色</td></tr>';
      }
      if (a$('aigcApproveAndProduce')) a$('aigcApproveAndProduce').textContent = pending ? '✅ 确认脚本，开始全自动制作视频' : '🎬 重新确认并按定稿重做视频';
    }
    const showProd = !!(p.render?.url) || !!A.productionActive;
    prod.hidden = !showProd;
    if (showProd) {
      const dl = a$('aigcProductionDownload');
      const badge = a$('aigcProductionBadge');
      const fill = a$('aigcProductionFill');
      const desc = a$('aigcProductionDesc');
      if (p.render?.url) {
        if (badge) { badge.textContent = '✅ 成片已就绪'; badge.className = 'badge ok'; }
        if (fill) fill.style.width = '100%';
        if (dl) { dl.hidden = false; dl.href = p.render.url; dl.download = `${p.id}_2d.mp4`; }
        const vs = (p.render.ffprobe?.streams || []).find(s => s.codec_type === 'video');
        if (desc) desc.textContent = `成片完成 · ${vs?.width || '?'}×${vs?.height || '?'} · ${Number(p.render.result?.duration || 0).toFixed(1)}s · ${p.render.result?.shots || 0} 镜 · Audio-First 配音排轴`;
      } else {
        if (badge) { badge.textContent = '⏳ 全自动制作中'; badge.className = 'badge blue'; }
        if (dl) dl.hidden = true;
        if (desc) desc.textContent = 'Audio-First 逐句配音测时 → 反推精确时间轴 → 生成分镜画面 → 合成 MP4，无需再点下一步';
      }
    }
  }

  function aigcReadReviewPayload() {
    const prevShots = (A.project?.timeline || []).filter(e => e.type === 'shot' || e.type === 'visual');
    const rows = [...(a$('aigcReviewShots')?.querySelectorAll('tr[data-ri]') || [])];
    const shots = rows.map((tr, i) => {
      const g = (f) => tr.querySelector(`[data-rf="${f}"]`)?.value || '';
      const prev = prevShots[i] || {};
      const pp = prev.params || {};
      return {
        visual: g('visual').trim(), narration: g('narration').trim(), caption: g('caption').trim(),
        shotType: g('shotType'), scene: g('scene') || '', variant: g('variant') || pp.variant || '',
        layout: g('layout') || pp.layout || 'wide', art: g('art') || pp.art || 'halo',
        sceneData: pp.sceneData || null,
        motion: g('motion'), transition: g('transition'),
        start: Number(g('start') || 0), end: Number(g('end') || 0), weight: 1.0,
        prompt: prev.prompt || g('visual').trim(),
      };
    });
    const first = prevShots[0] || {};
    const tpl = first.template || A.project?.settings?.template || A.project?.template || 'black_gold_fable';
    const timeline = shots.map((s, i) => {
      const params = { motion: s.motion, transition: s.transition, layout: s.layout, art: s.art, tag: s.shotType, seed: i + 1 };
      if (s.scene) params.scene = s.scene;
      if (s.variant) params.variant = s.variant;
      if (s.sceneData) params.sceneData = s.sceneData;
      return {
        id: `el_${String(i + 1).padStart(2, '0')}`, type: 'shot',
        start: s.start, end: s.end, text: s.narration, caption: s.caption,
        visual: s.visual, prompt: s.prompt, shotType: s.shotType, asset: (prevShots[i] || {}).asset || '', template: tpl,
        params,
      };
    });
    return { timeline, shots, lines: shots.map(s => s.narration).filter(Boolean) };
  }

  function aigcShowLlmError(msg) {
    const box = a$('aigcLlmError');
    if (!box) return;
    box.hidden = false;
    box.innerHTML = `${esc(msg)}\n` +
      '<a href="#" id="aigcGoApiConfig">→ 前往「API 配置中心」更换可用对话 LLM</a>';
    a$('aigcGoApiConfig')?.addEventListener('click', (e) => { e.preventDefault(); switchView('api'); });
  }

  function aigcClearLlmError() {
    const box = a$('aigcLlmError');
    if (box) { box.hidden = true; box.innerHTML = ''; }
  }

  async function aigcDirectorGenerate() {
    const theme = a$('aigcTheme')?.value.trim() || '';
    const duration = Number(a$('aigcDurationTarget')?.value || 0);
    const direction = a$('aigcDirection')?.value.trim() || '';
    if (!theme || !duration || !direction) return toast('主题、目标时长、优化方向 3 项都要填写', 4000);
    aigcClearLlmError();
    const btn = a$('aigcDirectorGenerate');
    if (btn) { btn.disabled = true; btn.textContent = '✨ AI 导演润色与逐镜写稿中…'; }
    try {
      const res = await api('/api/aigc/ideas/auto-direct', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ theme, duration, direction }),
      });
      A.selectedShotIdx = null;
      A.slideIdx = 0;
      A.project = res.project;
      await aigcLoad(true);
      setDirectorStep(2);
      if (a$('aigcDirectorSource')) a$('aigcDirectorSource').textContent = `${res.llmMeta?.model || 'AI'} · 待核对`;
      toast('✅ AI 已生成逐镜分镜与脚本，请核对后再制作视频', 4500);
    } catch (err) {
      aigcShowLlmError(err.message || String(err));
      toast('AI 润色失败，已停止，未生成视频', 6000);
    } finally {
      if (btn) { btn.disabled = false; btn.textContent = '✨ AI 润色并生成分镜核对单'; }
    }
  }

  async function aigcApproveAndProduce() {
    if (!A.currentId) return toast('请先生成分镜核对单');
    const payload = aigcReadReviewPayload();
    if (!payload.lines.length) return toast('核对单里没有台词，请先补充');
    const btn = a$('aigcApproveAndProduce');
    if (btn) { btn.disabled = true; btn.textContent = '⏳ 提交定稿并启动全自动流水线…'; }
    try {
      await api(`/api/aigc/projects/${encodeURIComponent(A.currentId)}`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ timeline: payload.timeline, scriptApproval: { lines: payload.lines, shots: payload.shots } }),
      });
      const approved = await api(`/api/aigc/projects/${encodeURIComponent(A.currentId)}/script/approve`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({}),
      });
      aigcRenderProject(approved.project);
      setDirectorStep(3);
      A.productionActive = true;
      aigcRenderReview(approved.project);
      const res = await api(`/api/aigc/projects/${encodeURIComponent(A.currentId)}/auto-produce`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({}),
      });
      const fill = a$('aigcProductionFill');
      const status = a$('aigcJobStatus');
      for (let i = 0; i < 600; i++) {
        const { job } = await api(`/api/aigc/jobs/${encodeURIComponent(res.jobId)}`);
        const pct = Math.max(0, Math.min(100, Number(job.progress || 0)));
        if (fill) fill.style.width = `${pct}%`;
        if (status) status.textContent = `${job.jobType || '全自动制作'} · ${job.status} ${pct}%${job.message ? ' · ' + job.message : ''}`;
        if (job.status === 'done' || job.status === 'failed') {
          A.productionActive = false;
          await aigcLoad(true);
          if (job.status === 'failed') toast(`制作失败：${job.error || '未知错误'}`, 7000);
          else toast('✅ 全自动成片完成，可在右侧监视器播放与下载', 4500);
          return;
        }
        await new Promise(r => setTimeout(r, 1200));
      }
      A.productionActive = false;
      toast('制作超时，请点击刷新查看任务状态', 6000);
    } catch (err) {
      A.productionActive = false;
      if (String(err.message || '').includes('LLM')) aigcShowLlmError(err.message);
      toast('制作启动失败：' + err.message, 6000);
    } finally {
      if (btn) { btn.disabled = false; btn.textContent = '✅ 确认脚本，开始全自动制作视频'; }
    }
  }

  function updateCapabilityPills(deps = {}) {
    const setCap = (id, ok, warn) => {
      const el = a$(id);
      if (!el) return;
      el.classList.remove('ok', 'warn');
      if (ok) el.classList.add('ok');
      else if (warn) el.classList.add('warn');
    };
    setCap('aigcCapWhisper', !!deps.whisperCpp?.available, true);
    setCap('aigcCapTts', !!(deps.edgeTts?.available || deps.f5Tts?.available), true);
    setCap('aigcCapRender', !!((deps.chrome25d?.available || deps.swiftRenderer?.available) && deps.ffmpeg?.available), true);
    if (a$('aigcCapRender')) {
      a$('aigcCapRender').innerHTML = `<i class="aigc-cap-dot"></i>${deps.chrome25d?.available ? '2.5D 电影级 30fps' : '2D 渲染'}`;
    }
    if (a$('aigcWhisperSyncTag')) {
      a$('aigcWhisperSyncTag').textContent = deps.whisperCpp?.available
        ? 'Whisper 真实字级时间戳对齐 · 就绪'
        : '字幕时间轴对齐（自动估算降级）';
    }
    if (a$('aigcDeps')) {
      a$('aigcDeps').textContent = [
        `• Chrome 2.5D 30fps 电影引擎：${deps.chrome25d?.available ? `在线 ✓（${deps.chrome25d.scenes || 14} 套场景）` : '未就绪（降级 Swift）'}`,
        `• edge-tts 神经旁白：${deps.edgeTts?.available ? '在线 ✓' : '未就绪 ✗'}`,
        `• whisper.cpp 字幕对齐：${deps.whisperCpp?.available ? '在线 ✓' : '降级模式'}`,
        `• F5-TTS 声音克隆：${deps.f5Tts?.available ? '在线 ✓' : '未安装（edge-tts 兜底）'}`,
        `• demucs 人声分离：${deps.demucs?.available ? '在线 ✓' : '未就绪'}`,
        `• no_vocals.wav 纯伴奏：${deps.noVocalsBgm?.available ? '已就绪 ✓' : '未检测到'}`,
        `• Swift 备用渲染 + FFmpeg：${deps.swiftRenderer?.available && deps.ffmpeg?.available ? '在线 ✓' : '异常'}`,
      ].join('\n');
    }
  }

  async function aigcLoad(silent = false) {
    try {
      const q = A.projectQuery ? `?q=${encodeURIComponent(A.projectQuery)}` : '';
      const [h, pr, vo, jb] = await Promise.all([
        api('/api/aigc/health'), api(`/api/aigc/projects${q}`),
        api('/api/aigc/voices'), api('/api/aigc/jobs'),
      ]);
      A.deps = h.dependencies || {};
      A.templates = Array.isArray(h.templates) ? h.templates : Object.keys(h.templates || TEMPLATE_META);
      A.projects = pr.items || [];
      A.voices = vo.items || [];
      updateCapabilityPills(A.deps);
      renderTemplateCards(A.project?.settings?.template);

      const sel = a$('aigcProjectSelect');
      if (sel) {
        sel.innerHTML = A.projects.length
          ? A.projects.map(p => `<option value="${esc(p.id)}">${esc(p.name || p.idea || p.id)}</option>`).join('')
          : '<option value="">暂无项目 · 点击新建</option>';
      }
      const chosen = A.projects.find(p => p.id === A.currentId) || A.projects[0];
      if (chosen) {
        if (sel) sel.value = chosen.id;
        const full = await api(`/api/aigc/projects/${encodeURIComponent(chosen.id)}`);
        aigcRenderProject(full.project);
      } else {
        A.project = null;
        if (A.flow === 'director') setDirectorStep(1);
      }
      aigcRenderJobs(jb.items || []);
    } catch (err) {
      if (!silent) toast('脑洞片场加载失败：' + err.message, 5000);
    }
  }

  async function aigcPoll(jobId, label = '任务') {
    const status = a$('aigcJobStatus');
    const bar = a$('aigcProgressFill');
    if (bar) bar.style.width = '12%';
    for (let i = 0; i < 400; i++) {
      const { job } = await api(`/api/aigc/jobs/${encodeURIComponent(jobId)}`);
      const pct = Math.max(0, Math.min(100, Number(job.progress || 0)));
      if (status) status.textContent = `${label} · ${job.status} ${pct}%${job.message ? ' · ' + job.message : ''}`;
      if (bar) bar.style.width = `${pct}%`;
      if (job.status === 'done' || job.status === 'failed') {
        await aigcLoad(true);
        if (bar) bar.style.width = job.status === 'done' ? '100%' : '0%';
        if (job.status === 'failed') toast(`${label}失败：${job.error || '未知错误'}`, 6000);
        else toast(`✅ ${label}完成`, 3000);
        return job;
      }
      await new Promise(r => setTimeout(r, 1200));
    }
    toast(`${label}超时，请稍后刷新`, 5000);
    return null;
  }

  async function aigcSaveProject(patch) {
    if (!A.currentId) { toast('请先优化一句想法或新建项目'); return null; }
    const { project } = await api(`/api/aigc/projects/${encodeURIComponent(A.currentId)}`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(patch),
    });
    aigcRenderProject(project);
    return project;
  }

  async function triggerSingleRedraw(idx, shotOverride = null) {
    if (!A.currentId) return toast('请先选择项目');
    const items = A.project?.timeline || aigcReadTimeline();
    const shots = items.filter(x => x.type === 'shot' || x.type === 'visual');
    const shot = shotOverride || shots[idx - 1] || items[idx - 1] || {};
    try {
      const res = await api(`/api/aigc/projects/${encodeURIComponent(A.currentId)}/storyboard`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          single: {
            index: idx,
            text: shot.text,
            caption: shot.caption,
            template: shot.template,
            start: shot.start,
            end: shot.end,
          },
        }),
      });
      await aigcPoll(res.jobId, `SHOT #${String(idx).padStart(2, '0')} 重绘`);
    } catch (err) {
      toast(err.message, 5000);
    }
  }

  document.addEventListener('workbench:view', (e) => { if (e.detail === 'aigc') aigcLoad(true); });

  // Stepper & 步进按钮
  a$('aigcStepper')?.addEventListener('click', (e) => {
    const btn = e.target.closest('[data-aigc-step]');
    if (btn) setStep(btn.dataset.aigcStep);
  });
  a$('view-aigc')?.addEventListener('click', (e) => {
    const goto = e.target.closest('[data-aigc-goto]');
    if (goto) { setStep(goto.dataset.aigcGoto); return; }
    const lbOpen = e.target.closest('[data-lb-open]');
    if (lbOpen) { openLightbox(Number(lbOpen.dataset.lbOpen)); return; }
    const redraw = e.target.closest('[data-aigc-redraw]');
    if (redraw && !redraw.closest('#aigcTimelineBody')) {
      triggerSingleRedraw(Number(redraw.dataset.aigcRedraw));
      return;
    }
  });

  // 创作模式胶囊切换
  a$('aigcModeSeg')?.addEventListener('click', (e) => {
    const btn = e.target.closest('[data-aigc-mode]');
    if (!btn) return;
    setMode(btn.dataset.aigcMode);
    if (btn.dataset.aigcMode === 'replicate') {
      toast('已切换「🎯 对标视频复刻」视角：可在 Step 05 一键生成 1:1 强拍卡点脚本', 3500);
    }
  });

  // Step 01 脑洞公式胶囊
  a$('aigcFormulaPills')?.addEventListener('click', (e) => {
    const btn = e.target.closest('[data-formula]');
    if (!btn) return;
    document.querySelectorAll('#aigcFormulaPills .aigc-formula-pill').forEach(b => b.classList.toggle('active', b === btn));
    if (a$('aigcIdea')) {
      a$('aigcIdea').value = btn.dataset.formula;
      a$('aigcIdea').focus();
    }
  });

  // Step 01 实时字数统计
  a$('aigcPackageGrid')?.addEventListener('input', (e) => {
    const ta = e.target.closest('[data-aigc-pkg]');
    if (!ta) return;
    const cnt = a$('aigcPackageGrid')?.querySelector(`[data-pkg-cnt="${ta.dataset.aigcPkg}"]`);
    if (cnt) cnt.textContent = `${ta.value.length} 字`;
  });

  // Step 02 可视化画幅 & 风格模板卡片
  a$('aigcAspectCards')?.addEventListener('click', (e) => {
    const btn = e.target.closest('[data-aspect]');
    if (!btn) return;
    syncAspectUI(btn.dataset.aspect);
  });
  a$('aigcTemplateCards')?.addEventListener('click', (e) => {
    const btn = e.target.closest('[data-tpl-key]');
    if (!btn) return;
    renderTemplateCards(btn.dataset.tplKey);
  });

  // Step 03 多轨时间轴点击联动单镜精调
  a$('aigcMultiTrack')?.addEventListener('click', (e) => {
    const clip = e.target.closest('[data-mt-shot]');
    if (!clip) return;
    const idx = Number(clip.dataset.mtShot);
    A.selectedShotIdx = A.selectedShotIdx === idx ? null : idx;
    highlightSelectedShot();
    renderShotInspector();
  });

  // Step 04 内置音色卡片 & 克隆音色库选中 & 拖拽音频
  a$('aigcBuiltinVoices')?.addEventListener('click', (e) => {
    const btn = e.target.closest('[data-builtin-voice]');
    if (!btn) return;
    A.selectedVoiceId = '';
    if (a$('aigcProjectSelect')) a$('aigcProjectSelect').dataset.voiceId = '';
    if (a$('aigcVoiceName')) a$('aigcVoiceName').value = btn.dataset.builtinVoice;
    if (a$('aigcNeuralVoice')) a$('aigcNeuralVoice').value = btn.dataset.builtinVoice;
    document.querySelectorAll('#aigcBuiltinVoices [data-builtin-voice]').forEach(b => b.classList.toggle('active', b === btn));
    aigcRenderVoiceList();
    toast(`已选用内置音色：${btn.dataset.builtinVoice}`);
  });
  a$('aigcVoiceList')?.addEventListener('click', (e) => {
    if (e.target.closest('audio')) return;
    const item = e.target.closest('[data-voice-id]');
    if (!item) return;
    A.selectedVoiceId = item.dataset.voiceId;
    if (a$('aigcProjectSelect')) a$('aigcProjectSelect').dataset.voiceId = item.dataset.voiceId;
    document.querySelectorAll('#aigcBuiltinVoices [data-builtin-voice]').forEach(b => b.classList.remove('active'));
    aigcRenderVoiceList();
    toast('已选中自定义音色，点击「生成旁白」将自动应用');
  });
  a$('aigcVoiceFile')?.addEventListener('change', (e) => {
    const f = e.target.files?.[0];
    if (a$('aigcVoiceFileLabel')) {
      a$('aigcVoiceFileLabel').textContent = f
        ? `已选择参考音频：${f.name}（${(f.size / 1024 / 1024).toFixed(2)} MB）`
        : '拖拽或点击选择参考音频（wav / mp3 / m4a / flac，≤ 30MB）';
    }
  });
  const vDrop = a$('aigcVoiceDropzone');
  if (vDrop) {
    vDrop.addEventListener('dragover', (e) => { e.preventDefault(); vDrop.classList.add('is-dragover'); });
    vDrop.addEventListener('dragleave', () => vDrop.classList.remove('is-dragover'));
    vDrop.addEventListener('drop', (e) => {
      e.preventDefault();
      vDrop.classList.remove('is-dragover');
      const file = e.dataTransfer?.files?.[0];
      if (file && a$('aigcVoiceFile')) {
        const dt = new DataTransfer();
        dt.items.add(file);
        a$('aigcVoiceFile').files = dt.files;
        a$('aigcVoiceFile').dispatchEvent(new Event('change'));
      }
    });
  }

  // 灯箱事件
  a$('aigcLbPrev')?.addEventListener('click', () => openLightbox(A.lbIdx - 1));
  a$('aigcLbNext')?.addEventListener('click', () => openLightbox(A.lbIdx + 1));
  a$('aigcLbClose')?.addEventListener('click', closeLightbox);
  a$('aigcLightbox')?.addEventListener('click', (e) => { if (e.target === a$('aigcLightbox')) closeLightbox(); });
  a$('aigcLbRedraw')?.addEventListener('click', async () => {
    const f = (A.project?.storyboard || [])[A.lbIdx];
    if (!f) return;
    closeLightbox();
    await triggerSingleRedraw(f.index);
  });
  document.addEventListener('keydown', (e) => {
    if (a$('aigcLightbox')?.hidden) return;
    if (e.key === 'Escape') closeLightbox();
    if (e.key === 'ArrowLeft') openLightbox(A.lbIdx - 1);
    if (e.key === 'ArrowRight') openLightbox(A.lbIdx + 1);
  });

  // 既有核心业务按钮事件（100% 保持原接口与契约）
  a$('aigcRefresh')?.addEventListener('click', () => aigcLoad());
  a$('aigcAsideRefresh')?.addEventListener('click', () => aigcLoad());
  a$('aigcProjectSelect')?.addEventListener('change', async (e) => {
    if (!e.target.value) return;
    A.selectedShotIdx = null;
    A.slideIdx = 0;
    const { project } = await api(`/api/aigc/projects/${encodeURIComponent(e.target.value)}`);
    aigcRenderProject(project);
  });
  a$('aigcNewProject')?.addEventListener('click', async () => {
    const name = prompt('新项目名称：', '脑洞片场新项目');
    if (!name) return;
    const { project } = await api('/api/aigc/projects', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name, idea: name }),
    });
    A.project = project;
    await aigcLoad(true);
    setStep(1);
    toast('✅ 已创建空白项目');
  });
  a$('aigcDuplicateProject')?.addEventListener('click', async () => {
    if (!A.currentId) return toast('请先选择项目');
    const { project } = await api(`/api/aigc/projects/${encodeURIComponent(A.currentId)}/duplicate`, { method: 'POST' });
    A.project = project;
    await aigcLoad(true);
    toast('✅ 已复制项目变体');
  });
  a$('aigcOptimize')?.addEventListener('click', async (e) => {
    const idea = a$('aigcIdea').value.trim();
    if (!idea) return toast('请输入主题或想法');
    const btn = e.currentTarget;
    btn.disabled = true;
    const oldTxt = btn.textContent;
    btn.textContent = '✨ AI 优化中…';
    try {
      const res = await api('/api/aigc/ideas/optimize', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ idea }),
      });
      A.project = res.project;
      await aigcLoad(true);
      toast('✅ AI 创意包已生成并新建独立项目，可编辑后回写', 4500);
    } catch (err) {
      toast('优化失败：' + err.message, 5000);
    } finally {
      btn.disabled = false;
      btn.textContent = oldTxt;
    }
  });
  a$('aigcSavePackage')?.addEventListener('click', async () => {
    await aigcSaveProject({ package: aigcReadPackage() });
    toast('✅ 8 维创意包已回写保存');
  });
  a$('aigcSaveGlobal')?.addEventListener('click', async () => {
    await aigcSaveProject({ settings: aigcReadGlobal() });
    toast('✅ 全局设定已保存');
  });
  a$('aigcSaveTimeline')?.addEventListener('click', async () => {
    await aigcSaveProject({ timeline: aigcReadTimeline() });
    toast('✅ 脚本与元素时间轴已保存');
  });
  a$('aigcAddElement')?.addEventListener('click', () => {
    const items = aigcReadTimeline();
    const last = items[items.length - 1]?.end || 0;
    items.push({ type: 'shot', start: last, end: Number(last) + 2, text: '新镜头画面描述', caption: '', template: a$('aigcTemplate')?.value || 'black_gold_fable' });
    aigcRenderTimeline(items);
  });
  a$('aigcAddSubtitle')?.addEventListener('click', () => {
    const items = aigcReadTimeline();
    const last = items[items.length - 1]?.end || 0;
    items.push({ type: 'subtitle', start: 0, end: Math.min(2, Number(last) || 2), text: '字幕旁白', caption: '字幕花字', template: '' });
    aigcRenderTimeline(items);
  });
  a$('aigcTimelineBody')?.addEventListener('click', async (e) => {
    const del = e.target.closest('[data-aigc-del]');
    if (del) {
      const items = aigcReadTimeline();
      items.splice(Number(del.dataset.aigcDel), 1);
      aigcRenderTimeline(items);
      return;
    }
    const redraw = e.target.closest('[data-aigc-redraw]');
    if (redraw) {
      const idx = Number(redraw.dataset.aigcRedraw);
      await triggerSingleRedraw(idx);
    }
  });
  a$('aigcExportJson')?.addEventListener('click', () => {
    const data = { name: A.project?.name, settings: aigcReadGlobal(), package: aigcReadPackage(), timeline: aigcReadTimeline() };
    const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' });
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = `${A.currentId || 'aigc'}_project.json`;
    a.click();
    URL.revokeObjectURL(a.href);
  });
  a$('aigcGenStoryboard')?.addEventListener('click', async (e) => {
    if (!A.currentId) return toast('请先创建或选择项目');
    const btn = e.currentTarget;
    btn.disabled = true;
    try {
      await aigcSaveProject({ settings: aigcReadGlobal(), timeline: aigcReadTimeline(), package: aigcReadPackage() });
      const res = await api('/api/aigc/storyboard', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ projectId: A.currentId }),
      });
      await aigcPoll(res.jobId, '分镜图生成');
    } catch (err) {
      toast(err.message, 6000);
    } finally {
      btn.disabled = false;
    }
  });
  a$('aigcReplicate')?.addEventListener('click', async (e) => {
    if (!A.currentId) return toast('请先创建或选择项目');
    const btn = e.currentTarget;
    btn.disabled = true;
    try {
      const res = await api(`/api/aigc/projects/${encodeURIComponent(A.currentId)}/replicate`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({}),
      });
      await aigcLoad(true);
      aigcRenderProject(res.project);
      setStep(2);
      toast('🎯 强拍卡点脚本已生成：请先在 Step 02 核对旁白并点击「确认脚本定稿」解除门禁', 6000);
    } catch (err) {
      toast('复刻失败：' + err.message, 6000);
    } finally {
      btn.disabled = false;
    }
  });
  a$('aigcApproveScript')?.addEventListener('click', async () => {
    if (!A.currentId) return;
    await api(`/api/aigc/projects/${encodeURIComponent(A.currentId)}/script/approve`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({}),
    });
    await aigcLoad(true);
    setStep(3);
    toast('✅ 脚本核对通过，分镜门禁已解除，已进入分镜预演墙');
  });
  a$('aigcUploadVoice')?.addEventListener('click', async (e) => {
    const btn = e.currentTarget;
    btn.disabled = true;
    try {
      const file = a$('aigcVoiceFile')?.files?.[0];
      const payload = {
        name: a$('aigcVoiceNameInput')?.value.trim() || '自定义音色',
        neuralVoice: a$('aigcNeuralVoice')?.value || 'zh-CN-YunyangNeural',
        referenceText: a$('aigcRefText')?.value.trim() || '',
      };
      if (file) {
        if (file.size > 30 * 1024 * 1024) throw new Error('参考音频超过 30MB');
        payload.base64 = await new Promise((res, rej) => {
          const r = new FileReader();
          r.onload = () => res(String(r.result).split(',')[1]);
          r.onerror = rej;
          r.readAsDataURL(file);
        });
        payload.ext = (file.name.split('.').pop() || 'wav').toLowerCase();
      }
      const res = await api('/api/aigc/voices', {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload),
      });
      await aigcLoad(true);
      toast(res.voice.engine === 'f5-tts' ? '✅ 已保存参考音频，F5-TTS 克隆就绪' : '✅ 音色已注册（使用 edge-tts 神经旁白兜底）', 5000);
    } catch (err) {
      toast('音色上传失败：' + err.message, 5000);
    } finally {
      btn.disabled = false;
    }
  });
  a$('aigcGenNarration')?.addEventListener('click', async (e) => {
    if (!A.currentId) return toast('请先选择项目');
    const btn = e.currentTarget;
    btn.disabled = true;
    try {
      await aigcSaveProject({ settings: aigcReadGlobal(), timeline: aigcReadTimeline() });
      const sel = a$('aigcProjectSelect');
      const voiceId = A.selectedVoiceId || sel?.dataset.voiceId || '';
      const rawNar = a$('aigcNarrationText')?.value.trim();
      const res = await api(`/api/aigc/projects/${encodeURIComponent(A.currentId)}/narration`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          voiceId,
          lines: rawNar ? rawNar.split(/[\n；;]+/).map(x => x.trim()).filter(Boolean) : undefined,
        }),
      });
      await aigcPoll(res.jobId, '旁白与 Whisper 对齐');
    } catch (err) {
      toast('旁白失败：' + err.message, 6000);
    } finally {
      btn.disabled = false;
    }
  });
  a$('aigcRender')?.addEventListener('click', async (e) => {
    if (!A.currentId) return toast('请先选择项目');
    const btn = e.currentTarget;
    btn.disabled = true;
    try {
      await aigcSaveProject({ settings: aigcReadGlobal(), timeline: aigcReadTimeline(), package: aigcReadPackage() });
      const res = await api(`/api/aigc/projects/${encodeURIComponent(A.currentId)}/render`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({}),
      });
      await aigcPoll(res.jobId, '2D MP4 渲染');
    } catch (err) {
      toast('渲染失败：' + err.message, 6000);
    } finally {
      btn.disabled = false;
    }
  });

  // ===== 导演模式 · 三步全自动 + 项目 CRUD =====
  a$('aigcToggleAdvanced')?.addEventListener('click', () => setFlow(A.flow === 'director' ? 'advanced' : 'director'));
  a$('aigcDirectorNav')?.addEventListener('click', (e) => {
    const btn = e.target.closest('[data-dir-step]');
    if (btn) setDirectorStep(btn.dataset.dirStep);
  });
  a$('aigcDirectorGenerate')?.addEventListener('click', aigcDirectorGenerate);
  a$('aigcTheme')?.addEventListener('keydown', (e) => { if (e.key === 'Enter') aigcDirectorGenerate(); });
  a$('aigcApproveAndProduce')?.addEventListener('click', aigcApproveAndProduce);
  a$('aigcReviewSave')?.addEventListener('click', async () => {
    if (!A.currentId) return toast('请先选择项目');
    const payload = aigcReadReviewPayload();
    await api(`/api/aigc/projects/${encodeURIComponent(A.currentId)}`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ timeline: payload.timeline, scriptApproval: { lines: payload.lines, shots: payload.shots } }),
    });
    toast('✅ 分镜与脚本修改已保存（尚未制作视频）');
  });
  a$('aigcReviewAddShot')?.addEventListener('click', () => {
    const rows = [...(a$('aigcReviewShots')?.querySelectorAll('tr[data-ri]') || [])];
    const lastEnd = Number(rows[rows.length - 1]?.querySelector('[data-rf="end"]')?.value || 0);
    const tr = document.createElement('tr');
    tr.dataset.ri = String(rows.length);
    tr.innerHTML = `
      <td><span class="aigc-row-badge">#${String(rows.length + 1).padStart(2, '0')}</span>
        <input type="hidden" data-rf="start" value="${lastEnd}"><input type="hidden" data-rf="end" value="${lastEnd + 2}"></td>
      <td class="muted">2.00s</td>
      <td data-col="shot">
        <select class="select small" data-rf="shotType">${['特写', '近景', '中景', '全景', '分屏', '落版'].map(x => `<option value="${x}">${x}</option>`).join('')}</select>
        <select class="select small" data-rf="motion">${['push', 'pull', 'pan', 'whip', 'pulse', 'shake', 'drift'].map(x => `<option value="${x}">${x}</option>`).join('')}</select>
        <select class="select small" data-rf="transition">${['cut', 'fade', 'wipeleft', 'slideleft', 'flash'].map(x => `<option value="${x}">${x}</option>`).join('')}</select>
      </td>
      <td data-col="visual"><textarea class="textarea small" rows="2" data-rf="visual">新画面内容描述</textarea></td>
      <td data-col="narration"><textarea class="textarea small" rows="2" data-rf="narration">新口播台词</textarea></td>
      <td data-col="caption"><textarea class="textarea small" rows="2" data-rf="caption">屏幕花字</textarea></td>
      <td><button type="button" class="btn small" data-aigc-rewrite-shot="${rows.length + 1}">✨ AI 重写</button></td>`;
    a$('aigcReviewShots')?.appendChild(tr);
  });
  a$('aigcReviewShots')?.addEventListener('click', async (e) => {
    const btn = e.target.closest('[data-aigc-rewrite-shot]');
    if (!btn || !A.currentId) return;
    btn.disabled = true;
    btn.textContent = '✨ 重写中…';
    try {
      const payload = aigcReadReviewPayload();
      const res = await api(`/api/aigc/projects/${encodeURIComponent(A.currentId)}/script/rewrite-shot`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ index: Number(btn.dataset.aigcRewriteShot), theme: A.project?.idea, direction: A.project?.direction }),
      });
      await api(`/api/aigc/projects/${encodeURIComponent(A.currentId)}`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ timeline: payload.timeline, scriptApproval: { lines: payload.lines, shots: payload.shots } }),
      });
      aigcRenderProject(res.project);
      toast(`✅ SHOT #${String(res.index).padStart(2, '0')} 已由 AI 重写，请继续核对`);
    } catch (err) {
      if (String(err.message || '').includes('LLM')) aigcShowLlmError(err.message);
      toast('AI 重写失败：' + err.message, 6000);
    } finally {
      btn.disabled = false;
      btn.textContent = '✨ AI 重写';
    }
  });
  a$('aigcReviewRegenerate')?.addEventListener('click', () => {
    setDirectorStep(1);
    a$('aigcTheme')?.focus();
  });
  a$('aigcProductionEditScript')?.addEventListener('click', () => {
    setDirectorStep(2);
    a$('aigcReviewCard')?.scrollIntoView({ behavior: 'smooth', block: 'start' });
  });
  a$('aigcProductionNewTheme')?.addEventListener('click', () => {
    setDirectorStep(1);
    if (a$('aigcTheme')) a$('aigcTheme').value = '';
    a$('aigcTheme')?.focus();
  });

  let aigcSearchTimer = null;
  a$('aigcProjectSearch')?.addEventListener('input', (e) => {
    A.projectQuery = e.target.value.trim();
    clearTimeout(aigcSearchTimer);
    aigcSearchTimer = setTimeout(() => aigcLoad(true), 260);
  });
  a$('aigcRenameProject')?.addEventListener('click', async () => {
    if (!A.currentId) return toast('请先选择项目');
    const name = prompt('重命名项目：', A.project?.name || '');
    if (!name || !name.trim()) return;
    await api(`/api/aigc/projects/${encodeURIComponent(A.currentId)}`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ name: name.trim() }),
    });
    await aigcLoad(true);
    toast('✅ 项目已重命名');
  });
  a$('aigcDeleteProject')?.addEventListener('click', async () => {
    if (!A.currentId) return toast('请先选择项目');
    const name = A.project?.name || A.currentId;
    if (!confirm(`确定删除项目「${name}」？将同步删除其分镜、音频、成片文件与关联记录，不可恢复。`)) return;
    try {
      const res = await api(`/api/aigc/projects/${encodeURIComponent(A.currentId)}`, { method: 'DELETE' });
      A.project = null;
      A.selectedShotIdx = null;
      await aigcLoad(true);
      setDirectorStep(1);
      toast(`✅ 已删除项目，清理 ${res.removedFiles || 0} 个文件`);
    } catch (err) {
      toast('删除失败：' + err.message, 6000);
    }
  });

  setFlow('director');
})();
