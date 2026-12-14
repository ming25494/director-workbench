import { initCanvasStudio } from './canvas.js';

const $ = (id) => document.getElementById(id);

const VIEW_META = {
  jobs: ['1. 拆片任务池', '上传视频拆解，或点开已有视频进入「拆解与反推」'],
  reverse: ['2. 拆解与反推', '同屏查看逐镜分镜墙、爆点分析、1:1 思路、全局设定/负面词、人物/场景资产与 AI 提示词'],
  creative: ['3. AI 爆款升级', '基于拆片源视频的反推基因与爆点公式，按爆款选题做二次原创升级（无原片画面干扰）'],
  studio: ['4. AI 创作画布', 'LibTV 风格节点连线画布：@人物 / @场景 → AI 故事本 → 生图 → 首帧生视频，一步步连线流转所有资产'],
  remix: ['8. 🥢 筷子混剪', '从本地上传库和千川素材库切镜入池，按爆款结构批量拼剪'],
  post: ['9. ✂️ 精剪与后期', '五段转化结构精细编辑：镜头、入出点、运镜、口播、声音与字幕'],
  batch: ['5. 批量工作流', '异步队列 · 灰度试产抽检 · 失败单条重试：1模板×多产品批量裂变 / 多视频批量反推'],
  cloud: ['6. 云端视频库', '统一归档原片 / AI 素材 / 成片，按店铺产品检索、在线审片打分（过审/返工）与一键下载'],
  hub: ['7. 爆点库与导出', '爆款选题收集库（可分类筛选与删除）+ 执行单与总包导出中心'],
  products: ['产品 Brief', '可选：沉淀产品卖点、痛点与违禁词红线'],
  api: ['API 配置', '一次保存永久沿用，全局通用（支持 Codex /responses 与标准 OpenAI 协议）'],
  settings: ['引擎设置', '配置本地 8766 rea-video 引擎地址与产物目录'],
};

const state = {
  health: null,
  jobs: [],
  topics: [],
  topicCategories: [],
  topicFilter: '全部',
  creatives: [],
  products: [],
  generations: [],
  batches: [],
  cloudAssets: [],
  cloudAccounts: [],
  cloudAccountId: '1870961139812364',
  cloudVault: 'qianchuan',
  cloudPage: 1,
  remixClips: [],
  remixBatches: [],
  canvasProjects: [],
  postEdits: [],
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

async function api(path, opts = {}) {
  const r = await fetch(path, opts);
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.error || `HTTP ${r.status}`);
  return data;
}

function switchView(name) {
  document.querySelectorAll('.nav-item').forEach((b) => b.classList.toggle('active', b.dataset.view === name));
  document.querySelectorAll('.view').forEach((v) => v.classList.toggle('active', v.id === `view-${name}`));
  const [title, sub] = VIEW_META[name] || ['编导工作台', ''];
  $('pageTitle').textContent = title;
  $('pageSub').textContent = sub;
}

function switchBdTab(tabName) {
  state.currentBdTab = tabName;
  document.querySelectorAll('#bdSubTabs .tab').forEach((t) => t.classList.toggle('active', t.dataset.bdtab === tabName));
  document.querySelectorAll('.bd-subview').forEach((v) => v.classList.toggle('active', v.id === `bdsub-${tabName}`));
}

function switchCrTab(name) {
  state.currentCrTab = name;
  document.querySelectorAll('#crSubTabs .tab').forEach((t) => t.classList.toggle('active', t.dataset.crtab === name));
  document.querySelectorAll('.cr-subview').forEach((v) => v.classList.toggle('active', v.id === `crsub-${name}`));
}

// ---------------- Boot & Refresh ----------------
async function refreshAll() {
  try {
    const [health, jobsRes, topicsRes, crRes, prodRes, setRes, genRes, batchRes, cloudRes, remixRes, remixBatchRes, canvasListRes] = await Promise.all([
      api('/api/health'),
      api('/api/rea/jobs'),
      api('/api/topics'),
      api('/api/creatives'),
      api('/api/products'),
      api('/api/settings'),
      api('/api/studio/generations'),
      api('/api/workflow/batches'),
      api('/api/cloud/assets'),
      api('/api/remix/clips'),
      api('/api/remix/batches'),
      api('/api/canvases'),
    ]);
    state.health = health;
    state.jobs = jobsRes.jobs || [];
    state.topics = topicsRes.items || [];
    state.topicCategories = topicsRes.categories || [];
    state.creatives = crRes.items || [];
    state.products = prodRes.items || [];
    state.generations = genRes.items || [];
    state.batches = batchRes.items || [];
    state.cloudAssets = cloudRes.items || [];
    state.cloudAccounts = cloudRes.accounts || [];
    state.remixClips = remixRes.items || [];
    state.remixBatches = remixBatchRes.items || [];
    if (!state.cloudAccountId && cloudRes.defaultAccountId) state.cloudAccountId = cloudRes.defaultAccountId;
    state.canvasProjects = canvasListRes.items || [];
    if (!state.canvasLoaded) {
      const chosen = state.canvasProjects.find(x => x.id === state.canvas?.id) || state.canvasProjects[0];
      if (chosen) { const full = await api(`/api/canvases/${encodeURIComponent(chosen.id)}`); state.canvas = full.canvas; state.canvasLoaded = true; }
    }

    renderHealth(health);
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
    toast('刷新失败：' + err.message);
  }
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
  $('cntTopics').textContent = String(state.topics.length);
  $('cntCreatives').textContent = String(state.creatives.length);
  if ($('cntGens')) $('cntGens').textContent = String(state.generations.length);
  if ($('cntBatches')) $('cntBatches').textContent = String(state.batches.length);
  if ($('cntCloud')) $('cntCloud').textContent = String(state.cloudAssets.length);
  $('cntProducts').textContent = String(state.products.length);
}

