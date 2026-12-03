'use strict';
/* =========================================================================
   ALGS · 猜圈训练 (Ring Quiz) — page 3, standalone
   -------------------------------------------------------------------------
   One game is drawn from the 2026 pro pool: its real Ring 1 (+ Ring 2 in
   normal difficulty) is placed on the map, and the user has to put down a
   circle of *real final-ring size* where they think the game ends.

   Why a circle and not a point: a click gives a coordinate, but the thing an
   IGL actually calls is a zone — "we hold the west side of Lightning Rod".
   A final-ring-sized disc carries both the centre and how big a zone that is,
   so the score can talk about "off by 1.8 final rings" instead of pixels.

   The radius handed to the player is the map's median real R5 safe-zone
   radius: R6 is a 0-radius collapse point, R5 is the last ring with area.
   The crosshair at the centre of the preview disc is the R6 collapse point.

   Zero spoilers while asking: no winner, no date, no ML, no history list.
   ========================================================================= */

const W = 16384;
const RING_COLORS = ['#4ea8ff', '#38d39f', '#ffb020', '#ff6b35', '#e8508b', '#c46bff'];
const C_GUESS = '#4ef0c8';       // user's circle
const C_ACTUAL = '#ff6b35';      // real final
const REGION_ORDER = ['NA', 'EMEA', 'APAC_N', 'APAC_S', 'Global'];

const S = {
  data: null, scope: null,
  map: null,
  diff: 'normal',                 // 'normal' = R1+R2, 'hard' = R1 only
  view: { scale: .22, ox: 0, oy: 0 },
  img: null, imgReady: false,
  radii: {},
  placed: [],                     // known real rings [{level,x,y,r}]
  phase: 'ask',                   // 'ask' | 'reveal'
  match: null,
  hoverW: null, hoverPoi: null,
  preview: null,                  // {x,y,r} clamped preview disc
  guess: null,                    // {x,y,r}
  result: null,                   // {grade, score, dist, widths, overlap, poi}
  layers: { poi: true, poly: true, ml: false, heat: true },
  mlReady: null,                  // null unknown / true / false
  rep: { mode: 'compare', level: 0, anim: null },
  playing: null, player: null,
  log: [],                        // recent rounds [{id,map,diff,poi,grade,score,guess,...}]
  activeLogIdx: -1,
  stats: { n: 0, inside: 0, streak: 0, best: 0, sum: 0 },
  lastId: null,
  drag: null,
  cw: 1, ch: 1, dpr: 1,
};

const $ = id => document.getElementById(id);
const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
const toScreen = (x, y) => ({ x: S.view.ox + x * S.view.scale, y: S.view.oy + y * S.view.scale });
const toWorld = (px, py) => ({ x: (px - S.view.ox) / S.view.scale, y: (py - S.view.oy) / S.view.scale });

/* ------------------------------------------------------------- boot ---- */
async function boot() {
  I18N.applyStatic();
  document.title = I18N.t('qz.pagetitle');

  S.data = await loadData();
  S.scope = S.data.scope || {};
  window.RING_SCOPE = S.scope;

  const codes = Object.keys(S.data.maps);
  const want = I18N.paramMap() || I18N.storedMap();
  if (want && codes.includes(want)) S.map = want;
  else if (codes.includes('mp_rr_tropic_island_mu2')) S.map = 'mp_rr_tropic_island_mu2';
  else S.map = codes[0];
  I18N.rememberMap(S.map);
  S.radii = computeRadii(S.map);

  restoreState();
  buildScopeLine();
  buildMapChips();
  buildDiffSeg();
  buildLayers();
  buildLegend();
  bindUI();

  resize();
  await loadMap(S.map);
  newQuestion();

  if (window.ML) {
    S.predTarget = 'final';
    ML.init(S);
    setTimeout(checkMl, 1400);
  }
  requestAnimationFrame(loop);
}

async function loadData() {
  if (window.RING_DATA) return window.RING_DATA;
  const res = await fetch('data.json', { cache: 'no-store' });
  if (!res.ok) throw new Error('HTTP ' + res.status);
  return await res.json();
}

function buildScopeLine() {
  $('srcLine').textContent = I18N.t('qz.src', { n: S.data.matches.length });
  const sc = S.scope;
  const lg = (sc.stage_tags || []).map(x => (I18N.isZh ? x.zh : x.en) + ' ' + x.n).join(' · ');
  $('scopeLine').innerHTML = I18N.t('scope.season') + ' · ' +
    I18N.t('scope.line', {
      n: '<b>' + S.data.matches.length + '</b>',
      m: '<b>' + Object.keys(S.data.maps).length + '</b>',
      from: sc.date_from || '—', to: sc.date_to || '—',
    });
  $('scopeLine').title = lg;
}

/* ------------------------------------------------------- geometry --------- */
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
const radiusOf = l => S.radii[l] || S.radii[5] || 320;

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
  for (const p of pois) {
    if (Math.abs(p.x - x) > 4200 || Math.abs(p.y - y) > 4200) continue;
    if (pointInPoly(x, y, p.polygon)) return p;
  }
  return null;
}
function poiById(id) { return poiIn(S.map, id); }
function poiIn(code, id) {
  const mp = S.data.maps[code];
  if (!mp) return null;
  return mp.pois.find(p => p.id === id) || null;
}

