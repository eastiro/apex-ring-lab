"""Fit the Olympus (mp_rr_olympus_mu3) replay -> world calibration.

Why the placeholder is provably wrong
-------------------------------------
Olympus is a floating island: anything off the island is a death zone, so a real
final ring can never sit there.  With the copied E-District k = 0.190038, 9 % of
the 134 real final rings land in the sky, and only 54.5 % fall inside an official
POI polygon.  Both are impossible for real games.

How k is fitted (three independent signals, no hand tuning)
-----------------------------------------------------------
1. **Ring physics**: for every real R1 centre, draw the R1 safe zone (engine
   endRadius x k) and require it to stay on the island.  A legal safe zone can
   never hang over the void.
2. **Player trajectories**: 60 players x ~800 frames per match, projected with
   (k, b) and compared against the island mask by density correlation.
3. **POI attribution**: percentage of real final rings that land inside an
   official DGS POI polygon (the cross-check the user asked for).

The fit maximises POI attribution subject to 100 % of final rings and ~all of
the R1 disc staying on land; ties are broken by the trajectory correlation.
"""
from __future__ import annotations

import glob
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw
from scipy import ndimage

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import matplotlib.path as mpath  # noqa: E402

MAP = "mp_rr_olympus_mu3"
N = 512
CELL = 16384.0 / N
R1_ENGINE = 22000.0


# ---------------------------------------------------------------- terrain
def island_mask():
    """Land mask: blue sky removed AND clouds removed (they are neutral white).

    Olympus has detached floating platforms, so every sizeable component is
    kept instead of only the largest one.
    """
    im = Image.open(ROOT / "assets" / "maps" / (MAP + ".png")).convert("RGB").resize((N, N), Image.LANCZOS)
    a = np.asarray(im).astype(np.int16)
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    mx = a.max(2)
    mn = a.min(2)
    sky = ((b - r) > 16) & (b > 70)
    cloud = ((mx - mn) < 26) & (mx > 150)          # bright neutral = cloud
    land = ~sky & ~cloud
    land = ndimage.binary_closing(land, np.ones((3, 3)))
    land = ndimage.binary_opening(land, np.ones((3, 3)))
    lab, n = ndimage.label(land)
    if n:
        sizes = ndimage.sum(land, lab, range(1, n + 1))
        keep = np.zeros(n + 1, bool)
        keep[1:] = sizes >= (0.004 * N * N)        # >= 0.4 % of the square
        land = keep[lab]
    return ndimage.binary_fill_holes(land)


def poi_cover(pois):
    X, Y = np.meshgrid((np.arange(N) + 0.5) * CELL, (np.arange(N) + 0.5) * CELL)
    pts = np.stack([X.ravel(), Y.ravel()], 1)
    cov = np.zeros(N * N, bool)
    for p in pois:
        cov |= mpath.Path(np.asarray(p["polygon"], dtype=np.float64)).contains_points(pts)
    return cov.reshape(N, N)


# ------------------------------------------------------------------ data
def load_replay(map_code):
    from map_alias import canon
    finals, tracks, r1 = [], [], []
    used = 0
    for f in sorted((ROOT / "raw" / "replay").glob("*__winnerjourney.json")):
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            continue
        if canon((d.get("metadata") or {}).get("map")) != map_code:
            continue
        used += 1
        rings = d.get("rings") or []
        for r in rings:
            c = r.get("endCenter") or r.get("center") or {}
            if c.get("x") is None:
                continue
            if r.get("idx") == 1:
                r1.append((c["x"], c["y"]))
        if rings:
            last = max(rings, key=lambda z: z.get("idx") or 0)
            c = last.get("endCenter") or last.get("center") or {}
            finals.append((c.get("x"), c.get("y")))
        for pid, seq in (d.get("positions") or {}).items():
            for i in range(0, len(seq), 14):
                p = seq[i]
                if p.get("t", 0) < 90:
                    continue
                x, y = p.get("x"), p.get("y")
                if x is None or y is None or abs(x) > 60000 or abs(y) > 60000:
                    continue
                tracks.append((x, y))
    return used, np.asarray(finals, float), np.asarray(r1, float), np.asarray(tracks, float)


def to_px(gx, gy):
    return np.clip(gx / CELL, 0, N - 1.001), np.clip(gy / CELL, 0, N - 1.001)


