'use strict';
/* =========================================================================
   ALGS Ring Overview — default landing page
   ---------------------------------------------------------------------
   Views:  heat+dots  |  smart rings  |  dots only
   Coaching:            lock a POI (or box-select the map) at ring 1/2/3 and
                        read where those games actually END (conditional
                        final zone), with per-game flow lines.
   Replay:              click any landing dot -> that match's R1..R6 nesting.
   ========================================================================= */

const W = 16384;
const DEFAULT_MAP = 'mp_rr_tropic_island_mu2';
const LEVELS = [1, 2, 3, 4, 5, 'final'];
const RING_COLORS = ['#4ea8ff', '#38d39f', '#ffb020', '#ff6b35', '#e8508b', '#c46bff'];
const REGION_ORDER = ['NA', 'EMEA', 'APAC_N', 'APAC_S', 'Global'];

const S = {
  data: null, scope: null,
  map: null,
  stages: null,                   // Set of stage_tag ids, null = all
  region: 'all',
  level: 'final',
  mode: 'heat',                    // 'heat' | 'rings' | 'dots'
  sample: false,                   // rings mode: only 8 representative routes
  layers: { poi: true, poly: false, rep: true },
  lock: null,                      // { id, zh, en }
  backLevel: null,                 // reverse lookup on final level: null | 1 | 2 | 3
  box: null,                       // world-space { x0, y0, x1, y1 }
  boxDrag: null,
  condSel: null,                   // drilled-down destination POI id
  replay: null, replayLevel: 0, replayLevels: new Set(),
  view: { scale: .2, ox: 0, oy: 0 },
  img: null, imgReady: false, imgCode: null,
  cw: 0, ch: 0, dpr: 1,
  radii: {},
  pts: [],                         // base points (after map/league/region/box)
  lockPts: [],
  backPts: [],
  condAgg: [],
  poiAgg: [],
  hover: null,
  drag: null,
  poiHover: null,
  rep: null,                       // representative ring of the current locked / boxed set
  replayAnim: null,                // t in [0,1] while the shrink animation runs
  player: null,                    // shared Stroke.player
};

const $ = id => document.getElementById(id);
const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
const toScreen = (x, y) => ({ x: S.view.ox + x * S.view.scale, y: S.view.oy + y * S.view.scale });
const toWorld = (px, py) => ({ x: (px - S.view.ox) / S.view.scale, y: (py - S.view.oy) / S.view.scale });
const isFinalLevel = () => S.level === 'final';

/* ---------------------------------------------------------------- boot --- */
async function loadData() {
  if (window.RING_DATA) return window.RING_DATA;
  const res = await fetch('data.json?_=' + Date.now(), { cache: 'no-store' });
  if (!res.ok) throw new Error('HTTP ' + res.status);
  const d = await res.json();
  if (!d || !d.maps || !Array.isArray(d.matches)) throw new Error('bad data.json');
  return d;
}

async function boot() {
  I18N.applyStatic();
  document.title = I18N.t('ov.pageTitle');
  try {
    S.data = await loadData();
  } catch (e) {
    $('scopeLine').textContent = I18N.t('loadFail', { msg: e.message });
    return;
  }
  S.scope = S.data.scope || {};
  window.RING_SCOPE = S.scope;

  const codes = Object.keys(S.data.maps);
  const want = I18N.paramMap() || I18N.storedMap();
  if (want && codes.includes(want)) S.map = want;
  else if (codes.includes(DEFAULT_MAP)) S.map = DEFAULT_MAP;
  else S.map = codes[0];
  I18N.rememberMap(S.map);
  S.radii = computeRadii(S.map);

  bindLang();
  buildMapChips();
  buildLevelChips();
  buildStageChips();
  buildRegChips();
  buildViewChips();
  buildLayerChips();
  bindCanvas();
  bindReplay();
  await loadMap(S.map);
  resize();
  fitView();
  refresh();
  updateMeta();
  requestAnimationFrame(loop);
}

function bindLang() {
  for (const b of document.querySelectorAll('#langSw button')) {
    b.classList.toggle('on', b.dataset.lang === I18N.lang);
    b.onclick = () => { if (b.dataset.lang !== I18N.lang) I18N.setLang(b.dataset.lang); };
  }
  for (const a of document.querySelectorAll('.shell-nav a[data-nav]')) {
    a.onclick = e => { e.preventDefault(); I18N.go(a.getAttribute('href')); };
  }
}

function updateMeta() {
  const ms = S.data.matches;
  const dates = ms.map(m => m.date).filter(Boolean).sort();
  const lg = (S.scope.stage_tags || [])
    .map(x => `${I18N.isZh ? x.zh : x.en} ${x.n}`).join(' · ');
  $('scopeLine').innerHTML = I18N.t('scope.season') + ' · ' + I18N.t('scope.line', {
    n: '<b>' + ms.length + '</b>',
    m: '<b>' + Object.keys(S.data.maps).length + '</b>',
    from: dates.length ? dates[0] : '—',
    to: dates.length ? dates[dates.length - 1] : '—',
  });
  $('scopeLine').title = I18N.t('scope.window') + '\n' + lg;
}

/* ------------------------------------------------------------- filters --- */
function mapCount(code) {
  return S.data.matches.filter(m => m.map === code).length;
}

function chip(label, on, onclick, extra) {
  const b = document.createElement('button');
  b.className = 'chip' + (extra ? ' ' + extra : '') + (on ? ' on' : '');
  b.innerHTML = label;
  b.onclick = onclick;
  return b;
}

function buildMapChips() {
  const el = $('mapChips');
  el.innerHTML = '';
  for (const [code, m] of Object.entries(S.data.maps)) {
    const n = mapCount(code);
    const b = chip(`<span>${esc(I18N.mapName(m))}</span><span class="n">${n}</span>`,
      code === S.map, async () => {
        if (S.map === code) return;
        S.map = code;
        S.lock = null; S.backLevel = null; S.condSel = null; S.box = null; closeReplay();
        I18N.rememberMap(code);
        S.radii = computeRadii(code);
        for (const c of el.children) c.classList.toggle('on', c.dataset.code === code);
        $('scopeLine').textContent = I18N.t('loading');
        await loadMap(code);
        buildStageChips();
        buildRegChips();
        fitView();
        refresh();
        updateMeta();
      });
    b.dataset.code = code;
    el.appendChild(b);
  }
}

function buildLevelChips() {
  const el = $('ringChips');
  el.innerHTML = '';
  for (const l of LEVELS) {
    const lab = l === 'final' ? I18N.t('ov.level.final') : I18N.ringName(l);
    const b = chip(esc(lab), S.level === l, () => {
      S.level = l;
      S.lock = null; S.backLevel = null; S.condSel = null; closeReplay();
      for (const c of el.children) c.classList.toggle('on', String(c.dataset.code) === String(l));
      refresh();
    });
    b.dataset.code = l;
    if (l === 'final') b.classList.add('alt');
    el.appendChild(b);
  }
}

function stageOn(id) {
  return !S.stages || S.stages.size === 0 || S.stages.has(id);
}

/* default "all" mode highlights only the All chip (see app.js) */
function stageLit(id) {
  return !!S.stages && S.stages.size > 0 && S.stages.has(id);
}

/* Seven 2026 stages, all on by default, freely combinable. */
function buildStageChips() {
  const el = $('stageChips');
  el.innerHTML = '';
  const counts = {};
  let total = 0;
  for (const m of S.data.matches) {
    if (m.map !== S.map) continue;
    if (m.stage_tag) counts[m.stage_tag] = (counts[m.stage_tag] || 0) + 1;
    total++;
  }
  const tags = (S.scope.stage_tags || []);
  const allOn = !S.stages || S.stages.size === 0;
  const all = chip(`<span>${esc(I18N.t('ov.cond.all'))}</span><span class="n">${total}</span>`,
    allOn, () => { S.stages = null; S.lock = null; buildStageChips(); buildRegChips(); refresh(); });
  all.dataset.code = 'all';
  el.appendChild(all);
  for (const st of tags) {
    const n = counts[st.id] || 0;      // keep all seven visible, dim the empty ones
    const b = chip(`<span>${esc(I18N.isZh ? st.zh : st.en)}</span><span class="n">${n}</span>`,
      stageLit(st.id), () => {
        if (!n) return;
        if (!S.stages) S.stages = new Set(tags.map(t => t.id).filter(t => counts[t.id]));
        if (S.stages.has(st.id)) S.stages.delete(st.id);
        else S.stages.add(st.id);
        if (S.stages.size === 0) S.stages = null;
        S.lock = null;
        buildStageChips(); buildRegChips(); refresh();
      });
    b.dataset.code = st.id;
    if (!n) {
      b.classList.add('zero');
      b.disabled = true;
      b.title = I18N.t('stage.noneOnMap');
    }
    el.appendChild(b);
  }
}

function buildRegChips() {
  const el = $('regChips');
  el.innerHTML = '';
  const counts = {};
  for (const m of S.data.matches) {
    if (m.map !== S.map) continue;
    if (!stageOn(m.stage_tag)) continue;
    counts[m.region] = (counts[m.region] || 0) + 1;
  }
  const total = Object.values(counts).reduce((a, b) => a + b, 0);
  if (S.region !== 'all' && !counts[S.region]) S.region = 'all';

  const all = chip(`<span>${esc(I18N.t('ov.cond.all'))}</span><span class="n">${total}</span>`,
    S.region === 'all', () => {
      S.region = 'all'; markOn('regChips', 'all'); S.lock = null; refresh();
    });
  all.dataset.code = 'all';
  el.appendChild(all);
  const regs = (S.scope.regions || []).slice()
    .sort((a, b) => REGION_ORDER.indexOf(a.id) - REGION_ORDER.indexOf(b.id));
  for (const rg of regs) {
    const n = counts[rg.id];
    if (!n) continue;
    const b = chip(`<span>${esc(I18N.regionName(rg.id))}</span><span class="n">${n}</span>`,
      S.region === rg.id, () => {
        S.region = rg.id; markOn('regChips', rg.id); S.lock = null; refresh();
      });
    b.dataset.code = rg.id;
    el.appendChild(b);
  }
}

