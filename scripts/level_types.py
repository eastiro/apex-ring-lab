"""Per-level zone analysis with POI-based naming.

Each game gives 4 levels:
  L1 ~4900, L2 ~2400, L3 ~1310-1520, L4 (final) ~642-760

For every level we cluster centres per map -> "zone types".
Zone types are labelled by the nearest official POI, using a manual anchor
table (see data/poi_anchors.json). Anchors are kept explicit so the naming
is auditable rather than guessed.
"""
import sys, json, math
from pathlib import Path
from collections import defaultdict, Counter
import statistics as st

sys.stdout.reconfigure(encoding="utf-8")

GRID = 16384
MAP_NAME = {
    "mp_rr_tropic_island_mu2": "Storm Point",
    "mp_rr_desertlands_hu": "World's Edge",
    "mp_rr_district": "E-District",
}
LEVELS = [("L1", "第 1 圈", 0), ("L2", "第 2 圈", 1), ("L3", "第 3 圈", 2),
          ("L4", "终圈", None)]

recs = json.load(open("raw/final_rings.json", encoding="utf-8"))


def ring_at(r, lvl_key, idx):
    if idx is None:
        return r["final_ring"]
    return r["hint_rings"][idx]


def kmeans(pts, k, iters=90):
    pts = sorted(pts)
    if len(pts) <= k:
        return [(p, 1) for p in pts]
    step = max(1, len(pts) // k)
    cents = [pts[min(i * step, len(pts) - 1)] for i in range(k)]
    assign = [0] * len(pts)
    for _ in range(iters):
        moved = False
        for i, p in enumerate(pts):
            best, bd = 0, 1e18
            for j, c in enumerate(cents):
                d = (p[0] - c[0]) ** 2 + (p[1] - c[1]) ** 2
                if d < bd:
                    bd, best = d, j
            if assign[i] != best:
                assign[i] = best
                moved = True
        agg = [[0.0, 0.0, 0] for _ in cents]
        for i, p in enumerate(pts):
            a = agg[assign[i]]
            a[0] += p[0]; a[1] += p[1]; a[2] += 1
        for j, a in enumerate(agg):
            if a[2]:
                cents[j] = (a[0] / a[2], a[1] / a[2])
        if not moved:
            break
    cnt = [0] * len(cents)
    for i in assign:
        cnt[i] += 1
    return [(c, n) for c, n in zip(cents, cnt) if n]


POI = {}
p = Path("data/poi_anchors.json")
if p.exists():
    POI = json.loads(p.read_text(encoding="utf-8"))


def label_for(mapcode, x, y):
    """Nearest anchored POI if within 12% of map; else None (caller shows coords)."""
    pts = POI.get(mapcode) or []
    best, bd = None, 1e18
    for name, px, py in pts:
        d = math.dist((x, y), (px, py))
        if d < bd:
            bd, best = d, name
    if best is None:
        return None, None
    pct = bd / GRID * 100
    return (best if pct <= 12 else None), pct


out = {"grid": GRID, "maps": {}, "levels": {}}

for mp in sorted({r["map"] for r in recs}):
    rows = [r for r in recs if r["map"] == mp]
    n = len(rows)
    mpdata = {"map_name": MAP_NAME[mp], "n": n, "levels": {}}

    for lkey, lname, idx in LEVELS:
        centres = [ring_at(r, lkey, idx) for r in rows]
        pts = [(c["x"], c["y"]) for c in centres]
        # fewer clusters at small radius levels (they're more concentrated)
        base = round(n ** 0.5 / (1.9 if idx is None else 2.4))
        k = max(4, min(10, base))
        cl = sorted(kmeans(pts, k), key=lambda t: -t[1])

        types = []
        for i, (c, cnt) in enumerate(cl, 1):
            poi, dist = label_for(mp, c[0], c[1])
            types.append({
                "id": i, "x": round(c[0], 1), "y": round(c[1], 1),
                "count": cnt, "pct": round(cnt / n * 100, 1),
                "poi": poi, "poi_dist": round(dist, 1) if dist else None,
            })

        # how predictable? mean distance from own type centre
        tight = st.mean([
            math.dist(ptc, (c[0], c[1]))
            for (c, cnt) in cl
            for ptc in pts
            if min(cl, key=lambda t: math.dist(ptc, t[0]))[0] == c
        ]) / GRID * 100

        mpdata["levels"][lkey] = {
            "name": lname,
            "radius_mean": st.mean([c["r"] for c in centres]),
            "radius_sd": st.pstdev([c["r"] for c in centres]),
            "types": types,
            "tightness": round(tight, 2),
            "centres": [[round(c["x"], 1), round(c["y"], 1)] for c in centres],
            "top_pct": round(max(t["pct"] for t in types), 1),
        }

    out["maps"][mp] = mpdata
    print(f"\n{'='*74}\n{MAP_NAME[mp]}  n={n}")
    for lkey, lname, _ in LEVELS:
        L = mpdata["levels"][lkey]
        print(f"  {lname:<8} r={L['radius_mean']:6.0f}  类型={len(L['types']):>2}  "
              f"最大占比={L['top_pct']:5.1f}%  紧致度={L['tightness']:5.2f}")

Path("data/level_types.json").write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
print("\nsaved data/level_types.json")
