"""Deterministic rasterization of Apex minimaps + official POI polygons.

Builds an 80x80 static feature grid over the 16384x16384 Apex world coordinate
system.  The grid is meant to feed a downstream LightGBM spatial model.

Contract (fixed, do not change):
  G = 80, CELL = 16384 / 80 = 204.8
  cell centre = ((i + 0.5) * CELL, (j + 0.5) * CELL)   i = column (x), j = row (y)
  cell index  = j * G + i                              (row-major)

Artifacts:
  data/ml/rasters.npz   float32 / int16 feature grids
  data/ml/pois.json     POI polygons (+ shoelace area) copied from app/data.json
  recon/ml/rasters.png  3x4 contact sheet for human inspection

Usage:
  python scripts/ml/rasters.py            build everything
  python scripts/ml/rasters.py --check    verify the built artifacts

The module is self-contained and deterministic: no randomness, no network.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

# --------------------------------------------------------------------------- #
# Fixed geometry
# --------------------------------------------------------------------------- #
G = 80
WORLD = 16384.0
CELL = WORLD / G                     # 204.8
HIRES = 4096                         # source minimap is 4096x4096 RGBA
DOWN = 640                           # one-time downscale -> 8x8 px per cell
BLOCK = DOWN // G                    # 8

MAP_CODES = [
    "mp_rr_tropic_island_mu2",
    "mp_rr_district",
    "mp_rr_desertlands_hu",
    "mp_rr_olympus_mu3",
]

# Maps whose "outside the playable area" is NOT alpha-transparent.  Olympus
# floats in the sky: the whole 4096 PNG is opaque, so offmap has to be derived
# from colour (blue sky + neutral clouds) instead of the alpha channel.
SKY_VOID = {"mp_rr_olympus_mu3"}

# Feature names emitted per map (all float32 except poi_id = int16).
FEATURE_KEYS = [
    "lum", "lum_std", "sat", "val", "edge", "tex",
    "offmap", "water", "land",
    "poi_id", "poi_dcent", "poi_dedge", "island",
]

# --------------------------------------------------------------------------- #
# Paths (resolved relative to the repo root, i.e. .../apex-ring-lab)
# --------------------------------------------------------------------------- #
REPO_ROOT = Path(__file__).resolve().parents[2]
DATA_JSON = REPO_ROOT / "app" / "data.json"
MAPS_DIR = REPO_ROOT / "assets" / "maps"
OUT_NPZ = REPO_ROOT / "data" / "ml" / "rasters.npz"
OUT_POIS = REPO_ROOT / "data" / "ml" / "pois.json"
OUT_PNG = REPO_ROOT / "recon" / "ml" / "rasters.png"


# --------------------------------------------------------------------------- #
# Small numeric helpers (numpy only)
# --------------------------------------------------------------------------- #
def block_mean(a: np.ndarray) -> np.ndarray:
    """Mean of each BLOCK x BLOCK block -> (G, G).  Requires shape (DOWN, DOWN)."""
    return a.reshape(G, BLOCK, G, BLOCK).mean(axis=(1, 3))


def luminance(rgb: np.ndarray) -> np.ndarray:
    """ITU-R 601 luma of an (...,3) RGB array in 0..255 -> 0..1 float."""
    return (0.299 * rgb[..., 0] + 0.587 * rgb[..., 1] + 0.114 * rgb[..., 2]) / 255.0


def sobel_magnitude(lum01: np.ndarray) -> np.ndarray:
    """Sobel gradient magnitude of a 0..1 luminance image, normalised to 0..1-ish.

    A full 0->1 step yields a Sobel response of 4.0, so dividing by 4.0 maps a
    unit step edge to 1.0.  Result is clipped to [0, 1].
    """
    p = np.pad(lum01, 1, mode="edge")
    gx = (
        p[:-2, 2] + 2.0 * p[1:-1, 2] + p[2:, 2]
        - (p[:-2, 0] + 2.0 * p[1:-1, 0] + p[2:, 0])
    )
    gy = (
        p[2:, :-2] + 2.0 * p[2:, 1:-1] + p[2:, 2]
        - (p[:-2, :-2] + 2.0 * p[:-2, 1:-1] + p[:-2, 2])
    )
    mag = np.sqrt(gx * gx + gy * gy) / 4.0
    return np.clip(mag, 0.0, 1.0)


def box3_mean(lum01: np.ndarray) -> np.ndarray:
    """3x3 box mean of a 0..1 image (edge padded)."""
    p = np.pad(lum01, 1, mode="edge")
    return (
        p[:-2, :-2] + p[:-2, 1:-1] + p[:-2, 2:]
        + p[1:-1, :-2] + p[1:-1, 1:-1] + p[1:-1, 2:]
        + p[2:, :-2] + p[2:, 1:-1] + p[2:, 2:]
    ) / 9.0


def texture(lum01: np.ndarray) -> np.ndarray:
    """Local absolute deviation from the 3x3 box mean."""
    return np.abs(lum01 - box3_mean(lum01))


# --------------------------------------------------------------------------- #
# Water / land classification
# --------------------------------------------------------------------------- #
# Calibrated by sampling real pixels (Storm Point ocean, E-District night city,
# World's Edge lava/rock).  Apex water is a *teal* blue: green is clearly above
# red and blue above green.  Both (b-r) and (g-r) must exceed 12 so that the
# pure-blue night-sky / dark-rooftop tint of E-District (g ~= r, hue ~235 deg)
# and the very dark blue of World's Edge is not mistaken for water.
WATER_DR = 12.0        # blue must exceed red
WATER_DG = 12.0        # green must exceed red (teal, not pure blue)
WATER_BMIN = 45.0      # blue channel floor
WATER_VMIN = 0.20      # reject near-black pixels
WATER_SMIN = 0.25
WATER_SMAX = 0.80
LAND_VMIN = 28.0 / 255.0   # V threshold for "land"


def sky_void(rgb: np.ndarray, opaque: np.ndarray):
    """Void mask for floating maps: blue sky plus neutral white clouds."""
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    mx = rgb.max(2)
    mn = rgb.min(2)
    sky = opaque & ((b - r) > 16) & (b > 70)
    cloud = opaque & ((mx - mn) < 26) & (mx > 150)
    void = sky | cloud
    # close small holes (antennae / thin catwalks over the void) then drop
    # specks so a few stray pixels do not mark a whole cell as off-map
    try:
        from scipy import ndimage
    except ImportError:          # rasters must stay numpy+PIL only
        return void
    v = ndimage.binary_closing(void, np.ones((3, 3)))
    lab, n = ndimage.label(v)
    if n:
        sizes = ndimage.sum(v, lab, range(1, n + 1))
        keep = np.zeros(n + 1, bool)
        keep[1:] = sizes >= 40
        v = keep[lab]
    return v


def classify(rgb: np.ndarray, S: np.ndarray, V: np.ndarray, opaque: np.ndarray):
    """Return (water, land) boolean masks over the 640x640 image."""
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    water = (
        opaque
        & ((b - r) > WATER_DR)
        & ((g - r) > WATER_DG)
        & (b > WATER_BMIN)
        & (V > WATER_VMIN)
        & (S > WATER_SMIN)
        & (S < WATER_SMAX)
    )
    land = opaque & (~water) & (V > LAND_VMIN)
    return water, land


# --------------------------------------------------------------------------- #
# Geometry helpers for POIs
# --------------------------------------------------------------------------- #
def polygon_area(poly) -> float:
    """Shoelace area (absolute) of a polygon given as [[x, y], ...]."""
    p = np.asarray(poly, dtype=np.float64)
    if p.shape[0] < 3:
        return 0.0
    x, y = p[:, 0], p[:, 1]
    return float(0.5 * abs(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1))))


def points_in_polygon(cx: np.ndarray, cy: np.ndarray, poly) -> np.ndarray:
    """Vectorised even-odd point-in-polygon test for arrays of points."""
    p = np.asarray(poly, dtype=np.float64)
    n = p.shape[0]
    inside = np.zeros(cx.shape, dtype=bool)
    for k in range(n):
        x1, y1 = p[k]
        x2, y2 = p[(k + 1) % n]
        cond = (y1 > cy) != (y2 > cy)
        dy = y2 - y1
        with np.errstate(divide="ignore", invalid="ignore"):
            x_int = (x2 - x1) * (cy - y1) / dy + x1
        inside ^= cond & (cx < x_int)
    return inside


def point_segment_distance(cx, cy, x1, y1, x2, y2) -> np.ndarray:
    """Distance from each (cx, cy) point to segment (x1,y1)-(x2,y2)."""
    dx, dy = x2 - x1, y2 - y1
    l2 = dx * dx + dy * dy
    if l2 == 0.0:
        return np.hypot(cx - x1, cy - y1)
    t = ((cx - x1) * dx + (cy - y1) * dy) / l2
    t = np.clip(t, 0.0, 1.0)
    px = x1 + t * dx
    py = y1 + t * dy
    return np.hypot(cx - px, cy - py)


def cell_centres():
    """Return (CX, CY) meshgrids of cell-centre world coords (G, G)."""
    ii = np.arange(G, dtype=np.float64)
    jj = np.arange(G, dtype=np.float64)
    xs = (ii + 0.5) * CELL
    ys = (jj + 0.5) * CELL
    CX = np.broadcast_to(xs[None, :], (G, G)).copy()
    CY = np.broadcast_to(ys[:, None], (G, G)).copy()
    return CX, CY


# --------------------------------------------------------------------------- #
# Data loading
# --------------------------------------------------------------------------- #
def load_app_maps() -> dict:
    """POI polygons for every map we rasterise.

    app/data.json only carries the maps currently in app scope; poi_anchors.json
    carries all of them.  Merge with the anchors winning on missing keys so the
    raster step never depends on how wide the app scope happens to be.
    """
    with open(DATA_JSON, "r", encoding="utf-8") as fh:
        data = json.load(fh)
    maps = dict(data["maps"])
    anchors_path = REPO_ROOT / "data" / "poi_anchors.json"
    if anchors_path.exists():
        anchors = json.load(open(anchors_path, encoding="utf-8"))["maps"]
        for code, m in anchors.items():
            maps.setdefault(code, {"name_en": m.get("name_en", code),
                                   "name_zh": m.get("name_zh", code),
                                   "pois": m["pois"]})
            maps[code].setdefault("pois", m["pois"])
    return maps


def load_downscaled(code: str) -> np.ndarray:
    """Load assets/maps/<code>.png, downscale once to 640x640, return float32 RGBA."""
    path = MAPS_DIR / f"{code}.png"
    im = Image.open(path).convert("RGBA")
    if im.size != (HIRES, HIRES):
        im = im.resize((HIRES, HIRES), Image.LANCZOS)
    im = im.resize((DOWN, DOWN), Image.LANCZOS)
    return np.asarray(im).astype(np.float32)


# --------------------------------------------------------------------------- #
# Per-map feature build
# --------------------------------------------------------------------------- #
def build_map_features(code: str, pois: list, CX: np.ndarray, CY: np.ndarray) -> dict:
    rgba = load_downscaled(code)
    rgb = rgba[..., :3]
    alpha = rgba[..., 3]

    # HSV from PIL (S, V in 0..1).
    hsv = np.asarray(
        Image.fromarray(rgba.astype(np.uint8)).convert("HSV"), dtype=np.float32
    )
    S = hsv[..., 1] / 255.0
    V = hsv[..., 2] / 255.0

    opaque = alpha >= 128.0
    offmap_px = alpha < 128.0
    if code in SKY_VOID:
        # the alpha channel is fully opaque on these maps: the void is the sky
        offmap_px = sky_void(rgb, opaque)
        opaque = opaque & ~offmap_px

    lum01 = luminance(rgb)
    edge01 = sobel_magnitude(lum01)
    tex01 = texture(lum01)

    water_px, land_px = classify(rgb, S, V, opaque)

    # Per-cell sums / counts.
    lum_mean = block_mean(lum01)
    lum_sq = block_mean(lum01 * lum01)
    lum_std = np.sqrt(np.maximum(lum_sq - lum_mean * lum_mean, 0.0))

    sat_cell = block_mean(S)
    val_cell = block_mean(V)
    edge_cell = block_mean(edge01)
    tex_cell = block_mean(tex01)
    offmap_cell = block_mean(offmap_px.astype(np.float32))

    # water / land as fractions of the whole cell (same denominator as offmap),
    # so offmap + water + land + other == 1 and offmap+water+land <= 1 always.
    water_cell = np.clip(block_mean(water_px.astype(np.float32)), 0.0, 1.0)
    land_cell = np.clip(block_mean(land_px.astype(np.float32)), 0.0, 1.0)

    island_cell = 1.0 - offmap_cell

    # ---- POI rasters ----------------------------------------------------- #
    poi_id = np.full((G, G), -1, dtype=np.int16)
    best_metric = np.full((G, G), np.inf, dtype=np.float64)
    poi_dcent = np.full((G, G), np.inf, dtype=np.float64)
    poi_dedge = np.full((G, G), np.inf, dtype=np.float64)

    for p in pois:
        poly = p.get("polygon")
        cx0 = float(p["x"])
        cy0 = float(p["y"])
        pid = int(p["id"])

        # nearest POI centroid (over all POIs, regardless of polygon)
        dcent = np.hypot(CX - cx0, CY - cy0)
        np.minimum(poi_dcent, dcent, out=poi_dcent)

        if not poly:
            continue

        # nearest polygon boundary segment over all edges of all polygons
        poly_arr = np.asarray(poly, dtype=np.float64)
        n = poly_arr.shape[0]
        for k in range(n):
            x1, y1 = poly_arr[k]
            x2, y2 = poly_arr[(k + 1) % n]
            dseg = point_segment_distance(CX, CY, x1, y1, x2, y2)
            np.minimum(poi_dedge, dseg, out=poi_dedge)

        # containment -> poi_id; ties broken by nearest centroid of the polygon
        inside = points_in_polygon(CX, CY, poly)
        upd = inside & (dcent < best_metric)
        best_metric[upd] = dcent[upd]
        poi_id[upd] = pid

    # Any cell never reaching a polygon keeps poi_dedge = inf?  Every cell is
    # within finite distance of some edge as long as polygons exist; guard anyway.
    poi_dedge = np.where(np.isfinite(poi_dedge), poi_dedge, 0.0)

    return {
        "lum": lum_mean.astype(np.float32),
        "lum_std": lum_std.astype(np.float32),
        "sat": sat_cell.astype(np.float32),
        "val": val_cell.astype(np.float32),
        "edge": edge_cell.astype(np.float32),
        "tex": tex_cell.astype(np.float32),
        "offmap": offmap_cell.astype(np.float32),
        "water": water_cell.astype(np.float32),
        "land": land_cell.astype(np.float32),
        "poi_id": poi_id.astype(np.int16),
        "poi_dcent": poi_dcent.astype(np.float32),
        "poi_dedge": poi_dedge.astype(np.float32),
        "island": island_cell.astype(np.float32),
    }


# --------------------------------------------------------------------------- #
# POI json
# --------------------------------------------------------------------------- #
def build_pois_json(app_maps: dict) -> dict:
    out = {}
    for code in MAP_CODES:
        m = app_maps[code]
        pois = []
        for p in m["pois"]:
            poly = p.get("polygon") or []
            pois.append(
                {
                    "id": int(p["id"]),
                    "name": p["name"],
                    "name_zh": p.get("name_zh", ""),
                    "x": float(p["x"]),
                    "y": float(p["y"]),
                    "polygon": [[float(a), float(b)] for a, b in poly],
                    "area": polygon_area(poly) if poly else 0.0,
                }
            )
        out[code] = {
            "name_en": m.get("name_en", ""),
            "name_zh": m.get("name_zh", ""),
            "pois": pois,
        }
    return out


# --------------------------------------------------------------------------- #
# Contact sheet
# --------------------------------------------------------------------------- #
def _font(size: int):
    for name in ("arial.ttf", "segoeui.ttf", "DejaVuSans.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default()


def _heat(t: np.ndarray) -> np.ndarray:
    """Simple dark-blue -> cyan -> green -> yellow -> red heat ramp for t in 0..1."""
    stops = np.array(
        [
            [24, 24, 96],
            [0, 140, 220],
            [0, 210, 180],
            [235, 220, 0],
            [220, 40, 20],
        ],
        dtype=np.float64,
    )
    t = np.clip(t, 0.0, 1.0)
    x = t * (len(stops) - 1)
    idx = np.clip(np.floor(x).astype(int), 0, len(stops) - 2)
    f = (x - idx)[..., None]
    rgb = stops[idx] * (1.0 - f) + stops[idx + 1] * f
    return rgb.astype(np.uint8)


def _panel_gray(a: np.ndarray) -> np.ndarray:
    return (np.clip(a, 0.0, 1.0) * 255.0).astype(np.uint8)


def build_contact_sheet(feats: dict) -> Image.Image:
    margin_x = 24
    header_h = 56
    row_label_h = 40
    panel = DOWN  # 640

    width = margin_x * 2 + 4 * panel
    height = header_h + len(MAP_CODES) * (row_label_h + panel) + margin_x
    canvas = Image.new("RGB", (width, height), (12, 12, 14))
    draw = ImageDraw.Draw(canvas)
    f_title = _font(26)
    f_row = _font(26)
    f_small = _font(18)

    col_titles = [
        "lum (mean luminance)",
        "R=offmap  G=land  B=water",
        "edge (Sobel, rank-equalised)",
        "poi_dedge (world units, heat)",
    ]
    for c, title in enumerate(col_titles):
        x = margin_x + c * panel + 8
        draw.text((x, 12), title, fill=(230, 230, 235), font=f_title)

    # global vmax for poi_dedge so rows are comparable
    vmax = max(
        float(np.max(feats[code]["poi_dedge"])) for code in MAP_CODES
    )
    if vmax <= 0:
        vmax = 1.0

    for r, code in enumerate(MAP_CODES):
        f = feats[code]
        y0 = header_h + r * (row_label_h + panel) + row_label_h
        # row label
        draw.text(
            (margin_x, y0 - row_label_h + 4),
            f"{code}",
            fill=(255, 235, 150),
            font=f_row,
        )

        # panel 1: lum
        p1 = Image.fromarray(_panel_gray(f["lum"]), "L").resize(
            (panel, panel), Image.NEAREST
        ).convert("RGB")
        # panel 2: RGB offmap/land/water
        rgb2 = np.stack(
            [f["offmap"], f["land"], f["water"]], axis=-1
        )
        p2 = Image.fromarray((np.clip(rgb2, 0, 1) * 255).astype(np.uint8)).resize(
            (panel, panel), Image.NEAREST
        )
        # panel 3: edge -- rank-equalised for readability (display only; the
        # stored feature keeps its raw Sobel values).  Raw edge magnitude is very
        # map-dependent (rocky Storm Point sits high everywhere), so a plain
        # stretch washes out structure; ranking shows relative texture clearly.
        e = f["edge"]
        flat = e.reshape(-1)
        order = np.argsort(flat, kind="stable")
        ranks = np.empty(flat.size, dtype=np.float64)
        ranks[order] = np.arange(flat.size, dtype=np.float64)
        t = (ranks / max(flat.size - 1, 1)).reshape(e.shape)
        p3 = Image.fromarray(_panel_gray(t), "L").resize(
            (panel, panel), Image.NEAREST
        ).convert("RGB")
        # panel 4: poi_dedge heat (sqrt for contrast)
        t = np.sqrt(np.clip(f["poi_dedge"] / vmax, 0.0, 1.0))
        p4 = Image.fromarray(_heat(t)).resize((panel, panel), Image.NEAREST)

        for c, pim in enumerate((p1, p2, p3, p4)):
            canvas.paste(pim, (margin_x + c * panel, y0))

    draw.text(
        (margin_x, height - margin_x + 2),
        f"cell = {CELL:g} world units, grid {G}x{G}, poi_dedge vmax = {vmax:.0f} world units",
        fill=(170, 170, 175),
        font=f_small,
    )
    return canvas


# --------------------------------------------------------------------------- #
# Build command
# --------------------------------------------------------------------------- #
def cmd_build() -> None:
    app_maps = load_app_maps()
    OUT_NPZ.parent.mkdir(parents=True, exist_ok=True)
    OUT_PNG.parent.mkdir(parents=True, exist_ok=True)

    CX, CY = cell_centres()
    cells_x = CX.reshape(-1).astype(np.float32)   # j*G + i
    cells_y = CY.reshape(-1).astype(np.float32)

    feats = {}
    save = {
        "cells_x": cells_x,
        "cells_y": cells_y,
        "cell_size": np.float32(CELL),
    }
    for code in MAP_CODES:
        f = build_map_features(code, app_maps[code]["pois"], CX, CY)
        feats[code] = f
        for k in FEATURE_KEYS:
            save[f"{code}/{k}"] = f[k]

    np.savez_compressed(OUT_NPZ, **save)

    pois_json = build_pois_json(app_maps)
    with open(OUT_POIS, "w", encoding="utf-8") as fh:
        json.dump(pois_json, fh, ensure_ascii=False, indent=1)

    sheet = build_contact_sheet(feats)
    sheet.save(OUT_PNG)

    # ---- per-map stats ---------------------------------------------------- #
    print(f"grid {G}x{G}, cell={CELL:g} world units -> {OUT_NPZ}")
    hdr = (
        f"{'map':28s} {'offmap%':>8s} {'water%':>7s} {'land%':>7s} "
        f"{'poi_cells':>9s} {'dedge_min':>9s} {'dedge_med':>9s} {'dedge_max':>9s}"
    )
    print(hdr)
    print("-" * len(hdr))
    for code in MAP_CODES:
        f = feats[code]
        npoi_cells = int((f["poi_id"] >= 0).sum())
        d = f["poi_dedge"].astype(np.float64)
        print(
            f"{code:28s} {float(f['offmap'].mean()) * 100:8.2f} "
            f"{float(f['water'].mean()) * 100:7.2f} "
            f"{float(f['land'].mean()) * 100:7.2f} "
            f"{npoi_cells:9d} {float(d.min()):9.1f} "
            f"{float(np.median(d)):9.1f} {float(d.max()):9.1f}"
        )
    print(f"\nwrote {OUT_POIS}")
    print(f"wrote {OUT_PNG}")


# --------------------------------------------------------------------------- #
# Check command
# --------------------------------------------------------------------------- #
def cmd_check() -> int:
    errors = []

    def chk(cond, msg):
        if not cond:
            errors.append(msg)

    # files exist
    for p in (OUT_NPZ, OUT_POIS, OUT_PNG):
        chk(p.exists(), f"missing artifact: {p}")
    if errors:
        for e in errors:
            print("FAIL:", e)
        return 1

    npz = np.load(OUT_NPZ)
    keys = set(npz.files)

    # ---- shared arrays ---------------------------------------------------- #
    chk("cells_x" in keys, "npz missing cells_x")
    chk("cells_y" in keys, "npz missing cells_y")
    chk("cell_size" in keys, "npz missing cell_size")
    cells_x = npz["cells_x"]
    cells_y = npz["cells_y"]
    cell_size = npz["cell_size"]
    chk(cells_x.shape == (G * G,), f"cells_x shape {cells_x.shape}")
    chk(cells_y.shape == (G * G,), f"cells_y shape {cells_y.shape}")
    chk(cells_x.dtype == np.float32, f"cells_x dtype {cells_x.dtype}")
    chk(cells_y.dtype == np.float32, f"cells_y dtype {cells_y.dtype}")
    chk(cell_size.shape == (), f"cell_size shape {cell_size.shape}")
    chk(float(cell_size) == np.float32(CELL), f"cell_size value {float(cell_size)}")

    # cells_x must equal (i+0.5)*CELL with i = index % G
    idx = np.arange(G * G)
    i_col = idx % G
    j_row = idx // G
    exp_x = ((i_col + 0.5) * CELL).astype(np.float32)
    exp_y = ((j_row + 0.5) * CELL).astype(np.float32)
    chk(np.allclose(cells_x, exp_x, atol=1e-3), "cells_x does not match (i+0.5)*CELL")
    chk(np.allclose(cells_y, exp_y, atol=1e-3), "cells_y does not match (j+0.5)*CELL")

    # ---- expected key set ------------------------------------------------- #
    expected = {"cells_x", "cells_y", "cell_size"}
    for code in MAP_CODES:
        for k in FEATURE_KEYS:
            expected.add(f"{code}/{k}")
    chk(keys == expected, f"npz key mismatch: extra={sorted(keys - expected)} missing={sorted(expected - keys)}")

    # ---- per-map arrays --------------------------------------------------- #
    pois_json = json.load(open(OUT_POIS, "r", encoding="utf-8"))
    for code in MAP_CODES:
        for k in FEATURE_KEYS:
            key = f"{code}/{k}"
            if key not in keys:
                continue
            a = npz[key]
            chk(a.shape == (G, G), f"{key} shape {a.shape}")
            if k == "poi_id":
                chk(a.dtype == np.int16, f"{key} dtype {a.dtype}")
            else:
                chk(a.dtype == np.float32, f"{key} dtype {a.dtype}")

        # fraction constraints
        offmap = npz[f"{code}/offmap"]
        water = npz[f"{code}/water"]
        land = npz[f"{code}/land"]
        for name, a in (("offmap", offmap), ("water", water), ("land", land)):
            chk(float(a.min()) >= -1e-6, f"{code}/{name} has negative values")
            chk(float(a.max()) <= 1.0 + 1e-6, f"{code}/{name} exceeds 1")
        s = offmap + water + land
        chk(bool(np.all(s <= 1.0 + 1e-3)), f"{code}: offmap+water+land > 1.001 (max {float(s.max()):.4f})")
        island = npz[f"{code}/island"]
        chk(np.allclose(island, 1.0 - offmap, atol=1e-6), f"{code}: island != 1-offmap")

        # every POI with a polygon has >= 1 cell
        ids = npz[f"{code}/poi_id"]
        present = set(int(v) for v in np.unique(ids) if v >= 0)
        for p in pois_json[code]["pois"]:
            if p.get("polygon"):
                chk(p["id"] in present, f"{code}: POI {p['id']} ({p['name']}) has no cell")

    if errors:
        for e in errors:
            print("FAIL:", e)
        return 1
    print("CHECK OK: artifacts present, shapes/dtypes valid, fractions bounded,")
    print("           every polygon POI has >= 1 cell, cells_x/cells_y match (i+0.5)*CELL.")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Rasterize Apex minimaps + POI polygons.")
    ap.add_argument("--check", action="store_true", help="verify built artifacts")
    args = ap.parse_args(argv)
    if args.check:
        return cmd_check()
    cmd_build()
    return 0


if __name__ == "__main__":
    sys.exit(main())
