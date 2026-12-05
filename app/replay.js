'use strict';
/* =========================================================================
   ALGS · 2D 战术回放 (Tactical Replay) — page 4
   -------------------------------------------------------------------------
   Full-match 60-player 2D tactical playback for all 942 ALGS Year 6 pro
   matches, built for macro rotation study and weak-side scouting:
     - Streams compact per-match .bin.gz trajectories (~33 KB / match)
       with 60fps sub-frame linear interpolation across all 20 squads.
     - Highlights Focus Team (3 players + segmented ground trails + squad
       links + hero tags) and optional Compare Team, while keeping the
       remaining 18-19 squads as clean low-clutter dots so strong-side vs
       weak-side space is immediately legible.
     - Real-time ring shrink synced to exact match timestamps (tStart/tEnd),
       one-click Zone Auto-Frame (Z), and optional in-browser LightGBM+MLP
       final-ring contour overlay.
     - Tabbed sidebar (Matches & POI Specialists / Live 20-Team Lobby) +
       sticky layer dock + URL deep-linking (?map&match&team&t).
   ========================================================================= */

const W = 16384;
const C_FOCUS = '#ff6b35';       // Focus team (ALGS orange-red)
const C_COMPARE = '#4ea8ff';     // Optional compare team (blue)
const C_RING_CUR = '#e8ecf5';    // Active safe zone boundary
const C_RING_NEXT = '#38d39f';   // Next zone dashed preview
const C_FINAL = '#ffb020';       // Endgame target marker
const WOLVES_CANON = 'GuangZhou Wolves';
const LANDING_SETTLE_T = 45;     // Start full ground trails after dropship touchdown
const MAX_STEP_JUMP = 1800;      // Break trail on dropship/respawn/phase-runner warps

const OTHER_PALETTE = [
  '#7c8da8', '#8f9bb3', '#6f9eb5', '#87a89c', '#9c92b8',
  '#a69784', '#7a99b8', '#8da385', '#a3899e', '#7e9e9b',
];

const S = {
  data: null,
  scope: null,
  idx: null,
  map: null,
  img: null,
  imgReady: false,

  // Sidebar tab & sort
  panelTab: 'browse',   // 'browse' | 'lobby'
  matchSort: 'best',    // 'best' | 'latest'

  // Filters
  filterTeam: '',
  filterPoi: '',
  filterStage: 'all',   // 'all' | 'S1' | 'S2' | 'playoffs'
  activeSpecKey: '',    // `${team}|${poi_en}` when picked from specialist textbook
  filteredMatches: [],

  // Active loaded replay
  matchId: null,
  matchMeta: null,
  replay: null,
  replayCache: new Map(),
  loadingReplay: false,

  // Squad focus
  focusTeam: '',
  compareTeam: '',
  hoverTeam: null,
  kfSig: '',            // kill-feed signature cache (avoids DOM rebuild per rAF)
  pauseSig: '',         // pause-banner signature cache
  seekSig: '',          // seek-bar pause-marker signature cache

  // Playback state
  t: 45,
  dur: 1200,
  playing: false,
  speed: 10,
  lastTs: 0,

  // Camera
  autoZone: false,
  view: { scale: 0.05, ox: 0, oy: 0 },
  cw: 1, ch: 1, dpr: 1,
  drag: null,
  standingsTick: -1,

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
  mlCache: new Map(),
  mlPendingKey: '',
  mlResult: null,
  mlCanvas: null,
  mlCanvasKey: '',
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

function shortTeam(name, explicitTag) {
  if (explicitTag) return explicitTag;
  if (!name) return '';
  if (S.idx && S.idx.team_tags && S.idx.team_tags[name]) {
    return S.idx.team_tags[name];
  }
  const map = {
    'GuangZhou Wolves': 'WOL',
    'Wolves Esports': 'WOL',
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
    'MOM CLUBS': 'MMC',
    'Black Hole': 'BH',
    'SWQ': 'SWQ',
  };
  if (map[name]) return map[name];
  if (name.toLowerCase().includes('kinotrope')) return 'KNT';
  const parts = name.trim().split(/\s+/);
  if (parts.length >= 2) {
    return (parts[0][0] + parts[1].slice(0, 3)).toUpperCase();
  }
  return name.slice(0, 4).toUpperCase();
}

const HERO_ZH = {
  'Newcastle': '纽卡',
  'Pathfinder': '机器人',
  'Wattson': '电妹',
  'Wraith': '恶灵',
  'Bangalore': '烟妹',
  'Sparrow': '琉雀',
  'Axle': '艾瑟儿',
  'Caustic': '屁男',
  'Catalyst': '卡特',
  'Alter': '变幻',
  'Crypto': '秘客',
  'Seer': '希尔',
  'Mad Maggie': '玛吉',
  'Valkyrie': '瓦鸡',
  'Rampart': '兰伯特',
  'Gibraltar': '胖子',
  'Fuse': '暴雷',
  'Bloodhound': '狗子',
  'Vantage': '万蒂奇',
  'Conduit': '导管',
  'Mirage': '幻象',
  'Ash': '艾许',
  'Ballistic': '弹道',
  'Lifeline': '命脉',
  'Horizon': '地平线',
  'Loba': '罗芭',
  'Revenant': '亡灵',
  'Octane': '动力',
};

function heroName(ch) {
  if (!ch) return '';
  if (isZh()) return HERO_ZH[ch] || ch;
  return ch;
}

function heroTag(ch) {
  if (!ch) return '';
  if (isZh()) return HERO_ZH[ch] || ch;
  const m = {
    'Newcastle': 'NC', 'Wattson': 'WAT', 'Catalyst': 'CAT',
    'Bangalore': 'BNG', 'Crypto': 'CRY', 'Alter': 'ALT', 'Sparrow': 'SPW',
    'Axle': 'AXL', 'Gibraltar': 'GIB', 'Rampart': 'RAM', 'Fuse': 'FUS',
    'Ash': 'ASH', 'Ballistic': 'BAL', 'Wraith': 'WRA', 'Pathfinder': 'PTH',
    'Valkyrie': 'VLK', 'Bloodhound': 'BLD', 'Seer': 'SER', 'Horizon': 'HRZ',
    'Caustic': 'CAU', 'Mad Maggie': 'MAG', 'Lifeline': 'LL', 'Loba': 'LOB',
    'Conduit': 'CON', 'Mirage': 'MIR', 'Revenant': 'REV', 'Vantage': 'VNT',
    'Octane': 'OCT',
  };
  return m[ch] || ch.slice(0, 3).toUpperCase();
}

function maxJumpForStep(step) {
  return step <= 1 ? 1100 : MAX_STEP_JUMP;
}

/* ----------------------------------------------------------- boot -------- */
async function boot() {
  if (window.I18N) I18N.applyStatic();
  document.title = tr('rp.pageTitle', 'ALGS 战术回放 · Ring Lab', 'ALGS Tactical Replay · Ring Lab');

  bindShell();
  bindUI();
  if (window.I18N && typeof I18N.onChange === 'function') {
    I18N.onChange(() => {
      S.kfSig = ''; S.pauseSig = ''; S.seekSig = '';
      renderKillFeed(); renderPauseBanner(); renderSeekPauses();
    });
  }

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

  const urlP = new URLSearchParams(location.search);
  const codes = Object.keys(S.data.maps);
  const wantMap = urlP.get('map') || (window.I18N && (I18N.paramMap() || I18N.storedMap())) || '';
  if (wantMap && codes.includes(wantMap)) S.map = wantMap;
  else if (codes.includes('mp_rr_tropic_island_mu2')) S.map = 'mp_rr_tropic_island_mu2';
  else S.map = codes[0];
  if (window.I18N) I18N.rememberMap(S.map);

  const wantTeam = urlP.get('team') || '';
  const wantMatch = urlP.get('match') || '';
  const wantT = urlP.has('t') ? Number(urlP.get('t')) : null;
  if (wantTeam) S.filterTeam = wantTeam;

  buildScopeLine();
  buildMapChips();
  buildTeamDatalist();
  buildStageChips();
  buildLegend();
  buildRingJumps();
  syncLayerButtons();
  syncSpeedButtons();
  syncSortButtons();
  syncPanelTabs();

  resize();
  await loadMapImage(S.map);
  fitView();

  await onMapReady(wantMatch, wantTeam, wantT);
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

  const teams = hdr.teams || [];
  for (let ti = 0; ti < teams.length; ti++) {
    const team = teams[ti];
    team._idx = ti;
    team._col = OTHER_PALETTE[ti % OTHER_PALETTE.length];
    team._short = shortTeam(team.name || team.raw, team.tag);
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
      p._hero = heroTag(p.char);
      p.tiers = Array.isArray(p.tiers) ? p.tiers : null;
    }
  }

  const rings = (hdr.rings || []).slice().sort((a, b) => a.l - b.l);

  // Kill-feed & winner Evac Tower events (optional; older exports do not carry them).
  const kf = Array.isArray(hdr.kf) ? hdr.kf : [];
  const evacs = Array.isArray(hdr.evacs) ? hdr.evacs : [];
  // Admin-pause segments [[t0, t1], ...]; absent on matches that never paused.
  const pauses = Array.isArray(hdr.pauses) ? hdr.pauses : [];
  const teamById = new Map();
  for (const t of teams) teamById.set(t.id, t);

  return {
    id: hdr.id,
    map: hdr.map,
    dur: hdr.dur || 1200,
    step,
    div,
    rings,
    teams,
    kf,
    evacs,
    pauses,
    teamById,
  };
}

