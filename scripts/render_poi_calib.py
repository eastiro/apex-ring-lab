"""Render POI calibration sheets: labels + polygons on the real map, for eyeball check."""
import json, sys
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

sys.stdout.reconfigure(encoding="utf-8")
ROOT = Path(__file__).resolve().parent.parent
POI = json.loads((ROOT / "data" / "poi_anchors.json").read_text(encoding="utf-8"))
outdir = ROOT / "reports" / "img"
outdir.mkdir(parents=True, exist_ok=True)

SIZE = 2048            # render size
SCALE = SIZE / 16384.0

def font(size):
    for p in ["C:/Windows/Fonts/msyh.ttc", "C:/Windows/Fonts/msyhbd.ttc",
              "C:/Windows/Fonts/segoeui.ttf", "C:/Windows/Fonts/arial.ttf"]:
        try:
            return ImageFont.truetype(p, size)
        except Exception:
            continue
    return ImageFont.load_default()

def rects_overlap(a, b, pad=3):
    return not (a[2] + pad < b[0] or b[2] + pad < a[0] or a[3] + pad < b[1] or b[3] + pad < a[1])

for code, meta in POI["maps"].items():
    src = ROOT / "assets" / "maps" / f"{code}.png"
    im = Image.open(src).convert("RGB").resize((SIZE, SIZE), Image.LANCZOS)
    # dim slightly so overlays read
    im = Image.blend(im, Image.new("RGB", im.size, (8, 10, 14)), 0.30)
    dr = ImageDraw.Draw(im)
    f_name = font(23)
    f_zh = font(19)

    placed = []
    for poi in meta["pois"]:
        pts = [(p[0] * SCALE, p[1] * SCALE) for p in poi["polygon"]]
        dr.polygon(pts, outline=(255, 120, 60), width=2)
        cx, cy = poi["x"] * SCALE, poi["y"] * SCALE
        # try to place label at several offsets, pick first that does not collide
        tw = dr.textbbox((0, 0), poi["name"], font=f_name)
        zh = poi["name_zh"]
        twz = dr.textbbox((0, 0), zh, font=f_zh)
        w = max(tw[2] - tw[0], twz[2] - twz[0]) + 14
        h = 50
        chosen = None
        for dx, dy in [(0, 0), (0, -h), (0, h), (w // 2 + 6, 0), (-w // 2 - 6, 0),
                       (w // 2 + 6, -h), (-w // 2 - 6, -h), (w // 2 + 6, h), (-w // 2 - 6, h),
                       (0, -2 * h), (0, 2 * h)]:
            r = (cx + dx - w // 2, cy + dy - h // 2, cx + dx + w // 2, cy + dy + h // 2)
            if not any(rects_overlap(r, q) for q in placed):
                chosen = (r, dx, dy)
                break
        if chosen is None:
            chosen = ((cx - w // 2, cy - h // 2 + 3 * h, cx + w // 2, cy - h // 2 + 3 * h), 0, 3 * h)
        placed.append(chosen[0])
        r, dx, dy = chosen
        dr.rounded_rectangle(r, radius=6, fill=(12, 14, 20), outline=(255, 120, 60), width=2)
        tb = dr.textbbox((0, 0), poi["name"], font=f_name)
        dr.text((r[0] + (r[2] - r[0] - (tb[2] - tb[0])) / 2, r[1] + 3),
                poi["name"], font=f_name, fill=(255, 228, 200))
        tz = dr.textbbox((0, 0), zh, font=f_zh)
        dr.text((r[0] + (r[2] - r[0] - (tz[2] - tz[0])) / 2, r[1] + 27),
                zh, font=f_zh, fill=(150, 200, 255))
        dr.ellipse([cx - 5, cy - 5, cx + 5, cy + 5], fill=(255, 255, 255), outline=(255, 60, 60))

    dr.text((18, 14), f"{meta['name_en']} / {meta['name_zh']}   POI calibration   n={len(meta['pois'])}",
            font=font(34), fill=(255, 255, 255))
    fn = outdir / f"poi_calib_{code}.jpg"
    im.save(fn, quality=90)
    print("wrote", fn, len(meta["pois"]), "POIs")
