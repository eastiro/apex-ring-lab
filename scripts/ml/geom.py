"""Geometry for the 16384 x 16384 Apex world grid.

Everything here is resolution agnostic: a "grid" is only the number of cells
per side, and all arrays are (G, G) in row-major order with index ``j*G + i``
where ``i`` is the world x axis and ``j`` the world y axis (y grows *down*,
exactly like the game minimap and like the canvas in app/).
"""
from __future__ import annotations

import numpy as np

WORLD = 16384.0

# 9-way "target board": 1 core disc + 8 45-degree annulus sectors, clockwise
# from north.  ``az`` is the mathematical azimuth with y flipped (north = +y).
SECTORS = ["core", "N", "NE", "E", "SE", "S", "SW", "W", "NW"]
SECTOR_ZH = {
    "core": "核心区",
    "N": "北", "NE": "东北", "E": "东", "SE": "东南",
    "S": "南", "SW": "西南", "W": "西", "NW": "西北",
}
QUADRANTS = ["NE", "SE", "SW", "NW"]
QUADRANT_ZH = {"NE": "东北", "SE": "东南", "SW": "西南", "NW": "西北"}

CORE_FRAC = 0.42


def cell_size(grid: int) -> float:
    return WORLD / grid


def cell_centres(grid: int):
    """1-D arrays of the world coordinates of every cell centre."""
    c = cell_size(grid)
    idx = (np.arange(grid, dtype=np.float64) + 0.5) * c
    xx, yy = np.meshgrid(idx, idx)          # (G, G); xx varies along x
    return xx.ravel(), yy.ravel()           # index j*G + i


def cell_of(x: np.ndarray, y: np.ndarray, grid: int) -> np.ndarray:
    c = cell_size(grid)
    i = np.clip((np.asarray(x) / c).astype(np.int64), 0, grid - 1)
    j = np.clip((np.asarray(y) / c).astype(np.int64), 0, grid - 1)
    return j * grid + i


# ------------------------------------------------------------------ sectors
def sector_index(dx: np.ndarray, dy: np.ndarray, r: float) -> np.ndarray:
    """0..8, matching ``SECTORS``.  ``dx, dy`` are offsets from the centre."""
    dx = np.asarray(dx, dtype=np.float64)
    dy = np.asarray(dy, dtype=np.float64)
    d = np.hypot(dx, dy)
    out = np.full(dx.shape, -1, dtype=np.int64)
    inside = d <= r + 1e-9
    core = inside & (d <= CORE_FRAC * r)
    out[core] = 0
    ring = inside & ~core
    az = np.degrees(np.arctan2(-dy, dx))     # 0 = east, 90 = north
    # clockwise-from-north angle, then 45-degree bins centred on the compass
    cw = (90.0 - az) % 360.0
    k = (np.floor((cw + 22.5) / 45.0)).astype(np.int64) % 8
    out[ring] = 1 + k[ring]                  # 1 = N, 2 = NE, ... 8 = NW
    return out


def sector_masks(dx, dy, r):
    si = sector_index(dx, dy, r)
    return [si == k for k in range(9)]


def quadrant_index(dx, dy) -> np.ndarray:
    dx = np.asarray(dx); dy = np.asarray(dy)
    # NE: x>0, y<0 ; SE: x>0, y>0 ; SW: x<0, y>0 ; NW: x<0, y<0
    east = dx >= 0
    north = dy < 0
    return np.where(east & north, 0,
           np.where(east & ~north, 1,
           np.where(~east & ~north, 2, 3)))


def quadrant_masks(dx, dy):
    qi = quadrant_index(dx, dy)
    return [qi == k for k in range(4)]


# ---------------------------------------------------------------------- POI
def point_in_polygon(px, py, poly) -> np.ndarray:
    """Vectorised ray casting; ``poly`` is [[x, y], ...] in world coords."""
    px = np.asarray(px, dtype=np.float64)
    py = np.asarray(py, dtype=np.float64)
    poly = np.asarray(poly, dtype=np.float64)
    inside = np.zeros(px.shape, dtype=bool)
    x1, y1 = poly[:, 0], poly[:, 1]
    x2, y2 = np.roll(x1, -1), np.roll(y1, -1)
    for ax, ay, bx, by in zip(x1, y1, x2, y2):
        crosses = (ay > py) != (by > py)
        with np.errstate(divide="ignore", invalid="ignore"):
            xint = (bx - ax) * (py - ay) / (by - ay + 1e-12) + ax
        inside ^= crosses & (px < xint)
    return inside


def polygon_area(poly) -> float:
    p = np.asarray(poly, dtype=np.float64)
    x, y = p[:, 0], p[:, 1]
    return float(abs(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1))) / 2.0)


