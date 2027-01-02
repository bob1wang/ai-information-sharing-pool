/* AI 信息共享池 · 前端（服务模式 + 静态快照模式双模） */
(() => {
'use strict';

const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => Array.from(r.querySelectorAll(s));
const S = {
  pool: null, check: null, timeline: null, todos: null, settings: null,
  static: location.protocol === 'file:', ready: false,
  route: { view: 'overview' }, picked: new Set(), lastLib: null,
  doc: null, paletteIdx: 0, paletteHits: [],
};

const PALETTE = ['#4f5bff', '#06b6d4', '#10b981', '#f59e0b', '#8b5cf6', '#ec4899', '#0ea5e9', '#84cc16', '#f97316', '#14b8a6'];

/* ---------------- 工具 ---------------- */
const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const fmtB = n => n > 1048576 ? (n / 1048576).toFixed(1) + ' MB' : n > 1024 ? (n / 1024).toFixed(0) + ' KB' : (n || 0) + ' B';
const fmtN = n => (n || 0).toLocaleString('zh-CN');
const pad = n => String(n).padStart(2, '0');
const dkey = d => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
const parseT = s => { if (!s) return null; const d = new Date(String(s).replace(' ', 'T')); return isNaN(d) ? null : d; };
function rel(s) {
  const d = s instanceof Date ? s : parseT(s); if (!d) return '';
  const diff = (Date.now() - d.getTime()) / 1000;
  if (diff < 60) return '刚刚';
  if (diff < 3600) return Math.floor(diff / 60) + ' 分钟前';
  if (diff < 86400) return Math.floor(diff / 3600) + ' 小时前';
  if (diff < 86400 * 30) return Math.floor(diff / 86400) + ' 天前';
  return `${d.getMonth() + 1}月${d.getDate()}日`;
}
const gradeKind = g => (g === '合规' ? 'ok' : g === '待整改' ? 'bad' : 'warn');
const scoreColor = s => (s >= 85 ? '#10b981' : s >= 70 ? '#4f5bff' : s >= 55 ? '#f59e0b' : '#ef4444');
const libColor = name => { const libs = (S.pool?.libraries || []).map(l => l.name); const i = Math.max(0, libs.indexOf(name)); return PALETTE[i % PALETTE.length]; };

function toast(msg, kind = '') {
  const el = document.createElement('div');
  el.className = 'toast ' + kind; el.textContent = msg;
  $('#toastRoot').appendChild(el);
  setTimeout(() => { el.style.opacity = '0'; el.style.transform = 'translateY(6px)'; el.style.transition = 'all .25s'; }, 2600);
  setTimeout(() => el.remove(), 3000);
}

async function api(path, opt) {
  if (S.static) throw new Error('static');
  const r = await fetch(path, opt);
  const ct = r.headers.get('content-type') || '';
  const data = ct.includes('json') ? await r.json() : await r.text();
  if (!r.ok) throw new Error((data && data.error) || r.status + ' ' + r.statusText);
  return data;
}
function loadScript(src) {
  return new Promise((res, rej) => {
    const s = document.createElement('script');
    s.src = src; s.onload = res; s.onerror = rej; document.head.appendChild(s);
  });
}

/* ---------------- 派生数据 ---------------- */
function analyze() {
  const pool = S.pool || { libraries: [], totals: {}, root_files: [], name: '' };
  const libs = (pool.libraries || []).map((l, i) => {
    const docs = [];
    (l.sections || []).forEach(sec => (sec.docs || []).forEach(d => {
      docs.push({ ...d, lib: l.name, secLabel: sec.label, secNo: sec.no });
    }));
    const ts = docs.map(d => parseT(d.mtime)).filter(Boolean).map(d => d.getTime());
    const chk = ((S.check && S.check.libraries) || []).find(c => c.name === l.name);
    return {
      ...l, color: PALETTE[i % PALETTE.length], docsAll: docs,
      lastTs: ts.length ? Math.max(...ts) : 0,
      lastMtime: ts.length ? new Date(Math.max(...ts)) : null,
      sxxRate: chk && chk.sxx_ratio != null ? Math.round(chk.sxx_ratio * 100) : (l.doc_count ? Math.round((l.sxx_docs || 0) / l.doc_count * 100) : 0),
      skeleton: chk ? chk.skeleton : '',
      required: chk ? chk.required : '',
      issues: chk ? chk.issues : [],
    };
  }).sort((a, b) => a.name.localeCompare(b.name, 'zh'));
  const allDocs = libs.flatMap(l => l.docsAll);
  const byDate = {};
  allDocs.forEach(d => { const t = parseT(d.mtime); if (t) { const k = dkey(t); byDate[k] = (byDate[k] || 0) + 1; } });
  const grades = {};
  libs.forEach(l => { grades[l.grade || '未评级'] = (grades[l.grade || '未评级'] || 0) + 1; });
  const avg = libs.length ? Math.round(libs.reduce((s, l) => s + (l.score || 0), 0) / libs.length) : 0;
  return { pool, libs, allDocs, byDate, grades, avg };
}

function heatmap(byDate, weeks = 17) {
  const today = new Date(); today.setHours(0, 0, 0, 0);
  const end = new Date(today);
  const start = new Date(today); start.setDate(start.getDate() - (weeks * 7 - 1));
  // 对齐到周一
  const shift = (start.getDay() + 6) % 7;
  start.setDate(start.getDate() - shift);
  const cells = [];
  const counts = [];
  for (let d = new Date(start); d <= end; d.setDate(d.getDate() + 1)) {
    const k = dkey(d); const c = byDate[k] || 0;
    counts.push(c); cells.push({ k, c, date: new Date(d) });
  }
  const max = Math.max(1, ...counts);
  const cls = c => {
    if (!c) return 'var(--bg-soft)';
    const r = c / max;
    return r > .75 ? '#4f5bff' : r > .5 ? '#7c86ff' : r > .25 ? '#a8b0ff' : '#d9ddff';
  };
  const day = ['一', '二', '三', '四', '五', '六', '日'];
  let html = '<div class="heat-wrap"><div class="heat-y">' + day.map((x, i) => `<span>${i % 2 === 0 ? x : ''}</span>`).join('') + '</div><div><div class="heat">';
  html += cells.map(c => `<i style="background:${cls(c.c)}" title="${c.k} · ${c.c} 篇改动"></i>`).join('');
  html += '</div><div class="heat-x">';
  for (let w = 0; w < weeks; w += 4) {
    const idx = Math.min(cells.length - 1, w * 7);
    html += `<span style="width:${4 * 15 - 3}px">${cells[idx].k.slice(5)}</span>`;
  }
  html += '</div></div></div>';
  html += `<div class="heat-scale">少 <i style="background:var(--bg-soft)"></i><i style="background:#d9ddff"></i><i style="background:#a8b0ff"></i><i style="background:#7c86ff"></i><i style="background:#4f5bff"></i> 多 · 近 ${weeks} 周</div>`;
  return { html, cells, max };
}

function sparkline(byDate, libName, docs, days = 16) {
  const counts = [];
  for (let i = days - 1; i >= 0; i--) {
    const d = new Date(); d.setDate(d.getDate() - i);
    const k = dkey(d);
    counts.push(docs.filter(x => x.lib === libName && (x.mtime || '').slice(0, 10) === k).length);
  }
  const max = Math.max(1, ...counts);
  const w = 96, h = 26;
  const pts = counts.map((c, i) => `${(i / (days - 1) * w).toFixed(1)},${(h - 2 - (c / max) * (h - 6)).toFixed(1)}`).join(' ');
  return `<svg class="spark-l" viewBox="0 0 ${w} ${h}" preserveAspectRatio="none"><polyline points="${pts}" fill="none" stroke="${libColor(libName)}" stroke-width="1.6" stroke-linejoin="round" stroke-linecap="round" opacity=".85"/></svg>`;
}

function ring(score, size = 74, stroke = 8) {
  const r = (size - stroke) / 2, c = 2 * Math.PI * r;
  const pct = Math.max(0, Math.min(100, score)) / 100;
  return `<svg width="${size}" height="${size}" viewBox="0 0 ${size} ${size}" class="ring">
    <circle cx="${size / 2}" cy="${size / 2}" r="${r}" fill="none" stroke="var(--bg-soft)" stroke-width="${stroke}"/>
    <circle cx="${size / 2}" cy="${size / 2}" r="${r}" fill="none" stroke="${scoreColor(score)}" stroke-width="${stroke}"
      stroke-linecap="round" stroke-dasharray="${c}" stroke-dashoffset="${c}" transform="rotate(-90 ${size / 2} ${size / 2})"
      style="animation:dash 1s var(--ease) forwards"><animate attributeName="stroke-dashoffset" from="${c}" to="${c * (1 - pct)}" dur="0.9s" fill="freeze"/></circle>
    <text x="50%" y="50%" text-anchor="middle" dominant-baseline="central" font-size="${size / 4}" font-weight="700" fill="var(--ink)">${score}</text>
  </svg>`;
}

/* ---------------- 启动 ---------------- */
const CACHE_KEY = 'pool-snapshot-v1';
function readLocal() {
  try { const o = JSON.parse(localStorage.getItem(CACHE_KEY) || 'null'); return o && o.pool && o.pool.libraries ? o : null; } catch (e) { return null; }
}
function saveLocal(pool, check) {
  try { localStorage.setItem(CACHE_KEY, JSON.stringify({ root: pool.root, pool, check, at: Date.now() })); } catch (e) {}
}
// pool 与 check 并行取，取到就回写本地快照
async function fetchPool() {
  const [p, c] = await Promise.all([api('api/pool'), api('api/check').catch(() => null)]);
  S.pool = p; S.check = c; saveLocal(p, c);
  return p;
}
function refreshView() {
  const v = $('#view'); const top = v.scrollTop;
  if (S.route.view !== 'doc') { render(); v.scrollTop = top; }
  markNav();
}

async function boot() {
  const saved = localStorage.getItem('pool-theme');
  if (saved) document.documentElement.dataset.theme = saved;
  bindChrome();
  if (S.static) {
    try {
      await loadScript('data/pool.js');
      await loadScript('data/index.js');
      S.pool = window.POOL;
      try { await loadScript('data/check.js'); S.check = window.CHECK; } catch (e0) {}
    } catch (e) {
      $('#view').innerHTML = `<div class="empty"><div class="big">读不到池数据</div><p>${esc(e.message)}</p></div>`;
      return;
    }
    S.ready = true; renderChrome();
    window.addEventListener('hashchange', route);
    route();
  } else {
    // 先用上次快照秒开，再并行拉最新数据；数据有变才重绘
    const cached = readLocal();
    if (cached) { S.pool = cached.pool; S.check = cached.check || null; S.ready = true; renderChrome(); window.addEventListener('hashchange', route); route(); }
    let fresh;
    try { fresh = await fetchPool(); }
    catch (e) {
      if (!cached) { $('#view').innerHTML = `<div class="empty"><div class="big">读不到池数据</div><p>${esc(e.message)}</p></div>`; return; }
      toast('刷新失败，当前显示的是上次快照：' + e.message, 'err'); fresh = null;
    }
    if (fresh) {
      const changed = !cached || JSON.stringify(cached.pool) !== JSON.stringify(S.pool) || JSON.stringify(cached.check || null) !== JSON.stringify(S.check);
      if (!cached) { S.ready = true; renderChrome(); window.addEventListener('hashchange', route); route(); }
      else if (changed) { renderChrome(); refreshView(); }
    }
  }
  const op = new URLSearchParams(location.search).get('open');
  if (op && !S.static) setTimeout(() => {
    if (op === 'wizard') newPoolWizard();
    else if (op === 'newlib') newLibModal();
    else if (op === 'import') importModal();
    else if (op === 'export') exportDrawer();
    else if (op === 'palette') openPalette();
    else if (op === 'ai') { const l = analyze().libs.find(x => aiEntryPath(x)); if (l) { location.hash = '#/lib/' + encodeURIComponent(l.name); setTimeout(() => openAiEntry(l), 400); } }
  }, 250);
  // 后台补导航计数
  setTimeout(async () => {
    if (S.static) {
      try { await loadScript('data/timeline.js'); S.timeline = window.TIMELINE; $('#cntTl').textContent = (S.timeline || []).length; } catch (e) {}
      try { await loadScript('data/todos.js'); S.todos = window.TODOS; $('#cntTodo').textContent = (S.todos || []).length; } catch (e) {}
    } else {
      const [tl, td] = await Promise.all([api('api/timeline').catch(() => null), api('api/todos').catch(() => null)]);
      if (tl) { S.timeline = tl; $('#cntTl').textContent = tl.length; }
      if (td) { S.todos = td; $('#cntTodo').textContent = td.length; }
    }
    if (S.check) $('#cntCheck').textContent = (S.check.libraries || []).length;
  }, 600);
}

function bindChrome() {
  $('#btnTheme').onclick = () => {
    const cur = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark';
    document.documentElement.dataset.theme = cur;
    localStorage.setItem('pool-theme', cur);
  };
  $('#btnSettings').onclick = () => { location.hash = '#/settings'; };
  $('#btnNewLib').onclick = () => S.static ? toast('静态快照只读，请启动服务后再建库') : newLibModal();
  $('#btnNewPool').onclick = () => S.static ? toast('静态快照只读') : newPoolWizard();
  $('#searchInput').addEventListener('focus', () => openPalette());
  $('#searchInput').addEventListener('input', e => { openPalette(e.target.value); });
  document.addEventListener('keydown', e => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') { e.preventDefault(); openPalette(); }
    if (e.key === 'Escape') closeModal();
  });
  window.addEventListener('scroll', updateReadbar, true);
  $('#view').addEventListener('scroll', updateReadbar);
}

function updateReadbar() {
  const v = $('#view'); if (!v) return;
  const max = v.scrollHeight - v.clientHeight;
  $('#readbar').style.width = (max > 0 ? (v.scrollTop / max) * 100 : 0) + '%';
}

function renderChrome() {
  const a = analyze();
  $('#brandName').textContent = a.pool.name || 'AI 信息共享池';
  $('#brandSub').textContent = `${a.libs.length} 个项目库 · ${fmtN(a.allDocs.length)} 篇 · ${a.pool.totals?.mb || 0} MB`;
  document.title = (a.pool.name || 'AI 信息共享池') + ' · 信息池';

  $('#libList').innerHTML = a.libs.map(l => `
    <div class="lib-row" data-lib="${esc(l.name)}">
      <i class="dot" style="background:${l.color}"></i>
      <span class="nm">${esc(l.name)}</span>
      ${l.db && l.db.fact
        ? `<span class="lib-db" title="库内可检索条目：fact ${fmtN(l.db.fact)} / metric ${fmtN(l.db.metric)}">${fmtN(l.db.fact)}</span>`
        : (l.doc_count >= 5 ? `<span class="lib-db warn" title="有文档但还没投影：提问会退到 MD 兜底">空</span>` : '')}
      <span class="n tnum">${l.doc_count}</span>
      ${S.static ? '' : `<button class="lib-arch" data-arch="${esc(l.name)}" title="归档此库（移入 _归档，可恢复）">归档</button>`}
    </div>`).join('') || '<div class="faint" style="padding:10px;font-size:12px">还没有项目库</div>';
  $$('.lib-row').forEach(r => r.onclick = () => { location.hash = '#/lib/' + encodeURIComponent(r.dataset.lib); });
  $$('.lib-arch').forEach(b => b.onclick = (e) => { e.stopPropagation(); archiveLib(b.dataset.arch); });

  const acts = S.static
    ? `<span class="badge-ro">只读快照</span>`
    : `<button class="btn" id="actScan" title="扫描池内未登记的信息库并纳入"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><circle cx="11" cy="11" r="7"/><path d="M21 21l-4-4"/></svg>扫描新库</button>
       <button class="btn" id="actImport"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M12 3v12m0 0l-4-4m4 4l4-4"/><path d="M4 17v2a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-2"/></svg>导入</button>
       <button class="btn" id="actExport"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M12 15V3m0 0L8 7m4-4l4 4"/><path d="M4 15v4a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-4"/></svg>导出</button>
       <button class="btn primary" id="actNew"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 5v14M5 12h14"/></svg>新建项目</button>`;
  $('#actions').innerHTML = acts;
  if (!S.static) {
    $('#actNew').onclick = () => newLibModal();
    $('#actExport').onclick = () => exportDrawer();
    $('#actImport').onclick = () => importModal();
    $('#actScan').onclick = () => scanLibs();
  }
}

/* ---------------- 路由 ---------------- */
function route() {
  const h = location.hash.replace(/^#/, '');
  S.picked.clear();
  removeExportBar();
  let m;
  if ((m = h.match(/^\/lib\/(.+)$/))) S.route = { view: 'lib', lib: decodeURIComponent(m[1]) };
  else if ((m = h.match(/^\/doc\/(.+)$/))) S.route = { view: 'doc', path: decodeURIComponent(m[1]) };
  else if ((m = h.match(/^doc=(.+)$/))) S.route = { view: 'doc', path: decodeURIComponent(decodeURIComponent(m[1])) };
  else if (h === '/timeline') S.route = { view: 'timeline' };
  else if (h === '/check') S.route = { view: 'check' };
  else if (h === '/todos') S.route = { view: 'todos' };
  else if (h === '/settings') S.route = { view: 'settings' };
  else S.route = { view: 'overview' };
  markNav();
  render();
  $('#view').scrollTop = 0;
}

function markNav() {
  $$('.nav-item').forEach(n => n.classList.toggle('on', n.dataset.nav === S.route.view));
  $$('.lib-row').forEach(r => r.classList.toggle('on', S.route.lib === r.dataset.lib));
}

function render() {
  if (!S.ready) return;
  const v = S.route.view;
  const crumb = $('#crumb');
  const a = analyze();
  if (v === 'overview') { crumb.innerHTML = `<b>总览</b>`; return renderOverview(a); }
  if (v === 'lib') {
    const lib = a.libs.find(l => l.name === S.route.lib);
    crumb.innerHTML = `<span class="sep">/</span> <b>${esc(S.route.lib)}</b>`;
    return renderLib(a, lib);
  }
  if (v === 'doc') {
    const p = S.route.path; const parts = p.split('/');
    crumb.innerHTML = `<a href="#/lib/${encodeURIComponent(parts[0])}">${esc(parts[0])}</a> <span class="sep">/</span> <span class="path">${esc(p)}</span>`;
    return renderDoc(p);
  }
  if (v === 'timeline') { crumb.innerHTML = `<b>时间线</b>`; return renderTimeline(); }
  if (v === 'check') { crumb.innerHTML = `<b>规范体检</b>`; return renderCheck(); }
  if (v === 'todos') { crumb.innerHTML = `<b>待补充总账</b>`; return renderTodos(); }
  if (v === 'settings') { crumb.innerHTML = `<b>设置</b>`; return renderSettings(); }
}

/* ---------------- 总览 ---------------- */
function renderOverview(a) {
  const pool = a.pool;
  if (!a.libs.length) return renderWelcome();
  const totalDocs = a.allDocs.length;
  const heat = heatmap(a.byDate, 17);
  const recent = a.allDocs.filter(d => d.mtime).sort((x, y) => (parseT(y.mtime) || 0) - (parseT(x.mtime) || 0)).slice(0, 9);
  const g = a.grades;
  const legend = [['合规', g['合规'] || 0, '#10b981'], ['声明式合规', g['声明式合规'] || 0, '#f59e0b'], ['待整改', g['待整改'] || 0, '#ef4444']];
  const scans = pool.scanned_at || '';
  const dbFact = a.libs.reduce((s, l) => s + ((l.db && l.db.fact) || 0), 0);
  const dbMetric = a.libs.reduce((s, l) => s + ((l.db && l.db.metric) || 0), 0);
  const noIdx = a.libs.filter(l => l.doc_count >= 5 && !(l.db && l.db.fact)).length;

  $('#view').innerHTML = `
  <div class="hero">
    <div class="hero-l">
      <div class="eyebrow">AI 信息共享池</div>
      <h1>${esc(pool.name)}</h1>
      <p class="sub">${a.libs.length} 个项目库 · ${fmtN(totalDocs)} 篇文档 · ${pool.totals?.mb || 0} MB　·　扫描于 ${esc((scans || '').slice(5, 16))}</p>
      <div class="hero-tags">
        ${legend.map(([k, n, c]) => `<span class="pill" style="background:color-mix(in srgb,${c} 12%,transparent);color:${c}">${k} <b>${n}</b></span>`).join('')}
        <span class="pill info">平均 ${a.avg} 分</span>
        ${noIdx ? `<span class="pill warn" title="有文档但 fact=0：ask 会退到 MD 兜底，回答质量靠原文关键词">未投影 <b>${noIdx}</b></span>` : ''}
      </div>
      <div class="hero-cta">
        <button class="btn primary" onclick="location.hash='#/timeline'">看进展时间线</button>
        <button class="btn" onclick="location.hash='#/check'">规范体检</button>
        <button class="btn" onclick="location.hash='#/todos'">待补充总账</button>
      </div>
    </div>
    <div class="hero-r">
      <div style="position:relative;display:grid;place-items:center">
        ${ring(a.avg, 132, 11)}
        <div style="position:absolute;bottom:-22px;font-size:11.5px;color:var(--faint)">全池平均分</div>
      </div>
      <div class="legend" style="margin-left:6px">
        ${legend.map(([k, n, c]) => `<div><i style="background:${c}"></i>${k} <b>${n}</b></div>`).join('')}
        <div style="margin-top:6px"><i style="background:#8b5cf6"></i>项目库 <b>${a.libs.length}</b></div>
      </div>
    </div>
  </div>

  <div class="stat-row">
    <div class="stat"><div class="k">项目库</div><div class="v tnum">${a.libs.length}<small>个</small></div><div class="faint" style="font-size:11.5px;margin-top:4px">最近更新 ${recent[0] ? rel(recent[0].mtime) : '—'}</div></div>
    <div class="stat"><div class="k">文档总数</div><div class="v tnum">${fmtN(totalDocs)}<small>篇</small></div><div class="faint" style="font-size:11.5px;margin-top:4px">${pool.totals?.mb || 0} MB 沉淀</div></div>
    <div class="stat"><div class="k">近 30 天有改动</div><div class="v tnum">${Object.keys(a.byDate).filter(k => (Date.now() - new Date(k).getTime()) < 30 * 864e5).length}<small>天</small></div><div class="faint" style="font-size:11.5px;margin-top:4px">共 ${heat.cells.slice(-30).reduce((s, c) => s + c.c, 0)} 篇次编辑</div></div>
    <div class="stat"><div class="k">溯源覆盖率</div><div class="v tnum">${Math.round(a.allDocs.filter(d => d.sxx).length / Math.max(1, totalDocs) * 100)}<small>%</small></div><div class="faint" style="font-size:11.5px;margin-top:4px">${a.allDocs.filter(d => d.sxx).length} 篇挂了 [Sxx]</div></div>
    <div class="stat"><div class="k">库内条目</div><div class="v tnum">${fmtN(dbFact)}<small>条</small></div><div class="stat-sub">${noIdx ? `${noIdx} 库无索引` : '全部已建索引'} · ${fmtN(dbMetric)} 数值</div></div>
  </div>

  <div class="card" style="margin-top:16px">
    <div class="card-h"><h3>活跃热力</h3><span class="sub">每格一天，颜色越深改动越多</span>
      <div class="right"><span class="faint" style="font-size:11.5px">峰值 ${heat.max} 篇/天</span></div></div>
    ${heat.html}
  </div>

  <div class="card">
    <div class="card-h"><h3>项目库</h3><span class="sub">点卡片进入，勾选可批量导出</span>
      <div class="right"><button class="btn sm ghost" id="pickAll">全选</button><button class="btn sm ghost" id="pickClear">清空</button></div></div>
    <div class="lib-grid">
      ${a.libs.slice().sort((x, y) => y.lastTs - x.lastTs).map((l, i) => `
        <div class="lib-card" data-lib="${esc(l.name)}" style="--i:${i}">
          <div class="pick" title="选择导出"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3"><path d="M5 12l5 5L20 6"/></svg></div>
          <div class="top-line">
            ${ring(l.score || 0, 34, 4)}
            <div style="min-width:0">
              <div class="nm">${esc(l.name)}</div>
              <div class="faint" style="font-size:11.5px">${esc((l.meta && (l.meta['版本'] || '')) || '未标版本')} · 最近 ${l.lastMtime ? rel(l.lastMtime) : '—'}</div>
            </div>
            <div style="margin-left:auto;display:flex;gap:6px;align-items:center">
              ${(l.doc_count >= 5 && !(l.db && l.db.fact)) ? '<span class="pill warn" title="有文档但 fact=0：ask 会退到 MD 兜底，回答质量靠原文关键词">未投影</span>' : ''}
              <span class="pill ${gradeKind(l.grade)}">${esc(l.grade || '未评级')}</span>
            </div>
          </div>
          <div class="desc">${esc(l.intro || '（这个库还没写一句话说明）')}</div>
          <div class="meta"><span><b>${l.doc_count}</b> 篇</span><span>条目 <b>${fmtN((l.db && l.db.fact) || 0)}</b></span><span>数值 <b>${fmtN((l.db && l.db.metric) || 0)}</b></span><span>溯源 <b>${l.sxxRate}%</b></span></div>
          ${sparkline(a.byDate, l.name, a.docs ? a.docs : a.allDocs)}
        </div>`).join('')}
    </div>
  </div>

  <div class="card">
    <div class="card-h"><h3>最近改动</h3><span class="sub">按文件修改时间排序</span></div>
    ${recent.map(d => `<div class="change-row" data-doc="${esc(d.path)}"><span class="lib">${esc(d.lib)}</span><span class="t">${esc(d.title)}</span><span class="when">${rel(d.mtime)}</span></div>`).join('') || '<div class="faint">还没有可显示的改动</div>'}
  </div>`;

  $$('.lib-card').forEach(c => {
    c.onclick = e => {
      if (e.target.closest('.pick')) { togglePick(c); return; }
      location.hash = '#/lib/' + encodeURIComponent(c.dataset.lib);
    };
  });
  $$('.change-row').forEach(r => r.onclick = () => goDoc(r.dataset.doc));
  $('#pickAll')?.addEventListener('click', () => { $$('.lib-card').forEach(c => { S.picked.add(c.dataset.lib); c.classList.add('picked'); }); showExportBar(); });
  $('#pickClear')?.addEventListener('click', () => { S.picked.clear(); $$('.lib-card').forEach(c => c.classList.remove('picked')); removeExportBar(); });
}

function renderWelcome() {
  $('#view').innerHTML = `
  <div class="hero" style="grid-template-columns:1fr">
    <div class="hero-l">
      <div class="eyebrow">空池 · 从零开始</div>
      <h1>还没有项目库</h1>
      <p class="sub">这个池子已经骨架齐全（规则、规范、留痕机制都在），只差内容。建一个项目库，或换一个有内容的池。</p>
      <div class="hero-cta">
        ${S.static ? '' : `<button class="btn primary" id="wNewLib">建第一个项目库</button><button class="btn" id="wImport">导入一个项目包</button>`}
        <button class="btn" onclick="location.hash='#/settings'">换一个池</button>
      </div>
    </div>
  </div>
  <div class="lib-grid" style="margin-top:16px;grid-template-columns:repeat(3,1fr)">
    <div class="card" style="cursor:default">
      <div class="pill info">第 1 步</div>
      <div style="font-weight:650;margin:10px 0 4px">把「开始使用」发给 AI</div>
      <div class="muted" style="font-size:12.5px">池根目录的 <code>开始使用.md</code> 写了三句话，复制给任何 AI，它就知道规矩。</div>
      <a class="btn sm" style="margin-top:12px" href="#/doc/${encodeURIComponent('开始使用.md')}">打开开始使用.md</a>
    </div>
    <div class="card" style="cursor:default">
      <div class="pill info">第 2 步</div>
      <div style="font-weight:650;margin:10px 0 4px">建第一个项目库</div>
      <div class="muted" style="font-size:12.5px">点左上角 <b>+</b> 或这里的按钮，生成 00–11 标准骨架，每节带写作提示。</div>
      <button class="btn sm" style="margin-top:12px" id="wNewLib2">新建项目库</button>
    </div>
    <div class="card" style="cursor:default">
      <div class="pill info">第 3 步</div>
      <div style="font-weight:650;margin:10px 0 4px">让 AI 按规矩沉淀</div>
      <div class="muted" style="font-size:12.5px">每次让 AI 干活后说一句「按规则沉淀到 XXX 库」，写进 03/04/05/11。</div>
      <span class="pill" style="margin-top:12px">规则在 信息共享池规则.md</span>
    </div>
  </div>
  <div class="card" style="margin-top:16px">
    <div class="card-h"><h3>这个池里有什么</h3><span class="sub">点开就能读</span></div>
    <div class="chips">
      ${(S.pool.root_files || []).map(f => `<a class="pill info" href="#/doc/${encodeURIComponent(f.path)}">${esc(f.name)}</a>`).join('')}
      <span class="pill">机制区 ${S.pool.mechanism ? S.pool.mechanism.docs.length : 0} 篇</span>
    </div>
  </div>`;
  const b = $('#wNewLib'); if (b) b.onclick = () => newLibModal();
  const b2 = $('#wNewLib2'); if (b2) b2.onclick = () => newLibModal();
  const i = $('#wImport'); if (i) i.onclick = () => importModal();
}

function togglePick(card) {
  const name = card.dataset.lib;
  if (S.picked.has(name)) { S.picked.delete(name); card.classList.remove('picked'); }
  else { S.picked.add(name); card.classList.add('picked'); }
  S.picked.size ? showExportBar() : removeExportBar();
}
function showExportBar() {
  removeExportBar();
  const bar = document.createElement('div');
  bar.className = 'exportbar'; bar.id = 'exportbar';
  bar.innerHTML = `<span class="sel">已选 <b>${S.picked.size}</b> 个项目库</span>
    <button class="btn sm" id="expBtn" style="background:#fff;color:#111">导出 .poolpkg</button>
    <button class="btn sm ghost" id="expClr" style="color:#fff">取消</button>`;
  $('#view').appendChild(bar);
  $('#expBtn').onclick = () => {
    const libs = Array.from(S.picked);
    if (!libs.length) return;
    location.href = 'api/export?libs=' + encodeURIComponent(libs.join(','));
    toast('正在生成 ' + libs.length + ' 个库的压缩包…');
  };
  $('#expClr').onclick = () => { S.picked.clear(); $$('.lib-card').forEach(c => c.classList.remove('picked')); removeExportBar(); };
}
function removeExportBar() { const b = $('#exportbar'); if (b) b.remove(); }

function exportDrawer() {
  const a = analyze();
  const body = `
    <p class="muted" style="margin:0 0 12px;font-size:12.5px">勾选要带走的库，生成 .poolpkg（自带 manifest 与逐文件校验）。不勾=整池。</p>
    <div style="display:grid;gap:6px;max-height:46vh;overflow:auto">
      ${a.libs.map(l => `<label style="display:flex;gap:10px;align-items:center;padding:9px 10px;border:1px solid var(--line);border-radius:10px;cursor:pointer">
        <input type="checkbox" class="exp-cb" value="${esc(l.name)}" checked>
        <span style="font-weight:600">${esc(l.name)}</span>
        <span class="faint" style="font-size:11.5px">${l.doc_count} 篇 · ${fmtB(l.bytes)}</span>
        <span class="pill ${gradeKind(l.grade)}" style="margin-left:auto">${esc(l.grade || '—')}</span>
      </label>`).join('')}
    </div>
    <label style="display:flex;gap:8px;align-items:center;margin-top:12px;font-size:12.5px;color:var(--muted)">
      <input type="checkbox" id="expAll"> 全选 / 取消全选（不勾=整池导出）
    </label>`;
  openModal('导出项目包', body, {
    footer: `<button class="btn" data-close>取消</button><button class="btn primary" id="doExport">生成并下载</button>`,
    after: m => {
      $('#expAll', m).onchange = e => $$('.exp-cb', m).forEach(c => c.checked = e.target.checked);
      $('#doExport', m).onclick = () => {
        const libs = $$('.exp-cb', m).filter(c => c.checked).map(c => c.value);
        location.href = 'api/export' + (libs.length ? '?libs=' + encodeURIComponent(libs.join(',')) : '');
        closeModal(); toast('开始下载' + (libs.length ? `（${libs.length} 个库）` : '（整池）'), 'ok');
      };
    }
  });
}

/* ---------------- 项目库详情 ---------------- */
function renderLib(a, lib) {
  if (!lib) { $('#view').innerHTML = '<div class="empty"><div class="big">没找到这个库</div></div>'; return; }
  S.lastLib = lib.name;
  const docs = lib.docsAll.slice().sort((x, y) => (parseT(y.mtime) || 0) - (parseT(x.mtime) || 0));
  const secs = lib.sections || [];
  const maxSec = Math.max(1, ...secs.map(s => s.docs.length));
  const recent = docs.slice(0, 6);
  const html = `
  <div class="hero" style="grid-template-columns:1fr auto">
    <div class="hero-l">
      <div class="eyebrow">项目库</div>
      <h1>${esc(lib.name)}</h1>
      <p class="sub">${esc(lib.intro || '（这个库还没写一句话说明，建议补在 README 第一节）')}</p>
      <div class="chips">
        <span class="pill ${gradeKind(lib.grade)}">${esc(lib.grade || '未评级')}</span>
        <span class="pill">${lib.doc_count} 篇文档</span>
        <span class="pill">${fmtB(lib.bytes)}</span>
        <span class="pill">溯源 ${lib.sxxRate}%</span>
        <span class="pill">${secs.length} 个目录</span>
        <span class="pill">最近 ${lib.lastMtime ? rel(lib.lastMtime) : '—'}</span>
        ${lib.db && (lib.db.fact || lib.db.metric)
          ? `<span class="pill ok" title="db ask 能直接命中的条目">已投影 ${fmtN(lib.db.fact)} 条 · ${fmtN(lib.db.metric)} 个数值</span>`
          : (lib.doc_count >= 5 ? `<span class="pill warn" title="有文档但 fact=0：提问会退到 MD 关键词兜底，先跑 db sync">未投影 · 只能 MD 兜底</span>` : '')}
        ${lib.meta && lib.meta['版本'] ? `<span class="pill info">${esc(lib.meta['版本'])}</span>` : ''}
      </div>
      <div class="hero-cta">
        ${lib.readme ? `<button class="btn primary" onclick="location.hash='#/doc/${encodeURIComponent(lib.readme)}'">读 README</button>` : ''}
        ${aiEntryPath(lib) ? `<button class="btn" id="libAI" title="把本库的 AI 接手提示词复制出来，发给任何 AI">⇪ AI 入口</button>` : ''}
        <button class="btn" id="libExport">导出这个库</button>
        <button class="btn" id="libAll">全池总览</button>
      </div>
    </div>
    <div class="hero-r">${ring(lib.score || 0, 118, 10)}</div>
  </div>

  <div class="card" style="margin-top:16px">
    <div class="card-h"><h3>目录结构与活跃度</h3><span class="sub">条越长，这一节内容越多</span></div>
    <div style="display:grid;gap:9px">
      ${secs.map(s => `
        <div style="display:grid;grid-template-columns:170px 1fr 44px;gap:12px;align-items:center">
          <div style="font-size:12.5px;color:var(--ink-2);white-space:nowrap;overflow:hidden;text-overflow:ellipsis">${esc((s.no ? s.no + ' · ' : '') + s.label)}</div>
          <div class="bar-wrap"><span style="width:${(s.docs.length / maxSec * 100).toFixed(1)}%;background:${lib.color}"></span></div>
          <div class="faint tnum" style="font-size:11.5px;text-align:right">${s.docs.length} 篇</div>
        </div>`).join('')}
    </div>
  </div>

  <div class="card" style="margin-top:16px">
    <div class="card-h"><h3>最近改动</h3><span class="sub">这个库的"过程" · 点一篇在下方预览</span></div>
    ${recent.map(d => `<div class="change-row" data-doc="${esc(d.path)}"><span class="lib" style="background:color-mix(in srgb,${lib.color} 12%,transparent);color:${lib.color}">${esc(d.secNo || '根')}</span><span class="t">${esc(d.title)}</span><span class="when">${rel(d.mtime)}</span></div>`).join('') || '<div class="faint">没有文档</div>'}
  </div>

  <div class="split">
    <div class="card tree" id="tree">${treeHtml(lib)}</div>
    <div class="card reader" id="reader">
      <div class="empty" style="padding:80px 20px"><div class="big">在左侧目录树点一篇文档</div><p>正文会在这里直接预览；需要单独打开时，点右上角「去详情页」。</p></div>
    </div>
  </div>`;
  $('#view').innerHTML = html;
  bindTree(lib);
  $$('.change-row').forEach(r => r.onclick = () => { $$('#tree .tree-doc').forEach(d => d.classList.toggle('on', d.dataset.doc === r.dataset.doc)); previewDoc(r.dataset.doc); });
  $('#libExport').onclick = () => { location.href = 'api/export?libs=' + encodeURIComponent(lib.name); toast('正在打包 ' + lib.name); };
  $('#libAll').onclick = () => { location.hash = '#/overview'; };
  const ai = $('#libAI'); if (ai) ai.onclick = () => openAiEntry(lib);
}

/* ---- AI 入口：每个库一个，只指向这个库 ---- */
function aiEntryPath(lib) {
  const d = (lib.sections || []).flatMap(s => s.docs).find(x => /00-7_AI接手提示词\.md$/.test(x.path));
  return d ? d.path : '';
}
async function loadDocAny(path) {
  if (S.static) {
    const idx = (window.INDEX || []).find(x => x.p === path);
    if (!idx) throw new Error('静态站未收录');
    await loadScript('data/doc/' + idx.id + '.js');
    return window.__DOC__;
  }
  return api('api/doc?path=' + encodeURIComponent(path));
}
async function openAiEntry(lib) {
  const path = aiEntryPath(lib);
  if (!path) { toast('这个库还没有 00-7_AI接手提示词.md', 'bad'); return; }
  let doc;
  try { doc = await loadDocAny(path); } catch (e) { toast('打不开：' + e.message, 'bad'); return; }
  const dom = new DOMParser().parseFromString(doc.html || '', 'text/html');
  // 00-7 正文是最大的那个代码块；正文里还嵌着 3 反引号的"标记块写法"示例，
  // 取第一个会拿到示例（94 字），所以按长度取最长那块。
  const codes = Array.from(dom.querySelectorAll('pre code'));
  codes.sort((a, b) => b.textContent.length - a.textContent.length);
  const code = codes[0] || null;
  const prompt = code ? code.textContent : '';
  const mask = openModal(`AI 入口 · ${lib.name}`, `
    <div class="ai-entry">
      <div class="ai-entry-hint">下面这段是<strong>只针对「${esc(lib.name)}」这一个库</strong>的接手提示词：路径、文件清单、阅读顺序、本库特有的坑都在里面。复制后发给任何 AI（Claude / GPT / 豆包 / 本地 Agent）即可。</div>
      <div class="ai-entry-meta">
        <span class="pill info">库路径 ${esc((S.pool.root || '').replace(/[\\/]+$/, '') + '\\' + lib.name)}</span>
        <span class="pill">${prompt.length} 字</span>
        <a class="pill" href="#/doc/${encodeURIComponent(path)}">打开 00-7 原文 ↗</a>
      </div>
      <pre class="ai-entry-code" id="aiCode">${esc(prompt || '（没找到代码块，请直接打开 00-7 原文复制）')}</pre>
    </div>`, {
    wide: true,
    footer: `<button class="btn" data-close>关闭</button><button class="btn primary" id="aiCopy">复制提示词</button>`
  });
  const btn = $('#aiCopy', mask);
  btn.onclick = async () => {
    try { await navigator.clipboard.writeText(prompt); toast('已复制，去发给 AI 吧'); }
    catch (e) { toast('浏览器不允许自动复制，请手动选中复制', 'bad'); }
  };
}

function treeHtml(lib) {
  const secs = lib.sections || [];
  return secs.map((s, i) => `
    <div class="tree-sec">
      <button data-sec="${i}"><span class="no">${esc(s.no || '·')}</span><span>${esc(s.label)}</span><span class="n">${s.docs.length}</span></button>
      <div class="tree-docs" data-docs="${i}" style="${i > 3 ? 'display:none' : ''}">
        ${s.docs.map(d => `<div class="tree-doc" data-doc="${esc(d.path)}" title="${esc(d.path)}"><span class="t">${esc(d.name.replace(/\.md$/, ''))}</span></div>`).join('')}
      </div>
    </div>`).join('');
}
function bindTree(lib) {
  $$('#tree .tree-sec > button').forEach(b => b.onclick = () => {
    const box = $(`#tree [data-docs="${b.dataset.sec}"]`);
    box.style.display = box.style.display === 'none' ? '' : 'none';
  });
  $$('#tree .tree-doc').forEach(d => d.onclick = () => {
    $$('#tree .tree-doc').forEach(x => x.classList.toggle('on', x === d));
    previewDoc(d.dataset.doc);
  });
  const cur = S.route.view === 'doc' ? S.route.path : '';
  if (cur) $$('#tree .tree-doc').forEach(d => d.classList.toggle('on', d.dataset.doc === cur));
}

/* 库页内联预览：右侧直接渲染正文，不跳转；「去详情页」才进独立文档页 */
async function previewDoc(path) {
  const box = $('#reader'); if (!box) return;
  box.innerHTML = '<div class="loading"><span class="spinner"></span> 正在渲染文档…</div>';
  let doc = null;
  try { doc = await loadDocAny(path); } catch (e) { box.innerHTML = `<div class="empty"><div class="big">打不开这篇文档</div><p>${esc(e.message)}</p></div>`; return; }
  if (!doc) { box.innerHTML = '<div class="empty"><div class="big">文档不存在</div></div>'; return; }
  const toc = (doc.outline || []).filter(o => o.level >= 2 && o.level <= 4);
  const hasToc = toc.length >= 3;
  box.innerHTML = `
    <div class="doc-head">
      <div style="min-width:0">
        <div class="p">${esc(path)}</div>
        <h1>${esc(doc.title)}</h1>
        <div class="doc-meta"><span>${fmtB(doc.bytes || 0)}</span><span>修改于 ${esc(doc.mtime || '—')}</span>${doc.meta && doc.meta['结构合规'] ? `<span>${esc(doc.meta['结构合规'])}</span>` : ''}</div>
      </div>
      <div style="margin-left:auto;display:flex;gap:8px;flex:0 0 auto">
        ${S.static ? '' : `<button class="btn sm" id="pvCopy">复制路径</button>`}
        <button class="btn sm primary" id="pvOpen">去详情页 ↗</button>
      </div>
    </div>
    <div class="doc-grid ${hasToc ? 'with-toc' : ''}">
      <article class="md" id="mdBody">${doc.html}</article>
      ${hasToc ? `<aside class="toc"><div class="h">本页大纲</div>${toc.map(o => `<a href="javascript:void(0)" data-t="${esc(o.id)}" class="l${o.level}">${esc(o.text)}</a>`).join('')}</aside>` : ''}
    </div>`;
  $('#pvOpen', box).onclick = () => goDoc(path);
  const cp = $('#pvCopy', box); if (cp) cp.onclick = () => { navigator.clipboard?.writeText(path); toast('已复制相对路径'); };
  $$('.toc a', box).forEach(a => a.onclick = () => {
    const el = document.getElementById(a.dataset.t);
    if (el) el.scrollIntoView({ behavior: 'smooth', block: 'start' });
  });
  observeToc();
  box.scrollIntoView({ behavior: 'smooth', block: 'start' });
}

function goDoc(path) { location.hash = '#/doc/' + encodeURIComponent(path); }

/* ---------------- 文档 ---------------- */
async function renderDoc(path) {
  $('#view').innerHTML = '<div class="loading"><span class="spinner"></span> 正在渲染文档…</div>';
  let doc = null;
  try {
    if (S.static) {
      const idx = (window.INDEX || []).find(x => x.p === path);
      if (idx) { await loadScript('data/doc/' + idx.id + '.js'); doc = window.__DOC__; }
    } else {
      doc = await api('api/doc?path=' + encodeURIComponent(path));
    }
  } catch (e) {
    $('#view').innerHTML = `<div class="empty"><div class="big">打不开这篇文档</div><p>${esc(e.message)}</p></div>`;
    return;
  }
  if (!doc) { $('#view').innerHTML = '<div class="empty"><div class="big">文档不存在</div></div>'; return; }
  const libName = path.split('/')[0];
  const lib = analyze().libs.find(l => l.name === libName);
  const toc = (doc.outline || []).filter(o => o.level >= 2 && o.level <= 4);
  const hasToc = toc.length >= 3;
  $('#view').innerHTML = `
    <div class="doc-head">
      <div style="min-width:0">
        <div class="p">${esc(path)}</div>
        <h1>${esc(doc.title)}</h1>
        <div class="doc-meta">
          <span>${fmtB(doc.bytes || 0)}</span>
          <span>修改于 ${esc(doc.mtime || '—')}</span>
          ${doc.meta && doc.meta['结构合规'] ? `<span>${esc(doc.meta['结构合规'])}</span>` : ''}
          ${lib ? `<span>${esc(lib.name)} · ${lib.doc_count} 篇</span>` : '<span>根目录</span>'}
        </div>
      </div>
      <div style="margin-left:auto;display:flex;gap:8px">
        ${lib ? `<button class="btn sm" onclick="location.hash='#/lib/${encodeURIComponent(lib.name)}'">回目录树</button>` : ''}
        ${S.static ? '' : `<button class="btn sm" id="docFolder">复制路径</button>`}
      </div>
    </div>
    <div class="doc-grid ${hasToc ? 'with-toc' : ''}">
      <article class="md" id="mdBody">${doc.html}</article>
      ${hasToc ? `<aside class="toc"><div class="h">本页大纲</div>${toc.map(o => `<a href="javascript:void(0)" data-t="${esc(o.id)}" class="l${o.level}">${esc(o.text)}</a>`).join('')}</aside>` : ''}
    </div>`;
  if (lib) bindTree(lib);
  $$('.toc a').forEach(a => a.onclick = () => {
    const el = document.getElementById(a.dataset.t);
    if (el) { el.scrollIntoView({ behavior: 'smooth', block: 'start' }); history.replaceState(null, '', '#/doc/' + encodeURIComponent(path)); }
  });
  const fb = $('#docFolder');
  if (fb) fb.onclick = () => { navigator.clipboard?.writeText(path); toast('已复制相对路径'); };
  observeToc();
  const v = $('#view');
  if (v) v.scrollTop = 0;
}

function observeToc() {
  const links = $$('.toc a'); if (!links.length) return;
  const map = new Map(links.map(a => [a.dataset.t, a]));
  const io = new IntersectionObserver(entries => {
    entries.forEach(en => {
      if (en.isIntersecting) { links.forEach(l => l.classList.remove('on')); const a = map.get(en.target.id); if (a) a.classList.add('on'); }
    });
  }, { root: $('#view'), rootMargin: '-10% 0px -70% 0px' });
  links.forEach(a => { const el = document.getElementById(a.dataset.t); if (el) io.observe(el); });
}

/* ---------------- 时间线 ---------------- */
async function renderTimeline() {
  if (!S.timeline) {
    $('#view').innerHTML = '<div class="loading"><span class="spinner"></span> 正在汇总时间线…</div>';
    try { S.timeline = S.static ? (await loadScript('data/timeline.js'), window.TIMELINE) : await api('api/timeline'); }
    catch (e) { $('#view').innerHTML = `<div class="empty"><p>${esc(e.message)}</p></div>`; return; }
  }
  const evs = (S.timeline || []).slice().sort((a, b) => String(b.date).localeCompare(String(a.date)) || String(b.time || '').localeCompare(String(a.time || '')));
  const kinds = Array.from(new Set(evs.map(e => e.kind || '记录')));
  const cur = S.tlKind || '全部';
  const list = evs.filter(e => cur === '全部' || (e.kind || '记录') === cur);
  const groups = {};
  list.forEach(e => { const m = String(e.date).slice(0, 7); (groups[m] = groups[m] || []).push(e); });
  const kClass = k => k.includes('决策') ? 'k-decision' : (k.includes('踩坑') || k.includes('问题')) ? 'k-pitfall' : k.includes('留痕') ? 'k-log' : '';
  $('#view').innerHTML = `
  <div class="card-h" style="margin-bottom:10px"><h3 style="font-size:19px">进展时间线</h3><span class="sub">${evs.length} 条事件 · 来自 03 实施过程 / 工作留痕 / 成果台账</span></div>
  <div class="chips" style="margin-bottom:6px">
    ${['全部', ...kinds].map(k => `<span class="chip ${k === cur ? 'on' : ''}" data-k="${esc(k)}">${esc(k)}</span>`).join('')}
  </div>
  <div class="card"><div class="tl">
    ${Object.keys(groups).sort().reverse().map(m => `
      <div class="tl-month">${m.replace('-', ' 年 ')} 月</div>
      ${groups[m].map(e => `<div class="tl-item ${kClass(e.kind || '')}">
        <span class="d">${esc(String(e.date).slice(5))}</span>
        <a class="t" href="#/doc/${encodeURIComponent(e.path || '')}">${esc(e.title)}</a>
        <span class="pill" style="margin-left:auto">${esc(e.lib || '')}</span>
      </div>`).join('')}`).join('')}
  </div></div>`;
  $$('.chip[data-k]').forEach(c => c.onclick = () => { S.tlKind = c.dataset.k; renderTimeline(); });
}

/* ---------------- 体检 ---------------- */
async function renderCheck() {
  if (!S.check) {
    $('#view').innerHTML = '<div class="loading"><span class="spinner"></span> 正在体检…</div>';
    try { S.check = S.static ? (await loadScript('data/check.js'), window.CHECK) : await api('api/check'); }
    catch (e) { $('#view').innerHTML = `<div class="empty"><p>${esc(e.message)}</p></div>`; return; }
  }
  const c = S.check; const libs = c.libraries || [];
  const g = c.grades || {};
  document.getElementById('cntCheck') && ($('#cntCheck').textContent = libs.length);
  $('#view').innerHTML = `
  <div class="card-h" style="margin-bottom:10px"><h3 style="font-size:19px">规范体检</h3><span class="sub">六项加权：骨架 30 / 必备 20 / 元信息头 15 / 溯源 20 / 偏差声明 10 / 空目录 5</span></div>
  <div class="stat-row" style="margin-bottom:16px">
    <div class="stat"><div class="k">平均分</div><div class="v tnum">${c.avg_score}<small>分</small></div></div>
    <div class="stat"><div class="k">合规</div><div class="v tnum" style="color:var(--ok)">${g['合规'] || 0}<small>库</small></div></div>
    <div class="stat"><div class="k">声明式合规</div><div class="v tnum" style="color:var(--warn)">${g['声明式合规'] || 0}<small>库</small></div></div>
    <div class="stat"><div class="k">需整改</div><div class="v tnum" style="color:var(--bad)">${g['待整改'] || 0}<small>库</small></div></div>
  </div>
  <div class="card">
    ${libs.map(l => `
      <div class="chk-row">
        <div class="nm">${esc(l.name)}<div class="faint" style="font-weight:400;font-size:11.5px">${l.docs} 篇 · 骨架 ${esc(l.skeleton || '—')} · 必备 ${esc(l.required || '—')}</div></div>
        <div><span class="pill ${gradeKind(l.grade)}">${esc(l.grade)}</span></div>
        <div class="issue">${(l.issues || ['无问题']).slice(0, 4).map(i => `<span>${esc(i)}</span>`).join('')}</div>
        <div style="display:flex;gap:10px;align-items:center">
          <div class="bar-wrap" style="flex:1"><span style="width:${l.score}%;background:${scoreColor(l.score)}"></span></div>
          <span class="score" style="color:${scoreColor(l.score)}">${l.score}</span>
        </div>
      </div>`).join('')}
  </div>`;
}

/* ---------------- 待补充 ---------------- */
async function renderTodos() {
  if (!S.todos) {
    $('#view').innerHTML = '<div class="loading"><span class="spinner"></span> 正在汇总待办…</div>';
    try { S.todos = S.static ? (await loadScript('data/todos.js'), window.TODOS) : await api('api/todos'); }
    catch (e) { $('#view').innerHTML = `<div class="empty"><p>${esc(e.message)}</p></div>`; return; }
  }
  const all = (S.todos || []).map(t => ({ ...t, pri: ((t.code || '').charAt(0) || 'C').toUpperCase() }));
  const cur = S.todoPri || '全部';
  const list = all.filter(t => cur === '全部' || t.pri === cur);
  $('#cntTodo') && ($('#cntTodo').textContent = all.length);
  $('#view').innerHTML = `
  <div class="card-h" style="margin-bottom:10px"><h3 style="font-size:19px">待补充总账</h3><span class="sub">跨库汇总 · A 阻塞 / B 体验 / C 以后</span></div>
  <div class="chips">
    ${['全部', 'A', 'B', 'C'].map(k => `<span class="chip ${k === cur ? 'on' : ''}" data-p="${k}">${k}${k !== '全部' ? ' 类' : ''}</span>`).join('')}
  </div>
  <div class="card">
    ${list.map(t => `<div class="todo-row">
      <span class="id">${esc(t.code || '—')}</span>
      <div class="tx">${esc(t.item || '')}<small>${esc(t.lib || '')}</small></div>
      <span class="faint" style="font-size:11.5px">${esc(t.status || '')}</span>
      <a class="btn sm" href="#/doc/${encodeURIComponent(t.path || '')}">看原文</a>
    </div>`).join('') || '<div class="empty"><p>没有待补充项，池子很干净</p></div>'}
  </div>`;
  $$('.chip[data-p]').forEach(c => c.onclick = () => { S.todoPri = c.dataset.p; renderTodos(); });
}

/* ---------------- 设置 ---------------- */
async function renderSettings() {
  if (S.static) {
    $('#view').innerHTML = `<div class="empty"><div class="big">这是只读快照</div><p>设置、导入、建池需要启动本地服务：<code>python pool.py serve "池路径"</code></p></div>`;
    return;
  }
  $('#view').innerHTML = '<div class="loading"><span class="spinner"></span> 读取配置…</div>';
  try { S.settings = await api('api/settings'); } catch (e) { $('#view').innerHTML = `<div class="empty"><p>${esc(e.message)}</p></div>`; return; }
  const st = S.settings;
  $('#view').innerHTML = `
  <div class="card-h" style="margin-bottom:10px"><h3 style="font-size:19px">设置</h3><span class="sub">配置写入工具目录 data/config.json，不进池</span></div>
  <div class="settings">
    <div class="card">
      <div class="card-h"><h3>池</h3><span class="sub">换池即刻生效，不用重启</span></div>
      <div class="form-row"><div class="lb">当前池目录<div class="hint">工具只读这个目录</div></div>
        <div class="input-group"><input class="input" id="setPool" value="${esc(st.pool)}"><button class="btn" id="browsePool">浏览…</button></div></div>
      <div class="form-row"><div class="lb">服务端口<div class="hint">改完需重启服务</div></div><input class="input" id="setPort" value="${st.port}" style="max-width:160px"></div>
      <div class="form-row"><div class="lb">环境</div><div class="kv">
        <div>Python：<b>${esc(st.python)}</b></div>
        <div>工具目录：<b>${esc(st.tool)}</b></div>
      </div></div>
      <div class="settings-foot"><button class="btn primary" id="savePool">保存</button><button class="btn" id="runDoctor">环境自检</button></div>
    </div>

    <div class="card">
      <div class="card-h"><h3>备份</h3><span class="sub">本地滚动 ＋ 打包带走</span></div>
      <div class="faint" style="font-size:12.5px;line-height:1.9">
        云备份（R2 / rclone）已于 2026-12-04 撤除，本工具不再对接任何云存储。<br>
        日常：勾选项目 → 导出 <code>.poolpkg</code> → 放本机另一盘或移动盘，保留最近 10 份。<br>
        换机：新机装 Python → 装本工具 → 导入 <code>.poolpkg</code> → 启动服务即可。
      </div>
    </div>

    <div class="card">
      <div class="card-h"><h3>维护</h3><span class="sub">重建索引只刷缓存，不动池内容</span></div>
      <div class="settings-foot" style="margin-top:0">
        <button class="btn" id="reindex">重建搜索索引</button>
        <button class="btn" id="newPoolBtn">从零建一个新池…</button>
        <button class="btn" id="importBtn2">导入项目包…</button>
      </div>
    </div>
  </div>`;

  $('#savePool').onclick = async () => {
    try {
      const r = await api('api/settings', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ pool: $('#setPool').value.trim(), port: +$('#setPort').value || 8765 }) });
      toast(r.note || '已保存', 'ok');
      if (r.changed_pool) { await fetchPool(); S.timeline = S.todos = null; renderChrome(); location.hash = '#/overview'; }
    } catch (e) { toast('保存失败：' + e.message, 'err'); }
  };
  $('#browsePool').onclick = () => folderBrowser($('#setPool').value, p => { $('#setPool').value = p; });
  $('#runDoctor').onclick = async () => {
    const r = await api('api/doctor').catch(e => ({ output: e.message }));
    openModal('环境自检', `<pre class="log-box" style="max-height:52vh">${esc(r.output)}</pre>`);
  };
  $('#reindex').onclick = async () => {
    try { const r = await api('api/reindex'); toast(`索引已重建：${r.docs || r.indexed || ''} 篇`, 'ok'); } catch (e) { toast(e.message, 'err'); }
  };
  $('#newPoolBtn').onclick = () => newPoolWizard();
  $('#importBtn2').onclick = () => importModal();
}