function buildViewChips() {
  const el = $('viewChips');
  el.innerHTML = '';
  const opts = [['heat', I18N.t('ov.mode.heat')], ['rings', I18N.t('ov.mode.rings')], ['dots', I18N.t('ov.mode.dots')]];
  for (const [v, label] of opts) {
    const b = chip(esc(label), S.mode === v, () => {
      S.mode = v;
      for (const c of el.children) c.classList.toggle('on', c.dataset.code === v);
      refresh();
    }, 'alt');
    b.dataset.code = v;
    el.appendChild(b);
  }
}

function buildLayerChips() {
  const el = $('layerChips');
  el.innerHTML = '';
  const mk = (key, label) => {
    const b = document.createElement('button');
    b.className = 'tg' + (S.layers[key] ? ' on' : '');
    b.textContent = label;
    b.onclick = () => {
      S.layers[key] = !S.layers[key];
      b.classList.toggle('on', S.layers[key]);
    };
    return b;
  };
  el.appendChild(mk('poi', I18N.t('ov.layer.poi')));
  el.appendChild(mk('poly', I18N.t('ov.layer.poly')));
  el.appendChild(mk('rep', I18N.t('ov.rep.layer')));

  const smp = document.createElement('button');
  smp.className = 'tg' + (S.sample ? ' on' : '');
  smp.textContent = S.sample ? I18N.t('ov.sample.on') : I18N.t('ov.sample.off');
  smp.onclick = () => {
    S.sample = !S.sample;
    smp.classList.toggle('on', S.sample);
    smp.textContent = S.sample ? I18N.t('ov.sample.on') : I18N.t('ov.sample.off');
    if (S.sample && S.mode !== 'rings') {
      S.mode = 'rings';
      markOn('viewChips', 'rings');
    }
    refresh();
  };
  el.appendChild(smp);
}

function markOn(id, val) {
  for (const c of $(id).children) c.classList.toggle('on', String(c.dataset.code) === String(val));
}

/* ---------------------------------------------------------------- map --- */
function loadMap(code) {
  return new Promise(resolve => {
    if (S.imgCode === code && S.imgReady) return resolve();
    S.imgReady = false;
    const im = new Image();
    im.onload = () => { S.img = im; S.imgReady = true; S.imgCode = code; resolve(); };
    im.onerror = () => { S.img = null; S.imgReady = false; S.imgCode = code; resolve(); };
    im.src = `maps/${code}.jpg`;
  });
}

function resize() {
  const st = $('stage'), cv = $('cv');
  const dpr = Math.min(window.devicePixelRatio || 1, 2);
  S.dpr = dpr;
  S.cw = Math.max(1, st.clientWidth);
  S.ch = Math.max(1, st.clientHeight);
  cv.width = Math.round(S.cw * dpr);
  cv.height = Math.round(S.ch * dpr);
  cv.style.width = S.cw + 'px';
  cv.style.height = S.ch + 'px';
}

function fitView() {
  const s = Math.min(S.cw, S.ch) / W * 0.96;
  S.view.scale = s;
  S.view.ox = (S.cw - W * s) / 2;
  S.view.oy = (S.ch - W * s) / 2;
}

/* ------------------------------------------------------------- points --- */
function computeRadii(code) {
  const ms = S.data.matches.filter(m => m.map === code);
  const out = {};
  for (let l = 1; l <= 6; l++) {
    const a = ms.map(m => m.rings.find(r => r.l === l))
      .filter(Boolean).map(r => r.r).filter(v => v > 0.05).sort((x, y) => x - y);
    out[l] = a.length ? a[Math.floor(a.length / 2)] : null;
  }
  return out;
}

function levelRing(m) {
  if (isFinalLevel()) return m.rings[m.rings.length - 1] || null;
  return m.rings.find(r => r.l === S.level) || null;
}

function inBox(x, y, b) {
  return x >= b.x0 && x <= b.x1 && y >= b.y0 && y <= b.y1;
}

function basePoints() {
  const out = [];
  if (!S.data) return out;
  for (const m of S.data.matches) {
    if (m.map !== S.map) continue;
    if (!stageOn(m.stage_tag)) continue;
    if (S.region !== 'all' && m.region !== S.region) continue;
    const ring = levelRing(m);
    if (!ring || typeof ring.x !== 'number' || typeof ring.y !== 'number') continue;
    if (S.box && !inBox(ring.x, ring.y, S.box)) continue;
    const fin = m.rings[m.rings.length - 1];
    /* last ring that still has a real radius — R6 is a collapse point */
    let areaRing = ring;
    for (let i = m.rings.length - 1; i >= 0; i--) {
      if (m.rings[i].r > 0.5) { areaRing = m.rings[i]; break; }
    }
    out.push({ x: ring.x, y: ring.y, r: typeof ring.r === 'number' ? ring.r : 0,
               ring, fin, m, areaRing, areaR: areaRing.r });
  }
  out.sort((a, b) => b.r - a.r);
  return out;
}

function isBackMode() {
  return isFinalLevel() && !!S.lock && !!S.backLevel;
}

function visiblePoints() {
  if (isBackMode()) return S.backPts;
  if (!S.lock) return S.pts;
  return S.pts.filter(p => p.ring.poi_id === S.lock.id);
}

function buildBackPts(lockPts, lvl) {
  const out = [];
  for (const p of lockPts) {
    const r = p.m.rings.find(z => z.l === lvl);
    if (!r || typeof r.x !== 'number' || typeof r.y !== 'number') continue;
    out.push({ x: r.x, y: r.y, r: typeof r.r === 'number' ? r.r : 0,
               ring: r, fin: p.fin, m: p.m, areaRing: r, areaR: r.r });
  }
  out.sort((a, b) => b.r - a.r);
  return out;
}

function buildPOIAgg(pts) {
  const byKey = new Map();
  for (const p of pts) {
    const key = p.ring.poi_id != null ? 'id' + p.ring.poi_id : 'nm' + (p.ring.poi || '?');
    let it = byKey.get(key);
    if (!it) {
      it = {
        id: p.ring.poi_id,                 // <- needed by the hover highlight
        zh: p.ring.poi_zh || p.ring.poi || '',
        en: p.ring.poi || '',
        n: 0, matches: new Set(), sx: 0, sy: 0,
      };
      byKey.set(key, it);
    }
    it.n++;
    it.matches.add(p.m.id);
    it.sx += p.x; it.sy += p.y;
  }
  const total = new Set(pts.map(p => p.m.id)).size;
  const arr = [...byKey.values()];
  for (const it of arr) {
    it.count = it.matches.size;
    it.share = total ? it.count / total : 0;
    it.label = I18N.isZh ? (it.zh || it.en) : (it.en || it.zh);
    it.x = it.n ? it.sx / it.n : 0;
    it.y = it.n ? it.sy / it.n : 0;
  }
  const loc = I18N.isZh ? 'zh' : 'en';
  arr.sort((a, b) => b.count - a.count || String(a[loc]).localeCompare(String(b[loc])));
  return arr;
}

/* conditional aggregation: forward (early -> final) or reverse (final -> early) */
function buildCondAgg(pts, useRingField) {
  const by = new Map();
  for (const p of pts) {
    const f = useRingField ? p.ring : p.fin;
    if (!f) continue;
    const k = f.poi_id != null ? 'id' + f.poi_id : 'nm' + (f.poi || '?');
    let it = by.get(k);
    if (!it) {
      it = { id: f.poi_id, zh: f.poi_zh || f.poi || '', en: f.poi || '',
             n: 0, sx: 0, sy: 0, matches: [] };
      by.set(k, it);
    }
    it.n++; it.sx += f.x; it.sy += f.y;
    it.matches.push(p.m);
  }
  const total = pts.length || 1;
  const arr = [...by.values()];
  for (const it of arr) {
    it.share = it.n / total;
    it.label = I18N.isZh ? (it.zh || it.en) : (it.en || it.zh);
    it.x = it.sx / it.n; it.y = it.sy / it.n;
  }
  arr.sort((a, b) => b.n - a.n);
  return arr;
}

/* -------------------------------------------------------------- refresh -- */
function refresh() {
  S.pts = basePoints();
  const hasSel = !!(S.lock || S.box);
  S.lockPts = hasSel
    ? S.pts.filter(p => !S.lock || p.ring.poi_id === S.lock.id)
    : [];
  if (!isFinalLevel() || !S.lock) S.backLevel = null;
  S.backPts = isBackMode() ? buildBackPts(S.lockPts, S.backLevel) : [];
  S.condAgg = isBackMode()
    ? buildCondAgg(S.backPts, true)
    : (hasSel && !isFinalLevel() ? buildCondAgg(S.lockPts, false) : []);
  S.poiAgg = buildPOIAgg(S.pts);
  buildRep();
  S.hover = null;
  hideTip();
  dens.key = '';
  renderStats();
  renderConditional();
  renderPOIList();
  renderLegend();
  renderScaleCard();
  renderLockBar();
  updatePOINote();
  const vis = visiblePoints();
  $('emptyov').classList.toggle('show', vis.length === 0);
  if (!vis.length) {
    $('emptyA').textContent = I18N.t('ov.emptyA');
    $('emptyB').textContent = I18N.t('ov.emptyB');
  }
}

function updatePOINote() {
  const have = new Set(visiblePoints().map(p => p.m.id)).size;
  const total = S.pts.length;
  $('poiNote').textContent = I18N.t('ov.note', {
    ring: isFinalLevel() ? I18N.t('ov.level.final') : I18N.ringName(S.level),
    a: have, b: total,
  });
}

