'use strict';
/* =========================================================================
   ALGS · Pure-JS in-browser LightGBM + MLP Spatial Ring Engine
   -------------------------------------------------------------------------
   Runs the exact same 192x192 physics-constrained LightGBM + MLP ensemble
   as scripts/ml/engine.py directly inside the browser (zero backend needed).
   Each map bundle (~2 MB gzip) is lazy-loaded on first use and cached.
   ========================================================================= */
(function (global) {
  const WORLD = 16384.0;
  const SECTORS = ['core', 'N', 'NE', 'E', 'SE', 'S', 'SW', 'W', 'NW'];
  const QUADRANTS = ['NE', 'SE', 'SW', 'NW'];
  const CORE_FRAC = 0.42;

  let manifestPromise = null;
  const mapCache = new Map();       // code -> Promise<MapBundle>

  async function gunzip(ab) {
    if (typeof DecompressionStream === 'undefined') {
      throw new Error('DecompressionStream not supported');
    }
    const ds = new DecompressionStream('gzip');
    const stream = new Blob([ab]).stream().pipeThrough(ds);
    return await new Response(stream).arrayBuffer();
  }

  function makeTypedView(buf, byteOffset, len, dtype) {
    switch (dtype) {
      case 'float32': return new Float32Array(buf, byteOffset, len);
      case 'float64': return new Float64Array(buf, byteOffset, len);
      case 'int32':   return new Int32Array(buf, byteOffset, len);
      case 'int16':   return new Int16Array(buf, byteOffset, len);
      default: throw new Error('Unknown dtype: ' + dtype);
    }
  }

  async function loadManifest() {
    if (!manifestPromise) {
      manifestPromise = fetch('ml_models/manifest.json', { cache: 'no-cache' })
        .then(r => {
          if (!r.ok) throw new Error('manifest HTTP ' + r.status);
          return r.json();
        });
    }
    return manifestPromise;
  }

  async function loadMap(code) {
    if (mapCache.has(code)) return mapCache.get(code);
    const prom = (async () => {
      const man = await loadManifest();
      const info = man.maps[code];
      if (!info) throw new Error('Unknown ML map: ' + code);
      const res = await fetch(info.file);
      if (!res.ok) throw new Error('model HTTP ' + res.status);
      const rawBuf = await res.arrayBuffer();
      const u8 = new Uint8Array(rawBuf);
      const buf = (u8.length >= 2 && u8[0] === 0x1f && u8[1] === 0x8b) ? await gunzip(rawBuf) : rawBuf;

      const dv = new DataView(buf);
      const headLen = dv.getUint32(0, true);
      const headStr = new TextDecoder('utf-8').decode(new Uint8Array(buf, 4, headLen));
      const hdr = JSON.parse(headStr);
      const baseOff = 4 + headLen;

      const arrs = {};
      for (const name in hdr.arrays) {
        const a = hdr.arrays[name];
        arrs[name] = makeTypedView(buf, baseOff + a.offset, a.len, a.dtype);
      }

      // Reconstruct deterministic cx, cy and static cols 0..4 once
      const G = hdr.grid;
      const N = G * G;
      const cell = WORLD / G;
      const cx = new Float64Array(N);
      const cy = new Float64Array(N);
      const s05 = new Float32Array(N * 5);
      const half = WORLD * 0.5;
      for (let j = 0; j < G; j++) {
        const y = (j + 0.5) * cell;
        const v = y / WORLD - 0.5;
        const dy = y - half;
        for (let i = 0; i < G; i++) {
          const idx = j * G + i;
          const x = (i + 0.5) * cell;
          cx[idx] = x;
          cy[idx] = y;
          const dx = x - half;
          const dist = Math.hypot(dx, dy);
          const dmax = dist > 1.0 ? dist : 1.0;
          const o = idx * 5;
          s05[o]     = x / WORLD - 0.5;
          s05[o + 1] = v;
          s05[o + 2] = dist / half;
          s05[o + 3] = dx / dmax;
          s05[o + 4] = dy / dmax;
        }
      }

      return { hdr, arrs, G, N, cell, cx, cy, s05 };
    })();
    mapCache.set(code, prom);
    prom.catch(() => mapCache.delete(code));
    return prom;
  }

  /* ------------------------------------------------ historical similarity */
  function histWeights(M, rings, target, targetLvl) {
    const n = M.hdr.hist_n;
    const A = M.arrs;
    const k = rings.length;
    const w = new Float64Array(n);
    const hx = target === 'final' ? A.hist_fx : A['hist_mx' + targetLvl];
    const hy = target === 'final' ? A.hist_fy : A['hist_my' + targetLvl];
    const hw = A.hist_w;

    let sum = 0;
    for (let i = 0; i < n; i++) {
      if (!Number.isFinite(hx[i])) continue;
      let pos = 1.0;
      let npos = 0;
      let dirProd = 1.0;
      let ndir = 0;
      for (let r = 0; r < k; r++) {
        const qr = rings[r];
        const mx = A['hist_mx' + qr.l][i];
        const my = A['hist_my' + qr.l][i];
        if (!Number.isFinite(mx)) { pos = 0; npos++; break; }
        const dd = Math.hypot(mx - qr.x, my - qr.y);
        const sig = qr.r > 1.0 ? qr.r : 1.0;
        const ratio = dd / sig;
        pos *= Math.exp(-0.5 * ratio * ratio);
        npos++;
        if (r > 0) {
          const prev = rings[r - 1];
          const ux = qr.x - prev.x, uy = qr.y - prev.y;
          const lu = Math.hypot(ux, uy);
          const pmx = A['hist_mx' + prev.l][i];
          const pmy = A['hist_my' + prev.l][i];
          if (Number.isFinite(pmx) && lu > 1.0) {
            const vx = mx - pmx, vy = my - pmy;
            const lv = Math.hypot(vx, vy);
            if (lv > 1.0) {
              let cos = (ux * vx + uy * vy) / (lu * lv);
              if (cos > 1) cos = 1; else if (cos < -1) cos = -1;
              dirProd *= (1.0 + cos) * 0.5;
              ndir++;
            }
          }
        }
      }
      if (pos <= 0) continue;
      let sim = Math.pow(pos, 1.0 / (npos > 0 ? npos : 1));
      if (ndir > 0) {
        sim *= (0.35 + 0.65 * Math.pow(dirProd, 1.0 / ndir));
      }
      if (!Number.isFinite(sim) || sim <= 0) continue;
      const s2 = sim * sim;
      const wi = s2 * s2 * hw[i];
      w[i] = wi;
      sum += wi;
    }

    if (sum <= 1e-12) return { sel: [], hx, hy, ww: [], top: [], maxW: 0 };

    const inv = 1.0 / sum;
    const pairs = [];
    for (let i = 0; i < n; i++) {
      if (w[i] > 0) pairs.push([i, w[i] * inv]);
    }
    pairs.sort((a, b) => b[1] - a[1]);
    const kept = pairs.slice(0, 32);
    const sel = new Int32Array(kept.length);
    const ww = new Float32Array(kept.length);
    for (let i = 0; i < kept.length; i++) {
      sel[i] = kept[i][0];
      ww[i] = kept[i][1];
    }
    const topN = Math.min(8, kept.length);
    const top = sel.subarray(0, topN);
    const topW = ww.subarray(0, topN);
    return { sel, hx, hy, ww, top, topW, maxW: kept.length ? kept[0][1] : 0 };
  }

  function boxMean(landImg, G, cell, cx, cy, r) {
    const i0 = Math.max(0, Math.floor((cx - r) / cell));
    const i1 = Math.min(G, Math.ceil((cx + r) / cell));
    const j0 = Math.max(0, Math.floor((cy - r) / cell));
    const j1 = Math.min(G, Math.ceil((cy + r) / cell));
    if (i1 <= i0 || j1 <= j0) return 0.0;
    const stride = G + 1;
    const s = landImg[j1 * stride + i1] - landImg[j0 * stride + i1]
            - landImg[j1 * stride + i0] + landImg[j0 * stride + i0];
    return s / ((i1 - i0) * (j1 - j0));
  }

  /* ----------------------------------------------- contour (marching sq) */
  const MS_EDGES = [
    [], [[3, 0]], [[0, 1]], [[3, 1]],
    [[1, 2]], [[3, 0], [1, 2]], [[0, 2]], [[3, 2]],
    [[2, 3]], [[2, 0]], [[0, 1], [2, 3]], [[2, 1]],
    [[1, 3]], [[1, 0]], [[0, 3]], []
  ];

  function extractContours(pg, G, cell, level) {
    const H = G >> 1; // 96
    // 2x downsample
    const ds = new Float64Array(H * H);
    for (let j = 0; j < H; j++) {
      const r0 = (j * 2) * G, r1 = (j * 2 + 1) * G;
      for (let i = 0; i < H; i++) {
        const c0 = i * 2;
        ds[j * H + i] = 0.25 * (pg[r0 + c0] + pg[r0 + c0 + 1] + pg[r1 + c0] + pg[r1 + c0 + 1]);
      }
    }
    // 3x3 uniform filter with nearest border
    const sm = new Float64Array(H * H);
    for (let j = 0; j < H; j++) {
      const jm = j > 0 ? j - 1 : 0, jp = j < H - 1 ? j + 1 : H - 1;
      for (let i = 0; i < H; i++) {
        const im = i > 0 ? i - 1 : 0, ip = i < H - 1 ? i + 1 : H - 1;
        sm[j * H + i] = (
          ds[jm * H + im] + ds[jm * H + i] + ds[jm * H + ip] +
          ds[j  * H + im] + ds[j  * H + i] + ds[j  * H + ip] +
          ds[jp * H + im] + ds[jp * H + i] + ds[jp * H + ip]
        ) / 9.0;
      }
    }

    const tt = (p, q) => Math.abs(q - p) > 1e-12 ? (level - p) / (q - p) : 0.5;
    const segs = [];
    for (let j = 0; j < H - 1; j++) {
      for (let i = 0; i < H - 1; i++) {
        const a = sm[j * H + i], b = sm[j * H + i + 1];
        const c = sm[(j + 1) * H + i + 1], d = sm[(j + 1) * H + i];
        const idx = (a > level ? 1 : 0) | (b > level ? 2 : 0) | (c > level ? 4 : 0) | (d > level ? 8 : 0);
        const edges = MS_EDGES[idx];
        if (!edges.length) continue;
        const pts = [
          [i + tt(a, b), j],
          [i + 1, j + tt(b, c)],
          [i + tt(d, c), j + 1],
          [i, j + tt(a, d)],
        ];
        for (let e = 0; e < edges.length; e++) {
          segs.push([pts[edges[e][0]], pts[edges[e][1]]]);
        }
      }
    }
    if (!segs.length) return [];

    const keyOf = p => p[0].toFixed(4) + ',' + p[1].toFixed(4);
    const adj = new Map();
    const coord = new Map();
    for (let s = 0; s < segs.length; s++) {
      const p1 = segs[s][0], p2 = segs[s][1];
      const k1 = keyOf(p1), k2 = keyOf(p2);
      if (k1 === k2) continue;
      coord.set(k1, p1); coord.set(k2, p2);
      if (!adj.has(k1)) adj.set(k1, []);
      if (!adj.has(k2)) adj.set(k2, []);
      adj.get(k1).push(k2);
      adj.get(k2).push(k1);
    }

    const seen = new Set();
    const out = [];
    const step = cell * 2;
    for (let s = 0; s < segs.length; s++) {
      const startK = keyOf(segs[s][0]);
      if (seen.has(startK)) continue;
      const ring = [segs[s][0]];
      let prev = startK;
      let curK = keyOf(segs[s][1]);
      for (let guard = 0; guard < segs.length + 2; guard++) {
        seen.add(prev);
        if (curK === startK) {
          ring.push(ring[0]);
          break;
        }
        ring.push(coord.get(curK));
        const nxts = adj.get(curK);
        if (!nxts) break;
        let nextK = null;
        for (let u = 0; u < nxts.length; u++) {
          if (nxts[u] !== prev) { nextK = nxts[u]; break; }
        }
        if (!nextK) break;
        prev = curK;
        curK = nextK;
      }
      if (ring.length >= 8) {
        const w = new Array(ring.length);
        for (let r = 0; r < ring.length; r++) {
          w[r] = [Math.round((ring[r][0] + 0.5) * step * 10) / 10,
                  Math.round((ring[r][1] + 0.5) * step * 10) / 10];
        }
        out.push(w);
        if (out.length >= 6) break;
      }
    }
    return out;
  }

  /* --------------------------------------------------- core inference --- */
  async function predict(S) {
    const t0 = performance.now();
    const code = S.map;
    const M = await loadMap(code);
    const A = M.arrs;
    const G = M.G, N = M.N, cell = M.cell;
    const task = S.predTarget === 'next' ? 'next' : 'final';

    const rings = S.placed.slice().sort((a, b) => a.level - b.level).map(r => ({
      l: r.level, x: r.x, y: r.y,
      r: r.r || M.hdr.radii[String(r.level)] || 500,
    }));
    const k = rings.length;
    if (!k) return null;
    const cur = rings[k - 1];
    const rk = cur.r;
    const tl = task === 'next' ? Math.min(k + 1, 6) : 6;
    const t_r = task === 'next' ? (M.hdr.radii[String(tl)] || 0) : 0.0;

    // 1. Legal cells inside current ring (tight bounding box first!)
    const maxR = Math.max(rk - t_r, cell * 0.5);
    const maxR2 = maxR * maxR;
    const i0 = Math.max(0, Math.floor((cur.x - maxR) / cell));
    const i1 = Math.min(G - 1, Math.ceil((cur.x + maxR) / cell));
    const j0 = Math.max(0, Math.floor((cur.y - maxR) / cell));
    const j1 = Math.min(G - 1, Math.ceil((cur.y + maxR) / cell));
    const legalList = [];
    for (let j = j0; j <= j1; j++) {
      const cy = (j + 0.5) * cell;
      const dy = cy - cur.y;
      const dy2 = dy * dy;
      for (let i = i0; i <= i1; i++) {
        const cx = (i + 0.5) * cell;
        const dx = cx - cur.x;
        if (dx * dx + dy2 <= maxR2) legalList.push(j * G + i);
      }
    }
    const nLeg = legalList.length;
    if (nLeg < 1) return null;

    // 2. Historical similarity weights
    const hwInfo = histWeights(M, rings, task, tl);
    const nSel = hwInfo.sel.length;
    const selX = new Float32Array(nSel), selY = new Float32Array(nSel);
    for (let s = 0; s < nSel; s++) {
      selX[s] = hwInfo.hx[hwInfo.sel[s]];
      selY[s] = hwInfo.hy[hwInfo.sel[s]];
    }
    const nTop = hwInfo.top.length;
    const topX = new Float32Array(nTop), topY = new Float32Array(nTop);
    let topWSum = 0;
    for (let s = 0; s < nTop; s++) {
      topX[s] = hwInfo.hx[hwInfo.top[s]];
      topY[s] = hwInfo.hy[hwInfo.top[s]];
      topWSum += hwInfo.topW[s];
    }
    if (topWSum < 1e-9) topWSum = 1e-9;

    // 3. Shared query-level kinematics
    let pull_x = 0, pull_y = 0, pull_str = 0, cum_x = 0, cum_y = 0, bend = 0;
    let px = 0, py = 0, lp = 0;
    if (k >= 2) {
      const prev = rings[k - 2];
      px = cur.x - prev.x; py = cur.y - prev.y;
      const cap = Math.max(prev.r - rk, 1.0);
      lp = Math.hypot(px, py);
      pull_x = px / cap; pull_y = py / cap; pull_str = lp / cap;
      const r1 = rings[0];
      const cap1 = Math.max(r1.r - rk, 1.0);
      cum_x = (cur.x - r1.x) / cap1;
      cum_y = (cur.y - r1.y) / cap1;
      if (k >= 3) {
        const p2 = rings[k - 3];
        const ax = prev.x - p2.x, ay = prev.y - p2.y;
        const la = Math.hypot(ax, ay);
        if (la > 1e-6 && lp > 1e-6) bend = (ax * px + ay * py) / (la * lp);
      }
    }
    const ci = Math.max(0, Math.min(G - 1, Math.floor(cur.x / cell)));
    const cj = Math.max(0, Math.min(G - 1, Math.floor(cur.y / cell)));
    const ck_edge = A.off_dist[cj * G + ci] * cell / Math.max(rk, 1.0);
    const ck_land = boxMean(A.land_img, G, cell, cur.x, cur.y, rk);

    const hScale = Math.max(rk - t_r, 300.0);
    const inv2s0 = -0.5 / ((0.08 * hScale) * (0.08 * hScale));
    const inv2s1 = -0.5 / ((0.16 * hScale) * (0.16 * hScale));
    const inv2s2 = -0.5 / ((0.30 * hScale) * (0.30 * hScale));
    const inv2st = -0.5 / ((0.25 * hScale) * (0.25 * hScale));
    const logSel = nSel > 0 ? Math.log1p(nSel) : 0.0;
    const hMax = nSel > 0 ? hwInfo.maxW : 0.0;

    // 4. Fetch task arrays & calibration
    const nFeat = task === 'next' ? 39 : 38;
    const lpA = A.lp_final650;
    const lpB = task === 'final' ? A.lp_final1400 : A['lp_l' + tl];
    const roots = A[task + '_roots'];
    const feat = A[task + '_feat'];
    const thresh = A[task + '_thresh'];
    const left = A[task + '_left'];
    const right = A[task + '_right'];
    const nTrees = roots.length;

    const W1 = A[task + '_mlp_W1'], b1 = A[task + '_mlp_b1'];
    const W2 = A[task + '_mlp_W2'], b2 = A[task + '_mlp_b2'];
    const W3 = A[task + '_mlp_W3'], b3 = A[task + '_mlp_b3'];
    const mu = A[task + '_mlp_mu'], sd = A[task + '_mlp_sd'];
    const H1 = b1.length, H2 = b2.length;

    const calMap = M.hdr.calib[task];
    const cal = calMap[String(k)] || calMap['0'] || [0.7, 1.0];
    const alpha = cal[0], T = cal[1];

    // Reusable per-cell buffers (zero GC in inner loop!)
    const X = new Float32Array(nFeat);
    const xn = new Float32Array(nFeat);
    const h1 = new Float32Array(H1);
    const h2 = new Float32Array(H2);
    const logits = new Float64Array(nLeg);

    const s05 = M.s05, s10 = A.static10;
    const rkNorm = rk / WORLD;
    const trRatio = task === 'next' ? (t_r / Math.max(rk, 1.0)) : 0.0;

    let maxLogit = -Infinity;
    for (let u = 0; u < nLeg; u++) {
      const idx = legalList[u];
      const o5 = idx * 5, o10 = idx * 10;
      X[0] = s05[o5]; X[1] = s05[o5 + 1]; X[2] = s05[o5 + 2]; X[3] = s05[o5 + 3]; X[4] = s05[o5 + 4];
      for (let m = 0; m < 10; m++) X[5 + m] = s10[o10 + m];
      X[15] = lpA[idx];
      X[16] = lpB[idx];

      const xw = M.cx[idx], yw = M.cy[idx];
      const dx = xw - cur.x, dy = yw - cur.y;
      const dist = Math.hypot(dx, dy);
      X[17] = dist / rk;
      X[18] = dist > 1e-6 ? dx / dist : 0.0;
      X[19] = dist > 1e-6 ? dy / dist : 0.0;
      X[20] = rkNorm;
      X[21] = k;

      X[22] = pull_x; X[23] = pull_y; X[24] = pull_str;
      if (lp > 1e-6) {
        const dot = dx * px + dy * py;
        const dprod = dist * lp;
        X[25] = dot / (dprod > 1e-6 ? dprod : 1e-6);
        X[26] = dot / (lp * rk);
      } else {
        X[25] = 0.0; X[26] = 0.0;
      }
      X[27] = cum_x; X[28] = cum_y; X[29] = bend;
      X[30] = ck_edge; X[31] = ck_land;

      let h0 = 0, h1v = 0, h2v = 0, ht = 0;
      if (nSel > 0) {
        for (let s = 0; s < nSel; s++) {
          const ex = xw - selX[s], ey = yw - selY[s];
          const d2 = ex * ex + ey * ey;
          const ws = hwInfo.ww[s];
          h0 += Math.exp(d2 * inv2s0) * ws;
          h1v += Math.exp(d2 * inv2s1) * ws;
          h2v += Math.exp(d2 * inv2s2) * ws;
        }
        for (let s = 0; s < nTop; s++) {
          const ex = xw - topX[s], ey = yw - topY[s];
          ht += Math.exp((ex * ex + ey * ey) * inv2st) * hwInfo.topW[s];
        }
        ht /= topWSum;
      }
      X[32] = h0; X[33] = h1v; X[34] = h2v; X[35] = ht; X[36] = hMax; X[37] = logSel;
      if (task === 'next') X[38] = trRatio;

      // LightGBM raw score
      let zt = 0.0;
      for (let t = 0; t < nTrees; t++) {
        let ni = roots[t];
        while (true) {
          const f = feat[ni];
          if (f < 0) { zt += thresh[ni]; break; }
          ni = X[f] <= thresh[ni] ? left[ni] : right[ni];
        }
      }

      // MLP score (standardize -> ReLU -> ReLU -> linear)
      for (let f = 0; f < nFeat; f++) {
        let v = (X[f] - mu[f]) / sd[f];
        if (v > 6) v = 6; else if (v < -6) v = -6;
        xn[f] = v;
      }
      for (let j = 0; j < H1; j++) {
        let acc = b1[j];
        const row = j * nFeat;
        for (let f = 0; f < nFeat; f++) acc += W1[row + f] * xn[f];
        h1[j] = acc > 0 ? acc : 0;
      }
      for (let j = 0; j < H2; j++) {
        let acc = b2[j];
        const row = j * H1;
        for (let f = 0; f < H1; f++) acc += W2[row + f] * h1[f];
        h2[j] = acc > 0 ? acc : 0;
      }
      let zm = b3[0];
      for (let j = 0; j < H2; j++) zm += W3[j] * h2[j];

      const z = (alpha * zt + (1.0 - alpha) * zm) / T;
      logits[u] = z;
      if (z > maxLogit) maxLogit = z;
    }

    // 5. Softmax over legal set + aggregate boards
    const p = new Float64Array(nLeg);
    let pSum = 0;
    for (let u = 0; u < nLeg; u++) {
      const e = Math.exp(logits[u] - maxLogit);
      p[u] = e;
      pSum += e;
    }
    const invP = 1.0 / (pSum || 1e-30);

    const full = new Float64Array(N);
    const sec = new Float64Array(9);
    const quad = new Float64Array(4);
    const nPoi = M.hdr.pois.length;
    const ppi = new Float64Array(nPoi);
    const poiCells = new Int32Array(nPoi);
    let poiSum = 0, pmax = 0;
    const pidArr = A.poi_id;

    for (let u = 0; u < nLeg; u++) {
      const pu = p[u] * invP;
      p[u] = pu;
      const idx = legalList[u];
      full[idx] = pu;
      if (pu > pmax) pmax = pu;

      const dx = M.cx[idx] - cur.x, dy = M.cy[idx] - cur.y;
      const dist = Math.hypot(dx, dy);
      if (dist <= rk + 1e-9) {
        if (dist <= CORE_FRAC * rk) {
          sec[0] += pu;
        } else {
          const az = Math.atan2(-dy, dx) * 180.0 / Math.PI;
          const cw = ((90.0 - az) % 360.0 + 360.0) % 360.0;
          const bin = Math.floor((cw + 22.5) / 45.0) % 8;
          sec[1 + bin] += pu;
        }
      }
      const qIdx = dx >= 0 ? (dy < 0 ? 0 : 1) : (dy >= 0 ? 2 : 3);
      quad[qIdx] += pu;

      const pid = pidArr[idx];
      if (pid >= 0 && pid < nPoi) {
        ppi[pid] += pu;
        poiCells[pid]++;
        poiSum += pu;
      }
    }

    // 6. 8-bit grid for heatmap canvas
    const g8 = new Uint8Array(N);
    if (pmax > 0) {
      for (let u = 0; u < nLeg; u++) {
        const idx = legalList[u];
        g8[idx] = Math.round(Math.pow(full[idx] / pmax, 0.55) * 255.0);
      }
    }

    // 7. 50% / 80% confidence contours
    const sorted = Float64Array.from(p).sort((a, b) => b - a);
    let cum = 0, thr50 = sorted[0] || 0, thr80 = sorted[0] || 0;
    let got50 = false, got80 = false;
    for (let u = 0; u < nLeg; u++) {
      cum += sorted[u];
      if (!got50 && cum >= 0.50 - 1e-12) { thr50 = sorted[u]; got50 = true; }
      if (!got80 && cum >= 0.80 - 1e-12) { thr80 = sorted[u]; got80 = true; break; }
    }
    const cont50 = extractContours(full, G, cell, Math.max(thr50, pmax * 0.02));
    const cont80 = extractContours(full, G, cell, Math.max(thr80, pmax * 0.005));

    // 8. Top-3 R5-disc local-mass peaks
    const r5 = M.hdr.radii['5'] || 350.0;
    const radCells = Math.max(1, Math.round(r5 / cell));
    const kerOff = [];
    for (let dy = -radCells; dy <= radCells; dy++) {
      for (let dx = -radCells; dx <= radCells; dx++) {
        if (dx * dx + dy * dy <= radCells * radCells) kerOff.push([dx, dy]);
      }
    }
    const localField = new Float64Array(nLeg);
    for (let u = 0; u < nLeg; u++) {
      const idx = legalList[u];
      const gx = idx % G, gy = (idx / G) | 0;
      let sum = 0;
      for (let q = 0; q < kerOff.length; q++) {
        const nx = gx + kerOff[q][0], ny = gy + kerOff[q][1];
        if (nx >= 0 && nx < G && ny >= 0 && ny < G) sum += full[ny * G + nx];
      }
      localField[u] = sum;
    }
    const order = Array.from({ length: nLeg }, (_, i) => i).sort((a, b) => localField[b] - localField[a]);
    const peaks = [];
    const used = [];
    const sep = Math.max(1.5 * r5, 0.10 * rk);
    for (let o = 0; o < order.length && peaks.length < 3; o++) {
      const u = order[o];
      if (localField[u] <= 0) break;
      const idx = legalList[u];
      const x = M.cx[idx], y = M.cy[idx];
      if (Math.hypot(x - cur.x, y - cur.y) > rk) continue;
      if (used.some(pt => (x - pt[0]) * (x - pt[0]) + (y - pt[1]) * (y - pt[1]) < sep * sep)) continue;
      used.push([x, y]);
      const pid = pidArr[idx];
      let poi = pid >= 0 ? M.hdr.pois[pid] : null;
      let nearPoi = null;
      if (!poi && nPoi > 0) {
        let bd = Infinity;
        for (let q = 0; q < nPoi; q++) {
          const dd = Math.hypot(M.hdr.pois[q].x - x, M.hdr.pois[q].y - y);
          if (dd < bd) { bd = dd; nearPoi = M.hdr.pois[q]; }
        }
      }
      const nm = poi ? poi.name : (nearPoi ? nearPoi.name : null);
      if (nm && peaks.some(pk => pk.poi === nm)) continue;
      peaks.push({
        x, y,
        p: full[idx] * 100.0,
        local: Math.round(localField[u] * 1000) / 10,
        localR: r5,
        poi: nm,
        poi_zh: poi ? poi.name_zh : (nearPoi ? nearPoi.name_zh : null),
        poi_id: poi ? poi.id : (nearPoi ? nearPoi.id : null),
        inPoi: !!poi,
      });
    }

    // 9. POI leaderboard (normalized over in-POI mass)
    const poiNorm = poiSum > 1e-30 ? 100.0 / poiSum : 0;
    const pois = [];
    for (let i = 0; i < nPoi; i++) {
      if (ppi[i] <= 0) continue;
      const d = M.hdr.pois[i];
      pois.push({
        id: d.id, name: d.name, name_zh: d.name_zh,
        x: d.x, y: d.y, p: ppi[i] * poiNorm, cells: poiCells[i],
      });
    }
    pois.sort((a, b) => b.p - a.p);

    const secSum = sec.reduce((a, b) => a + b, 0) || 1e-30;
    const quadSum = quad.reduce((a, b) => a + b, 0) || 1e-30;
    const dt = Math.round((performance.now() - t0) * 10) / 10;

    return {
      ok: true,
      engine: 'ml-browser',
      latency_ms: dt,
      map: code,
      mapName: M.hdr.name_en,
      target: task,
      level: k,
      ring: { x: cur.x, y: cur.y, r: rk },
      targetLevel: task === 'next' ? tl : null,
      calibration: { alpha, T },
      grid: { n: G, cell, pmax, b64: null, g8 },
      sectors: SECTORS.map((id, i) => ({ id, p: sec[i] / secSum * 100.0 })),
      quadrants: QUADRANTS.map((id, i) => ({ id, p: quad[i] / quadSum * 100.0 })),
      pois: pois.slice(0, 8),
      unassigned: (1.0 - poiSum) * 100.0,
      contours: { p50: cont50, p80: cont80, thr50, thr80, pmax },
      peaks,
      physics: { sum: 1.0, legalCells: nLeg },
    };
  }

  async function warmup(code) {
    try {
      await loadManifest();
      if (code) await loadMap(code);
      return true;
    } catch (e) {
      return false;
    }
  }

  global.MLBrowser = {
    loadManifest,
    loadMap,
    warmup,
    predict,
  };
})(window);
