'use strict';
/* =========================================================================
   ALGS Zone Scouting — mode A
   -------------------------------------------------------------------------
   Radius model (the thing that was wrong before):
   what a player/IGL sees as "ring N" in game is the SAFE ZONE that ring N
   settles to, i.e. the dataset's `r` (endRadius): R1 ~4825-5036, R2 ~2410,
   R3 ~1280, R4 ~640, R5 ~320. The pre-shrink circle (`r_prev`, R1 = 12515)
   is never used for placement, for the parent-containment constraint, or for
   the similarity denominator — using it shifted every placed ring up by one.
   ========================================================================= */

const W = 16384;
const MAX_PLACE = 5;                       // place R1..R5, then predict R6
const RING_COLORS = ['#4ea8ff', '#38d39f', '#ffb020', '#ff6b35', '#e8508b', '#c46bff'];
const REGION_ORDER = ['NA', 'EMEA', 'APAC_N', 'APAC_S', 'Global'];
const DEFAULT_MAP = 'mp_rr_tropic_island_mu2';

const S = {
  data: null, scope: null,
  map: null,
  stages: null,                   // Set of stage_tag ids, null = all
  region: 'all',
  view: { scale: .22, ox: 0, oy: 0 },
  img: null, imgReady: false,
  radii: {},
  placed: [],                 // [{level,x,y,r,rPrev}]
  nextLevel: 1,
  tol: 0.60,
  predTarget: 'final',        // 'final' | 'next'
  matches: [], predPOIs: null, traj: null, predLevel: 0,
  hoverW: null, hoverPoi: null,
  drag: null,
  playing: null, playLevel: 0, playLevels: new Set(), playAnim: null, player: null,
  layers: { poi: true, poly: true, heat: true, blind: false },
  dirty: false, lastSearch: 0,
};

const $ = id => document.getElementById(id);
const clamp = (v, a, b) => Math.max(a, Math.min(b, v));

/* ------------------------------------------------------------- boot ---- */
async function boot() {
  I18N.applyStatic();
  document.title = I18N.t('scout.pageTitle');

  S.data = await loadData();
  S.scope = S.data.scope || {};
  window.RING_SCOPE = S.scope;

  const codes = Object.keys(S.data.maps);
  const want = I18N.paramMap() || I18N.storedMap();
  if (want && codes.includes(want)) S.map = want;
  else if (codes.includes(DEFAULT_MAP)) S.map = DEFAULT_MAP;
  else S.map = codes[0];
  I18N.rememberMap(S.map);
  S.radii = computeRadii(S.map);

  restoreLayers();
  buildScopeLine();
  buildMapChips();
  buildLegend();
  buildPoolChips();
  bindUI();
  buildStaticTexts();
  if (window.ML) ML.init(S);

  resize();                     // must precede fitView(), else scale = NaN
  await loadMap(S.map);
  fitView();

  updateLevelButtons();
  refreshAll();
  requestAnimationFrame(loop);
}

async function loadData() {
  if (window.RING_DATA) return window.RING_DATA;
  const res = await fetch('data.json', { cache: 'no-store' });
  if (!res.ok) throw new Error('HTTP ' + res.status);
  return await res.json();
}

function buildStaticTexts() {
  $('srcLine').textContent = I18N.t('scout.src', {
    n: S.data.matches.length,
    p: S.scope.n_pois || 0,
    from: S.scope.date_from || '—',
    to: S.scope.date_to || '—',
  });
  $('tolVal').textContent = Math.round(S.tol * 100) + '%';
  updatePoolNote();
  for (const b of $('targetSeg').children) {
    b.classList.toggle('on', b.dataset.target === S.predTarget);
  }
  for (const b of document.querySelectorAll('#langSw button')) {
    b.classList.toggle('on', b.dataset.lang === I18N.lang);
  }
}

function buildScopeLine() {
  const sc = S.scope;
  const lg = (sc.stage_tags || [])
    .map(x => `${I18N.isZh ? x.zh : x.en} ${x.n}`).join(' · ');
  const line = I18N.t('scope.line', {
    n: '<b>' + S.data.matches.length + '</b>',
    m: '<b>' + Object.keys(S.data.maps).length + '</b>',
    from: sc.date_from || '—', to: sc.date_to || '—',
  });
  $('scopeLine').innerHTML = I18N.t('scope.season') + ' · ' + line;
  $('scopeLine').title = I18N.t('scope.window') + '\n' + lg;
}

/* ------------------------------------------------------------- chips ---- */
function mapCount(code) {
  return S.data.matches.filter(m => m.map === code).length;
}

function buildMapChips() {
  const el = $('mapChips');
  el.innerHTML = '';
  for (const code of Object.keys(S.data.maps)) {
    const m = S.data.maps[code];
    const n = mapCount(code);
    const b = document.createElement('button');
    b.className = 'chip' + (code === S.map ? ' on' : '');
    b.innerHTML = `<span>${I18N.mapName(m)}</span><span class="n">${n}</span>`;
    b.onclick = async () => {
      if (S.map === code) return;
      S.map = code;
      S.placed = []; S.nextLevel = 1; closeReplay();
      S.matches = []; S.predPOIs = null; S.traj = null;
      I18N.rememberMap(code);
      S.radii = computeRadii(code);
      await loadMap(code);
      fitView();
      buildMapChips(); buildLegend(); buildPoolChips(); refreshAll();
    };
    el.appendChild(b);
  }
}

function buildLegend() {
  const el = $('legend');
  let rows = '<h5>' + I18N.t('level.label') + '</h5>';
  for (let i = 0; i < 6; i++) {
    rows += `<div class="lg"><i style="background:${RING_COLORS[i]}"></i>${I18N.ringName(i + 1)}</div>`;
  }
  el.innerHTML = rows;
}

/* R6 collapses to a point (r = 0.2), so integers would print a misleading 0 */
function fmtRadius(v) {
  if (v >= 10) return String(Math.round(v));
  return v.toFixed(1);
}

/* --------------------------------------------------- sample range ----- */
/* Which historical games the similarity search is allowed to draw from.
   Coaches usually want Las Vegas LAN + Pro League only, not ENC quals. */
/* Stage chips are multi-select: any combination of the seven 2026 stages can
   be switched on or off, and every stage defaults to on. */
