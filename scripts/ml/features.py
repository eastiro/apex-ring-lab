"""Feature construction for the spatial ring predictor.

Design notes (why it is built this way)
---------------------------------------
* The task is *not* coordinate regression.  For every query (a set of placed
  rings C1..Ck) we score every legal grid cell inside the current circle and
  turn the scores into a distribution with a softmax over that legal set.
  That keeps multi-modal answers multi-modal and makes the physics constraint
  trivially exact (illegal cells are never in the set, so p = 0).
* Every density feature that is learned from the data (priors, historical
  kernels) is computed *inside the training fold only* and, for training
  queries, with the query's own match removed (leave-one-match-out).  The
  evaluation folds therefore never see their own games.
* Grid: 192 x 192 over the 16384 world (85.33 units / cell).  Static terrain
  comes from scripts/ml/rasters.py at 80 x 80 and is bilinearly upsampled;
  the historical kernels are evaluated analytically at the 192-cell centres.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field

import numpy as np
from scipy import ndimage

from . import geom

GRID = 192
MAPS = ["mp_rr_tropic_island_mu2", "mp_rr_desertlands_hu", "mp_rr_district",
        "mp_rr_olympus_mu3"]
MAP_NAMES = {
    "mp_rr_tropic_island_mu2": ("Storm Point", "风暴点"),
    "mp_rr_desertlands_hu": ("World's Edge", "世界尽头"),
    "mp_rr_district": ("E-District", "电力区域"),
    "mp_rr_olympus_mu3": ("Olympus", "奥林匹斯"),
}
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))

F_STATIC = ["u", "v", "dc", "cosang", "sinang", "lum", "lum_std", "sat",
            "edge", "tex", "offmap", "water", "land", "pdc", "pde"]
F_PRIOR = ["log_prior_final", "log_prior_t"]
F_REL = ["rho", "cos_t", "sin_t", "rk_norm", "level"]
F_DYN = ["pull_x", "pull_y", "pull_str", "proj_cos", "proj_fwd",
         "cum_x", "cum_y", "bend", "ck_edge", "ck_land"]
F_HIST = ["h008", "h016", "h030", "h_top", "h_max", "h_n"]
F_NEXT = ["tr_ratio"]


def feature_names(target="final"):
    names = F_STATIC + F_PRIOR + F_REL + F_DYN + F_HIST
    if target == "next":
        names = names + F_NEXT
    return names


# --------------------------------------------------------------- data load
def _norm_match(m, map_code, split, extra=False):
    rings = []
    for r in m["rings"]:
        l = int(r.get("l", r.get("level")))
        rings.append({"l": l, "x": float(r["x"]), "y": float(r["y"]), "r": float(r["r"]),
                      "poi": int(r.get("poi_id", -1))})
    rings.sort(key=lambda z: z["l"])
    return {
        "id": m.get("id") or m.get("match_id"),
        "map": map_code,
        "date": m.get("date", ""),
        "league": m.get("league", ""),
        "region": m.get("region", ""),
        "split": split,
        "stage_tag": m.get("stage_tag") or "",
        "rings": rings,
        "extra": extra,
    }


def load_matches(scope_path=None, rings6_path=None, pois=None):
    """Every 2026 ALGS game on the four competitive maps.

    The app payload (app/data.json) is now the full-year scope, so ``scope`` is
    the whole dataset and ``extra`` is normally empty.  The signature is kept
    because the trainer still reports the two groups separately.
    """
    scope_path = scope_path or os.path.join(ROOT, "app", "data.json")
    rings6_path = rings6_path or os.path.join(ROOT, "data", "rings6.json")
    scope = json.load(open(scope_path, encoding="utf-8"))["matches"]
    scope = [_norm_match(m, m["map"], m.get("split", "?")) for m in scope]
    ids = {m["id"] for m in scope}

    raw = json.load(open(rings6_path, encoding="utf-8"))["matches"]
    extra = []
    for m in raw:
        if m["match_id"] in ids or m["map"] not in MAPS:
            continue
        extra.append(_norm_match(m, m["map"], m.get("split", "?"), extra=True))

    # rings6 carries no poi_id; derive it for every ring of every map so the
    # POI metrics work on the full-year scope too.
    if pois:
        for group in (scope, extra):
            for m in group:
                ps = pois[m["map"]]["pois"]
                for r in m["rings"]:
                    if r["poi"] < 0:
                        r["poi"] = poi_of(ps, r["x"], r["y"])
    return scope, extra


def poi_of(pois, x, y):
    for p in pois:
        if geom.point_in_polygon(np.array([x]), np.array([y]), p["polygon"])[0]:
            return p["id"]
    return -1


# -------------------------------------------------------------------- ctx
def _up(a, grid=GRID, src=80):
    src_i = (np.arange(grid) + 0.5) * src / grid - 0.5
    jj, ii = np.meshgrid(src_i, src_i, indexing="ij")
    return ndimage.map_coordinates(np.asarray(a, dtype=np.float32), [jj, ii],
                                   order=1, mode="nearest").astype(np.float32)


@dataclass
class MapCtx:
    code: str
    name_en: str
    name_zh: str
    pois: list
    static: np.ndarray            # (N, 15) float32
    cx: np.ndarray
    cy: np.ndarray
    poi_id: np.ndarray            # (N,) int16 -> index into pois, -1 outside
    off_dist: np.ndarray          # (N,) cell units, distance to off-map
    land_img: np.ndarray          # (G+1, G+1) integral image of land fraction
    water_img: np.ndarray

    @property
    def n(self):
        return self.cx.size


def build_ctx(code, rast, pois_by_map):
    G = GRID
    pre = code + "/"
    pois = pois_by_map[code]["pois"]
    up = lambda k: _up(rast[pre + k]).ravel()
    lum, lum_std, sat = up("lum"), up("lum_std"), up("sat")
    edge, tex = up("edge"), up("tex")
    offmap, water, land = up("offmap"), up("water"), up("land")
    pdc, pde = up("poi_dcent"), up("poi_dedge")

    cx, cy = geom.cell_centres(G)
    u = (cx / geom.WORLD - 0.5).astype(np.float32)
    v = (cy / geom.WORLD - 0.5).astype(np.float32)
    dc = (np.hypot(cx - geom.WORLD / 2, cy - geom.WORLD / 2) / (geom.WORLD / 2)).astype(np.float32)
    d = np.maximum(np.hypot(cx - geom.WORLD / 2, cy - geom.WORLD / 2), 1.0)
    cosang = ((cx - geom.WORLD / 2) / d).astype(np.float32)
    sinang = ((cy - geom.WORLD / 2) / d).astype(np.float32)

    static = np.stack([u, v, dc, cosang, sinang, lum, lum_std, sat, edge, tex,
                       offmap, water, land, pdc / geom.WORLD, pde / geom.WORLD], 1)

    pid = np.full(G * G, -1, dtype=np.int16)
    if pois:
        import matplotlib.path as mpath
        pts = np.stack([cx, cy], 1)
        best = np.full(G * G, np.inf)
        for k, p in enumerate(pois):
            path = mpath.Path(np.asarray(p["polygon"], dtype=np.float64))
            m = path.contains_points(pts)
            if m.any():
                dd = np.hypot(cx - p["x"], cy - p["y"])
                take = m & (dd < best)
                pid[take] = k
                best[take] = dd[take]

    off = up("offmap") > 0.5
    off_dist = ndimage.distance_transform_edt(~off.reshape(G, G)).ravel().astype(np.float32)

    land_img = np.pad(land.reshape(G, G).astype(np.float64).cumsum(0).cumsum(1), ((1, 0), (1, 0)))
    water_img = np.pad(water.reshape(G, G).astype(np.float64).cumsum(0).cumsum(1), ((1, 0), (1, 0)))

    ne, nz = MAP_NAMES[code]
    return MapCtx(code=code, name_en=ne, name_zh=nz, pois=pois, static=static,
                  cx=cx, cy=cy, poi_id=pid, off_dist=off_dist,
                  land_img=land_img, water_img=water_img)


# ------------------------------------------------------------- ring table
@dataclass
class RingTable:
    """Flat arrays of every training match, for vectorised similarity / KDE."""
    n: int
    mx: dict = field(default_factory=dict)
    my: dict = field(default_factory=dict)
    mr: dict = field(default_factory=dict)
    fx: np.ndarray = None
    fy: np.ndarray = None
    fr: np.ndarray = None
    fl: np.ndarray = None
    weights: np.ndarray = None
    last_level: np.ndarray = None
    ids: list = field(default_factory=list)


def build_ring_table(matches, weights=None):
    n = len(matches)
    t = RingTable(n=n, ids=[m["id"] for m in matches])
    for l in range(1, 7):
        t.mx[l] = np.full(n, np.nan)
        t.my[l] = np.full(n, np.nan)
        t.mr[l] = np.full(n, np.nan)
    t.fx = np.full(n, np.nan); t.fy = np.full(n, np.nan)
    t.fr = np.full(n, np.nan); t.fl = np.full(n, 0)
    t.last_level = np.zeros(n, dtype=np.int64)
    for i, m in enumerate(matches):
        for r in m["rings"]:
            l = r["l"]
            if l <= 6:
                t.mx[l][i] = r["x"]; t.my[l][i] = r["y"]; t.mr[l][i] = r["r"]
        last = m["rings"][-1]
        t.fx[i] = last["x"]; t.fy[i] = last["y"]; t.fr[i] = last["r"]; t.fl[i] = last["l"]
        t.last_level[i] = last["l"]
    t.weights = np.ones(n) if weights is None else np.asarray(weights, dtype=np.float64)
    return t


# --------------------------------------------------------------- priors
def _kde_grid(sx, sy, sigma, grid=GRID):
    """Normalised KDE plus the constants needed for a leave-one-out update."""
    cx, cy = geom.cell_centres(grid)
    out = np.zeros(cx.size, dtype=np.float64)
    s2 = 2.0 * sigma * sigma
    n = 0
    for x, y in zip(sx, sy):
        if not np.isfinite(x):
            continue
        out += np.exp(-((cx - x) ** 2 + (cy - y) ** 2) / s2)
        n += 1
    norm = float(out.sum())
    out += 1e-12
    return {"grid": (out / norm).astype(np.float32), "norm": norm, "n": max(n, 1)}


def prior_grids(table, radii):
    """All fold-internal priors.  ``radii`` = level -> settled radius."""
    return {
        "final650": _kde_grid(table.fx, table.fy, 650.0),
        "final1400": _kde_grid(table.fx, table.fy, 1400.0),
        "lvl": {l: _kde_grid(table.mx[l], table.my[l], max(0.60 * radii.get(l, 800.0), 220.0))
                for l in range(1, 7)},
    }


# ------------------------------------------------------------- similarity
def similarity(table, q, exclude=-1, direction=True):
    """Vectorised port of the app's ring similarity (position x direction)."""
    rings = q["rings"]
    pos = np.ones(table.n)
    dirs = []
    npos = 0
    for i, r in enumerate(rings):
        l = r["l"]
        mx = table.mx.get(l)
        if mx is None:
            continue
        ok = np.isfinite(mx)
        dd = np.hypot(np.where(ok, mx - r["x"], np.inf),
                      np.where(ok, table.my[l] - r["y"], np.inf))
        sigma = max(r["r"], 1.0)
        pos *= np.exp(-0.5 * (dd / sigma) ** 2)
        npos += 1
        if direction and i > 0:
            p = rings[i - 1]
            ux, uy = r["x"] - p["x"], r["y"] - p["y"]
            lu = np.hypot(ux, uy)
            pmx = table.mx.get(p["l"], np.full(table.n, np.nan))
            pmy = table.my.get(p["l"], np.full(table.n, np.nan))
            vx = np.where(ok, mx - pmx, np.nan)
            vy = np.where(ok, table.my[l] - pmy, np.nan)
            lv = np.hypot(vx, vy)
            good = np.isfinite(vx) & np.isfinite(vy) & (lu > 1) & (lv > 1)
            cos = np.where(good, (ux * vx + uy * vy) / np.where(lv > 0, lu * lv, 1), 0.0)
            dirs.append((good, np.clip(cos, -1, 1)))
    sim = np.power(pos, 1.0 / max(npos, 1))
    if direction and dirs:
        prod = np.ones(table.n)
        cnt = 0
        for good, cos in dirs:
            prod *= np.where(good, (1 + cos) / 2, 1.0)
            cnt += 1
        sim = sim * (0.35 + 0.65 * np.power(prod, 1.0 / max(cnt, 1)))
    sim = np.nan_to_num(sim, nan=0.0)
    if exclude >= 0:
        sim = sim.copy()
        sim[exclude] = 0.0
    return sim