async function fetchReplay(gid) {
  if (S.replayCache.has(gid)) {
    const cached = S.replayCache.get(gid);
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
async function onMapReady(wantMatch, wantTeam, wantT) {
  populatePoiSelect();
  renderSpecialists();
  if (wantTeam) {
    S.filterTeam = wantTeam;
    const inp = $('teamSearch');
    if (inp) inp.value = wantTeam;
  }
  updateWolvesBtnState();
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
    const specs = (S.idx.specialists && S.idx.specialists[S.map]) || [];
    if (!S.filterTeam && !S.filterPoi && specs.length) {
      await selectSpecialist(specs[0], false);
      return;
    }
    targetMeta = S.filteredMatches[0] || null;
  }

  if (targetMeta) {
    const focus = S.filterTeam || targetMeta.w || '';
    await openMatch(targetMeta, focus, false, wantT);
  } else {
    renderHudEmpty();
  }
}

async function switchMap(code) {
  if (S.map === code) return;
  const wasSpec = !!S.activeSpecKey;
  S.map = code;
  S.playing = false;
  S.filterPoi = '';
  S.activeSpecKey = '';
  // If user was browsing a map-specific specialist textbook card, clear old team
  // so the new map opens its own #1 specialist automatically.
  // If user explicitly picked Wolves or typed a team, preserve across maps.
  if (wasSpec) {
    S.filterTeam = '';
    if ($('teamSearch')) $('teamSearch').value = '';
  }
  if (window.I18N) I18N.rememberMap(code);
  updateMapChipHighlight();
  updateWolvesBtnState();
  await loadMapImage(code);
  S.autoZone = false;
  syncZoomRingBtn();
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
    renderFocusCard();
    renderHudEmpty();
  }
}

function selectSpecialist(sp, autoplay) {
  S.filterTeam = sp.team;
  S.filterPoi = sp.poi_en;
  S.activeSpecKey = sp.team + '|' + sp.poi_en;
  if ($('teamSearch')) $('teamSearch').value = sp.team;
  populatePoiSelect();
  if ($('poiSelect')) $('poiSelect').value = sp.poi_en;
  updateWolvesBtnState();
  renderSpecialists();
  applyFilters();

  if (S.filteredMatches.length) {
    return openMatch(S.filteredMatches[0], sp.team, !!autoplay);
  }
}

async function openMatch(meta, preferFocus, autoplay, wantT) {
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
    }
    const rep = await fetchReplay(meta.id);
    if (S.matchId !== meta.id) return;
    S.replay = rep;
    S.dur = rep.dur || meta.dur || 1200;
    S.t = (wantT != null && !Number.isNaN(wantT))
      ? clamp(wantT, 0, S.dur)
      : Math.min(45, S.dur * 0.06);
    S.loadingReplay = false;

    const hasPrefer = preferFocus && rep.teams.some(t => t.name === preferFocus);
    if (hasPrefer) {
      S.focusTeam = preferFocus;
    } else if (S.focusTeam && rep.teams.some(t => t.name === S.focusTeam)) {
      // keep focus team
    } else {
      const winTeam = rep.teams.find(t => t.win) || rep.teams[0];
      S.focusTeam = winTeam ? winTeam.name : '';
    }
    if (S.compareTeam === S.focusTeam || !rep.teams.some(t => t.name === S.compareTeam)) {
      S.compareTeam = '';
    }

    S.standingsTick = -1;
    updateHud();
    S.kfSig = '';
    S.pauseSig = '';
    S.seekSig = '';
    renderKillFeed();
    renderPauseBanner();
    buildLegend();
    buildRingJumps();
    renderFocusCard();
    renderStandings();
    renderMatchList();
    syncTimelineUI();
    if (S.autoZone) frameActiveZone(true);
    else fitView();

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

  let exactTeamIdx = -1;
  let matchTeamIndices = null;
  if (rawQ) {
    exactTeamIdx = S.idx.teams.findIndex(t => t.toLowerCase() === qLow);
    if (exactTeamIdx >= 0) {
      matchTeamIndices = new Set([exactTeamIdx]);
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
        const row = m.t[i];
        const teamOk = !matchTeamIndices || matchTeamIndices.has(row[0]);
        const poiOk = wantPoiIdx < 0 || row[1] === wantPoiIdx;
        if (teamOk && poiOk) { ok = true; break; }
      }
      if (!ok) continue;
    }
    out.push(m);
  }

  if (S.matchSort === 'best' && exactTeamIdx >= 0) {
    out.sort((a, b) => {
      const ra = teamRowInMeta(a, exactTeamIdx);
      const rb = teamRowInMeta(b, exactTeamIdx);
      const pa = ra ? ra[2] : 20;
      const pb = rb ? rb[2] : 20;
      if (pa !== pb) return pa - pb;
      return (b.d || '').localeCompare(a.d || '');
    });
  } else {
    out.sort((a, b) => (b.d || '').localeCompare(a.d || ''));
  }

  S.filteredMatches = out;
  renderMatchList();
}

function clearFilters() {
  S.filterTeam = '';
  S.filterPoi = '';
  S.filterStage = 'all';
  S.activeSpecKey = '';
  if ($('teamSearch')) $('teamSearch').value = '';
  const sc = $('stageChips');
  if (sc) {
    for (const x of sc.querySelectorAll('.chip')) x.classList.toggle('on', x.dataset.st === 'all');
  }
  populatePoiSelect();
  updateWolvesBtnState();
  renderSpecialists();
  applyFilters();
}