function renderStats() {
  const pts = visiblePoints();
  const total = new Set(pts.map(p => p.m.id)).size;
  const scope = S.pts.length;
  const poiCount = new Set(pts.map(p => p.ring.poi_id)).size;
  const agg = (S.lock && !isFinalLevel()) ? S.condAgg
            : (isBackMode() ? S.condAgg : buildPOIAgg(S.pts));
  const top = agg[0];
  const maxShare = top ? top.share : 0;
  const cover = scope ? Math.round(total / scope * 100) : 0;

  const card = (k, v, s, wide) => `
    <div class="card${wide ? ' wide' : ''}">
      <div class="k">${esc(k)}</div>
      <div class="v">${v}</div>
      ${s ? `<div class="s">${esc(s)}</div>` : ''}
    </div>`;

  const top3Src = S.poiAgg.slice(0, 3);
  const top3 = top3Src.map((it, i) => {
    const active = S.lock && S.lock.id === it.id ? ' on' : '';
    return `<button type="button" class="it${active}" data-pid="${it.id}">
      <div class="r">#${i + 1}</div>
      <div class="nm" title="${esc(it.zh)} ${esc(it.en)}">${esc(it.label)}</div>
      <div class="sd">${esc(I18N.t('ov.count', { n: it.count || it.n, p: (it.share * 100).toFixed(0) }))}</div>
    </button>`;
  }).join('');

  $('stats').innerHTML =
    card(I18N.t('ov.stat.matches'), total + '<small>' + (I18N.isZh ? '场' : '') + '</small>',
      scope && total !== scope
        ? I18N.t('ov.stat.matchesS2', { p: cover, n: scope })
        : (isFinalLevel() ? I18N.t('ov.stat.finalS') : I18N.t('ov.stat.matchesS'))) +
    ((S.lock || S.box) && S.condAgg.length
      ? card(I18N.t('ov.stat.dest'), S.condAgg.length + '<small>' + (I18N.isZh ? '个' : '') + '</small>',
             I18N.t('ov.tip.matches', { n: total }))
      : card(I18N.t('ov.stat.cover'), poiCount + '<small>' + (I18N.isZh ? '个' : '') + '</small>',
             poiCount ? I18N.t('ov.stat.coverS', { n: (pts.length / poiCount).toFixed(1) }) : '—')) +
    card(I18N.t('ov.stat.max'), (maxShare * 100).toFixed(0) + '<small>%</small>',
      top ? top.label : '—') +
    (top3 ? `<div class="card wide">
        <div class="k">${esc(I18N.t('ov.stat.top3'))}</div>
        <div class="top3">${top3}</div>
      </div>` : '');

  for (const btn of $('stats').querySelectorAll('.top3 .it')) {
    btn.onclick = () => {
      const pid = isNaN(+btn.dataset.pid) ? btn.dataset.pid : +btn.dataset.pid;
      const it = S.poiAgg.find(x => x.id === pid);
      if (!it) return;
      const same = S.lock && S.lock.id === it.id;
      S.lock = same ? null : { id: it.id, zh: it.zh, en: it.en };
      S.backLevel = null;
      S.condSel = null;
      refresh();
    };
  }
}

function renderPOIList() {
  const el = $('poiList');
  if (!S.poiAgg.length) {
    el.innerHTML = `<div class="empty">${esc(I18N.t('ov.emptyA'))}</div>`;
    return;
  }
  const maxC = S.poiAgg[0].count || 1;
  el.innerHTML = S.poiAgg.map((it, i) => {
    const main = it.label;
    const alt = I18N.isZh && it.en && it.en !== it.zh ? `<span class="en">${esc(it.en)}</span>` : '';
    const locked = S.lock && S.lock.id === it.id ? ' locked' : '';
    return `<div class="pr${locked}" data-idx="${i}">
      <div class="rk">${i + 1}</div>
      <div class="nm"><span class="zh">${esc(main)}</span>${alt}
        <div class="bar"><i style="width:${(it.count / maxC * 100).toFixed(1)}%"></i></div></div>
      <div class="cnt">${it.count}</div>
      <div class="pct">${(it.share * 100).toFixed(0)}%</div>
    </div>`;
  }).join('');

  for (const row of el.children) {
    const idx = +row.dataset.idx;
    const it = S.poiAgg[idx];
    row.onmouseenter = () => { S.poiHover = it; highlightPoi(idx, true); };
    row.onmouseleave = () => { S.poiHover = null; highlightPoi(idx, false); };
    row.onclick = () => {
      const same = S.lock && S.lock.id === it.id;
      S.lock = same ? null : { id: it.id, zh: it.zh, en: it.en };
      S.backLevel = null;
      S.condSel = null;
      refresh();
    };
  }
}

function highlightPoi(idx, on) {
  const rows = $('poiList').children;
  for (let i = 0; i < rows.length; i++) {
    if (rows[i].classList.contains('locked')) continue;
    rows[i].classList.toggle('on', on && i === idx);
  }
}

function renderConditional() {
  const sec = $('condSec');
  const seg = $('backSeg');
  const titleEl = $('condTitle');
  const reversePanel = isFinalLevel() && !!S.lock;

  if (!reversePanel && (!(S.lock || S.box) || isFinalLevel())) {
    sec.hidden = true;
    if (seg) seg.hidden = true;
    return;
  }
  sec.hidden = false;

  const poi = S.lock
    ? (I18N.isZh ? (S.lock.zh || S.lock.en) : (S.lock.en || S.lock.zh))
    : '';

  if (reversePanel) {
    if (titleEl) titleEl.textContent = I18N.t('ov.back.title');
    $('condNote').textContent = I18N.t('ov.tip.matches', { n: S.lockPts.length });
    if (seg) {
      seg.hidden = false;
      const opts = [
        [null, I18N.t('ov.back.final')],
        [1, I18N.t('ov.back.r', { l: 1 })],
        [2, I18N.t('ov.back.r', { l: 2 })],
        [3, I18N.t('ov.back.r', { l: 3 })],
      ];
      seg.innerHTML = opts.map(([lv, lab]) =>
        `<button type="button" class="${S.backLevel === lv ? 'on' : ''}" data-bl="${lv == null ? '' : lv}">${esc(lab)}</button>`
      ).join('');
      for (const b of seg.children) {
        b.onclick = () => {
          const v = b.dataset.bl ? +b.dataset.bl : null;
          if (S.backLevel === v) return;
          S.backLevel = v;
          S.condSel = null;
          refresh();
        };
      }
    }
    if (!S.backLevel) {
      $('condSub').textContent = I18N.t('ov.back.subFinal', { poi, n: S.lockPts.length });
      $('condList').innerHTML = '';
      return;
    }
    $('condSub').textContent = I18N.t('ov.back.sub', { poi, lvl: S.backLevel, n: S.backPts.length });
  } else {
    if (titleEl) titleEl.textContent = I18N.t('ov.cond.title');
    if (seg) seg.hidden = true;
    $('condNote').textContent = I18N.t('ov.tip.matches', { n: S.lockPts.length });
    $('condSub').textContent = !S.lockPts.length
      ? I18N.t('ov.cond.empty')
      : (S.lock
          ? I18N.t('ov.cond.sub', { lvl: S.level, poi, n: S.lockPts.length })
          : I18N.t('ov.cond.subBox', { lvl: S.level, n: S.lockPts.length }));
  }

  const el = $('condList');
  if (!S.condAgg.length) { el.innerHTML = ''; return; }

  el.innerHTML = S.condAgg.slice(0, 8).map((it, i) => {
    const on = S.condSel === it.id ? ' on' : '';
    const rows = (S.condSel === it.id)
      ? `<div class="cmatches">${it.matches.slice(0, 8).map(m => {
          const fin = m.rings[m.rings.length - 1];
          return `<div class="cmrow" data-id="${m.id}">
            <b>${esc(m.date || '—')}</b>
            <span>${esc(I18N.regionName(m.region))}</span>
            <span>${esc(m.winner || '—')}</span>
            <span class="p">${esc(I18N.ringPoi(fin))}</span>
          </div>`;
        }).join('')}</div>`
      : '';
    return `<div class="crow${on}" data-cid="${it.id}" data-idx="${i}">
        <div class="rk">${i + 1}</div>
        <div class="nm"><span class="n1">${esc(it.label)}</span>
          <div class="bar"><i style="width:${(it.share * 100).toFixed(1)}%"></i></div></div>
        <div class="cnt">${it.n}</div>
        <div class="pct">${(it.share * 100).toFixed(0)}%</div>
      </div>${rows}`;
  }).join('');

  for (const row of el.querySelectorAll('.crow')) {
    row.onclick = e => {
      if (e.target.closest('.cmrow')) return;
      const cid = row.dataset.cid;
      const val = isNaN(+cid) ? cid : +cid;
      S.condSel = S.condSel === val ? null : val;
      renderConditional();
    };
  }
  for (const mr of el.querySelectorAll('.cmrow')) {
    mr.onclick = e => {
      e.stopPropagation();
      const m = S.data.matches.find(x => x.id === mr.dataset.id);
      if (m) openReplay(m);
    };
  }
}

function renderLegend() {
  const total = visiblePoints().length;
  const lvl = isBackMode()
    ? I18N.ringName(S.backLevel)
    : (isFinalLevel() ? I18N.t('ov.level.final') : I18N.ringName(S.level));
  $('legend').innerHTML = `
    <div class="lh"><i style="background:#ff6b35"></i>${esc(I18N.t('ov.legendLanding', { ring: lvl }))}</div>
    <div class="ls">${I18N.t('ov.legendSum', { n: total })}</div>`;
}

function fmtR(v) {
  if (v >= 1000) return (v / 1000).toFixed(2) + 'k';
  if (v >= 10) return v.toFixed(0);
  return v.toFixed(1);
}

/* 6-ring real-scale card: nested circles scaled to R1 */
function renderScaleCard() {
  const svg = $('scSvg');
  const r1 = S.radii[1] || 5000;
  const C = 60, R = 50;
  let s = '';
  const levels = [1, 2, 3, 4, 5];
  for (const l of levels) {
    const rr = S.radii[l];
    if (!rr) continue;
    const px = Math.max(1.2, R * rr / r1);
    s += `<circle cx="${C}" cy="${C}" r="${px.toFixed(2)}" fill="${RING_COLORS[l - 1]}"
            fill-opacity="0.07" stroke="${RING_COLORS[l - 1]}" stroke-opacity="0.85"
            stroke-width="1.1"/>`;
  }
  s += `<circle cx="${C}" cy="${C}" r="1.8" fill="${RING_COLORS[5]}" fill-opacity="0.95"/>`;
  s += `<circle cx="${C}" cy="${C}" r="0.8" fill="#fff" fill-opacity="0.9"/>`;
  svg.innerHTML = s;
  const nums = levels.map(l => `${l}:${S.radii[l] ? fmtR(S.radii[l]) : '—'}`).join('  ');
  $('scaleCard').title = nums;
}