function buildPoolChips() {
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
  const b = poolChip(I18N.t('ov.cond.all'), total, allOn,
    () => { S.stages = null; buildPoolChips(); refreshAll(); });
  b.classList.add('all');
  el.appendChild(b);
  for (const st of tags) {
    /* every one of the seven 2026 stages stays visible; a stage with no games
       on the current map is dimmed but still clickable (it matters on the
       other three maps and the choice is remembered) */
    const n = counts[st.id] || 0;
    const chip = poolChip(I18N.isZh ? st.zh : st.en, n, stageLit(st.id), () => {
      if (!n) return;                       // 0 games on this map: nothing to pick
      if (!S.stages) S.stages = new Set(tags.map(t => t.id).filter(t => counts[t.id]));
      if (S.stages.has(st.id)) S.stages.delete(st.id);
      else S.stages.add(st.id);
      if (S.stages.size === 0) S.stages = null;
      buildPoolChips(); refreshAll();
    });
    chip.dataset.tag = st.id;
    if (!n) {
      chip.classList.add('zero');
      chip.disabled = true;                 // greyed out, not orange
      chip.title = I18N.t('stage.noneOnMap');
    }
    el.appendChild(chip);
  }

  const el2 = $('regChips');
  el2.innerHTML = '';
  const rc = {};
  for (const m of S.data.matches) {
    if (m.map !== S.map) continue;
    if (!stageOn(m.stage_tag)) continue;
    rc[m.region] = (rc[m.region] || 0) + 1;
  }
  const rtotal = Object.values(rc).reduce((a, b) => a + b, 0);
  if (S.region !== 'all' && !rc[S.region]) S.region = 'all';
  el2.appendChild(poolChip(I18N.t('region.all'), rtotal, S.region === 'all',
    () => { S.region = 'all'; buildPoolChips(); refreshAll(); }, true));
  const regs = (S.scope.regions || []).slice()
    .sort((a, b) => REGION_ORDER.indexOf(a.id) - REGION_ORDER.indexOf(b.id));
  for (const rg of regs) {
    const n = rc[rg.id];
    if (!n) continue;
    el2.appendChild(poolChip(I18N.regionName(rg.id), n, S.region === rg.id,
      () => { S.region = rg.id; buildPoolChips(); refreshAll(); }, true));
  }
  updatePoolNote();
}

function poolChip(label, n, on, onclick, sub) {
  const b = document.createElement('button');
  b.className = 'chip' + (on ? ' on' : '');
  b.innerHTML = `<span>${esc(label)}</span><span class="n">${n}</span>`;
  b.onclick = onclick;
  return b;
}

function updatePoolNote() {
  const el = $('poolNote');
  if (el) el.textContent = I18N.t('scout.pool.note', { n: pool().length });
}

/* ------------------------------------------------------------- view ----- */
function loadMap(code) {
  return new Promise(res => {
    S.imgReady = false;
    const im = new Image();
    im.onload = () => { S.img = im; S.imgReady = true; res(); };
    im.onerror = () => { S.img = null; S.imgReady = false; res(); };
    im.src = `maps/${code}.jpg`;
  });
}

function resize() {
  const st = $('stage'), cv = $('cv');
  const dpr = Math.min(window.devicePixelRatio || 1, 2);
  S.cw = Math.max(1, st.clientWidth);
  S.ch = Math.max(1, st.clientHeight);
  cv.width = Math.round(S.cw * dpr);
  cv.height = Math.round(S.ch * dpr);
  cv.style.width = S.cw + 'px';
  cv.style.height = S.ch + 'px';
  S.dpr = dpr;
}
function fitView() {
  const s = Math.min(S.cw, S.ch) / W * 0.94;
  S.view.scale = s;
  S.view.ox = (S.cw - W * s) / 2;
  S.view.oy = (S.ch - W * s) / 2;
}
const toScreen = (x, y) => ({ x: S.view.ox + x * S.view.scale, y: S.view.oy + y * S.view.scale });
const toWorld = (px, py) => ({ x: (px - S.view.ox) / S.view.scale, y: (py - S.view.oy) / S.view.scale });

/* ---------------------------------------------------------- geometry ---- */
function computeRadii(code) {
  const ms = S.data.matches.filter(m => m.map === code);
  const out = {};
  for (let l = 1; l <= 6; l++) {
    const a = ms.map(m => m.rings.find(r => r.l === l))
      .filter(Boolean).map(r => r.r).filter(v => v > 0.5).sort((x, y) => x - y);
    out[l] = a.length ? a[Math.floor(a.length / 2)] : null;
  }
  return out;
}

/* radius of level `level` on the current map — always the settled safe zone */
function radius(level) {
  return S.radii[level] || S.radii[6] || 500;
}

function pointInPoly(px, py, poly) {
  let inside = false;
  for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) {
    const xi = poly[i][0], yi = poly[i][1], xj = poly[j][0], yj = poly[j][1];
    if (((yi > py) !== (yj > py)) && (px < (xj - xi) * (py - yi) / (yj - yi + 1e-12) + xi)) {
      inside = !inside;
    }
  }
  return inside;
}

function poiAt(x, y) {
  const pois = S.data.maps[S.map].pois;
  for (const p of pois) if (pointInPoly(x, y, p.polygon)) return p;
  return null;
}

/* a deeper ring's centre has to stay inside the previous settled circle */
function clampToParent(x, y, level, r) {
  const prev = S.placed.find(p => p.level === level - 1);
  if (!prev) return { x, y };
  const maxD = Math.max(prev.r - r, 0);
  if (maxD <= 0) return { x: prev.x, y: prev.y };
  const d = Math.hypot(x - prev.x, y - prev.y);
  if (d <= maxD || d === 0) return { x, y };
  const k = maxD / d;
  return { x: prev.x + (x - prev.x) * k, y: prev.y + (y - prev.y) * k };
}

/* re-clamp every ring deeper than `idx` after ring `idx` moved */
function reclampChildren(idx) {
  for (let i = idx + 1; i < S.placed.length; i++) {
    const p = S.placed[i], prev = S.placed[i - 1];
    const c = clampToParent(p.x, p.y, p.level, p.r);
    p.x = c.x; p.y = c.y;
  }
}

/* ---------------------------------------------------------- placement --- */
function placeRing(x, y) {
  const lvl = S.nextLevel;
  if (lvl > MAX_PLACE || lvl > S.placed.length + 1) return;
  const r = radius(lvl);
  const c = clampToParent(x, y, lvl, r);
  S.placed = S.placed.filter(p => p.level < lvl);
  S.placed.push({
    level: lvl, x: c.x, y: c.y, r,
    rPrev: lvl > 1 ? radius(lvl - 1) : null,
  });
  S.nextLevel = Math.min(lvl + 1, MAX_PLACE);
  focusRing(S.placed[S.placed.length - 1]);
  refreshAll();
}

/* keep the deepest circle readable: zoom in (never out) until it is 130 px */
function focusRing(r) {
  if (!r || !S.cw) return;
  const want = 130 / Math.max(r.r, 1);
  if (r.r * S.view.scale >= 130 || want <= S.view.scale) return;
  S.view.scale = Math.min(want, 2.4);
  S.view.ox = S.cw / 2 - r.x * S.view.scale;
  S.view.oy = S.ch / 2 - r.y * S.view.scale;
}

function setLevel(l) {
  if (l > S.placed.length + 1) return;
  S.nextLevel = l;
  S.placed = S.placed.filter(p => p.level < l);
  refreshAll();
}

function moveCentre(idx, wx, wy) {
  const p = S.placed[idx];
  const c = clampToParent(wx, wy, p.level, p.r);
  p.x = c.x; p.y = c.y;
  reclampChildren(idx);
}

/* ------------------------------------------------------------- search --- */
function refreshAll() {
  updateLevelButtons();
  $('placedInfo').textContent = S.placed.length
    ? S.placed.map(p => I18N.ringName(p.level)).join(' → ')
    : I18N.t('scout.placedNone');
  search();
}

/* ---------------------------------------------------------- pull brief ---
   A one-glance read of what the drawn rings are actually doing: which way the
   matched games pull next, and how hard that pull cuts toward the edge.
   Everything is relative to the ring the user just placed, so it stays
   meaningful whether they have drawn 2 rings or 5.
   ---------------------------------------------------------------------- */