/* ----------------------------------------------------------- UI builders - */
function buildScopeLine() {
  const sc = S.scope || {};
  const n = S.idx ? S.idx.match_count : S.data.matches.length;
  const sl = $('srcLine');
  if (sl) {
    sl.textContent = tr('rp.src', '{n} 场 · 60 人全程轨迹', '{n} games · 60 players tracked', { n });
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

function resolveTeamFilterIndices(rawQ) {
  const q = (rawQ || '').trim();
  if (!q || !S.idx) return { exactIdx: -1, indices: null };
  const qLow = q.toLowerCase();
  const exactIdx = S.idx.teams.findIndex(t => t.toLowerCase() === qLow);
  if (exactIdx >= 0) return { exactIdx, indices: new Set([exactIdx]) };
  const indices = new Set();
  for (let i = 0; i < S.idx.teams.length; i++) {
    if (S.idx.teams[i].toLowerCase().includes(qLow)) indices.add(i);
  }
  return { exactIdx: -1, indices };
}

function populatePoiSelect() {
  const sel = $('poiSelect');
  if (!sel || !S.idx) return;
  const list = (S.idx.pois && S.idx.pois[S.map]) || [];
  const { indices: teamIndices } = resolveTeamFilterIndices(S.filterTeam);

  // Count how many matches (under current map + stage + team filter) drop each POI
  const counts = new Map();
  let totalForTeam = 0;
  for (const m of S.idx.matches) {
    if (m.m !== S.map) continue;
    if (S.filterStage === 'S1' && m.s !== 'Y6-Split1') continue;
    if (S.filterStage === 'S2' && m.s !== 'Y6-Split2') continue;
    if (S.filterStage === 'playoffs' && !String(m.lg || '').toLowerCase().includes('playoff')) continue;
    if (teamIndices) {
      let matched = false;
      for (let i = 0; i < m.t.length; i++) {
        const row = m.t[i];
        if (teamIndices.has(row[0])) {
          counts.set(row[1], (counts.get(row[1]) || 0) + 1);
          matched = true;
        }
      }
      if (matched) totalForTeam++;
    } else {
      for (let i = 0; i < m.t.length; i++) {
        const pi = m.t[i][1];
        counts.set(pi, (counts.get(pi) || 0) + 1);
      }
      totalForTeam++;
    }
  }

  sel.innerHTML = '';
  const allOpt = document.createElement('option');
  allOpt.value = '';
  const unit = isZh() ? '场' : 'g';
  allOpt.textContent = teamIndices
    ? `${tr('rp.allPoi', '全部落点', 'All landings')} (${totalForTeam}${unit})`
    : tr('rp.allPoi', '全部落点', 'All landings');
  sel.appendChild(allOpt);

  const items = [];
  for (let i = 0; i < list.length; i++) {
    const cnt = counts.get(i) || 0;
    if (teamIndices && cnt === 0) continue; // Only keep POIs this team actually dropped!
    items.push({ en: list[i][0], zh: list[i][1], cnt });
  }
  if (teamIndices) {
    items.sort((a, b) => b.cnt - a.cnt || poiLabel(a.en, a.zh).localeCompare(poiLabel(b.en, b.zh), isZh() ? 'zh' : 'en'));
  } else {
    items.sort((a, b) => poiLabel(a.en, a.zh).localeCompare(poiLabel(b.en, b.zh), isZh() ? 'zh' : 'en'));
  }

  let hasSelected = false;
  for (const it of items) {
    const opt = document.createElement('option');
    opt.value = it.en;
    opt.textContent = teamIndices ? `${poiLabel(it.en, it.zh)} (${it.cnt}${unit})` : poiLabel(it.en, it.zh);
    if (it.en === S.filterPoi) hasSelected = true;
    sel.appendChild(opt);
  }
  if (S.filterPoi && !hasSelected) {
    S.filterPoi = '';
  }
  sel.value = S.filterPoi || '';
}

function buildStageChips() {
  const host = $('stageChips');
  if (!host) return;
  const defs = [
    ['all', tr('rp.stage.all', '全部', 'All')],
    ['S2', tr('rp.stage.s2', 'Split 2', 'Split 2')],
    ['S1', tr('rp.stage.s1', 'Split 1', 'Split 1')],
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
      populatePoiSelect();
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

function syncPanelTabs() {
  const tabs = $('panelTabs');
  if (tabs) {
    for (const b of tabs.querySelectorAll('button[data-ptab]')) {
      b.classList.toggle('on', b.dataset.ptab === S.panelTab);
    }
  }
  if ($('tabBrowse')) $('tabBrowse').hidden = S.panelTab !== 'browse';
  if ($('tabLobby')) $('tabLobby').hidden = S.panelTab !== 'lobby';
}

function syncSortButtons() {
  const seg = $('sortSeg');
  if (!seg) return;
  for (const b of seg.querySelectorAll('button[data-sort]')) {
    b.classList.toggle('on', b.dataset.sort === S.matchSort);
  }
}

function syncZoomRingBtn() {
  const b = $('btnZoomRing');
  if (b) b.classList.toggle('on', !!S.autoZone);
}

function renderSpecialists() {
  const host = $('specList');
  if (!host || !S.idx) return;
  const specs = (S.idx.specialists && S.idx.specialists[S.map]) || [];
  host.innerHTML = '';
  for (const sp of specs.slice(0, 10)) {
    const key = sp.team + '|' + sp.poi_en;
    const btn = document.createElement('button');
    btn.className = 'spec-card' + (S.activeSpecKey === key ? ' on' : '');
    const grpTag = sp.grp ? `<span class="spec-grp">${esc(sp.grp)}</span>` : '';
    const t5Pct = sp.top5 <= sp.n ? Math.round((sp.top5 / Math.max(1, sp.n)) * 100) : Math.round(sp.top5);
    const winTxt = sp.wins > 0 ? tr('rp.spec.win', '{w} 鸡', '{w}W', { w: sp.wins }) : tr('rp.spec.t5', '前五 {p}%', 'T5 {p}%', { p: t5Pct });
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
  if (note) note.textContent = list.length + (isZh() ? ' 场' : 'g');

  if (!list.length) {
    host.innerHTML = `<div class="rp-empty">${esc(tr('rp.noMatch', '该筛选下暂无对局', 'No match in this filter'))}</div>`;
    return;
  }

  const rawTeam = (S.filterTeam || '').trim();
  const teamIdx = rawTeam ? S.idx.teams.findIndex(t => t.toLowerCase() === rawTeam.toLowerCase()) : -1;
  const mapPois = (S.idx.pois && S.idx.pois[S.map]) || [];

  const frag = document.createDocumentFragment();
  const limit = Math.min(list.length, 80);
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

function playerTierAt(p, t) {
  if (!p || !Array.isArray(p.tiers)) return null;
  let lv = 0;
  for (let i = 0; i < p.tiers.length; i++) {
    const pair = p.tiers[i];
    if (pair[0] <= t && pair[1] > lv) lv = pair[1];
  }
  return clamp(lv, 0, 3);
}

function tierText(lv) {
  if (lv == null) return '';
  if (isZh()) return ['白', '蓝', '紫', '红'][lv] || '';
  return ['W', 'B', 'P', 'R'][lv] || '';
}

function renderFocusCard() {
  const host = $('focusCard');
  if (!host) return;
  if (!S.replay) { host.innerHTML = ''; return; }
  const team = S.replay.teams.find(t => t.name === S.focusTeam);
  if (!team) { host.innerHTML = ''; return; }
  const playersHtml = team.players.map(p => {
    const dead = isPlayerDeadAt(p, team, S.t);
    const lv = playerTierAt(p, S.t);
    const evoHtml = lv != null
      ? `<span class="fc-evo evo-t${lv}">${esc(tierText(lv))}</span>`
      : '';
    return `<div class="fc-pl${dead ? ' dead' : ''}">` +
      `<div class="fc-hero"><span>${esc(heroName(p.char) || '—')}</span>${evoHtml}</div>` +
      `<div class="fc-id">${esc(p.name || '—')}</div>` +
    `</div>`;
  }).join('');
  host.innerHTML =
    `<div class="fc-head"><span class="fc-name">${esc(team.name)} #${team.pl}</span>` +
    `<span class="fc-poi">${esc(poiLabel(team.poi, team.poi_zh))}</span></div>` +
    `<div class="fc-roster">${playersHtml}</div>`;
}

function renderStandings() {
  const host = $('standList');
  const note = $('standNote');
  if (!host) return;
  if (!S.replay) {
    host.innerHTML = '';
    if (note) note.textContent = '';
    return;
  }

  let aliveSquads = 0;
  let alivePlayers = 0;
  let totalPlayers = 0;
  const totalSquads = S.replay.teams.length;
  const frag = document.createDocumentFragment();
  for (const team of S.replay.teams) {
    const aliveN = aliveCountAt(team, S.t);
    const elim = aliveN === 0;
    if (!elim) aliveSquads++;
    alivePlayers += aliveN;
    totalPlayers += team.players.length;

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
  if (note) note.textContent = aliveSquads + '/' + totalSquads;
  const ab = $('aliveBadge');
  if (ab) {
    ab.textContent = tr('rp.aliveFull', '{sq}/{sqt} 队 · {pl}/{plt} 人', '{sq}/{sqt} squads · {pl}/{plt} alive', {
      sq: aliveSquads, sqt: totalSquads, pl: alivePlayers, plt: totalPlayers,
    });
  }
  updateHeroBadge();
  updatePhaseBadge();
}

function setFocusTeam(name) {
  if (!name) return;
  if (S.compareTeam === name) S.compareTeam = '';
  S.focusTeam = name;
  updateHud();
  renderFocusCard();
  renderStandings();
  buildLegend();
  S.kfSig = '';
  renderKillFeed();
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

function updatePhaseBadge() {
  const pb = $('phaseBadge');
  if (!pb || !S.replay) {
    if (pb) pb.textContent = '';
    return;
  }
  const rs = ringStateAt(S.replay.rings, S.t, S.replay.pauses);
  if (S.t < 45) {
    pb.textContent = tr('rp.phase.drop', '落地搜刮', 'Drop');
  } else if (rs.current && rs.current.shrinking) {
    pb.textContent = rs.current.l >= 6
      ? tr('rp.phase.end', '终圈决战', 'Endgame')
      : tr('rp.phase.shrink', 'R{l} 缩圈中', 'R{l} closing', { l: rs.current.l });
  } else if (rs.next) {
    pb.textContent = tr('rp.phase.wait', '等待 R{l}', 'Pre-R{l}', { l: rs.next.l });
  } else {
    pb.textContent = tr('rp.phase.end', '终圈决战', 'Endgame');
  }
}

function updateHeroBadge() {
  const hb = $('heroBadge');
  if (!hb || !S.replay) {
    if (hb) hb.innerHTML = '';
    return;
  }
  const focus = S.replay.teams.find(t => t.name === S.focusTeam);
  if (!focus) { hb.innerHTML = ''; return; }
  const parts = [];
  for (const p of focus.players) {
    const nm = heroName(p.char);
    if (!nm) continue;
    const lv = playerTierAt(p, S.t);
    const dot = lv != null ? `<i class="evo-dot evo-${lv}" title="${esc(tierText(lv))}"></i>` : '';
    parts.push(`<span class="hb-it">${dot}${esc(nm)}</span>`);
  }
  hb.innerHTML = parts.join('');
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
  updateHeroBadge();
  updatePhaseBadge();
}

function renderHudEmpty() {
  if ($('matchTitle')) $('matchTitle').textContent = tr('rp.empty', '先选一场对局', 'Select a match to start');
  if ($('matchMeta')) $('matchMeta').textContent = '';
  if ($('aliveBadge')) $('aliveBadge').textContent = '';
  if ($('phaseBadge')) $('phaseBadge').textContent = '';
  if ($('heroBadge')) $('heroBadge').textContent = '';
}

/* -------------------------------------------------------- kill feed ----- */
const KF_WIN = 30;                 // seconds of combat history kept on screen
const KF_MQ = (typeof window !== 'undefined' && typeof window.matchMedia === 'function')
  ? window.matchMedia('(max-width:900px)')
  : null;

const KF_VERB = {
  down: ['rp.kf.down', '击倒', 'knocked'],
  kill: ['rp.kf.kill', '击杀', 'eliminated'],
  rev:  ['rp.kf.rev',  '拉起', 'revived'],
  revd: ['rp.kf.revd', '被拉起', 'revived'],
  die:  ['rp.kf.die',  '阵亡', 'eliminated'],
  resp: ['rp.kf.resp', '复活', 'respawned'],
  elim: ['rp.kf.elim', '全队淘汰', 'Squad eliminated'],
};

/* ------------------------------------------------- pause banner / toast --- */
/* 手动停在暂停段里（暂停播放）时，舞台顶部居中的极简状态条。
   只有「人为停进去」才出现；播放中会被自动跳过，看不到它。 */
function renderPauseBanner() {
  const el = $('pauseBanner');
  if (!el) return;
  const pz = S.replay ? pauseAt(S.replay.pauses, S.t) : null;
  const show = !!pz && !S.playing;
  if (!show) {
    if (!el.hidden) el.hidden = true;
    S.pauseSig = '';
    return;
  }
  const sig = pz[0] + '|' + pz[1] + '|' + (isZh() ? 'z' : 'e');
  if (el.hidden) el.hidden = false;
  if (sig === S.pauseSig) return;       // 2.5s 轮询式调用，签名不变就不重写 DOM
  S.pauseSig = sig;

  el.innerHTML =
    '<span class="pb-span">' +
      esc(tr('rp.pause.banner', '裁判暂停中 {a}–{b}', 'Match paused {a}–{b}',
             { a: fmtTime(pz[0]), b: fmtTime(pz[1]) })) +
    '</span>' +
    '<button type="button" class="pb-skip">' +
      esc(tr('rp.pause.skip', '跳至恢复', 'Skip to resume')) +
    '</button>';

  const btn = el.querySelector('.pb-skip');
  if (btn) {
    btn.onclick = () => {
      if (!S.replay) return;
      S.t = clamp(pz[1], 0, S.dur);
      S.standingsTick = -1;
      syncTimelineUI();
      renderFocusCard();
      renderStandings();
      renderKillFeed();
      if (S.autoZone) frameActiveZone(true);
      if (S.layers.ml) refreshMlOverlay();
      S.pauseSig = '';
      renderPauseBanner();
    };
  }
}

/* 2.5 秒自动消失的顶部轻量提示；不弹窗、不打断播放。 */
let pauseToastTimer = 0;
function showPauseToast(pz) {
  const el = $('pauseToast');
  if (!el) return;
  el.textContent = tr('rp.pause.toast', '已跳过裁判暂停 {a}–{b}（{d}）',
                      'Skipped admin pause {a}–{b} ({d})',
                      { a: fmtTime(pz[0]), b: fmtTime(pz[1]),
                        d: fmtDuration(pz[1] - pz[0]) });
  el.hidden = false;
  if (pauseToastTimer) clearTimeout(pauseToastTimer);
  pauseToastTimer = setTimeout(() => {
    pauseToastTimer = 0;
    const t = $('pauseToast');
    if (t) t.hidden = true;
  }, 2500);
}

/* 进度条轨道上的暂停段底纹：把每个 [p0, p1] 投影成 [p0/dur, p1/dur] 的色块。 */
function renderSeekPauses() {
  const host = $('seekPause');
  if (!host) return;
  const pauses = S.replay && Array.isArray(S.replay.pauses) ? S.replay.pauses : [];
  const dur = S.dur > 0 ? S.dur : 0;
  const sig = pauses.length + '|' + dur;
  if (sig === S.seekSig) return;
  S.seekSig = sig;
  host.innerHTML = '';
  if (!pauses.length || !dur) return;
  for (const p of pauses) {
    if (!p || p.length < 2) continue;
    const a = clamp(p[0] / dur, 0, 1);
    const b = clamp(p[1] / dur, 0, 1);
    if (b <= a) continue;
    const seg = document.createElement('i');
    seg.className = 'skp-seg';
    seg.style.left = (a * 100).toFixed(3) + '%';
    seg.style.width = ((b - a) * 100).toFixed(3) + '%';
    host.appendChild(seg);
  }
}

function kfVerb(k) {
  const r = KF_VERB[k];
  return r ? tr(r[0], r[1], r[2]) : String(k || '');
}

/* "ZETA_YukaF" -> "ZETA YukaF", "KN_xxxx" -> "KN xxxx" */
function kfName(team, idx) {
  if (!team) return '';
  const p = (team.players || [])[idx];
  if (!p || !p.name) return '';
  const nm = String(p.name);
  const tag = team._short || team.tag || '';
  if (tag) {
    const re = new RegExp('^' + tag.replace(/[.*+?^${}()|[\]\\]/g, '\\$&') + '[_\\s-]+', 'i');
    if (re.test(nm)) return tag + ' ' + nm.replace(re, '');
  }
  return tag ? (tag + ' ' + nm) : nm;
}

function renderKillFeed() {
  const host = $('killFeed');
  if (!host) return;
  const clear = () => {
    if (host.innerHTML !== '') host.innerHTML = '';
    S.kfSig = '';
  };
  if (!S.replay || !S.focusTeam) { clear(); return; }
  const focus = S.replay.teams.find(t => t.name === S.focusTeam);
  if (!focus) { clear(); return; }

  const kf = Array.isArray(S.replay.kf) ? S.replay.kf : [];
  const t = S.t;
  const isMobile = !!(KF_MQ && KF_MQ.matches);
  const maxRows = isMobile ? 3 : 5;
  const teamById = S.replay.teamById;

  const list = [];
  const win = Math.max(KF_WIN, (S.speed || 10) * 4.5);
  for (const e of kf) {
    if (!e || typeof e.t !== 'number') continue;
    if (e.t > t || t - e.t > win) continue;
    if (e.at !== focus.id && e.vt !== focus.id) continue;   // never report other squads
    list.push(e);
  }
  if (focus.elimT != null && t >= focus.elimT && t - focus.elimT <= win) {
    list.push({ t: focus.elimT, k: 'elim' });
  }
  if (focus.win && Array.isArray(S.replay.evacs)) {
    for (const ev of S.replay.evacs) {
      if (!ev || typeof ev.t !== 'number') continue;
      if (ev.t > t || t - ev.t > win) continue;
      list.push({ t: ev.t, k: 'evac', ap: ev.p, rode: ev.rode || 0 });
    }
  }
  if (!list.length) { clear(); return; }

  list.sort((a, b) => a.t - b.t);
  const shown = list.length > maxRows ? list.slice(list.length - maxRows) : list;

  // Rebuild only when the visible event set / language / breakpoint changes.
  const sig = focus.id + '|' + maxRows + '|' + (isZh() ? 'z' : 'e') + '|' +
    shown.map(e => e.t + e.k + (e.at == null ? '' : e.at) + (e.ap == null ? '' : e.ap) +
      (e.vt == null ? '' : e.vt) + (e.vp == null ? '' : e.vp) + (e.rode == null ? '' : 'r' + e.rode)).join(',');
  if (sig === S.kfSig) return;
  S.kfSig = sig;

  const teamOf = id => (id == null ? null
    : (teamById ? teamById.get(id) : S.replay.teams.find(x => x.id === id)));

  const rows = [];
  for (const e of shown) {
    let cls = '';
    let verb = '';
    let x = '';
    let y = '';
    const atT = teamOf(e.at);
    const vtT = teamOf(e.vt);

    if (e.k === 'elim') {
      cls = 'kf-elim';
      verb = kfVerb('elim');
      x = focus._short || shortTeam(focus.name, focus.tag);
      y = focus.pl != null ? '(#' + focus.pl + ')' : '';
    } else if (e.k === 'evac') {
      const rode = e.rode || 0;
      cls = rode > 0 ? 'kf-evac' : 'kf-evac-no';
      verb = rode > 0
        ? tr('rp.kf.evacRide', '起伞·坐飞 {n}人', 'Evac ({n} flew)', { n: rode })
        : tr('rp.kf.evacNo', '起伞·未坐', 'Evac (unused)');
      x = kfName(focus, e.ap);
    } else if (e.k === 'down' || e.k === 'kill') {
      const mine = e.at === focus.id;
      cls = e.k === 'kill' ? (mine ? 'kf-kill' : 'kf-kill-v')
                           : (mine ? 'kf-down' : 'kf-dn-v');
      verb = kfVerb(e.k);
      if (mine) {
        x = kfName(focus, e.ap);
        y = kfName(vtT, e.vp);
      } else {
        // at/ap missing (storm or fall damage): show the victim only
        x = kfName(atT, e.ap);
        y = kfName(focus, e.vp);
      }
    } else if (e.k === 'rev') {
      if (e.at != null && e.at === focus.id) {
        cls = 'kf-rev';
        verb = kfVerb('rev');
        x = kfName(focus, e.ap);
        y = kfName(vtT, e.vp);
      } else {
        cls = 'kf-revd';
        verb = kfVerb('revd');
        x = kfName(focus, e.vt === focus.id ? e.vp : e.ap);
      }
    } else if (e.k === 'die') {
      cls = 'kf-die';
      verb = kfVerb('die');
      x = kfName(focus, e.vt === focus.id ? e.vp : e.ap);
    } else if (e.k === 'resp') {
      cls = 'kf-resp';
      verb = kfVerb('resp');
      x = kfName(focus, e.vt === focus.id ? e.vp : e.ap);
    } else {
      continue;
    }

    rows.push(
      '<div class="kf-row ' + cls + '">' +
        '<span class="kf-t">' + fmtTime(e.t) + '</span>' +
        (x ? '<span class="kf-x">' + esc(x) + '</span>' : '') +
        '<span class="kf-v">' + esc(verb) + '</span>' +
        (y ? '<span class="kf-y">' + esc(y) + '</span>' : '') +
      '</div>'
    );
  }
  host.innerHTML = rows.join('');
}

function buildRingJumps() {
  const host = $('ringJumps');
  if (!host) return;
  host.innerHTML = '';

  const jumps = [{ key: 'drop', label: tr('rp.jump.drop', '落地', 'Drop'), t: 45 }];
  const rings = S.replay ? S.replay.rings : [];
  for (let l = 1; l <= 6; l++) {
    const r = rings.find(x => x.l === l);
    if (!r) continue;
    const jt = l === 1 ? Math.max(45, (r.ts || 120) - 10) : Math.max(0, (r.ts || 0) - 10);
    jumps.push({ key: 'r' + l, label: 'R' + l, t: jt, level: l });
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
      renderFocusCard();
      renderStandings();
      renderKillFeed();
      if (S.autoZone) frameActiveZone(true);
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
  items.push(`<span class="lg-it"><i style="background:#8f9bb3"></i>${esc(tr('rp.leg.other', '其余战队', 'Other teams'))}</span>`);
  items.push(`<span class="lg-it"><i class="ring" style="border-color:${C_RING_NEXT}"></i>${esc(tr('rp.leg.next', '下一圈', 'Next ring'))}</span>`);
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
  renderSeekPauses();
  if (trEl) {
    trEl.textContent = fmtTime(S.t) + ' / ' + fmtTime(S.dur);
  }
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
  const x0 = player.xs[i0], y0 = player.ys[i0];
  const x1 = player.xs[i1], y1 = player.ys[i1];
  // Don't linearly smear across a huge warp jump
  if (Math.hypot(x1 - x0, y1 - y0) > maxJumpForStep(step)) {
    return a < 0.5 ? { x: x0, y: y0 } : { x: x1, y: y1 };
  }
  return { x: x0 + (x1 - x0) * a, y: y0 + (y1 - y0) * a };
}

function activeRingLevelAt(rings, t) {
  if (!rings || !rings.length) return 1;
  let lv = 1;
  for (const r of rings) {
    if (t + 12 >= (r.ts || 0)) lv = r.l;
  }
  return lv;
}

/* ------------------------------------------------------- admin pauses ---- */
/* 返回包含 t 的暂停区间 [p0, p1]（左闭右开），没有则 null。 */
function pauseAt(pauses, t) {
  if (!Array.isArray(pauses)) return null;
  for (let i = 0; i < pauses.length; i++) {
    const p = pauses[i];
    if (!p || p.length < 2) continue;
    if (t >= p[0] && t < p[1]) return p;
  }
  return null;
}

/* 区间 [a, b] 与所有暂停段的重叠总秒数。 */
function pausedOverlap(a, b, pauses) {
  if (!Array.isArray(pauses) || !pauses.length || b <= a) return 0;
  let sum = 0;
  for (let i = 0; i < pauses.length; i++) {
    const p = pauses[i];
    if (!p || p.length < 2) continue;
    const lo = Math.max(a, p[0]);
    const hi = Math.min(b, p[1]);
    if (hi > lo) sum += hi - lo;
  }
  return sum;
}

/* 02:27–04:30 这种区间文案；时长写成 2分03秒 / 2m 03s。 */
function fmtSpan(a, b) {
  return fmtTime(a) + '–' + fmtTime(b);
}

function fmtDuration(sec) {
  const s = Math.max(0, Math.round(sec || 0));
  const m = Math.floor(s / 60);
  const r = s % 60;
  if (isZh()) return m + '分' + String(r).padStart(2, '0') + '秒';
  return m + 'm ' + String(r).padStart(2, '0') + 's';
}

function ringStateAt(rings, t, pauses) {
  if (!rings || !rings.length) return { current: null, next: null, knownLevel: 0 };

  let current = null;
  let next = null;
  let knownLevel = 0;

  const r1 = rings[0];
  if (t < r1.ts) {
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
      // 裁判暂停期间毒圈不缩：把暂停时长从圈的总时长与已过时长里都扣掉，
      // 于是暂停段内 u 完全不动（毒圈静止），恢复后按真实速度继续缩。
      const span = Math.max(1, r.te - r.ts);
      const effSpan = Math.max(1, span - pausedOverlap(r.ts, r.te, pauses));
      const effElapsed = Math.max(0, (t - r.ts) - pausedOverlap(r.ts, t, pauses));
      const u = clamp(effElapsed / effSpan, 0, 1);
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

  const rs = ringStateAt(S.replay.rings, S.t, S.replay.pauses);
  const k = clamp(rs.knownLevel || 1, 1, 4);
  const key = S.replay.id + '|' + k;

  if (S.mlCache.has(key)) {
    S.mlResult = S.mlCache.get(key);
    if (hud) {
      hud.hidden = false;
      hud.textContent = tr('rp.ml.ready', 'ML 终圈就绪 · 基于 R1–R{k}', 'ML final ring ready · from R1–R{k}', { k });
    }
    return;
  }

  if (S.mlPendingKey === key) return;
  S.mlPendingKey = key;
  if (hud) {
    hud.hidden = false;
    hud.textContent = tr('rp.ml.calc', '正在计算终圈', 'Computing final ring');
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
      if (S.replay && S.replay.id + '|' + clamp(ringStateAt(S.replay.rings, S.t, S.replay.pauses).knownLevel || 1, 1, 4) === key) {
        S.mlResult = res;
        if (hud) {
          hud.hidden = false;
          hud.textContent = tr('rp.ml.ready', 'ML 终圈就绪 · 基于 R1–R{k}', 'ML final ring ready · from R1–R{k}', { k });
        }
      }
    }
  } catch (e) {
    if (hud) {
      hud.hidden = false;
      hud.textContent = tr('rp.ml.fail', 'ML 叠层不可用', 'ML overlay unavailable');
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

function viewportMargins() {
  const bar = $('playerBar');
  const bot = bar ? Math.min(bar.offsetHeight + 22, S.ch * 0.28) : 76;
  const top = S.cw <= 900 ? 52 : 66;
  return { top, bot };
}

function fitView() {
  const { top, bot } = viewportMargins();
  const availW = Math.max(120, S.cw - 24);
  const availH = Math.max(120, S.ch - top - bot);
  const sc = Math.min(availW / W, availH / W);
  S.view.scale = sc;
  S.view.ox = (S.cw - W * sc) / 2;
  S.view.oy = top + (availH - W * sc) / 2;
}

function frameActiveZone(immediate) {
  if (!S.replay) { fitView(); return; }
  const rs = ringStateAt(S.replay.rings, S.t, S.replay.pauses);
  const z = (rs.current && rs.current.r > 20) ? rs.current : rs.next;
  if (!z || z.r >= W * 0.42) {
    fitView();
    return;
  }
  const { top, bot } = viewportMargins();
  const availW = Math.max(120, S.cw - 40);
  const availH = Math.max(120, S.ch - top - bot - 16);
  const padR = Math.max(z.r * 1.42, 950);
  const targetScale = clamp(Math.min(availW / (padR * 2), availH / (padR * 2)), 0.03, 0.48);
  const targetOx = S.cw / 2 - z.x * targetScale;
  const targetOy = top + availH / 2 - z.y * targetScale;
  if (immediate) {
    S.view.scale = targetScale;
    S.view.ox = targetOx;
    S.view.oy = targetOy;
  } else {
    const k = 0.14;
    S.view.scale += (targetScale - S.view.scale) * k;
    S.view.ox += (targetOx - S.view.ox) * k;
    S.view.oy += (targetOy - S.view.oy) * k;
  }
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
    // 播放中撞进裁判暂停段：直接跳到恢复时刻，不回放 60 人定格的死时间。
    // 只认「刚跨进区间」这一瞬间，避免在段内反复触发。
    const pz = pauseAt(S.replay.pauses, S.t);
    if (pz && S.t >= pz[0] + 0.5) {
      S.t = pz[1];
      syncTimelineUI();
      S.standingsTick = -1;
      renderFocusCard();
      renderStandings();
      renderKillFeed();
      if (S.autoZone) frameActiveZone(true);
      if (S.layers.ml) refreshMlOverlay();
      showPauseToast(pz);
    }
    syncTimelineUI();
    if (S.autoZone) frameActiveZone(false);

    const bucket = Math.floor(S.t / 3);
    if (bucket !== S.standingsTick) {
      S.standingsTick = bucket;
      renderFocusCard();
      renderStandings();
      if (S.layers.ml) refreshMlOverlay();
    }
  }
  renderKillFeed();
  renderPauseBanner();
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

  ctx.fillStyle = '#090b0f';
  ctx.fillRect(0, 0, S.cw, S.ch);

  const p0 = toScreen(0, 0);
  const sz = W * S.view.scale;
  if (S.imgReady && S.img) {
    ctx.drawImage(S.img, p0.x, p0.y, sz, sz);
    ctx.fillStyle = 'rgba(9,11,15,0.22)';
    ctx.fillRect(p0.x, p0.y, sz, sz);
  } else {
    ctx.fillStyle = '#11141b';
    ctx.fillRect(p0.x, p0.y, sz, sz);
  }

  if (S.data && S.map && S.data.maps[S.map]) {
    drawPois(ctx, S.data.maps[S.map].pois);
  }

  if (S.layers.ml && S.mlResult && S.replay) {
    drawMlOverlay(ctx, S.mlResult);
  }

  if (S.replay) {
    const rs = ringStateAt(S.replay.rings, S.t, S.replay.pauses);
    drawRings(ctx, rs, S.replay.rings);
    drawSquads(ctx, S.replay);
    drawEvacTowers(ctx, S.replay);
  }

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

  if (rs.next && rs.next.r > 2 && St) {
    const nc = toScreen(rs.next.x, rs.next.y);
    const nrad = rs.next.r * S.view.scale;
    St.circle(ctx, nc.x, nc.y, nrad, { color: C_RING_NEXT, width: 2.0, dash: [7, 5], halo: 0.72 });
  }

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

  for (const team of otherTeams) {
    if (team.elimT != null && S.t >= team.elimT) continue;
    drawOtherSquad(ctx, team, step);
  }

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

  let cx = 0, cy = 0;
  for (const pt of pts) { cx += pt.x; cy += pt.y; }
  cx /= pts.length;
  cy /= pts.length;

  ctx.save();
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

function buildGroundTrailSegments(p, step, startT, endT) {
  const fiStart = Math.max(0, Math.ceil(startT / step));
  const fiEnd = Math.min(p.xs.length - 1, Math.floor(endT / step));
  const maxJ = maxJumpForStep(step);
  const segs = [];
  let curSeg = [];
  let prevX = null, prevY = null;

  for (let fi = fiStart; fi <= fiEnd; fi++) {
    const x = p.xs[fi], y = p.ys[fi];
    if (prevX != null && Math.hypot(x - prevX, y - prevY) > maxJ) {
      if (curSeg.length >= 2) segs.push(curSeg);
      curSeg = [];
    }
    const s = toScreen(x, y);
    curSeg.push([s.x, s.y]);
    prevX = x; prevY = y;
  }
  const tail = samplePlayerAt(p, step, endT);
  if (tail && (prevX == null || Math.hypot(tail.x - prevX, tail.y - prevY) <= maxJ)) {
    const sc = toScreen(tail.x, tail.y);
    curSeg.push([sc.x, sc.y]);
  }
  if (curSeg.length >= 2) segs.push(curSeg);
  return segs;
}

function drawHighlightSquad(ctx, team, step, col, isFocus) {
  const elim = team.elimT != null && S.t >= team.elimT;
  const maxT = elim ? team.elimT : S.t;
  const trailMode = S.layers.trail;

  if (trailMode !== '0' && window.Stroke) {
    const startT = trailMode === 'all' ? LANDING_SETTLE_T : Math.max(LANDING_SETTLE_T, maxT - 90);
    for (const p of team.players) {
      const pEndT = p.dieT != null ? Math.min(maxT, p.dieT) : maxT;
      if (pEndT <= startT || !p.xs.length) continue;
      const segs = buildGroundTrailSegments(p, step, startT, pEndT);
      if (segs.length) {
        Stroke.polylines(ctx, segs, {
          color: elim ? 'rgba(255,107,53,0.45)' : col,
          width: isFocus ? 2.1 : 1.7,
          halo: 0.65,
        });
      }
    }
  }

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

  const pr = isFocus ? 5.5 : 4.8;
  // Pass 1: draw all living player dots first (so dots never cover hero labels)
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
  }

  // Pass 2: draw hero labels cleanly (compact single line if tightly clustered, else per-player)
  if ((isFocus || S.view.scale > 0.075) && alivePts.length) {
    let maxSpan = 0, sumX = 0, maxY = -Infinity;
    for (let i = 0; i < alivePts.length; i++) {
      sumX += alivePts[i].x;
      if (alivePts[i].y > maxY) maxY = alivePts[i].y;
      for (let j = i + 1; j < alivePts.length; j++) {
        const d = Math.hypot(alivePts[i].x - alivePts[j].x, alivePts[i].y - alivePts[j].y);
        if (d > maxSpan) maxSpan = d;
      }
    }
    ctx.font = '600 12px Inter,system-ui,sans-serif';
    ctx.textAlign = 'center';
    ctx.textBaseline = 'top';
    ctx.lineWidth = 3.2;
    ctx.strokeStyle = 'rgba(9,11,15,0.92)';
    ctx.fillStyle = '#e8ecf5';

    if (alivePts.length > 1 && maxSpan < 26) {
      const line = alivePts.map(a => a.p._hero).filter(Boolean).join('·');
      if (line) {
        const lx = sumX / alivePts.length;
        const ly = maxY + pr + 5;
        ctx.strokeText(line, lx, ly);
        ctx.fillText(line, lx, ly);
      }
    } else {
      const drawnHeroLabels = [];
      for (const a of alivePts) {
        if (!a.p._hero) continue;
        let ly = a.y + pr + 4;
        for (const prev of drawnHeroLabels) {
          if (Math.abs(a.x - prev.x) < 34 && Math.abs(ly - prev.y) < 14) {
            ly = prev.y + 14;
          }
        }
        drawnHeroLabels.push({ x: a.x, y: ly });
        ctx.strokeText(a.p._hero, a.x, ly);
        ctx.fillText(a.p._hero, a.x, ly);
      }
    }
  }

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

function drawEvacTowers(ctx, rep) {
  const evacs = rep.evacs;
  if (!evacs || !evacs.length) return;
  const focus = rep.teams.find(t => t.name === S.focusTeam);
  if (!focus || !focus.win) return;

  // Locate Focus Team's pill anchor so active Evac pill never covers WOL · 3/3
  const step = rep.step || 3;
  let fcx = null, fcy = Infinity, fcnt = 0;
  for (const p of focus.players) {
    const dead = isPlayerDeadAt(p, focus, S.t);
    const sampleT = dead ? (p.dieT != null ? p.dieT : (focus.elimT || S.t)) : S.t;
    const w = samplePlayerAt(p, step, sampleT);
    if (!w) continue;
    const pt = toScreen(w.x, w.y);
    fcx = (fcx || 0) + pt.x;
    if (pt.y < fcy) fcy = pt.y;
    fcnt++;
  }
  if (fcnt > 0) {
    fcx /= fcnt;
    fcy -= 18;
  }

  ctx.save();
  for (const e of evacs) {
    if (e.t == null || e.x == null || e.y == null) continue;
    const age = S.t - e.t;
    if (age < 0) continue;
    const s = toScreen(e.x, e.y);
    if (s.x < -30 || s.x > S.cw + 30 || s.y < -30 || s.y > S.ch + 30) continue;
    const rode = (e.rode || 0) > 0;
    const col = rode ? '#ffb020' : '#8f98ad';

    if (age <= 45) {
      // Minimalist vector Evac Tower (mast + canopy arc) with dark halo
      const drawGlyph = (lw, strokeCol) => {
        ctx.strokeStyle = strokeCol;
        ctx.lineWidth = lw;
        ctx.lineCap = 'round';
        ctx.beginPath();
        ctx.moveTo(s.x, s.y + 7);
        ctx.lineTo(s.x, s.y - 4);
        ctx.stroke();
        ctx.beginPath();
        ctx.arc(s.x, s.y - 2, 7, Math.PI * 1.08, Math.PI * 1.92);
        ctx.stroke();
      };
      drawGlyph(4.4, 'rgba(9,11,15,0.9)');
      drawGlyph(2.0, col);

      const lbl = rode
        ? tr('rp.evac.pinRide', '起伞·飞', 'Evac')
        : tr('rp.evac.pinNo', '起伞·未坐', 'Evac (no)');
      let px = s.x;
      let py = s.y - 20;
      if (fcnt > 0 && Math.abs(px - fcx) < 76 && Math.abs(py - fcy) < 24) {
        py = Math.min(py, fcy - 24);
        if (py < 18) {
          py = fcy;
          px = fcx + (fcx > S.cw - 110 ? -74 : 74);
        }
      }
      drawPill(ctx, px, py, lbl, col, 'rgba(9,11,15,0.92)');
    } else {
      // Earlier Evac Tower deploy pin (quiet, non-intrusive)
      ctx.globalAlpha = 0.55;
      ctx.beginPath();
      ctx.arc(s.x, s.y, 3.6, 0, Math.PI * 2);
      ctx.fillStyle = 'rgba(9,11,15,0.85)';
      ctx.fill();
      ctx.beginPath();
      ctx.arc(s.x, s.y, 2.5, 0, Math.PI * 2);
      ctx.fillStyle = col;
      ctx.fill();
      ctx.globalAlpha = 1;
    }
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
  const heroes = team.players.map(p => heroName(p.char)).filter(Boolean).join(' / ');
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

/* --------------------------------------------------- share link ---------- */
async function copyShareLink() {
  const btn = $('btnShare');
  const u = new URL(location.href);
  if (window.I18N) u.searchParams.set('lang', I18N.lang);
  if (S.map) u.searchParams.set('map', S.map);
  if (S.matchId) u.searchParams.set('match', S.matchId);
  if (S.focusTeam) u.searchParams.set('team', S.focusTeam);
  u.searchParams.set('t', String(Math.round(S.t)));
  const url = u.toString();
  try {
    await navigator.clipboard.writeText(url);
  } catch (e) {
    const ta = document.createElement('textarea');
    ta.value = url;
    document.body.appendChild(ta);
    ta.select();
    document.execCommand('copy');
    document.body.removeChild(ta);
  }
  if (btn) {
    const orig = tr('rp.share', '复制链接', 'Share');
    btn.textContent = tr('rp.copied', '已复制', 'Copied');
    btn.classList.add('ok');
    setTimeout(() => {
      btn.textContent = orig;
      btn.classList.remove('ok');
    }, 1400);
  }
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
  window.addEventListener('resize', () => {
    resize();
    if (S.autoZone) frameActiveZone(true);
    else fitView();
  });

  // Panel tabs
  const tabs = $('panelTabs');
  if (tabs) {
    for (const b of tabs.querySelectorAll('button[data-ptab]')) {
      b.onclick = () => {
        S.panelTab = b.dataset.ptab;
        syncPanelTabs();
      };
    }
  }

  // Sort toggle
  const sseg = $('sortSeg');
  if (sseg) {
    for (const b of sseg.querySelectorAll('button[data-sort]')) {
      b.onclick = () => {
        S.matchSort = b.dataset.sort;
        syncSortButtons();
        applyFilters();
      };
    }
  }

  // Share link
  const bsh = $('btnShare');
  if (bsh) bsh.onclick = copyShareLink;

  // Clear filter
  const bcf = $('btnClearFilter');
  if (bcf) bcf.onclick = clearFilters;

  // Wolves one-click shortcut
  const wb = $('wolvesBtn');
  if (wb) {
    wb.onclick = async () => {
      S.filterTeam = WOLVES_CANON;
      S.filterPoi = '';
      S.activeSpecKey = '';
      if ($('teamSearch')) $('teamSearch').value = WOLVES_CANON;
      populatePoiSelect();
      updateWolvesBtnState();
      renderSpecialists();
      applyFilters();
      if (S.filteredMatches.length) {
        await openMatch(S.filteredMatches[0], WOLVES_CANON, false);
      }
    };
  }

  const ts = $('teamSearch');
  if (ts) {
    ts.addEventListener('input', () => {
      S.filterTeam = ts.value;
      S.activeSpecKey = '';
      populatePoiSelect();
      updateWolvesBtnState();
      renderSpecialists();
      applyFilters();
    });
  }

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

  const bp = $('btnPlay');
  if (bp) bp.onclick = togglePlay;

  const ss = $('speedSeg');
  if (ss) {
    for (const b of ss.querySelectorAll('button')) {
      b.onclick = () => {
        S.speed = Number(b.dataset.speed) || 20;
        syncSpeedButtons();
      };
    }
  }

  const sb = $('seekBar');
  if (sb) {
    sb.addEventListener('input', () => {
      S.playing = false;
      updatePlayButton();
      S.t = (Number(sb.value) / 1000) * S.dur;
      syncTimelineUI();
      S.standingsTick = -1;
      renderFocusCard();
      renderStandings();
      renderKillFeed();
      S.pauseSig = '';
      renderPauseBanner();
      if (S.autoZone) frameActiveZone(true);
      if (S.layers.ml) refreshMlOverlay();
    });
  }

  // Zone Auto-Frame toggle
  const bzr = $('btnZoomRing');
  if (bzr) {
    bzr.onclick = () => {
      S.autoZone = !S.autoZone;
      syncZoomRingBtn();
      if (S.autoZone) frameActiveZone(true);
      else fitView();
    };
  }

  const bf = $('btnFit');
  if (bf) {
    bf.onclick = () => {
      S.autoZone = false;
      syncZoomRingBtn();
      fitView();
    };
  }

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

  const trSeg = $('trailSeg');
  if (trSeg) {
    for (const b of trSeg.querySelectorAll('button')) {
      b.onclick = () => {
        S.layers.trail = b.dataset.trail || '90';
        syncLayerButtons();
      };
    }
  }

  const cv = $('cv');
  if (cv) {
    cv.addEventListener('wheel', e => {
      e.preventDefault();
      if (S.autoZone) { S.autoZone = false; syncZoomRingBtn(); }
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
        if (Math.hypot(dx, dy) > 4) {
          S.drag.moved = true;
          if (S.autoZone) { S.autoZone = false; syncZoomRingBtn(); }
        }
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
    cv.addEventListener('dblclick', () => {
      S.autoZone = false;
      syncZoomRingBtn();
      fitView();
    });
  }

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
      S.autoZone = false;
      syncZoomRingBtn();
      fitView();
    } else if (e.key === 'z' || e.key === 'Z') {
      S.autoZone = !S.autoZone;
      syncZoomRingBtn();
      if (S.autoZone) frameActiveZone(true);
      else fitView();
    } else if (e.key >= '1' && e.key <= '6' && S.replay) {
      const r = S.replay.rings.find(x => x.l === Number(e.key));
      if (r) {
        S.t = clamp((r.ts || 0) - 10, 0, S.dur);
        syncTimelineUI();
        S.standingsTick = -1;
        renderFocusCard();
        renderStandings();
        if (S.autoZone) frameActiveZone(true);
        if (S.layers.ml) refreshMlOverlay();
      }
    }
  });
}

function togglePlay() {
  if (!S.replay) return;
  if (S.t >= S.dur - 0.5) S.t = 35;
  S.playing = !S.playing;
  S.lastTs = performance.now();
  updatePlayButton();
}

function stepTime(deltaSec) {
  if (!S.replay) return;
  S.t = clamp(S.t + deltaSec, 0, S.dur);
  syncTimelineUI();
  S.standingsTick = -1;
  renderFocusCard();
  renderStandings();
  if (S.autoZone) frameActiveZone(true);
  if (S.layers.ml) refreshMlOverlay();
}

boot();