function renderLockBar() {
  const el = $('lockBar');
  const bits = [];
  if (S.lock) {
    const name = I18N.isZh ? (S.lock.zh || S.lock.en) : (S.lock.en || S.lock.zh);
    const lvl = isFinalLevel() ? I18N.t('ov.level.final') : I18N.ringName(S.level);
    const backTag = isBackMode() ? ` → ${esc(I18N.ringName(S.backLevel))}` : '';
    bits.push(`${I18N.t('ov.lock')} <b>${esc(lvl)} · ${esc(name)}${backTag}</b>` +
              ` <span style="color:var(--dim)">${I18N.t('ov.tip.matches', { n: S.lockPts.length })}</span>`);
  }
  if (S.box) {
    bits.push(`${I18N.t('ov.box.label')} <span style="color:var(--dim)">${I18N.t('ov.tip.matches', { n: S.pts.length })}</span>`);
  }
  if (!bits.length) { el.classList.remove('show'); el.innerHTML = ''; return; }
  el.innerHTML = bits.join(' &nbsp;|&nbsp; ') +
    ` <button class="lb-x" id="lbClear">${esc(I18N.t('ov.lock.clear'))}</button>`;
  el.classList.add('show');
  $('lbClear').onclick = () => { S.lock = null; S.backLevel = null; S.box = null; S.condSel = null; refresh(); };
}

/* ---------------------------------------------------------- heat layer --- */
const dens = { cv: null, ctx: null, key: '', empty: false, ox: 0, oy: 0, scale: 0 };

function densSig(pts, scale) {
  return pts.length + '|' + scale.toFixed(5) + '|' + String(S.level) + '|' + String(S.backLevel || '') + '|' + S.map + '|' +
    S.region + '|' + (S.stages ? [...S.stages].sort().join(',') : 'all') + '|'
    + (S.lock ? S.lock.id : '-') + '|' + (S.box ? 'b' : '-');
}

function densityLayer(pts, w, h, scale, ox, oy) {
  const DS = 0.5;
  const dw = Math.max(1, Math.round(w * DS));
  const dh = Math.max(1, Math.round(h * DS));
  if (!dens.cv) {
    dens.cv = document.createElement('canvas');
    dens.ctx = dens.cv.getContext('2d', { willReadFrequently: true });
  }
  if (dens.cv.width !== dw || dens.cv.height !== dh) {
    dens.cv.width = dw; dens.cv.height = dh; dens.key = '';
  }
  const sig = densSig(pts, scale);
  if (S.drag && dens.key === sig && dens.scale === scale) return dens;
  dens.key = sig;
  dens.scale = scale;
  dens.ox = ox; dens.oy = oy;

  const c = dens.ctx;
  c.setTransform(1, 0, 0, 1, 0, 0);
  c.globalCompositeOperation = 'source-over';
  c.globalAlpha = 1;
  c.fillStyle = '#000';
  c.fillRect(0, 0, dw, dh);

  const n = Math.max(1, pts.length);
  const a = clamp(1.8 / n, 0.012, 0.36);
  const s2 = scale * DS;
  for (const p of pts) {
    const x = (ox + p.x * scale) * DS;
    const y = (oy + p.y * scale) * DS;
    const effR = (isFinalLevel() && !isBackMode()) ? 120 : p.r;
    const rad = Math.max(effR * s2, 1.2);
    const g = c.createRadialGradient(x, y, 0, x, y, rad);
    g.addColorStop(0, `rgba(255,255,255,${a})`);
    g.addColorStop(0.45, `rgba(255,255,255,${a * 0.62})`);
    g.addColorStop(1, 'rgba(255,255,255,0)');
    c.fillStyle = g;
    c.beginPath();
    c.arc(x, y, rad, 0, Math.PI * 2);
    c.fill();
  }

  const img = c.getImageData(0, 0, dw, dh);
  const d = img.data;
  let maxV = 0;
  for (let i = 0; i < d.length; i += 4) if (d[i] > maxV) maxV = d[i];
  if (maxV < 2) { dens.empty = true; return dens; }
  const inv = 1 / maxV;
  for (let i = 0; i < d.length; i += 4) {
    let v = d[i] * inv;
    if (v < 0.30) { d[i + 3] = 0; continue; }
    v = (v - 0.30) / 0.70;
    const t = Math.pow(v, 1.35);
    d[i] = 255;
    d[i + 1] = Math.round(96 + 128 * t);
    d[i + 2] = Math.round(48 + 74 * t);
    d[i + 3] = Math.round(255 * t * 0.72);
  }
  dens.empty = false;
  c.putImageData(img, 0, 0);
  return dens;
}

/* -------------------------------------------------------------- render --- */
function loop() { draw(); requestAnimationFrame(loop); }

function draw() {
  const cv = $('cv'), ctx = cv.getContext('2d');
  if (!S.cw) return;
  ctx.setTransform(S.dpr, 0, 0, S.dpr, 0, 0);
  ctx.globalCompositeOperation = 'source-over';
  ctx.globalAlpha = 1;
  ctx.clearRect(0, 0, S.cw, S.ch);
  ctx.fillStyle = '#05060a';
  ctx.fillRect(0, 0, S.cw, S.ch);

  const { scale, ox, oy } = S.view;
  const side = W * scale;

  if (S.imgReady && S.img) {
    ctx.imageSmoothingEnabled = true;
    ctx.imageSmoothingQuality = 'high';
    ctx.drawImage(S.img, ox, oy, side, side);
  } else {
    ctx.fillStyle = '#12151d';
    ctx.fillRect(ox, oy, side, side);
  }
  ctx.strokeStyle = 'rgba(255,255,255,.10)';
  ctx.lineWidth = 1;
  ctx.strokeRect(ox + .5, oy + .5, side, side);

  const pts = visiblePoints();
  const reserved = [];
  reserveOverlays(cv, reserved);

  if (S.layers.poly) drawPOIPolys(ctx);

  if (S.mode === 'heat' && pts.length) {
    const lay = densityLayer(pts, S.cw, S.ch, scale, ox, oy);
    if (!lay.empty) {
      /* layer was rasterised at dens.ox/dens.oy in SCREEN pixels: a view
         offset change is a pure screen translation, hence (ox - dens.ox). */
      const dx = ox - dens.ox;
      const dy = oy - dens.oy;
      ctx.globalCompositeOperation = 'screen';
      ctx.drawImage(lay.cv, 0, 0, lay.cv.width, lay.cv.height, dx, dy, S.cw, S.ch);
      ctx.globalCompositeOperation = 'source-over';
    }
  }

  if (S.mode === 'rings' && pts.length) drawRings(ctx, pts);
  /* the rep-ring pill claims its slot first: it is the headline of a locked
     view, so the hotspot pills and the POI names have to move around it */
  if (S.layers.rep && S.rep && !S.replay) layoutRepLabel(ctx, reserved);
  if (S.lock && !S.replay && ((!isFinalLevel() && S.lockPts.length) || (isBackMode() && S.backPts.length))) drawFlow(ctx, reserved);
  if (S.mode !== 'rings' && pts.length) drawDots(ctx, pts);

  /* the representative ring goes on last, above the dot cloud: its outline has
     to stay continuous and its label must not be buried by landing dots */
  if (S.layers.rep && S.rep && !S.replay) drawRep(ctx, reserved);

  if (S.replay) drawReplay(ctx);

  if (S.hover) drawHover(ctx, S.hover);

  if (S.layers.poi) drawPOILabels(ctx, reserved);

  if (S.boxDrag) drawRubber(ctx);

  drawScaleBar(ctx);
}

/* 智能圈环：no lock -> ultra-faint hairline cloud; lock -> only that POI lit */
/* smart rings: no lock -> ultra-faint hairline cloud; lock -> only that POI lit */
function drawRings(ctx, pts) {
  const reps = S.sample ? sampleReps(pts, 8) : null;
  const set = reps || pts;

  /* local density -> per-ring alpha. Sparse rings fade to a ghost, dense
     clusters read as a contour. This is what keeps the "all rings" view from
     turning into a white spider web. */
  const G = 28;
  const counts = new Map();
  let maxC = 1;
  for (const p of pts) {
    const k = (Math.min(G - 1, Math.floor(p.y / W * G)) * G +
               Math.min(G - 1, Math.floor(p.x / W * G)));
    const v = (counts.get(k) || 0) + 1;
    counts.set(k, v);
    if (v > maxC) maxC = v;
  }
  const densAt = p => counts.get(
    Math.min(G - 1, Math.floor(p.y / W * G)) * G +
    Math.min(G - 1, Math.floor(p.x / W * G))) || 1;

  if (reps) {
    for (const r of reps) {
      if (!r) continue;
      const a = toScreen(r.x, r.y);
      const b = toScreen(r.fin.x, r.fin.y);
      Stroke.seg(ctx, a, b, { color: 'rgba(255,176,132,.62)', width: 1.1,
                              dash: [4, 4], halo: false });
    }
  }

  for (const p of set) {
    const locked = S.lock && p.ring.poi_id === S.lock.id;
    const w = Math.min(1, densAt(p) / Math.max(2, maxC * 0.75));
    const alpha = S.lock ? (locked ? 0.90 : 0.015)
                         : (S.sample ? 0.42 : 0.05 + 0.17 * w);
    const rr = isFinalLevel() ? p.areaR : p.r;
    const rad = Math.max(rr * S.view.scale, 0.5);
    if (rad > 4000) continue;
    const s = toScreen(p.x, p.y);
    /* Only the locked POI and the 8 sample routes get the dark casing; the
       "all rings" cloud is thousands of 0.05-alpha circles and a casing on
       every one of them would smear the map into a black blob. */
    if (locked || S.sample) {
      Stroke.circle(ctx, s.x, s.y, rad,
        { color: 'rgba(255,170,120,' + alpha + ')',
          width: locked ? 2.8 : 2.4, halo: true });
      Stroke.dot(ctx, s.x, s.y, 2.2,
        'rgba(255,190,150,' + Math.min(0.95, alpha * 1.05) + ')', 1.2);
    } else {
      ctx.beginPath();
      ctx.arc(s.x, s.y, rad, 0, Math.PI * 2);
      ctx.strokeStyle = 'rgba(255,170,120,' + alpha + ')';
      ctx.lineWidth = 0.9;
      ctx.stroke();
    }
  }

  if (reps) {
    for (const p of reps) {
      if (!p) continue;
      const a = toScreen(p.fin.x, p.fin.y);
      Stroke.dot(ctx, a.x, a.y, 3.0, '#ff6b35', 1.6);
    }
  }
}

