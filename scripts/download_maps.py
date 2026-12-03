"""Download Apex map images used by the ring data (16384x16384 grid)."""
import sys
from pathlib import Path
import requests

sys.stdout.reconfigure(encoding="utf-8")

H = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
     "Referer": "https://apexlegendsstatus.com/algs/ring-guessr"}

MAPS = {
    "mp_rr_tropic_island_mu2": "Storm Point",
    "mp_rr_desertlands_hu": "World's Edge",
    "mp_rr_district": "E-District",
}

OUT = Path("assets/maps")
OUT.mkdir(parents=True, exist_ok=True)

for code, name in MAPS.items():
    url = f"https://apexlegendsstatus.com/dgs/{code}.png"
    r = requests.get(url, headers=H, timeout=120)
    print(f"{name:<14} {r.status_code} {len(r.content)/1024/1024:.2f} MB  {code}.png")
    if r.status_code == 200 and len(r.content) > 10000:
        (OUT / f"{code}.png").write_bytes(r.content)

for p in sorted(OUT.glob("*.png")):
    print("  saved", p, f"{p.stat().st_size/1024/1024:.2f} MB")