function renderBrief() {
  const el = $('brief');
  if (!el) return;
  const note = $('briefNote');
  const none = () => {
    el.innerHTML = '<div class="brief-none">' + esc(I18N.t('scout.brief.none')) + '</div>';
    if (note) note.textContent = '—';
  };
  if (S.placed.length < 2 || !S.traj || !S.matches.length) return none();

  const cur = S.placed[S.placed.length - 1];
  const prev = S.placed[S.placed.length - 2];
  const ux = cur.x - prev.x, uy = cur.y - prev.y;
  const lu = Math.hypot(ux, uy);
  const lt = Math.hypot(S.traj.dx, S.traj.dy);

  /* direction of the mean pull vs the user's last pull vector */
  const cos = (lu > 1 && lt > 1)
    ? (ux * S.traj.dx + uy * S.traj.dy) / (lu * lt)
    : 1;
  const dirKey = cos > 0.5 ? 'same' : (cos < -0.3 ? 'back' : 'side');

  /* how far toward the edge the pull travels, as a share of this ring */
  const frac = Math.min(1, lt / Math.max(cur.r, 1));
  const edgeKey = frac < 0.34 ? 'steady' : (frac < 0.67 ? 'mid' : 'hard');

  const row = (k, v, cls) =>
    '<div class="brief-row"><span class="bir-k">' + esc(k) + '</span>' +
    '<span class="bir-v ' + cls + '">' + esc(v) + '</span></div>';

  el.innerHTML =
    row(I18N.t('scout.brief.dir'), I18N.t('scout.brief.' + dirKey), 'dir-' + dirKey) +
    row(I18N.t('scout.brief.edge'), I18N.t('scout.brief.' + edgeKey), 'edge-' + edgeKey) +
    '<div class="brief-bar"><i style="width:' + Math.round(frac * 100) + '%"></i></div>' +
    '<div class="brief-foot">' +
      esc(I18N.t('scout.brief.dist', { p: Math.round(frac * 100) })) + ' · ' +
      esc(I18N.t('scout.brief.n', { n: S.matches.length })) +
    '</div>';
  if (note) note.textContent = I18N.t('scout.brief.' + dirKey);
}

function updateLevelButtons() {
  for (const b of $('levelRow').children) {
    const l = +b.dataset.lvl;
    b.textContent = I18N.ringName(l);
    b.classList.toggle('on', S.nextLevel === l);
    b.disabled = l > S.placed.length + 1;
    b.title = I18N.t('scout.placeErr', { n: l, r: Math.round(radius(l)) });
  }
}

/* filter predicate: with no explicit selection every stage passes */
function stageOn(id) {
  return !S.stages || S.stages.size === 0 || S.stages.has(id);
}

/* highlight state: in the default "all" mode only the All chip lights up;
   individual stages only light up once the user actually picks them */
function stageLit(id) {
  return !!S.stages && S.stages.size > 0 && S.stages.has(id);
}

function pool() {
  return S.data.matches.filter(m => m.map === S.map
    && stageOn(m.stage_tag)
    && (S.region === 'all' || m.region === S.region));
}

function search() {
  S.lastSearch = performance.now();
  if (!S.placed.length) {
    S.matches = []; S.predPOIs = null; S.traj = null; S.predLevel = 0;
    renderPred(); renderMatches();
    $('predRing').textContent = '—';
    $('matchCount').textContent = '0';
    if (window.ML) ML.request(S);
    return;
  }
  const ps = pool();
  const scored = [];
  for (const m of ps) {
    let ok = true, posProd = 1, posN = 0, dirProd = 1, dirN = 0;
    for (let i = 0; i < S.placed.length; i++) {
      const p = S.placed[i];
      const z = m.rings.find(r => r.l === p.level);
      if (!z) { ok = false; break; }
      const d = Math.hypot(z.x - p.x, z.y - p.y);
      /* Gaussian kernel with the ring's own radius as the length scale.
         A hard cut saturated to 0 the moment one level disagreed, which
         killed every 3-4 ring query; the exponential never reaches 0. */
      const sigma = Math.max(p.r, 1);
      posProd *= Math.exp(-0.5 * (d / sigma) * (d / sigma));
      posN++;
      /* 拉圈方向：user pull vector (prev -> cur) vs this game's pull vector */
      if (i > 0) {
        const prev = S.placed[i - 1];
        const zp = m.rings.find(r => r.l === prev.level);
        if (zp) {
          const ux = p.x - prev.x, uy = p.y - prev.y;
          const vx = z.x - zp.x, vy = z.y - zp.y;
          const lu = Math.hypot(ux, uy), lv = Math.hypot(vx, vy);
          if (lu > 1 && lv > 1) {
            const cos = (ux * vx + uy * vy) / (lu * lv);
            dirProd *= (1 + cos) / 2;         // 1 = same way, 0 = opposite
            dirN++;
          }
        }
      }
    }
    if (!ok) continue;
    const posSim = Math.pow(posProd, 1 / Math.max(posN, 1));
    const dirSim = dirN ? Math.pow(dirProd, 1 / dirN) : 1;
    /* position stays dominant; direction only tilts the ordering */
    const sim = dirN ? posSim * (0.35 + 0.65 * dirSim) : posSim;
    scored.push({ m, sim });
  }
  scored.sort((a, b) => b.sim - a.sim);
  const cut = scored.length ? Math.max(scored[0].sim * S.tol, 0.02) : 0;
  S.matches = scored.filter(x => x.sim >= cut).slice(0, 60);

  S.predLevel = S.predTarget === 'final'
    ? 0                                    // resolved per match
    : Math.min(S.placed.length + 1, 6);
  computePrediction();
  computeTrajectory();
  renderMatches();
  $('matchCount').textContent = String(S.matches.length);
  if (window.ML) ML.request(S);
}

/* the ring a match is judged on, under the current prediction target */
function targetRing(m) {
  if (S.predTarget === 'final') {
    /* the real last ring of that game: R6 when recorded, else R5 / R4 */
    return m.rings[m.rings.length - 1] || null;
  }
  return m.rings.find(r => r.l === S.predLevel) || null;
}

function computePrediction() {
  if (!S.matches.length) { S.predPOIs = null; renderPred(); $('predRing').textContent = '—'; return; }
  const counts = new Map();
  for (const { m, sim } of S.matches) {
    const r = targetRing(m);
    if (!r) continue;
    const k = r.poi_id;
    const cur = counts.get(k) || { n: 0, w: 0 };
    cur.w += sim; cur.n += 1;
    counts.set(k, cur);
  }
  const pois = S.data.maps[S.map].pois;
  const byId = new Map(pois.map(p => [p.id, p]));
  const arr = [...counts.entries()].map(([id, c]) => {
    const p = byId.get(id);
    return { id, name: p ? p.name : '—', name_zh: p ? p.name_zh : '—',
             x: p ? p.x : 0, y: p ? p.y : 0, n: c.n, share: c.w };
  }).sort((a, b) => b.share - a.share);
  const sum = arr.reduce((s, x) => s + x.share, 0) || 1;
  arr.forEach(x => { x.share /= sum; });
  S.predPOIs = arr.slice(0, 8);
  renderPred(arr.slice(0, 8));
  const lv = S.predTarget === 'final'
    ? (S.matches[0] ? S.matches[0].m.rings.length : 6)
    : S.predLevel;
  $('predRing').textContent = arr.length
    ? (S.predTarget === 'final'
        ? I18N.t('scout.finalPoi') + ' R' + lv
        : I18N.ringName(S.predLevel))
    : '—';
}