/* k-means on current-level centres -> k representative matches */
function sampleReps(pts, k) {
  if (pts.length <= k) return pts.slice();
  let cent = [];
  for (let i = 0; i < k; i++) cent.push({ x: pts[Math.floor(i * pts.length / k)].x,
                                          y: pts[Math.floor(i * pts.length / k)].y });
  let assign = new Array(pts.length).fill(0);
  for (let it = 0; it < 10; it++) {
    let moved = false;
    for (let i = 0; i < pts.length; i++) {
      let best = 0, bd = Infinity;
      for (let c = 0; c < k; c++) {
        const d = (pts[i].x - cent[c].x) ** 2 + (pts[i].y - cent[c].y) ** 2;
        if (d < bd) { bd = d; best = c; }
      }
      if (assign[i] !== best) { assign[i] = best; moved = true; }
    }
    const sum = cent.map(() => ({ x: 0, y: 0, n: 0 }));
    for (let i = 0; i < pts.length; i++) {
      const c = assign[i];
      sum[c].x += pts[i].x; sum[c].y += pts[i].y; sum[c].n++;
    }
    for (let c = 0; c < k; c++) {
      if (sum[c].n) { cent[c].x = sum[c].x / sum[c].n; cent[c].y = sum[c].y / sum[c].n; }
    }
    if (!moved && it > 2) break;
  }
  // representative = member closest to its centroid
  const best = new Array(k).fill(null);
  const bd = new Array(k).fill(Infinity);
  for (let i = 0; i < pts.length; i++) {
    const c = assign[i];
    const d = (pts[i].x - cent[c].x) ** 2 + (pts[i].y - cent[c].y) ** 2;
    if (d < bd[c]) { bd[c] = d; best[c] = pts[i]; }
  }
  return best.filter(Boolean);
}

/* 前圈 → 尾圈：every locked game's pull, plus the final-zone hotspots */
/* previous ring -> final ring: every locked game's pull, plus the final hotspots */
function drawFlow(ctx, reserved) {
  const srcPts = isBackMode() ? S.backPts : S.lockPts;
  for (const p of srcPts) {
    const a = toScreen(p.x, p.y);
    const b = toScreen(p.fin.x, p.fin.y);
    const len = Math.hypot(b.x - a.x, b.y - a.y);
    if (len < 2) continue;
    Stroke.seg(ctx, a, b, { color: isBackMode() ? 'rgba(78,168,255,.52)' : 'rgba(255,166,116,.55)', width: 1.8, halo: 0.45 });
    Stroke.dot(ctx, b.x, b.y, 2.4, isBackMode() ? '#ff6b35' : 'rgba(255,140,84,.85)', 1.4);
  }

  /* hotspot halos at the mean position of each destination / source POI */
  const top = S.condAgg.slice(0, 5);
  top.forEach(it => {
    const s = toScreen(it.x, it.y);
    const rr = 10 + it.share * 70;
    const g = ctx.createRadialGradient(s.x, s.y, 0, s.x, s.y, rr);
    g.addColorStop(0, isBackMode() ? 'rgba(78,168,255,.45)' : 'rgba(255,107,53,.50)');
    g.addColorStop(0.55, isBackMode() ? 'rgba(78,168,255,.16)' : 'rgba(255,107,53,.18)');
    g.addColorStop(1, 'rgba(255,107,53,0)');
    ctx.beginPath(); ctx.arc(s.x, s.y, rr, 0, Math.PI * 2);
    ctx.fillStyle = g; ctx.fill();
    Stroke.dot(ctx, s.x, s.y, 3.0, isBackMode() ? '#8ecaff' : '#ffb08a', 1.5);

    if (it.share < 0.06) return;
    const txt = it.label + ' ' + (it.share * 100).toFixed(0) + '%';
    ctx.font = '600 12px Inter,system-ui,sans-serif';
    const w = ctx.measureText(txt).width;
    const box = { x: s.x - w / 2 - 6, y: s.y + rr * 0.45 + 6, w: w + 12, h: 19 };
    for (let g2 = 0; g2 < 4 && reserved.some(o => overlap(o, box)); g2++) box.y += 21;
    reserved.push(box);
    ctx.fillStyle = 'rgba(12,14,20,.90)';
    roundRect(ctx, box.x, box.y, box.w, box.h, 4); ctx.fill();
    ctx.strokeStyle = isBackMode() ? 'rgba(78,168,255,.65)' : 'rgba(255,107,53,.65)'; ctx.lineWidth = 1;
    roundRect(ctx, box.x, box.y, box.w, box.h, 4); ctx.stroke();
    ctx.fillStyle = isBackMode() ? '#d7ecff' : '#ffd9c7';
    ctx.fillText(txt, box.x + 6, box.y + 13);
  });
}

function drawDots(ctx, pts) {
  const poiHi = S.poiHover;
  for (const p of pts) {
    const s = toScreen(p.x, p.y);
    if (s.x < -20 || s.x > S.cw + 20 || s.y < -20 || s.y > S.ch + 20) continue;
    const isHi = poiHi && p.ring.poi_id === poiHi.id;
    const isLock = S.lock && p.ring.poi_id === S.lock.id;
    const dim = (S.lock && !isLock) || !!S.replay;
    const gr = isHi ? 13 : 8;
    /* the glow stays a gradient: it is not a line, a casing would kill it */
    const g = ctx.createRadialGradient(s.x, s.y, 0, s.x, s.y, gr);
    g.addColorStop(0, isHi ? 'rgba(120,190,255,.75)'
                    : isLock ? 'rgba(255,150,90,.80)'
                    : dim ? 'rgba(255,107,53,.14)' : 'rgba(255,107,53,.38)');
    g.addColorStop(1, 'rgba(255,107,53,0)');
    ctx.fillStyle = g;
    ctx.beginPath(); ctx.arc(s.x, s.y, gr, 0, Math.PI * 2); ctx.fill();

    const core = isHi ? 4.2 : (isLock ? 4 : 2.8);
    const col = isHi ? '#8ecaff' : isLock ? '#ffb08a'
              : dim ? 'rgba(255,138,92,.35)' : '#ff8a5c';
    if (dim) {
      /* faded dots keep the ghost look; a dark rim would re-light them */
      ctx.beginPath();
      ctx.arc(s.x, s.y, core, 0, Math.PI * 2);
      ctx.fillStyle = col; ctx.fill();
      ctx.strokeStyle = 'rgba(255,225,210,.32)'; ctx.lineWidth = 1;
      ctx.stroke();
    } else {
      Stroke.dot(ctx, s.x, s.y, core, col, isHi ? 1.8 : 1.4);
      if (isHi) {
        ctx.beginPath();
        ctx.arc(s.x, s.y, core + 3.4, 0, Math.PI * 2);
        ctx.strokeStyle = 'rgba(255,255,255,.9)'; ctx.lineWidth = 1;
        ctx.stroke();
      }
    }
  }
}

function drawHover(ctx, p) {
  const s = toScreen(p.x, p.y);
  Stroke.circle(ctx, s.x, s.y, 9, { color: '#4ea8ff', width: 1.6, halo: true });
  if (p.r > 0.5) {
    Stroke.circle(ctx, s.x, s.y, Math.max(p.r * S.view.scale, 1),
      { color: 'rgba(78,168,255,.75)', width: 1, dash: [5, 4], halo: true });
  }
  Stroke.dot(ctx, s.x, s.y, 2.6, '#8ecaff', 1.4);
}
/* one match, R1..R6 nesting + the smooth shrink animation */
function drawReplay(ctx) {
  const rings = S.replay.rings;
  const boxes = [];
  const scale = S.view.scale;
  const scr = rings.map(r => toScreen(r.x, r.y));
  const radOf = r => Math.max(r.r * scale, r.l >= 6 ? 3 : 1);

  const hasSubset = S.replayAnim == null && S.replayLevels.size > 0;
  const pathPts = hasSubset
    ? rings.map((r, i) => S.replayLevels.has(r.l) ? scr[i] : null).filter(Boolean)
    : scr;
  if (pathPts.length > 1) {
    Stroke.path(ctx, pathPts.map(p => [p.x, p.y]),
      { color: 'rgba(255,255,255,.42)', width: 1.4, dash: [4, 4], halo: false });
  }

  /* ---- animated frame: one interpolated ring, passed rings faint ------- */
  if (S.replayAnim != null) {
    const cur = Stroke.interpRings(rings, S.replayAnim);
    if (!cur) return;
    for (let i = 0; i <= cur.i; i++) {
      const c = RING_COLORS[i % 6];
      Stroke.circle(ctx, scr[i].x, scr[i].y, radOf(rings[i]),
        { color: hexA(c, .26), width: 1.2, halo: false });
      Stroke.dot(ctx, scr[i].x, scr[i].y, 1.9, hexA(c, .75), 1.1);
    }
    for (let i = cur.j + 1; i < rings.length; i++) {
      const c = RING_COLORS[i % 6];
      Stroke.circle(ctx, scr[i].x, scr[i].y, radOf(rings[i]),
        { color: hexA(c, .10), width: 1, halo: false });
    }
    const ci = cur.f < 1 ? cur.i : cur.j;
    const col = RING_COLORS[ci % 6];
    const c = toScreen(cur.x, cur.y);
    const crad = Math.max(cur.r * scale, cur.l >= 6 ? 3 : 1.2);
    if (cur.r > 0.5) {
      ctx.beginPath(); ctx.arc(c.x, c.y, crad, 0, Math.PI * 2);
      ctx.fillStyle = hexA(col, .10); ctx.fill();
    }
    Stroke.circle(ctx, c.x, c.y, crad, { color: col, width: 3.0, halo: true });
    Stroke.dot(ctx, c.x, c.y, 3.6, col, 1.8);
    replayLabel(ctx, boxes, c, col, cur.l, cur.r);
    return;
  }

  /* ---- static: all rings by default, or only the multi-selected set ---- */
  rings.forEach((r, i) => {
    if (S.replayLevels.size > 0 && !S.replayLevels.has(r.l)) return;
    const p = scr[i];
    const col = RING_COLORS[i % 6];
    const rad = radOf(r);
    if (r.r > 0.5) {
      ctx.beginPath(); ctx.arc(p.x, p.y, rad, 0, Math.PI * 2);
      ctx.fillStyle = hexA(col, .07); ctx.fill();
    }
    Stroke.circle(ctx, p.x, p.y, rad, { color: col, width: 3.0, halo: true });
    Stroke.dot(ctx, p.x, p.y, 3.6, col, 1.8);
    replayLabel(ctx, boxes, p, col, r.l, r.r);
  });
}