def poi_raster(pois, cx, cy):
    """Cell -> poi index (-1 outside).  Overlaps resolved by nearest centroid."""
    best_d = np.full(cx.shape, np.inf)
    out = np.full(cx.shape, -1, dtype=np.int16)
    for k, p in enumerate(pois):
        m = point_in_polygon(cx, cy, p["polygon"])
        if not m.any():
            continue
        d = np.hypot(cx - p["x"], cy - p["y"])
        better = m & (d < best_d)
        out[better] = k
        best_d[better] = d[better]
    return out


def poi_dist_to_edges(pois, cx, cy):
    """Distance (world units) from each cell centre to the nearest POI edge."""
    best = np.full(cx.shape, np.inf)
    for p in pois:
        poly = np.asarray(p["polygon"], dtype=np.float64)
        a = poly
        b = np.roll(poly, -1, axis=0)
        # segment distance, vectorised over cells
        ab = b - a
        L2 = (ab ** 2).sum(1)
        for k in range(len(a)):
            ax, ay = a[k]
            dx, dy = ab[k]
            if L2[k] <= 0:
                continue
            t = ((cx - ax) * dx + (cy - ay) * dy) / L2[k]
            t = np.clip(t, 0.0, 1.0)
            px = ax + t * dx - cx
            py = ay + t * dy - cy
            d = px * px + py * py
            np.minimum(best, d, out=best)
    return np.sqrt(best)


# ----------------------------------------------------------------- contours
_MS_EDGES = {
    0: (), 1: ((3, 0),), 2: ((0, 1),), 3: ((3, 1),),
    4: ((1, 2),), 5: ((3, 0), (1, 2)), 6: ((0, 2),), 7: ((3, 2),),
    8: ((2, 3),), 9: ((2, 0),), 10: ((0, 1), (2, 3)), 11: ((2, 1),),
    12: ((1, 3),), 13: ((1, 0),), 14: ((0, 3),), 15: (),
}


def marching_squares(Z: np.ndarray, level: float, min_len: int = 6):
    """Iso-contours of a (G, G) field at ``level`` (vectorised case table).

    Returns a list of closed rings ``(n, 2)`` in *lattice* coordinates
    (cell index space, +0.5 offset when converting to world).
    """
    Z = np.asarray(Z, dtype=np.float64)
    a = Z[:-1, :-1]; b = Z[:-1, 1:]; c = Z[1:, 1:]; d = Z[1:, :-1]
    idx = ((a > level).astype(np.uint8) | ((b > level).astype(np.uint8) << 1)
           | ((c > level).astype(np.uint8) << 2) | ((d > level).astype(np.uint8) << 3))
    tt = lambda p, q: np.where(np.abs(q - p) > 1e-12, (level - p) / np.where(np.abs(q - p) > 1e-12, q - p, 1.0), 0.5)
    segs = []
    for case, edges in _MS_EDGES.items():
        if not edges:
            continue
        js, iss = np.nonzero(idx == case)
        if len(js) == 0:
            continue
        aa = a[js, iss]; bb = b[js, iss]; cc = c[js, iss]; dd = d[js, iss]
        fi = iss.astype(np.float64); fj = js.astype(np.float64)
        pts = {
            0: np.stack([fi + tt(aa, bb), fj], 1),
            1: np.stack([fi + 1.0, fj + tt(bb, cc)], 1),
            2: np.stack([fi + tt(dd, cc), fj + 1.0], 1),
            3: np.stack([fi, fj + tt(aa, dd)], 1),
        }
        for e1, e2 in edges:
            segs.extend(zip(pts[e1].tolist(), pts[e2].tolist()))
    if not segs:
        return []
    key = lambda p: (round(p[0], 4), round(p[1], 4))
    adj = {}
    for s in segs:
        k1, k2 = key(s[0]), key(s[1])
        if k1 == k2:
            continue
        adj.setdefault(k1, []).append(k2)
        adj.setdefault(k2, []).append(k1)
    rings = []
    seen = set()
    for s in segs:
        k1 = key(s[0])
        if k1 in seen:
            continue
        ring = [s[0]]
        prev = k1
        cur = s[1]
        for _ in range(len(segs) + 2):
            seen.add(prev)
            if key(cur) == key(ring[0]):
                ring.append(ring[0])
                break
            ring.append(cur)
            nxts = [n for n in adj.get(key(cur), []) if n != prev]
            if not nxts:
                break
            prev, cur = key(cur), nxts[0]
        if len(ring) >= min_len:
            rings.append(np.asarray(ring, dtype=np.float64))
    return rings


def rings_to_world(rings, grid: int):
    c = cell_size(grid)
    return [(r + 0.5) * c for r in rings]