/* weighted mean displacement from the last placed centre to the target */
function computeTrajectory() {
  if (!S.matches.length || !S.placed.length || S.placed.length >= 5) { S.traj = null; return; }
  const last = S.placed[S.placed.length - 1];
  let sx = 0, sy = 0, n = 0;
  for (const { m, sim } of S.matches) {
    const t = targetRing(m);
    if (!t || t.l <= last.level) continue;
    sx += (t.x - last.x) * sim;
    sy += (t.y - last.y) * sim;
    n += sim;
  }
  S.traj = n < 0.5 ? null : { dx: sx / n, dy: sy / n, n, final: S.predTarget === 'final' };
}

/* ------------------------------------------- never-final blind spots ----
   Rasterised once per map at 512², then blitted as one image: 5000+ rects
   per frame would tank the loop.
   ---------------------------------------------------------------------- */
const blind = { cv: null, key: '' };
function blindCanvas() {
  const key = 'blind|' + S.map;
  if (blind.cv && blind.key === key) return blind.cv;
  const G = 512;
  const cv = document.createElement('canvas');
  cv.width = G; cv.height = G;
  const c = cv.getContext('2d');
  const seen = new Uint8Array(G * G);
  const cellWorld = W / G;
  const R = Math.max(1, Math.round(700 / cellWorld));
  const R2 = R * R;
  for (const m of S.data.matches) {
    if (m.map !== S.map) continue;
    const f = m.rings[m.rings.length - 1];
    if (!f) continue;
    const cx = f.x / cellWorld, cy = f.y / cellWorld;
    const x0 = Math.max(0, Math.floor(cx - R)), x1 = Math.min(G - 1, Math.ceil(cx + R));
    const y0 = Math.max(0, Math.floor(cy - R)), y1 = Math.min(G - 1, Math.ceil(cy + R));
    for (let y = y0; y <= y1; y++) {
      for (let x = x0; x <= x1; x++) {
        const dx = x - cx, dy = y - cy;
        if (dx * dx + dy * dy <= R2) seen[y * G + x] = 1;
      }
    }
  }
  const img = c.createImageData(G, G);
  const d = img.data;
  for (let i = 0; i < G * G; i++) {
    if (!seen[i]) {
      d[i * 4] = 104; d[i * 4 + 1] = 158; d[i * 4 + 2] = 206; d[i * 4 + 3] = 48;
    }
  }
  c.putImageData(img, 0, 0);
  blind.cv = cv; blind.key = key;
  return cv;
}

/* -------------------------------------------------------------- lists --- */
function renderPred(list) {
  const el = $('predList');
  if (S.pred && S.pred.pois && S.pred.pois.length) {
    const arr = S.pred.pois.slice();
    const zh = I18N.isZh;
    el.innerHTML = arr.map((p, i) => {
      const name = zh ? (p.name_zh || p.name) : p.name;
      const alt = zh && p.name_zh && p.name_zh !== p.name ? `<em>${esc(p.name)}</em>` : '';
      return `<div class="prow">
        <span class="rk">${i + 1}</span>
        <div><div class="nm">${esc(name)}${alt}</div>
          <div class="bar"><i style="width:${Math.min(100, p.p)}%"></i></div></div>
        <span class="pct">${p.p.toFixed(1)}%</span>
      </div>`;
    }).join('');
    return;
  }
  if (!list || !list.length) {
    let msg;
    if (!S.placed.length) {
      msg = `${I18N.t('scout.emptyA')}<br>${I18N.t('scout.emptyB')}`;
    } else if (!pool().length) {
      msg = I18N.t('scout.emptyMapWhole');
    } else {
      msg = `${I18N.t('scout.emptyNoMatch')}<br>${I18N.t('scout.emptyNoMatch2')}`;
    }
    el.innerHTML = `<div class="empty">${msg}</div>`;
    return;
  }
  const zh = I18N.isZh;
  el.innerHTML = list.map((p, i) => {
    const name = zh ? (p.name_zh || p.name) : p.name;
    const alt = zh && p.name_zh && p.name_zh !== p.name ? `<em>${esc(p.name)}</em>` : '';
    return `<div class="prow">
      <span class="rk">${i + 1}</span>
      <div><div class="nm">${esc(name)}${alt}</div>
        <div class="bar"><i style="width:${(p.share * 100).toFixed(1)}%"></i></div></div>
      <span class="pct">${(p.share * 100).toFixed(1)}%</span>
    </div>`;
  }).join('');
}

function renderMatches() {
  const el = $('matchList');
  if (!S.matches.length) {
    let msg;
    if (!pool().length) msg = I18N.t('scout.emptyMapWhole');
    else if (!S.placed.length) msg = '—';
    else msg = I18N.t('scout.emptyNoMatch2');
    el.innerHTML = `<div class="empty">${msg}</div>`;
    return;
  }
  el.innerHTML = S.matches.map(({ m, sim }) => {
    const fin = m.rings[m.rings.length - 1];
    const on = S.playing && S.playing.id === m.id ? ' on' : '';
    const lg = I18N.stageName(m.stage_tag || m.league);
    const rg = I18N.regionName(m.region);
    return `<div class="mrow${on}" data-id="${m.id}">
      <div class="t"><span class="rg">${esc(lg)} · ${esc(rg)}</span>
        <span class="sim">${(sim * 100).toFixed(0)}%</span></div>
      <div class="sub"><b>${esc(m.date || '')}</b>${esc(I18N.dayLabel(m)) ? ' ' + esc(I18N.dayLabel(m)) : ''}
        <span>${I18N.t('scout.finalPoi')} ${esc(I18N.ringPoi(fin))}</span>
        <span>${I18N.t('scout.ringsN', { n: m.rings.length })}</span></div>
    </div>`;
  }).join('');

  for (const node of el.children) {
    node.onclick = () => {
      const m = S.data.matches.find(x => x.id === node.dataset.id);
      if (!m) return;
      if (S.playing && S.playing.id === m.id) closeReplay();
      else openReplay(m);
    };
  }
}