/* ring label with the real radius; language-neutral (no hard-coded CJK) */
function replayLabel(ctx, boxes, p, col, l, r) {
  const txt = 'R' + l;
  ctx.font = '600 12px Inter,system-ui,sans-serif';
  const w = ctx.measureText(txt).width;
  let box = null;
  for (const dy of [-6, 10, 26, -22, 42]) {
    const b = { x: p.x + 7, y: p.y + dy - 12, w: w + 6, h: 17 };
    if (!boxes.some(o => overlap(o, b))) { box = b; break; }
  }
  if (!box) box = { x: p.x + 7, y: p.y - 18, w: w + 6, h: 17 };
  boxes.push(box);
  ctx.fillStyle = 'rgba(8,10,14,.78)';
  roundRect(ctx, box.x - 2, box.y, box.w, box.h, 3); ctx.fill();
  ctx.fillStyle = col;
  ctx.fillText(txt, box.x + 1, box.y + 13);
}

function drawPOIPolys(ctx) {
  const map = S.data.maps[S.map];
  if (!map) return;
  for (const p of map.pois) {
    if (!p.polygon || p.polygon.length < 3) continue;
    ctx.beginPath();
    const f = toScreen(p.polygon[0][0], p.polygon[0][1]);
    ctx.moveTo(f.x, f.y);
    for (let i = 1; i < p.polygon.length; i++) {
      const s = toScreen(p.polygon[i][0], p.polygon[i][1]);
      ctx.lineTo(s.x, s.y);
    }
    ctx.closePath();
    ctx.fillStyle = 'rgba(120,150,200,.055)';
    ctx.fill();
    ctx.strokeStyle = 'rgba(140,170,220,.18)';
    ctx.lineWidth = 1;
    ctx.stroke();
  }
}

/* POI labels with greedy de-collision (same behaviour as the scout page) */
/* floating DOM panels sit on top of the canvas — labels must not slide under */
function reserveOverlays(cv, reserved) {
  const c = cv.getBoundingClientRect();
  for (const id of ['legend', 'scaleCard', 'lockBar']) {
    const el = $(id);
    if (!el || el.offsetParent === null) continue;
    const r = el.getBoundingClientRect();
    if (!r.width || !r.height) continue;
    reserved.push({ x: r.left - c.left - 4, y: r.top - c.top - 4,
                    w: r.width + 8, h: r.height + 8 });
  }
}

function drawPOILabels(ctx, reserved) {
  const map = S.data.maps[S.map];
  if (!map) return;
  const scale = S.view.scale;
  const show = scale > 0.030;
  ctx.font = '600 11px Inter,system-ui,sans-serif';
  const boxes = reserved;
  for (const p of map.pois) {
    const sp = toScreen(p.x, p.y);
    if (sp.x < -60 || sp.x > S.cw + 60 || sp.y < -40 || sp.y > S.ch + 40) continue;
    ctx.beginPath(); ctx.arc(sp.x, sp.y, 1.9, 0, 7);
    ctx.fillStyle = 'rgba(255,255,255,.45)'; ctx.fill();
    if (!show) continue;

    const txt = I18N.isZh ? (p.name_zh || p.name) : p.name;
    const w = ctx.measureText(txt).width + 8;
    const h = 15;
    const cands = [
      [sp.x + 5, sp.y - 8],
      [sp.x - 5 - w, sp.y - 8],
      [sp.x - w / 2, sp.y - 8 - h - 2],
      [sp.x - w / 2, sp.y + 6],
    ];
    let box = null;
    for (const [x, y] of cands) {
      const b = { x, y, w, h };
      if (!boxes.some(o => overlap(o, b))) { box = b; break; }
    }
    if (!box) continue;
    boxes.push(box);
    ctx.fillStyle = 'rgba(6,8,12,.76)';
    roundRect(ctx, box.x, box.y, box.w, box.h, 3); ctx.fill();
    ctx.fillStyle = 'rgba(232,236,245,.86)';
    ctx.fillText(txt, box.x + 4, box.y + 11);
  }
}

function drawRubber(ctx) {
  const b = S.boxDrag;
  const a = toScreen(Math.min(b.wx0, b.wx1), Math.min(b.wy0, b.wy1));
  const c = toScreen(Math.max(b.wx0, b.wx1), Math.max(b.wy0, b.wy1));
  ctx.strokeStyle = 'rgba(78,168,255,.9)';
  ctx.setLineDash([6, 4]); ctx.lineWidth = 1.2;
  ctx.strokeRect(a.x, a.y, c.x - a.x, c.y - a.y);
  ctx.setLineDash([]);
  ctx.fillStyle = 'rgba(78,168,255,.10)';
  ctx.fillRect(a.x, a.y, c.x - a.x, c.y - a.y);
}

function drawScaleBar() { /* kept minimal: no raw engine grid units */ }

function overlap(a, b) {
  return a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h;
}

function roundRect(ctx, x, y, w, h, r) {
  if (ctx.roundRect) { ctx.beginPath(); ctx.roundRect(x, y, w, h, r); return; }
  ctx.beginPath();
  ctx.moveTo(x + r, y); ctx.arcTo(x + w, y, x + w, y + h, r);
  ctx.arcTo(x + w, y + h, x, y + h, r); ctx.arcTo(x, y + h, x, y, r);
  ctx.arcTo(x, y, x + w, y, r); ctx.closePath();
}

function hexA(hex, a) {
  const n = parseInt(hex.slice(1), 16);
  return `rgba(${(n >> 16) & 255},${(n >> 8) & 255},${n & 255},${a})`;
}

/* ------------------------------------------------- representative ring --- */
/* One readable "these games all ended around here" outline instead of dozens
   of overlapping circles.  Median centre + median radius over the locked /
   boxed set, then calibrated against the real match whose centre sits at the
   median distance from that centre: that match is drawn as a faint reference
   so the ring is anchored to a game that actually happened. */
function median(arr) {
  if (!arr || !arr.length) return 0;
  const a = arr.slice().sort((x, y) => x - y);
  const m = a.length >> 1;
  return a.length % 2 ? a[m] : (a[m - 1] + a[m]) / 2;
}

function buildRep() {
  const pts = isBackMode() ? S.backPts : S.lockPts;
  if (!pts || !pts.length || (!S.lock && !S.box)) { S.rep = null; return; }
  const xs = [];
  const ys = [];
  const rs = [];
  for (const p of pts) {
    const r = (isFinalLevel() && !isBackMode()) ? p.areaR : p.r;   // R6 is a point: use the last ring with area
    if (!(r > 0.4)) continue;
    xs.push(p.x); ys.push(p.y); rs.push(r);
  }
  if (rs.length < 2) { S.rep = null; return; }
  const mx = median(xs), my = median(ys), mr = median(rs);
  const ds = pts.map(p => Math.hypot(p.x - mx, p.y - my));
  const dMed = median(ds);
  let ref = null, bd = Infinity;
  for (const p of pts) {
    const d = Math.abs(Math.hypot(p.x - mx, p.y - my) - dMed);
    if (d < bd) { bd = d; ref = p; }
  }
  S.rep = {
    x: mx, y: my, r: mr,
    n: new Set(pts.map(p => p.m.id)).size,
    meanOffset: ds.reduce((a, b) => a + b, 0) / (ds.length || 1),
    dMed,
    refX: ref ? ref.x : mx,
    refY: ref ? ref.y : my,
    refR: ref ? ((isFinalLevel() && !isBackMode()) ? ref.areaR : ref.r) : mr,
  };
}

/* two-line pill just outside 12 o'clock. */
function layoutRepLabel(ctx, reserved) {
  const R = S.rep;
  if (!R) return null;
  const s = toScreen(R.x, R.y);
  const rad = Math.max(R.r * S.view.scale, 2);
  const l1 = isBackMode()
    ? `${I18N.ringName(S.backLevel)} · ${I18N.t('ov.rep.tag', { n: R.n })}`
    : I18N.t('ov.rep.tag', { n: R.n });
  const l2 = I18N.t('ov.rep.note', { n: R.n });
  ctx.font = '600 12px Inter,system-ui,sans-serif';
  const w1 = ctx.measureText(l1).width;
  ctx.font = '500 11px Inter,system-ui,sans-serif';
  const w2 = ctx.measureText(l2).width;
  const w = clamp(Math.max(w1, w2) + 16, 96, 260);
  const h = 36;
  const below = (s.y - rad - h - 10) < 6;
  const bx = clamp(s.x - w / 2, 6, Math.max(6, S.cw - w - 6));
  let by = below ? (s.y + rad + 10) : (s.y - rad - h - 10);
  by = clamp(by, 6, Math.max(6, S.ch - h - 6));
  const box = { x: bx, y: by, w, h };
  if (reserved) {
    for (let i = 0; i < 6 && reserved.some(o => overlap(o, box)); i++) {
      box.y = clamp(box.y + (below ? 1 : -1) * (h + 8), 6,
                    Math.max(6, S.ch - h - 6));
    }
    reserved.push(box);
  }
  R._lab = { box, l1, l2 };
  return R._lab;
}