// ---------------- 1. 拆片任务池 ----------------
function renderJobs() {
  $('jobListMeta').textContent = `${state.jobs.length} 条`;
  const wrap = $('jobList');
  if (!state.jobs.length) {
    wrap.innerHTML = '<div class="empty-box">暂无拆片记录，请在左侧上传视频。</div>';
    return;
  }
  wrap.innerHTML = state.jobs.map((j) => {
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
          ${j.hasBreakdown ? `<button class="btn small primary" data-open-rev="${esc(j.id)}">拆解与反推</button>` : ''}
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
    toast(files.length === 1 ? '拆片完成！' : `批量拆片结束：成功 ${okCount} / ${files.length} 条`);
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

  $('bdShots').innerHTML = bd.shots.map((sh) => {
    const [modeLabel, modeCls] = shortShotTag(sh);
    return `
      <article class="shot-card">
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
}

function renderReversePack() {
  const pack = state.currentReversePack;
  if (!pack) return;
  const gs = pack.globalSpec || {};
  const np = pack.negativePrompts || {};
  const sd = pack.scriptDetail || {};
  const va = pack.viralAnalysis || {};
  const rb = pack.replicationBlueprint || {};
  if (gs.targetEngine) $('bdEngineSelect').value = gs.targetEngine;

  // 1) 爆点分析
  const cats = pack.topicCategories || state.topicCategories || [];
  $('rpViralBox').innerHTML = `
    <div class="card">
      <div class="card-head">
        <h2>🔥 爆点分析与选题归类</h2>
        <button class="btn primary small" id="btnArchiveTopic">💾 收入爆点收集库</button>
      </div>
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
  };
  ['vaCategory', 'vaGrade', 'vaTags', 'vaTrack', 'vaWhy', 'vaHook', 'vaEmotions', 'vaFormula'].forEach((id) => {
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
    toast(`已收入「4. 爆点库与导出」→ ${v.topicCategory}`);
  });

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
      ${(c.refFrames || []).length ? `<div class="ref-strip">${c.refFrames.map((u) => `<img src="${esc(u)}" alt="">`).join('')}</div>` : ''}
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
      ${(sc.refFrames || []).length ? `<div class="ref-strip">${sc.refFrames.map((u) => `<img src="${esc(u)}" alt="">`).join('')}</div>` : ''}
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
}

// ---------------- 3. AI 爆款升级 ----------------
function renderCreativesList() {
  const wrap = $('creativeList');
  if (!state.creatives.length) {
    wrap.innerHTML = '<div class="empty-box">暂无方案，在上方输入爆款选题生成。</div>';
    return;
  }
  const activeId = state.currentCreative?.id || '';
  wrap.innerHTML = state.creatives.map((c) => `
    <div class="list-row ${c.id === activeId ? 'active' : ''}" data-cr-id="${esc(c.id)}">
      <div class="t">${esc(c.title)}</div>
      <div class="s">${(c.shots || []).length}镜 · ${c.totalDuration || 0}s</div>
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

// ---------------- 4. 爆点库与导出 ----------------
function renderTopicArchive() {
  const cats = ['全部', ...(state.topicCategories || [])];
  $('topicFilterBar').innerHTML = cats.map((c) => `
    <button type="button" class="preset-chip ${state.topicFilter === c ? 'active' : ''}" data-tcat="${esc(c)}">${esc(c)}</button>
  `).join('');
  $('topicFilterBar').querySelectorAll('[data-tcat]').forEach((b) => b.addEventListener('click', () => {
    state.topicFilter = b.dataset.tcat; renderTopicArchive();
  }));

  const rows = state.topicFilter === '全部' ? state.topics : state.topics.filter((t) => t.topicCategory === state.topicFilter);
  const wrap = $('topicArchiveGrid');
  if (!rows.length) {
    wrap.innerHTML = '<div class="empty-box">暂无收集爆点。在「2. 拆解与反推 → 🔥 爆点分析」点击「收入爆点收集库」即可沉淀。</div>';
    return;
  }
  wrap.innerHTML = rows.map((t) => `
    <div class="tpl-card">
      <div class="row-gap">
        <span class="badge blue">${esc(t.topicCategory)}</span>
        <span class="badge ok">${esc(t.grade || '—')}</span>
        <button class="btn small danger ghost" data-del-topic="${esc(t.jobId)}" style="margin-left:auto">删除</button>
      </div>
      <strong>${esc(t.displayName)}</strong>
      ${t.reusableFormula ? `<div class="muted"><b>公式：</b>${esc(t.reusableFormula)}</div>` : ''}
      <div class="row-gap" style="margin-top:auto">
        <button class="btn small" data-open-topic="${esc(t.jobId)}">查看</button>
        <button class="btn small" data-exp-topic="${esc(t.jobId)}">导出 .md</button>
        <button class="btn small primary" data-cr-topic="${esc(t.jobId)}">爆款升级 →</button>
      </div>
    </div>
  `).join('');

  wrap.querySelectorAll('[data-open-topic]').forEach((b) => b.addEventListener('click', () => openUnifiedStudio(b.dataset.openTopic)));
  wrap.querySelectorAll('[data-cr-topic]').forEach((b) => b.addEventListener('click', () => {
    $('crSourceJob').value = b.dataset.crTopic; switchView('creative');
  }));
  wrap.querySelectorAll('[data-exp-topic]').forEach((b) => b.addEventListener('click', async () => {
    const res = await api(`/api/rea/reverse-prompt/${encodeURIComponent(b.dataset.expTopic)}/export`);
    downloadMd(res.markdown || '', `爆款反推手册_${b.dataset.expTopic}.md`);
  }));
  wrap.querySelectorAll('[data-del-topic]').forEach((b) => b.addEventListener('click', async () => {
    if (!confirm('从爆点收集库移除这条记录吗？（不会删除原拆片视频）')) return;
    await api(`/api/topics/${encodeURIComponent(b.dataset.delTopic)}`, { method: 'DELETE' });
    await refreshAll();
    toast('已从爆点库移除');
  }));
}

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
  if (!creativeId) {
    state.currentSheets = null;
    state.currentFullMd = '';
    $('sheetTabooAlert').hidden = true;
    $('sheetPreview').textContent = '请先在「3. AI 爆款升级」生成一条方案，再在此选择导出。';
    return;
  }
  try {
    const [shRes, expRes] = await Promise.all([
      api(`/api/creatives/${encodeURIComponent(creativeId)}/sheets`),
      api(`/api/creatives/${encodeURIComponent(creativeId)}/export`),
    ]);
    state.currentSheets = shRes.sheets;
    state.currentFullMd = expRes.markdown || '';
    const hits = shRes.sheets.tabooHits || [];
    $('sheetTabooAlert').hidden = !hits.length;
    if (hits.length) $('sheetTabooAlert').textContent = `⚠️ 违禁词命中：` + hits.map((h) => `#${h.shot}「${h.word}」`).join('、');
    renderSheetPreview();
  } catch (err) {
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
  const allOpts = ['<option value="">— 不绑定产品 —</option>']
    .concat(state.products.map((p) => `<option value="${esc(p.id)}">${esc(p.name)}</option>`)).join('');
  const revEl = $('revProductSelect');
  if (revEl) {
    const prev = revEl.value;
    revEl.innerHTML = allOpts;
    if (prev) revEl.value = prev;
  }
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
}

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
      <div class="s">${esc([p.category, p.price].filter(Boolean).join(' · '))}</div>
    </div>
  `).join('');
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
  $('pPains').value = (p?.painPoints || []).join('\n');
  $('pSelling').value = (p?.sellingPoints || []).join('\n');
  $('pTaboos').value = (p?.taboos || []).join('\n');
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
  $('apiSyncVlm').checked = s.syncToReaVlm !== false;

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
state.postSegments = state.postSegments || POST_SLOTS.map(([slot]) => ({slot,clipId:'',inSec:0,outSec:0,duration:3,motion:'快切卡点',voiceover:'',soundEffect:'',subtitle:''}));
state.postDiagnosis = null;
function activeRemixOrder() {
  const key = $('remixFormula')?.value || 'standard';
  if (key.startsWith('creative:')) {
    const c = state.creatives.find(x => x.id === key.slice(9));
    const order = [...new Set((c?.shots || []).map(s => s.remixSlot || s.slot).filter(s => REMIX_SLOTS.some(x => x[0] === s)))];
    return (order.length ? order : REMIX_FORMULAS.standard).filter(slot=>!state.remixDisabledSlots.includes(slot));
  }
  if (key.startsWith('topic:')) {
    const t = state.topics.find(x => x.id === key.slice(6));
    const words = (t?.title || '') + ' ' + (t?.topic || '') + ' ' + (t?.category || '');
    return (/测评|实验|认证|对比/.test(words) ? REMIX_FORMULAS.proof : /剧情|反转|快/.test(words) ? REMIX_FORMULAS.fast : REMIX_FORMULAS.standard).filter(slot=>!state.remixDisabledSlots.includes(slot));
  }
  return (REMIX_FORMULAS[key] || REMIX_FORMULAS.standard).filter(slot=>!state.remixDisabledSlots.includes(slot));
}
function renderRemix() {
  if (!$('remixSlots')) return;
  const formula = $('remixFormula');
  if (formula) {
    const prev = formula.value || 'standard';
    formula.innerHTML = '<optgroup label="标准拼剪结构"><option value="standard">标准转化：钩子 → 痛点 → 卖点 → 场景 → 背书 → 结尾</option><option value="fast">强钩子快转化：钩子 → 卖点 → 场景 → 结尾</option><option value="proof">实测背书：钩子 → 痛点 → 卖点 → 对比背书 → 结尾</option></optgroup>' +
      (state.creatives.length ? '<optgroup label="爆款升级方案">' + state.creatives.map(x=>'<option value="creative:'+esc(x.id)+'">🚀 '+esc(x.title || x.id)+'</option>').join('') + '</optgroup>' : '') +
      (state.topics.length ? '<optgroup label="爆点库思路">' + state.topics.map(x=>'<option value="topic:'+esc(x.id)+'">🔥 '+esc(x.title || x.topic || x.id)+'</option>').join('') + '</optgroup>' : '');
    if ([...formula.options].some(o=>o.value===prev)) formula.value=prev;
  }
  $('remixJob').innerHTML = (state.jobs || []).map(j => '<option value="'+esc(j.id)+'">'+esc(j.displayName || j.filename || j.id)+'</option>').join('');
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
  $('remixBatches').innerHTML = state.remixBatches.map(b => '<div class="card remix-batch-card"><div class="card-head"><b>'+esc(b.name)+'</b><span>'+esc(b.status)+' · 已完成 '+b.done+'/'+b.total+'</span></div><progress value="'+(b.done||0)+'" max="'+(b.total||1)+'" style="width:100%"></progress><div class="tpl-grid remix-output-grid">'+(b.items||[]).map(it=>'<article class="card remix-output"><div class="media-frame"><video controls preload="metadata" src="/api/remix/file/'+encodeURIComponent(b.id)+'/'+encodeURIComponent(it.mp4)+'"></video></div><div class="card-head"><b>成片 '+String(it.index).padStart(3,'0')+'</b><span>'+Number(it.duration||0).toFixed(1)+'s</span></div><div class="row-gap" style="flex-wrap:wrap"><a class="btn small" download href="/api/remix/file/'+encodeURIComponent(b.id)+'/'+encodeURIComponent(it.mp4)+'">下载 MP4</a><a class="btn small" href="/api/remix/file/'+encodeURIComponent(b.id)+'/'+encodeURIComponent(it.srt)+'">SRT 字幕</a><a class="btn small" href="/api/remix/file/'+encodeURIComponent(b.id)+'/'+encodeURIComponent(it.draft)+'">剪映草稿</a><button class="btn small" data-remix-publish="'+encodeURIComponent(b.id)+'|'+encodeURIComponent(it.mp4)+'">推送云端审片</button><button class="btn small" data-remix-to-post="'+encodeURIComponent(b.id)+'|'+encodeURIComponent(it.mp4)+'">送入精剪</button></div></article>').join('')+'</div></div>').join('') || '<div class="empty-box">导入视频镜头并启动混剪后，批次和成品会显示在这里。</div>';
}

function postAssetRows() {
  const rows = [...(state.remixClips||[]).map(x=>({id:x.id,title:x.title,kind:x.mediaKind||'video',duration:x.duration||0,slot:x.slot,source:'片段池'})),
    ...(state.generations||[]).filter(x=>['video','image'].includes(x.kind)).map(x=>({id:x.id,title:x.tag||x.kind,kind:x.kind,duration:x.duration||0,source:'创作画布'})),
    ...(state.cloudAssets||[]).filter(x=>['video','image'].includes(x.mediaKind||x.kind)).map(x=>({id:x.id,title:x.title||x.id,kind:x.mediaKind||x.kind,duration:x.duration||0,source:x.vault==='local_uploads'?'本地上传库':'千川素材库'}))];
  return [...new Map(rows.map(x=>[x.id,x])).values()];
}

function renderPostTimeline() {
  const wrap=$('postTimeline'); if(!wrap)return;
  const assets=postAssetRows();
  const audioAssets=[...(state.cloudAssets||[]),...(state.generations||[])].filter(x=>(x.mediaKind||x.kind)==='audio');
  wrap.innerHTML=state.postSegments.map((seg,i)=>{
    const meta=POST_SLOTS.find(x=>x[0]===seg.slot)||[seg.slot,seg.slot];
    const opts='<option value="">选择镜头素材</option>'+assets.map(a=>'<option value="'+esc(a.id)+'" '+(a.id===seg.clipId?'selected':'')+'>'+esc(a.source+' · '+a.title+' · '+a.kind)+'</option>').join('');
    return '<article class="card post-segment-card" draggable="true" data-post-index="'+i+'"><div class="card-head"><div><b>'+esc(meta[1])+'</b><span class="muted post-drag-hint"> · 拖动排序</span></div><button class="btn small ghost danger" data-post-remove="'+i+'">删除</button></div><div class="post-segment-grid"><label class="full"><span>画面镜头</span><select class="select" data-post-index="'+i+'" data-post-field="clipId">'+opts+'</select></label><label><span>入点（秒）</span><input class="input" type="number" min="0" step="0.1" value="'+Number(seg.inSec||0)+'" data-post-index="'+i+'" data-post-field="inSec"></label><label><span>出点（秒；0=自动）</span><input class="input" type="number" min="0" step="0.1" value="'+Number(seg.outSec||0)+'" data-post-index="'+i+'" data-post-field="outSec"></label><label><span>成片时长（秒）</span><input class="input" type="number" min="0.5" max="30" step="0.1" value="'+Number(seg.duration||3)+'" data-post-index="'+i+'" data-post-field="duration"></label><label><span>节奏 / 运镜</span><select class="select" data-post-index="'+i+'" data-post-field="motion">'+['急推强调','快切卡点','慢动作特写','平稳推拉','静音停顿'].map(m=>'<option '+(seg.motion===m?'selected':'')+'>'+m+'</option>').join('')+'</select></label><label class="full"><span>本段口播</span><textarea class="textarea" rows="2" data-post-index="'+i+'" data-post-field="voiceover" placeholder="本段配音文案">'+esc(seg.voiceover||'')+'</textarea></label><label><span>转场 / 强调音效素材</span><select class="select" data-post-index="'+i+'" data-post-field="soundEffect"><option value="">无</option>'+audioAssets.map(a=>'<option value="'+esc(a.id)+'" '+(seg.soundEffect===a.id?'selected':'')+'>'+esc(a.title||a.tag||a.id)+'</option>').join('')+'</select></label><label><span>字幕 / 花字文案</span><input class="input" value="'+esc(seg.subtitle||'')+'" data-post-index="'+i+'" data-post-field="subtitle"></label></div></article>';
  }).join('');
  wrap.querySelectorAll('[data-post-remove]').forEach(b=>b.addEventListener('click',()=>{state.postSegments.splice(Number(b.dataset.postRemove),1);renderPostTimeline();}));
  wrap.querySelectorAll('.post-segment-card').forEach(card=>{
    card.addEventListener('dragstart',e=>{e.dataTransfer.setData('text/plain',card.dataset.postIndex);e.dataTransfer.effectAllowed='move';});
    card.addEventListener('dragover',e=>{e.preventDefault();card.classList.add('drag-over');});
    card.addEventListener('dragleave',()=>card.classList.remove('drag-over'));
    card.addEventListener('drop',e=>{e.preventDefault();card.classList.remove('drag-over');const from=Number(e.dataTransfer.getData('text/plain')),to=Number(card.dataset.postIndex);if(from===to||!Number.isInteger(from))return;const [item]=state.postSegments.splice(from,1);state.postSegments.splice(to,0,item);renderPostTimeline();});
  });
}

function renderPostStudio() {
  renderPostTimeline();
  const bgm=$('postBgm');
  if(bgm){const prev=bgm.value;const audio=[...(state.cloudAssets||[]),...(state.generations||[])].filter(x=>(x.mediaKind||x.kind)==='audio');bgm.innerHTML='<option value="">不使用背景音乐</option>'+audio.map(x=>'<option value="'+esc(x.id)+'">'+esc(x.title||x.tag||x.id)+'</option>').join('');if([...bgm.options].some(o=>o.value===prev))bgm.value=prev;}
  const edits = state.generations.filter(x => String(x.url || '').includes('/api/auto-edit/') || String(x.url||'').includes('/api/remix/file/') || String(x.url||'').includes('/api/post/file/'));
  const cards = edits.map(x => '<article class="card"><div class="media-frame"><video controls preload="metadata" src="'+esc(x.url)+'"></video></div><b>'+esc(x.tag || '后期成片')+'</b><div class="row-gap" style="flex-wrap:wrap;margin-top:8px"><a class="btn small" download href="'+esc(x.url)+'">下载成片</a>'+(x.draftUrl?'<a class="btn small" download href="'+esc(x.draftUrl)+'">剪映分轨草稿</a>':'')+(x.srtUrl?'<a class="btn small" href="'+esc(x.srtUrl)+'">SRT</a>':'')+'</div></article>');
  $('postGallery').innerHTML = cards.join('') || '<div class="empty-box">配置五段剪辑轨后，渲染成片、SRT 与分轨剪映草稿会显示在这里。</div>';
  if(state.postDiagnosis){$('postDiagnosis').innerHTML=(state.postDiagnosis.aiSummary?'<div class="truth-banner blue"><b>AI 剪辑诊断</b><div>'+esc(state.postDiagnosis.aiSummary)+'</div></div>':'')+state.postDiagnosis.checks.map(c=>'<div class="truth-banner '+(c.pass?'ok':'warn')+'"><b>'+esc(c.title)+'</b> · '+esc(c.detail)+(c.suggestion?'<div>'+esc(c.suggestion)+'</div>':'')+(c.field?'<button class="btn small" data-post-adopt="'+esc(c.slot)+'|'+esc(c.field)+'|'+esc(c.value||'')+'">采纳建议</button>':'')+'</div>').join('')+(state.postDiagnosis.aiSuggestions||[]).map(a=>'<div class="truth-banner blue"><b>AI 建议 · '+esc(a.slot)+'</b><div>'+esc(a.suggestion||'')+'</div>'+(a.field?'<button class="btn small" data-post-adopt="'+esc(a.slot)+'|'+esc(a.field)+'|'+esc(a.value||'')+'">采纳建议</button>':'')+'</div>').join('');}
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
$('btnRemixGenerate')?.addEventListener('click',async()=>{try{const slotClipIds={};REMIX_SLOTS.forEach(([slot])=>slotClipIds[slot]=[...document.querySelectorAll('[data-remix-slot="'+slot+'"]:checked')].map(x=>x.value));const slotsOrder=activeRemixOrder().filter(slot=>slotClipIds[slot]?.length);if(!slotsOrder.length)throw new Error('所选公式没有启用镜头槽位');const count=Number($('remixCount').value),cap=slotsOrder.reduce((n,slot)=>n*slotClipIds[slot].length,1);if(count>cap)throw new Error('当前可组合上限为 '+cap+' 条');const r=await api('/api/remix/generate',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({name:'筷子混剪',slotsOrder,slotClipIds,count,aspect:'9:16',dedupLevel:$('remixDedup').value,useTts:$('remixTts').checked,voiceoverPool:$('remixVoice').value.split(/\n/).map(x=>x.trim()).filter(Boolean)})});toast('混剪批次已启动：'+r.batchId);await refreshAll();}catch(e){toast(e.message,5000);}});
$('btnRemixRefresh')?.addEventListener('click',refreshAll);
document.addEventListener('click',async e=>{
 const publish=e.target.closest('[data-remix-publish]');if(publish){const [batch,file]=publish.dataset.remixPublish.split('|');try{await api('/api/remix/publish/'+batch+'/'+file,{method:'POST'});toast('成片已推送云端审片');await refreshAll();}catch(err){toast(err.message,5000);}return;}
 const toPost=e.target.closest('[data-remix-to-post]');if(toPost){const [batch,file]=toPost.dataset.remixToPost.split('|');try{const r=await api('/api/remix/to-post',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({batchId:decodeURIComponent(batch),filename:decodeURIComponent(file)})});const item=r.item;state.remixClips.push(item);state.postSegments[0].clipId=item.id;renderPostStudio();switchView('post');toast('混剪成片已加入精剪片段池');}catch(err){toast(err.message,5000);}return;}
 const adopt=e.target.closest('[data-post-adopt]');if(adopt){const [slot,field,value]=adopt.dataset.postAdopt.split('|');const i=state.postSegments.findIndex(x=>x.slot===slot);if(i>=0){state.postSegments[i][field]=field==='duration'?Number(value):value;renderPostTimeline();toast('已采纳剪辑建议');}}
});
$('btnPostAddSegment')?.addEventListener('click',()=>{state.postSegments.push({slot:'demo',clipId:'',inSec:0,outSec:0,duration:3,motion:'快切卡点',voiceover:'',soundEffect:'',subtitle:''});renderPostTimeline();});
$('btnPostDiagnose')?.addEventListener('click',async()=>{const b=$('btnPostDiagnose');b.disabled=true;b.textContent='诊断中…';try{state.postDiagnosis=await api('/api/studio/post/diagnose',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({segments:state.postSegments,instruction:$('postInstruction').value})});renderPostStudio();}catch(err){toast(err.message,6000);}finally{b.disabled=false;b.textContent='🧠 AI 剪辑思维诊断';}});
$('btnPostEdit')?.addEventListener('click',async()=>{const b=$('btnPostEdit');b.disabled=true;b.textContent='精剪渲染中…';try{const r=await api('/api/studio/post/render',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({segments:state.postSegments,aspect:$('postAspect').value,instruction:$('postInstruction').value,useTts:$('postTts').checked,useBgm:$('postUseBgm').checked,bgmId:$('postBgm').value})});await refreshAll();toast('精剪成片及分轨草稿已生成：'+r.item.id);}catch(err){toast(err.message,7000);}finally{b.disabled=false;b.textContent='✂️ 渲染精剪成片 + 剪映分轨草稿';}});
$('btnPostRefresh')?.addEventListener('click',refreshAll);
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
$('bdEngineSelect').addEventListener('change', (e) => { if (state.currentReversePack) state.currentReversePack.globalSpec.targetEngine = e.target.value; });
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
      body: JSON.stringify({ targetEngine: $('bdEngineSelect').value, productId: $('revProductSelect').value }),
    });
    state.currentReversePack = res.pack;
    renderReversePack();
    switchBdTab('viral');
    toast('✨ AI 看图反推完成！');
  } catch (err) { toast(err.message, 5000); }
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

// 3. AI 爆款升级（明确区分：单视频精创 vs 多视频批量）
document.querySelectorAll('#crModeTabs .tab').forEach((t) => t.addEventListener('click', () => {
  const mode = t.dataset.crmode;
  document.querySelectorAll('#crModeTabs .tab').forEach((x) => x.classList.toggle('active', x.dataset.crmode === mode));
  if ($('crSingleForm')) $('crSingleForm').hidden = mode !== 'single';
  if ($('crMultiForm')) $('crMultiForm').hidden = mode !== 'multi';
}));
$('crMultiProdSearch')?.addEventListener('input', () => renderBatchView());
$('btnGenCreativeBatch')?.addEventListener('click', async () => {
  const sourceJobIds = Array.from($('crMultiJobs')?.selectedOptions || []).map((o) => o.value).filter(Boolean);
  const productIds = Array.from($('crMultiProducts')?.selectedOptions || []).map((o) => o.value).filter(Boolean);
  const themes = ($('crMultiThemes')?.value || '').split('\n').map((x) => x.trim()).filter(Boolean);
  if (!sourceJobIds.length) return toast('请至少多选 1 条拆片源视频');
  if (!productIds.length && !themes.length) return toast('请至少勾选 1 个产品或填写 1 行选题');
  try {
    await api('/api/workflow/batches', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        mode: 'batch_upgrade',
        sourceJobIds,
        productIds,
        themes,
        creativeDirection: $('crMultiDirection')?.value.trim() || '',
        pilotLimit: Number($('crMultiPilot')?.value || 2),
      }),
    });
    await refreshAll();
    switchView('batch');
    toast('⚡ 多视频批量升级已启动，已切到队列监控页查看实时进度');
  } catch (err) { toast(err.message, 5000); }
});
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
  } catch (err) { toast(err.message, 5000); }
  finally { btn.disabled = false; btn.textContent = orig; }
}
$('btnSyncMinggeCr')?.addEventListener('click', () => syncMinggeProducts($('btnSyncMinggeCr')));
$('btnSyncMinggeProd')?.addEventListener('click', () => syncMinggeProducts($('btnSyncMinggeProd')));
$('crProductSearch')?.addEventListener('input', () => renderProductSelects());
$('prodListSearch')?.addEventListener('input', () => renderProducts());
$('btnAiSuggestThemes').addEventListener('click', async () => {
  const sourceJobId = $('crSourceJob').value;
  if (!sourceJobId) return toast('请先选拆片源视频');
  const btn = $('btnAiSuggestThemes');
  btn.disabled = true; btn.textContent = '推荐中…';
  try {
    const dirPreset = $('crDirectionPreset').value.trim();
    const dirManual = $('crDirection').value.trim();
    const creativeDirection = [dirPreset, dirManual].filter(Boolean).join('；');
    const res = await api('/api/creatives/suggest-themes', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ sourceJobId, creativeDirection, productId: $('crProduct').value }),
    });
    const box = $('crThemeChips');
    const items = res.items || [];
    if (!items.length) { toast('未生成候选选题，请重试'); return; }
    box.hidden = false;
    box.innerHTML = items.map((it) => `
      <button type="button" class="preset-chip" data-pick-theme="${esc(it.theme)}" title="${esc(it.angle || '')}" style="text-align:left;white-space:normal;line-height:1.35">
        <b>${esc(it.theme)}</b>${it.angle ? `<span class="muted" style="display:block;font-size:11px">${esc(it.angle)}</span>` : ''}
      </button>
    `).join('');
    box.querySelectorAll('[data-pick-theme]').forEach((b) => b.addEventListener('click', () => {
      $('crTheme').value = b.dataset.pickTheme;
      box.querySelectorAll('[data-pick-theme]').forEach((x) => x.classList.remove('active'));
      b.classList.add('active');
      toast('已填入选题，可直接微调或点击生成');
    }));
  } catch (err) { toast(err.message, 5000); }
  finally { btn.disabled = false; btn.textContent = '✨ AI 推荐选题'; }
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
        targetShots: Number($('crTargetShots').value || 0), creativeDirection,
      }),
    });
    await refreshAll();
    openCreative(res.item.id);
    switchCrTab('concept');
    toast('✨ 爆款升级方案已生成！');
  } catch (err) { toast(err.message, 5000); }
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
$('btnCreativeToSheets').addEventListener('click', async () => {
  if (!state.currentCreative?.id) return;
  $('sheetScriptSelect').value = state.currentCreative.id;
  await loadSheets(state.currentCreative.id);
  switchView('hub');
});
$('btnDeleteCreative').addEventListener('click', async () => {
  if (!state.currentCreative?.id || !confirm('确定删除这条方案吗？')) return;
  await api(`/api/creatives/${encodeURIComponent(state.currentCreative.id)}`, { method: 'DELETE' });
  state.currentCreative = null;
  await refreshAll();
  renderCreativeDetail();
  toast('已删除');
});

// 4. 爆点库与导出
$('sheetScriptSelect').addEventListener('change', (e) => loadSheets(e.target.value));
document.querySelectorAll('#sheetTabs .tab').forEach((t) => t.addEventListener('click', () => {
  document.querySelectorAll('#sheetTabs .tab').forEach((x) => x.classList.remove('active'));
  t.classList.add('active');
  state.currentSheetKind = t.dataset.sheet;
  renderSheetPreview();
}));
$('btnCopySheet').addEventListener('click', () => copyText($('sheetPreview').textContent, '当前导出内容'));
$('btnDownloadSheet').addEventListener('click', () => {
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
$('btnFetchModels').addEventListener('click', async () => {
  try {
    const res = await api('/api/ai/models', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ aiBaseUrl: $('apiBaseUrl').value.trim(), aiApiKey: $('apiKey').value.trim() }) });
    $('remoteModelsList').innerHTML = (res.models || []).map((m) => `<option value="${esc(m)}"></option>`).join('');
    toast(`已拉取 ${(res.models || []).length} 个模型`);
  } catch (err) { toast(err.message, 4500); }
});
$('btnTestApi').addEventListener('click', async () => {
  const box = $('apiTestResult');
  box.hidden = false; box.textContent = '测试中…';
  try {
    const res = await api('/api/ai/test', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ aiWireApi: $('apiWireApi').value, aiBaseUrl: $('apiBaseUrl').value.trim(), aiApiKey: $('apiKey').value.trim(), aiModel: $('apiModel').value.trim(), testVision: true }),
    });
    const t = res.text || {}; const v = res.vision || {};
    box.innerHTML = `<div><b>文本：</b>${t.ok ? `✅ ${t.latencyMs}ms (${esc(t.reply)})` : `❌ ${esc(t.reply)}`}</div><div><b>看图：</b>${v.ok ? `✅ ${v.latencyMs}ms (${esc(v.reply)})` : `⚠️ ${esc(v.reply || '不支持')}`}</div>`;
  } catch (err) { box.textContent = '❌ ' + err.message; }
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
                ? `<video src="${esc(n.outputUrl)}" controls preload="metadata"></video>`
                : `<img src="${esc(n.outputUrl)}" alt="" loading="lazy">`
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
    const done = state.jobs.filter((j) => j.hasBreakdown);
    jSel.innerHTML = done.map((j, i) => `<option value="${esc(j.id)}" ${i === 0 ? 'selected' : ''}>${esc(j.displayName || j.ocrTitle || j.filename)}（${j.shots || 0}镜）</option>`).join('');
  }
  const pSel = $('bwProducts');
  if (pSel) {
    const kw = $('bwProdSearch')?.value || '';
    const filtered = state.products.filter((p) => matchProductKeyword(p, kw));
    pSel.innerHTML = filtered.map((p) => `<option value="${esc(p.id)}">${esc(p.name)}${p.price ? ` (${esc(p.price)})` : ''}</option>`).join('');
  }
  const cmJobs = $('crMultiJobs');
  if (cmJobs) {
    const done = state.jobs.filter((j) => j.hasBreakdown);
    cmJobs.innerHTML = done.map((j, i) => `<option value="${esc(j.id)}" ${i === 0 ? 'selected' : ''}>${esc(j.displayName || j.ocrTitle || j.filename)}（${j.shots || 0}镜）</option>`).join('');
  }
  const cmProds = $('crMultiProducts');
  if (cmProds) {
    const kw2 = $('crMultiProdSearch')?.value || '';
    const f2 = state.products.filter((p) => matchProductKeyword(p, kw2));
    cmProds.innerHTML = f2.map((p) => `<option value="${esc(p.id)}">${esc(p.name)}${p.price ? ` (${esc(p.price)})` : ''}</option>`).join('');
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
$('btnRefreshBatch')?.addEventListener('click', () => refreshAll());
$('btnStartBatch')?.addEventListener('click', async () => {
  const sourceJobIds = Array.from($('bwJobs')?.selectedOptions || []).map((o) => o.value).filter(Boolean);
  const productIds = Array.from($('bwProducts')?.selectedOptions || []).map((o) => o.value).filter(Boolean);
  const themes = ($('bwThemes')?.value || '').split('\n').map((x) => x.trim()).filter(Boolean);
  if (!sourceJobIds.length) return toast('请至少选择 1 条拆片源视频');
  try {
    await api('/api/workflow/batches', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        mode: $('bwMode').value,
        sourceJobIds,
        productIds,
        themes,
        creativeDirection: $('bwDirection')?.value.trim() || '',
        pilotLimit: Number($('bwPilot')?.value || 0),
        autoEdit: Boolean($('bwAutoEdit')?.checked),
      }),
    });
    await refreshAll();
    toast('🚀 批量工作流已启动，点「刷新进度」可随时查看');
  } catch (err) { toast(err.message, 5000); }
});

// ---------------- 6. 云端视频管理平台（双库分离 + 千川多账户隔离 + 主题类型框架 + 是否AI + 周期同步） ----------------
function renderCloudAccounts() {
  const sel = $('cloudAccountSelect');
  if (!sel) return;
  const opts = ['<option value="all">全部账户（汇总视图）</option>'].concat(
    (state.cloudAccounts || []).map((a) => `<option value="${esc(a.id)}">${esc(a.name)}（${esc(a.id.slice(-6))}）</option>`)
  );
  sel.innerHTML = opts.join('');
  sel.value = state.cloudAccountId || '1870961139812364';
}

function renderCloudVault() {
  const grid = $('cloudAssetGrid');
  if (!grid) return;
  renderCloudAccounts();
  const vault = state.cloudVault || 'qianchuan';
  document.querySelectorAll('#cloudVaultTabs .tab').forEach((t) => t.classList.toggle('active', t.dataset.vault === vault));
  if ($('cloudPeriodBar')) $('cloudPeriodBar').hidden = vault !== 'qianchuan';
  if ($('cloudAccountSelect')) $('cloudAccountSelect').hidden = vault !== 'qianchuan';
  if ($('btnCloudPrimaryAction')) {
    $('btnCloudPrimaryAction').textContent = vault === 'local_uploads' ? '⬆️ 上传自拍/成片到本地库' : '🔄 同步千川';
  }

  const activeAid = state.cloudAccountId || '1870961139812364';
  const kw = ($('cloudSearch')?.value || '').trim().toLowerCase();
  const themeFilter = $('cloudThemeFilter')?.value || '全部';
  const aiFilter = $('cloudAiFilter')?.value || '全部';
  const rFilter = $('cloudReviewFilter')?.value || '全部';
  const minCost = Number($('cloudMinCost')?.value || 0);
  const minRoi = Number($('cloudMinRoi')?.value || 0);
  const min3s = Number($('cloudMin3s')?.value || 0);
  const min5s = Number($('cloudMin5s')?.value || 0);
  const sortBy = $('cloudSortBy')?.value || 'default';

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
      [vault === 'local_uploads' ? '本地上传库总数' : '千川与工作台云库', allInVault.length],
      ['🤖 含AI元素', aiN],
      ['✅ 已过审', passN],
      ['🔁 需返工', reworkN],
    ].map(([l, v]) => `<div class="kpi"><div class="v">${v}</div><div class="l">${l}</div></div>`).join('');
  }

  const list = allInVault.filter((it) => {
    if (themeFilter !== '全部' && (it.videoCategory || '其他') !== themeFilter) return false;
    if (aiFilter !== '全部' && (it.aiTag || '待标记') !== aiFilter) return false;
    if (rFilter !== '全部' && it.reviewStatus !== rFilter) return false;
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
    grid.innerHTML = `<div class="empty-box" style="grid-column:1/-1">${vault === 'local_uploads' ? '本地上传库暂无素材。点击右上角「⬆️ 上传到本地上传库」上传你自己的视频或图片。' : '暂无匹配素材。可调整上方筛选条件或点「📥 同步千川素材」。'}</div>`;
    if ($('cloudPager')) $('cloudPager').hidden = true;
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
    return `
      <div class="tpl-card" style="display:flex;flex-direction:column;gap:8px" data-cv-card="${esc(it.id)}">
        <div class="row-gap" style="justify-content:space-between;flex-wrap:wrap">
          <div class="row-gap" style="gap:4px;flex-wrap:wrap">
            <span class="badge blue">${esc(it.videoCategory || '其他')}</span>
            <span class="badge ${aiCls}">${esc(aiTag)}</span>
          </div>
          <span class="badge ${rCls}">${esc(it.reviewStatus || '待审核')}</span>
        </div>
        <div class="media-frame">
          ${it.mediaKind === 'video' && it.previewUrl
            ? `<video src="${esc(it.previewUrl)}" ${it.posterUrl ? `poster="${esc(it.posterUrl)}"` : ''} controls preload="metadata"></video>`
            : (it.previewUrl ? `<img src="${esc(it.previewUrl)}" alt="" loading="lazy">` : '<div class="empty-box" style="border:0;height:100%;display:grid;place-items:center">无预览</div>')
          }
        </div>
        <div class="card-title-2" title="${esc(it.title || it.id)}">${esc(it.title || it.id)}</div>
        ${(it.qcCost || it.qcRoi || it.qcPlay3s != null || it.qcPlay5s != null) ? `
          <div class="row-gap" style="flex-wrap:wrap;gap:5px;font-size:11px">
            ${it.qcCost ? `<span class="badge">消耗 ¥${esc(it.qcCost)}</span>` : ''}
            ${it.qcRoi ? `<span class="badge ${Number(it.qcRoi) >= 2 ? 'ok' : 'blue'}">ROI ${esc(it.qcRoi)}</span>` : ''}
            ${it.qcPlay3s != null ? `<span class="badge">3s ${esc(it.qcPlay3s)}%</span>` : ''}
            ${it.qcPlay5s != null ? `<span class="badge">5s ${esc(it.qcPlay5s)}%</span>` : ''}
          </div>
        ` : ''}
        ${it.topicTag ? `<div class="card-tags-1" title="${esc(it.topicTag)}">${esc(it.topicTag)}</div>` : ''}
        <div class="row-gap" style="margin-top:auto;padding-top:6px;border-top:1px solid var(--line);gap:6px">
          <button class="btn small primary" data-cv-review="已过审" data-cv-id="${esc(it.id)}">过审</button>
          <button class="btn small" data-cv-review="需返工" data-cv-id="${esc(it.id)}">返工</button>
          ${it.downloadUrl ? `<a class="btn small ghost" href="${esc(it.downloadUrl)}" target="_blank" download>下载</a>` : ''}
          <details class="more-menu" style="margin-left:auto">
            <summary>⋯</summary>
            <div class="more-menu-panel" style="min-width:210px;padding:8px;gap:6px">
              <select class="select" style="width:100%;font-size:12px" data-cv-f="aiTag">
                ${['纯AI视频', '实拍+AI穿插', '纯实拍', '待标记'].map((t) => `<option value="${t}" ${aiTag === t ? 'selected' : ''}>${t}</option>`).join('')}
              </select>
              <input class="input" style="font-size:12px" data-cv-f="reviewNote" placeholder="审片备注…" value="${esc(it.reviewNote || '')}">
              <button class="btn small" data-cv-autotag="${esc(it.id)}">✨ AI 识别标题与打标</button>
              <button class="btn small danger" data-cv-del="${esc(it.id)}">删除素材</button>
            </div>
          </details>
        </div>
      </div>
    `;
  }).join('');

  grid.querySelectorAll('[data-cv-autotag]').forEach((btn) => btn.addEventListener('click', async () => {
    const orig = btn.textContent;
    btn.disabled = true; btn.textContent = '识别中…';
    try {
      await api(`/api/cloud/assets/${encodeURIComponent(btn.dataset.cvAutotag)}/auto-tag`, { method: 'POST' });
      await refreshAll();
      toast('✨ 已自动识别标题、主题类型、AI属性与标签');
    } catch (err) { toast(err.message, 5000); btn.disabled = false; btn.textContent = orig; }
  }));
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
}

async function syncQianchuanByPeriod(manualTrigger = true) {
  const accountId = state.cloudAccountId === 'all' ? '1870961139812364' : (state.cloudAccountId || '1870961139812364');
  const period = $('cloudPeriod')?.value || '7d';
  const startDate = $('cloudStartDate')?.value || '';
  const endDate = $('cloudEndDate')?.value || '';
  const maxCount = manualTrigger ? Number($('cloudSyncLimit')?.value || 100) : 100;
  if (period === 'custom' && (!startDate || !endDate)) return toast('请选择自定义起止日期');
  const notice = $('cloudPeriodNotice');
  if (notice) notice.textContent = `正在同步账户 ${accountId} · ${period}（上限 ${maxCount} 条）…`;
  try {
    const res = await api('/api/cloud/sync-qianchuan', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ accountId, period, startDate, endDate, maxCount }),
    });
    if (notice) notice.textContent = res.notice || `已同步 ${res.periodLabel}`;
    await refreshAll();
    toast(res.live ? `✅ 已实时同步 ${res.periodLabel}（共 ${res.total} 条）` : (res.notice || '已刷新'), 4500);
  } catch (err) {
    if (notice) notice.textContent = err.message;
    toast(err.message, 5000);
  }
}

document.querySelectorAll('#cloudVaultTabs .tab').forEach((t) => t.addEventListener('click', () => {
  state.cloudVault = t.dataset.vault;
  state.cloudPage = 1;
  renderCloudVault();
}));
$('cloudAccountSelect')?.addEventListener('change', (e) => {
  state.cloudAccountId = e.target.value;
  state.cloudPage = 1;
  renderCloudVault();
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
$('btnCloudPrimaryAction')?.addEventListener('click', () => {
  if (state.cloudVault === 'local_uploads') {
    $('cloudFileInput')?.click();
  } else {
    syncQianchuanByPeriod(true);
  }
});
$('btnSyncPeriod')?.addEventListener('click', () => syncQianchuanByPeriod(true));
$('cloudSearch')?.addEventListener('input', () => { state.cloudPage = 1; renderCloudVault(); });
['cloudThemeFilter', 'cloudAiFilter', 'cloudReviewFilter', 'cloudMinCost', 'cloudMinRoi', 'cloudMin3s', 'cloudMin5s', 'cloudSortBy', 'cloudPageSize'].forEach((id) => $(id)?.addEventListener('change', () => { state.cloudPage = 1; renderCloudVault(); }));
$('btnCloudPrev')?.addEventListener('click', () => { if (state.cloudPage > 1) { state.cloudPage -= 1; renderCloudVault(); window.scrollTo({ top: 0, behavior: 'smooth' }); } });
$('btnCloudNext')?.addEventListener('click', () => { state.cloudPage += 1; renderCloudVault(); window.scrollTo({ top: 0, behavior: 'smooth' }); });
$('btnGoCloudCfg')?.addEventListener('click', () => switchView('api'));
$('btnCloudSync')?.addEventListener('click', async () => {
  const res = await api('/api/cloud/sync', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' });
  await refreshAll();
  toast(`已归档 ${res.added} 条新素材`);
});
$('btnCloudSyncQc')?.addEventListener('click', () => syncQianchuanByPeriod());
$('btnCloudAutoTagAll')?.addEventListener('click', async () => {
  const btn = $('btnCloudAutoTagAll');
  btn.disabled = true; btn.textContent = 'AI 批量识别打标中…';
  try {
    const res = await api('/api/cloud/auto-tag-all', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ vault: state.cloudVault || 'qianchuan' }) });
    await refreshAll();
    toast(`✨ 已完成 ${res.tagged}/${res.total} 条素材的标题识别与自动打标`);
  } catch (err) { toast(err.message, 5000); }
  finally { btn.disabled = false; btn.textContent = '✨ AI 识别标题与打标'; }
});
$('btnCloudUpload')?.addEventListener('click', () => $('cloudFileInput')?.click());
$('cloudFileInput')?.addEventListener('change', async (e) => {
  const f = e.target.files?.[0];
  if (!f) return;
  const baseName = f.name.replace(/\.[^.]+$/, '');
  const customTitle = prompt('给这条上传素材起个一眼看懂的标题（例：太力保鲜袋-实拍痛点对比成片）：', baseName);
  if (customTitle === null) { e.target.value = ''; return; }
  try {
    const r = await fetch('/api/cloud/upload', { method: 'POST', headers: { 'Content-Type': 'application/octet-stream', 'X-Filename': encodeURIComponent(f.name) }, body: f });
    const d = await r.json();
    if (!r.ok) throw new Error(d.error || '上传失败');
    const finalTitle = (customTitle || '').trim();
    if (finalTitle && d.item?.id && finalTitle !== d.item.title) {
      await api(`/api/cloud/assets/${encodeURIComponent(d.item.id)}`, {
        method: 'PUT', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ title: finalTitle }),
      }).catch(() => {});
    }
    state.cloudVault = 'local_uploads';
    state.cloudPage = 1;
    await refreshAll();
    toast(`已上传到「📁 本地上传库」：${finalTitle || f.name}`);
  } catch (err) { toast(err.message, 5000); }
  e.target.value = '';
});
$('btnSaveCloudCfg')?.addEventListener('click', async () => {
  const payload = {
    cloudProvider: $('cloudPresetBar')?.dataset.selectedProvider || 'local_vault',
    cloudEndpoint: $('cloudEndpoint').value.trim(),
    cloudBucket: $('cloudBucket').value.trim(),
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
refreshAll();