/* ------------------------------------------------------------- replay --- */
function openReplay(m) {
  S.playing = m;
  S.playLevel = 0;
  S.playLevels.clear();
  S.playAnim = null;
  if (!S.player) {
    /* one shared transport: time comes from Stroke.player, this page only
       renders whatever frame it is told to */
    S.player = Stroke.player({
      rings: () => (S.playing ? S.playing.rings : []),
      onFrame: t => { S.playAnim = t; },
      onLevel: l => {
        S.playLevels.clear();
        if (l > 0) S.playLevels.add(l);
        S.playLevel = l;
        renderReplayBar();
      },
      onState: () => renderReplayBar(),
    });
    Stroke.mountTransport(S.player);
  }
  S.player.stop();
  renderMatches();
  renderReplayBar();
}
function closeReplay() {
  S.playing = null; S.playLevel = 0; S.playLevels.clear(); S.playAnim = null;
  if (S.player) S.player.stop();
  $('replayBar').classList.remove('show');
  renderMatches();
}
function setPlayLevel(l) {
  if (!S.playing) return;
  /* the discrete step buttons and the smooth animation are mutually exclusive */
  if (S.player) S.player.stop();
  S.playAnim = null;
  S.playLevels.clear();
  if (l > 0) S.playLevels.add(l);
  S.playLevel = l;
  renderReplayBar();
}
function togglePlayLevel(l) {
  if (!S.playing) return;
  if (S.player) S.player.stop();
  S.playAnim = null;
  if (l === 0) {
    S.playLevels.clear();
    S.playLevel = 0;
  } else {
    if (S.playLevels.has(l)) S.playLevels.delete(l);
    else S.playLevels.add(l);
    if (S.playLevels.size === 0 || S.playLevels.size >= S.playing.rings.length) {
      S.playLevels.clear();
      S.playLevel = 0;
    } else {
      S.playLevel = l;
    }
  }
  renderReplayBar();
}
function renderReplayBar() {
  const bar = $('replayBar');
  const m = S.playing;
  if (!m) { bar.classList.remove('show'); return; }
  const fin = m.rings[m.rings.length - 1];
  /* while the shrink animation runs, report the interval it is inside of */
  let animLine = '';
  if (S.playAnim != null && S.playAnim < 1) {
    const cur = Stroke.interpRings(m.rings, S.playAnim);
    if (cur) {
      animLine = ' · <b>' + esc(I18N.t('replay.now', {
        a: m.rings[cur.i].l, b: m.rings[cur.j].l,
        f: Math.round(cur.f * 100),
      })) + '</b>';
    }
  }
  $('rbInfo').innerHTML =
    `<b>${esc(m.date || '—')}</b> · ${esc(I18N.regionName(m.region))} · ` +
    `${esc(I18N.stageName(m.stage_tag || m.league))} · ${esc(I18N.dayLabel(m))}<br>` +
    `${I18N.t('scout.winner')} <b>${esc(m.winner || '—')}</b> · ` +
    `${I18N.t('scout.finalPoi')} <b>${esc(I18N.ringPoi(fin))}</b>${animLine}`;
  const steps = $('rbSteps');
  steps.innerHTML = '';
  const mk = (val, label, disabled) => {
    const b = document.createElement('button');
    b.textContent = label;
    const on = S.playAnim == null && (val === 0 ? S.playLevels.size === 0 : S.playLevels.has(val));
    b.className = on ? 'on' : '';
    b.disabled = !!disabled;
    b.onclick = () => togglePlayLevel(val);
    steps.appendChild(b);
  };
  mk(0, I18N.t('ring.all'), false);
  m.rings.forEach((r, i) => mk(r.l, 'R' + r.l, false));
  bar.classList.add('show');
  if (S.player && S.player.onUi) S.player.onUi();
}

/* Where the deepest ring's "第 3 圈 r=1448" label goes: outside the 12 o'clock
   arc, walking up / sideways until it is clear.  Pure (no painting) so the
   reserve pass and the paint pass agree exactly.
   ---------------------------------------------------------------------- */
function ringLabelBox(ctx, taken) {
  if (!S.placed.length) return null;
  const i = S.placed.length - 1;
  const r = S.placed[i];
  const p = toScreen(r.x, r.y);
  const rad = Math.max(r.r * S.view.scale, 1);
  ctx.font = '600 12px Inter,system-ui,sans-serif';
  const name = I18N.ringName(r.level);
  const w = ctx.measureText(name).width + 12;
  const lift = rad + 8;
  for (const [dx, dy] of [[0, -lift - 20], [0, -lift - 40], [0, -lift - 60],
                          [w + 14, -10], [-(w + 14), -10], [0, 26]]) {
    const b = { x: p.x + dx - w / 2, y: p.y + dy, w, h: 20 };
    if (!(taken || []).some(o => overlap(o, b))) return b;
  }
  return { x: p.x - w / 2, y: p.y - lift - 20, w, h: 20 };
}

/* -------------------------------------------------------------- draw ----
   Where the "mean shift to final ring" caption will be painted.  Computed
   early so drawPOIs()/ring labels can reserve it like any other overlay.
   ---------------------------------------------------------------------- */
function trajLabelBox(ctx, taken) {
  if (!S.traj || !S.placed.length) return null;
  const last = S.placed[S.placed.length - 1];
  const a = toScreen(last.x, last.y);
  const b = toScreen(last.x + S.traj.dx, last.y + S.traj.dy);
  const len = Math.hypot(S.traj.dx, S.traj.dy);
  if (len <= 120) return null;
  const txt = S.traj.final
    ? I18N.t('scout.arrowFinal', { n: Math.round(len) })
    : I18N.t('scout.arrowNext', { n: Math.round(len) });
  ctx.font = '600 11px Inter,system-ui,sans-serif';
  const w = ctx.measureText(txt).width + 8;
  /* The caption lives OUTSIDE the circle, right under its 6 o'clock point.
     Inside the circle it can only ever fight the 9-sector numbers, and every
     avoidance rule we tried just shuffled the fight around. */
  const R = Math.max(last.r * S.view.scale, 1);
  const cx = (a.x + b.x) / 2;
  const base = { x: cx - w / 2, y: a.y + R + 10, w, h: 20 };
  for (let guard = 0; guard < 6; guard++) {
    const box = { x: base.x, y: base.y + guard * 21, w, h: 20 };
    if (!(taken || []).some(o => overlap(o, box))) return box;
  }
  return base;
}

/* -------------------------------------------------------------- draw ---- */
function loop() {
  draw();
  requestAnimationFrame(loop);
}