function drawRep(ctx, reserved) {
  const R = S.rep;
  if (!R) return;
  const COL = isBackMode() ? '#4ea8ff' : '#ffd23f';
  const s = toScreen(R.x, R.y);
  const rad = Math.max(R.r * S.view.scale, 2);

  ctx.beginPath(); ctx.arc(s.x, s.y, rad, 0, Math.PI * 2);
  ctx.fillStyle = isBackMode() ? 'rgba(78,168,255,.06)' : 'rgba(255,210,63,.05)'; ctx.fill();

  if (typeof R.refX === 'number') {
    const rr = toScreen(R.refX, R.refY);
    Stroke.circle(ctx, rr.x, rr.y, Math.max(R.refR * S.view.scale, 2),
      { color: isBackMode() ? 'rgba(78,168,255,.45)' : 'rgba(255,210,63,.45)', width: 1, dash: [4, 5], halo: false });
    Stroke.dot(ctx, rr.x, rr.y, 2.2, isBackMode() ? 'rgba(142,202,255,.95)' : 'rgba(255,222,120,.95)', 1.2);
  }

  Stroke.circle(ctx, s.x, s.y, rad, { color: COL, width: 3.0, halo: true });
  Stroke.dot(ctx, s.x, s.y, 3.0, COL, 1.8);

  const L = R._lab || layoutRepLabel(ctx, null);
  if (!L) return;
  const box = L.box;

  ctx.fillStyle = 'rgba(14,16,22,.92)';
  roundRect(ctx, box.x, box.y, box.w, box.h, 5); ctx.fill();
  ctx.strokeStyle = isBackMode() ? 'rgba(78,168,255,.5)' : 'rgba(255,210,63,.5)'; ctx.lineWidth = 1;
  roundRect(ctx, box.x, box.y, box.w, box.h, 5); ctx.stroke();
  const mw = box.w - 14;
  ctx.fillStyle = COL;
  ctx.font = '600 12px Inter,system-ui,sans-serif';
  ctx.fillText(L.l1, box.x + 8, box.y + 15, mw);
  ctx.fillStyle = 'rgba(200,207,222,.85)';
  ctx.font = '500 11px Inter,system-ui,sans-serif';
  ctx.fillText(L.l2, box.x + 8, box.y + 29, mw);
}

/* ------------------------------------------------- map ring-pattern digest ---
   Five findings, every one recomputed from the games currently under the
   filter — no constants, no thresholds invented beyond the ones the coach
   asked for. The final zone of a game is its last ring that still has area
   (`areaRing`): R6 is a collapse point with radius ~0, and calling that a
   "zone" would be a lie.
   ---------------------------------------------------------------------- */
function buildDigest(pts) {
  if (!pts || !pts.length) { S.digest = null; return null; }
  const n = pts.length;
  const finCount = new Map();
  let hold = 0, cmp = 0, r5 = 0;
  const radii = [];
  for (const p of pts) {
    const f = p.areaRing || p.ring;
    const key = f.poi_id != null ? 'id' + f.poi_id : 'nm' + (f.poi || '?');
    const it = finCount.get(key) || {
      zh: f.poi_zh || f.poi || '—', en: f.poi || f.poi_zh || '—', n: 0,
    };
    it.n += 1; finCount.set(key, it);

    const r1 = p.m.rings.find(r => r.l === 1);
    const last = p.m.rings[p.m.rings.length - 1];
    if (r1 && last) {
      cmp += 1;
      /* the card states this definition inline: same half by x < 8192 */
      if ((r1.x < 8192) === (last.x < 8192)) hold += 1;
    }
    if (f.l <= 5) r5 += 1;
    if (f.r > 0.5) radii.push(f.r);
  }
  const top = [...finCount.values()].sort((a, b) => b.n - a.n).slice(0, 3);

  const allPois = (S.data.maps[S.map] || {}).pois || [];
  const cold = allPois.map(poi => {
    const c = finCount.get('id' + poi.id);
    return { zh: poi.name_zh || poi.name, en: poi.name, share: ((c ? c.n : 0) / n) * 100 };
  }).filter(x => x.share < 1).sort((a, b) => a.share - b.share);

  radii.sort((a, b) => a - b);
  const med = radii.length ? radii[Math.floor(radii.length / 2)] : 0;
  const r2 = S.radii && S.radii[2] ? S.radii[2] : null;

  S.digest = {
    n,
    top3: top,
    topPct: Math.round(100 * top.reduce((s, x) => s + x.n, 0) / n),
    holdPct: cmp ? Math.round(100 * hold / cmp) : 0,
    holdN: hold, holdT: cmp,
    r5Pct: Math.round(100 * r5 / n),
    r6Pct: 100 - Math.round(100 * r5 / n),
    cold: cold.slice(0, 3),
    coldPct: cold.reduce((s, x) => s + x.share, 0),
    spreadPct: (r2 && med) ? Math.round(100 * med / r2) : null,
  };
  return S.digest;
}

function renderDigest() {
  const body = $('dgBody');
  if (!body) return;
  const D = S.digest;
  const zh = I18N.isZh;
  const nm = x => (zh ? (x.zh || x.en) : (x.en || x.zh)) || '—';
  if (!D) {
    body.innerHTML = '<div class="dg-row"><span class="dg-v">' +
      esc(I18N.t('ov.ins.none')) + '</span></div>';
    const sub0 = $('dgSub');
    if (sub0) sub0.textContent = '';
    return;
  }
  const dash = { zh: '—', en: '—' };
  const rows = [];
  rows.push([I18N.t('ov.ins.top3'), I18N.t('ov.ins.top3.v', {
    a: nm(D.top3[0] || dash), b: nm(D.top3[1] || dash), c: nm(D.top3[2] || dash),
    p: D.topPct,
  })]);
  rows.push([I18N.t('ov.ins.same'), I18N.t('ov.ins.same.v', {
    p: D.holdPct, n: D.holdN, t: D.holdT,
  })]);
  rows.push([I18N.t('ov.ins.r5'), I18N.t('ov.ins.r5.v', { p: D.r5Pct, q: D.r6Pct })]);
  if (D.cold.length) {
    rows.push([I18N.t('ov.ins.cold'), I18N.t('ov.ins.cold.v', {
      list: D.cold.map(nm).join(' / '), p: Math.round(D.coldPct),
    })]);
  } else {
    rows.push([I18N.t('ov.ins.cold'), I18N.t('ov.ins.cold.none')]);
  }
  if (D.spreadPct != null) {
    rows.push([I18N.t('ov.ins.spread'), I18N.t('ov.ins.spread.v', { p: D.spreadPct })]);
  }
  body.innerHTML = rows.map((r, i) =>
    '<div class="dg-row"><span class="dg-n">' + (i + 1) + '</span>' +
    '<span class="dg-k">' + esc(r[0]) + '</span>' +
    '<span class="dg-v">' + esc(r[1]) + '</span></div>'
  ).join('');
  const sub = $('dgSub');
  if (sub) sub.textContent = I18N.t('ov.ins.sub', {
    m: I18N.mapName(S.data.maps[S.map]), n: D.n,
  });
}

function initDigest() {
  const sec = $('digestSec'), head = $('dgHead');
  if (!sec || !head) return;
  let open = false;
  try { open = localStorage.getItem('algs.digest') === '1'; } catch (e) { /* ignore */ }
  const apply = () => {
    sec.classList.toggle('open', open);
    head.setAttribute('aria-expanded', open ? 'true' : 'false');
  };
  apply();
  head.onclick = () => {
    open = !open;
    apply();
    try { localStorage.setItem('algs.digest', open ? '1' : '0'); } catch (e) { /* ignore */ }
  };
}

/* --------------------------------------------------------- interaction --- */
function bindCanvas() {
  const cv = $('cv'), st = $('stage');

  cv.addEventListener('wheel', e => {
    e.preventDefault();
    const r = cv.getBoundingClientRect();
    const mx = e.clientX - r.left, my = e.clientY - r.top;
    const before = toWorld(mx, my);
    const f = e.deltaY < 0 ? 1.14 : 1 / 1.14;
    const ns = clamp(S.view.scale * f, 0.02, 3);
    if (ns === S.view.scale) return;
    S.view.scale = ns;
    S.view.ox = mx - before.x * ns;
    S.view.oy = my - before.y * ns;
  }, { passive: false });

  cv.addEventListener('pointerdown', e => {
    if (e.button !== 0 && e.pointerType === 'mouse') return;
    try { cv.setPointerCapture(e.pointerId); } catch (err) { /* ignore */ }
    const r = cv.getBoundingClientRect();
    const mx = e.clientX - r.left, my = e.clientY - r.top;
    const w = toWorld(mx, my);
    if (e.shiftKey) {
      S.boxDrag = { id: e.pointerId, wx0: w.x, wy0: w.y, wx1: w.x, wy1: w.y, moved: false };
      st.classList.add('selecting');
    } else {
      S.drag = { id: e.pointerId, x: e.clientX, y: e.clientY,
                 ox: S.view.ox, oy: S.view.oy, moved: false };
      st.classList.add('dragging');
    }
    hideTip();
  });

  cv.addEventListener('pointermove', e => {
    const r = cv.getBoundingClientRect();
    const mx = e.clientX - r.left, my = e.clientY - r.top;
    if (S.boxDrag && S.boxDrag.id === e.pointerId) {
      const w = toWorld(mx, my);
      S.boxDrag.wx1 = w.x; S.boxDrag.wy1 = w.y;
      S.boxDrag.moved = true;
      return;
    }
    if (S.drag && S.drag.id === e.pointerId) {
      const dx = e.clientX - S.drag.x, dy = e.clientY - S.drag.y;
      if (Math.abs(dx) + Math.abs(dy) > 3) S.drag.moved = true;
      S.view.ox = S.drag.ox + dx;
      S.view.oy = S.drag.oy + dy;
      return;
    }
    if (e.pointerType === 'touch') return;
    hoverAt(mx, my);
  });

  const endDrag = e => {
    const r = cv.getBoundingClientRect();
    const mx = e.clientX - r.left, my = e.clientY - r.top;

    if (S.boxDrag && S.boxDrag.id === e.pointerId) {
      const b = S.boxDrag;
      S.boxDrag = null;
      st.classList.remove('selecting');
      const w = Math.abs(b.wx1 - b.wx0), h = Math.abs(b.wy1 - b.wy0);
      if (w > 300 || h > 300) {
        S.box = {
          x0: Math.min(b.wx0, b.wx1), x1: Math.max(b.wx0, b.wx1),
          y0: Math.min(b.wy0, b.wy1), y1: Math.max(b.wy0, b.wy1),
        };
        S.lock = null;
      } else {
        S.box = null;
      }
      refresh();
      return;
    }

    const d = S.drag;
    S.drag = null;
    st.classList.remove('dragging');
    if (d && !d.moved) {
      // click: hit-test a landing dot -> open its 6-ring nesting
      let best = null, bd = 14 * 14;
      for (const p of visiblePoints()) {
        const s = toScreen(p.x, p.y);
        const dd = (s.x - mx) ** 2 + (s.y - my) ** 2;
        if (dd < bd) { bd = dd; best = p; }
      }
      if (best) openReplay(best.m);
      else { S.hover = null; hideTip(); }
    }
    dens.key = '';
  };
  cv.addEventListener('pointerup', endDrag);
  cv.addEventListener('pointercancel', endDrag);
  cv.addEventListener('pointerleave', e => {
    if (e.pointerType === 'touch') return;
    hideTip();
    S.hover = null;
  });
  cv.addEventListener('dblclick', () => fitView());

  const touches = new Map();
  let pinch = null;
  cv.addEventListener('touchstart', e => {
    if (e.touches.length === 2) {
      pinch = { d: touchDist(e), scale: S.view.scale, cx: 0, cy: 0 };
      const r = cv.getBoundingClientRect();
      pinch.cx = (e.touches[0].clientX + e.touches[1].clientX) / 2 - r.left;
      pinch.cy = (e.touches[0].clientY + e.touches[1].clientY) / 2 - r.top;
      pinch.w = toWorld(pinch.cx, pinch.cy);
    }
  }, { passive: true });
  cv.addEventListener('touchmove', e => {
    if (e.touches.length === 2 && pinch) {
      e.preventDefault();
      const f = touchDist(e) / pinch.d;
      const ns = clamp(pinch.scale * f, 0.02, 3);
      S.view.scale = ns;
      S.view.ox = pinch.cx - pinch.w.x * ns;
      S.view.oy = pinch.cy - pinch.w.y * ns;
    }
  }, { passive: false });
  cv.addEventListener('touchend', e => { if (e.touches.length < 2) pinch = null; });

  window.addEventListener('resize', () => {
    const wasFit = isFit();
    resize();
    if (wasFit) fitView();
  });

  window.addEventListener('keydown', e => {
    if (e.key === 'Escape') {
      if (S.replay) { closeReplay(); return; }
      if (S.box || S.lock) { S.box = null; S.lock = null; S.backLevel = null; S.condSel = null; refresh(); }
      return;
    }
    if (!S.replay) return;
    if (e.key === 'ArrowLeft' || e.key === 'ArrowRight') {
      e.preventDefault();
      const maxL = S.replay.rings.length;
      let next = S.replayLevel + (e.key === 'ArrowRight' ? 1 : -1);
      next = Math.max(0, Math.min(maxL, next));
      setReplayLevel(next);
    }
  });
}