/* ---------------- 弹层基础 ---------------- */
function openModal(title, body, opts = {}) {
  closeModal();
  const mask = document.createElement('div');
  mask.className = 'mask';
  mask.innerHTML = `<div class="modal ${opts.wide ? 'wide' : ''} ${opts.palette ? 'palette' : ''}">
    ${title ? `<div class="modal-h"><h3>${esc(title)}</h3><button class="x" data-close><svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2"><path d="M6 6l12 12M18 6L6 18"/></svg></button></div>` : ''}
    <div class="modal-b">${body}</div>
    ${opts.footer ? `<div class="modal-f">${opts.footer}</div>` : ''}
  </div>`;
  mask.addEventListener('mousedown', e => { if (e.target === mask) closeModal(); });
  $$('[data-close]', mask).forEach(b => b.onclick = closeModal);
  $('#modalRoot').appendChild(mask);
  if (opts.after) opts.after(mask);
  return mask;
}
function closeModal() { $('#modalRoot').innerHTML = ''; }

/* ---------------- 文件夹浏览 ---------------- */
async function folderBrowser(start, onPick) {
  let cur = start || '';
  const m = openModal('选择目录', '<div class="browser"><div class="browser-bar"><span class="path" id="bPath">…</span></div><div class="browser-list" id="bList"><div class="b-empty">加载中…</div></div></div>', {
    footer: `<button class="btn" data-close>取消</button><button class="btn primary" id="bPick">选这个目录</button>`,
    wide: true,
    after: async mm => {
      const draw = data => {
        $('#bPath', mm).textContent = data.path || '此电脑';
        const items = [];
        if (data.path) items.push(`<div class="b-item" data-go="${esc(data.parent || '')}"><svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M15 18l-6-6 6-6"/></svg> 上一级</div>`);
        (data.quick || []).forEach(q => items.push(`<div class="b-item" data-go="${esc(q.path)}">📌 ${esc(q.name)}</div>`));
        (data.dirs || []).forEach(d => items.push(`<div class="b-item" data-go="${esc(d.path)}">${d.pool ? '🗂' : '📁'} ${esc(d.name)}${d.pool ? '<span class="tag">已是池</span>' : d.empty ? '<span class="tag" style="color:var(--faint)">空</span>' : ''}</div>`));
        $('#bList', mm).innerHTML = items.join('') || '<div class="b-empty">没有子目录</div>';
        $$('#bList .b-item', mm).forEach(it => it.onclick = () => load(it.dataset.go));
      };
      const load = async p => {
        $('#bList', mm).innerHTML = '<div class="b-empty">加载中…</div>';
        try { const d = await api('api/browse?path=' + encodeURIComponent(p)); cur = d.path; draw(d); }
        catch (e) { $('#bList', mm).innerHTML = `<div class="b-empty">${esc(e.message)}</div>`; }
      };
      $('#bPick', mm).onclick = () => { onPick(cur); closeModal(); };
      load(cur);
    }
  });
  return m;
}