function draw() {
  const cv = $('cv'), ctx = cv.getContext('2d');
  if (!S.cw) return;
  ctx.setTransform(S.dpr, 0, 0, S.dpr, 0, 0);
  ctx.clearRect(0, 0, S.cw, S.ch);
  ctx.fillStyle = '#05060a';
  ctx.fillRect(0, 0, S.cw, S.ch);

  const { scale, ox, oy } = S.view;
  const side = W * scale;

  if (S.imgReady && S.img) {
    ctx.imageSmoothingQuality = 'high';
    ctx.drawImage(S.img, ox, oy, side, side);
  } else {
    ctx.fillStyle = '#12151d'; ctx.fillRect(ox, oy, side, side);
  }
  ctx.strokeStyle = 'rgba(255,255,255,.10)';
  ctx.lineWidth = 1;
  ctx.strokeRect(ox + .5, oy + .5, side, side);

  const reserved = hotspotBoxes(ctx);
  /* the ML layer's big percentages and peak pills are part of the reserved set,
     so drawPOIs() will never print a POI name on top of them */
  if (window.ML && ML.labelBoxes) {
    for (const b of ML.labelBoxes(S)) reserved.push(b);
  }
  /* the pull-arrow caption is placed here too (not at paint time) so that POI
     names and ring labels can dodge it as well */
  S.trajBox = trajLabelBox(ctx, reserved);
  if (S.trajBox) reserved.push(S.trajBox);
  S.ringBox = ringLabelBox(ctx, reserved);
  if (S.ringBox) reserved.push(S.ringBox);
  drawPOIs(ctx, scale, reserved);

  /* pull arrow goes UNDER the ML numbers: a dashed line crossing a sector is
     fine, a sector percentage crossed out by an arrowhead is not */
  /* pull arrow: where history says the zone moves next / ends up */
  if (S.traj && S.placed.length) {
    const last = S.placed[S.placed.length - 1];
    const a = toScreen(last.x, last.y);
    /* the head is clamped to 88 % of the circle so the arrow can never reach
       the outermost ring of 9-sector numbers */
    let dxw = S.traj.dx, dyw = S.traj.dy;
    const wl = Math.hypot(dxw, dyw);
    const maxW = last.r * 0.88;
    if (wl > maxW && wl > 0) {
      dxw *= maxW / wl; dyw *= maxW / wl;
    }
    const b = toScreen(last.x + dxw, last.y + dyw);
    Stroke.arrow(ctx, a, b, { color: 'rgba(255,138,74,.95)', width: 2.8,
                              dash: Stroke.DASH, halo: true });
    const len = Math.hypot(S.traj.dx, S.traj.dy);
    if (len > 120 && S.trajBox) {
      const txt = S.traj.final
        ? I18N.t('scout.arrowFinal', { n: Math.round(len) })
        : I18N.t('scout.arrowNext', { n: Math.round(len) });
      const box = S.trajBox;          // already de-collided in the reserve pass
      ctx.fillStyle = 'rgba(8,10,14,.86)';
      roundRect(ctx, box.x, box.y, box.w, box.h, 4); ctx.fill();
      ctx.strokeStyle = 'rgba(255,107,53,.35)'; ctx.lineWidth = 1;
      roundRect(ctx, box.x, box.y, box.w, box.h, 4); ctx.stroke();
      ctx.fillStyle = '#ffb08a';
      ctx.font = '600 11px Inter,system-ui,sans-serif';
      ctx.fillText(txt, box.x + 4, box.y + 14);
    }
  }

  /* ML probability layer — painted last so its numbers always win */
  if (window.ML) {
    ML.draw(ctx, S, [S.trajBox, S.ringBox].filter(Boolean));
  }

  /* ghost rings of the matched games — at the SAME level the prediction
     is talking about, so map and ranking can never disagree */
  if (S.matches.length && !S.playing) {
    /* These are dozens of deliberately faint rings: a dark casing here would
       smear the map into a black disc, so they keep the plain hairline. */
    for (const { m } of S.matches) {
      const ring = targetRing(m);
      if (!ring) continue;
      const p = toScreen(ring.x, ring.y);
      ctx.beginPath();
      ctx.arc(p.x, p.y, Math.max(ring.r * scale, .5), 0, 7);
      ctx.strokeStyle = 'rgba(78,168,255,.22)';
      ctx.lineWidth = 1.1;
      ctx.stroke();
      ctx.beginPath(); ctx.arc(p.x, p.y, 2.2, 0, 7);
      ctx.fillStyle = 'rgba(255,107,53,.55)'; ctx.fill();
    }
  }

  if (S.playing) drawMatchPath(ctx, S.playing, scale);

  /* placed rings */
  const ringBoxes = reserved.slice();
  S.placed.forEach((r, i) => {
    const p = toScreen(r.x, r.y);
    const rad = r.r * scale;
    Stroke.circle(ctx, p.x, p.y, Math.max(rad, 1), {
      color: RING_COLORS[i], width: 3.0, halo: true,
    });
    ctx.beginPath(); ctx.arc(p.x, p.y, Math.max(rad, 1), 0, 7);
    ctx.fillStyle = hexA(RING_COLORS[i], .030); ctx.fill();

    Stroke.dot(ctx, p.x, p.y, 5, RING_COLORS[i], 2.5);

    /* The centre of the circle belongs to the 9-sector core percentage, so the
       ring name sits just outside the 12 o'clock arc.  Stacked rings overlap,
       so it walks further up (and finally side/under) until it is clear. */
    if (i !== S.placed.length - 1) return;
    ctx.font = '600 12px Inter,system-ui,sans-serif';
    const name = I18N.ringName(r.level);
    const w = ctx.measureText(name).width + 12;
    const lift = Math.max(rad, 1) + 8;
    let box = null;
    for (const [dx, dy] of [[0, -lift - 20], [0, -lift - 40], [0, -lift - 60],
                            [w + 14, -10], [-(w + 14), -10], [0, 26]]) {
      const b = { x: p.x + dx - w / 2, y: p.y + dy, w, h: 20 };
      if (!ringBoxes.some(o => overlap(o, b))) { box = b; break; }
    }
    if (!box) box = { x: p.x - w / 2, y: p.y - lift - 20, w, h: 20 };
    ringBoxes.push(box);
    ctx.fillStyle = 'rgba(6,8,12,.76)';
    roundRect(ctx, box.x, box.y, w, 20, 4); ctx.fill();
    ctx.font = '600 12px Inter,system-ui,sans-serif';
    ctx.textAlign = 'center';
    ctx.fillStyle = RING_COLORS[i];
    ctx.fillText(name, box.x + w / 2, box.y + 14);
    ctx.textAlign = 'start';
  });

  /* live preview of the ring that would be placed */
  if (!S.drag && S.hoverW &&
      S.nextLevel <= MAX_PLACE && S.nextLevel <= S.placed.length + 1) {
    const lvl = S.nextLevel;
    const r = radius(lvl);
    const c = clampToParent(S.hoverW.x, S.hoverW.y, lvl, r);
    const p = toScreen(c.x, c.y);
    const col = RING_COLORS[lvl - 1];
    const rad = Math.max(r * scale, 1);
    Stroke.circle(ctx, p.x, p.y, rad, {
      color: hexA(col, .95), width: 2.4, dash: Stroke.DASH, halo: .6,
    });
    ctx.beginPath(); ctx.arc(p.x, p.y, rad, 0, 7);
    ctx.fillStyle = hexA(col, .055); ctx.fill();
    Stroke.dot(ctx, p.x, p.y, 3.5, hexA(col, .95), 1.6);
  }
}

function overlap(a, b) {
  return a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h;
}