function touchDist(e) {
  const dx = e.touches[0].clientX - e.touches[1].clientX;
  const dy = e.touches[0].clientY - e.touches[1].clientY;
  return Math.hypot(dx, dy) || 1;
}

function isFit() {
  const s = Math.min(S.cw, S.ch) / W * 0.96;
  return Math.abs(S.view.scale - s) < 1e-6;
}

function hoverAt(mx, my) {
  const thr = 14;
  let best = null, bd = thr * thr;
  for (const p of visiblePoints()) {
    const s = toScreen(p.x, p.y);
    const d = (s.x - mx) ** 2 + (s.y - my) ** 2;
    if (d < bd) { bd = d; best = p; }
  }
  if (!best) { S.hover = null; hideTip(); return; }
  S.hover = best;
  showTip(best, mx, my);
}

function showTip(p, mx, my) {
  const tip = $('tip');
  const ring = p.ring;
  const where = ring.poi_inside === true
    ? `<b>${esc(I18N.t('ov.tip.inside'))}</b>`
    : (ring.poi_inside === false && ring.poi_d != null
        ? esc(I18N.t('ov.tip.nearest', { d: Math.round(ring.poi_d) }))
        : `<b>${esc(I18N.t('ov.tip.inside'))}</b>`);
  const name = I18N.ringPoi(ring);
  const alt = I18N.isZh && ring.poi && ring.poi_zh && ring.poi_zh !== ring.poi
    ? `<em>${esc(ring.poi)}</em>` : '';
  const fin = p.fin;
  const lvl = isBackMode()
    ? I18N.ringName(S.backLevel)
    : (isFinalLevel() ? I18N.t('ov.level.final') : I18N.ringName(S.level));
  tip.innerHTML = `
    <div class="t1">${esc(name)}${alt}</div>
    <div class="t2">
      ${esc(lvl)} · <b>${esc(I18N.regionName(p.m.region))}</b> · ${esc(p.m.date || '—')}<br>
      ${esc(I18N.stageName(p.m.stage_tag || p.m.league))} ${esc(I18N.dayLabel(p.m))}<br>
      ${esc(I18N.t('scout.winner'))} <b>${esc(p.m.winner || '—')}</b>
    </div>
    ${(!isFinalLevel() || isBackMode()) ? `<div class="t3">${esc(I18N.t('scout.finalPoi'))} ${esc(I18N.ringPoi(fin))} · ${esc(I18N.t('ov.tip.click'))}</div>`
                      : `<div class="t3">${esc(I18N.t('ov.tip.click'))}</div>`}`;
  tip.style.display = 'block';
  const tw = tip.offsetWidth, th = tip.offsetHeight;
  let x = mx + 16, y = my + 16;
  if (x + tw > S.cw - 6) x = mx - tw - 14;
  if (y + th > S.ch - 6) y = my - th - 14;
  x = clamp(x, 6, Math.max(6, S.cw - tw - 6));
  y = clamp(y, 6, Math.max(6, S.ch - th - 6));
  tip.style.transform = `translate(${Math.round(x)}px,${Math.round(y)}px)`;
}

function hideTip() { $('tip').style.display = 'none'; }

/* ------------------------------------------------------------- replay --- */
function bindReplay() {
  if (S.player) return;
  /* one shared controller: it owns time, this page owns the pixels */
  S.player = Stroke.mountTransport(Stroke.player({
    rings: () => (S.replay ? S.replay.rings : []),
    onFrame: t => { S.replayAnim = t; paintReplayNow(); },
    onLevel: () => { /* discrete levels are driven through onState below */ },
    onState: st => {
      if (st === 'playing') { S.replayAnim = 0; S.replayLevel = 0; S.replayLevels.clear(); }
      else if (st === 'done') { S.replayAnim = null; S.replayLevel = 0; S.replayLevels.clear(); }
      else if (st === 'idle' && S.player && S.player.t >= 1) S.replayAnim = null;
      if (S.player && S.player.onUi) S.player.onUi();
      renderReplaySteps();
      paintReplayNow();
    },
  }));
}

/* "shrinking R3->R4 62%" + seek thumb, driven from the frame callback */
function paintReplayNow() {
  const el = $('rbNow'), sk = $('rbSeek'), m = S.replay;
  if (el) {
    if (!m || S.replayAnim == null) { el.hidden = true; el.textContent = ''; }
    else {
      const cur = Stroke.interpRings(m.rings, S.replayAnim);
      if (!cur) { el.hidden = true; }
      else {
        const a = m.rings[cur.i] ? m.rings[cur.i].l : cur.l;
        const b = m.rings[cur.j] ? m.rings[cur.j].l : a;
        el.hidden = false;
        el.textContent = I18N.t('replay.now',
          { a, b, f: Math.round(cur.f * 100) });
      }
    }
  }
  if (sk && S.replayAnim != null) {
    const t = clamp(S.replayAnim, 0, 1);
    sk.value = Math.round(t * 1000);
    sk.style.setProperty('--p', (t * 100) + '%');
  }
}

function openReplay(m) {
  bindReplay();
  S.replay = m;
  S.replayLevel = 0;
  S.replayLevels.clear();
  if (S.player) { S.player.stop(); S.player.set(1); }
  S.replayAnim = null;                    // start on the static "all rings" view
  if (S.player && S.player.onUi) S.player.onUi();
  renderReplayBar();
}
function closeReplay() {
  if (S.player) S.player.stop();
  S.replay = null; S.replayLevel = 0; S.replayLevels.clear(); S.replayAnim = null;
  const bar = $('replayBar');
  if (bar) bar.classList.remove('show');
  paintReplayNow();
}
function setReplayLevel(l) {
  if (!S.replay) return;
  if (S.player) S.player.stop();
  S.replayLevels.clear();
  if (l > 0) S.replayLevels.add(l);
  S.replayLevel = l;                      // discrete and animated are exclusive
  S.replayAnim = null;
  if (S.player && S.player.onUi) S.player.onUi();
  renderReplayBar();
}
function toggleReplayLevel(l) {
  if (!S.replay) return;
  if (S.player) S.player.stop();
  S.replayAnim = null;
  if (l === 0) {
    S.replayLevels.clear();
    S.replayLevel = 0;
  } else {
    if (S.replayLevels.has(l)) S.replayLevels.delete(l);
    else S.replayLevels.add(l);
    if (S.replayLevels.size === 0 || S.replayLevels.size >= S.replay.rings.length) {
      S.replayLevels.clear();
      S.replayLevel = 0;
    } else {
      S.replayLevel = l;
    }
  }
  if (S.player && S.player.onUi) S.player.onUi();
  renderReplayBar();
}
function renderReplayBar() {
  const bar = $('replayBar');
  const m = S.replay;
  if (!m) { bar.classList.remove('show'); paintReplayNow(); return; }
  const fin = m.rings[m.rings.length - 1];
  $('rbInfo').innerHTML =
    `<b>${esc(m.date || '—')}</b> · ${esc(I18N.regionName(m.region))} · ` +
    `${esc(I18N.stageName(m.stage_tag || m.league))} · ${esc(I18N.dayLabel(m))}<br>` +
    `${I18N.t('scout.winner')} <b>${esc(m.winner || '—')}</b> · ` +
    `${I18N.t('scout.finalPoi')} <b>${esc(I18N.ringPoi(fin))}</b> · ` +
    `${I18N.t('scout.ringsN', { n: m.rings.length })}`;
  renderReplaySteps();
  bar.classList.add('show');
  $('rbClose').onclick = closeReplay;
  paintReplayNow();
}
function renderReplaySteps() {
  const steps = $('rbSteps');
  if (!steps) return;
  const m = S.replay;
  steps.innerHTML = '';
  if (!m) return;
  const mk = (val, label) => {
    const b = document.createElement('button');
    b.textContent = label;
    const on = S.replayAnim == null && (val === 0 ? S.replayLevels.size === 0 : S.replayLevels.has(val));
    b.className = on ? 'on' : '';
    b.onclick = () => toggleReplayLevel(val);
    steps.appendChild(b);
  };
  mk(0, I18N.t('ring.all'));
  m.rings.forEach(r => mk(r.l, 'R' + r.l));
}

function esc(s) {
  return String(s == null ? '' : s)
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

/* ---------------------------------------------------------------- go ----- */
if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', boot);
} else {
  boot();
}