/* ---------------- 新建项目库 ---------------- */
function newLibModal() {
  const a = analyze();
  openModal('新建项目库', `
    <p class="muted" style="margin-top:0;font-size:13px">在 <b>${esc(a.pool.name)}</b> 里建一个标准项目库：00–11 十二个目录 + README + 索引层五件套，每节都带「写什么」提示。</p>
    <div class="form-row" style="border:0;padding-top:6px"><div class="lb">项目名</div><input class="input" id="nlName" placeholder="例如：销售驾驶舱 / 设备巡检小程序" autofocus></div>
    <div class="faint" style="font-size:12px;margin-top:4px">建完会出现在左栏和总览，直接点进去就能让 AI 按规矩沉淀。</div>`,
    { footer: `<button class="btn" data-close>取消</button><button class="btn primary" id="nlGo">创建</button>`, after: m => {
      const go = async () => {
        const name = $('#nlName', m).value.trim();
        if (!name) return toast('先填项目名', 'err');
        const btn = $('#nlGo', m); btn.disabled = true; btn.innerHTML = '<span class="spinner"></span> 创建中';
        try {
          const r = await api('api/newlib', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ name }) });
          closeModal(); toast('已创建：' + name, 'ok');
          await fetchPool(); S.timeline = S.todos = null; renderChrome();
          location.hash = '#/lib/' + encodeURIComponent(name);
        } catch (e) { toast('创建失败：' + e.message, 'err'); btn.disabled = false; btn.textContent = '创建'; }
      };
      $('#nlGo', m).onclick = go;
      $('#nlName', m).onkeydown = e => { if (e.key === 'Enter') go(); };
      setTimeout(() => $('#nlName', m)?.focus(), 60);
    } });
}

