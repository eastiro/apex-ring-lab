'use strict';
/* =========================================================================
   ALGS · shared "dark halo + bright line" stroke kit
   -------------------------------------------------------------------------
   The four Apex minimaps are photographic and very busy: a 1.6 px orange
   circle over Storm Point's jungle or E-District's neon roof disappears.
   Every important line in this app is therefore drawn twice:

       1. casing  rgba(0,0,0,.78) at width + 3 px   (the "dark halo")
       2. foreground at the real width and colour

   That is one extra path per stroke — cheap, and it makes a ring legible on
   all four maps without touching the map imagery or the data.

   Also here: interpRings(), the single definition of "smooth shrink" used by
   both the overview and the scouting page, so the two animations can never
   disagree about what R1->R2 interpolation means.
   ========================================================================= */
(function (global) {

  const HALO = 'rgba(0,0,0,0.78)';
  const HALO_A = 0.78;
  const PAD = 3;                         // casing = width + 3 px
  const DASH = [8, 6];                   // the one dashed step we use

  /* ---- the primitive ------------------------------------------------ */
  /* path: a function that only traces the geometry (no stroke call).
     opts: {color, width, dash, halo (bool|alpha), pad}                  */
  function paint(ctx, path, opts) {
    const o = opts || {};
    const w = o.width == null ? 2.8 : o.width;
    const col = o.color || '#ff6b35';
    const dash = o.dash || null;
    const pad = o.pad == null ? PAD : o.pad;
    const halo = o.halo == null ? true : o.halo;

    ctx.save();
    if (halo) {
      const a = typeof halo === 'number' ? halo : HALO_A;
      ctx.beginPath(); path(ctx);
      ctx.strokeStyle = 'rgba(0,0,0,' + a + ')';
      ctx.lineWidth = w + pad;
      ctx.lineJoin = 'round';
      ctx.lineCap = 'round';
      if (dash) ctx.setLineDash(dash);
      ctx.stroke();
    }
    ctx.beginPath(); path(ctx);
    ctx.strokeStyle = col;
    ctx.lineWidth = w;
    ctx.lineJoin = 'round';
    ctx.lineCap = o.cap || 'butt';
    if (dash) ctx.setLineDash(dash);
    ctx.stroke();
    ctx.restore();
  }

  function circle(ctx, x, y, r, opts) {
    paint(ctx, c => c.arc(x, y, Math.max(r, 0.6), 0, Math.PI * 2), opts);
  }

  function seg(ctx, a, b, opts) {
    paint(ctx, c => { c.moveTo(a.x, a.y); c.lineTo(b.x, b.y); }, opts);
  }

  /* polyline through [[x,y],...] or [{x,y},...] in screen space */
  function path(ctx, pts, opts) {
    if (!pts || pts.length < 2) return;
    paint(ctx, c => {
      for (let i = 0; i < pts.length; i++) {
        const p = pts[i];
        const x = Array.isArray(p) ? p[0] : p.x;
        const y = Array.isArray(p) ? p[1] : p.y;
        if (i) c.lineTo(x, y); else c.moveTo(x, y);
      }
    }, opts);
  }

  /* several separate sub-paths (used for contours, which arrive as an array
     of rings) stroked as ONE casing + ONE foreground: two draw calls total */
  function polylines(ctx, rings, opts) {
    if (!rings || !rings.length) return;
    const trace = c => {
      for (const ring of rings) {
        if (!ring || ring.length < 2) continue;
        c.moveTo(ring[0][0], ring[0][1]);
        for (let i = 1; i < ring.length; i++) c.lineTo(ring[i][0], ring[i][1]);
      }
    };
    paint(ctx, trace, opts);
  }

  /* dashed arrow with a casing'd shaft and a solid head that also has a halo,
     so the head never dissolves into a bright roof */
  function arrow(ctx, a, b, opts) {
    const o = opts || {};
    const col = o.color || 'rgba(255,107,53,.95)';
    const w = o.width == null ? 2.6 : o.width;
    const dx = b.x - a.x, dy = b.y - a.y;
    const len = Math.hypot(dx, dy);
    if (len < 6) return;
    const ux = dx / len, uy = dy / len;
    const head = Math.min(o.head || 15, len * 0.36);
    const tipX = b.x, tipY = b.y;
    const bx = b.x - ux * head, by = b.y - uy * head;

    // shaft: stops short of the head so the two casings do not stack up
    paint(ctx, c => { c.moveTo(a.x, a.y); c.lineTo(bx, by); },
          { color: col, width: w, dash: o.dash || DASH, halo: o.halo });

    // head (filled triangle, with a thin halo drawn as an outline first)
    const tri = c => {
      c.moveTo(tipX, tipY);
      c.lineTo(tipX - ux * head - uy * head * 0.52, tipY - uy * head + ux * head * 0.52);
      c.lineTo(tipX - ux * head + uy * head * 0.52, tipY - uy * head - ux * head * 0.52);
      c.closePath();
    };
    if (o.halo == null || o.halo) {
      ctx.save();
      ctx.beginPath(); tri(ctx);
      ctx.fillStyle = 'rgba(0,0,0,.5)';
      ctx.lineJoin = 'round';
      ctx.lineWidth = 2.5; ctx.strokeStyle = 'rgba(0,0,0,.5)'; ctx.stroke();
      ctx.fill();
      ctx.restore();
    }
    ctx.save();
    ctx.beginPath(); tri(ctx);
    ctx.fillStyle = col; ctx.fill();
    ctx.restore();
  }

  /* dot with a dark rim: readable on snow, jungle and neon alike */
  function dot(ctx, x, y, r, color, rim) {
    ctx.beginPath(); ctx.arc(x, y, r + (rim == null ? 1.6 : rim), 0, 7);
    ctx.fillStyle = 'rgba(0,0,0,.62)'; ctx.fill();
    ctx.beginPath(); ctx.arc(x, y, r, 0, 7);
    ctx.fillStyle = color; ctx.fill();
  }

  /* ---- smooth shrink interpolation ---------------------------------- */
  /* t in [0,1] across the WHOLE path. Returns the ring that is on screen at
     that instant: for t between two steps we interpolate centre AND radius,
     which is exactly what the game does between rings.
       rings: [{l, x, y, r}, ...] ascending in l
       out  : {l, x, y, r, i, j, f}  (i = from index, j = to index, f = frac) */
  function interpRings(rings, t) {
    const n = (rings || []).length;
    if (!n) return null;
    if (n === 1) {
      const r0 = rings[0];
      return { l: r0.l, x: r0.x, y: r0.y, r: r0.r, i: 0, j: 0, f: 0 };
    }
    const tt = Math.max(0, Math.min(1, t == null ? 0 : t));
    const span = n - 1;
    const g = tt * span;
    let i = Math.floor(g);
    if (i > span - 1) i = span - 1;
    const f = Math.max(0, Math.min(1, g - i));
    const a = rings[i], b = rings[i + 1];
    return {
      l: f < 1 ? a.l : b.l,
      x: a.x + (b.x - a.x) * f,
      y: a.y + (b.y - a.y) * f,
      r: a.r + (b.r - a.r) * f,
      i, j: i + 1, f,
    };
  }

  /* total duration for a path of n rings: ~3.4 s, clamped to 3–4 s */
  function playMs(n) {
    const steps = Math.max(1, (n || 6) - 1);
    return Math.max(3000, Math.min(4000, steps * 700));
  }

  /* ---- shared replay controller ------------------------------------- */
  /* One implementation for both pages.  The owner passes in its own state
     hooks; the player only owns time.  Both pages therefore animate at the
     same speed and both support play / pause / step / reset.
       opts.rings  () => [{l,x,y,r}, ...]
       opts.onFrame(t)      t in [0,1] over the whole path
       opts.onLevel(l)      discrete level to show (step / finished)
       opts.onState(s)      'idle'|'playing'|'paused'|'done'
     ------------------------------------------------------------------ */
  function player(opts) {
    const o = opts || {};
    const P = {
      t: 1,
      state: 'idle',
      raf: 0,
      t0: 0,
      playing: () => P.state === 'playing',
      set(t) {
        P.t = Math.max(0, Math.min(1, t));
        if (o.onFrame) o.onFrame(P.t);
        if (P.onUi) P.onUi();
      },
      emit(s) { P.state = s; if (o.onState) o.onState(s); if (P.onUi) P.onUi(); },
      /* play from the beginning (or from current t when resuming) */
      play() {
        const rings = (o.rings && o.rings()) || [];
        if (rings.length < 2) return;
        if (P.state === 'done') P.t = 0;
        if (P.state !== 'paused') P.t = 0;
        P.emit('playing');
        const dur = playMs(rings.length);
        P.t0 = performance.now() - P.t * dur;
        cancelAnimationFrame(P.raf);
        const tick = now => {
          if (P.state !== 'playing') return;
          const f = Math.min(1, (now - P.t0) / dur);
          P.set(f);
          if (f >= 1) {
            P.raf = 0;
            const last = rings[rings.length - 1];
            if (o.onLevel) o.onLevel(last.l);
            P.emit('done');
            return;
          }
          P.raf = requestAnimationFrame(tick);
        };
        P.raf = requestAnimationFrame(tick);
      },
      pause() {
        if (P.state !== 'playing') return;
        cancelAnimationFrame(P.raf); P.raf = 0;
        P.emit('paused');
      },
      toggle() { P.state === 'playing' ? P.pause() : P.play(); },
      /* advance to the next real ring (leaves the animation idle) */
      step() {
        const rings = (o.rings && o.rings()) || [];
        if (rings.length < 2) return;
        cancelAnimationFrame(P.raf); P.raf = 0;
        const cur = interpRings(rings, P.t);
        let i = cur ? cur.j : 0;
        if (P.t >= 1) i = 0;                       // wrap on the last step
        const span = rings.length - 1;
        P.t = Math.max(0, Math.min(1, i / span));
        P.set(P.t);
        if (o.onLevel) o.onLevel(rings[Math.round(P.t * span)].l);
        P.emit('idle');
      },
      reset() {
        cancelAnimationFrame(P.raf); P.raf = 0;
        P.set(1);
        P.emit('idle');
      },
      stop() {
        cancelAnimationFrame(P.raf); P.raf = 0;
        P.t = 1; P.emit('idle');
      },
    };
    return P;
  }

  /* ---- shared transport UI ------------------------------------------ */
  /* Wires #rbBtnPlay / #rbBtnStep / #rbBtnReset / #rbSeek to a player().
     Both pages call this with their own player so the two replay bars behave
     identically and no page can drift from the shared look. */
  function mountTransport(pl) {
    const $ = id => document.getElementById(id);
    const bp = $('rbBtnPlay'), bs = $('rbBtnStep'), br = $('rbBtnReset'),
          sk = $('rbSeek');
    if (!bp) return pl;

    const paint = () => {
      const T = global.I18N ? I18N.t : (k => k);
      const on = pl.state === 'playing';
      bp.textContent = on ? T('replay.pause') : (pl.state === 'done' ? T('replay.again') : T('replay.play'));
      bp.title = '';
      if (bs) bs.textContent = T('replay.step');
      if (br) br.textContent = T('replay.reset');
      if (sk) {
        const v = Math.round(pl.t * 1000);
        sk.value = v;
        sk.style.setProperty('--p', (pl.t * 100) + '%');
      }
    };
    pl.onUi = paint;

    bp.onclick = () => { pl.toggle(); paint(); };
    if (bs) bs.onclick = () => { pl.step(); paint(); };
    if (br) br.onclick = () => { pl.reset(); paint(); };
    if (sk) {
      sk.oninput = () => {
        pl.pause();
        pl.set(+sk.value / 1000);
        paint();
      };
    }
    paint();
    return pl;
  }

  global.Stroke = {
    HALO, HALO_A, PAD, DASH,
    paint, circle, seg, path, polylines, arrow, dot,
    interpRings, playMs, player, mountTransport,
  };
})(window);