function drawMatchPath(ctx, m, scale) {
  const pts = m.rings.map(r => toScreen(r.x, r.y));

  /* ---- smooth shrink ------------------------------------------------
     When the transport is animating (S.playAnim != null) we draw a single
     interpolated ring instead of six discrete ones: centre AND radius move
     together, which is what the game actually does between rings. Rings the
     animation has already passed stay as faint "already closed" ghosts so the
     coach keeps the shape of the path. */
  if (S.playAnim != null) {
    const cur = Stroke.interpRings(m.rings, S.playAnim);
    if (!cur) return;
    const span = m.rings.length - 1;
    const pos = S.playAnim * span;

    /* path already travelled */
    const passed = [];
    for (let i = 0; i < m.rings.length; i++) {
      if (i <= Math.ceil(pos)) passed.push(pts[i]);
    }
    const head = toScreen(cur.x, cur.y);
    passed.push(head);
    if (passed.length > 1) {
      Stroke.path(ctx, passed, { color: 'rgba(255,255,255,.50)', width: 1.8,
                                 dash: [5, 4], halo: 0.5 });
    }

    /* rings already fully closed */
    m.rings.forEach((r, i) => {
      if (i >= Math.ceil(pos)) return;
      Stroke.circle(ctx, pts[i].x, pts[i].y, Math.max(r.r * scale, 1), {
        color: hexA(RING_COLORS[i % 6], .38), width: 1.4, halo: 0.25,
      });
    });

    /* the ring currently shrinking — the brightest thing on screen */
    const i = cur.f >= 1 ? cur.j : cur.i;
    const col = RING_COLORS[i % 6];
    Stroke.circle(ctx, head.x, head.y, Math.max(cur.r * scale, 1), {
      color: col, width: 3.0, halo: true,
    });
    if (cur.r > 0.5) {
      ctx.beginPath();
      ctx.arc(head.x, head.y, Math.max(cur.r * scale, 1), 0, 7);
      ctx.fillStyle = hexA(col, .07); ctx.fill();
    }
    Stroke.dot(ctx, head.x, head.y, 4, col, 2);
    ctx.font = '700 12px Inter,system-ui,sans-serif';
    const lbl = `R${m.rings[i].l}`;
    const tw = ctx.measureText(lbl).width;
    ctx.fillStyle = 'rgba(6,8,12,.80)';
    roundRect(ctx, head.x + 7, head.y - 17, tw + 8, 16, 4); ctx.fill();
    ctx.fillStyle = col;
    ctx.fillText(lbl, head.x + 11, head.y - 5);
    return;
  }

  const hasSubset = S.playLevels.size > 0;
  const pathPts = hasSubset
    ? m.rings.map((r, i) => S.playLevels.has(r.l) ? pts[i] : null).filter(Boolean)
    : pts;
  if (pathPts.length > 1) {
    Stroke.path(ctx, pathPts, { color: 'rgba(255,255,255,.55)', width: 1.9,
                                dash: Stroke.DASH, halo: 0.55 });
  }
  m.rings.forEach((r, i) => {
    const p = pts[i];
    if (hasSubset && !S.playLevels.has(r.l)) return;
    const showed = !hasSubset;
    Stroke.circle(ctx, p.x, p.y, Math.max(r.r * scale, 1), {
      color: RING_COLORS[i % 6],
      width: showed ? 2.6 : 3.2,
      halo: showed ? 0.55 : true,
    });
    if (r.r > 0.5 && hasSubset) {
      ctx.beginPath();
      ctx.arc(p.x, p.y, Math.max(r.r * scale, 1), 0, 7);
      ctx.fillStyle = hexA(RING_COLORS[i % 6], .06); ctx.fill();
    }
    Stroke.dot(ctx, p.x, p.y, 3.5, RING_COLORS[i % 6], 1.8);
    ctx.font = '600 11px Inter,system-ui,sans-serif';
    ctx.fillStyle = RING_COLORS[i % 6];
    ctx.fillText('R' + r.l, p.x + 6, p.y - 6);
  });
}

/* Where the prediction bubbles will put their captions. Computed up front so
   POI names and ring labels can steer around them instead of printing on top. */
function hotspotBoxes(ctx) {
  const out = [];
  if (!(S.layers.heat && S.matches.length && S.predPOIs && S.predPOIs.length)) return out;
  ctx.font = '600 11px Inter,system-ui,sans-serif';
  S.predPOIs.slice(0, 4).forEach(p => {
    const sp = toScreen(p.x, p.y);
    const rr = 6 + p.share * 26;
    const nm = I18N.isZh ? (p.name_zh || p.name) : p.name;
    const txt = `${nm} ${(p.share * 100).toFixed(0)}%`;
    const w = ctx.measureText(txt).width;
    out.push({ x: sp.x - w / 2 - 5, y: sp.y + rr + 2, w: w + 10, h: 17 });
  });
  return out;
}

/* POI markers + outlines, with greedy label de-collision */
function drawPOIs(ctx, scale, reserved) {
  const map = S.data.maps[S.map];
  if (!map) return;
  const pois = map.pois;
  const showNames = S.layers.poi && scale > 0.030;

  if (S.layers.poly) {
    for (const p of pois) {
      if (!p.polygon || p.polygon.length < 3) continue;
      ctx.beginPath();
      const first = toScreen(p.polygon[0][0], p.polygon[0][1]);
      ctx.moveTo(first.x, first.y);
      for (let i = 1; i < p.polygon.length; i++) {
        const s = toScreen(p.polygon[i][0], p.polygon[i][1]);
        ctx.lineTo(s.x, s.y);
      }
      ctx.closePath();
      ctx.fillStyle = 'rgba(120,150,200,.055)';
      ctx.fill();
      ctx.strokeStyle = 'rgba(140,170,220,.16)';
      ctx.lineWidth = 1;
      ctx.stroke();
    }
  }

  ctx.font = '600 11px Inter,system-ui,sans-serif';
  const boxes = (reserved || []).slice();
  for (const p of pois) {
    const sp = toScreen(p.x, p.y);
    if (sp.x < -60 || sp.x > S.cw + 60 || sp.y < -40 || sp.y > S.ch + 40) continue;
    ctx.beginPath(); ctx.arc(sp.x, sp.y, 1.9, 0, 7);
    ctx.fillStyle = 'rgba(255,255,255,.55)'; ctx.fill();
    if (!showNames) continue;

    const txt = I18N.isZh ? (p.name_zh || p.name) : p.name;
    const w = ctx.measureText(txt).width + 8;
    const h = 15;
    /* anchors around the dot, nearest first, then a wider ring: the ML layer
       reserves its big numbers, so a crowded zoom needs more escape routes.
       A POI whose name cannot be placed at all is much worse than one that is
       nudged 20 px away. */
    const cands = [
      [sp.x + 5, sp.y - 8],
      [sp.x - 5 - w, sp.y - 8],
      [sp.x - w / 2, sp.y - 8 - h - 2],
      [sp.x - w / 2, sp.y + 6],
      [sp.x + 5, sp.y - 8 - h - 3],
      [sp.x - 5 - w, sp.y - 8 - h - 3],
      [sp.x + 5, sp.y + 3],
      [sp.x - 5 - w, sp.y + 3],
      [sp.x + 8, sp.y - 8 - 2 * (h + 3)],
      [sp.x - 8 - w, sp.y - 8 - 2 * (h + 3)],
      [sp.x - w / 2, sp.y + h + 8],
      [sp.x - w / 2, sp.y - 8 - 2 * (h + 3) - 4],
    ];
    let box = null;
    for (const [x, y] of cands) {
      const b = { x, y, w, h };
      if (!boxes.some(o => overlap(o, b))) { box = b; break; }
    }
    if (!box) continue;                  // crowded: drop the label entirely
    boxes.push(box);
    ctx.fillStyle = 'rgba(6,8,12,.74)';
    roundRect(ctx, box.x, box.y, box.w, box.h, 3); ctx.fill();
    ctx.fillStyle = 'rgba(232,236,245,.85)';
    ctx.fillText(txt, box.x + 4, box.y + 11);
  }
}

function roundRect(ctx, x, y, w, h, r) {
  ctx.beginPath();
  ctx.moveTo(x + r, y); ctx.arcTo(x + w, y, x + w, y + h, r);
  ctx.arcTo(x + w, y + h, x, y + h, r); ctx.arcTo(x, y + h, x, y, r);
  ctx.arcTo(x, y, x + w, y, r); ctx.closePath();
}