def history_weights(sim, sharp=4.0, keep=0.002):
    w = np.power(np.maximum(sim, 0.0), sharp)
    if w.max() <= 0:
        return np.zeros_like(w)
    w = w / w.sum()
    return np.where(w >= keep * w.max(), w, 0.0)


@dataclass
class Fold:
    """A training fold: the ring table, its fold-internal priors, row ids."""
    table: RingTable
    priors: dict
    rows: dict = field(default_factory=dict)


# ------------------------------------------------------------- features
@dataclass
class Prepared:
    prior_a: dict
    sig_a: float
    ex_a: tuple | None
    prior_b: dict
    sig_b: float
    ex_b: tuple | None
    hx: np.ndarray
    hy: np.ndarray
    hw: np.ndarray
    t_r: float


def prepare(fold, q, target, self_row=-1):
    """Assemble fold-safe density features for one query.

    ``self_row`` is the row of the query's own match inside the fold table; it
    is removed from the priors and zeroed in the history weights (leave-one-
    match-out), so a training row can never read its own answer.
    """
    table, priors = fold.table, fold.priors
    t = q["t"]
    if target == "final":
        ex_a = (table.fx[self_row], table.fy[self_row]) if self_row >= 0 else None
        ex_b = ex_a
        hx, hy = table.fx, table.fy
        ok = np.ones(table.n, dtype=bool)
    else:
        tl = t["l"]
        ex_a = (table.fx[self_row], table.fy[self_row]) if self_row >= 0 else None
        ex_b = (table.mx[tl][self_row], table.my[tl][self_row]) if self_row >= 0 else None
        hx, hy = table.mx[tl], table.my[tl]
        ok = np.isfinite(hx)
    # the historical kernel MUST be conditioned on the query's ring pattern:
    # similarity^4 sharpens it onto the few games that really look like this one
    sim = similarity(table, q, exclude=self_row)
    w = np.power(np.maximum(sim, 0.0), 4.0)
    w = w * table.weights * ok
    hw = w / max(w.sum(), 1e-12)
    if self_row >= 0:
        hw = hw.copy()
        hw[self_row] = 0.0
        hw = np.where(hw >= 0.004, hw, 0.0)
    # keep the dominant matches only: the sharpened weights are extremely
    # concentrated, and capping keeps inference inside a few milliseconds
    order = np.argsort(-hw)[:32]
    keep = np.zeros_like(hw)
    keep[order] = hw[order]
    hw = keep
    return Prepared(prior_a=priors["final650"], sig_a=650.0, ex_a=ex_a,
                    prior_b=priors["final1400"] if target == "final" else priors["lvl"][t["l"]],
                    sig_b=1400.0 if target == "final" else max(0.60 * t["r"], 220.0),
                    ex_b=ex_b, hx=hx, hy=hy, hw=hw, t_r=0.0 if target == "final" else float(t["r"]))