/* ---------------- 扫描新库 / 归档 ---------------- */
async function scanLibs() {
  const btn = $('#actScan'); if (btn) { btn.disabled = true; }
  try {
    const r = await api('api/scan', { method: 'POST' });
    if (r.registered && r.registered.length) {
      toast('已纳入 ' + r.registered.length + ' 个新库：' + r.registered.join('、'), 'ok');
      await fetchPool(); S.timeline = S.todos = null; renderChrome();
    } else {
      toast('没有发现未登记的信息库', 'ok');
    }
  } catch (e) { toast('扫描失败：' + e.message, 'err'); }
  finally { if (btn) btn.disabled = false; }
}

async function archiveLib(name) {
  if (!confirm('归档「' + name + '」？\n它会被移入 _归档/，从活跃清单移除；文件全部保留，可随时恢复。')) return;
  try {
    const r = await api('api/archive', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ action: 'archive', name }) });
    if (!r.ok) return toast('归档失败：' + (r.error || ''), 'err');
    toast('已归档：' + name + ' → ' + r.to, 'ok');
    await fetchPool(); S.timeline = S.todos = null; renderChrome();
    if (location.hash.indexOf(encodeURIComponent(name)) >= 0) location.hash = '#/overview';
  } catch (e) { toast('归档失败：' + e.message, 'err'); }
}

