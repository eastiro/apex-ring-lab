"""Render a map image PER LEVEL (L1..L4) showing that level's zone types."""
import sys, json
from pathlib import Path
from PIL import Image, ImageDraw, ImageFilter, ImageFont

sys.stdout.reconfigure(encoding="utf-8")

GRID = 16384
SZ = 1200
L = json.load(open("data/level_types.json", encoding="utf-8"))
LV = {"L1": "第1圈", "L2": "第2圈", "L3": "第3圈", "L4": "终圈"}
LVCOL = {"L1": (90, 170, 210), "L2": (110, 200, 150), "L3": (240, 185, 80),
         "L4": (235, 78, 52)}


def font(s):
    for p in ("C:/Windows/Fonts/msyhbd.ttc", "C:/Windows/Fonts/arialbd.ttf"):
        try:
            return ImageFont.truetype(p, s)
        except Exception:
            continue
    return ImageFont.load_default()


out = Path("reports/img")
for code, m in L["maps"].items():
    src = Path(f"assets/maps/{code}.png")
    if not src.exists():
        continue
    base_src = Image.open(src).convert("RGB").resize((SZ, SZ), Image.LANCZOS)

    for lk, lv in m["levels"].items():
        col = LVCOL[lk]
        base = Image.eval(base_src, lambda v: int(v * 0.40)).convert("RGBA")

        # heat from this level's centres
        heat = Image.new("RGBA", (SZ, SZ), (0, 0, 0, 0))
        hd = ImageDraw.Draw(heat, "RGBA")
        rad = 140 if lk == "L1" else (70 if lk in ("L2", "L3") else 42)
        for t in lv["types"]:
            cx, cy = t["x"] / GRID * SZ, t["y"] / GRID * SZ
            w = 26 + 240 * (t["pct"] / 100.0)     # hotter for bigger types
            hd.ellipse([cx - w, cy - w, cx + w, cy + w], fill=col + (30,))
        heat = heat.filter(ImageFilter.GaussianBlur(rad / 3.2))
        base = Image.alpha_composite(base, heat)
        d = ImageDraw.Draw(base, "RGBA")

        # this level's actual ring size, drawn at its true scale for one sample
        d.text((16, 16), "", font=font(10))

        f, fs = font(19), font(12)
        placed = []
        for t in lv["types"]:
            if t["pct"] < 5:
                continue
            cx, cy = t["x"] / GRID * SZ, t["y"] / GRID * SZ
            r = min(lv["radius_mean"], 900) / GRID * SZ
            d.ellipse([cx - r, cy - r, cx + r, cy + r],
                      outline=col + (110,), width=1)
            d.ellipse([cx - 9, cy - 9, cx + 9, cy + 9],
                      fill=col + (245,), outline=(255, 255, 255, 235), width=2)
            label = f"#{t['id']} {t['pct']:.0f}%"
            tw = d.textlength(label, font=f)
            bw, bh = tw + 12, 23
            best = None
            for dx, dy in [(15, -12), (15, 10), (-15 - bw, -12), (-15 - bw, 10),
                           (0, -32), (0, 20), (22, -32), (-22 - bw, -32),
                           (22, 22), (-22 - bw, 22), (0, -50), (0, 38)]:
                lx, ly = cx + dx, cy + dy
                lx = max(4, min(lx, SZ - bw - 4)); ly = max(4, min(ly, SZ - bh - 4))
                box = (lx, ly, lx + bw, ly + bh)
                if all(not (box[0] < p[2] and p[0] < box[2] and
                            box[1] < p[3] and p[1] < box[3]) for p in placed):
                    best = (lx, ly, box); break
            if best is None:
                lx = max(4, min(cx + 18, SZ - bw - 4)); ly = max(4, min(cy - 32, SZ - bh - 4))
                best = (lx, ly, (lx, ly, lx + bw, ly + bh))
            lx, ly, box = best
            placed.append(box)
            d.rounded_rectangle([lx - 3, ly - 2, lx + bw + 3, ly + bh + 2],
                                radius=3, fill=(8, 9, 11, 205))
            d.text((lx + 2, ly + 2), label, font=f, fill=(255, 255, 255, 250))

        # legend
        d.rectangle([12, 12, 12 + 340, 12 + 56], fill=(8, 9, 11, 220))
        d.text((22, 17), f"{m['map_name']} · {LV[lk]}", font=font(19), fill=(255, 255, 255))
        d.text((22, 44), f"n={m['n']}  r≈{lv['radius_mean']:.0f}  类型 {len(lv['types'])}",
               font=fs, fill=(198, 203, 209))

        p = out / f"lvl_{code}_{lk}.jpg"
        base.convert("RGB").save(p, quality=86, optimize=True)
        print(f"  {m['map_name']:<13} {LV[lk]:<4} -> {p.name} {p.stat().st_size//1024} KB")

print("done")
