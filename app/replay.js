'use strict';
/* =========================================================================
   ALGS · 2D 战术回放 (Tactical Replay) — page 4
   -------------------------------------------------------------------------
   Full-match 60-player 2D tactical playback for all 942 ALGS Year 6 pro
   matches, built for macro rotation study and weak-side scouting:
     - Streams compact per-match .bin.gz trajectories (~15 KB / match)
       with 60fps sub-frame linear interpolation across all 20 squads.
     - Highlights Focus Team (3 players + trails + squad links + hero tags)
       and optional Compare Team, while keeping the remaining 18-19 squads
       as clean low-clutter dots so strong-side vs weak-side space is
       immediately legible.
     - Real-time ring shrink synced to exact match timestamps (tStart/tEnd),
       plus optional in-browser LightGBM+MLP final-ring contour overlay.
     - Built-in "POI Specialists" textbook shortcuts + full team/POI/stage
       filters + click-on-map squad switching + URL deep-linking.
   ========================================================================= */

const W = 16384;
const C_FOCUS = '#ff6b35';       // Focus team (ALGS orange-red)
const C_COMPARE = '#4ea8ff';     // Optional compare team (blue)
const C_RING_CUR = '#e8ecf5';    // Active safe zone boundary
const C_RING_NEXT = '#38d39f';   // Next zone dashed preview
const C_FINAL = '#ffb020';       // Endgame target marker
const WOLVES_CANON = 'GuangZhou Wolves';

const OTHER_PALETTE = [
  '#7c8da8', '#8f9bb3', '#6f9eb5', '#87a89c', '#9c92b8',
  '#a69784', '#7a99b8', '#8da385', '#a3899e', '#7e9e9b',
];

const S = {
  data: null,           // RING_DATA (maps, pois, scope)
  scope: null,
  idx: null,            // replays/index.json
  map: null,
  img: null,
  imgReady: false,

  // Filters
  filterTeam: '',       // canonical team name or ''
  filterPoi: '',        // poi_en or ''
  filterStage: 'all',   // 'all' | 'S1' | 'S2' | 'playoffs'
  activeSpecKey: '',    // `${team}|${poi_en}` when clicked from specialist list
  filteredMatches: [],

  // Active loaded replay
  matchId: null,
  matchMeta: null,      // entry from idx.matches
  replay: null,         // decoded replay object
  replayCache: new Map(), // gid -> decoded replay (LRU up to 16)
  loadingReplay: false,

  // Squad focus
  focusTeam: '',        // canonical name
  compareTeam: '',      // optional 2nd canonical name
  hoverTeam: null,      // { team, sx, sy, alive }

  // Playback state
  t: 35,                // current match time in seconds
  dur: 1200,
  playing: false,
  speed: 20,            // 5 | 10 | 20 | 40
  lastTs: 0,

  // Layers
  layers: {
    poi: true,
    poly: true,
    allNames: false,
    final: true,
    ml: false,
    trail: '90',        // '90' | 'all' | '0'
  },

  // Optional ML overlay cache
  mlCache: new Map(),   // `${matchId}|${ringLevel}` -> ml result
  mlPendingKey: '',
  mlResult: null,
  mlCanvas: null,
  mlCanvasKey: '',

  // Viewport & interaction
  view: { scale: 0.05, ox: 0, oy: 0 },
  cw: 1, ch: 1, dpr: 1,
  drag: null,
  pinch: null,
  standingsTick: -1,
};

const $ = id => document.getElementById(id);
const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
const toScreen = (x, y) => ({ x: S.view.ox + x * S.view.scale, y: S.view.oy + y * S.view.scale });
const toWorld = (px, py) => ({ x: (px - S.view.ox) / S.view.scale, y: (py - S.view.oy) / S.view.scale });

/* ----------------------------------------------------------- i18n safe --- */
function tr(key, zh, en, vars) {
  if (window.I18N && typeof I18N.t === 'function') {
    const got = I18N.t(key, vars);
    if (got && got !== key) return got;
  }
  const isEn = window.I18N && !I18N.isZh;
  let s = isEn ? (en != null ? en : zh) : zh;
  if (vars) {
    for (const k of Object.keys(vars)) {
      s = s.replaceAll('{' + k + '}', String(vars[k]));
    }
  }
  return s;
}

function isZh() {
  return !window.I18N || I18N.isZh;
}

function poiLabel(en, zh) {
  if (!en && !zh) return '—';
  return isZh() ? (zh || en) : (en || zh);
}

