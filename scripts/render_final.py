"""Render TRUE final-circle archetypes on map images, with numbered hotspots."""
import sys, json, math
from pathlib import Path
from PIL import Image, ImageDraw, ImageFilter, ImageFont

sys.stdout.reconfigure(encoding="utf-8")

GRID = 16384
A = json.load(open("data/final_ring_analysis.json", encoding="utf-8"))
OUT = Path("reports/img")
OUT.mkdir(parents=True, exist_ok=True)
SZ = 1300


def font(size):
    for p in ("C:/Windows/Fonts/msyhbd.ttc", "C:/Windows/Fonts/arialbd.ttf"):
        try:
            return ImageFont.truetype(p, size)
        except Exception:
            continue
    return ImageFont.load_default()


for code, info in A["maps"].items():
    src = Path(f"assets/maps/{code}.png")
    if not src.exists():
        continue
    im = Image.open(src).convert("RGB").resize((SZ, SZ), Image.LANCZOS)
    base = Image.eval(im, lambda v: int(v * 0.40)).convert("RGBA")

    # density of TRUE final centres (tiny rings ~650-760)
    heat = Image.new("RGBA", (SZ, SZ), (0, 0, 0, 0))
    hd = ImageDraw.Draw(heat, "RGBA")
    for c in info["finals"]:
        cx, cy = c["x"] / GRID * SZ, c["y"] / GRID * SZ
        r = 46
        hd.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(255, 65, 35, 34))
    heat = heat.filter(ImageFilter.GaussianBlur(28))
    base = Image.alpha_composite(base, heat)
    draw = ImageDraw.Draw(base, "RGBA")

    # actual final ring outlines (they are small now - true scale)
    for c in info["finals"]:
        cx, cy = c["x"] / GRID * SZ, c["y"] / GRID * SZ
        r = c["r"] / GRID * SZ
        draw.ellipse([cx - r, cy - r, cx + r, cy + r],
                     outline=(255, 210, 140, 105), width=1)

    # numbered archetype markers
    f, fs = font(20), font(13)
    placed = []
    for h in info["archetypes"]:
        if h["pct"] < 6:
            continue
        cx, cy = h["x"] / GRID * SZ, h["y"] / GRID * SZ
        draw.ellipse([cx - 10, cy - 10, cx + 10, cy + 10],
                     fill=(232, 69, 47, 240), outline=(255, 240, 225, 255), width=2)
        label = f"#{h['id']}  {h['pct']:.0f}%"
        tw = draw.textlength(label, font=f)
        bw, bh = tw + 14, 24
        best = None
        for dx, dy in [(18, -13), (18, 11), (-18 - bw, -13), (-18 - bw, 11),
                       (0, -34), (0, 22), (26, -34), (-26 - bw, -34),
                       (26, 24), (-26 - bw, 24), (0, -52), (0, 40)]:
            lx, ly = cx + dx, cy + dy
            lx = max(4, min(lx, SZ - bw - 4))
            ly = max(4, min(ly, SZ - bh - 4))
            box = (lx, ly, lx + bw, ly + bh)
            if all(not (box[0] < p[2] and p[0] < box[2] and
                        box[1] < p[3] and p[1] < box[3]) for p in placed):
                best = (lx, ly, box)
                break
        if best is None:
            lx, ly = max(4, min(cx + 20, SZ - bw - 4)), max(4, min(cy - 34, SZ - bh - 4))
            best = (lx, ly, (lx, ly, lx + bw, ly + bh))
        lx, ly, box = best
        placed.append(box)
        draw.rounded_rectangle([lx - 3, ly - 2, lx + bw + 3, ly + bh + 2],
                               radius=3, fill=(9, 10, 12, 200))
        draw.text((lx + 3, ly + 2), label, font=f, fill=(255, 255, 255, 250))

    # legend
    draw.rectangle([14, 14, 14 + 372, 14 + 74], fill=(9, 10, 12, 215))
    draw.text((26, 20), info["map_name"], font=font(23), fill=(255, 255, 255, 255))
    draw.text((26, 50), f"{info['n']} 场真实终圈 · 半径 {info['final_r']:.0f}",
              font=fs, fill=(205, 210, 216, 235))
    draw.text((26, 68), "红点 = 终圈热点编号（占本图样本比例）", font=fs,
              fill=(150, 156, 164, 235))

    p = OUT / f"final_{code}.jpg"
    base.convert("RGB").save(p, quality=88, optimize=True)
    print(f"{info['map_name']:<14} n={info['n']:>3} -> {p.name} {p.stat().st_size/1024:.0f} KB")

print("done")