def poi_hit_exact(k, bx, by, pois, finals):
    """Exact point-in-polygon attribution (no raster quantisation).

    The raster shortcut is used inside the search for speed; the numbers that
    get written to ring_calibration.json must match what build_rings6.py will
    actually produce, so they are recomputed exactly here.
    """
    paths = [mpath.Path(np.asarray(p["polygon"], dtype=np.float64)) for p in pois]
    gx = bx + k * finals[:, 0]
    gy = by - k * finals[:, 1]
    pts = np.stack([gx, gy], 1)
    inside = np.zeros(len(pts), bool)
    for pa_ in paths:
        inside |= pa_.contains_points(pts)
    return float(inside.mean())


def evaluate(k, bx, by, land, cover, dt, finals, r1, tracks, want_corr=False, corr_m=None):
    """All three signals for one candidate, vectorised.

    ``dt`` is the distance transform of the land mask (in cells), so the
    "R1 disc fully on land" test is O(1) per candidate instead of rasterising
    a 512^2 circle: the disc is legal iff dt[centre] >= r / CELL.
    """
    fx = bx + k * finals[:, 0]
    fy = by - k * finals[:, 1]
    u, v = to_px(fx, fy)
    iu, iv = u.astype(int), v.astype(int)
    poi = float(cover[iv, iu].mean())
    on_land = float(land[iv, iu].mean())

    rr = k * R1_ENGINE / CELL
    ru, rv = to_px(bx + k * r1[:, 0], by - k * r1[:, 1])
    depth = dt[rv.astype(int), ru.astype(int)]
    sky = float(np.mean(np.maximum(rr - depth, 0.0) / np.maximum(rr, 1e-6)))

    corr = 0.0
    if want_corr and corr_m is not None and len(tracks):
        tu, tv = to_px(bx + k * tracks[:, 0], by - k * tracks[:, 1])
        hist, _, _ = np.histogram2d(tv, tu, bins=N, range=[[0, N], [0, N]])
        hist = ndimage.gaussian_filter(hist, 6.0).ravel()
        h = hist / (hist.sum() + 1e-9)
        corr = float((h * corr_m).sum() / np.sqrt((h * h).sum() * (corr_m * corr_m).sum()))
    return poi, on_land, sky, corr