def _box_mean(img, cx, cy, r, grid=GRID):
    c = geom.cell_size(grid)
    i0 = int(max(0, np.floor((cx - r) / c)))
    i1 = int(min(grid, np.ceil((cx + r) / c)))
    j0 = int(max(0, np.floor((cy - r) / c)))
    j1 = int(min(grid, np.ceil((cy + r) / c)))
    if i1 <= i0 or j1 <= j0:
        return 0.0
    s = img[j1, i1] - img[j0, i1] - img[j1, i0] + img[j0, i0]
    return float(s / ((i1 - i0) * (j1 - j0)))


def build_features(ctx, q, idx, prep: Prepared, target="final"):
    n = len(idx)
    k = q["k"]
    rings = q["rings"]
    cur = rings[-1]
    rk = cur["r"]
    t_r = prep.t_r
    X = np.empty((n, len(feature_names(target))), dtype=np.float32)

    X[:, 0:15] = ctx.static[idx]
    cx = ctx.cx[idx]; cy = ctx.cy[idx]
    dx = cx - cur["x"]; dy = cy - cur["y"]
    dist = np.hypot(dx, dy)
    rho = dist / rk

    def lm(pr, sigma, excl):
        # leave-one-match-out: remove the query's own kernel from the density,
        # then renormalise (n-1 kernels).  The kernel is divided by the same
        # normalisation constant as the stored grid, otherwise the removal is
        # orders of magnitude too big and the feature collapses.
        val = pr["grid"][idx].astype(np.float64)
        if excl is not None and np.isfinite(excl[0]):
            k = np.exp(-((cx - excl[0]) ** 2 + (cy - excl[1]) ** 2) / (2 * sigma * sigma))
            val = (val - k / pr["norm"]) * (pr["n"] / max(pr["n"] - 1, 1))
        return np.log(np.maximum(val, 1e-12) * ctx.n)

    X[:, 15] = lm(prep.prior_a, prep.sig_a, prep.ex_a)
    X[:, 16] = lm(prep.prior_b, prep.sig_b, prep.ex_b)

    X[:, 17] = rho
    X[:, 18] = np.where(dist > 1e-6, dx / np.maximum(dist, 1e-6), 0.0)
    X[:, 19] = np.where(dist > 1e-6, dy / np.maximum(dist, 1e-6), 0.0)
    X[:, 20] = rk / geom.WORLD
    X[:, 21] = k

    if k >= 2:
        prev = rings[-2]
        px, py = cur["x"] - prev["x"], cur["y"] - prev["y"]
        cap = max(prev["r"] - rk, 1.0)
        lp = np.hypot(px, py)
        X[:, 22] = px / cap
        X[:, 23] = py / cap
        X[:, 24] = lp / cap
        X[:, 25] = (dx * px + dy * py) / np.maximum(dist * lp, 1e-6) if lp > 1e-6 else 0.0
        X[:, 26] = (dx * px + dy * py) / (lp * rk) if lp > 1e-6 else 0.0
        r1 = rings[0]
        cap1 = max(r1["r"] - rk, 1.0)
        X[:, 27] = (cur["x"] - r1["x"]) / cap1
        X[:, 28] = (cur["y"] - r1["y"]) / cap1
        if k >= 3:
            p2 = rings[-3]
            ax, ay = prev["x"] - p2["x"], prev["y"] - p2["y"]
            la = np.hypot(ax, ay)
            X[:, 29] = (ax * px + ay * py) / max(la * lp, 1e-6) if (la > 1e-6 and lp > 1e-6) else 0.0
        else:
            X[:, 29] = 0.0
    else:
        X[:, 22:30] = 0.0

    i = int(np.clip(cur["x"] / geom.cell_size(GRID), 0, GRID - 1))
    j = int(np.clip(cur["y"] / geom.cell_size(GRID), 0, GRID - 1))
    X[:, 30] = ctx.off_dist[j * GRID + i] * geom.cell_size(GRID) / max(rk, 1.0)
    X[:, 31] = _box_mean(ctx.land_img, cur["x"], cur["y"], rk)

    hw_all = prep.hw
    if hw_all is not None and hw_all.sum() > 0:
        sel = np.nonzero(hw_all > 0)[0]
        hx = prep.hx[sel]; hy = prep.hy[sel]; ww = hw_all[sel]
        scale = max(rk - t_r, 300.0)
        if len(sel):
            f32 = np.float32
            cxf = cx.astype(f32)
            cyf = cy.astype(f32)
            hxf = hx.astype(f32)
            hyf = hy.astype(f32)
            wwf = ww.astype(f32)
            d2 = (cxf[:, None] - hxf[None, :]) ** 2 + (cyf[:, None] - hyf[None, :]) ** 2
            for c, mult in enumerate((0.08, 0.16, 0.30)):
                sig = mult * scale
                X[:, 32 + c] = (np.exp(d2 * f32(-0.5 / (sig * sig))) * wwf).sum(1)
            top = sel[np.argsort(-hw_all[sel])[:8]]
            tx = prep.hx[top].astype(f32)[None, :]
            ty = prep.hy[top].astype(f32)[None, :]
            d2t = (cxf[:, None] - tx) ** 2 + (cyf[:, None] - ty) ** 2
            sig = 0.25 * scale
            wt = hw_all[top].astype(f32)
            X[:, 35] = (np.exp(d2t * f32(-0.5 / (sig * sig))) * wt).sum(1) / max(float(wt.sum()), 1e-9)
            X[:, 36] = float(hw_all.max())
            X[:, 37] = np.log1p(len(sel))
        else:
            X[:, 32:38] = 0.0
    else:
        X[:, 32:38] = 0.0

    if target == "next":
        X[:, 38] = t_r / max(rk, 1.0)
    return X


# ------------------------------------------------------------- legal sets
def legal_mask(ctx, q, target="final"):
    cur = q["rings"][-1]
    r = cur["r"] - (0.0 if target == "final" else float(q["t"]["r"]))
    r = max(r, geom.cell_size(GRID) * 0.5)
    return np.hypot(ctx.cx - cur["x"], ctx.cy - cur["y"]) <= r


def legal_cells(ctx, q, target="final"):
    return np.nonzero(legal_mask(ctx, q, target))[0]


def positive_cell(ctx, t):
    return int(geom.cell_of(np.array([t["x"]]), np.array([t["y"]]), GRID)[0])


def snap_positive(ctx, legal, pos):
    if np.any(legal == pos):
        return pos
    d = np.hypot(ctx.cx[legal] - ctx.cx[pos], ctx.cy[legal] - ctx.cy[pos])
    return int(legal[int(np.argmin(d))])