function esc(s) {
  return String(s == null ? '' : s)
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

function fmtTime(sec) {
  const s = Math.max(0, Math.floor(sec || 0));
  const m = Math.floor(s / 60);
  const r = s % 60;
  return String(m).padStart(2, '0') + ':' + String(r).padStart(2, '0');
}

function shortTeam(name) {
  if (!name) return '';
  const map = {
    'GuangZhou Wolves': 'WLV',
    'Wolves Esports': 'WLV',
    'ZETA DIVISION': 'ZETA',
    'ENTER FORCE.36': 'E36',
    'Team Falcons': 'FLCN',
    'Team Liquid': 'TL',
    'ShopifyRebellion': 'SR',
    'GaiminGladiators': 'GG',
    'NinjasinPyjamas': 'NIP',
    'KINOTROPE CLUB': 'KNT',
    'KINOTROPE gaming': 'KNT',
    'VK GAMING': 'VKG',
    'Forged Wolves': 'FW',
    'Geekay Esports': 'GK',
    'WhiteGrimReaper': 'WGR',
    'Daylight Savings': 'DS',
    'ForFun Esports': 'FFE',
    'Crazy Thieves': 'CT',
    'Team Vision': 'VIS',
    'Gen.G Citadel': 'GENG',
    'Team RRQ': 'RRQ',
    'Aurora': 'AUR',
    'Alliance': 'ALL',
    'Sentinels': 'SEN',
    'REJECT': 'RC',
    'UNLIMIT': 'UNL',
    'Stallions': 'STL',
    'Relove DCG': 'DCG',
    'NOEZ FOXX': 'NFX',
    'TLN PIRATES': 'TLN',
    'AG GLOBAL': 'AG',
    'ALTERNATIVE': 'ALT',
    'Team WaR': 'WaR',
    'PVISION': 'PV',
  };
  if (map[name]) return map[name];
  const parts = name.trim().split(/\s+/);
  if (parts.length >= 2) {
    return (parts[0][0] + parts[1].slice(0, 3)).toUpperCase();
  }
  return name.slice(0, 4).toUpperCase();
}

function shortHero(ch) {
  if (!ch) return '';
  const m = {
    'Newcastle': 'NC', 'Wattson': 'WAT', 'Catalyst': 'CAT', 'Bang': 'BNG',
    'Bangalore': 'BNG', 'Crypto': 'CRY', 'Alter': 'ALT', 'Sparrow': 'SPW',
    'Gibraltar': 'GIB', 'Rampart': 'RAM', 'Fuse': 'FUS', 'Ash': 'ASH',
    'Ballistic': 'BAL', 'Wraith': 'WRA', 'Pathfinder': 'PTH', 'Valkyrie': 'VLK',
    'Bloodhound': 'BLD', 'Seer': 'SER', 'Horizon': 'HRZ', 'Caustic': 'CAU',
    'Mad Maggie': 'MAG', 'Lifeline': 'LL', 'Loba': 'LOB', 'Conduit': 'CON',
    'Mirage': 'MIR', 'Revenant': 'REV', 'Vantage': 'VNT', 'Octane': 'OCT',
    'Octane ': 'OCT', 'Skirmisher': 'SKR',
  };
  return m[ch] || ch.slice(0, 3).toUpperCase();
}

/* ----------------------------------------------------------- boot -------- */
async function boot() {
  if (window.I18N) I18N.applyStatic();
  document.title = tr('rp.pageTitle', 'ALGS 战术回放 · Tactical Replay', 'ALGS Tactical Replay · Ring Lab');

  bindShell();
  bindUI();

  try {
    const [ringData, idxData] = await Promise.all([loadRingData(), loadReplayIndex()]);
    S.data = ringData;
    S.scope = ringData.scope || {};
    window.RING_SCOPE = S.scope;
    S.idx = idxData;
  } catch (err) {
    showLoadError(err);
    return;
  }

  // Resolve initial map & optional URL params
  const urlP = new URLSearchParams(location.search);
  const codes = Object.keys(S.data.maps);
  const wantMap = urlP.get('map') || (window.I18N && (I18N.paramMap() || I18N.storedMap())) || '';
  if (wantMap && codes.includes(wantMap)) S.map = wantMap;
  else if (codes.includes('mp_rr_tropic_island_mu2')) S.map = 'mp_rr_tropic_island_mu2';
  else S.map = codes[0];
  if (window.I18N) I18N.rememberMap(S.map);

  const wantTeam = urlP.get('team') || '';
  const wantMatch = urlP.get('match') || '';
  if (wantTeam) S.filterTeam = wantTeam;

  buildScopeLine();
  buildMapChips();
  buildTeamDatalist();
  buildStageChips();
  buildLegend();
  buildRingJumps();
  syncLayerButtons();
  syncSpeedButtons();

  resize();
  await loadMapImage(S.map);
  fitView();

  onMapReady(wantMatch, wantTeam);
  requestAnimationFrame(tick);
}

async function loadRingData() {
  if (window.RING_DATA) return window.RING_DATA;
  const res = await fetch('data.json', { cache: 'no-store' });
  if (!res.ok) throw new Error('data.json HTTP ' + res.status);
  return await res.json();
}

async function loadReplayIndex() {
  const res = await fetch('replays/index.json', { cache: 'no-cache' });
  if (!res.ok) throw new Error('replays/index.json HTTP ' + res.status);
  return await res.json();
}

function showLoadError(err) {
  const sl = $('srcLine');
  if (sl) sl.textContent = tr('loadFail', '数据加载失败：{msg}', 'Failed to load data: {msg}', { msg: err.message });
  const mt = $('matchTitle');
  if (mt) mt.textContent = tr('rp.noIndex', '等待回放数据导出', 'Replay index not ready');
  const mm = $('matchMeta');
  if (mm) mm.textContent = err.message;
}

/* ----------------------------------------------------------- binary io --- */
async function gunzip(ab) {
  if (typeof DecompressionStream === 'undefined') {
    throw new Error('DecompressionStream not supported in this browser');
  }
  const ds = new DecompressionStream('gzip');
  const stream = new Blob([ab]).stream().pipeThrough(ds);
  return await new Response(stream).arrayBuffer();
}

function decodeReplayBinary(buf) {
  const dv = new DataView(buf);
  const headLen = dv.getUint32(0, true);
  const headStr = new TextDecoder('utf-8').decode(new Uint8Array(buf, 4, headLen));
  const hdr = JSON.parse(headStr);

  const step = hdr.step || 3;
  const div = hdr.div || 4;
  let off = 4 + headLen;

  // Assign deterministic palette index for other teams
  const teams = hdr.teams || [];
  for (let ti = 0; ti < teams.length; ti++) {
    const team = teams[ti];
    team._idx = ti;
    team._col = OTHER_PALETTE[ti % OTHER_PALETTE.length];
    team._short = shortTeam(team.name || team.raw);
    const players = team.players || [];
    for (let pi = 0; pi < players.length; pi++) {
      const p = players[pi];
      const nF = p.nF || 0;
      const xs = new Float32Array(nF);
      const ys = new Float32Array(nF);
      let qx = 0, qy = 0;
      for (let fi = 0; fi < nF; fi++) {
        if (off + 4 <= buf.byteLength) {
          qx += dv.getInt16(off, true);
          qy += dv.getInt16(off + 2, true);
          off += 4;
        }
        xs[fi] = qx * div;
        ys[fi] = qy * div;
      }
      p.xs = xs;
      p.ys = ys;
      p._hero = shortHero(p.char);
    }
  }

  // Sort rings by level
  const rings = (hdr.rings || []).slice().sort((a, b) => a.l - b.l);

  return {
    id: hdr.id,
    map: hdr.map,
    dur: hdr.dur || 1200,
    step,
    div,
    rings,
    teams,
  };
}

async function fetchReplay(gid) {
  if (S.replayCache.has(gid)) {
    const cached = S.replayCache.get(gid);
    // refresh LRU order
    S.replayCache.delete(gid);
    S.replayCache.set(gid, cached);
    return cached;
  }
  const res = await fetch('replays/m/' + gid + '.bin.gz');
  if (!res.ok) throw new Error('Replay HTTP ' + res.status);
  const raw = await res.arrayBuffer();
  const u8 = new Uint8Array(raw);
  const buf = (u8.length >= 2 && u8[0] === 0x1f && u8[1] === 0x8b) ? await gunzip(raw) : raw;
  const decoded = decodeReplayBinary(buf);
  S.replayCache.set(gid, decoded);
  if (S.replayCache.size > 16) {
    const oldest = S.replayCache.keys().next().value;
    S.replayCache.delete(oldest);
  }
  return decoded;
}

/* ------------------------------------------------------- match selection -- */
async function onMapReady(wantMatch, wantTeam) {
  populatePoiSelect();
  renderSpecialists();
  if (wantTeam) {
    S.filterTeam = wantTeam;
    const inp = $('teamSearch');
    if (inp) inp.value = wantTeam;
  }
  applyFilters();

  let targetMeta = null;
  if (wantMatch) {
    targetMeta = S.idx.matches.find(m => m.id === wantMatch) || null;
    if (targetMeta && targetMeta.m !== S.map) {
      S.map = targetMeta.m;
      if (window.I18N) I18N.rememberMap(S.map);
      updateMapChipHighlight();
      await loadMapImage(S.map);
      fitView();
      populatePoiSelect();
      renderSpecialists();
      applyFilters();
    }
  }

  if (!targetMeta) {
    // Auto-select top specialist on current map if no filter active, else first filtered match
    const specs = (S.idx.specialists && S.idx.specialists[S.map]) || [];
    if (!S.filterTeam && !S.filterPoi && specs.length) {
      selectSpecialist(specs[0], false);
      return;
    }
    targetMeta = S.filteredMatches[0] || null;
  }

  if (targetMeta) {
    const focus = S.filterTeam || targetMeta.w || '';
    await openMatch(targetMeta, focus, false);
  } else {
    renderHudEmpty();
  }
}

async function switchMap(code) {
  if (S.map === code) return;
  S.map = code;
  S.playing = false;
  S.filterPoi = '';
  S.activeSpecKey = '';
  if (window.I18N) I18N.rememberMap(code);
  updateMapChipHighlight();
  await loadMapImage(code);
  fitView();
  populatePoiSelect();
  renderSpecialists();
  applyFilters();

  const specs = (S.idx.specialists && S.idx.specialists[code]) || [];
  if (!S.filterTeam && specs.length) {
    await selectSpecialist(specs[0], false);
  } else if (S.filteredMatches.length) {
    await openMatch(S.filteredMatches[0], S.filterTeam || S.filteredMatches[0].w, false);
  } else {
    S.replay = null;
    S.matchId = null;
    S.matchMeta = null;
    renderStandings();
    renderHudEmpty();
  }
}

async function selectSpecialist(sp, autoplay) {
  S.filterTeam = sp.team;
  S.filterPoi = sp.poi_en;
  S.activeSpecKey = sp.team + '|' + sp.poi_en;
  const inp = $('teamSearch');
  if (inp) inp.value = sp.team;
  const sel = $('poiSelect');
  if (sel) sel.value = sp.poi_en;
  updateWolvesBtnState();
  renderSpecialists();
  applyFilters();

  // Pick best match (prefer #1 win, then lowest placement, then newest)
  const list = S.filteredMatches;
  if (list.length) {
    const teamIdx = S.idx.teams.indexOf(sp.team);
    const ranked = list.slice().sort((a, b) => {
      const pa = teamRowInMeta(a, teamIdx);
      const pb = teamRowInMeta(b, teamIdx);
      const pla = pa ? pa[2] : 20;
      const plb = pb ? pb[2] : 20;
      if (pla !== plb) return pla - plb;
      return (b.d || '').localeCompare(a.d || '');
    });
    await openMatch(ranked[0], sp.team, !!autoplay);
  }
}

async function openMatch(meta, preferFocus, autoplay) {
  if (!meta) return;
  S.loadingReplay = true;
  S.playing = false;
  S.matchId = meta.id;
  S.matchMeta = meta;
  S.mlResult = null;
  S.mlCanvasKey = '';
  renderMatchList();
  updatePlayButton();
  if ($('matchTitle')) $('matchTitle').textContent = tr('loading', '加载中…', 'Loading…');

  try {
    if (meta.m !== S.map) {
      S.map = meta.m;
      if (window.I18N) I18N.rememberMap(S.map);
      updateMapChipHighlight();
      await loadMapImage(S.map);
      fitView();
    }
    const rep = await fetchReplay(meta.id);
    if (S.matchId !== meta.id) return; // superseded by newer click
    S.replay = rep;
    S.dur = rep.dur || meta.dur || 1200;
    S.t = Math.min(35, S.dur * 0.05);
    S.loadingReplay = false;

    // Pick Focus Team
    const hasPrefer = preferFocus && rep.teams.some(t => t.name === preferFocus);
    if (hasPrefer) {
      S.focusTeam = preferFocus;
    } else if (S.focusTeam && rep.teams.some(t => t.name === S.focusTeam)) {
      // keep existing focus team
    } else {
      const winTeam = rep.teams.find(t => t.win) || rep.teams[0];
      S.focusTeam = winTeam ? winTeam.name : '';
    }
    if (S.compareTeam === S.focusTeam || !rep.teams.some(t => t.name === S.compareTeam)) {
      S.compareTeam = '';
    }

    S.standingsTick = -1;
    updateHud();
    buildLegend();
    buildRingJumps();
    renderStandings();
    renderMatchList();
    syncTimelineUI();
    fitView();

    if (S.layers.ml) refreshMlOverlay();
    if (autoplay) {
      S.playing = true;
      S.lastTs = performance.now();
      updatePlayButton();
    }
  } catch (err) {
    S.loadingReplay = false;
    if ($('matchTitle')) $('matchTitle').textContent = tr('loadFail', '加载失败：{msg}', 'Load failed: {msg}', { msg: err.message });
  }
}

/* ----------------------------------------------------------- filters ----- */
function teamRowInMeta(meta, teamIdx) {
  if (teamIdx < 0 || !meta || !meta.t) return null;
  for (let i = 0; i < meta.t.length; i++) {
    if (meta.t[i][0] === teamIdx) return meta.t[i];
  }
  return null;
}

function applyFilters() {
  if (!S.idx) return;
  const mapPois = (S.idx.pois && S.idx.pois[S.map]) || [];
  const wantPoiIdx = S.filterPoi ? mapPois.findIndex(p => p[0] === S.filterPoi) : -1;
  const rawQ = (S.filterTeam || '').trim();
  const qLow = rawQ.toLowerCase();

  // Exact canonical match or substring match
  let matchTeamIndices = null;
  if (rawQ) {
    const exactIdx = S.idx.teams.findIndex(t => t.toLowerCase() === qLow);
    if (exactIdx >= 0) {
      matchTeamIndices = new Set([exactIdx]);
    } else {
      matchTeamIndices = new Set();
      for (let i = 0; i < S.idx.teams.length; i++) {
        if (S.idx.teams[i].toLowerCase().includes(qLow)) matchTeamIndices.add(i);
      }
    }
  }

  const out = [];
  for (const m of S.idx.matches) {
    if (m.m !== S.map) continue;
    if (S.filterStage === 'S1' && m.s !== 'Y6-Split1') continue;
    if (S.filterStage === 'S2' && m.s !== 'Y6-Split2') continue;
    if (S.filterStage === 'playoffs' && !String(m.lg || '').toLowerCase().includes('playoff')) continue;

    if (matchTeamIndices || wantPoiIdx >= 0) {
      let ok = false;
      for (let i = 0; i < m.t.length; i++) {
        const row = m.t[i]; // [teamIdx, poiIdx, pl, pp]
        const teamOk = !matchTeamIndices || matchTeamIndices.has(row[0]);
        const poiOk = wantPoiIdx < 0 || row[1] === wantPoiIdx;
        if (teamOk && poiOk) { ok = true; break; }
      }
      if (!ok) continue;
    }
    out.push(m);
  }

  // Newest first
  out.sort((a, b) => (b.d || '').localeCompare(a.d || ''));
  S.filteredMatches = out;
  renderMatchList();
}

/* ----------------------------------------------------------- UI builders - */
function buildScopeLine() {
  const sc = S.scope || {};
  const n = S.idx ? S.idx.match_count : S.data.matches.length;
  const sl = $('srcLine');
  if (sl) {
    sl.textContent = tr('rp.src', '{n} 场 60 人完整轨迹 · 4 图', '{n} full 60-player replays · 4 maps', { n });
  }
  const el = $('scopeLine');
  if (el) {
    el.innerHTML = tr('scope.season', '2026 ALGS 职业赛', '2026 ALGS Pro') + ' · ' +
      tr('scope.line', '{n} 场 · {m} 图 · {from} → {to}', '{n} games · {m} maps · {from} → {to}', {
        n: '<b>' + n + '</b>',
        m: '<b>' + Object.keys(S.data.maps).length + '</b>',
        from: sc.date_from || '—',
        to: sc.date_to || '—',
      });
  }
}

function buildMapChips() {
  const host = $('mapChips');
  if (!host || !S.data) return;
  host.innerHTML = '';
  for (const code of Object.keys(S.data.maps)) {
    const m = S.data.maps[code];
    const b = document.createElement('button');
    b.className = 'chip' + (code === S.map ? ' on' : '');
    b.dataset.map = code;
    b.textContent = window.I18N ? I18N.mapName(m) : (m.name_zh || m.name_en);
    b.onclick = () => switchMap(code);
    host.appendChild(b);
  }
}

function updateMapChipHighlight() {
  const host = $('mapChips');
  if (!host) return;
  for (const b of host.querySelectorAll('.chip')) {
    b.classList.toggle('on', b.dataset.map === S.map);
  }
}

function buildTeamDatalist() {
  const dl = $('teamDatalist');
  if (!dl || !S.idx) return;
  dl.innerHTML = '';
  // Put Sapporo 40 teams first
  const grps = S.idx.team_groups || {};
  const sorted = S.idx.teams.slice().sort((a, b) => {
    const ga = grps[a] ? 0 : 1;
    const gb = grps[b] ? 0 : 1;
    if (ga !== gb) return ga - gb;
    return a.localeCompare(b);
  });
  for (const name of sorted) {
    const opt = document.createElement('option');
    opt.value = name;
    if (grps[name]) opt.label = name + ' [Grp ' + grps[name] + ']';
    dl.appendChild(opt);
  }
}

function populatePoiSelect() {
  const sel = $('poiSelect');
  if (!sel || !S.idx) return;
  const list = (S.idx.pois && S.idx.pois[S.map]) || [];
  sel.innerHTML = '';
  const allOpt = document.createElement('option');
  allOpt.value = '';
  allOpt.textContent = tr('rp.allPoi', '全部落点', 'All drop POIs');
  sel.appendChild(allOpt);
  const sorted = list.slice().sort((a, b) => poiLabel(a[0], a[1]).localeCompare(poiLabel(b[0], b[1]), isZh() ? 'zh' : 'en'));
  for (const [en, zh] of sorted) {
    const opt = document.createElement('option');
    opt.value = en;
    opt.textContent = poiLabel(en, zh);
    sel.appendChild(opt);
  }
  sel.value = S.filterPoi || '';
}

function buildStageChips() {
  const host = $('stageChips');
  if (!host) return;
  const defs = [
    ['all', tr('rp.stage.all', '全部', 'All')],
    ['S2', tr('rp.stage.s2', 'S2', 'Split 2')],
    ['S1', tr('rp.stage.s1', 'S1', 'Split 1')],
    ['playoffs', tr('rp.stage.po', '季后赛', 'Playoffs')],
  ];
  host.innerHTML = '';
  for (const [id, lbl] of defs) {
    const b = document.createElement('button');
    b.className = 'chip' + (S.filterStage === id ? ' on' : '');
    b.dataset.st = id;
    b.textContent = lbl;
    b.onclick = () => {
      S.filterStage = id;
      for (const x of host.querySelectorAll('.chip')) x.classList.toggle('on', x.dataset.st === id);
      applyFilters();
    };
    host.appendChild(b);
  }
}

function updateWolvesBtnState() {
  const wb = $('wolvesBtn');
  if (!wb) return;
  wb.classList.toggle('on', S.filterTeam === WOLVES_CANON && !S.filterPoi);
}

function renderSpecialists() {
  const host = $('specList');
  if (!host || !S.idx) return;
  const specs = (S.idx.specialists && S.idx.specialists[S.map]) || [];
  host.innerHTML = '';
  for (const sp of specs.slice(0, 8)) {
    const key = sp.team + '|' + sp.poi_en;
    const btn = document.createElement('button');
    btn.className = 'spec-card' + (S.activeSpecKey === key ? ' on' : '');
    const grpTag = sp.grp ? `<span class="spec-grp">${esc(sp.grp)}</span>` : '';
    const t5Pct = sp.top5 <= sp.n ? Math.round((sp.top5 / Math.max(1, sp.n)) * 100) : Math.round(sp.top5);
    const winTxt = sp.wins > 0 ? tr('rp.spec.win', '{w}鸡', '{w}W', { w: sp.wins }) : tr('rp.spec.t5', '前五 {p}%', 'T5 {p}%', { p: t5Pct });
    btn.innerHTML =
      `<div class="spec-top"><span class="spec-team">${esc(sp.team)}</span>${grpTag}<span class="spec-pp">${sp.avg_pp.toFixed(2)}</span></div>` +
      `<div class="spec-sub"><span class="spec-poi">${esc(poiLabel(sp.poi_en, sp.poi_zh))}</span>` +
      `<span class="spec-stat">${sp.n}${isZh() ? '场' : 'g'} · ${esc(winTxt)}</span></div>`;
    btn.onclick = () => selectSpecialist(sp, false);
    host.appendChild(btn);
  }
}

function renderMatchList() {
  const host = $('matchList');
  const note = $('matchNote');
  if (!host) return;
  const list = S.filteredMatches;
  if (note) note.textContent = list.length + (isZh() ? ' 场' : ' games');

  if (!list.length) {
    host.innerHTML = `<div class="rp-empty">${esc(tr('rp.noMatch', '当前筛选下无对局', 'No matches for this filter'))}</div>`;
    return;
  }

  const rawTeam = (S.filterTeam || '').trim();
  const teamIdx = rawTeam ? S.idx.teams.findIndex(t => t.toLowerCase() === rawTeam.toLowerCase()) : -1;
  const mapPois = (S.idx.pois && S.idx.pois[S.map]) || [];

  const frag = document.createDocumentFragment();
  const limit = Math.min(list.length, 60);
  for (let i = 0; i < limit; i++) {
    const m = list[i];
    const row = document.createElement('button');
    row.className = 'mitem' + (m.id === S.matchId ? ' on' : '');
    const trow = teamRowInMeta(m, teamIdx);
    const dropPoi = trow && mapPois[trow[1]] ? poiLabel(mapPois[trow[1]][0], mapPois[trow[1]][1]) : '';
    const finPoi = m.fp ? poiLabel(m.fp[0], m.fp[1]) : '—';
    const plBadge = trow
      ? `<span class="mpl${trow[2] === 1 ? ' win' : (trow[2] <= 5 ? ' top' : '')}">#${trow[2]}</span>`
      : `<span class="mpl win">${esc(shortTeam(m.w))}</span>`;
    const route = dropPoi ? `${dropPoi} → ${finPoi}` : finPoi;
    const tag = (m.s === 'Y6-Split1' ? 'S1' : 'S2') + ' · ' + (m.rg || '');
    row.innerHTML =
      `<div class="mi-top">${plBadge}<span class="mi-route">${esc(route)}</span><span class="mi-date">${esc((m.d || '').slice(5))}</span></div>` +
      `<div class="mi-sub"><span>${esc(tag)}</span><span>${esc(m.w || '—')}</span></div>`;
    row.onclick = () => openMatch(m, rawTeam || m.w, false);
    frag.appendChild(row);
  }
  host.innerHTML = '';
  host.appendChild(frag);
}

function renderStandings() {
  const host = $('standList');
  const note = $('standNote');
  if (!host) return;
  if (!S.replay) {
    host.innerHTML = '';
    if (note) note.textContent = '—';
    return;
  }

  let aliveSquads = 0;
  const frag = document.createDocumentFragment();
  for (const team of S.replay.teams) {
    const aliveN = aliveCountAt(team, S.t);
    const elim = aliveN === 0;
    if (!elim) aliveSquads++;

    const isFocus = team.name === S.focusTeam;
    const isCmp = team.name === S.compareTeam;
    const div = document.createElement('div');
    div.className = 'st-row' + (isFocus ? ' focus' : '') + (isCmp ? ' cmp' : '') + (elim ? ' elim' : '');

    const dotCol = isFocus ? C_FOCUS : (isCmp ? C_COMPARE : (elim ? '#3d4558' : team._col));
    const grp = team.grp ? `<span class="st-grp">${esc(team.grp)}</span>` : '';
    const cmpLabel = isCmp ? tr('rp.cmp.off', '取消', 'Off') : tr('rp.cmp.on', '对比', 'VS');

    div.innerHTML =
      `<span class="st-pl">#${team.pl}</span>` +
      `<span class="st-dot" style="background:${dotCol}"></span>` +
      `<span class="st-info">` +
        `<span class="st-name">${esc(team.name)}${grp}</span>` +
        `<span class="st-poi">${esc(poiLabel(team.poi, team.poi_zh))}</span>` +
      `</span>` +
      `<span class="st-alive">${aliveN}/${team.players.length}</span>` +
      `<button class="st-cmp${isCmp ? ' on' : ''}" type="button" title="${esc(tr('rp.cmp.tip', '设为对比队', 'Set compare team'))}">${esc(cmpLabel)}</button>`;

    div.onclick = (e) => {
      if (e.target.closest('.st-cmp')) return;
      setFocusTeam(team.name);
    };
    const cmpBtn = div.querySelector('.st-cmp');
    if (cmpBtn) {
      cmpBtn.onclick = (e) => {
        e.stopPropagation();
        setCompareTeam(team.name);
      };
    }
    frag.appendChild(div);
  }
  host.innerHTML = '';
  host.appendChild(frag);
  if (note) note.textContent = tr('rp.aliveN', '{n}/20 存活', '{n}/20 alive', { n: aliveSquads });
  const ab = $('aliveBadge');
  if (ab) ab.textContent = tr('rp.aliveN', '{n}/20 存活', '{n}/20 alive', { n: aliveSquads });
}

function setFocusTeam(name) {
  if (!name) return;
  if (S.compareTeam === name) S.compareTeam = '';
  S.focusTeam = name;
  updateHud();
  renderStandings();
  buildLegend();
}

function setCompareTeam(name) {
  if (!name) return;
  if (S.compareTeam === name) {
    S.compareTeam = '';
  } else {
    if (S.focusTeam === name) return;
    S.compareTeam = name;
  }
  renderStandings();
  buildLegend();
}

function updateHud() {
  const mt = $('matchTitle');
  const mm = $('matchMeta');
  if (!S.replay || !S.matchMeta) {
    renderHudEmpty();
    return;
  }
  const m = S.matchMeta;
  const focus = S.replay.teams.find(t => t.name === S.focusTeam);
  if (mt) {
    const fTxt = focus
      ? `${focus.name} (#${focus.pl} · ${poiLabel(focus.poi, focus.poi_zh)})`
      : (m.w || '—');
    mt.textContent = fTxt;
  }
  if (mm) {
    const fin = m.fp ? poiLabel(m.fp[0], m.fp[1]) : '—';
    const split = m.s === 'Y6-Split1' ? 'Y6 Split 1' : 'Y6 Split 2';
    mm.textContent = `${m.d || ''} · ${split} · ${m.rg || ''} · ${tr('scout.finalPoi', '终圈', 'Final')} ${fin}`;
  }
}

function renderHudEmpty() {
  if ($('matchTitle')) $('matchTitle').textContent = tr('rp.empty', '选择左侧或右侧对局开始回放', 'Select a match to start replay');
  if ($('matchMeta')) $('matchMeta').textContent = '';
  if ($('aliveBadge')) $('aliveBadge').textContent = '';
}

function buildRingJumps() {
  const host = $('ringJumps');
  if (!host) return;
  host.innerHTML = '';

  const jumps = [{ key: 'drop', label: tr('rp.jump.drop', '落地', 'Drop'), t: 35 }];
  const rings = S.replay ? S.replay.rings : [];
  for (let l = 1; l <= 6; l++) {
    const r = rings.find(x => x.l === l);
    if (!r) continue;
    // Jump right before ring starts shrinking (so you see rotation into it)
    const jt = l === 1 ? Math.max(40, (r.ts || 120) - 20) : Math.max(0, (r.ts || 0) - 10);
    jumps.push({ key: 'r' + l, label: l === 6 ? 'R6' : 'R' + l, t: jt, level: l });
  }

  for (const j of jumps) {
    const b = document.createElement('button');
    b.className = 'rj-btn';
    b.dataset.key = j.key;
    b.textContent = j.label;
    b.onclick = () => {
      S.t = clamp(j.t, 0, S.dur);
      syncTimelineUI();
      S.standingsTick = -1;
      renderStandings();
      if (S.layers.ml) refreshMlOverlay();
    };
    host.appendChild(b);
  }
}

function buildLegend() {
  const host = $('legend');
  if (!host) return;
  const fName = S.focusTeam ? shortTeam(S.focusTeam) : tr('rp.leg.focus', '焦点队', 'Focus');
  const items = [
    `<span class="lg-it"><i style="background:${C_FOCUS}"></i>${esc(fName)}</span>`,
  ];
  if (S.compareTeam) {
    items.push(`<span class="lg-it"><i style="background:${C_COMPARE}"></i>${esc(shortTeam(S.compareTeam))}</span>`);
  }
  items.push(`<span class="lg-it"><i style="background:#8f9bb3"></i>${esc(tr('rp.leg.other', '其余队伍', 'Other squads'))}</span>`);
  items.push(`<span class="lg-it"><i class="ring" style="border-color:${C_RING_NEXT}"></i>${esc(tr('rp.leg.next', '下一圈', 'Next zone'))}</span>`);
  host.innerHTML = items.join('');
}

function updatePlayButton() {
  const btn = $('btnPlay');
  if (!btn) return;
  btn.textContent = S.playing
    ? tr('replay.pause', '暂停', 'Pause')
    : (S.t >= S.dur - 0.5 ? tr('replay.again', '重播', 'Replay') : tr('replay.play', '播放', 'Play'));
}

function syncTimelineUI() {
  const sb = $('seekBar');
  const trEl = $('timeRead');
  const frac = S.dur > 0 ? clamp(S.t / S.dur, 0, 1) : 0;
  if (sb) {
    sb.value = Math.round(frac * 1000);
    sb.style.setProperty('--p', (frac * 100).toFixed(2) + '%');
  }
  if (trEl) {
    trEl.textContent = fmtTime(S.t) + ' / ' + fmtTime(S.dur);
  }
  // Highlight current active ring jump
  const host = $('ringJumps');
  if (host && S.replay) {
    const curL = activeRingLevelAt(S.replay.rings, S.t);
    const activeKey = S.t < 75 ? 'drop' : ('r' + clamp(curL, 1, 6));
    for (const b of host.querySelectorAll('.rj-btn')) {
      b.classList.toggle('on', b.dataset.key === activeKey);
    }
  }
}

function syncLayerButtons() {
  const map = {
    tgPoi: 'poi',
    tgPoly: 'poly',
    tgAllNames: 'allNames',
    tgFinal: 'final',
    tgMl: 'ml',
  };
  for (const [id, key] of Object.entries(map)) {
    const el = $(id);
    if (el) el.classList.toggle('on', !!S.layers[key]);
  }
  const ts = $('trailSeg');
  if (ts) {
    for (const b of ts.querySelectorAll('button')) {
      b.classList.toggle('on', b.dataset.trail === S.layers.trail);
    }
  }
}

function syncSpeedButtons() {
  const ss = $('speedSeg');
  if (!ss) return;
  for (const b of ss.querySelectorAll('button')) {
    b.classList.toggle('on', Number(b.dataset.speed) === S.speed);
  }
}

/* ------------------------------------------------------- simulation math - */
function isPlayerDeadAt(player, team, t) {
  if (player.dieT != null && t >= player.dieT) return true;
  if (team.elimT != null && t >= team.elimT) return true;
  return false;
}

function aliveCountAt(team, t) {
  if (team.elimT != null && t >= team.elimT) return 0;
  let n = 0;
  for (const p of team.players) {
    if (!isPlayerDeadAt(p, team, t)) n++;
  }
  return n;
}

function samplePlayerAt(player, step, t) {
  const nF = player.xs.length;
  if (!nF) return null;
  const f = clamp(t / step, 0, nF - 1);
  const i0 = Math.floor(f);
  const i1 = Math.min(nF - 1, i0 + 1);
  const a = f - i0;
  return {
    x: player.xs[i0] + (player.xs[i1] - player.xs[i0]) * a,
    y: player.ys[i0] + (player.ys[i1] - player.ys[i0]) * a,
  };
}

function activeRingLevelAt(rings, t) {
  if (!rings || !rings.length) return 1;
  let lv = 1;
  for (const r of rings) {
    if (t + 12 >= (r.ts || 0)) lv = r.l;
  }
  return lv;
}

/* Compute exact active safe-zone boundary & next dashed preview ring at t */
function ringStateAt(rings, t) {
  if (!rings || !rings.length) return { current: null, next: null, knownLevel: 0 };

  let current = null;
  let next = null;
  let knownLevel = 0;

  // Before R1 finishes closing
  const r1 = rings[0];
  if (t < r1.ts) {
    // R1 is revealed on minimap right after initial drop (~30s)
    if (t >= 20) {
      next = { l: r1.l, x: r1.x, y: r1.y, r: r1.r };
      knownLevel = 1;
    }
    return { current: null, next, knownLevel };
  }

  for (let i = 0; i < rings.length; i++) {
    const r = rings[i];
    const nxt = rings[i + 1] || null;
    if (t >= r.ts && t <= r.te) {
      const span = Math.max(1, r.te - r.ts);
      const u = clamp((t - r.ts) / span, 0, 1);
      const x0 = r.x0 != null ? r.x0 : r.x;
      const y0 = r.y0 != null ? r.y0 : r.y;
      const r0 = r.r0 != null ? r.r0 : r.r;
      current = {
        l: r.l,
        x: x0 + (r.x - x0) * u,
        y: y0 + (r.y - y0) * u,
        r: Math.max(0.5, r0 + (r.r - r0) * u),
        shrinking: true,
      };
      next = r.r > 2 ? { l: r.l, x: r.x, y: r.y, r: r.r } : null;
      knownLevel = r.l;
      return { current, next, knownLevel };
    }
    if (t > r.te && (!nxt || t < nxt.ts)) {
      current = { l: r.l, x: r.x, y: r.y, r: r.r, shrinking: false };
      if (nxt) {
        next = { l: nxt.l, x: nxt.x, y: nxt.y, r: nxt.r };
        knownLevel = nxt.l;
      } else {
        knownLevel = r.l;
      }
      return { current, next, knownLevel };
    }
  }

  const last = rings[rings.length - 1];
  return {
    current: { l: last.l, x: last.x, y: last.y, r: Math.max(0.5, last.r), shrinking: false },
    next: null,
    knownLevel: last.l,
  };
}

/* --------------------------------------------------- optional ML overlay - */
async function refreshMlOverlay() {
  const hud = $('mlHud');
  if (!S.layers.ml || !S.replay || !window.MLBrowser) {
    if (hud) hud.hidden = true;
    return;
  }

  const rs = ringStateAt(S.replay.rings, S.t);
  const k = clamp(rs.knownLevel || 1, 1, 4); // ML predicts final ring from R1..R4
  const key = S.replay.id + '|' + k;

  if (S.mlCache.has(key)) {
    S.mlResult = S.mlCache.get(key);
    if (hud) {
      hud.hidden = false;
      hud.textContent = tr('rp.ml.ready', 'ML 终圈热区 · 基于 R1–R{k}', 'ML Final Zone · R1–R{k}', { k });
    }
    return;
  }

  if (S.mlPendingKey === key) return;
  S.mlPendingKey = key;
  if (hud) {
    hud.hidden = false;
    hud.textContent = tr('rp.ml.calc', 'ML 计算中…', 'Computing ML…');
  }

  const placed = S.replay.rings
    .filter(r => r.l >= 1 && r.l <= k)
    .map(r => ({ level: r.l, x: r.x, y: r.y, r: r.r }));
  if (!placed.length) return;

  try {
    const res = await MLBrowser.predict({ map: S.replay.map, predTarget: 'final', placed });
    if (res && res.ok) {
      S.mlCache.set(key, res);
      if (S.mlCache.size > 24) {
        S.mlCache.delete(S.mlCache.keys().next().value);
      }
      if (S.replay && S.replay.id + '|' + clamp(ringStateAt(S.replay.rings, S.t).knownLevel || 1, 1, 4) === key) {
        S.mlResult = res;
        if (hud) {
          hud.hidden = false;
          hud.textContent = tr('rp.ml.ready', 'ML 终圈热区 · 基于 R1–R{k}', 'ML Final Zone · R1–R{k}', { k });
        }
      }
    }
  } catch (e) {
    if (hud) {
      hud.hidden = false;
      hud.textContent = tr('rp.ml.fail', 'ML 模型暂不可用', 'ML unavailable');
    }
  } finally {
    if (S.mlPendingKey === key) S.mlPendingKey = '';
  }
}

function buildMlHeatCanvas(res, key) {
  if (S.mlCanvasKey === key && S.mlCanvas) return S.mlCanvas;
  const g8 = res && res.grid && res.grid.g8;
  const n = res && res.grid && res.grid.n;
  if (!g8 || !n) return null;

  const cv = document.createElement('canvas');
  cv.width = n;
  cv.height = n;
  const gctx = cv.getContext('2d');
  const img = gctx.createImageData(n, n);
  const d = img.data;
  for (let i = 0; i < g8.length; i++) {
    const v = g8[i];
    if (v < 8) continue;
    const f = v / 255;
    const o = i * 4;
    // Soft blue -> purple -> amber ramp
    d[o]     = Math.round(78 + f * 177);
    d[o + 1] = Math.round(118 + f * 70 - f * f * 40);
    d[o + 2] = Math.round(255 - f * 165);
    d[o + 3] = Math.round(f * 155);
  }
  gctx.putImageData(img, 0, 0);
  S.mlCanvas = cv;
  S.mlCanvasKey = key;
  return cv;
}

/* ----------------------------------------------------------- viewport ---- */
function loadMapImage(code) {
  return new Promise(res => {
    S.imgReady = false;
    const im = new Image();
    im.onload = () => { S.img = im; S.imgReady = true; res(); };
    im.onerror = () => { S.img = null; S.imgReady = false; res(); };
    im.src = 'maps/' + code + '.jpg';
  });
}

function resize() {
  const st = $('stage');
  const cv = $('cv');
  if (!st || !cv) return;
  const r = st.getBoundingClientRect();
  S.cw = Math.max(1, r.width);
  S.ch = Math.max(1, r.height);
  S.dpr = Math.min(window.devicePixelRatio || 1, 2);
  cv.width = Math.round(S.cw * S.dpr);
  cv.height = Math.round(S.ch * S.dpr);
  cv.style.width = S.cw + 'px';
  cv.style.height = S.ch + 'px';
}

function fitView() {
  const bar = $('playerBar');
  const botReserve = bar ? Math.min(bar.offsetHeight + 16, S.ch * 0.25) : 72;
  const topReserve = S.cw <= 900 ? 44 : 52;
  const availW = Math.max(120, S.cw - 24);
  const availH = Math.max(120, S.ch - topReserve - botReserve);
  const sc = Math.min(availW / W, availH / W);
  S.view.scale = sc;
  S.view.ox = (S.cw - W * sc) / 2;
  S.view.oy = topReserve + (availH - W * sc) / 2;
}

/* ----------------------------------------------------------- main loop --- */
function tick(ts) {
  if (S.playing && S.replay) {
    const dt = S.lastTs ? Math.min(0.1, (ts - S.lastTs) / 1000) : 0;
    S.t += dt * S.speed;
    if (S.t >= S.dur) {
      S.t = S.dur;
      S.playing = false;
      updatePlayButton();
    }
    syncTimelineUI();

    // Update standings & ML at ~2Hz during playback (fast & zero GC churn)
    const bucket = Math.floor(S.t / 3);
    if (bucket !== S.standingsTick) {
      S.standingsTick = bucket;
      renderStandings();
      if (S.layers.ml) refreshMlOverlay();
    }
  }
  S.lastTs = ts;
  render();
  requestAnimationFrame(tick);
}

/* ----------------------------------------------------------- rendering --- */
function render() {
  const cv = $('cv');
  if (!cv) return;
  const ctx = cv.getContext('2d');
  ctx.save();
  ctx.scale(S.dpr, S.dpr);

  // Background
  ctx.fillStyle = '#090b0f';
  ctx.fillRect(0, 0, S.cw, S.ch);

  // Map image
  const p0 = toScreen(0, 0);
  const sz = W * S.view.scale;
  if (S.imgReady && S.img) {
    ctx.drawImage(S.img, p0.x, p0.y, sz, sz);
    // Subtle dark veil so squad dots & trails pop cleanly
    ctx.fillStyle = 'rgba(9,11,15,0.22)';
    ctx.fillRect(p0.x, p0.y, sz, sz);
  } else {
    ctx.fillStyle = '#11141b';
    ctx.fillRect(p0.x, p0.y, sz, sz);
  }

  // POI polygons & labels
  if (S.data && S.map && S.data.maps[S.map]) {
    drawPois(ctx, S.data.maps[S.map].pois);
  }

  // Optional ML final-ring heatmap + 50%/80% contours
  if (S.layers.ml && S.mlResult && S.replay) {
    drawMlOverlay(ctx, S.mlResult);
  }

  // Replay layers
  if (S.replay) {
    const rs = ringStateAt(S.replay.rings, S.t);
    drawRings(ctx, rs, S.replay.rings);
    drawSquads(ctx, S.replay);
  }

  // Hover tooltip
  if (S.hoverTeam) {
    drawHoverTooltip(ctx, S.hoverTeam);
  }

  ctx.restore();
}

function drawPois(ctx, pois) {
  if (!pois) return;
  if (S.layers.poly) {
    ctx.save();
    ctx.strokeStyle = 'rgba(232,236,245,0.16)';
    ctx.lineWidth = 1;
    for (const p of pois) {
      if (!p.polygon || p.polygon.length < 3) continue;
      ctx.beginPath();
      for (let i = 0; i < p.polygon.length; i++) {
        const pt = toScreen(p.polygon[i][0], p.polygon[i][1]);
        if (i) ctx.lineTo(pt.x, pt.y); else ctx.moveTo(pt.x, pt.y);
      }
      ctx.closePath();
      ctx.stroke();
    }
    ctx.restore();
  }

  if (S.layers.poi) {
    ctx.save();
    ctx.font = '500 12px Inter,system-ui,sans-serif';
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    for (const p of pois) {
      const pt = toScreen(p.x, p.y);
      if (pt.x < -40 || pt.x > S.cw + 40 || pt.y < -20 || pt.y > S.ch + 20) continue;
      const nm = poiLabel(p.name, p.name_zh);
      ctx.lineWidth = 3;
      ctx.strokeStyle = 'rgba(9,11,15,0.82)';
      ctx.strokeText(nm, pt.x, pt.y);
      ctx.fillStyle = 'rgba(232,236,245,0.58)';
      ctx.fillText(nm, pt.x, pt.y);
    }
    ctx.restore();
  }
}

function drawMlOverlay(ctx, res) {
  const key = S.replay.id + '|' + res.level;
  const hcv = buildMlHeatCanvas(res, key);
  if (hcv) {
    const p0 = toScreen(0, 0);
    const sz = W * S.view.scale;
    ctx.save();
    ctx.globalAlpha = 0.65;
    ctx.drawImage(hcv, p0.x, p0.y, sz, sz);
    ctx.restore();
  }
  const cont = res.contours;
  if (cont && window.Stroke) {
    const toScrRings = rings => (rings || []).map(ring => ring.map(pt => {
      const s = toScreen(pt[0], pt[1]);
      return [s.x, s.y];
    }));
    if (cont.p80 && cont.p80.length) {
      Stroke.polylines(ctx, toScrRings(cont.p80), { color: 'rgba(168,127,255,0.72)', width: 1.5, dash: [5, 4], halo: 0.55 });
    }
    if (cont.p50 && cont.p50.length) {
      Stroke.polylines(ctx, toScrRings(cont.p50), { color: 'rgba(255,176,32,0.88)', width: 2.0, halo: 0.65 });
    }
  }
}

function drawRings(ctx, rs, allRings) {
  const St = window.Stroke;
  // Dark outside-zone vignette when active safe zone exists
  if (rs.current && rs.current.r > 2) {
    const c = toScreen(rs.current.x, rs.current.y);
    const rad = rs.current.r * S.view.scale;
    ctx.save();
    ctx.fillStyle = 'rgba(224,58,62,0.11)';
    ctx.beginPath();
    ctx.rect(0, 0, S.cw, S.ch);
    ctx.arc(c.x, c.y, Math.max(0.5, rad), 0, Math.PI * 2, true);
    ctx.fill('evenodd');
    ctx.restore();

    if (St) {
      St.circle(ctx, c.x, c.y, rad, { color: C_RING_CUR, width: 2.4, halo: 0.78 });
    }
  }

  // Next zone dashed preview
  if (rs.next && rs.next.r > 2 && St) {
    const nc = toScreen(rs.next.x, rs.next.y);
    const nrad = rs.next.r * S.view.scale;
    St.circle(ctx, nc.x, nc.y, nrad, { color: C_RING_NEXT, width: 2.0, dash: [7, 5], halo: 0.72 });
  }

  // Optional final zone reference target (R5 circle + R6 crosshair)
  if (S.layers.final && allRings && allRings.length) {
    const r5 = allRings.find(r => r.l === 5);
    const r6 = allRings.find(r => r.l === 6) || r5;
    if (r5 && St) {
      const c5 = toScreen(r5.x, r5.y);
      St.circle(ctx, c5.x, c5.y, Math.max(3, r5.r * S.view.scale), {
        color: 'rgba(255,176,32,0.55)', width: 1.5, dash: [4, 4], halo: 0.55,
      });
    }
    if (r6) {
      const c6 = toScreen(r6.x, r6.y);
      drawCrosshair(ctx, c6.x, c6.y, 7, C_FINAL);
    }
  }
}

function drawSquads(ctx, rep) {
  const step = rep.step || 3;
  const focusTeams = [];
  const otherTeams = [];

  for (const team of rep.teams) {
    if (team.name === S.focusTeam || team.name === S.compareTeam) {
      focusTeams.push(team);
    } else {
      otherTeams.push(team);
    }
  }

  // 1. Draw other 18-19 squads first (low-clutter weak-side context)
  for (const team of otherTeams) {
    if (team.elimT != null && S.t >= team.elimT) continue;
    drawOtherSquad(ctx, team, step);
  }

  // 2. Draw Compare Team, then Focus Team on top
  focusTeams.sort((a, b) => (a.name === S.focusTeam ? 1 : -1));
  for (const team of focusTeams) {
    const isFocus = team.name === S.focusTeam;
    drawHighlightSquad(ctx, team, step, isFocus ? C_FOCUS : C_COMPARE, isFocus);
  }
}

function drawOtherSquad(ctx, team, step) {
  const pts = [];
  for (const p of team.players) {
    if (isPlayerDeadAt(p, team, S.t)) continue;
    const w = samplePlayerAt(p, step, S.t);
    if (!w) continue;
    pts.push(toScreen(w.x, w.y));
  }
  if (!pts.length) return;

  // Squad centroid
  let cx = 0, cy = 0;
  for (const pt of pts) { cx += pt.x; cy += pt.y; }
  cx /= pts.length;
  cy /= pts.length;

  ctx.save();
  // Subtle formation tether when zoomed in
  if (pts.length >= 2 && S.view.scale > 0.055) {
    ctx.strokeStyle = 'rgba(232,236,245,0.18)';
    ctx.lineWidth = 1;
    ctx.beginPath();
    for (let i = 0; i < pts.length; i++) {
      const a = pts[i], b = pts[(i + 1) % pts.length];
      ctx.moveTo(a.x, a.y);
      ctx.lineTo(b.x, b.y);
    }
    ctx.stroke();
  }

  // Player dots (crisp dark outline + muted squad tint)
  const rad = S.view.scale > 0.09 ? 3.8 : 3.0;
  for (const pt of pts) {
    ctx.beginPath();
    ctx.arc(pt.x, pt.y, rad + 1.1, 0, Math.PI * 2);
    ctx.fillStyle = 'rgba(9,11,15,0.82)';
    ctx.fill();
    ctx.beginPath();
    ctx.arc(pt.x, pt.y, rad, 0, Math.PI * 2);
    ctx.fillStyle = team._col;
    ctx.fill();
  }

  // Optional compact squad tag
  if (S.layers.allNames || S.view.scale > 0.11) {
    ctx.font = '600 12px Inter,system-ui,sans-serif';
    ctx.textAlign = 'center';
    ctx.textBaseline = 'bottom';
    ctx.lineWidth = 3;
    ctx.strokeStyle = 'rgba(9,11,15,0.86)';
    ctx.strokeText(team._short, cx, cy - rad - 4);
    ctx.fillStyle = 'rgba(232,236,245,0.72)';
    ctx.fillText(team._short, cx, cy - rad - 4);
  }
  ctx.restore();
}

function drawHighlightSquad(ctx, team, step, col, isFocus) {
  const elim = team.elimT != null && S.t >= team.elimT;
  const maxT = elim ? team.elimT : S.t;
  const trailMode = S.layers.trail;

  // 1. Movement trails for each player
  if (trailMode !== '0') {
    const startT = trailMode === 'all' ? 20 : Math.max(20, maxT - 90);
    const fiStart = Math.max(0, Math.floor(startT / step));
    for (const p of team.players) {
      const pEndT = p.dieT != null ? Math.min(maxT, p.dieT) : maxT;
      if (pEndT <= startT || !p.xs.length) continue;
      const fiEnd = Math.min(p.xs.length - 1, Math.floor(pEndT / step));
      const trailPts = [];
      for (let fi = fiStart; fi <= fiEnd; fi++) {
        const s = toScreen(p.xs[fi], p.ys[fi]);
        trailPts.push([s.x, s.y]);
      }
      const cur = samplePlayerAt(p, step, pEndT);
      if (cur) {
        const sc = toScreen(cur.x, cur.y);
        trailPts.push([sc.x, sc.y]);
      }
      if (trailPts.length >= 2 && window.Stroke) {
        Stroke.path(ctx, trailPts, {
          color: elim ? 'rgba(255,107,53,0.45)' : col,
          width: isFocus ? 2.2 : 1.8,
          halo: 0.65,
        });
      }
    }
  }

  // 2. Current player positions + formation triangle
  const alivePts = [];
  const deadPts = [];
  for (const p of team.players) {
    const dead = isPlayerDeadAt(p, team, S.t);
    const sampleT = dead ? (p.dieT != null ? p.dieT : (team.elimT || S.t)) : S.t;
    const w = samplePlayerAt(p, step, sampleT);
    if (!w) continue;
    const s = toScreen(w.x, w.y);
    if (dead) deadPts.push({ x: s.x, y: s.y, p });
    else alivePts.push({ x: s.x, y: s.y, p });
  }

  ctx.save();
  // Squad formation link lines
  if (alivePts.length >= 2) {
    ctx.strokeStyle = col;
    ctx.globalAlpha = 0.55;
    ctx.lineWidth = 1.6;
    ctx.setLineDash([4, 3]);
    ctx.beginPath();
    for (let i = 0; i < alivePts.length; i++) {
      const a = alivePts[i], b = alivePts[(i + 1) % alivePts.length];
      ctx.moveTo(a.x, a.y);
      ctx.lineTo(b.x, b.y);
    }
    ctx.stroke();
    ctx.setLineDash([]);
    ctx.globalAlpha = 1;
  }

  // Dead markers (X)
  for (const d of deadPts) {
    const r = 4.5;
    ctx.strokeStyle = 'rgba(9,11,15,0.9)';
    ctx.lineWidth = 4;
    ctx.beginPath();
    ctx.moveTo(d.x - r, d.y - r); ctx.lineTo(d.x + r, d.y + r);
    ctx.moveTo(d.x + r, d.y - r); ctx.lineTo(d.x - r, d.y + r);
    ctx.stroke();
    ctx.strokeStyle = col;
    ctx.globalAlpha = 0.65;
    ctx.lineWidth = 2;
    ctx.beginPath();
    ctx.moveTo(d.x - r, d.y - r); ctx.lineTo(d.x + r, d.y + r);
    ctx.moveTo(d.x + r, d.y - r); ctx.lineTo(d.x - r, d.y + r);
    ctx.stroke();
    ctx.globalAlpha = 1;
  }

  // Living player markers + hero codes
  const pr = isFocus ? 5.5 : 4.8;
  for (const a of alivePts) {
    ctx.beginPath();
    ctx.arc(a.x, a.y, pr + 2.2, 0, Math.PI * 2);
    ctx.fillStyle = 'rgba(9,11,15,0.92)';
    ctx.fill();
    ctx.beginPath();
    ctx.arc(a.x, a.y, pr, 0, Math.PI * 2);
    ctx.fillStyle = col;
    ctx.fill();
    ctx.beginPath();
    ctx.arc(a.x, a.y, 1.8, 0, Math.PI * 2);
    ctx.fillStyle = '#090b0f';
    ctx.fill();

    if (S.view.scale > 0.075 && a.p._hero) {
      ctx.font = '600 12px Inter,system-ui,sans-serif';
      ctx.textAlign = 'center';
      ctx.textBaseline = 'top';
      ctx.lineWidth = 3;
      ctx.strokeStyle = 'rgba(9,11,15,0.9)';
      ctx.strokeText(a.p._hero, a.x, a.y + pr + 3);
      ctx.fillStyle = '#e8ecf5';
      ctx.fillText(a.p._hero, a.x, a.y + pr + 3);
    }
  }

  // Squad pill label above centroid
  const refPts = alivePts.length ? alivePts : deadPts;
  if (refPts.length) {
    let cx = 0, cy = Infinity;
    for (const pt of refPts) {
      cx += pt.x;
      if (pt.y < cy) cy = pt.y;
    }
    cx /= refPts.length;
    const statusTxt = elim
      ? `${team._short} #${team.pl}`
      : `${team._short} · ${alivePts.length}/${team.players.length}`;
    drawPill(ctx, cx, cy - 18, statusTxt, col, 'rgba(9,11,15,0.92)');
  }
  ctx.restore();
}

function drawCrosshair(ctx, x, y, s, col) {
  ctx.save();
  ctx.strokeStyle = 'rgba(9,11,15,0.85)';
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
  ctx.restore();
}

function drawPill(ctx, x, y, txt, fg, bg) {
  ctx.save();
  ctx.font = '650 12px Inter,system-ui,sans-serif';
  const w = ctx.measureText(txt).width + 12;
  const h = 20;
  const bx = clamp(x - w / 2, 6, S.cw - w - 6);
  const by = clamp(y - h / 2, 6, S.ch - h - 6);
  ctx.fillStyle = bg;
  roundRect(ctx, bx, by, w, h, 4);
  ctx.fill();
  ctx.strokeStyle = fg;
  ctx.lineWidth = 1.2;
  roundRect(ctx, bx, by, w, h, 4);
  ctx.stroke();
  ctx.fillStyle = fg;
  ctx.textAlign = 'center';
  ctx.textBaseline = 'middle';
  ctx.fillText(txt, bx + w / 2, by + h / 2 + 0.5);
  ctx.restore();
}

function drawHoverTooltip(ctx, info) {
  const team = info.team;
  const heroes = team.players.map(p => p.char || '').filter(Boolean).join(' / ');
  const line1 = `${team.name}  #${team.pl}  (${info.alive}/${team.players.length})`;
  const line2 = `${poiLabel(team.poi, team.poi_zh)}${heroes ? ' · ' + heroes : ''}`;

  ctx.save();
  ctx.font = '600 12px Inter,system-ui,sans-serif';
  const w1 = ctx.measureText(line1).width;
  ctx.font = '400 12px Inter,system-ui,sans-serif';
  const w2 = ctx.measureText(line2).width;
  const w = Math.max(w1, w2) + 20;
  const h = 42;
  const bx = clamp(info.sx + 14, 8, S.cw - w - 8);
  const by = clamp(info.sy - h - 10, 8, S.ch - h - 8);

  ctx.fillStyle = 'rgba(17,20,27,0.96)';
  roundRect(ctx, bx, by, w, h, 6);
  ctx.fill();
  ctx.strokeStyle = '#2e364a';
  ctx.lineWidth = 1;
  roundRect(ctx, bx, by, w, h, 6);
  ctx.stroke();

  ctx.textAlign = 'left';
  ctx.textBaseline = 'top';
  ctx.font = '600 12px Inter,system-ui,sans-serif';
  ctx.fillStyle = '#e8ecf5';
  ctx.fillText(line1, bx + 10, by + 6);
  ctx.font = '400 12px Inter,system-ui,sans-serif';
  ctx.fillStyle = '#8f98ad';
  ctx.fillText(line2, bx + 10, by + 23);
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

/* --------------------------------------------------- hit-testing squads -- */
function pickSquadAt(mx, my) {
  if (!S.replay) return null;
  const step = S.replay.step || 3;
  let best = null, bestD = 22;
  for (const team of S.replay.teams) {
    if (team.elimT != null && S.t >= team.elimT) continue;
    let alive = 0;
    for (const p of team.players) {
      if (isPlayerDeadAt(p, team, S.t)) continue;
      alive++;
      const w = samplePlayerAt(p, step, S.t);
      if (!w) continue;
      const s = toScreen(w.x, w.y);
      const d = Math.hypot(s.x - mx, s.y - my);
      if (d < bestD) {
        bestD = d;
        best = { team, sx: s.x, sy: s.y, alive };
      }
    }
  }
  if (best) best.alive = aliveCountAt(best.team, S.t);
  return best;
}

/* --------------------------------------------------- UI & events --------- */
function bindShell() {
  const sw = $('langSw');
  if (sw && window.I18N) {
    for (const b of sw.querySelectorAll('button')) {
      b.classList.toggle('on', b.dataset.lang === I18N.lang);
      b.onclick = () => I18N.setLang(b.dataset.lang);
    }
  }
  for (const a of document.querySelectorAll('.shell-nav a[data-nav]')) {
    a.onclick = e => {
      if (e.metaKey || e.ctrlKey || e.shiftKey) return;
      e.preventDefault();
      if (window.I18N) I18N.go(a.getAttribute('href'));
      else location.href = a.getAttribute('href');
    };
  }
}

function bindUI() {
  window.addEventListener('resize', () => { resize(); fitView(); });

  // Wolves one-click shortcut
  const wb = $('wolvesBtn');
  if (wb) {
    wb.onclick = async () => {
      S.filterTeam = WOLVES_CANON;
      S.filterPoi = '';
      S.activeSpecKey = '';
      if ($('teamSearch')) $('teamSearch').value = WOLVES_CANON;
      if ($('poiSelect')) $('poiSelect').value = '';
      updateWolvesBtnState();
      renderSpecialists();
      applyFilters();
      if (S.filteredMatches.length) {
        await openMatch(S.filteredMatches[0], WOLVES_CANON, false);
      }
    };
  }

  // Team search input
  const ts = $('teamSearch');
  if (ts) {
    ts.addEventListener('input', () => {
      S.filterTeam = ts.value;
      S.activeSpecKey = '';
      updateWolvesBtnState();
      renderSpecialists();
      applyFilters();
    });
  }

  // POI select
  const ps = $('poiSelect');
  if (ps) {
    ps.addEventListener('change', () => {
      S.filterPoi = ps.value;
      S.activeSpecKey = '';
      updateWolvesBtnState();
      renderSpecialists();
      applyFilters();
    });
  }

  // Play / Pause
  const bp = $('btnPlay');
  if (bp) {
    bp.onclick = togglePlay;
  }

  // Speed selector
  const ss = $('speedSeg');
  if (ss) {
    for (const b of ss.querySelectorAll('button')) {
      b.onclick = () => {
        S.speed = Number(b.dataset.speed) || 20;
        syncSpeedButtons();
      };
    }
  }

  // Seek bar
  const sb = $('seekBar');
  if (sb) {
    sb.addEventListener('input', () => {
      S.playing = false;
      updatePlayButton();
      S.t = (Number(sb.value) / 1000) * S.dur;
      syncTimelineUI();
      S.standingsTick = -1;
      renderStandings();
      if (S.layers.ml) refreshMlOverlay();
    });
  }

  // Fit button
  const bf = $('btnFit');
  if (bf) bf.onclick = fitView;

  // Layer toggles
  const tgMap = [
    ['tgPoi', 'poi'],
    ['tgPoly', 'poly'],
    ['tgAllNames', 'allNames'],
    ['tgFinal', 'final'],
    ['tgMl', 'ml'],
  ];
  for (const [id, key] of tgMap) {
    const el = $(id);
    if (!el) continue;
    el.onclick = () => {
      S.layers[key] = !S.layers[key];
      syncLayerButtons();
      if (key === 'ml') {
        if (S.layers.ml) refreshMlOverlay();
        else if ($('mlHud')) $('mlHud').hidden = true;
      }
    };
  }

  // Trail length segmented control
  const trSeg = $('trailSeg');
  if (trSeg) {
    for (const b of trSeg.querySelectorAll('button')) {
      b.onclick = () => {
        S.layers.trail = b.dataset.trail || '90';
        syncLayerButtons();
      };
    }
  }

  // Canvas pan / zoom / click-to-focus
  const cv = $('cv');
  if (cv) {
    cv.addEventListener('wheel', e => {
      e.preventDefault();
      const r = cv.getBoundingClientRect();
      const mx = e.clientX - r.left, my = e.clientY - r.top;
      const before = toWorld(mx, my);
      const factor = e.deltaY < 0 ? 1.16 : 1 / 1.16;
      S.view.scale = clamp(S.view.scale * factor, 0.025, 0.65);
      S.view.ox = mx - before.x * S.view.scale;
      S.view.oy = my - before.y * S.view.scale;
    }, { passive: false });

    cv.addEventListener('pointerdown', e => {
      if (e.button !== 0) return;
      cv.setPointerCapture(e.pointerId);
      S.drag = {
        id: e.pointerId,
        sx: e.clientX, sy: e.clientY,
        ox: S.view.ox, oy: S.view.oy,
        moved: false,
      };
    });

    cv.addEventListener('pointermove', e => {
      const r = cv.getBoundingClientRect();
      const mx = e.clientX - r.left, my = e.clientY - r.top;
      if (S.drag && S.drag.id === e.pointerId) {
        const dx = e.clientX - S.drag.sx;
        const dy = e.clientY - S.drag.sy;
        if (Math.hypot(dx, dy) > 4) S.drag.moved = true;
        S.view.ox = S.drag.ox + dx;
        S.view.oy = S.drag.oy + dy;
        S.hoverTeam = null;
      } else {
        S.hoverTeam = pickSquadAt(mx, my);
        cv.style.cursor = S.hoverTeam ? 'pointer' : 'grab';
      }
    });

    cv.addEventListener('pointerup', e => {
      if (!S.drag || S.drag.id !== e.pointerId) return;
      const moved = S.drag.moved;
      S.drag = null;
      if (!moved) {
        const r = cv.getBoundingClientRect();
        const hit = pickSquadAt(e.clientX - r.left, e.clientY - r.top);
        if (hit) {
          if (e.shiftKey) setCompareTeam(hit.team.name);
          else setFocusTeam(hit.team.name);
        }
      }
    });

    cv.addEventListener('pointerleave', () => { S.hoverTeam = null; });
    cv.addEventListener('dblclick', fitView);
  }

  // Keyboard shortcuts
  window.addEventListener('keydown', e => {
    const tag = (e.target && e.target.tagName) || '';
    if (tag === 'INPUT' || tag === 'SELECT' || tag === 'TEXTAREA') return;
    if (e.code === 'Space') {
      e.preventDefault();
      togglePlay();
    } else if (e.code === 'ArrowRight') {
      e.preventDefault();
      stepTime(15);
    } else if (e.code === 'ArrowLeft') {
      e.preventDefault();
      stepTime(-15);
    } else if (e.key === 'f' || e.key === 'F') {
      fitView();
    } else if (e.key >= '1' && e.key <= '6' && S.replay) {
      const r = S.replay.rings.find(x => x.l === Number(e.key));
      if (r) {
        S.t = clamp((r.ts || 0) - 10, 0, S.dur);
        syncTimelineUI();
        S.standingsTick = -1;
        renderStandings();
        if (S.layers.ml) refreshMlOverlay();
      }
    }
  });
}

function togglePlay() {
  if (!S.replay) return;
  if (S.t >= S.dur - 0.5) S.t = 20;
  S.playing = !S.playing;
  S.lastTs = performance.now();
  updatePlayButton();
}

function stepTime(deltaSec) {
  if (!S.replay) return;
  S.t = clamp(S.t + deltaSec, 0, S.dur);
  syncTimelineUI();
  S.standingsTick = -1;
  renderStandings();
  if (S.layers.ml) refreshMlOverlay();
}

boot();