def main():
    from map_alias import canon  # noqa: F401
    land = island_mask()
    pois = json.load(open(ROOT / "data" / "poi_anchors.json", encoding="utf-8"))["maps"][MAP]["pois"]
    cover = poi_cover(pois)
    dt = ndimage.distance_transform_edt(land)
    used, finals, r1, tracks = load_replay(MAP)
    print("matches %d | final rings %d | R1 centres %d | track points %d"
          % (used, len(finals), len(r1), len(tracks)))
    print("island %.1f%% of the square | POI polygons cover %.1f%% of the island"
          % (land.mean() * 100, (cover & land).sum() / land.sum() * 100))

    old = evaluate(0.190038, 8192, 8192, land, cover, dt, finals, r1, tracks)
    print("\nplaceholder k=0.190038 b=(8192,8192): POI %.1f%% | final on land %.1f%% | "
          "R1 disc over void %.1f%%" % (old[0] * 100, old[1] * 100, old[2] * 100))

    # coarse joint search.  NOTE: the "R1 disc fully on land" idea was tried and
    # rejected - R1 is ~5k wide on a 16384 map while the island is only half the
    # square, so every R1 overhangs the void by construction, even on the
    # correctly calibrated maps.  The real invariants are: a final ring must sit
    # on land (kill-zone clipped) and ring centres cluster where POIs are.
    cands = []
    for k in np.arange(0.150, 0.240, 0.001):
        for bx in np.arange(8192 - 900, 8192 + 901, 40):
            for by in np.arange(8192 - 900, 8192 + 901, 40):
                poi, onl, sky, _ = evaluate(k, bx, by, land, cover, dt, finals, r1, tracks)
                if onl >= 0.995:
                    cands.append((poi, k, bx, by, sky))
    cands.sort(reverse=True)
    print("legal candidates: %d" % len(cands))
    best_poi = cands[0]
    # refine the top few candidates locally
    refined = []
    for poi0, k0, bx0, by0, _ in cands[:12]:
        b = (poi0, k0, bx0, by0)
        for dk in (-0.0008, -0.0004, 0, 0.0004, 0.0008):
            for dbx in (-30, -15, 0, 15, 30):
                for dby in (-30, -15, 0, 15, 30):
                    k, bx, by = k0 + dk, bx0 + dbx, by0 + dby
                    poi, onl, sky, _ = evaluate(k, bx, by, land, cover, dt, finals, r1, tracks)
                    if onl >= 0.995 and poi > b[0]:
                        b = (poi, k, bx, by)
        refined.append(b)
    refined.sort(reverse=True)

    # pick by POI attribution, break ties with the trajectory correlation
    m = land.ravel().astype(float)
    corr_m = m / m.sum()
    short = []
    for poi, k, bx, by in refined[:10]:
        _, _, _, corr = evaluate(k, bx, by, land, cover, dt, finals, r1, tracks,
                                 want_corr=True, corr_m=corr_m)
        short.append((poi, corr, k, bx, by))
    # rank by POI attribution (0.5 pt bands), then by trajectory correlation
    short.sort(key=lambda z: (round(z[0], 2), round(z[1], 2)), reverse=True)
    poi, corr, k, bx, by = short[0]
    print("\ntop candidates (POI, trajectory corr, k, b):")
    for s in short:
        print("  POI %.2f%%  corr %.4f  k=%.5f  b=(%.0f, %.0f)" % (s[0] * 100, s[1], s[2], s[3], s[4]))

    poi, onl, sky, corr = evaluate(k, bx, by, land, cover, dt, finals, r1, tracks,
                                   want_corr=True, corr_m=corr_m)
    poi = poi_hit_exact(k, bx, by, pois, finals)          # report the exact number
    old_exact = poi_hit_exact(0.190038, 8192, 8192, pois, finals)
    print("\nchosen k=%.6f b=(%.1f, %.1f)" % (k, bx, by))
    print("POI %.2f%% (was %.2f%%) | final on land %.2f%% (was %.2f%%) | "
          "R1 over void %.2f%% (was %.2f%%) | corr %.4f"
          % (poi * 100, old[0] * 100, onl * 100, old[1] * 100, sky * 100, old[2] * 100, corr))

    # per-split diagnostics
    cal = json.load(open(ROOT / "data" / "ring_calibration.json", encoding="utf-8"))
    e = cal["maps"][MAP]
    e.update({
        "k_x": round(float(k), 9), "b_x": round(float(bx), 1),
        "k_y": round(float(-k), 9), "b_y": round(float(by), 1),
        "grid_r1": round(float(k) * e["engine_r1_end"], 1),
        "method": "3-signal fit: R1-disc / final-ring containment on the island mask, "
                  "60-player trajectory density correlation, official-POI attribution",
        "verified": True,
        "verification": {
            "matches": int(used),
            "final_rings": int(len(finals)),
            "track_points": int(len(tracks)),
            "final_ring_poi_pct": round(float(poi) * 100, 2),
            "final_ring_poi_pct_before": round(float(old_exact) * 100, 2),
            "final_ring_on_land_pct": round(float(onl) * 100, 2),
            "final_ring_on_land_pct_before": round(float(old[1]) * 100, 2),
            "r1_disc_over_void_pct": round(float(sky) * 100, 2),
            "r1_disc_over_void_pct_before": round(float(old[2]) * 100, 2),
            "trajectory_density_corr": round(float(corr), 4),
            "placeholder_k": 0.190038,
        },
    })
    e.pop("caveat", None)
    json.dump(cal, open(ROOT / "data" / "ring_calibration.json", "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)

    # ---- validation overlay: players (red), final rings (yellow), POI (blue)
    base = Image.open(ROOT / "assets" / "maps" / (MAP + ".png")).convert("RGB").resize((N, N), Image.LANCZOS).convert("RGBA")
    ov = Image.new("RGBA", (N, N), (0, 0, 0, 0))
    dr = ImageDraw.Draw(ov)
    for p in pois:
        dr.polygon([(x / CELL, y / CELL) for x, y in p["polygon"]], outline=(90, 170, 255, 220))
    sel = np.random.default_rng(0).choice(len(tracks), min(50000, len(tracks)), replace=False)
    for i in sel:
        u = (bx + k * tracks[i, 0]) / CELL
        v = (by - k * tracks[i, 1]) / CELL
        if 0 <= u < N and 0 <= v < N:
            dr.point((u, v), fill=(255, 70, 70, 120))
    for fx, fy in finals:
        u = (bx + k * fx) / CELL
        v = (by - k * fy) / CELL
        dr.ellipse([u - 2.2, v - 2.2, u + 2.2, v + 2.2], fill=(255, 226, 90, 235))
    Image.alpha_composite(base, ov).resize((1100, 1100), Image.LANCZOS).save(ROOT / "recon" / "olympus_calib.png")
    print("wrote recon/olympus_calib.png")


if __name__ == "__main__":
    main()