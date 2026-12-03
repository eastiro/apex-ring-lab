'use strict';
/* =========================================================================
   ALGS · ML probability layer for the Zone Scouting page
   -------------------------------------------------------------------------
   Talks to the local predictor (server.py -> scripts/ml/engine.py) and draws
   the four visualisations the IGL actually reads:

     sector9  靶盘 9 区   core disc + 8 x 45° annulus sectors
     quad4    4 象限      十字切, four big numbers
     cloud    概率云       continuous density + 50 % / 80 % contours + peaks
     poi      POI 积分      per-polygon integral, same numbers as the panel

   If the local service is not running the module falls back to an in-page
   KDE model (similarity-weighted historical finals, physics-clipped), so a
   double-clicked HTML file still shows a coherent, normalised probability
   field instead of a blank map.
   ========================================================================= */
(function (global) {
  const W = 16384;
  const SECT = ['core', 'N', 'NE', 'E', 'SE', 'S', 'SW', 'W', 'NW'];
  const SECT_ZH = { core: '核心', N: '北', NE: '东北', E: '东', SE: '东南', S: '南', SW: '西南', W: '西', NW: '西北' };
  const QUAD = ['NE', 'SE', 'SW', 'NW'];
  const QUAD_ZH = { NE: '东北', SE: '东南', SW: '西南', NW: '西北' };
  const API = (function resolveApi() {
    try {
      const q = new URLSearchParams(location.search).get('api');
      if (q) return q.replace(/\/+$/, '');
    } catch (e) { /* ignore */ }
    const cfg = typeof global.RING_API_BASE === 'string' ? global.RING_API_BASE.trim() : '';
    if (cfg) return cfg.replace(/\/+$/, '');
    const host = location.hostname || '';
    const isLocal = location.protocol === 'file:' || host === '127.0.0.1' || host === 'localhost';
    if (location.protocol === 'http:' && location.port === '8899') return '';
    if (host.endsWith('.hf.space') || host.endsWith('.onrender.com')) return '';
    if (isLocal) return 'http://' + (host || '127.0.0.1') + ':8899';
    return null;
  })();

  const st = {
    online: null,          // null = unknown, true/false = probed
    engine: null,          // 'server' | 'browser' | 'kde' | null
    health: null,
    pred: null,
    mode: 'sector9',
    seq: 0,
    busy: false,
    err: null,
    img: null, imgKey: '',
    poiIdx: null, poiKey: '',
    lastMs: null,
    lastS: null,
  };

  const t = (k, v) => (global.I18N ? I18N.t(k, v) : k);
  const zh = () => !global.I18N || I18N.isZh;

  /* ------------------------------------------------------------- helpers */
  function rgba(r, g, b, a) { return `rgba(${r|0},${g|0},${b|0},${a})`; }

  function heatColor(p, mx, floor) {
    const t = Math.max(0, Math.min(1, Math.pow(p / Math.max(mx, 1e-9), 0.72)));
    // blue -> cyan -> amber -> red, tuned for the dark Apex minimaps
    const stops = [[38, 92, 210], [40, 190, 200], [255, 186, 60], [255, 74, 54]];
    const x = t * (stops.length - 1);
    const i = Math.min(stops.length - 2, Math.floor(x));
    const f = x - i;
    const c = [0, 1, 2].map(j => stops[i][j] + (stops[i + 1][j] - stops[i][j]) * f);
    const a = (floor == null ? 0.05 : floor) + 0.55 * Math.pow(t, 1.15);
    return rgba(c[0], c[1], c[2], a);
  }

  function pill(ctx, x, y, txt, font, fg, bg) {
    ctx.font = font;
    const w = ctx.measureText(txt).width;
    // font strings start with the weight ("700 20px…"), so parseInt() grabbed
    // 700 and every label became a 700 px tall dark slab — extract "…px"
    const mm = /(\d+(?:\.\d+)?)px/.exec(font);
    const h = (mm ? parseFloat(mm[1]) : 12) + 8;
    ctx.fillStyle = bg || 'rgba(6,8,12,.78)';
    roundRect(ctx, x - w / 2 - 6, y - h / 2, w + 12, h, 5);
    ctx.fill();
    ctx.fillStyle = fg || '#fff';
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.fillText(txt, x, y + 0.5);
    ctx.textAlign = 'start';
    ctx.textBaseline = 'alphabetic';
  }

  function overlap(a, b) {
    return a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h;
  }

  function roundRect(ctx, x, y, w, h, r) {
    ctx.beginPath();
    ctx.moveTo(x + r, y);
    ctx.arcTo(x + w, y, x + w, y + h, r);
    ctx.arcTo(x + w, y + h, x, y + h, r);
    ctx.arcTo(x, y + h, x, y, r);
    ctx.arcTo(x, y, x + w, y, r);
    ctx.closePath();
  }

  const sectorLabel = id => (zh() ? SECT_ZH[id] : id);
  const quadLabel = id => (zh() ? QUAD_ZH[id] : id);

  /* ------------------------------------------------------------- network */
  async function probe() {
    if (API !== null) {
      try {
        const r = await fetch(API + '/api/health', { cache: 'no-store' });
        if (!r.ok) throw new Error('HTTP ' + r.status);
        const j = await r.json();
        if (j && j.ok) {
          st.health = j;
          st.online = true;
          st.engine = 'server';
          st.err = null;
          paintStatus();
          return true;
        }
      } catch (e) { /* fall through to browser ML engine */ }
    }
    if (global.MLBrowser && location.protocol !== 'file:') {
      const ok = await global.MLBrowser.warmup(st.lastS ? st.lastS.map : null);
      if (ok) {
        st.online = true;
        st.engine = 'browser';
        st.health = { ok: true, engine: 'ml-browser' };
        st.err = null;
        paintStatus();
        return true;
      }
    }
    st.online = false;
    st.engine = 'kde';
    st.health = null;
    paintStatus();
    return false;
  }

  async function request(S) {
    st.lastS = S;
    st.pending = true;
    if (st.busy) return;
    while (st.pending) { st.pending = false; await run(S); }
  }

  function lockedR5(S) {
    const cur = S.placed[S.placed.length - 1];
    const ps = (S.data && S.data.maps && S.data.maps[S.map]) ? S.data.maps[S.map].pois : [];
    const d = ps.find(p => p.polygon && pointInPoly(cur.x, cur.y, p.polygon)) || null;
    const pois = d ? [{ id: d.id, name: d.name, name_zh: d.name_zh, x: d.x, y: d.y, p: 100 }] : [];
    return {
      ok: true, engine: 'physics', locked: true, latency_ms: 0,
      map: S.map, target: S.predTarget, level: S.placed.length,
      ring: { x: cur.x, y: cur.y, r: cur.r },
      sectors: SECT.map((sid, i) => ({ id: sid, p: i === 0 ? 100 : 0 })),
      quadrants: QUAD.map(qid => ({ id: qid, p: 25 })),
      pois, unassigned: d ? 0 : 100,
      peaks: [{ x: cur.x, y: cur.y, p: 100, local: 100, localR: cur.r,
                inPoi: !!d, poi: d ? d.name : null, poi_zh: d ? d.name_zh : null }],
      contours: { p50: [], p80: [] },
      physics: { sum: 1, legalCells: 1 },
    };
  }

  async function run(S) {
    if (!S.placed.length) { st.pred = null; S.pred = null; renderPanel(S); paintStatus(); return; }
    if (S.placed.length >= 5) {
      st.pred = lockedR5(S);
      st.pred.seq = ++st.seq;
      st.lastMs = 0;
      S.pred = st.pred;
      paintStatus();
      renderPanel(S);
      return;
    }
    if (st.online === false && st.engine === 'kde') {
      st.pred = S.placed.length ? fallback(S) : null;
      if (st.pred) st.pred.seq = ++st.seq;
      st.lastMs = st.pred ? st.pred.latency_ms : null;
      S.pred = st.pred;
      paintStatus();
      renderPanel(S);
      return;
    }
    const seq = ++st.seq;
    st.busy = true;
    try {
      let j = null;
      if (st.engine === 'browser' || (API === null && global.MLBrowser && location.protocol !== 'file:')) {
        j = await global.MLBrowser.predict(S);
        if (seq !== st.seq) return;
        if (!j || j.ok === false) throw new Error('browser ml failed');
        st.engine = 'browser';
      } else {
        const body = {
          map: S.map,
          rings: S.placed.map(p => ({ level: p.level, x: p.x, y: p.y, r: p.r })),
          target: S.predTarget,
        };
        try {
          const r = await fetch(API + '/api/predict', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(body),
          });
          j = await r.json();
          if (seq !== st.seq) return;
          if (!j || j.ok === false) throw new Error(j && j.error || 'bad response');
          st.engine = 'server';
        } catch (netErr) {
          if (global.MLBrowser && location.protocol !== 'file:') {
            j = await global.MLBrowser.predict(S);
            if (seq !== st.seq) return;
            st.engine = 'browser';
          } else {
            throw netErr;
          }
        }
      }
      j.seq = seq;
      st.online = true;
      st.pred = j;
      st.lastMs = j.latency_ms;
      st.err = null;
    } catch (e) {
      if (seq !== st.seq) return;
      st.online = false;
      st.engine = 'kde';
      st.err = String(e.message || e);
      st.pred = fallback(S);
      if (st.pred) st.pred.seq = seq;
      st.lastMs = st.pred ? st.pred.latency_ms : null;
    } finally {
      if (seq === st.seq) { st.busy = false; }
      S.pred = st.pred;
      paintStatus();
      renderPanel(S);
    }
  }

  /* ------------------------------------------------------------ fallback */
  const F_N = 160;

  function fallback(S) {
    const t0 = performance.now();
    const k = S.placed.length;
    if (!k) return null;
    const cur = S.placed[k - 1];
    const nextR = S.predTarget === 'next' ? radiusOf(S, k + 1) : 0;
    const lim = Math.max(cur.r - nextR, 20);
    const cell = W / F_N;
    const i0 = Math.max(0, Math.floor((cur.x - lim) / cell));
    const i1 = Math.min(F_N - 1, Math.ceil((cur.x + lim) / cell));
    const j0 = Math.max(0, Math.floor((cur.y - lim) / cell));
    const j1 = Math.min(F_N - 1, Math.ceil((cur.y + lim) / cell));
    const ms = S.matches.length ? S.matches : [];
    const sig = Math.max(0.12 * cur.r, 160);
    const prior = 0.15;                      // flat floor so empty history stays sane
    const grid = new Float64Array(F_N * F_N);
    let mx = 0, sum = 0;
    for (let j = j0; j <= j1; j++) {
      for (let i = i0; i <= i1; i++) {
        const x = (i + 0.5) * cell, y = (j + 0.5) * cell;
        const d = Math.hypot(x - cur.x, y - cur.y);
        if (d > lim) continue;
        let p = prior;
        for (const { m, sim } of ms) {
          const f = m.rings[m.rings.length - 1];
          if (!f) continue;
          const d2 = (x - f.x) ** 2 + (y - f.y) ** 2;
          p += sim * Math.exp(-d2 / (2 * sig * sig));
        }
        grid[j * F_N + i] = p;
        if (p > mx) mx = p;
        sum += p;
      }
    }
    if (sum <= 0) return null;
    const g8 = new Uint8Array(F_N * F_N);
    for (let i = 0; i < g8.length; i++) {
      g8[i] = mx > 0 ? Math.round(Math.pow(grid[i] / mx, 0.55) * 255) : 0;
    }
    // sector / quadrant integrals + poi
    const sec = new Array(9).fill(0);
    const quad = new Array(4).fill(0);
    const poi = new Map();
    const peaks = [];
    for (let j = j0; j <= j1; j++) {
      for (let i = i0; i <= i1; i++) {
        const p = grid[j * F_N + i];
        if (p <= 0) continue;
        const x = (i + 0.5) * cell, y = (j + 0.5) * cell;
        const dx = x - cur.x, dy = y - cur.y;
        const s = geomSector(dx, dy, cur.r);
        if (s >= 0) sec[s] += p;
        quad[geomQuad(dx, dy)] += p;
        const pi = poiAt(S, x, y);
        if (pi >= 0) poi.set(pi, (poi.get(pi) || 0) + p);
        peaks.push({ p, x, y });
      }
    }
    const tot = sec.reduce((a, b) => a + b, 0) || 1;
    peaks.sort((a, b) => b.p - a.p);
    const top = [];
    for (const c of peaks) {
      if (top.length >= 3) break;
      if (top.some(u => Math.hypot(u.x - c.x, u.y - c.y) < 0.18 * cur.r)) continue;
      top.push(c);
    }
    const pois = [...poi.entries()].sort((a, b) => b[1] - a[1]).slice(0, 8).map(([id, p]) => {
      const d = poiById(S, id);
      return { id, name: d ? d.name : '—', name_zh: d ? d.name_zh : '—',
               x: d ? d.x : 0, y: d ? d.y : 0, p: p / tot * 100 };
    });

    return {
      ok: true, engine: 'kde', latency_ms: +(performance.now() - t0).toFixed(1),
      map: S.map, target: S.predTarget, level: k,
      ring: { x: cur.x, y: cur.y, r: cur.r },
      grid: { n: F_N, cell, pmax: mx, b64: null, g8 },
      sectors: SECT.map((id, i) => ({ id, p: sec[i] / tot * 100 })),
      quadrants: QUAD.map((id, i) => {
        const s = quad.reduce((a, b) => a + b, 0) || 1;
        return { id, p: quad[i] / s * 100 };
      }),
      pois, unassigned: 0,
      peaks: top.map(c => {
        const id = poiAt(S, c.x, c.y);
        const d = poiById(S, id);
        const r5 = (S.radii && S.radii[5]) || 350;
        let loc = 0;
        for (let j = j0; j <= j1; j++) {
          for (let i = i0; i <= i1; i++) {
            const px = (i + 0.5) * cell, py = (j + 0.5) * cell;
            if ((px - c.x) ** 2 + (py - c.y) ** 2 <= r5 * r5) loc += grid[j * F_N + i];
          }
        }
        return { x: c.x, y: c.y, p: c.p / tot * 100, local: loc / tot * 100,
                 localR: r5, inPoi: !!d,
                 poi: d ? d.name : null, poi_zh: d ? d.name_zh : null };
      }),
      contours: { p50: contour(grid, F_N, mx * 0.30), p80: contour(grid, F_N, mx * 0.08) },
      physics: { sum: 1, legalCells: peaks.length },
    };
  }

  function radiusOf(S, lvl) {
    return S.radii && S.radii[lvl] ? S.radii[lvl] : 500;
  }

  function poiById(S, id) {
    const ps = S.data.maps[S.map].pois;
    return ps.find(p => p.id === id) || null;
  }

  function pointInPoly(px, py, poly) {
    let inside = false;
    for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) {
      const xi = poly[i][0], yi = poly[i][1], xj = poly[j][0], yj = poly[j][1];
      if (((yi > py) !== (yj > py)) && (px < (xj - xi) * (py - yi) / (yj - yi + 1e-12) + xi)) inside = !inside;
    }
    return inside;
  }

  function poiAt(S, x, y) {
    if (st.poiKey !== S.map || !st.poiIdx) return -1;
    const ps = S.data.maps[S.map].pois;
    // coarse index for the fallback path: nearest-centroid polygon test
    for (const p of ps) {
      if (Math.abs(x - p.x) > 2600 || Math.abs(y - p.y) > 2600) continue;
      if (pointInPoly(x, y, p.polygon)) return p.id;
    }
    return -1;
  }

  function geomSector(dx, dy, r) {
    const d = Math.hypot(dx, dy);
    if (d > r) return -1;
    if (d <= 0.42 * r) return 0;
    let az = Math.atan2(-dy, dx) * 180 / Math.PI;
    let cw = (90 - az + 360) % 360;
    return 1 + Math.floor((cw + 22.5) / 45) % 8;
  }

  function geomQuad(dx, dy) {
    const e = dx >= 0, n = dy < 0;
    return e && n ? 0 : e ? 1 : n ? 3 : 2;
  }

  /* tiny marching squares for the offline contours (cell space -> world) */
  function contour(grid, N, level) {
    const segs = [];
    const px = (i, j, a, b) => (b !== a ? (level - a) / (b - a) : 0.5);
    for (let j = 0; j < N - 1; j++) {
      for (let i = 0; i < N - 1; i++) {
        const a = grid[j * N + i], b = grid[j * N + i + 1];
        const c = grid[(j + 1) * N + i + 1], d = grid[(j + 1) * N + i];
        const idx = (a > level ? 1 : 0) | (b > level ? 2 : 0) | (c > level ? 4 : 0) | (d > level ? 8 : 0);
        if (idx === 0 || idx === 15) continue;
        const p0 = [i + px(i, j, a, b), j];
        const p1 = [i + 1, j + px(i, j, b, c)];
        const p2 = [i + px(i, j, d, c), j + 1];
        const p3 = [i, j + px(i, j, a, d)];
        const one = { 1: [p3, p0], 2: [p0, p1], 3: [p3, p1], 4: [p1, p2],
                      6: [p0, p2], 7: [p3, p2], 8: [p2, p3], 9: [p2, p0],
                      11: [p2, p1], 12: [p1, p3], 13: [p1, p0], 14: [p0, p3] };
        if (idx === 5) { segs.push([p3, p0], [p1, p2]); }
        else if (idx === 10) { segs.push([p0, p1], [p2, p3]); }
        else segs.push(one[idx]);
      }
    }
    // chain into polylines (approximate: just emit open segments chained greedily)
    const cell = W / F_N;
    const used = new Array(segs.length).fill(false);
    const key = p => p[0].toFixed(3) + ',' + p[1].toFixed(3);
    const ends = new Map();
    segs.forEach((s, i) => {
      for (const e of s) {
        const kk = key(e);
        if (!ends.has(kk)) ends.set(kk, []);
        ends.get(kk).push(i);
      }
    });
    const out = [];
    for (let i = 0; i < segs.length; i++) {
      if (used[i]) continue;
      used[i] = true;
      const line = [segs[i][0], segs[i][1]];
      for (let guard = 0; guard < 4000; guard++) {
        const tail = key(line[line.length - 1]);
        const nx = (ends.get(tail) || []).find(j => !used[j] && j !== i);
        if (nx == null) break;
        used[nx] = true;
        const s = segs[nx];
        line.push(key(s[0]) === tail ? s[1] : s[0]);
      }
      if (line.length > 8) {
        out.push(line.map(p => [Math.round((p[0] + 0.5) * cell), Math.round((p[1] + 0.5) * cell)]));
      }
      if (out.length >= 4) break;
    }
    return out;
  }

  /* --------------------------------------------------------------- draw */
  function predGridCanvas(pred) {
    const n = pred.grid.n;
    const key = (pred.seq || 0) + '|' + n;
    if (st.img && st.imgKey === key) return st.img;
    let data;
    if (pred.grid.g8) {
      data = pred.grid.g8;
    } else {
      const raw = atob(pred.grid.b64 || '');
      data = new Uint8Array(raw.length);
      for (let i = 0; i < raw.length; i++) data[i] = raw.charCodeAt(i);
    }
    const cv = document.createElement('canvas');
    cv.width = n; cv.height = n;
    const c = cv.getContext('2d');
    const img = c.createImageData(n, n);
    const d = img.data;
    const hot = [255, 120, 54], warm = [255, 196, 80], cool = [48, 150, 232];
    for (let i = 0; i < n * n; i++) {
      const v = data[i];
      if (!v) continue;
      const t = v / 255;
      const r = t < 0.5 ? cool[0] + (warm[0] - cool[0]) * t * 2 : warm[0] + (hot[0] - warm[0]) * (t - 0.5) * 2;
      const g = t < 0.5 ? cool[1] + (warm[1] - cool[1]) * t * 2 : warm[1] + (hot[1] - warm[1]) * (t - 0.5) * 2;
      const b = t < 0.5 ? cool[2] + (warm[2] - cool[2]) * t * 2 : warm[2] + (hot[2] - warm[2]) * (t - 0.5) * 2;
      d[i * 4] = r; d[i * 4 + 1] = g; d[i * 4 + 2] = b;
      // gentle log-ish ramp: the shoulder of the peak carries the gradient,
      // a hard threshold turns R3/R5 into a single dot
      const a = v < 4 ? 0 : (0.07 + 0.62 * Math.pow(t, 1.15)) * 236;
      d[i * 4 + 3] = a;
    }
    c.putImageData(img, 0, 0);
    st.img = cv; st.imgKey = key;
    return cv;
  }

  function draw(ctx, S, avoid) {
    st.avoid = avoid || [];
    const pred = st.pred;
    if (!pred || !S.placed.length || !S.layers.heat) return;
    if (pred.level !== S.placed.length) return;   // stale response for an older ring set
    const cur = S.placed[S.placed.length - 1];
    const c = toScreen(cur.x, cur.y);
    const R = cur.r * S.view.scale;
    if (R < 4) return;

    if (pred.locked) {
      ctx.save();
      ctx.beginPath(); ctx.arc(c.x, c.y, R, 0, 7);
      ctx.fillStyle = 'rgba(255,107,53,.14)';
      ctx.fill();
      Stroke.circle(ctx, c.x, c.y, R, { color: 'rgba(255,255,255,.92)', width: 2.6, halo: true });
      const s = 9;
      ctx.strokeStyle = 'rgba(0,0,0,.78)'; ctx.lineWidth = 3.4;
      ctx.beginPath();
      ctx.moveTo(c.x - s, c.y); ctx.lineTo(c.x + s, c.y);
      ctx.moveTo(c.x, c.y - s); ctx.lineTo(c.x, c.y + s);
      ctx.stroke();
      ctx.strokeStyle = '#ff6b35'; ctx.lineWidth = 1.8;
      ctx.beginPath();
      ctx.moveTo(c.x - s, c.y); ctx.lineTo(c.x + s, c.y);
      ctx.moveTo(c.x, c.y - s); ctx.lineTo(c.x, c.y + s);
      ctx.stroke();
      Stroke.dot(ctx, c.x, c.y, 3.6, '#ff6b35', 1.8);
      pill(ctx, c.x, c.y + R + 16, t('ml.r5.pill'),
        '600 12px Inter,system-ui,sans-serif', '#ffd9c7', 'rgba(8,10,14,.92)');
      ctx.restore();
      return;
    }

    const mode = st.mode;

    ctx.save();
    ctx.beginPath(); ctx.arc(c.x, c.y, R, 0, 7); ctx.clip();

    if (mode === 'cloud') drawCloud(ctx, S, pred, c, R, cur);
    else if (mode === 'poi') drawPOIMode(ctx, S, pred, c, R, cur);
    else if (mode === 'quad4') drawQuad(ctx, S, pred, c, R, cur);
    else drawSectors(ctx, S, pred, c, R, cur);

    ctx.restore();
    if (mode === 'poi') drawPOILabels(ctx, S, pred, c, R);
    if (pred.target === 'next') drawNextOutline(ctx, S, pred, avoid);

    // ring outline on top of the fill
    Stroke.circle(ctx, c.x, c.y, R, {
      color: 'rgba(255,255,255,.92)', width: 2.6, halo: true,
    });
  }

  /* A faint wash so the "inside" reads as a region, not just a line.
     Drawn OUTSIDE the current-ring clip on purpose: at R5 the next ring is a
     small disc inside the current one and clipping would be harmless, but at
     R1->R2 the outline can poke past a partially-placed ring and a
     half-drawn circle would be a lie about the predicted safe zone. */
  /* The sector pills are painted by drawSectors() but are NOT in the caller's
     avoid list, so the next-ring caption has to dodge them explicitly —
     otherwise it lands squarely on the "37%" it is meant to explain. */
  function sectorPillBoxes(ctx, pred, c, R) {
    const out = [];
    if (st.mode !== 'sector9' || R < 70) return out;
    const sec = {};
    pred.sectors.forEach(s => { sec[s.id] = s.p; });
    const fs = Math.max(11, Math.min(30, R * 0.13));
    const inner = 0.42 * R;
    const hw = fs * 2.4, hh = fs + 10;
    for (let i = 1; i < 9; i++) {
      if ((sec[SECT[i]] || 0) < 0.6) continue;
      const az = 90 - (i - 1) * 45;
      const ar = az * Math.PI / 180;
      const rr = (inner + R) / 2;
      out.push({ x: c.x + Math.cos(ar) * rr - hw / 2,
                 y: c.y - Math.sin(ar) * rr - hh / 2, w: hw, h: hh });
    }
    if ((sec.core || 0) >= 0.6) {
      const yy = c.y - Math.max(fs * 1.15, 24);
      out.push({ x: c.x - hw / 2, y: yy - hh / 2, w: hw, h: hh });
    }
    return out;
  }

  function nextOutlineBox(S, pred, ctx, obstacles) {
    const tl = pred.targetLevel;
    if (!tl) return null;
    const centre = topPredictPoint(S, pred);
    if (!centre) return null;
    const r = radiusOf(S, tl);
    const sp = toScreen(centre.x, centre.y);
    const rad = Math.max(r * S.view.scale, 6);
    ctx.font = '700 11px Inter,system-ui,sans-serif';
    const txt = t('ml.next.outline', { r: Math.round(r) });
    const w = ctx.measureText(txt).width + 14;
    const h = 19;
    /* Ordered by preference: just outside 12 o'clock (reads as a title for the
       circle), then further out, then below, then the sides. */
    const cands = [
      [-w / 2, -rad - 9 - h],
      [-w / 2, -rad - 9 - h * 2 - 5],
      [-w / 2, rad + 11],
      [rad + 11, -h / 2],
      [-rad - 11 - w, -h / 2],
      [-w / 2, -rad - 9 - h * 3 - 10],
      [-w / 2, rad + h + 17],
    ];
    const block = obstacles || [];
    for (const [dx, dy] of cands) {
      const b = { x: sp.x + dx, y: sp.y + dy, w, h };
      if (!block.some(o => overlap(o, b))) return b;
    }
    return { x: sp.x + cands[0][0], y: sp.y + cands[0][1], w, h };
  }

  function drawNextOutline(ctx, S, pred, avoid) {
    const tl = pred.targetLevel;
    if (!tl) return;
    const r = radiusOf(S, tl);
    const centre = topPredictPoint(S, pred);
    if (!centre) return;
    const sp = toScreen(centre.x, centre.y);
    const rad = Math.max(r * S.view.scale, 6);
    if (rad > 6000) return;

    const g = ctx.createRadialGradient(sp.x, sp.y, 0, sp.x, sp.y, rad);
    g.addColorStop(0, 'rgba(78,240,200,.10)');
    g.addColorStop(1, 'rgba(78,240,200,.02)');
    ctx.beginPath(); ctx.arc(sp.x, sp.y, rad, 0, 7);
    ctx.fillStyle = g; ctx.fill();

    Stroke.circle(ctx, sp.x, sp.y, rad, {
      color: '#4ef0c8', width: 2.8, dash: Stroke.DASH, halo: true,
    });
    Stroke.dot(ctx, sp.x, sp.y, 4, '#4ef0c8', 2);

    /* The caption position is decided ONCE, in the reserve pass (labelBoxes),
       where the sector pills and the other ML labels are known.  Re-deciding
       it here would let the painted box drift from the reserved one, which is
       exactly how labels end up on top of each other. */
    const box = (st.nextBox && st.nextBoxKey === pred.seq) ? st.nextBox : null;
    if (!box) return;

    const txt = t('ml.next.outline', { r: Math.round(r) });
    ctx.font = '700 11px Inter,system-ui,sans-serif';
    ctx.fillStyle = 'rgba(4,26,22,.92)';
    roundRect(ctx, box.x, box.y, box.w, box.h, 5); ctx.fill();
    ctx.strokeStyle = 'rgba(78,240,200,.65)'; ctx.lineWidth = 1;
    roundRect(ctx, box.x, box.y, box.w, box.h, 5); ctx.stroke();
    ctx.fillStyle = '#8affdf';
    ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
    ctx.fillText(txt, box.x + box.w / 2, box.y + box.h / 2 + .5);
    ctx.textAlign = 'start'; ctx.textBaseline = 'alphabetic';
  }

  /* the single most probable world point, in order of trust:
     ML peak -> highest-integral POI centroid -> densest grid cell */
  function topPredictPoint(S, pred) {
    const pk = pred.peaks && pred.peaks[0];
    if (pk && typeof pk.x === 'number') {
      return { x: pk.x, y: pk.y };
    }
    if (pred.pois && pred.pois.length) {
      const p0 = pred.pois[0];
      const poly = poiById(S, p0.id);
      if (poly) return { x: poly.x, y: poly.y };
    }
    return null;
  }

  function nudge(ctx, x, y, txt, font, avoid, h) {
    /* returns a safe centre for a label, walking outward in a small spiral */
    ctx.font = font;
    const w = ctx.measureText(txt).width + 14;
    const hh = h || (parseInt((/(\d+)px/.exec(font) || [0, 12])[1], 10) + 10);
    const tries = [[0, 0], [0, -hh - 4], [0, hh + 4], [0, -2 * hh - 8],
                   [w * 0.7, 0], [-w * 0.7, 0], [0, 2 * hh + 12]];
    for (const [dx, dy] of tries) {
      const box = { x: x + dx - w / 2, y: y + dy - hh / 2, w, h: hh };
      if (!(avoid || []).some(o => overlap(o, box))) return { x: x + dx, y: y + dy };
    }
    return { x, y };
  }

  function drawSectors(ctx, S, pred, c, R, cur) {
    const sec = pred.sectors;
    const mx = Math.max(...sec.map(s => s.p));
    const inner = 0.42 * R;
    for (let i = 1; i < 9; i++) {
      const az = 90 - (i - 1) * 45;
      const a0 = -(az + 22.5) * Math.PI / 180, a1 = -(az - 22.5) * Math.PI / 180;
      const p = sec[i].p;
      ctx.beginPath();
      ctx.arc(c.x, c.y, R, a0, a1);
      ctx.arc(c.x, c.y, inner, a1, a0, true);
      ctx.closePath();
      ctx.fillStyle = heatColor(p, mx, 0.03);
      ctx.fill();
      ctx.strokeStyle = 'rgba(255,255,255,.10)'; ctx.lineWidth = 1; ctx.stroke();
    }
    // highlight top-1 / top-2 sectors
    const order = sec.slice(1).map((s, i) => ({ i: i + 1, p: s.p })).sort((a, b) => b.p - a.p);
    for (let r = 0; r < Math.min(2, order.length); r++) {
      const i = order[r].i;
      if (order[r].p < 1) break;
      const az = 90 - (i - 1) * 45;
      const a0 = -(az + 22.5) * Math.PI / 180, a1 = -(az - 22.5) * Math.PI / 180;
      const rr = R - 1, inner2 = inner;
      const path = c2 => {
        c2.arc(c.x, c.y, rr, a0, a1);
        c2.arc(c.x, c.y, inner2, a1, a0, true);
        c2.closePath();
      };
      if (r === 0) {
        Stroke.paint(ctx, path, { color: 'rgba(255,206,90,.98)', width: 2.8, halo: true });
      } else {
        Stroke.paint(ctx, path, { color: 'rgba(255,150,86,.80)', width: 2.2, halo: .6 });
      }
    }
    // core
    ctx.beginPath(); ctx.arc(c.x, c.y, inner, 0, 7);
    ctx.fillStyle = heatColor(sec[0].p, mx, 0.03); ctx.fill();
    ctx.strokeStyle = 'rgba(255,255,255,.10)'; ctx.lineWidth = 1; ctx.stroke();

    const fs = Math.max(11, Math.min(30, R * 0.13));
    if (R < 70) return;                       // too small to read: the panel board has the numbers
    const font = `700 ${fs}px Inter,system-ui,sans-serif`;
    for (let i = 1; i < 9; i++) {
      const p = sec[i].p;
      if (p < 0.6) continue;
      const az = 90 - (i - 1) * 45;
      const ar = (az) * Math.PI / 180;
      const rr = (inner + R) / 2;
      const x = c.x + Math.cos(ar) * rr;
      const y = c.y - Math.sin(ar) * rr;
      pill(ctx, x, y, Math.round(p) + '%', font,
        p >= 15 ? '#fff' : '#cfe0ff', 'rgba(6,8,12,.68)');
    }
    if (sec[0].p >= 0.6) {
      /* the core percentage owns the centre of the circle: it is drawn first
         and stays put, the ring/arrow labels are the ones that move away */
      pill(ctx, c.x, c.y - Math.max(fs * 1.15, 24), Math.round(sec[0].p) + '%',
        font, '#fff', 'rgba(6,8,12,.7)');
    }
  }

  function drawQuad(ctx, S, pred, c, R, cur) {
    const q = pred.quadrants;
    const mx = Math.max(...q.map(x => x.p));
    const ang = { NE: -45, SE: 45, SW: 135, NW: -135 };
    const a0s = { NE: -90, SE: 0, SW: 90, NW: 180 };
    q.forEach((s, i) => {
      const a0 = a0s[s.id] * Math.PI / 180, a1 = a0 + Math.PI / 2;
      ctx.beginPath(); ctx.moveTo(c.x, c.y);
      ctx.arc(c.x, c.y, R, a0, a1); ctx.closePath();
      ctx.fillStyle = heatColor(s.p, mx, 0.05); ctx.fill();
      ctx.strokeStyle = 'rgba(255,255,255,.16)'; ctx.lineWidth = 1; ctx.stroke();
    });
    const fs = Math.max(14, Math.min(40, R * 0.2));
    const qf = `700 ${fs}px Inter,system-ui,sans-serif`;
    q.forEach(s => {
      const ar = ang[s.id] * Math.PI / 180;
      const rr = R * 0.62;
      pill(ctx, c.x + Math.cos(ar) * rr, c.y - Math.sin(ar) * rr, Math.round(s.p) + '%',
        qf, '#fff', 'rgba(6,8,12,.72)');
    });
  }

  function drawCloud(ctx, S, pred, c, R, cur) {
    const img = predGridCanvas(pred);
    const n = pred.grid.n;
    const side = W * S.view.scale;
    ctx.imageSmoothingEnabled = true;
    ctx.globalAlpha = 0.92;
    ctx.drawImage(img, S.view.ox, S.view.oy, side, side);
    ctx.globalAlpha = 1;

    const cs = pred.contours || {};
    /* Both envelopes on one casing pass each: contours arrive as many separate
       rings, and casing them individually would stack hundreds of dark
       sub-paths. Stroke.polylines() traces them all as one path. */
    for (const key of ['p80', 'p50']) {
      const rings = cs[key] || [];
      if (!rings.length) continue;
      const scr = rings.map(ring => ring.map(pt => {
        const s = toScreen(pt[0], pt[1]);
        return [s.x, s.y];
      }));
      if (key === 'p50') {
        Stroke.polylines(ctx, scr, {
          color: 'rgba(255,246,214,.98)', width: 2.4, halo: true,
        });
      } else {
        Stroke.polylines(ctx, scr, {
          color: 'rgba(226,238,255,.90)', width: 2.2,
          dash: Stroke.DASH, halo: .72,
        });
      }
    }

    /* Peak labels: localised POI name + the R5-scale local mass (see
       engine.py — the per-cell density is deliberately not shown). */
    for (const L of peakLayout(ctx, S, pred)) {
      const { p, i, sp, rr, txt, box } = L;
      // the R5 disc the percentage refers to, drawn only for the leader so the
      // cloud does not turn into three overlapping circles
      if (i === 0 && p.localR) {
        ctx.beginPath();
        ctx.arc(sp.x, sp.y, Math.max(p.localR * S.view.scale, 8), 0, 7);
        ctx.strokeStyle = 'rgba(255,226,90,.55)';
        ctx.setLineDash([4, 4]); ctx.lineWidth = 1.2; ctx.stroke();
        ctx.setLineDash([]);
      }
      ctx.beginPath(); ctx.arc(sp.x, sp.y, rr + 2, 0, 7);
      ctx.fillStyle = 'rgba(0,0,0,.65)'; ctx.fill();
      ctx.beginPath(); ctx.arc(sp.x, sp.y, rr, 0, 7);
      ctx.fillStyle = i === 0 ? '#fff' : 'rgba(255,255,255,.75)'; ctx.fill();
      pill(ctx, box.x + box.w / 2, box.y + 11, txt, '700 11px Inter,system-ui,sans-serif',
        '#eaf2ff', 'rgba(6,8,12,.86)');
    }
  }

  function drawPOIMode(ctx, S, pred, c, R, cur) {
    if (!pred.pois.length) {
      pill(ctx, c.x, c.y, t('ml.poi.none'), '600 11px Inter,system-ui,sans-serif',
        '#ffd9c7', 'rgba(6,8,12,.82)');
      return;
    }
    const ps = S.data.maps[S.map].pois;
    const byId = new Map(ps.map(p => [p.id, p]));
    const mx = Math.max(1, ...pred.pois.map(p => p.p));
    for (const p of pred.pois) {
      const poly = byId.get(p.id);
      if (!poly) continue;
      ctx.beginPath();
      poly.polygon.forEach((pt, i) => {
        const sp = toScreen(pt[0], pt[1]);
        i ? ctx.lineTo(sp.x, sp.y) : ctx.moveTo(sp.x, sp.y);
      });
      ctx.closePath();
      ctx.fillStyle = heatColor(p.p, mx, 0.05);
      ctx.fill();
    }
  }

  /* the fill is clipped to the legal circle, the outline + number are not:
     otherwise at R5 the polygon is a sliver and the label disappears */
  function drawPOILabels(ctx, S, pred, c, R) {
    const byId = new Map(S.data.maps[S.map].pois.map(p => [p.id, p]));
    const mx = Math.max(1, ...pred.pois.map(p => p.p));
    for (const p of pred.pois) {
      const poly = byId.get(p.id);
      if (!poly) continue;
      ctx.beginPath();
      poly.polygon.forEach((pt, i) => {
        const sp = toScreen(pt[0], pt[1]);
        i ? ctx.lineTo(sp.x, sp.y) : ctx.moveTo(sp.x, sp.y);
      });
      ctx.closePath();
      ctx.strokeStyle = 'rgba(255,255,255,.30)'; ctx.lineWidth = 1.2; ctx.stroke();
      const sp = toScreen(poly.x, poly.y);
      const nm = zh() ? (p.name_zh || p.name) : p.name;
      pill(ctx, sp.x, sp.y - 9, `${Math.round(p.p)}% ${nm}`,
        '700 11px Inter,system-ui,sans-serif', '#fff', 'rgba(6,8,12,.82)');
    }
  }

  /* -------------------------------------------------------------- panel */
  function renderPanel(S) {
    const el = document.getElementById('sectorBoard');
    if (!el) return;
    const pred = st.pred;
    if (!pred || !S.placed.length || pred.level !== S.placed.length) {
      el.innerHTML = `<div class="empty">${t('ml.empty')}</div>`;
      const note = document.getElementById('probNote');
      if (note) note.textContent = '—';
      return;
    }
    if (pred.locked) {
      el.innerHTML = `<div class="empty" style="text-align:left;padding:10px 12px;background:var(--panel2);border:1px solid var(--line);border-radius:8px;color:var(--txt)">
        <div style="font-weight:650;color:var(--accent);margin-bottom:4px">${esc(t('ml.r5.pill'))}</div>
        <div style="color:var(--dim);font-size:12px;line-height:1.55">${esc(t('ml.r5.note'))}</div>
      </div>`;
      const note = document.getElementById('probNote');
      if (note) note.textContent = t('ml.r5.locked');
      return;
    }
    const sec = {};
    pred.sectors.forEach(s => { sec[s.id] = s.p; });
    const mx = Math.max(...Object.values(sec));
    const cellHtml = id => {
      const p = sec[id] || 0;
      const a = 0.06 + 0.6 * Math.pow(p / Math.max(mx, 1e-6), 0.8);
      return `<div class="sb-cell" style="background:rgba(255,120,60,${a.toFixed(3)})">
        <span class="sb-p">${p.toFixed(0)}<i>%</i></span>
        <span class="sb-n">${sectorLabel(id)}</span></div>`;
    };
    el.innerHTML = `<div class="sb-grid">
      ${cellHtml('NW')}${cellHtml('N')}${cellHtml('NE')}
      ${cellHtml('W')}${cellHtml('core')}${cellHtml('E')}
      ${cellHtml('SW')}${cellHtml('S')}${cellHtml('SE')}
    </div>`;
    const note = document.getElementById('probNote');
    if (note) {
      const top = pred.sectors.slice().sort((a, b) => b.p - a.p)[0];
      note.textContent = t('ml.panelNote', {
        top: sectorLabel(top.id), p: top.p.toFixed(1),
        cells: pred.physics ? pred.physics.legalCells : 0,
      });
    }
    const mn = document.getElementById('modeNote');
    if (mn) {
      const txt = t('ml.modeNote.' + st.mode);
      mn.textContent = txt;
      mn.hidden = !txt;
    }
  }

  /* --------------------------------------------------------- decision card
     Everything here is arithmetic on the field that is already on screen:
     no thresholds beyond the two the IGL asked for, no invented flavour.
     ------------------------------------------------------------------ */
  function renderDecision(S) {
    const el = document.getElementById('decCard');
    if (!el) return;
    const note = document.getElementById('decNote');
    const pred = st.pred;
    if (!pred || !S.placed.length || pred.level !== S.placed.length) {
      el.innerHTML = `<div class="empty">${t('ml.dec.empty')}</div>`;
      if (note) note.textContent = '—';
      return;
    }

    /* direction board only: `core` is "the zone does not move", not a compass
       bearing, so folding it into a "main attack direction" would be wrong.
       It is reported separately as the base rate. */
    const dir = pred.sectors.filter(s => s.id !== 'core')
                            .slice().sort((a, b) => b.p - a.p);
    const core = (pred.sectors.find(s => s.id === 'core') || { p: 0 }).p;
    const tot = dir.reduce((a, s) => a + s.p, 0) || 1;
    const top2 = dir.slice(0, 2).reduce((a, s) => a + s.p, 0);
    /* ----------------------------------------------------------------
       "The zone stays where it is" is a different kind of certainty, not a
       dispersed field.  At R5 -> final the R6 target is a collapse point, so
       ~all the mass lands in `core`; grading that on the directional top-2
       would print 「高度发散」 for the single most certain call there is.
       So core dominance gets its own state, and the three directional grades
       only apply to the mass that actually has a bearing.
       ---------------------------------------------------------------- */
    const hold = core >= 60;

    /* Entropy is only meaningful over the mass that HAS a bearing.  When the
       field has collapsed into the core there is ~0 directional mass, so the
       normalised value would be a ratio of two near-zero numbers and print a
       meaningless "0.62".  In that state we report the full 9-cell entropy
       instead, where 0 = one cell owns everything. */
    let ent;
    if (hold) {
      let H9 = 0;
      const all = pred.sectors;
      for (const s of all) {
        const p = s.p / 100;
        if (p > 0) H9 -= p * Math.log(p);
      }
      ent = H9 / Math.log(all.length || 9);
    } else {
      let H = 0;
      for (const s of dir) {
        const p = s.p / tot;
        if (p > 0) H -= p * Math.log(p);
      }
      ent = H / Math.log(dir.length || 8);
    }

    const pct = v => v.toFixed(0) + '%';
    const dirs = dir.map(s => sectorLabel(s.id));

    const grade = hold ? 'hold'
                : top2 >= 60 ? 'high'
                : top2 >= 40 ? 'mid' : 'low';

    /* "主攻方向" = the single strongest bearing; the top-2 pair is what the
       coach actually splits the map into */
    const main = dir.length ? I18N.dir8(
      Math.cos((90 - (SECT.indexOf(dir[0].id) - 1) * 45) * Math.PI / 180),
      -Math.sin((90 - (SECT.indexOf(dir[0].id) - 1) * 45) * Math.PI / 180)
    ) : '—';

    const grab = (pred.pois || []).slice(0, grade === 'high' ? 2 : 1)
      .map(p => (zh() ? (p.name_zh || p.name) : p.name))
      .filter(Boolean);

    /* exclusions: anything a coach can safely stop worrying about */
    const T = 3;
    const low = dir.filter(s => s.p < T);
    const lowSum = low.reduce((a, s) => a + s.p, 0);
    const lowNames = low.map(s => sectorLabel(s.id)).join(' / ');

    const gradeTxt = t('ml.dec.grade.' + grade);

    let body = '';
    if (grade === 'hold') {
      body = `<div class="dec-advice">${esc(t('ml.dec.holdzone', {
        p: pct(core), d: main === '—' ? '' : main,
      }))}</div>`;
      if (grab.length) {
        body += `<div class="dec-row"><span class="dec-k">${t('ml.dec.grab')}</span>
          <span class="dec-v">${grab.map(esc).join(' / ')}</span></div>`;
      }
    } else if (grade === 'high') {
      body = `<div class="dec-row"><span class="dec-k">${t('ml.dec.attack')}</span>
        <span class="dec-v"><b>${esc(main)}</b></span></div>`;
      if (grab.length) {
        body += `<div class="dec-row"><span class="dec-k">${t('ml.dec.grab')}</span>
          <span class="dec-v">${grab.map(esc).join(' / ')}</span></div>`;
      }
    } else if (grade === 'mid') {
      body = `<div class="dec-row"><span class="dec-k">${t('ml.dec.attack')}</span>
        <span class="dec-v"><b>${esc(main)}</b></span></div>
        <div class="dec-advice">${esc(t('ml.dec.hold', { dir: main }))}</div>`;
    } else {
      body = `<div class="dec-row"><span class="dec-k">${t('ml.dec.attack')}</span>
        <span class="dec-v">${esc(main)} <span class="dim">(${pct(dir[0].p)})</span></span></div>`;
    }

    /* exclusion block */
    let excl;
    if (hold) {
      /* a collapsed field has no edges worth naming */
      excl = `<div class="dec-excl none">
        <div class="dec-k">${esc(t('ml.dec.exclude', { t: T }))}</div>
        <div class="dec-excl-sum">${esc(t('ml.dec.exclude.hold', { p: pct(core) }))}</div>
      </div>`;
    } else if (low.length) {
      /* the sector names appear once, inside the sentence that gives the
         number — printing them on their own line as well just says it twice */
      excl = `<div class="dec-excl">
        <div class="dec-k">${esc(t('ml.dec.exclude', { t: T }))}</div>
        <div class="dec-excl-sum">${esc(t('ml.dec.exclude.n', {
          t: T, list: lowNames, p: lowSum.toFixed(1),
        }))}</div></div>`;
    } else {
      excl = `<div class="dec-excl none">
        <div class="dec-k">${esc(t('ml.dec.exclude', { t: T }))}</div>
        <div class="dec-excl-sum">${esc(t('ml.dec.exclude.none', { t: T }))}</div>
      </div>`;
    }

    el.innerHTML = `
      <div class="dec-grade g-${grade}">
        <span class="dec-badge">${grade === 'hold' ? '◎' : grade === 'high' ? 'A' : grade === 'mid' ? 'B' : 'C'}</span>
        <span class="dec-grade-t">${esc(gradeTxt)}</span>
      </div>
      <div class="dec-metrics">
        <div class="dec-metric"><b>${pct(top2)}</b><i>${esc(t('ml.dec.top2label'))}</i></div>
        <div class="dec-metric"><b>${ent.toFixed(2)}</b><i>${esc(t('ml.dec.ent'))}</i></div>
        <div class="dec-metric"><b>${pct(core)}</b><i>${esc(t('ml.dec.coreBase'))}</i></div>
      </div>
      ${body}
      ${excl}
      <div class="dec-note">${esc(t('ml.dec.note'))}</div>`;

    if (note) note.textContent = hold ? pct(core) : pct(top2);
  }

  function paintStatus() {
    const el = document.getElementById('mlStatus');
    if (!el) return;
    if (st.online === null) {
      el.className = 'mlstat wait';
      el.textContent = t('ml.probing');
      return;
    }
    if (st.online) {
      el.className = 'mlstat on';
      el.innerHTML = `<i></i>${t('ml.online')}<b>${st.lastMs != null ? st.lastMs.toFixed(1) + 'ms' : ''}</b>`;
    } else {
      el.className = 'mlstat off';
      el.innerHTML = `<i></i>${t('ml.offline')}`;
    }
  }

  /* --------------------------------------------------------------- eval */
  function openEval() {
    const ev = global.ML_EVAL;
    const box = document.getElementById('evalModal');
    if (!box) return;
    if (!ev) {
      box.innerHTML = `<div class="em-box"><div class="em-h"><b>${t('ml.eval.title')}</b>
        <button class="em-x" onclick="ML.closeEval()">×</button></div>
        <div class="em-body"><div class="empty">${t('ml.eval.missing')}</div></div></div>`;
    } else {
      box.innerHTML = evalHtml(ev);
    }
    box.classList.add('show');
  }

  function closeEval() {
    const box = document.getElementById('evalModal');
    if (box) box.classList.remove('show');
  }

  const pct = v => (v == null ? '—' : (v * 100).toFixed(1) + '%');
  const num = v => (v == null ? '—' : v.toFixed(3));

  function evalHtml(ev) {
    const M = ['prior', 'kde', 'tree', 'mlp', 'ens'];
    const NAME = { prior: t('ml.model.prior'), kde: t('ml.model.kde'), tree: t('ml.model.tree'),
                   mlp: t('ml.model.mlp'), ens: t('ml.model.ens') };
    const o = ev.overall || {};
    const best = M.reduce((b, m) => ((o[m] || {}).nll < (o[b] || {}).nll ? m : b), 'prior');
    const row = (m, extra) => `<tr class="${m === best ? 'best' : ''}">
      <td>${NAME[m]}</td>
      <td class="num">${num((o[m] || {}).nll)}</td>
      <td class="num">${pct((o[m] || {}).s_hit1)}</td>
      <td class="num">${pct((o[m] || {}).s_hit3)}</td>
      <td class="num">${pct((o[m] || {}).poi_hit1)}</td>
      <td class="num">${pct((o[m] || {}).poi_hit3)}</td>
      <td class="num">${pct((o[m] || {}).cov50)}</td>
      <td class="num">${pct((o[m] || {}).cov80)}</td>
      <td class="num">${pct((o[m] || {}).ece)}</td>
      ${extra || ''}</tr>`;

    const ab = (ev.ab && ev.ab.variants) || [];
    const chosen = ev.chosen;
    const abRows = ab.map(v => `<tr class="${v.id === chosen ? 'best' : ''}">
      <td>${v.id}</td><td class="num">${v.extra != null ? '×' + v.extra.toFixed(2) : '—'}</td>
      <td class="num">${num(v.nll)}</td></tr>`).join('');

    const maps = ev.by_map || {};
    const mapRows = Object.keys(maps).map(code => {
      const mm = maps[code].models || {};
      return `<tr><td>${zh() ? (maps[code].name_zh || maps[code].name_en) : maps[code].name_en}</td>
        ${M.map(m => `<td class="num">${num((((mm[m] || {})['0']) || {}).nll)}</td>`).join('')}</tr>`;
    }).join('');

    const lv = (ev.levels && ev.levels.final) || {};
    const lvRows = [1, 2, 3, 4, 5].map(l => {
      const a = lv[String(l)] || {};
      return `<tr><td>R${l}</td>
        ${M.map(m => `<td class="num">${num(((a[m] || {}).nll))}</td>`).join('')}</tr>`;
    }).join('');

    const paired = (ev.ab && ev.ab.paired) || {};
    const pk = Object.keys(paired);
    /* nothing to show when the paired test produced no rows - do not print a
       placeholder line for it */
    const pairHtml = pk.map(k => {
      const p = paired[k];
      return `<div class="em-note">${k.split('|')[0]} · ${k.split('|')[1]}：Δ NLL
        <b>${p.delta_nll > 0 ? '+' : ''}${p.delta_nll.toFixed(4)}</b>
        <span class="dim">95% CI [${p.ci95[0].toFixed(3)}, ${p.ci95[1].toFixed(3)}] · 更优占比 ${(p.win * 100).toFixed(0)}%</span></div>`;
    }).join('');

    return `<div class="em-box">
      <div class="em-h">
        <div><b>${t('ml.eval.title')}</b>
          <span class="dim">${ev.generated_at || ''} · ${t('ml.eval.sub')}</span></div>
        <button class="em-x" onclick="ML.closeEval()">×</button>
      </div>
      <div class="em-body">
        <div class="em-sec">
          <h5>${t('ml.eval.dataset')}</h5>
          <div class="em-note">${t('ml.eval.datasetLine', {
            n: ev.dataset.scope, e: ev.dataset.extra, g: ev.dataset.grid,
            k: ev.dataset.negatives, tr: ev.dataset.n_train })}</div>
          <div class="em-note dim">${Object.values(ev.dataset.maps || {}).join(' · ') || ''}</div>
          <div class="em-note dim">${ev.dataset.window}</div>
        </div>
        <div class="em-sec">
          <h5>${t('ml.eval.ab')}</h5>
          <table class="em-t"><thead><tr><th>${t('ml.eval.exp')}</th><th>${t('ml.eval.extraW')}</th>
            <th>NLL</th></tr></thead><tbody>${abRows}</tbody></table>
          ${pairHtml}
        </div>
        <div class="em-sec">
          <h5>${t('ml.eval.overall')}</h5>
          <table class="em-t"><thead><tr><th>${t('ml.eval.model')}</th><th>NLL</th>
            <th>Top1 ${t('ml.eval.sector')}</th><th>Top3 ${t('ml.eval.sector')}</th>
            <th>Top1 POI</th><th>Top3 POI</th><th>cov50</th><th>cov80</th><th>ECE</th></tr></thead>
            <tbody>${M.map(m => row(m)).join('')}</tbody></table>
        </div>
        <div class="em-grid">
          <div class="em-sec">
            <h5>${t('ml.eval.byMap')}</h5>
            <table class="em-t"><thead><tr><th>${t('map.label')}</th>
              ${M.map(m => `<th>${m}</th>`).join('')}</tr></thead><tbody>${mapRows}</tbody></table>
          </div>
          <div class="em-sec">
            <h5>${t('ml.eval.byLevel')}</h5>
            <table class="em-t"><thead><tr><th>${t('level.label')}</th>
              ${M.map(m => `<th>${m}</th>`).join('')}</tr></thead><tbody>${lvRows}</tbody></table>
          </div>
        </div>
        <div class="em-sec">
          <h5>${t('ml.eval.notes')}</h5>
          ${(ev.notes || []).map(n => `<div class="em-note dim">· ${n}</div>`).join('')}
        </div>
      </div>
    </div>`;
  }

  /* ---------------------------------------------------------------- init */
  function init(S) {
    const seg = document.getElementById('probSeg');
    if (seg) {
      for (const b of seg.children) {
        b.onclick = () => {
          st.mode = b.dataset.mode;
          for (const x of seg.children) x.classList.toggle('on', x === b);
          const note = document.getElementById('modeNote');
          if (note) {
            const txt = t('ml.modeNote.' + st.mode);
            note.textContent = txt;
            note.hidden = !txt;
          }
          renderPanel(S);
        };
      }
    }
    const mn = document.getElementById('modeNote');
    if (mn) {
      const txt = t('ml.modeNote.' + st.mode);
      mn.textContent = txt;
      mn.hidden = !txt;
    }
    const btn = document.getElementById('btnEval');
    if (btn) btn.onclick = openEval;
    const box = document.getElementById('evalModal');
    if (box) box.addEventListener('click', e => { if (e.target === box) closeEval(); });
    document.addEventListener('keydown', e => {
      if (e.key === 'Escape') closeEval();
    });
    st.lastS = S;
    probe().then(ok => { if (ok && S.placed.length) request(S); });
  }

  /* One layout for the three cloud peak pills, used both for painting and for
     reserving space (so the reserved box is exactly where the pill lands). */
  /* a 1x1 canvas is enough to measure text and lay out labels */
  let _scratch = null;
  function scratchCtx() {
    if (!_scratch) {
      const cv = document.createElement('canvas');
      cv.width = cv.height = 4;
      _scratch = cv.getContext('2d');
    }
    return _scratch;
  }

  function peakLayout(ctx, S, pred) {
    const out = [];
    const pts = (pred.peaks || []).slice(0, 3);
    ctx.font = '700 11px Inter,system-ui,sans-serif';
    const zhNow = zh();
    pts.forEach((p, i) => {
      const sp = toScreen(p.x, p.y);
      const rr = i === 0 ? 5.5 : 4.2;
      const nm = zhNow ? (p.poi_zh || p.poi) : (p.poi || p.poi_zh);
      const val = p.local != null ? p.local : p.p;
      const txt = nm ? t('ml.peak.label', { n: i + 1, name: nm, p: val.toFixed(0) })
                     : t('ml.peak.noname', { n: i + 1, p: val.toFixed(0) });
      const tw = ctx.measureText(txt).width + 14;
      let yy = sp.y + rr + 15;
      let xx = sp.x;
      let box = null;
      for (let guard = 0; guard < 10; guard++) {
        const cand = { x: xx - tw / 2, y: yy - 11, w: tw, h: 22 };
        if (!out.some(o => overlap(o.box, cand))) { box = cand; break; }
        yy += 21;
        if (guard === 4) { xx = sp.x + tw * 0.8; yy = sp.y + rr + 15; }
      }
      if (!box) box = { x: xx - tw / 2, y: yy - 11, w: tw, h: 22 };
      out.push({ p, i, sp, rr, txt, box });
    });
    return out;
  }

  /* Bounding boxes of the big on-map numbers (sector labels, quadrant
     percentages, peak pills).  drawPOIs reserves these so a POI name can never
     be printed on top of the 34 % core figure. */
  function labelBoxes(S) {
    const pred = st.pred;
    const out = [];
    const ctx = scratchCtx();
    if (!pred || !S.placed.length || pred.level !== S.placed.length) return out;
    const cur = S.placed[S.placed.length - 1];
    const c = toScreen(cur.x, cur.y);
    const R = cur.r * S.view.scale;
    if (R < 4) return out;
    const mode = st.mode;
    if (mode === 'sector9' && R >= 70) {
      const sec = {};
      pred.sectors.forEach(s => { sec[s.id] = s.p; });
      const fs = Math.max(11, Math.min(30, R * 0.13));
      const inner = 0.42 * R;
      const hw = fs * 2.4, hh = fs + 10;
      for (let i = 1; i < 9; i++) {
        if ((sec[SECT[i]] || 0) < 0.6) continue;
        const az = 90 - (i - 1) * 45;
        const ar = az * Math.PI / 180;
        const rr = (inner + R) / 2;
        out.push({ x: c.x + Math.cos(ar) * rr - hw / 2, y: c.y - Math.sin(ar) * rr - hh / 2,
                   w: hw, h: hh });
      }
      if ((sec.core || 0) >= 0.6) {
        const yy = c.y - Math.max(fs * 1.15, 24);
        out.push({ x: c.x - hw / 2, y: yy - hh / 2, w: hw, h: hh });
      }
    } else if (mode === 'quad4') {
      const fs = Math.max(14, Math.min(40, R * 0.2));
      const hw = fs * 2.6, hh = fs + 10;
      const ang = { NE: -45, SE: 45, SW: 135, NW: -135 };
      pred.quadrants.forEach(q => {
        const ar = ang[q.id] * Math.PI / 180;
        const rr = R * 0.62;
        out.push({ x: c.x + Math.cos(ar) * rr - hw / 2, y: c.y - Math.sin(ar) * rr - hh / 2,
                   w: hw, h: hh });
      });
    } else if (mode === 'cloud') {
      for (const L of peakLayout(ctx, S, pred)) out.push(L.box);
    }
    /* Resolve the next-ring caption HERE, once per frame, against the pills we
       just laid out.  draw() then paints exactly this rect, so the reserved
       box and the painted box cannot drift apart. */
    if (pred.target === 'next') {
      const nb = nextOutlineBox(S, pred, ctx, out);
      if (nb) {
        st.nextBox = nb;
        st.nextBoxKey = pred.seq;
        out.push(nb);
      } else {
        st.nextBox = null;
        st.nextBoxKey = null;
      }
    } else {
      st.nextBox = null;
      st.nextBoxKey = null;
    }
    return out;
  }

  global.ML = {
    state: st, probe, request, fallback, draw, renderPanel, paintStatus, labelBoxes,
    openEval, closeEval, init,
    get online() { return st.online; },
    get mode() { return st.mode; },
  };
})(window);