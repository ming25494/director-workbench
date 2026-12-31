
const NODE = {
  source: { icon: '▣', name: '内容来源', tone: 'slate' },
  character: { icon: '♙', name: '@人物资产', tone: 'blue' },
  scene: { icon: '⌂', name: '@场景资产', tone: 'violet' },
  storybook: { icon: '▤', name: 'AI 故事本', tone: 'amber' },
  image: { icon: '▧', name: 'AI 生图', tone: 'green' },
  video: { icon: '▶', name: 'AI 生视频', tone: 'rose' },
};
const clone = (x) => JSON.parse(JSON.stringify(x));
const uid = (prefix = 'node') => prefix + '_' + Date.now().toString(36) + '_' + Math.random().toString(36).slice(2, 7);
const safeText = (x) => String(x ?? '').replace(/[&<>"']/g, (c) => ({ '&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;' }[c]));

export function initCanvasStudio(ctx) {
  const { state, api, toast, esc = safeText, getSelectedSource, refreshAll } = ctx;
  const host = document.getElementById('view-studio');
  if (!host) throw new Error('找不到 #view-studio 画布容器');
  if (!state.canvas) state.canvas = { id: 'default', name: '默认画布', sourceRef: '', nodes: [], edges: [], groups: [], viewport: { x: 150, y: 100, zoom: .9 } };
  if (!state.canvas.id || state.canvas.id === 'default') { try { state.canvas.id = localStorage.getItem('director.canvas.lastId') || state.canvas.id || 'default'; } catch {} }
  state.canvas.nodes ||= []; state.canvas.edges ||= []; state.canvas.groups ||= [];
  state.canvas.viewport ||= { x: 150, y: 100, zoom: .9 };
  state.canvasLoaded ??= false;
  host.classList.add('canvas-studio');
  host.dataset.canvasLayout = 'reference-dark';
  host.innerHTML = `
    <div class="cs-app">
      <header class="cs-topbar">
        <button class="cs-button cs-back-workbench" type="button" data-canvas-back>← 返回工作台</button>
        <div class="cs-project-brand"><span class="cs-logo">▦</span><select id="csProject" aria-label="画布项目"></select><button class="cs-square" data-cs="new" title="新建画布">＋</button></div>
        <i class="cs-vrule"></i>
        <select id="csMode" class="cs-button" aria-label="画布模式"><option value="replicate">🎬 爆款复刻画布</option><option value="upgrade">🚀 爆款升级画布</option></select><select id="stSourceSelect" class="cs-source-select" aria-label="内容来源"><option value="">选择拆片 / 升级来源</option></select>
        <button class="cs-button" data-cs="autobuild">✦ 自动搭建</button>
        <div class="cs-grow"></div>
        <span id="csSaveLabel" class="cs-save-label">已保存</span>
        <button class="cs-square" data-cs="undo" title="撤销 ⌘Z">↶</button><button class="cs-square" data-cs="redo" title="重做 ⇧⌘Z">↷</button>
        <button class="cs-button" data-cs="save">保存</button><button class="cs-button cs-export-top" data-cs="export-video">导出成片</button>
        <button class="cs-button cs-libtv-top" data-cs="sync-libtv" title="一键把当前画布的节点、提示词、连线与素材 1:1 复刻到 LibTV 无限画布">🚀 一键复刻到 LibTV</button>
        <details class="more-menu" id="canvasToolsMenu"><summary>⚙️ 更多</summary><div class="more-menu-panel">
          <button class="btn small" data-cs="duplicate-project">复制画布</button>
          <button class="btn small" data-cs="rename">重命名</button>
          <button class="btn small" data-cs="export">导出 JSON</button>
          <button class="btn small" data-cs="export-libtv-brief">📦 导出 LibTV Brief</button>
          <button class="btn small" data-cs="config-libtv">🔑 配置 LibTV Key</button>
          <label class="btn small cs-file-label">导入 JSON<input type="file" accept="application/json,.json" data-cs-import></label>
          <button class="btn small" data-cs="group">分组</button>
          <button class="btn small" data-cs="ungroup">解组</button>
          <button class="btn small danger ghost" data-cs="delete-project">删除画布</button>
        </div></details>
      </header>
      <details class="cs-promo-bar" id="csPromoBar">
        <summary>📱 零实拍商品动态测款卡 · 1080×1920 / 15s / 带配音竖屏 MP4</summary>
        <div class="cs-promo-body">
          <div class="row-gap" style="flex-wrap:wrap;gap:8px;align-items:center">
            <select id="promoProduct" class="select" style="min-width:220px"><option value="">选择产品 Brief（可不带图）</option></select>
            <select id="promoTemplate" class="select" style="min-width:180px">
              <option value="lab_contrast">🧪 实验室暴力对比风</option>
              <option value="pain_poster">💥 痛点大字报暴击风</option>
              <option value="offer_break">🎁 福利机制破价风</option>
            </select>
            <input id="promoPrice" class="input" style="width:170px" placeholder="价格机制（可选）">
            <button class="btn primary small" id="btnRenderPromo" type="button">🎬 生成竖屏测款短片</button>
          </div>
          <textarea id="promoPoints" class="textarea" rows="2" placeholder="3 条核心卖点（每行一条，留空自动取所选产品 Brief 的卖点）" style="margin-top:8px;width:100%"></textarea>
          <div id="promoResult" class="truth-banner ok" hidden style="margin-top:10px"></div>
        </div>
      </details>
      <div class="cs-stage-gates" id="csStageGates"></div><div class="cs-stage" id="csStage" tabindex="0" aria-label="无限画布">
        <div class="cs-world" id="csWorld"><svg id="csEdges" class="cs-edges" aria-label="画布连线"></svg><div id="csGroups"></div><div id="csNodes"></div></div>
        <div id="csMarquee" class="cs-marquee" hidden></div>
        <nav class="cs-side-rail" aria-label="创作画布工具">
          <button data-cs="assets" title="素材库" aria-label="打开素材库" aria-expanded="false" aria-controls="csAssets"><b>▧</b><small>素材</small></button>
          <button data-cs="palette" title="添加创作节点" aria-label="添加创作节点" aria-expanded="false" aria-controls="csPalette"><b>＋</b><small>节点</small></button>
          <button data-cs="history" title="生成历史" aria-label="打开生成历史" aria-expanded="false" aria-controls="csAssets"><b>◷</b><small>历史</small></button>
          <i></i>
          <button data-cs="autobuild" title="从当前来源自动搭建画布" aria-label="自动搭建画布"><b>✦</b><small>搭建</small></button>
        </nav>
        <aside id="csPalette" class="cs-float-panel cs-node-palette" aria-label="添加创作节点" hidden>
          <header class="cs-panel-head"><strong>添加创作节点</strong><button data-cs="close-palette" aria-label="关闭节点面板">×</button></header>
          <p class="cs-palette-hint">沿用当前项目的生成流程，新增节点后可拖动、连线和编辑参数。</p>
          <div class="cs-palette-list">${Object.entries(NODE).filter(([k]) => k !== 'source').map(([key, v]) => `<button class="cs-button" data-cs="add-node" data-type="${key}"><b>${v.icon}</b>${v.name}<span>＋</span></button>`).join('')}</div>
        </aside>
        <aside id="csAssets" class="cs-float-panel cs-asset-panel" hidden></aside><aside id="csInspector" class="cs-float-panel cs-inspector" hidden></aside>
        <div id="csMiniMap" class="cs-minimap"></div>
        <div class="cs-dock">
          <button class="cs-dock-action" data-cs="assets" title="资产管理">▧<small>资产</small></button><i></i>
          <button class="cs-tool is-active" data-tool="select" title="选择 (V)">↖<small>V</small></button><button class="cs-tool" data-tool="hand" title="平移 (H)">✋<small>H</small></button><i></i>
          <div class="cs-add"><button class="cs-add-main" data-cs="add-toggle" title="添加节点">＋</button><div id="csAddMenu" class="cs-add-menu" hidden>${Object.entries(NODE).filter(([k]) => k !== 'source').map(([key, v]) => `<button data-cs="add-node" data-type="${key}"><b class="cs-tone-${v.tone}">${v.icon}</b>${v.name}</button>`).join('')}</div></div><i></i>
          <button class="cs-square" data-cs="fit" title="适配画布 ⌘0">⛶</button><button class="cs-square" data-cs="zoom-out" title="缩小">−</button><span id="csZoom" class="cs-zoom">90%</span><button class="cs-square" data-cs="zoom-in" title="放大">＋</button><i></i><button class="cs-dock-action" data-cs="history" title="生成历史">◷<small>历史</small></button>
        </div>
        <div class="cs-hint">滚轮平移 · ⌘/Ctrl + 滚轮缩放 · Shift 拖动空白处框选 · Space 临时抓手</div>
        <section class="cs-shot-track" aria-label="镜头轨道预览"><header><strong>▤ 镜头轨道</strong><small>按画布节点顺序预览 · 点击镜头编辑节点</small></header><div class="cs-shot-ruler" id="csShotRuler"></div><div class="cs-shot-list" id="csShotList"></div></section>
      </div>
      <input type="file" accept="image/png,image/jpeg,image/webp,video/mp4,.mp4" data-cs-image hidden>
    </div>`;

  const $ = (s, root = host) => root.querySelector(s);
  const layout=document.createElement('div');layout.className='cs-layout';
  $('#csStage').before(layout);
  layout.append($('.cs-side-rail'),$('#csAssets'),$('#csStage'),$('#csInspector'),$('#csPalette'));
  $('#csAssets').hidden = false;
  const stage = $('#csStage'), world = $('#csWorld'), nodesEl = $('#csNodes'), edgesEl = $('#csEdges');
  const undoStack = [], redoStack = [], maxHistory = 60;
  let selected = new Set(), selectedEdge = -1, activeTool = 'select', space = false, link = null, pointer = null;
  let drag = null, marquee = null, dirty = false, rev = 0, timer = null, saving = Promise.resolve(), running = false, stopAfterNode = false;
  let assetTab = 'project', projectBinding = Promise.resolve();
  function syncRail() {
    const assetsOpen = !$('#csAssets').hidden, paletteOpen = !$('#csPalette').hidden;
    host.querySelectorAll('.cs-side-rail [data-cs]').forEach(button => {
      const action = button.dataset.cs;
      const active = action === 'palette' ? paletteOpen : action === 'assets' ? assetsOpen && assetTab !== 'history' : action === 'history' ? assetsOpen && assetTab === 'history' : false;
      button.classList.toggle('is-active', active);
      if (button.hasAttribute('aria-controls')) button.setAttribute('aria-expanded', String(active));
    });
  }
  const snap = () => clone(state.canvas);
  const setSave = (text, kind = '') => { const el = $('#csSaveLabel'); el.textContent = text; el.className = 'cs-save-label ' + kind; };
  const editAllowed = () => !running;

  function record() { undoStack.push(snap()); if (undoStack.length > maxHistory) undoStack.shift(); redoStack.length = 0; updateUndo(); }
  function updateUndo() { $('[data-cs="undo"]').disabled = !undoStack.length || running; $('[data-cs="redo"]').disabled = !redoStack.length || running; }
  function touch() { rev++; dirty = true; setSave('未保存', 'dirty'); clearTimeout(timer); if (!running) timer = setTimeout(() => saveCanvasNow().catch(e => toast('画布保存失败：' + e.message, 5000)), 700); }
  async function saveCanvasNow(options = {}) {
    clearTimeout(timer);
    const id = state.canvas.id, savedRev = rev, body = snap(); body.id = id;
    const send = () => api('/api/canvases/' + encodeURIComponent(id), { method:'PUT', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body) });
    saving = saving.catch(() => {}).then(send); setSave('正在保存…', 'saving');
    const result = await saving;
    if (state.canvas.id === id && rev === savedRev) { state.canvas = result.canvas; state.canvas.groups ||= body.groups || []; dirty = false; setSave('已保存', 'saved'); }
    await loadProjects();
    if (options.toast) toast('画布已保存');
    return result.canvas;
  }
  async function flush() { if (dirty && !running) await saveCanvasNow(); return saving; }
  async function loadProjects() { try { state.canvasProjects = (await api('/api/canvases')).items || []; renderProjects(); } catch (e) { console.warn('读取画布项目失败', e); } }
  function renderProjects() {
    const el = $('#csProject'); if (!el) return;
    el.innerHTML = (state.canvasProjects || []).map(p => `<option value="${esc(p.id)}">${esc(p.name || '未命名画布')} · ${Number(p.nodeCount || 0)}</option>`).join('') || `<option value="${esc(state.canvas.id)}">${esc(state.canvas.name || '创作画布')}</option>`;
    if (![...el.options].some(o => o.value === state.canvas.id)) el.add(new Option(state.canvas.name || '创作画布', state.canvas.id));
    el.value = state.canvas.id;
  }
  function toWorld(cx, cy) { const r = stage.getBoundingClientRect(), v = state.canvas.viewport; return { x:(cx-r.left-v.x)/v.zoom, y:(cy-r.top-v.y)/v.zoom }; }
  function setViewport(patch = {}) {
    const v = state.canvas.viewport ||= {x:100,y:80,zoom:.9}; Object.assign(v, patch); v.zoom = Math.max(.15, Math.min(2.5, Number(v.zoom) || 1));
    world.style.transform = `translate(${v.x}px,${v.y}px) scale(${v.zoom})`;
    stage.style.setProperty('--cs-grid', (24 * v.zoom) + 'px'); stage.style.setProperty('--cs-grid-x', (v.x % (24*v.zoom)) + 'px'); stage.style.setProperty('--cs-grid-y', (v.y % (24*v.zoom)) + 'px');
    $('#csZoom').textContent = Math.round(v.zoom * 100) + '%'; renderMiniMap();
  }
  function zoomAt(cx, cy, factor) { const r=stage.getBoundingClientRect(),v=state.canvas.viewport,px=cx-r.left,py=cy-r.top,wx=(px-v.x)/v.zoom,wy=(py-v.y)/v.zoom,z=Math.max(.15,Math.min(2.5,v.zoom*factor)); setViewport({zoom:z,x:px-wx*z,y:py-wy*z}); touch(); }
  function cardSize(id) { const el=nodesEl.querySelector(`[data-node-id="${CSS.escape(id)}"]`); return { w:el?.offsetWidth||280,h:el?.offsetHeight||160 }; }
  function edgePath(e) { const a=state.canvas.nodes.find(n=>n.id===e.from),b=state.canvas.nodes.find(n=>n.id===e.to); if(!a||!b)return ''; const sa=cardSize(a.id),sb=cardSize(b.id),x1=(+a.x||0)+sa.w,y1=(+a.y||0)+sa.h/2,x2=+b.x||0,y2=(+b.y||0)+sb.h/2,dx=Math.max(64,Math.abs(x2-x1)*.45); return `M ${x1} ${y1} C ${x1+dx} ${y1}, ${x2-dx} ${y2}, ${x2} ${y2}`; }
  function renderEdges() {
    const all=(state.canvas.edges||[]).map((e,i)=>`<path class="cs-edge ${selectedEdge===i?'is-selected':''}" data-edge="${i}" d="${edgePath(e)}"/>`);
    if(link&&pointer){const n=state.canvas.nodes.find(x=>x.id===link.from);if(n){const size=cardSize(n.id),x=(+n.x||0)+size.w,y=(+n.y||0)+size.h/2,dx=Math.max(64,Math.abs(pointer.x-x)*.45);all.push(`<path class="cs-edge cs-edge-live" d="M ${x} ${y} C ${x+dx} ${y}, ${pointer.x-dx} ${pointer.y}, ${pointer.x} ${pointer.y}"/>`);}}
    edgesEl.innerHTML=all.join(''); edgesEl.querySelectorAll('[data-edge]').forEach(el=>el.addEventListener('pointerdown',e=>{e.preventDefault();e.stopPropagation();selectedEdge=+el.dataset.edge;link={reroute:selectedEdge,from:state.canvas.edges[selectedEdge].from};pointer=toWorld(e.clientX,e.clientY);renderEdges();window.addEventListener('pointermove',moveLink);window.addEventListener('pointerup',endLink,{once:true});}));
  }
  function canConnect(from,to,ignore=-1){ if(from===to)return false; const seen=new Set(),stack=[to];while(stack.length){const id=stack.pop();if(id===from)return false;if(seen.has(id))continue;seen.add(id);(state.canvas.edges||[]).forEach((e,i)=>{if(i!==ignore&&e.from===id)stack.push(e.to);});}return true; }
  function finishLink(to) {
    const from=link?.from;
    if (link?.reroute != null) { const e=state.canvas.edges[link.reroute]; if(e&&canConnect(e.from,to,link.reroute)){record();e.to=to;touch();}else toast('连线会形成环路，未应用'); }
    else if(from&&canConnect(from,to)&&!state.canvas.edges.some(e=>e.from===from&&e.to===to)){record();state.canvas.edges.push({from,to});touch();}
    else if(from)toast('连接无效或会形成环路');
    link=null;pointer=null;selectedEdge=-1;renderSvg();
  }
  function moveLink(e){pointer=toWorld(e.clientX,e.clientY);renderSvg();}
  function endLink(e){window.removeEventListener('pointermove',moveLink);const t=document.elementFromPoint(e.clientX,e.clientY)?.closest('[data-port-in]');if(t)finishLink(t.dataset.portIn);else{link=null;pointer=null;renderSvg();}}
  function nodeMarkup(n) {
    const m=NODE[n.type]||NODE.image, status=n.status||'idle', badge=status==='done'?'<i class="cs-status done">就绪</i>':status==='running'?'<i class="cs-status busy"><b></b>生成中</i>':status==='error'?'<i class="cs-status error">失败</i>':status==='blocked'?'<i class="cs-status blocked">已跳过</i>':'<i class="cs-status">待生成</i>';
    const media=n.outputUrl ? (n.outputKind==='video'?`<video preload="none" src="${esc(n.outputUrl)}" controls preload="none"></video>`:`<img loading="lazy" src="${esc(n.outputUrl)}" alt="" loading="lazy">`) : '';
    return `<article class="cs-node cs-tone-${m.tone} ${selected.has(n.id)?'is-active':''} ${status==='error'?'has-error':''}" data-node-id="${esc(n.id)}" style="left:${Number(n.x)||0}px;top:${Number(n.y)||0}px">
      <span class="cs-port cs-in" data-port-in="${esc(n.id)}" title="连接到此节点"></span><span class="cs-port cs-out" data-port-out="${esc(n.id)}" title="从此节点建立连线"></span>
      <header class="cs-node-head" data-node-drag="${esc(n.id)}"><b class="cs-node-icon">${m.icon}</b><strong>${esc(n.title||m.name)}</strong>${badge}<button class="cs-more" data-node-select="${esc(n.id)}" title="节点设置">···</button></header>
      <div class="cs-node-body">${n.outputUrl?`<div class="cs-media">${media}</div>`:`<div class="cs-empty-media"><b>${m.icon}</b><span>${n.prompt?esc(n.prompt):n.type==='video'?'连接首帧图，输入镜头动作提示词':'添加提示词以开始生成'}</span></div>`}${status==='error'?`<div class="cs-error-copy">${esc(n.error||'生成失败')}</div>`:''}
      ${n.type!=='source'?`<footer class="cs-node-foot"><span>${esc(n.model||((n.type==='video'?state.health?.vidModel:state.health?.imgModel)||'全局模型'))}</span><span>${esc(n.aspect||'9:16')}${n.type==='video'?` · ${Number(n.duration)||5}s`:''}</span>${status==='error'?`<button data-cs="retry" data-id="${esc(n.id)}">重试</button>`:''}${n.outputUrl?`<button data-handoff="audit" data-canvas-node="${esc(n.id)}">🛡️ 合规+查重</button><button data-cs="publish" data-id="${esc(n.id)}">发布</button>`:''}</footer>`:''}</div></article>`;
  }
  function renderNodes() {
    nodesEl.innerHTML=(state.canvas.nodes||[]).map(nodeMarkup).join('');
    nodesEl.querySelectorAll('[data-node-id]').forEach(el=>el.addEventListener('pointerdown',e=>{if(e.target.closest('button,input,textarea,select,video,[data-port-in],[data-port-out]'))return;if(activeTool==='hand'||space)return;const id=el.dataset.nodeId;if(e.shiftKey){selected.has(id)?selected.delete(id):selected.add(id);}else if(!selected.has(id))selected=new Set([id]);selectedEdge=-1;syncSelection();renderInspector();}));
    nodesEl.querySelectorAll('[data-node-drag]').forEach(head=>head.addEventListener('pointerdown',e=>{if(e.target.closest('button')||activeTool==='hand'||!editAllowed())return;e.preventDefault();e.stopPropagation();const id=head.dataset.nodeDrag;if(!e.shiftKey&&!selected.has(id))selected=new Set([id]);else if(e.shiftKey){selected.has(id)?selected.delete(id):selected.add(id);}record();const p=toWorld(e.clientX,e.clientY);drag={kind:'nodes',p,orig:new Map([...selected].map(id=>{const n=state.canvas.nodes.find(x=>x.id===id);return[id,{x:+n.x||0,y:+n.y||0}]}))};syncSelection();renderInspector();window.addEventListener('pointermove',moveNodes);window.addEventListener('pointerup',endNodes,{once:true});}));
    nodesEl.querySelectorAll('[data-port-out]').forEach(port=>port.addEventListener('pointerdown',e=>{if(!editAllowed())return;e.preventDefault();e.stopPropagation();link={from:port.dataset.portOut};pointer=toWorld(e.clientX,e.clientY);renderEdges();window.addEventListener('pointermove',moveLink);window.addEventListener('pointerup',endLink,{once:true});}));
    nodesEl.querySelectorAll('[data-port-in]').forEach(port=>port.addEventListener('pointerup',e=>{if(link){e.stopPropagation();finishLink(port.dataset.portIn);}}));
    nodesEl.querySelectorAll('[data-node-select]').forEach(btn=>btn.addEventListener('click',e=>{e.stopPropagation();selected=new Set([btn.dataset.nodeSelect]);syncSelection();renderInspector();}));
    renderEdges();renderGroups();renderMiniMap();syncSelection();
  }
  function syncSelection(){nodesEl.querySelectorAll('[data-node-id]').forEach(el=>el.classList.toggle('is-active',selected.has(el.dataset.nodeId)));}
  function moveNodes(e){if(!drag||drag.kind!=='nodes')return;const p=toWorld(e.clientX,e.clientY),dx=p.x-drag.p.x,dy=p.y-drag.p.y;for(const[id,o]of drag.orig){const n=state.canvas.nodes.find(x=>x.id===id),el=nodesEl.querySelector(`[data-node-id="${CSS.escape(id)}"]`);if(!n||!el)continue;n.x=Math.round(o.x+dx);n.y=Math.round(o.y+dy);el.style.left=n.x+'px';el.style.top=n.y+'px';}renderSvg();renderGroups();renderMiniMap();}
  function endNodes(){if(drag?.kind==='nodes')touch();drag=null;window.removeEventListener('pointermove',moveNodes);window.removeEventListener('pointerup',endNodes);}
  function renderGroups(){const root=$('#csGroups');root.innerHTML='';for(const g of state.canvas.groups||[]){const ns=g.nodeIds.map(id=>state.canvas.nodes.find(n=>n.id===id)).filter(Boolean);if(ns.length<2)continue;const boxes=ns.map(n=>({n,...cardSize(n.id)}));const x=Math.min(...boxes.map(o=>+o.n.x||0))-14,y=Math.min(...boxes.map(o=>+o.n.y||0))-38,r=Math.max(...boxes.map(o=>(+o.n.x||0)+o.w))+14,b=Math.max(...boxes.map(o=>(+o.n.y||0)+o.h))+14;const el=document.createElement('div');el.className='cs-group-box';el.style.cssText=`left:${x}px;top:${y}px;width:${r-x}px;height:${b-y}px`;el.innerHTML=`<span>${esc(g.name||'分组')}</span><button data-ungroup="${esc(g.id)}">×</button>`;root.append(el);el.querySelector('button').onclick=()=>{record();state.canvas.groups=state.canvas.groups.filter(x=>x.id!==g.id);touch();renderGroups();};}}
  function renderMiniMap(){const map=$('#csMiniMap');if(!map)return;const ns=state.canvas.nodes||[];if(!ns.length){map.innerHTML='<small>画布预览</small>';return;}const W=160,H=96,p=7,xs=ns.map(n=>+n.x||0),ys=ns.map(n=>+n.y||0),minX=Math.min(...xs)-40,maxX=Math.max(...xs)+320,minY=Math.min(...ys)-40,maxY=Math.max(...ys)+200,s=Math.min((W-p*2)/(maxX-minX),(H-p*2)/(maxY-minY));const dots=ns.map(n=>`<i class="cs-map-node ${NODE[n.type]?.tone||'slate'}" style="left:${p+((+n.x||0)-minX)*s}px;top:${p+((+n.y||0)-minY)*s}px;width:${Math.max(3,220*s)}px;height:${Math.max(2,32*s)}px"></i>`).join('');const v=state.canvas.viewport,r=stage.getBoundingClientRect(),vx=-v.x/v.zoom,vy=-v.y/v.zoom;map.innerHTML=`<div class="cs-map-content" style="width:${W}px;height:${H}px">${dots}<b style="left:${p+(vx-minX)*s}px;top:${p+(vy-minY)*s}px;width:${Math.max(8,r.width/v.zoom*s)}px;height:${Math.max(7,r.height/v.zoom*s)}px"></b></div>`;map.onclick=e=>{const mr=map.getBoundingClientRect(),wx=(e.clientX-mr.left-p)/s+minX,wy=(e.clientY-mr.top-p)/s+minY;setViewport({x:stage.clientWidth/2-wx*v.zoom,y:stage.clientHeight/2-wy*v.zoom});};}


  function renderTimeline(){
    const list=$('#csShotList'),ruler=$('#csShotRuler');if(!list||!ruler)return;
    const shots=(state.canvas.nodes||[]).filter(n=>['storybook','image','video'].includes(n.type));
    const total=shots.reduce((sum,n)=>sum+(Number(n.duration)||5),0)||30;
    ruler.innerHTML=Array.from({length:Math.max(2,Math.ceil(total/5)+1)},(_,i)=>'<span>'+String(Math.floor(i*5/60)).padStart(2,'0')+':'+String(i*5%60).padStart(2,'0')+'</span>').join('');
    list.innerHTML=shots.map((n,i)=>'<button class="cs-shot '+(n.type==='video'?'video ':'')+(selected.has(n.id)?'is-selected':'')+'" data-cs="timeline-select" data-id="'+esc(n.id)+'" style="flex:'+(Number(n.duration)||5)+' 1 0"><b>'+String(i+1).padStart(2,'0')+' '+esc(n.title||NODE[n.type]?.name||'镜头')+'</b><small>'+(Number(n.duration)||5)+' 秒 · '+esc(NODE[n.type]?.name||'')+'</small></button>').join('')||'<span class="cs-shot-empty">添加画布节点后，此处显示镜头预览</span>';
  }
  function renderInspector() {
    const panel=$('#csInspector'), node=state.canvas.nodes.find(n=>selected.has(n.id));
    if(!node){panel.hidden=false;panel.innerHTML='<div class="cs-panel-head"><strong>节点设置</strong></div><div class="cs-inspector-empty">选择画布节点或底部镜头，编辑参数与创作要求。</div>';return;} panel.hidden=false;const m=NODE[node.type]||NODE.image;
    const aspect=['9:16','16:9','1:1'].includes(node.aspect)?node.aspect:'9:16';
    panel.innerHTML=`<div class="cs-panel-head"><div><small>NODE SETTINGS</small><strong>${m.icon} ${esc(node.title||m.name)}</strong></div><button data-cs="close-inspector">×</button></div>
      <label class="cs-field"><span>节点名称</span><input data-field="title" maxlength="120" value="${esc(node.title||'')}"></label>
      ${node.type==='source'?`<div class="cs-source-detail">来源 ${esc(node.sourceRef||state.canvas.sourceRef||'未选择')}<p>${esc(node.prompt||'')}</p></div>`:`<label class="cs-field"><span>提示词 <small>上游提示词会作为生成上下文</small></span><textarea data-field="prompt" rows="7" placeholder="描述角色、环境、构图与动作…">${esc(node.prompt||'')}</textarea></label>
      <label class="cs-field"><span>模型 <small>空白时使用全局配置</small></span><input data-field="model" value="${esc(node.model||'')}" placeholder="${esc(node.type==='video'?(state.health?.vidModel||'全局视频模型'):(state.health?.imgModel||'全局生图模型'))}"></label>
      <div class="cs-field-row"><label class="cs-field"><span>画幅</span><select data-field="aspect">${['9:16','16:9','1:1'].map(a=>`<option ${aspect===a?'selected':''}>${a}</option>`).join('')}</select></label>${node.type==='video'?`<label class="cs-field"><span>时长</span><select data-field="duration"><option value="5" ${Number(node.duration||5)===5?'selected':''}>5 秒</option><option value="10" ${Number(node.duration)===10?'selected':''}>10 秒</option></select></label>`:''}</div>
      <div class="cs-field"><span>参考素材</span><div class="cs-reference-actions">${node.referenceUrl?`<img loading="lazy" src="${esc(node.referenceUrl)}" alt="已绑定参考素材">`:''}<button class="cs-button" data-cs="upload-reference" data-id="${esc(node.id)}">上传图片 / 视频</button><button class="cs-button" data-cs="assets">选择资产</button>${node.referenceUrl?`<button class="cs-square" data-cs="clear-reference" data-id="${esc(node.id)}">×</button>`:''}</div></div>
      <div class="cs-panel-actions"><button class="cs-button" data-cs="run-node" data-id="${esc(node.id)}">${node.type==='video'?'生成视频':'生成图片'}</button><button class="cs-button" data-cs="duplicate-node">复制节点</button><button class="cs-button cs-danger" data-cs="delete-selected">删除</button></div>`}
      <div class="cs-panel-foot">${selected.size>1?`已多选 ${selected.size} 个节点 · Shift+G 分组`:'修改后自动保存'}<button data-cs="close-inspector">×</button></div>`;
    panel.querySelectorAll('[data-field]').forEach(input=>{
      input.addEventListener('focus',()=>{if(!input.dataset.history){record();input.dataset.history='1';}});
      const update=()=>{if(!editAllowed())return;const key=input.dataset.field,value=key==='duration'?Number(input.value):input.value;node[key]=value;if(key==='title')renderNodes();touch();};
      input.addEventListener('input',()=>{if(['prompt','model','title'].includes(input.dataset.field)){node[input.dataset.field]=input.value;touch();}});
      input.addEventListener('change',update);
    });
  }
  function renderAssets() {
    syncRail();
    const panel=$('#csAssets');if(panel.hidden)return;
    const query=(panel.querySelector('[data-asset-search]')?.value||'').toLowerCase();
    const raw=[...(state.cloudAssets||[]).map(a=>({...a,_origin:'云仓',_url:a.previewUrl||a.downloadUrl||a.url,_kind:a.mediaKind||a.assetType})),...(state.generations||[]).filter(a=>a.url).map(a=>({...a,_origin:'生成历史',_url:a.url,_kind:a.kind})),...(state.canvas.nodes||[]).filter(a=>a.outputUrl).map(a=>({id:a.id,title:a.title,tag:a.title,_origin:'当前画布',_url:a.outputUrl,_kind:a.outputKind}))];
    const assets=raw.filter(a=>assetTab==='project'?(a._origin==='当前画布'||a.canvasId===state.canvas.id):assetTab==='history'?a._origin==='生成历史':true).filter(a=>(a.title||a.tag||a.name||'').toLowerCase().includes(query));
    panel.innerHTML=`<header class="cs-panel-head"><div><small>ASSETS</small><strong>${assetTab==='project'?'📦 画布项目资产':assetTab==='history'?'生成历史':'全部资产'}</strong></div><button data-cs="close-assets">×</button></header>
      <div class="cs-asset-toolbar"><div class="cs-tabs"><button data-asset-tab="project">项目资产</button><button data-asset-tab="assets" class="${assetTab==='assets'?'active':''}">全部资产</button><button data-asset-tab="history" class="${assetTab==='history'?'active':''}">生成历史</button></div><button class="cs-button" data-cs="upload-asset">＋ 上传图片 / 视频</button></div><input class="cs-asset-search" data-asset-search placeholder="搜索资产名称…" value="${esc(query)}">
      <div class="cs-assets-list">${assets.map(a=>{const url=a._url||'',video=String(a._kind||'').toLowerCase().includes('video');return `<article class="cs-asset-card"><div class="cs-asset-thumb">${url?(video?`<img loading="lazy" src="${esc(a.posterUrl||a.coverUrl||a.thumbUrl||'/api/media-thumb/'+encodeURIComponent(a.id))}" alt="视频封面">`:`<img loading="lazy" src="${esc(url)}" loading="lazy" alt="">`):'▧'}</div><div class="cs-asset-meta"><b>${esc(a.title||a.tag||a.name||'未命名资产')}</b><small>${esc(a._origin)} · ${esc(a.model||a._kind||'素材')}</small><div><button data-cs="attach-asset" data-url="${esc(url)}" ${url?'':'disabled'}>绑定到选中节点</button><button data-handoff="audit" data-asset-id="${esc(a.id)}" data-output-url="${esc(url)}">🛡️ 合规+查重</button><button data-cs="asset-node" data-url="${esc(url)}" data-kind="${video?'video':'image'}" ${url?'':'disabled'}>创建节点</button></div></div></article>`;}).join('')||'<div class="cs-assets-empty">没有匹配的资产</div>'}</div>`;
    panel.querySelectorAll('[data-asset-tab]').forEach(b=>b.onclick=()=>{assetTab=b.dataset.assetTab;renderAssets();});
    panel.querySelector('[data-asset-search]').addEventListener('input',e=>{const start=e.target.selectionStart;renderAssets();const q=panel.querySelector('[data-asset-search]');q.focus();q.setSelectionRange(start,start);});
  }
  function render() {
    state.canvas.nodes ||= [];state.canvas.edges ||= [];state.canvas.groups ||= [];state.canvas.viewport ||= {x:100,y:80,zoom:.9};
    renderStageGates();renderProjects();renderNodes();renderInspector();renderAssets();renderTimeline();setViewport();updateUndo();renderSvg();
    const select=$('#stSourceSelect');if(select)select.value=state.canvas.sourceRef||select.value||'';
    try{localStorage.setItem('director.canvas.lastId',state.canvas.id||'default');}catch{}
    host.classList.toggle('is-running',running);
    host.querySelectorAll('[data-cs="autobuild"],[data-cs="new"],[data-cs="save"],[data-cs="add-node"]').forEach(b=>b.disabled=running);
    const run=$('[data-cs="run-flow"]'),stop=$('[data-cs="stop-flow"]');if(run)run.hidden=running;if(stop)stop.hidden=!running;
    host.querySelectorAll('[data-cs="run-node"],[data-cs="retry"]').forEach(b=>b.disabled=running);
  }
  function renderProjectsOnly(){renderProjects();}
  function fitCanvas(){const ns=state.canvas.nodes||[];if(!ns.length){setViewport({x:stage.clientWidth/2,y:stage.clientHeight/2,zoom:1});return;}const xs=ns.map(n=>+n.x||0),ys=ns.map(n=>+n.y||0),minX=Math.min(...xs),maxX=Math.max(...xs)+300,minY=Math.min(...ys),maxY=Math.max(...ys)+260,z=Math.max(.2,Math.min(1.5,(stage.clientWidth-100)/(maxX-minX),(stage.clientHeight-150)/(maxY-minY)));setViewport({zoom:z,x:(stage.clientWidth-(maxX-minX)*z)/2-minX*z,y:(stage.clientHeight-(maxY-minY)*z)/2-minY*z});}
  function addNode(type, extra={}){if(!editAllowed())return;const meta=NODE[type];if(!meta)return;record();const p=toWorld(stage.getBoundingClientRect().left+stage.clientWidth/2,stage.getBoundingClientRect().top+stage.clientHeight/2),n={id:uid(),type,title:`${meta.name} ${state.canvas.nodes.length+1}`,x:Math.round(p.x-140),y:Math.round(p.y-75),prompt:'',aspect:type==='character'?'1:1':type==='scene'||type==='storybook'?'16:9':'9:16',duration:5,status:'idle',outputUrl:'',...extra};state.canvas.nodes.push(n);selected=new Set([n.id]);touch();render();}
  function deleteSelection(){if(!editAllowed()||!selected.size)return;record();const gone=new Set(selected);state.canvas.nodes=state.canvas.nodes.filter(n=>!gone.has(n.id));state.canvas.edges=state.canvas.edges.filter(e=>!gone.has(e.from)&&!gone.has(e.to));state.canvas.groups=(state.canvas.groups||[]).map(g=>({...g,nodeIds:g.nodeIds.filter(id=>!gone.has(id))})).filter(g=>g.nodeIds.length>1);selected.clear();touch();render();}
  function duplicateSelection(){if(!selected.size||!editAllowed())return;record();const old=(state.canvas.nodes||[]).filter(n=>selected.has(n.id)),ids=new Map(old.map(n=>[n.id,uid()])),copies=old.map(n=>({...clone(n),id:ids.get(n.id),x:(+n.x||0)+44,y:(+n.y||0)+44,status:n.outputUrl?'done':'idle'}));state.canvas.nodes.push(...copies);state.canvas.edges.push(...state.canvas.edges.filter(e=>ids.has(e.from)&&ids.has(e.to)).map(e=>({from:ids.get(e.from),to:ids.get(e.to)})));selected=new Set(copies.map(n=>n.id));touch();render();}
  function groupSelection(){if(selected.size<2)return toast('至少选择两个节点');record();state.canvas.groups||=[];state.canvas.groups.push({id:uid('grp'),name:`分组 ${state.canvas.groups.length+1}`,nodeIds:[...selected]});touch();renderGroups();}
  function ungroupSelection(){const ids=new Set(selected),groups=(state.canvas.groups||[]).filter(g=>g.nodeIds.some(id=>ids.has(id)));if(!groups.length)return toast('所选节点不在分组中');record();const gone=new Set(groups.map(g=>g.id));state.canvas.groups=state.canvas.groups.filter(g=>!gone.has(g.id));touch();renderGroups();}
  function undo(){if(!undoStack.length||running)return;redoStack.push(snap());state.canvas=undoStack.pop();selected.clear();touch();render();updateUndo();}
  function redo(){if(!redoStack.length||running)return;undoStack.push(snap());state.canvas=redoStack.pop();selected.clear();touch();render();updateUndo();}
  function topologicalOrder(){const ns=state.canvas.nodes||[],ids=new Set(ns.map(n=>n.id)),degree=Object.fromEntries(ns.map(n=>[n.id,0])),out=Object.fromEntries(ns.map(n=>[n.id,[]]));for(const e of state.canvas.edges||[]){if(ids.has(e.from)&&ids.has(e.to)){degree[e.to]++;out[e.from].push(e.to);}}const q=ns.filter(n=>degree[n.id]===0).map(n=>n.id),order=[];while(q.length){const id=q.shift();order.push(id);for(const to of out[id])if(--degree[to]===0)q.push(to);}if(order.length!==ns.length)throw new Error('连线存在环路，请先调整');return order;}
  function unavailableAncestor(nodeId,unavailable){const visited=new Set([nodeId]),stack=[nodeId];while(stack.length){const id=stack.pop();for(const edge of state.canvas.edges||[]){if(edge.to!==id)continue;if(unavailable.has(edge.from))return edge.from;if(!visited.has(edge.from)){visited.add(edge.from);stack.push(edge.from);}}}return ''; }
  async function runNode(id){if(running)return;if(dirty)await saveCanvasNow();running=true;const node=state.canvas.nodes.find(x=>x.id===id);if(node)node.status='running';renderCanvas();try{const r=await api(`/api/canvases/${encodeURIComponent(state.canvas.id)}/nodes/${encodeURIComponent(id)}/run`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({})});state.canvas=r.canvas;state.canvas.groups ||= [];dirty=false;rev++;toast('节点生成完成');}catch(e){try{const r=await api(`/api/canvases/${encodeURIComponent(state.canvas.id)}`);state.canvas=r.canvas;state.canvas.groups ||= [];}catch{}toast('节点生成失败：'+e.message,6500);}finally{running=false;renderCanvas();}}
  const stageTypes=[['character','scene'],['storybook'],['image'],['video']];
  function stageNumber(n){return stageTypes.findIndex(types=>types.includes(n.type))+1;}
  function activeStage(){for(let i=1;i<=4;i++)if(!state.canvas.stageApprovals?.[String(i)])return i;return 4;}
  function renderStageGates(){const root=$('#csStageGates');if(!root)return;const current=activeStage();$('#csMode').value=state.canvas.mode||'replicate';root.innerHTML=['人物 / 场景','AI 故事本','关键帧 / 分镜图','首帧生视频'].map((label,i)=>{const step=i+1,ns=state.canvas.nodes.filter(n=>stageNumber(n)===step),done=ns.filter(n=>n.status==='done'&&n.outputUrl).length;return '<div class="cs-phase '+(step===current?'active':'')+'"><b>'+step+' · '+label+'</b><small>'+(state.canvas.stageApprovals?.[step]?'已确认':done+'/'+ns.length+' 完成')+'</small></div>';}).join('')+'<button class="cs-button" data-cs="confirm-stage" '+(running?'disabled':'')+'>'+(current===4?'✅ 确认完成':'✅ 确认进入下一环节')+'</button>';}
  async function runFlow(){if(running)return;try{if(dirty)await saveCanvasNow();const stage=activeStage(),order=topologicalOrder().filter(id=>stageNumber(state.canvas.nodes.find(n=>n.id===id))===stage);running=true;stopAfterNode=false;render();let failed=0;for(const id of order){if(stopAfterNode)break;const n=state.canvas.nodes.find(x=>x.id===id);if(n.status==='done'&&n.outputUrl)continue;n.status='running';renderCanvas();try{const r=await api('/api/canvases/'+encodeURIComponent(state.canvas.id)+'/nodes/'+encodeURIComponent(id)+'/run',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({stageRun:true})});state.canvas=r.canvas;dirty=false;rev++;}catch(e){failed++;try{state.canvas=(await api('/api/canvases/'+encodeURIComponent(state.canvas.id))).canvas;}catch{}toast((n.title||id)+'：'+e.message,6500);}renderCanvas();}toast(failed?'当前阶段存在失败节点，请单独重试':'阶段 '+stage+' 已停止。检查资产后点击「确认进入下一环节」。',6500);}catch(e){toast(e.message,6500);}finally{running=false;render();}}
  async function ensureBoundProject(ref, sourceType, data={}) {
    if(!ref)return;
    const projectType=sourceType==='creative'?'upgrade':'replicate',boundSourceId=projectType+':'+ref;
    const task=projectBinding.catch(()=>{}).then(async()=>{
      if(state.canvas.boundSourceId===boundSourceId)return;
      await flush();
      const projects=(await api('/api/canvases')).items||[];
      const existing=projects.find(project=>project.boundSourceId===boundSourceId);
      if(existing){
        if(existing.id===state.canvas.id){const current=await api('/api/canvases/'+encodeURIComponent(existing.id));state.canvas=current.canvas;render();}
        else await switchProject(existing.id);
      }else{
        const title=(projectType==='upgrade'?'升级 · ':'复刻 · ')+(data.title||data.displayName||data.source?.filename||'未命名来源');
        await createProject({name:title,projectType,boundSourceId,mode:projectType,sourceRef:ref,nodes:[],edges:[],groups:[],viewport:{x:150,y:100,zoom:.9}},title);
      }
      const select=$('#stSourceSelect');if(select&&[...select.options].some(option=>option.value===ref))select.value=ref;
    });
    projectBinding=task;
    try{await task;}finally{if(projectBinding===task)projectBinding=Promise.resolve();}
  }
  async function autoBuild(){if(running)return;const src=await getSelectedSource?.();if(!src?.data)return toast('请先选择拆片或升级来源');const d=src.data,ref=$('#stSourceSelect')?.value||'',gs=d.globalSpec||{},chars=Array.isArray(d.characters)?d.characters:[],scenes=Array.isArray(d.scenes)?d.scenes:[];await ensureBoundProject(ref,src.type,d);const story=d.storyBookMeta?.fullPromptZh||d.concept?.synopsis||d.storyBookMeta?.storySpine||'根据来源梳理连续故事和镜头提示词。';record();const nodes=[],edges=[],sourceId='n_source';
    nodes.push({id:sourceId,type:'source',title:src.type==='job'?`拆片源 · ${d.displayName||d.source?.filename||'视频'}`:`升级源 · ${d.title||'方案'}`,sourceRef:ref,x:-440,y:0,aspect:'9:16',prompt:d.concept?.synopsis||d.storyBookMeta?.storySpine||'拆片 / 爆款升级内容来源',status:'done'});
    const assetIds=[];const total=chars.length+scenes.length;let y=-Math.max(0,(total-1)*62);
    chars.forEach((c,i)=>{const id=`n_char_${i+1}_${Date.now().toString(36)}`;assetIds.push(id);nodes.push({id,type:'character',title:`@${c.name||`人物 ${i+1}`}`,x:-60,y:y+i*124,aspect:'1:1',prompt:[c.appearance,c.outfit,c.consistencyPromptZh,gs.globalPromptPrefixZh].filter(Boolean).join('；'),status:'idle'});});
    scenes.forEach((s,i)=>{const id=`n_scene_${i+1}_${Date.now().toString(36)}`;assetIds.push(id);nodes.push({id,type:'scene',title:`@${s.name||`场景 ${i+1}`}`,x:-60,y:y+(chars.length+i)*124,aspect:'16:9',prompt:[s.environment,s.props,s.lightingMeasured,s.scenePromptZh].filter(Boolean).join('；'),status:'idle'});});
    if(!chars.length){const id='n_char_placeholder';assetIds.push(id);nodes.push({id,type:'character',title:'@主角',x:-60,y:0,aspect:'1:1',prompt:'根据来源补充人物外观与服装特征。',status:'idle'});}
    if(!scenes.length){const id='n_scene_placeholder';assetIds.push(id);nodes.push({id,type:'scene',title:'@主场景',x:-60,y:124,aspect:'16:9',prompt:'根据来源补充空间、道具和光影特征。',status:'idle'});}
    const bookId='n_storybook',imageId='n_keyframe',videoId='n_video';nodes.push({id:bookId,type:'storybook',title:'AI 故事本 · 分镜',x:300,y:-110,aspect:'16:9',prompt:story,status:'idle'});nodes.push({id:imageId,type:'image',title:'首帧关键画面',x:680,y:-110,aspect:'9:16',prompt:`基于故事本及人物、场景资产生成关键画面。${gs.globalPromptPrefixZh||''}`,status:'idle'});nodes.push({id:videoId,type:'video',title:'首帧图生视频',x:1060,y:-110,aspect:'9:16',duration:5,prompt:'承接上游首帧画面，依故事本节奏平滑运镜并自然表演。',status:'idle'});
    assetIds.forEach(id=>edges.push({from:sourceId,to:id},{from:id,to:bookId}));edges.push({from:sourceId,to:bookId},{from:bookId,to:imageId},{from:imageId,to:videoId});
    const shots=(d.shots||d.storyboard||[]).slice(0,Math.max(1,Math.floor((295-nodes.length)/2)));
    if(shots.length){const baseImage=nodes.find(n=>n.id===imageId),baseVideo=nodes.find(n=>n.id===videoId);shots.forEach((shot,i)=>{const framePrompt=shot.imagePromptZh||shot.imagePrompt||shot.promptZh||shot.visualPrompt||shot.visual||shot.description||shot.content||'';const motionPrompt=shot.videoPromptZh||shot.videoPrompt||shot.motionPrompt||shot.cameraMovement||shot.camera||'自然表演，保持人物场景一致';if(i===0){baseImage.title='第 1 镜 · 关键帧';baseImage.prompt=String(framePrompt||baseImage.prompt);baseVideo.title='第 1 镜 · 视频';baseVideo.prompt=String(motionPrompt);}else{const img='n_frame_'+i,vid='n_shot_'+i;nodes.push({...baseImage,id:img,title:'第 '+(i+1)+' 镜 · 关键帧',y:-110+i*300,prompt:String(framePrompt||baseImage.prompt)});nodes.push({...baseVideo,id:vid,title:'第 '+(i+1)+' 镜 · 视频',y:-110+i*300,prompt:String(motionPrompt)});edges.push({from:bookId,to:img},{from:img,to:vid});}});}
    state.canvas={...state.canvas,mode:src.type==='job'?'replicate':'upgrade',stageApprovals:{},sourceRef:ref,nodes,edges,groups:[],viewport:{x:stage.clientWidth*.22,y:stage.clientHeight*.48,zoom:.78}};selected.clear();touch();render();await saveCanvasNow();toast(`全量资产流已搭建：${chars.length} 名人物、${scenes.length} 个场景，全部连入故事本与生成链`);}
  async function switchProject(id){if(!id||id===state.canvas.id)return;if(running)return toast('流程运行期间暂不切换画布');try{await flush();const r=await api(`/api/canvases/${encodeURIComponent(id)}`);state.canvas=r.canvas;state.canvasLoaded=true;selected.clear();undoStack.length=0;redoStack.length=0;const source=$('#stSourceSelect');if(source&&[...source.options].some(option=>option.value===state.canvas.sourceRef))source.value=state.canvas.sourceRef;try{localStorage.setItem('director.canvas.lastId',id);}catch{}render();}catch(e){toast('画布切换失败：'+e.message,5000);renderProjects();}}
  async function createProject(graph,name){await flush();const data=graph?{...graph,name:name||graph.name||'画布副本'}:{name:name||'新建画布',projectType:'custom',boundSourceId:'',sourceRef:'',nodes:[],edges:[],groups:[],viewport:{x:150,y:100,zoom:.9}};delete data.id;const r=await api('/api/canvases',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)});state.canvas=r.canvas;state.canvasLoaded=true;dirty=false;rev=0;selected.clear();undoStack.length=0;redoStack.length=0;const source=$('#stSourceSelect');if(source&&[...source.options].some(option=>option.value===state.canvas.sourceRef))source.value=state.canvas.sourceRef;await loadProjects();render();try{localStorage.setItem('director.canvas.lastId',state.canvas.id);}catch{}return r.canvas;}
  async function uploadImage(file,nodeId){if(!file)return;if(file.size>200*1024*1024)return toast('单次上传最大 200MB');if(!['image/png','image/jpeg','image/webp','video/mp4'].includes(file.type))return toast('支持 PNG、JPEG、WebP 和 MP4');if(!nodeId){addNode(file.type==='video/mp4'?'video':'image');nodeId=[...selected][0];}try{if(dirty)await saveCanvasNow();const base64=await new Promise((resolve,reject)=>{const fr=new FileReader();fr.onerror=()=>reject(new Error('图片读取失败'));fr.onload=()=>resolve(String(fr.result).split(',')[1]||'');fr.readAsDataURL(file);});const r=await api(`/api/canvases/${encodeURIComponent(state.canvas.id)}/nodes/${encodeURIComponent(nodeId)}/upload`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({base64})});state.canvas=r.canvas;rev++;dirty=false;render();toast('素材已上传替换，后续节点会读取新资产');}catch(e){toast('上传失败：'+e.message,6000);}}
  function downloadGraph(){const blob=new Blob([JSON.stringify(state.canvas,null,2)],{type:'application/json'}),url=URL.createObjectURL(blob),a=document.createElement('a');a.href=url;a.download=(state.canvas.name||'canvas').replace(/[\\/:*?"<>|]/g,'_')+'.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);}
  async function attachAsset(url){const n=state.canvas.nodes.find(x=>selected.has(x.id));if(!n)return toast('先选择要接收素材的节点');record();n.referenceUrl=url;if(['character','scene'].includes(n.type)){n.outputUrl=url;n.outputKind='image';n.status='done';n.error='';}touch();render();}


  function renderSvg(){
    const ns=state.canvas.nodes||[];let x0=0,y0=0,w=800,h=600;
    if(ns.length){const xs=ns.map(n=>+n.x||0),ys=ns.map(n=>+n.y||0);x0=Math.min(...xs)-260;y0=Math.min(...ys)-220;w=Math.max(...xs)+720-x0;h=Math.max(...ys)+520-y0;}
    edgesEl.style.left=x0+'px';edgesEl.style.top=y0+'px';edgesEl.setAttribute('width',w);edgesEl.setAttribute('height',h);edgesEl.setAttribute('viewBox',`${x0} ${y0} ${w} ${h}`);
    const paths=(state.canvas.edges||[]).map((edge,index)=>`<path class="cs-edge ${selectedEdge===index?'is-selected':''}" data-edge="${index}" d="${edgePath(edge)}"/>`);
    if(link&&pointer){const n=state.canvas.nodes.find(x=>x.id===link.from);if(n){const s=cardSize(n.id),x=(+n.x||0)+s.w,y=(+n.y||0)+s.h/2,dx=Math.max(64,Math.abs(pointer.x-x)*.45);paths.push(`<path class="cs-edge cs-edge-live" d="M ${x} ${y} C ${x+dx} ${y},${pointer.x-dx} ${pointer.y},${pointer.x} ${pointer.y}"/>`);}}
    edgesEl.innerHTML=paths.join('');edgesEl.querySelectorAll('[data-edge]').forEach(el=>el.addEventListener('pointerdown',e=>{e.preventDefault();e.stopPropagation();selectedEdge=+el.dataset.edge;link={reroute:selectedEdge,from:state.canvas.edges[selectedEdge].from};pointer=toWorld(e.clientX,e.clientY);renderSvg();window.addEventListener('pointermove',moveLink);window.addEventListener('pointerup',endLink,{once:true});}));
  }
  // Keep SVG world coordinates aligned even when nodes are beyond the initial viewport.
  function renderCanvas(){renderStageGates();renderNodes();renderInspector();renderAssets();renderTimeline();setViewport();updateUndo();renderSvg();}
  const runButton=document.createElement('button');runButton.className='cs-button cs-primary cs-run-flow';runButton.dataset.cs='run-flow';runButton.textContent='▶ 运行当前阶段';$('.cs-topbar').append(runButton);
  const stopButton=document.createElement('button');stopButton.className='cs-button cs-danger';stopButton.dataset.cs='stop-flow';stopButton.textContent='停止后续';stopButton.hidden=true;$('.cs-topbar').append(stopButton);
  async function configLibtvKey(){
    const cfg=await api('/api/settings').catch(()=>({settings:{}}));
    const cur=cfg.settings||{};
    const key=prompt('请输入 LibTV Access Key（liblib.tv → 插件/CLI 获取）\n当前状态：'+(cur.hasLibtvAccessKey?(cur.libtvAccessKeyMasked||'已配置'):'未配置')+'\n留空并确定可清空已存 Key','');
    if(key===null)return;
    try{
      await api('/api/settings',{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify(key.trim()?{libtvAccessKey:key.trim()}:{clearLibtvAccessKey:true})});
      toast(key.trim()?'LibTV Access Key 已保存':'已清空 LibTV Key');
    }catch(err){toast('保存失败：'+err.message,6000);}
  }
  async function syncToLibtv(){
    if(dirty){try{await saveCanvasNow();}catch(err){return toast('同步前保存失败：'+err.message,6000);}}
    let accessKey='';
    const cfg=await api('/api/settings').catch(()=>({settings:{}}));
    if(!cfg.settings?.hasLibtvAccessKey){
      const key=prompt('首次一键复刻到 LibTV 需要 Access Key（liblib.tv → 插件/CLI 获取）：','');
      if(!key||!key.trim())return toast('未填写 LibTV Access Key');
      accessKey=key.trim();
      try{await api('/api/settings',{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify({libtvAccessKey:accessKey})});}catch(err){return toast('保存 Key 失败：'+err.message,6000);}
    }
      setSave('正在复刻到 LibTV…','saving');
    try{
      const r=await api(`/api/canvases/${encodeURIComponent(state.canvas.id)}/sync-libtv`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(accessKey?{accessKey}:{})});
      setSave('已复刻到 LibTV','saved');
      const how = r.mode==='cli' ? 'CLI 精确逐节点' : 'LibTV Agent 1:1';
      toast(`已${how}复刻：${r.nodesCreated||0} 节点 · ${r.edgesCreated||0} 连线 · ${r.uploadedCount||0} 素材${r.skipped?.length?'，跳过 '+r.skipped.length+' 个':''}`,6000);
      if(r.projectUrl)window.open(r.projectUrl,'_blank','noopener');
    }catch(err){setSave('复刻失败','error');toast('复刻失败：'+err.message,8000);}
  }
  host.addEventListener('click',async e=>{
    const tool=e.target.closest('[data-tool]');if(tool){activeTool=tool.dataset.tool;host.querySelectorAll('[data-tool]').forEach(b=>b.classList.toggle('is-active',b===tool));return;}
    const b=e.target.closest('[data-cs]');if(!b)return;const action=b.dataset.cs;
    if(action==='new'){const name=prompt('新建画布名称','创作画布');if(name?.trim())try{await createProject(null,name.trim());}catch(err){toast(err.message,6000);}return;}
    if(action==='rename'){const name=prompt('画布名称',state.canvas.name||'创作画布');if(name?.trim()){record();state.canvas.name=name.trim().slice(0,120);touch();renderProjects();saveCanvasNow().catch(err=>toast(err.message,6000));}return;}
    if(action==='duplicate-project'){try{await createProject({...snap(),name:(state.canvas.name||'画布')+' 副本',projectType:'custom',boundSourceId:''});toast('画布副本已创建');}catch(err){toast(err.message,6000);}return;}
    if(action==='delete-project'){if(state.canvas.id==='default')return toast('默认画布不可删除');if(!confirm(`确认删除“${state.canvas.name||'未命名画布'}”？`))return;try{await flush();await api(`/api/canvases/${encodeURIComponent(state.canvas.id)}`,{method:'DELETE'});await loadProjects();const next=state.canvasProjects[0];if(next)await switchProject(next.id);toast('画布已删除');}catch(err){toast(err.message,6000);}return;}
    if(action==='undo'){undo();return;}
    if(action==='redo'){redo();return;}
    if(action==='export-video'){const n=state.canvas.nodes.find(n=>selected.has(n.id)&&n.outputKind==='video'&&n.outputUrl)||[...state.canvas.nodes].reverse().find(n=>n.outputKind==='video'&&n.outputUrl);if(!n)return toast('请先生成视频，再导出成片');const a=document.createElement('a');a.href=n.outputUrl;a.download=(n.title||'创作成片')+'.mp4';a.target='_blank';a.rel='noopener';a.click();return;}
    if(action==='save'){try{await saveCanvasNow({toast:true});}catch(err){toast('保存失败：'+err.message,6000);}return;}
    if(action==='export'){const blob=new Blob([JSON.stringify(state.canvas,null,2)],{type:'application/json'}),url=URL.createObjectURL(blob),a=document.createElement('a');a.href=url;a.download=(state.canvas.name||'canvas').replace(/[\\/:*?"<>|]/g,'_')+'.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);return;}
    if(action==='sync-libtv'){await syncToLibtv();return;}
    if(action==='config-libtv'){await configLibtvKey();return;}
    if(action==='export-libtv-brief'){try{const r=await api(`/api/canvases/${encodeURIComponent(state.canvas.id)}/libtv-brief`);const blob=new Blob([JSON.stringify(r.manifest||r.brief,null,2)],{type:'application/json'}),url=URL.createObjectURL(blob),a=document.createElement('a');a.href=url;a.download=(r.manifest?.name||r.brief.name||'canvas').replace(/[\\/:*?"<>|]/g,'_')+'_libtv_replicate.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);toast('LibTV 1:1 复刻清单已导出');}catch(err){toast('导出失败：'+err.message,6000);}return;}
    if(action==='autobuild'){try{await autoBuild();}catch(err){toast('自动搭建失败：'+err.message,6000);}return;}
    if(action==='add-toggle'){const menu=$('#csAddMenu');menu.hidden=!menu.hidden;return;}
    if(action==='palette'){const p=$('#csPalette');p.hidden=!p.hidden;$('#csAssets').hidden=true;$('#csAddMenu').hidden=true;syncRail();return;}
    if(action==='close-palette'){$('#csPalette').hidden=true;syncRail();return;}
    if(action==='add-node'){addNode(b.dataset.type);$('#csAddMenu').hidden=true;$('#csPalette').hidden=true;syncRail();return;}
    if(action==='assets'){const p=$('#csAssets');p.hidden=!p.hidden&&assetTab!=='history';$('#csPalette').hidden=true;assetTab='project';renderAssets();return;}
    if(action==='history'){const p=$('#csAssets');p.hidden=false;$('#csPalette').hidden=true;assetTab='history';renderAssets();return;}
    if(action==='close-assets'){ $('#csAssets').hidden=true;syncRail();return;}
    if(action==='timeline-select'){selected=new Set([b.dataset.id]);renderNodes();renderInspector();renderTimeline();return;}
    if(action==='close-inspector'){selected.clear();renderInspector();syncSelection();renderTimeline();return;}
    if(action==='fit'){fitCanvas();return;}
    if(action==='zoom-in'||action==='zoom-out'){const r=stage.getBoundingClientRect();zoomAt(r.left+r.width/2,r.top+r.height/2,action==='zoom-in'?1.15:1/1.15);return;}
    if(action==='confirm-stage'){if(running)return;try{await flush();const r=await api('/api/canvases/'+encodeURIComponent(state.canvas.id)+'/confirm-stage',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({stage:activeStage()})});state.canvas=r.canvas;render();toast('阶段已确认；点击运行当前阶段才会继续生成');}catch(err){toast(err.message,6000);}return;}
    if(action==='run-flow'){await runFlow();return;}
    if(action==='stop-flow'){stopAfterNode=true;setSave('当前节点完成后停止','saving');toast('已请求停止后续节点');return;}
    if(action==='run-node'||action==='retry'){await runNode(b.dataset.id);return;}
    if(action==='delete-selected'){deleteSelection();return;}
    if(action==='duplicate-node'){duplicateSelection();return;}
    if(action==='group'){groupSelection();return;}
    if(action==='ungroup'){ungroupSelection();return;}
    if(action==='upload-reference'){const input=$('[data-cs-image]');input.dataset.node=b.dataset.id;input.click();return;}
    if(action==='upload-asset'){const input=$('[data-cs-image]');input.dataset.node='';input.click();return;}
    if(action==='clear-reference'){const n=state.canvas.nodes.find(x=>x.id===b.dataset.id);if(n){record();n.referenceUrl='';touch();renderCanvas();}return;}
    if(action==='attach-asset'){await attachAsset(b.dataset.url);return;}
    if(action==='asset-node'){const kind=b.dataset.kind==='video'?'video':'image';addNode(kind,{title:'资产 · '+kind,outputUrl:b.dataset.url,outputKind:kind,status:'done'});return;}
    if(action==='publish'){try{await api(`/api/canvases/${encodeURIComponent(state.canvas.id)}/nodes/${encodeURIComponent(b.dataset.id)}/export`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({destination:'cloud'})});toast('资产已发布至本地云仓');if(refreshAll)await refreshAll();}catch(err){toast('发布失败：'+err.message,6000);}return;}
  });
  $('#csMode').addEventListener('change',()=>{record();state.canvas.mode=$('#csMode').value;state.canvas.stageApprovals={};touch();renderStageGates();});
  $('#csProject').addEventListener('change',e=>switchProject(e.target.value));
  $('#stSourceSelect')?.addEventListener('change',async()=>{const ref=$('#stSourceSelect').value||'';if(!ref)return;try{const src=await getSelectedSource?.();await ensureBoundProject(ref,src?.type|| (ref.startsWith('cr:')?'creative':'job'),src?.data||{});}catch(err){const select=$('#stSourceSelect');if(select&&[...select.options].some(option=>option.value===state.canvas.sourceRef))select.value=state.canvas.sourceRef;toast('切换来源画布失败：'+err.message,6000);}});
  $('[data-cs-import]').addEventListener('change',async e=>{const file=e.target.files?.[0];e.target.value='';if(!file)return;try{const data=JSON.parse(await file.text());if(!data||!Array.isArray(data.nodes)||!Array.isArray(data.edges))throw new Error('JSON 缺少 nodes / edges');data.projectType='custom';data.boundSourceId='';await createProject(data,data.name||file.name.replace(/\.json$/i,''));toast('画布项目已导入');}catch(err){toast('导入失败：'+err.message,6000);}});
  $('[data-cs-image]').addEventListener('change',e=>{const file=e.target.files?.[0],id=e.target.dataset.node;e.target.value='';uploadImage(file,id);});
  $('#csAssets').addEventListener('input',e=>{if(e.target.matches('[data-asset-search]')){const pos=e.target.selectionStart;renderAssets();const next=$('#csAssets [data-asset-search]');next.focus();next.setSelectionRange(pos,pos);}});
  host.addEventListener('pointerdown',e=>{
    if(e.target.closest('.cs-node,.cs-float-panel,.cs-side-rail,.cs-dock,.cs-minimap,.cs-topbar,.cs-shot-track,.cs-stage-gates')||e.target.closest('.cs-edge'))return;
    stage.focus({preventScroll:true});
    const pan=activeTool==='hand'||space||e.button===1;
    if(pan&&(e.button===0||e.button===1)){e.preventDefault();drag={kind:'pan',x:e.clientX,y:e.clientY,vx:state.canvas.viewport.x,vy:state.canvas.viewport.y};stage.classList.add('is-panning');window.addEventListener('pointermove',moveStage);window.addEventListener('pointerup',endStage,{once:true});return;}
    if(e.button!==0)return;
    if(!e.shiftKey){selected.clear();selectedEdge=-1;renderInspector();syncSelection();return;}
    const r=stage.getBoundingClientRect(),x=e.clientX-r.left,y=e.clientY-r.top,v=state.canvas.viewport;marquee={x,y,wx:(x-v.x)/v.zoom,wy:(y-v.y)/v.zoom,keep:new Set(selected)};const box=$('#csMarquee');box.hidden=false;box.style.cssText=`left:${x}px;top:${y}px;width:0;height:0`;window.addEventListener('pointermove',moveStage);window.addEventListener('pointerup',endStage,{once:true});
  });
  function moveStage(e){if(drag?.kind==='pan'){setViewport({x:drag.vx+e.clientX-drag.x,y:drag.vy+e.clientY-drag.y});return;}if(!marquee)return;const r=stage.getBoundingClientRect(),x=e.clientX-r.left,y=e.clientY-r.top,a=marquee,box=$('#csMarquee');box.style.left=Math.min(x,a.x)+'px';box.style.top=Math.min(y,a.y)+'px';box.style.width=Math.abs(x-a.x)+'px';box.style.height=Math.abs(y-a.y)+'px';const p=toWorld(e.clientX,e.clientY),l=Math.min(a.wx,p.x),rr=Math.max(a.wx,p.x),t=Math.min(a.wy,p.y),bb=Math.max(a.wy,p.y);selected=new Set(a.keep);for(const n of state.canvas.nodes){const s=cardSize(n.id);if((+n.x||0)<rr&&(+n.x||0)+s.w>l&&(+n.y||0)<bb&&(+n.y||0)+s.h>t)selected.add(n.id);}syncSelection();renderInspector();}
  function endStage(){stage.classList.remove('is-panning');window.removeEventListener('pointermove',moveStage);window.removeEventListener('pointerup',endStage);if(drag?.kind==='pan'){drag=null;touch();return;}if(marquee){marquee=null;$('#csMarquee').hidden=true;}}
  stage.addEventListener('wheel',e=>{e.preventDefault();if(e.metaKey||e.ctrlKey)zoomAt(e.clientX,e.clientY,Math.exp(-e.deltaY*.002));else{const v=state.canvas.viewport;setViewport({x:v.x-e.deltaX,y:v.y-e.deltaY});touch();}},{passive:false});
  window.addEventListener('keydown',e=>{if(!host.classList.contains('active'))return;const field=e.target.closest('input,textarea,select,[contenteditable="true"]');if(e.code==='Space'&&!field){space=true;stage.classList.add('is-hand-temp');e.preventDefault();return;}if(field)return;const mod=e.metaKey||e.ctrlKey,key=e.key.toLowerCase();if(mod&&key==='z'){e.preventDefault();e.shiftKey?redo():undo();return;}if(mod&&key==='y'){e.preventDefault();redo();return;}if(mod&&key==='0'){e.preventDefault();fitCanvas();return;}if(mod&&key==='d'){e.preventDefault();duplicateSelection();return;}if(mod&&key==='c'&&selected.size){e.preventDefault();state._canvasClipboard=clone(state.canvas.nodes.filter(n=>selected.has(n.id)));state._canvasEdgeClipboard=clone(state.canvas.edges.filter(x=>selected.has(x.from)&&selected.has(x.to)));return;}if(mod&&key==='v'&&state._canvasClipboard?.length){e.preventDefault();record();const copies=clone(state._canvasClipboard).map(n=>({...n,id:uid(),x:(+n.x||0)+46,y:(+n.y||0)+46}));state.canvas.nodes.push(...copies);selected=new Set(copies.map(n=>n.id));touch();renderCanvas();return;}if(key==='v'&&!mod){activeTool='select';host.querySelectorAll('[data-tool]').forEach(b=>b.classList.toggle('is-active',b.dataset.tool==='select'));return;}if(key==='h'&&!mod){activeTool='hand';host.querySelectorAll('[data-tool]').forEach(b=>b.classList.toggle('is-active',b.dataset.tool==='hand'));return;}if(key==='g'&&!mod){e.shiftKey?ungroupSelection():groupSelection();return;}if((key==='delete'||key==='backspace')&&(selected.size||selectedEdge>=0)){e.preventDefault();if(selectedEdge>=0){record();state.canvas.edges.splice(selectedEdge,1);selectedEdge=-1;touch();renderSvg();}else deleteSelection();return;}if(key==='escape'){link=null;pointer=null;selected.clear();renderCanvas();}},true);
  window.addEventListener('keyup',e=>{if(e.code==='Space'){space=false;stage.classList.remove('is-hand-temp');}});window.addEventListener('blur',()=>{space=false;stage.classList.remove('is-hand-temp');});
  window.addEventListener('beforeunload',e=>{if(dirty){e.preventDefault();e.returnValue='';}});
  document.addEventListener('click',e=>{const nav=e.target.closest('.nav-item');if(nav&&nav.dataset.view!=='studio'&&dirty&&!running)flush().catch(err=>toast('切换前保存失败：'+err.message,6000));},{capture:true});
  function renderMiniMap(){const map=$('#csMiniMap');if(!map)return;const ns=state.canvas.nodes||[];if(!ns.length){map.innerHTML='<small>画布预览</small>';return;}const W=160,H=96,p=7,xs=ns.map(n=>+n.x||0),ys=ns.map(n=>+n.y||0),minX=Math.min(...xs)-40,maxX=Math.max(...xs)+320,minY=Math.min(...ys)-40,maxY=Math.max(...ys)+220,s=Math.min((W-p*2)/(maxX-minX),(H-p*2)/(maxY-minY)),dots=ns.map(n=>`<i class="cs-map-node ${NODE[n.type]?.tone||'slate'}" style="left:${p+((+n.x||0)-minX)*s}px;top:${p+((+n.y||0)-minY)*s}px;width:${Math.max(3,220*s)}px;height:${Math.max(2,32*s)}px"></i>`).join(''),v=state.canvas.viewport,r=stage.getBoundingClientRect(),vx=-v.x/v.zoom,vy=-v.y/v.zoom;map.innerHTML=`<div class="cs-map-content" style="width:${W}px;height:${H}px">${dots}<b style="left:${p+(vx-minX)*s}px;top:${p+(vy-minY)*s}px;width:${Math.max(8,r.width/v.zoom*s)}px;height:${Math.max(7,r.height/v.zoom*s)}px"></b></div>`;map.onclick=e=>{const mr=map.getBoundingClientRect(),wx=(e.clientX-mr.left-p)/s+minX,wy=(e.clientY-mr.top-p)/s+minY;setViewport({x:stage.clientWidth/2-wx*v.zoom,y:stage.clientHeight/2-wy*v.zoom});};}

  render();
  renderProjects();
  return { render: renderCanvas, renderProjects, flush, save: saveCanvasNow, runFlow, fit: fitCanvas, createProject, autoBuild };
}
