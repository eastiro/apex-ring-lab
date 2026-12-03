"""Build data/poi_anchors.json from the official DGS landingGetZones polygons.

Coordinate system: Apex world grid 16384x16384.
Leaflet CRS.Simple with maxZoom=6 -> unproject([x,y],6): lat=-y/64, lng=x/64
therefore  world_x = lng*64 ,  world_y = -lat*64

Zone polygons come from raw/poi/zones_<code>.json when that cache exists;
otherwise they are fetched straight from the DGS endpoint in memory (nothing is
written under raw/, which belongs to the harvesters).
"""
import json, sys, urllib.request
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
ROOT = Path(__file__).resolve().parent.parent

ZONES_URL = "https://apexlegendsstatus.com/tournament/local-api/landingGetZones?map={code}"
ZONES_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Referer": "https://apexlegendsstatus.com/algs/Y6-Split2/ALGS-Playoffs/Global/Overview",
    "Accept": "application/json, text/plain, */*",
}

def load_zones(code):
    """Cached raw/poi dump if present, else live DGS fetch (kept in memory)."""
    cached = ROOT / "raw" / "poi" / f"zones_{code}.json"
    if cached.exists():
        return json.loads(cached.read_text(encoding="utf-8")), "cache"
    req = urllib.request.Request(ZONES_URL.format(code=code), headers=ZONES_HEADERS)
    with urllib.request.urlopen(req, timeout=90) as resp:
        return json.loads(resp.read().decode("utf-8")), "live"

# Chinese names live in data/poi_i18n.json so they can be edited by hand
# without touching this script. The old hard-coded dict is gone on purpose:
# it disagreed with the official simplified-Chinese client names in places
# (Barometer 气压计 vs 晴雨表, Energy Bank 能源银行 vs 能量银行, ...).
_i18n = ROOT / "data" / "poi_i18n.json"
ZH = json.loads(_i18n.read_text(encoding="utf-8")) if _i18n.exists() else {}
MAPS = {
 "mp_rr_desertlands_hu": {"en": "World's Edge", "zh": "世界尽头"},
 "mp_rr_tropic_island_mu2": {"en": "Storm Point", "zh": "风暴点"},
 "mp_rr_district": {"en": "E-District", "zh": "电力区域"},
 "mp_rr_olympus_mu3": {"en": "Olympus", "zh": "奥林匹斯"},
}

def centroid(poly):
    """Area-weighted polygon centroid (fallback to vertex mean if degenerate)."""
    a = cx = cy = 0.0
    n = len(poly)
    for i in range(n):
        x0, y0 = poly[i]
        x1, y1 = poly[(i + 1) % n]
        cross = x0 * y1 - x1 * y0
        a += cross
        cx += (x0 + x1) * cross
        cy += (y0 + y1) * cross
    if abs(a) < 1e-9:
        return sum(p[0] for p in poly) / n, sum(p[1] for p in poly) / n
    a *= 0.5
    return cx / (6 * a), cy / (6 * a)

def main():
    out = {"coordinate_system": "apex_world_16384", "source":
           "apexlegendsstatus.com /tournament/local-api/landingGetZones (official DGS POI polygons)",
           "maps": {}}
    for code, meta in MAPS.items():
        raw, whence = load_zones(code)
        pois = []
        for z in raw:
            poly = [(round(p["lng"] * 64, 1), round(-p["lat"] * 64, 1)) for p in z["polygon"]]
            cx, cy = centroid(poly)
            pois.append({
                "id": z["id"],
                "name": z["name"],
                "name_zh": ZH.get(z["name"], z["name"]),
                "x": round(cx, 1),
                "y": round(cy, 1),
                "polygon": poly,
            })
        pois.sort(key=lambda p: p["name"].lower())
        out["maps"][code] = {"name_en": meta["en"], "name_zh": meta["zh"], "pois": pois}
        missing = [p["name"] for p in pois if p["name"] not in ZH]
        print(f"{code}: {len(pois)} POIs ({whence}), 缺中文: {missing}")

    (ROOT / "data" / "poi_anchors.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print("wrote data/poi_anchors.json",
          sum(len(m["pois"]) for m in out["maps"].values()), "POIs total")

main()