/* ------------------------------------------------------- view ------------ */
function loadMap(code) {
  return new Promise(res => {
    S.imgReady = false;
    const im = new Image();
    im.onload = () => { S.img = im; S.imgReady = true; res(); };
    im.onerror = () => { S.img = null; S.imgReady = false; res(); };
    im.src = 'maps/' + code + '.jpg';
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
/* zoom so the smallest known ring fills ~72 % of the unobstructed area */
function fitToConstrain(reserveBottom) {
  const c = S.placed[S.placed.length - 1];
  if (!c) { fitView(); return; }
  const padB = Math.max(0, reserveBottom || 0);
  const availH = Math.max(120, S.ch - padB);
  const want = Math.min(S.cw, availH) * 0.72 / (2 * Math.max(c.r, 1));
  S.view.scale = Math.max(0.045, Math.min(2.2, want));
  S.view.ox = S.cw / 2 - c.x * S.view.scale;
  S.view.oy = availH / 2 - c.y * S.view.scale;
}

/* ------------------------------------------------------- question -------- */
function pool() {
  return S.data.matches.filter(m =>
    m.map === S.map && m.rings && m.rings.length >= 5 &&
    m.rings.some(r => r.l === 1) && m.rings.some(r => r.l === 5));
}

function newQuestion() {
  const cands = pool();
  if (!cands.length) return;
  const pick = cands.length > 1 ? cands.filter(m => m.id !== S.lastId) : cands;
  const m = pick[Math.floor(Math.random() * pick.length)];
  S.lastId = m.id;
  S.match = m;
  S.phase = 'ask';
  S.guess = null;
  S.result = null;
  S.activeLogIdx = -1;
  S.preview = null;
  S.hoverW = null;
  S.rep = { mode: 'compare', level: 0, anim: null };
  if (S.player) S.player.stop();

  const r1 = m.rings.find(r => r.l === 1);
  S.placed = [{ level: 1, x: r1.x, y: r1.y, r: r1.r }];
  if (S.diff === 'normal') {
    const r2 = m.rings.find(r => r.l === 2);
    if (r2) S.placed.push({ level: 2, x: r2.x, y: r2.y, r: r2.r });
  }
  $('replayBar').classList.remove('show');
  $('legend').style.display = '';
  $('btnNext').hidden = true;
  fitToConstrain();
  buildLegend();
  renderResCard();
  renderStat();
  renderLog();
  if (window.ML && S.layers.ml) ML.request(S);
  publish();
}

/* real final ring of the current game */
function realFinal() {
  const rs = S.match ? S.match.rings : [];
  const r5 = rs.find(r => r.l === 5) || rs[rs.length - 1];
  const r6 = rs.find(r => r.l === 6) || r5;
  return { r5, dot: { x: r6.x, y: r6.y, poi_id: r6.poi_id }, l6: !!rs.find(r => r.l === 6) };
}

/* ------------------------------------------------------- submit ---------- */
function submitGuess() {
  if (S.phase !== 'ask' || !S.preview) return;
  const g = { x: S.preview.x, y: S.preview.y, r: S.preview.r };
  const { r5, dot } = realFinal();
  const d = Math.hypot(g.x - r5.x, g.y - r5.y);
  const r = r5.r || g.r;

  const gPoi = poiAt(g.x, g.y);
  const aPoi = poiById(dot.poi_id != null ? dot.poi_id : r5.poi_id);
  const samePoi = !!(gPoi && aPoi && gPoi.id === aPoi.id);

  let grade;
  if (Math.hypot(g.x - dot.x, g.y - dot.y) <= g.r) grade = 'inside';
  else if (d < g.r + r) grade = 'overlap';
  else if (samePoi) grade = 'overlap';
  else grade = 'offset';

  const sigma = 2.6 * r;
  let score = Math.round(100 * Math.exp(-0.5 * (d / sigma) * (d / sigma)));
  /* naming the right compound is a real read even when the centre is off:
     an 11-point "overlap" would contradict the grade it was given */
  if (samePoi) score = Math.max(score, 60);

  S.guess = g;
  S.result = {
    grade, score, dist: d,
    widths: d / (2 * r),
    overlap: lensRatio(d, (g.r + r) / 2),
    poi: aPoi, samePoi, guessPoi: gPoi,
  };
  S.phase = 'reveal';

  /* stats */
  const st = S.stats;
  st.n += 1;
  st.sum += score;
  if (grade === 'inside') { st.inside += 1; st.streak += 1; st.best = Math.max(st.best, st.streak); }
  else st.streak = 0;
  saveState();

  S.log.unshift({
    id: S.match.id,
    map: S.map,
    diff: S.diff,
    poi: aPoi ? aPoi.id : null,
    grade,
    score,
    guess: { x: Math.round(g.x), y: Math.round(g.y), r: Math.round(g.r) },
    dist: Math.round(d),
    widths: +(d / (2 * r)).toFixed(2),
    overlap: +lensRatio(d, (g.r + r) / 2).toFixed(1),
    samePoi,
  });
  S.log = S.log.slice(0, 10);
  S.activeLogIdx = 0;
  saveState();

  openReplay();
  fitToConstrain(S.cw <= 900 ? 115 : 155);
  buildLegend();
  $('btnNext').hidden = false;
  renderResCard();
  renderStat();
  renderLog();
  publish();
}

function lensRatio(d, r) {
  if (r <= 0) return 0;
  if (d <= 0) return 100;
  if (d >= 2 * r) return 0;
  const a = 2 * r * r * Math.acos(d / (2 * r)) - (d / 2) * Math.sqrt(4 * r * r - d * d);
  return clamp(a / (Math.PI * r * r) * 100, 0, 100);
}

/* ------------------------------------------------------- replay ---------- */
function openReplay() {
  const m = S.match;
  if (!m) return;
  S.playing = m;
  if (!S.player) {
    S.player = Stroke.player({
      rings: () => (S.playing ? S.playing.rings : []),
      onFrame: t => {
        if (S.rep.mode !== 'all') { S.rep.mode = 'all'; renderRepSteps(); }
        S.rep.anim = t;
      },
      onLevel: l => { S.rep.anim = null; S.rep.level = l; },
      onState: () => renderRepSteps(),
    });
    Stroke.mountTransport(S.player);
  }
  S.player.stop();
  S.rep = { mode: 'compare', level: 0, anim: null };
  $('replayBar').classList.add('show');
  /* on a phone the transport is full-width and would sit on the legend */
  $('legend').style.display = 'none';
  renderRepInfo();
  renderRepSteps();
}

function setRepCompare() {
  if (S.player) S.player.stop();
  S.rep = { mode: 'compare', level: 0, anim: null };
  renderRepSteps();
}
function setRepLevel(l) {
  if (S.player) S.player.stop();
  S.rep = { mode: 'level', level: l, anim: null };
  renderRepSteps();
}

function renderRepInfo() {
  const m = S.match;
  if (!m) { $('rbInfo').innerHTML = ''; return; }
  const fin = realFinal();
  const poi = fin.poi || I18N.ringPoi(fin.r5);
  $('rbInfo').innerHTML =
    '<b>' + esc(m.date || '—') + '</b> · ' + esc(I18N.regionName(m.region)) + ' · ' +
    esc(I18N.stageName(m.stage_tag || m.league)) + ' · ' + esc(I18N.dayLabel(m)) + '<br>' +
    I18N.t('scout.winner') + ' <b>' + esc(m.winner || '—') + '</b> · ' +
    I18N.t('scout.finalPoi') + ' <b>' + esc(poi) + '</b>';
}

function renderRepSteps() {
  const steps = $('rbSteps');
  if (!steps) return;
  steps.innerHTML = '';
  const m = S.match;
  if (!m) return;
  const mk = (label, on, fn) => {
    const b = document.createElement('button');
    b.textContent = label;
    b.className = on ? 'on' : '';
    b.onclick = fn;
    steps.appendChild(b);
  };
  mk(I18N.t('qz.rep.compare'), S.rep.mode === 'compare', setRepCompare);
  m.rings.forEach(r => {
    const on = S.rep.mode === 'level' && S.rep.level === r.l;
    mk('R' + r.l, on, () => setRepLevel(r.l));
  });
  if (S.player && S.player.onUi) S.player.onUi();
}

/* ------------------------------------------------------- panel ----------- */
function renderStat() {
  const st = S.stats;
  const hit = st.n ? Math.round(st.inside / st.n * 100) : 0;
  const avg = st.n ? Math.round(st.sum / st.n) : 0;
  $('qStat').innerHTML =
    qs(I18N.t('qz.stat.n'), st.n) +
    qs(I18N.t('qz.stat.hit'), hit + '<small>%</small>') +
    qs(I18N.t('qz.stat.streak'), st.streak) +
    qs(I18N.t('qz.stat.avg'), avg);
}
function qs(k, v) {
  return '<div class="qs"><div class="k">' + esc(k) + '</div><div class="v">' + v + '</div></div>';
}

function renderResCard() {
  const el = $('resCard');
  if (S.phase === 'ask') {
    const poi = S.hoverPoi ? I18N.poiName(S.hoverPoi) : '';
    el.innerHTML = '<div class="qr-empty">' + esc(I18N.t('qz.res.guide')) + '</div>' +
      (poi ? '<div class="qr-note">' + esc(I18N.t('qz.res.poi', { poi })) + '</div>' : '');
    return;
  }
  const R = S.result;
  if (!R) { el.innerHTML = ''; return; }
  const gkey = R.grade;                       // inside | overlap | offset
  const gname = I18N.t('qz.grade.' + gkey);
  const cls = gkey === 'inside' ? 'g-inside' : gkey === 'overlap' ? 'g-overlap' : 'g-offset';

  let note = '';
  if (R.review) note = '';
  else if (gkey === 'inside') note = I18N.t('qz.grade.inside.note');
  else if (gkey === 'overlap') {
    const pct = Math.round(R.overlap);
    if (R.samePoi && R.poi) {
      note = I18N.t('qz.grade.overlap.same', { poi: I18N.poiName(R.poi) });
      if (pct >= 5) note += ' · ' + I18N.t('qz.grade.overlap.ratio', { p: pct });
    } else {
      note = I18N.t('qz.grade.overlap.note') + ' · ' + I18N.t('qz.grade.overlap.ratio', { p: pct });
    }
  } else {
    note = I18N.t('qz.grade.offset.note', { n: R.widths.toFixed(1) });
  }

  const actPoi = R.poi ? I18N.poiName(R.poi) : '—';
  const m = S.match;
  const src = I18N.t('qz.actual.src', {
    date: m.date || '—',
    stage: I18N.stageName(m.stage_tag || m.league),
    region: I18N.regionName(m.region),
    winner: m.winner || '—',
  });

  let mlBlock = '';
  if (S.layers.ml) {
    mlBlock = '<div class="qr-note">' + esc(I18N.t('qz.ml.note')) +
      (S.mlReady === false ? ' · ' + esc(I18N.t('ml.offline')) : '') + '</div>';
  }

  el.innerHTML =
    '<div class="qr-head">' +
      '<span class="qgrade ' + cls + '">' + esc(gname) + '</span>' +
      '<span class="qscore">' + R.score + '<small>' + esc(I18N.t('qz.score.unit')) + '</small></span>' +
    '</div>' +
    '<div class="qr-line">' + esc(I18N.t('qz.actual.poi', { poi: actPoi })) + '</div>' +
    (note ? '<div class="qr-note">' + esc(note) + '</div>' : '') +
    '<div class="qr-line"><span class="muted">' + esc(src) + '</span></div>' +
    mlBlock +
    '<div class="qbtns"><button class="btn sm" id="resNext">' + esc(I18N.t('qz.res.next')) + '</button></div>';

  const nb = $('resNext');
  if (nb) nb.onclick = newQuestion;
}

function renderLog() {
  const el = $('qLog');
  $('logNote').textContent = S.log.length ? String(S.log.length) : '—';
  if (!S.log.length) {
    el.innerHTML = '<div class="qempty">' + esc(I18N.t('qz.log.empty')) + '</div>';
    return;
  }
  const short = { mp_rr_tropic_island_mu2: 'SP', mp_rr_desertlands_hu: 'WE', mp_rr_district: 'ED', mp_rr_olympus_mu3: 'OLY' };
  el.innerHTML = S.log.map((e, i) => {
    const poi = e.poi != null ? poiIn(e.map, e.poi) : null;
    const nm = poi ? I18N.poiName(poi) : '—';
    const cls = e.grade === 'inside' ? 'i' : e.grade === 'overlap' ? 'o' : '';
    return '<div class="qlrow' + (i === S.activeLogIdx && S.phase === 'reveal' ? ' on' : '') + '" data-i="' + i + '">' +
      '<span class="m">' + short[e.map] + '</span>' +
      '<span class="p">' + esc(nm) + '</span>' +
      '<span class="s ' + cls + '">' + e.score + '</span></div>';
  }).join('');
  for (const node of el.children) {
    node.onclick = async () => {
      const idx = +node.dataset.i;
      const e = S.log[idx];
      const m = S.data.matches.find(x => x.id === e.id);
      if (!m) return;
      if (e.map && e.map !== S.map && S.data.maps[e.map]) {
        S.map = e.map;
        I18N.rememberMap(e.map);
        S.radii = computeRadii(e.map);
        buildMapChips();
        await loadMap(e.map);
      }
      S.match = m;
      S.phase = 'reveal';
      S.activeLogIdx = idx;
      const useDiff = e.diff || S.diff;
      const r1 = m.rings.find(r => r.l === 1);
      S.placed = [{ level: 1, x: r1.x, y: r1.y, r: r1.r }];
      const r2 = m.rings.find(r => r.l === 2);
      if (useDiff === 'normal' && r2) S.placed.push({ level: 2, x: r2.x, y: r2.y, r: r2.r });

      const hasGuess = e.guess && typeof e.guess.x === 'number' && typeof e.guess.y === 'number';
      S.guess = hasGuess ? { x: e.guess.x, y: e.guess.y, r: e.guess.r || radiusOf(5) } : null;
      const aPoi = e.poi != null ? poiIn(e.map, e.poi) : null;
      if (hasGuess) {
        const { r5 } = realFinal();
        const r = r5.r || S.guess.r;
        const d = typeof e.dist === 'number' ? e.dist : Math.hypot(S.guess.x - r5.x, S.guess.y - r5.y);
        S.result = {
          grade: e.grade,
          score: e.score,
          dist: d,
          widths: typeof e.widths === 'number' ? e.widths : d / (2 * r),
          overlap: typeof e.overlap === 'number' ? e.overlap : lensRatio(d, (S.guess.r + r) / 2),
          poi: aPoi,
          samePoi: !!e.samePoi,
          review: false,
        };
      } else {
        S.result = { grade: e.grade, score: e.score, dist: 0, widths: 0, overlap: 0,
                     poi: aPoi, review: true };
      }
      openReplay();
      fitToConstrain(S.cw <= 900 ? 115 : 155);
      buildLegend();
      if (window.ML && S.layers.ml) ML.request(S);
      $('btnNext').hidden = false;
      renderResCard(); renderLog(); publish();
    };
  }
}

/* --------------------------------------------------------------- layers -- */
function buildMapChips() {
  const el = $('mapChips');
  el.innerHTML = '';
  for (const code of Object.keys(S.data.maps)) {
    const m = S.data.maps[code];
    const n = S.data.matches.filter(x => x.map === code).length;
    const b = document.createElement('button');
    b.className = 'chip' + (code === S.map ? ' on' : '');
    b.innerHTML = '<span>' + esc(I18N.mapName(m)) + '</span><span class="n">' + n + '</span>';
    b.onclick = async () => {
      if (S.map === code) return;
      S.map = code;
      I18N.rememberMap(code);
      S.radii = computeRadii(code);
      for (const x of el.children) x.classList.remove('on');
      b.classList.add('on');
      await loadMap(code);
      newQuestion();
    };
    el.appendChild(b);
  }
}

function buildDiffSeg() {
  const seg = $('diffSeg');
  for (const b of seg.children) {
    b.classList.toggle('on', b.dataset.diff === S.diff);
    b.onclick = () => {
      if (S.diff === b.dataset.diff) return;
      S.diff = b.dataset.diff;
      for (const x of seg.children) x.classList.toggle('on', x === b);
      newQuestion();
    };
  }
}

function restoreState() {
  try {
    const raw = localStorage.getItem('algs.quiz.layers');
    if (raw) Object.assign(S.layers, JSON.parse(raw));
  } catch (e) { /* ignore */ }
  try {
    const raw = localStorage.getItem('algs.quiz.stats');
    if (raw) Object.assign(S.stats, JSON.parse(raw));
    const lg = localStorage.getItem('algs.quiz.log');
    if (lg) S.log = JSON.parse(lg) || [];
  } catch (e) { /* ignore */ }
}
function saveState() {
  try {
    localStorage.setItem('algs.quiz.stats', JSON.stringify(S.stats));
    localStorage.setItem('algs.quiz.log', JSON.stringify(S.log));
  } catch (e) { /* ignore */ }
}

function buildLayers() {
  const bind = (id, key) => {
    const b = $(id);
    if (!b) return;
    b.classList.toggle('on', !!S.layers[key]);
    b.onclick = () => {
      S.layers[key] = !S.layers[key];
      b.classList.toggle('on', S.layers[key]);
      try { localStorage.setItem('algs.quiz.layers', JSON.stringify(S.layers)); } catch (e) { /* ignore */ }
      if (key === 'ml' && S.layers.ml && window.ML) ML.request(S);
      if (key === 'ml') renderResCard();
    };
  };
  bind('tgPoi', 'poi');
  bind('tgPoly', 'poly');
  bind('tgMl', 'ml');
  const ml = $('tgMl');
  if (ml && S.layers.ml === undefined) ml.classList.remove('on');
}

function checkMl() {
  const on = window.ML && ML.state && ML.state.online;
  S.mlReady = on ? true : false;
  const b = $('tgMl');
  if (b) {
    b.disabled = false;
    b.title = on ? '' : I18N.t('ml.offline');
  }
  if (S.phase === 'reveal') renderResCard();
}

function buildLegend() {
  const el = $('legend');
  const rows = [];
  const row = (col, label, dash) => {
    const i = dash ? ' style="background:transparent;border-top:3px dashed ' + col + '"' : ' style="background:' + col + '"';
    return '<div class="qlg"><i' + i + '></i><span>' + esc(label) + '</span></div>';
  };
  rows.push(row('#4ea8ff', I18N.t('ring.1')));
  if (S.diff === 'normal') rows.push(row('#38d39f', I18N.t('ring.2')));
  rows.push(row(C_GUESS, I18N.t('qz.map.guess'), true));
  if (S.phase === 'reveal') rows.push(row(C_ACTUAL, I18N.t('qz.map.actual')));
  el.innerHTML = rows.join('');
}

/* ------------------------------------------------------------- draw ------ */
function loop() { draw(); requestAnimationFrame(loop); }

function draw() {
  const cv = $('cv');
  if (!cv) return;
  const ctx = cv.getContext('2d');
  ctx.setTransform(S.dpr, 0, 0, S.dpr, 0, 0);
  ctx.clearRect(0, 0, S.cw, S.ch);
  ctx.fillStyle = '#06080c';
  ctx.fillRect(0, 0, S.cw, S.ch);

  /* map image */
  if (S.imgReady && S.img) {
    const side = W * S.view.scale;
    ctx.imageSmoothingEnabled = true;
    ctx.drawImage(S.img, S.view.ox, S.view.oy, side, side);
  }

  const reserved = [];

  /* ML overlay (under the rings, softened so guess/actual stay clear) */
  if (S.phase === 'reveal' && S.layers.ml && window.ML) {
    S.layers.heat = true;
    ctx.save();
    ctx.globalAlpha = 0.72;
    ML.draw(ctx, S, reserved);
    ctx.restore();
    if (ML.labelBoxes) {
      for (const b of ML.labelBoxes(S)) reserved.push(b);
    }
  }

  if (S.layers.poly) drawPOIPolys(ctx);
  if (S.layers.poi) drawPOINames(ctx, reserved);

  drawPathRings(ctx, reserved);
  if (S.phase === 'reveal') drawReveal(ctx, reserved);
  if (S.phase === 'ask') drawPreview(ctx, reserved);

  publish();
}

function drawPOIPolys(ctx) {
  const pois = S.data.maps[S.map].pois;
  ctx.save();
  ctx.lineWidth = 1;
  ctx.strokeStyle = 'rgba(180,200,235,.20)';
  for (const p of pois) {
    ctx.beginPath();
    p.polygon.forEach((pt, i) => {
      const s = toScreen(pt[0], pt[1]);
      i ? ctx.lineTo(s.x, s.y) : ctx.moveTo(s.x, s.y);
    });
    ctx.closePath();
    ctx.stroke();
  }
  ctx.restore();
}

function drawPOINames(ctx, reserved) {
  if (S.view.scale < 0.105) return;
  const pois = S.data.maps[S.map].pois;
  const boxes = reserved || [];
  ctx.save();
  ctx.font = '600 12px Inter,system-ui,sans-serif';
  ctx.textAlign = 'center';
  ctx.textBaseline = 'middle';
  for (const p of pois) {
    const s = toScreen(p.x, p.y);
    if (s.x < -40 || s.y < -20 || s.x > S.cw + 40 || s.y > S.ch + 20) continue;
    const nm = I18N.poiName(p);
    const w = ctx.measureText(nm).width + 8;
    const b = { x: s.x - w / 2, y: s.y - 8, w, h: 16 };
    if (boxes.some(o => o.x < b.x + b.w && b.x < o.x + o.w && o.y < b.y + b.h && b.y < o.y + o.h)) continue;
    ctx.lineWidth = 3;
    ctx.strokeStyle = 'rgba(0,0,0,.72)';
    ctx.strokeText(nm, s.x, s.y);
    ctx.fillStyle = 'rgba(226,236,252,.86)';
    ctx.fillText(nm, s.x, s.y);
  }
  ctx.restore();
}

/* the ring path, depending on the replay state */
function drawPathRings(ctx, reserved) {
  const m = S.match;
  if (!m) return;
  const rep = S.rep;
  let rings = [];
  if (S.phase === 'ask') {
    rings = S.placed.slice();
  } else if (rep.mode === 'compare') {
    rings = m.rings.filter(r => r.l <= 2);
  } else if (rep.mode === 'level') {
    rings = m.rings.filter(r => r.l <= rep.level);
  } else if (rep.anim != null) {
    const cur = Stroke.interpRings(m.rings, rep.anim);
    if (cur) {
      rings = m.rings.filter(r => r.l < cur.j).map(r => ({ l: r.l, x: r.x, y: r.y, r: r.r }));
      const a = toScreen(cur.x, cur.y);
      Stroke.circle(ctx, a.x, a.y, Math.max(cur.r * S.view.scale, 1),
        { color: 'rgba(255,255,255,.95)', width: 3.0, halo: true });
      rings.push({ l: cur.j, x: cur.x, y: cur.y, r: cur.r, live: true });
    }
  } else {
    rings = m.rings.slice();
  }
  for (const r of rings) {
    if (r.live) continue;
    const lv = r.l != null ? r.l : r.level;
    const c = toScreen(r.x, r.y);
    const rad = Math.max(r.r * S.view.scale, 1);
    const col = RING_COLORS[(lv - 1) % RING_COLORS.length];
    Stroke.circle(ctx, c.x, c.y, rad, { color: col, width: 2.6, halo: true });
    Stroke.dot(ctx, c.x, c.y, 3, col, 1.6);
  }
}

function drawPreview(ctx, reserved) {
  if (!S.preview) return;
  const c = toScreen(S.preview.x, S.preview.y);
  const rad = Math.max(S.preview.r * S.view.scale, 4);
  Stroke.circle(ctx, c.x, c.y, rad, { color: 'rgba(255,255,255,.92)', width: 2.4, dash: Stroke.DASH, halo: .62 });
  crosshair(ctx, c.x, c.y, 9, 'rgba(255,255,255,.95)');

  const label = S.hoverPoi ? I18N.poiName(S.hoverPoi) : I18N.t('qz.map.guess');
  pillText(ctx, c.x, c.y - rad - 16, label, 'rgba(255,255,255,.96)', 'rgba(8,10,14,.90)');
}

function drawReveal(ctx, reserved) {
  const { r5, dot } = realFinal();
  const g = S.guess;

  const ac = toScreen(r5.x, r5.y);
  const aRad = Math.max(r5.r * S.view.scale, 2);

  if (g) {
    const gc = toScreen(g.x, g.y);
    const gRad = Math.max(g.r * S.view.scale, 2);

    /* overlap lens highlight */
    const d = Math.hypot(g.x - r5.x, g.y - r5.y);
    if (d < g.r + r5.r && d > 0.01) {
      ctx.save();
      if (lensPath(ctx, gc, ac, Math.min(gRad, aRad))) {
        ctx.fillStyle = 'rgba(255,214,120,.20)';
        ctx.fill();
      }
      ctx.restore();
    }

    /* connector */
    if (d > 1) {
      Stroke.seg(ctx, gc, ac, { color: 'rgba(255,255,255,.72)', width: 1.8, dash: [6, 5], halo: .5 });
    }
  }

  /* actual final ring + collapse point */
  Stroke.circle(ctx, ac.x, ac.y, aRad, { color: C_ACTUAL, width: 3.0, halo: true });
  const dp = toScreen(dot.x, dot.y);
  crosshair(ctx, dp.x, dp.y, 8, C_ACTUAL, true);
  const rbH = $('replayBar').classList.contains('show') ? (S.cw <= 900 ? 112 : 148) : 0;
  const actualBelow = ac.y + aRad + 26 < S.ch - rbH;
  pillText(ctx, ac.x, actualBelow ? ac.y + aRad + 14 : ac.y - aRad - 14, I18N.t('qz.map.actual'), C_ACTUAL, 'rgba(8,10,14,.92)');

  /* your circle + centre (when stored) */
  if (g) {
    const gc = toScreen(g.x, g.y);
    const gRad = Math.max(g.r * S.view.scale, 2);
    Stroke.circle(ctx, gc.x, gc.y, gRad, { color: C_GUESS, width: 3.0, halo: true });
    Stroke.dot(ctx, gc.x, gc.y, 4.5, C_GUESS, 2);
    const guessAbove = gc.y - gRad - 26 > 8;
    pillText(ctx, gc.x, guessAbove ? gc.y - gRad - 14 : gc.y + gRad + 14, I18N.t('qz.map.guess'), C_GUESS, 'rgba(8,10,14,.92)');
  }
}

function lensPath(ctx, c1, c2, r) {
  const d = Math.hypot(c2.x - c1.x, c2.y - c1.y);
  if (d >= 2 * r || d <= 0.01) return false;
  const a = 2 * Math.acos(clamp(d / (2 * r), -1, 1));
  const mid = Math.atan2(c2.y - c1.y, c2.x - c1.x);
  ctx.beginPath();
  ctx.arc(c1.x, c1.y, r, mid - a / 2, mid + a / 2);
  ctx.arc(c2.x, c2.y, r, mid + Math.PI + a / 2, mid + Math.PI - a / 2, true);
  ctx.closePath();
  return true;
}

function crosshair(ctx, x, y, s, col, fill) {
  ctx.save();
  ctx.strokeStyle = 'rgba(0,0,0,.72)';
  ctx.lineWidth = 3.4;
  ctx.beginPath();
  ctx.moveTo(x - s, y); ctx.lineTo(x + s, y);
  ctx.moveTo(x, y - s); ctx.lineTo(x, y + s);
  ctx.stroke();
  ctx.strokeStyle = col;
  ctx.lineWidth = 1.8;
  ctx.beginPath();
  ctx.moveTo(x - s, y); ctx.lineTo(x + s, y);
  ctx.moveTo(x, y - s); ctx.lineTo(x, y + s);
  ctx.stroke();
  ctx.beginPath(); ctx.arc(x, y, 2.6, 0, 7);
  ctx.fillStyle = col; ctx.fill();
  ctx.restore();
}

function pillText(ctx, x, y, txt, fg, bg) {
  ctx.save();
  ctx.font = '600 12px Inter,system-ui,sans-serif';
  const w = ctx.measureText(txt).width + 14;
  const h = 20;
  const bx = clamp(x - w / 2, 4, S.cw - w - 4);
  const by = clamp(y - h / 2, 4, S.ch - h - 4);
  ctx.fillStyle = bg;
  roundRect(ctx, bx, by, w, h, 4);
  ctx.fill();
  ctx.strokeStyle = fg;
  ctx.globalAlpha = .55;
  ctx.lineWidth = 1;
  roundRect(ctx, bx, by, w, h, 4);
  ctx.stroke();
  ctx.globalAlpha = 1;
  ctx.fillStyle = fg;
  ctx.textAlign = 'center';
  ctx.textBaseline = 'middle';
  ctx.fillText(txt, bx + w / 2, by + h / 2 + .5);
  ctx.restore();
}

function roundRect(ctx, x, y, w, h, r) {
  const rr = Math.min(r, w / 2, h / 2);
  ctx.beginPath();
  ctx.moveTo(x + rr, y);
  ctx.arcTo(x + w, y, x + w, y + h, rr);
  ctx.arcTo(x + w, y + h, x, y + h, rr);
  ctx.arcTo(x, y + h, x, y, rr);
  ctx.arcTo(x, y, x + w, y, rr);
  ctx.closePath();
}

function esc(s) {
  return String(s == null ? '' : s)
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

/* ------------------------------------------------------- interaction ----- */
function previewAt(mx, my) {
  const w = toWorld(mx, my);
  const c = S.placed[S.placed.length - 1];
  const r = radiusOf(5);
  let x = w.x, y = w.y;
  if (c) {
    const maxD = Math.max(c.r - r, 0);
    const d = Math.hypot(x - c.x, y - c.y);
    if (d > maxD && d > 0) {
      const k = maxD / d;
      x = c.x + (x - c.x) * k;
      y = c.y + (y - c.y) * k;
    }
  }
  return { x, y, r };
}

function bindUI() {
  const cv = $('cv'), stage = $('stage');

  cv.addEventListener('wheel', e => {
    e.preventDefault();
    const f = e.deltaY < 0 ? 1.14 : 1 / 1.14;
    const rect = cv.getBoundingClientRect();
    const mx = e.clientX - rect.left, my = e.clientY - rect.top;
    const before = toWorld(mx, my);
    S.view.scale = clamp(S.view.scale * f, 0.045, 2.4);
    S.view.ox = mx - before.x * S.view.scale;
    S.view.oy = my - before.y * S.view.scale;
  }, { passive: false });

  cv.addEventListener('pointerdown', e => {
    if (e.pointerType === 'mouse' && e.button !== 0) return;
    try { cv.setPointerCapture(e.pointerId); } catch (err) { /* ignore */ }
    S.drag = { id: e.pointerId, sx: e.clientX, sy: e.clientY, ox: S.view.ox, oy: S.view.oy, moved: false };
    stage.classList.add('dragging');
  });

  cv.addEventListener('pointermove', e => {
    const rect = cv.getBoundingClientRect();
    const mx = e.clientX - rect.left, my = e.clientY - rect.top;
    if (S.drag) {
      const dx = e.clientX - S.drag.sx, dy = e.clientY - S.drag.sy;
      if (Math.abs(dx) + Math.abs(dy) > 3) S.drag.moved = true;
      if (S.drag.moved) {
        S.view.ox = S.drag.ox + dx;
        S.view.oy = S.drag.oy + dy;
        return;
      }
    }
    if (S.phase !== 'ask') return;
    S.preview = previewAt(mx, my);
    S.hoverW = { x: S.preview.x, y: S.preview.y };
    const p = poiAt(S.preview.x, S.preview.y);
    S.hoverPoi = p;
    renderResCard();
  });

  const endDrag = e => {
    const d = S.drag;
    S.drag = null;
    stage.classList.remove('dragging');
    if (!d) return;
    if (d.moved) return;
    /* a click, not a pan */
    if (S.phase === 'ask') {
      const rect = cv.getBoundingClientRect();
      S.preview = previewAt(e.clientX - rect.left, e.clientY - rect.top);
      submitGuess();
    }
  };
  cv.addEventListener('pointerup', endDrag);
  cv.addEventListener('pointercancel', endDrag);
  cv.addEventListener('pointerleave', e => {
    if (e.pointerType === 'touch') return;
    if (!S.drag) { S.hoverW = null; S.hoverPoi = null; }
  });

  cv.addEventListener('dblclick', () => fitToConstrain());

  $('btnNext').onclick = newQuestion;
  $('btnReset').onclick = () => {
    S.stats = { n: 0, inside: 0, streak: 0, best: 0, sum: 0 };
    S.log = [];
    saveState();
    renderStat(); renderLog();
  };
  $('rbClose').onclick = () => {
    $('replayBar').classList.remove('show');
    $('legend').style.display = '';
    if (S.player) S.player.stop();
  };

  for (const b of document.querySelectorAll('#langSw button')) {
    b.classList.toggle('on', b.dataset.lang === I18N.lang);
    b.onclick = () => { if (b.dataset.lang !== I18N.lang) I18N.setLang(b.dataset.lang); };
  }
  for (const a of document.querySelectorAll('.shell-nav a[data-nav]')) {
    a.onclick = e => { e.preventDefault(); I18N.go(a.getAttribute('href')); };
  }

  window.addEventListener('resize', () => {
    resize();
    if (S.placed.length) fitToConstrain();
  });

  window.addEventListener('keydown', e => {
    if (e.key === 'Escape') {
      if ($('replayBar').classList.contains('show')) {
        $('replayBar').classList.remove('show');
        if (S.player) S.player.stop();
      }
      return;
    }
    if ((e.key === ' ' || e.key === 'Enter') && S.phase === 'reveal') {
      e.preventDefault();
      newQuestion();
    }
  });

  I18N.onChange(() => {
    buildLegend();
    buildMapChips();
    buildDiffSeg();
    buildLayers();
    renderStat();
    renderResCard();
    renderLog();
    renderRepInfo();
    renderRepSteps();
    $('srcLine').textContent = I18N.t('qz.src', { n: S.data.matches.length });
  });
}

/* ------------------------------------------------------- debug hook ------ */
function publish() {
  const c = S.placed[S.placed.length - 1];
  window.__QUIZ__ = {
    phase: S.phase,
    diff: S.diff,
    map: S.map,
    previewR: S.preview ? S.preview.r : null,
    previewX: S.preview ? S.preview.x : null,
    previewY: S.preview ? S.preview.y : null,
    constrainR: c ? c.r : null,
    constrainX: c ? c.x : null,
    constrainY: c ? c.y : null,
    guess: S.guess,
    score: S.result ? S.result.score : null,
    grade: S.result ? S.result.grade : null,
    widths: S.result ? S.result.widths : null,
    overlap: S.result ? S.result.overlap : null,
    n: S.stats.n,
    ml: !!S.layers.ml,
    mlOnline: S.mlReady,
    logN: S.log.length,
  };
}

boot();