function drawArrow(ctx, a, b, color, w) {
  const dx = b.x - a.x, dy = b.y - a.y, len = Math.hypot(dx, dy);
  if (len < 6) return;
  const ux = dx / len, uy = dy / len;
  const head = Math.min(16, len * 0.35);
  ctx.beginPath();
  ctx.moveTo(a.x, a.y);
  ctx.lineTo(b.x - ux * head, b.y - uy * head);
  ctx.strokeStyle = color; ctx.lineWidth = w;
  ctx.setLineDash([9, 6]); ctx.stroke(); ctx.setLineDash([]);
  ctx.beginPath();
  ctx.moveTo(b.x, b.y);
  ctx.lineTo(b.x - ux * head - uy * head * 0.5, b.y - uy * head + ux * head * 0.5);
  ctx.lineTo(b.x - ux * head + uy * head * 0.5, b.y - uy * head - ux * head * 0.5);
  ctx.closePath();
  ctx.fillStyle = color; ctx.fill();
}

function hexA(hex, a) {
  const n = parseInt(hex.slice(1), 16);
  return `rgba(${(n >> 16) & 255},${(n >> 8) & 255},${n & 255},${a})`;
}

function esc(s) {
  return String(s == null ? '' : s)
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

/* -------------------------------------------------------- interaction --- */
function bindUI() {
  const cv = $('cv'), stage = $('stage');

  cv.addEventListener('wheel', e => {
    e.preventDefault();
    const f = e.deltaY < 0 ? 1.14 : 1 / 1.14;
    const rect = cv.getBoundingClientRect();
    const mx = e.clientX - rect.left, my = e.clientY - rect.top;
    const before = toWorld(mx, my);
    S.view.scale = Math.max(0.05, Math.min(2.4, S.view.scale * f));
    S.view.ox = mx - before.x * S.view.scale;
    S.view.oy = my - before.y * S.view.scale;
  }, { passive: false });

  cv.addEventListener('pointerdown', e => {
    if (e.pointerType === 'mouse' && e.button !== 0) return;
    const rect = cv.getBoundingClientRect();
    const mx = e.clientX - rect.left, my = e.clientY - rect.top;
    try { cv.setPointerCapture(e.pointerId); } catch (err) { /* ignore */ }
    const hit = hitPlaced(mx, my);
    if (hit >= 0) {
      S.drag = { mode: 'center', idx: hit, id: e.pointerId, moved: false };
      stage.classList.add('centering');
    } else {
      S.drag = { mode: 'pan', id: e.pointerId, sx: e.clientX, sy: e.clientY,
                 ox: S.view.ox, oy: S.view.oy, moved: false };
      stage.classList.add('dragging');
    }
  });

  cv.addEventListener('pointermove', e => {
    const rect = cv.getBoundingClientRect();
    const mx = e.clientX - rect.left, my = e.clientY - rect.top;
    const w = toWorld(mx, my);
    S.hoverW = w;
    updateCursor(w);

    if (!S.drag) return;
    if (S.drag.mode === 'pan') {
      const dx = e.clientX - S.drag.sx, dy = e.clientY - S.drag.sy;
      if (Math.abs(dx) + Math.abs(dy) > 3) S.drag.moved = true;
      S.view.ox = S.drag.ox + dx; S.view.oy = S.drag.oy + dy;
    } else {
      S.drag.moved = true;
      moveCentre(S.drag.idx, w.x, w.y);
      if (performance.now() - S.lastSearch > 70) search();
    }
  });

  const endDrag = e => {
    const d = S.drag;
    S.drag = null;
    stage.classList.remove('dragging', 'centering');
    if (!d) return;
    if (d.mode === 'pan' && !d.moved) {
      const rect = cv.getBoundingClientRect();
      const w = toWorld(e.clientX - rect.left, e.clientY - rect.top);
      placeRing(w.x, w.y);
    } else {
      search();
    }
  };
  cv.addEventListener('pointerup', endDrag);
  cv.addEventListener('pointercancel', endDrag);

  cv.addEventListener('pointerleave', e => {
    if (e.pointerType === 'touch') return;
    S.hoverW = null;
  });

  cv.addEventListener('dblclick', () => fitView());

  for (const b of $('levelRow').children) {
    b.onclick = () => setLevel(+b.dataset.lvl);
  }
  $('btnUndo').onclick = () => {
    S.placed.pop();
    S.nextLevel = Math.max(1, S.placed.length + 1);
    refreshAll();
  };
  $('btnClear').onclick = () => {
    S.placed = []; S.nextLevel = 1;
    closeReplay();
    refreshAll();
  };
  $('btnFit').onclick = () => fitView();

  $('tol').oninput = e => {
    S.tol = +e.target.value / 100;
    $('tolVal').textContent = e.target.value + '%';
    search();
  };

  for (const b of $('targetSeg').children) {
    b.onclick = () => {
      S.predTarget = b.dataset.target;
      for (const x of $('targetSeg').children) x.classList.toggle('on', x === b);
      search();
    };
  }

  bindToggle('tgPoi', 'poi');
  bindToggle('tgPoly', 'poly');
  bindToggle('tgHeat', 'heat');
  bindToggle('tgBlind', 'blind');

  $('rbClose').onclick = closeReplay;

  for (const b of document.querySelectorAll('#langSw button')) {
    b.classList.toggle('on', b.dataset.lang === I18N.lang);
    b.onclick = () => { if (b.dataset.lang !== I18N.lang) I18N.setLang(b.dataset.lang); };
  }
  for (const a of document.querySelectorAll('.shell-nav a[data-nav]')) {
    a.onclick = e => { e.preventDefault(); I18N.go(a.getAttribute('href')); };
  }

  window.addEventListener('resize', () => {
    const wasFit = Math.abs(S.view.scale - Math.min(S.cw, S.ch) / W * 0.94) < 1e-9;
    resize();
    if (wasFit) fitView();
  });

  window.addEventListener('keydown', e => {
    if (!S.playing) {
      if (e.key === 'Escape') { S.placed = []; S.nextLevel = 1; refreshAll(); }
      return;
    }
    if (e.key === 'Escape') { closeReplay(); }
    else if (e.key === 'ArrowLeft' || e.key === 'ArrowRight') {
      e.preventDefault();
      const maxL = S.playing.rings.length;
      const cur = S.playLevel;
      let next = cur + (e.key === 'ArrowRight' ? 1 : -1);
      next = Math.max(0, Math.min(maxL, next));
      setPlayLevel(next);
    }
  });
}

function bindToggle(id, key) {
  const b = $(id);
  b.classList.toggle('on', S.layers[key]);
  b.onclick = () => {
    S.layers[key] = !S.layers[key];
    b.classList.toggle('on', S.layers[key]);
    try { localStorage.setItem('algs.layers', JSON.stringify(S.layers)); } catch (e) { /* ignore */ }
  };
}

function restoreLayers() {
  try {
    const raw = localStorage.getItem('algs.layers');
    if (raw) Object.assign(S.layers, JSON.parse(raw));
  } catch (e) { /* ignore */ }
}

function hitPlaced(mx, my) {
  for (let i = S.placed.length - 1; i >= 0; i--) {
    const s = toScreen(S.placed[i].x, S.placed[i].y);
    if ((s.x - mx) ** 2 + (s.y - my) ** 2 <= 15 * 15) return i;
  }
  return -1;
}

function updateCursor(w) {
  const poi = poiAt(w.x, w.y);
  S.hoverPoi = poi;
  const where = poi
    ? I18N.t('scout.cursorPoi', { poi: I18N.poiName(poi) })
    : I18N.t('scout.cursorFree');
  $('cursorPos').textContent = where;
}

boot();