/* ---------------- 一键建池向导 ---------------- */
function newPoolWizard() {
  let step = 0;
  const st = { path: '', name: '', owner: '', demo: true };
  const m = openModal('从零建一个标准池', '<div id="wzBody"></div>', {
    wide: true,
    footer: `<button class="btn" id="wzPrev" style="margin-right:auto">上一步</button><button class="btn" data-close>取消</button><button class="btn primary" id="wzNext">下一步</button>`,
  });
  const draw = () => {
    $('#wzNext').textContent = step === 2 ? '创建' : '下一步';
    $('#wzPrev').style.visibility = step === 0 ? 'hidden' : 'visible';
    const body = $('#wzBody', m);
    if (step === 0) {
      body.innerHTML = `<div class="steps"><i class="on"></i><i></i><i></i></div>
        <div class="lb" style="font-weight:600;margin-bottom:8px">① 选一个空目录（不存在也行，会自动创建）</div>
        <div class="input-group"><input class="input" id="wzPath" value="${esc(st.path)}" placeholder="例如 D:\\AI信息共享池"><button class="btn" id="wzBrowse">浏览…</button></div>
        <div class="faint" style="font-size:12px;margin-top:8px">目录非空会被拒绝，避免覆盖已有内容。建好后工具会自动切换到这个池。</div>`;
      $('#wzBrowse').onclick = () => folderBrowser(st.path, p => { st.path = p; $('#wzPath').value = p; });
      $('#wzPath').oninput = e => st.path = e.target.value;
    } else if (step === 1) {
      body.innerHTML = `<div class="steps"><i class="on"></i><i class="on"></i><i></i></div>
        <div class="form-row" style="border:0"><div class="lb">池名称</div><input class="input" id="wzName" value="${esc(st.name)}" placeholder="例如：我的信息池"></div>
        <div class="form-row" style="border:0"><div class="lb">维护者</div><input class="input" id="wzOwner" value="${esc(st.owner)}" placeholder="你的名字或花名"></div>
        <div class="form-row" style="border:0"><div class="lb">示例库<div class="hint">17 篇虚构样板，演示每节写到什么程度算合格；新人建议带</div></div>
          <div style="display:flex;align-items:center;gap:10px"><span class="switch ${st.demo ? 'on' : ''}" id="wzDemo"></span><span class="faint" style="font-size:12px" id="wzDemoTxt">${st.demo ? '带示例项目' : '干净空池'}</span></div></div>`;
      $('#wzName').oninput = e => st.name = e.target.value;
      $('#wzOwner').oninput = e => st.owner = e.target.value;
      $('#wzDemo').onclick = e => { st.demo = !st.demo; e.currentTarget.classList.toggle('on', st.demo); $('#wzDemoTxt').textContent = st.demo ? '带示例项目' : '干净空池'; };
    } else {
      body.innerHTML = `<div class="steps"><i class="on"></i><i class="on"></i><i class="on"></i></div>
        <div class="kv" style="gap:8px;margin-bottom:12px"><div>目录：<b>${esc(st.path)}</b></div><div>池名：<b>${esc(st.name || '(目录名)')}</b> ・ 维护者：<b>${esc(st.owner || '(系统用户)')}</b> ・ ${st.demo ? '带示例库' : '空池'}</div></div>
        <div id="wzRun" class="faint" style="font-size:12.5px">点「创建」后大约 1–2 秒完成，铺完会自动体检。</div>`;
    }
  };
  $('#wzNext').onclick = async () => {
    if (step === 0) { if (!st.path.trim()) return toast('先选目录', 'err'); step = 1; return draw(); }
    if (step === 1) { step = 2; return draw(); }
    const btn = $('#wzNext'); btn.disabled = true; btn.innerHTML = '<span class="spinner"></span> 创建中';
    try {
      const r = await api('api/newpool', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ path: st.path.trim(), name: st.name.trim(), owner: st.owner.trim(), demo: st.demo }) });
      $('#wzBody').innerHTML = `<div class="steps"><i class="on"></i><i class="on"></i><i class="on"></i></div>
        <div style="display:flex;gap:10px;align-items:center;margin-bottom:12px"><span class="pill ok">✓ 已创建</span><b>${esc(st.path)}</b></div>
        <pre class="log-box">${esc((r.output || '').slice(0, 2600))}</pre>`;
      $('#wzNext').textContent = '进入新池'; $('#wzNext').disabled = false;
      $('#wzNext').onclick = async () => {
        closeModal(); await fetchPool(); S.timeline = S.todos = null;
        renderChrome(); location.hash = '#/overview'; toast('已切换到新池', 'ok');
      };
      await fetchPool();
    } catch (e) {
      toast('创建失败：' + e.message, 'err'); btn.disabled = false; btn.textContent = '创建';
    }
  };
  $('#wzPrev').onclick = () => { if (step > 0) { step--; draw(); } };
  draw();
}

/* ---------------- 导入 ---------------- */
function importModal() {
  let file = null, strategy = 'incoming';
  openModal('导入项目包', `
    <div class="drop" id="impDrop"><b>把 .poolpkg 拖进来，或点击选择</b><span style="font-size:12px">包内自带 manifest 与校验，导入前会先预检路径安全</span><input type="file" id="impFile" accept=".poolpkg,.zip" hidden></div>
    <div id="impInfo" class="faint" style="font-size:12px;margin-top:10px"></div>
    <div style="margin-top:14px"><div class="lb" style="font-weight:600;margin-bottom:8px">同名冲突怎么处理</div>
      <div class="chips" id="impStrat">
        <span class="chip on" data-s="incoming">incoming · 覆盖同名</span>
        <span class="chip" data-s="skip">skip · 跳过已存在</span>
        <span class="chip" data-s="versioned">versioned · 并存改名</span>
      </div>
    </div>
    <pre class="log-box" id="impOut" style="display:none;margin-top:12px"></pre>`,
    { footer: `<button class="btn" data-close>取消</button><button class="btn primary" id="impGo" disabled>开始导入</button>`, after: m => {
      const drop = $('#impDrop', m), input = $('#impFile', m), info = $('#impInfo', m);
      drop.onclick = () => input.click();
      drop.ondragover = e => { e.preventDefault(); drop.classList.add('hot'); };
      drop.ondragleave = () => drop.classList.remove('hot');
      drop.ondrop = e => { e.preventDefault(); drop.classList.remove('hot'); if (e.dataTransfer.files[0]) pick(e.dataTransfer.files[0]); };
      input.onchange = () => input.files[0] && pick(input.files[0]);
      function pick(f) { file = f; info.textContent = `${f.name} · ${fmtB(f.size)}`; $('#impGo', m).disabled = false; }
      $$('#impStrat .chip', m).forEach(c => c.onclick = () => { $$('#impStrat .chip', m).forEach(x => x.classList.remove('on')); c.classList.add('on'); strategy = c.dataset.s; });
      $('#impGo', m).onclick = async () => {
        if (!file) return;
        const btn = $('#impGo', m); btn.disabled = true; btn.innerHTML = '<span class="spinner"></span> 导入中';
        try {
          const r = await fetch('api/import?strategy=' + strategy + '&name=' + encodeURIComponent(file.name), { method: 'POST', body: file });
          const d = await r.json();
          const out = $('#impOut', m); out.style.display = 'block';
          if (!r.ok || !d.ok) { out.textContent = '导入失败：' + (d.error || r.status); btn.disabled = false; btn.textContent = '开始导入'; return; }
          const libs = (d.inspect && d.inspect.libs) || [];
          out.textContent = `已导入：${libs.map(l => (l.name || l) + (l.docs ? `（${l.docs} 篇）` : '')).join('、') || '完成'}`;
          await fetchPool(); S.timeline = S.todos = null; renderChrome();
          toast('导入完成', 'ok');
        } catch (e) { toast('导入失败：' + e.message, 'err'); btn.disabled = false; btn.textContent = '开始导入'; }
      };
    } });
}

/* ---------------- 命令面板 ---------------- */
function openPalette(initial = '') {
  const m = openModal('', `<input id="pInput" placeholder="搜索文档标题与正文…" value="${esc(initial)}"><div class="palette-list" id="pList"><div class="p-item"><span class="t faint">输入关键词，至少 2 个字</span></div></div>`, { palette: true });
  const input = $('#pInput', m);
  input.focus(); input.setSelectionRange(input.value.length, input.value.length);
  let t = null;
  const draw = hits => {
    S.paletteHits = hits || []; S.paletteIdx = 0;
    const list = $('#pList', m);
    if (!S.paletteHits.length) { list.innerHTML = '<div class="p-item"><span class="t faint">没有命中</span></div>'; return; }
    list.innerHTML = S.paletteHits.map((h, i) => `<div class="p-item ${i === 0 ? 'on' : ''}" data-i="${i}">
      <span class="t">${esc(h.title || h.t)}<span class="snip">${esc(String(h.snippet || h.d || '').replace(/\s+/g, ' ').slice(0, 90))}</span></span>
      <span class="p">${esc(h.lib || '')}</span></div>`).join('');
    $$('.p-item', m).forEach(it => it.onclick = () => { closeModal(); goDoc(S.paletteHits[+it.dataset.i].path || S.paletteHits[+it.dataset.i].p); });
  };
  const search = async q => {
    if (!q || q.trim().length < 2) return draw([]);
    if (S.static) {
      const k = q.trim().toLowerCase();
      return draw((window.INDEX || []).filter(x => (x.t + x.d).toLowerCase().includes(k)).slice(0, 20).map(x => ({ title: x.t, snippet: x.d, lib: x.lib, path: x.p })));
    }
    try { const r = await api('api/search?q=' + encodeURIComponent(q.trim())); draw(r); } catch (e) { draw([]); }
  };
  input.oninput = () => { clearTimeout(t); t = setTimeout(() => search(input.value), 180); };
  input.onkeydown = e => {
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault();
      const n = S.paletteHits.length; if (!n) return;
      S.paletteIdx = (S.paletteIdx + (e.key === 'ArrowDown' ? 1 : n - 1)) % n;
      $$('.p-item', m).forEach((it, i) => it.classList.toggle('on', i === S.paletteIdx));
    } else if (e.key === 'Enter') {
      const h = S.paletteHits[S.paletteIdx]; if (h) { closeModal(); goDoc(h.path || h.p); }
    }
  };
  if (initial) search(initial);
}

/* ---------------- start ---------------- */
boot();
})();
