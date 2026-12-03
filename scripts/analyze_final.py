"""Correct final-ring analysis.

Ring ladder (verified from data):
  hint_rings[0] ~ 4900  -> Ring 1
  hint_rings[1] ~ 2400  -> Ring 2
  hint_rings[2] ~ 1300-1520 -> Ring 3
  final_ring    ~ 642-760   -> the TRUE closing zone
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
REGION_OF = {
    "Americas": "Americas", "EMEA": "EMEA",
    "APAC North": "APAC North", "APAC South": "APAC South",
    "Playoffs & Champs": "Global (Playoffs/Champs)",
}

recs = json.load(open("raw/final_rings.json", encoding="utf-8"))
print(f"records: {len(recs)}")


def region_of(desc: str) -> str:
    head = desc.split(",")[0].strip()
    for k, v in REGION_OF.items():
        if head.startswith(k):
            return v
    return "Other"


def stage_of(desc: str) -> str:
    """Pro League / PLQ / LCQ / Playoffs / Championship"""
    d = desc.lower()
    if "championship" in d:
        return "Championship"
    if "playoff" in d:
        return "Playoffs"
    if "lcq" in d:
        return "LCQ"
    if "plq" in d:
        return "PLQ"
    if "pro league" in d:
        return "Pro League"
    if "qualifier" in d or "enc" in d:
        return "Qualifier"
    return "Other"


for r in recs:
    r["region"] = region_of(r["game_desc"])
    r["stage"] = stage_of(r["game_desc"])

print("\nregion:", Counter(r["region"] for r in recs))
print("stage :", Counter(r["stage"] for r in recs))

# radius ladder sanity
print("\n=== 圈半径阶梯 ===")
for mp in sorted({r["map"] for r in recs}):
    sub = [r for r in recs if r["map"] == mp]
    h = [[r["hint_rings"][i]["r"] for r in sub] for i in range(3)]
    f = [r["final_ring"]["r"] for r in sub]
    print(f"{MAP_NAME[mp]:<14} R1={st.mean(h[0]):6.0f} R2={st.mean(h[1]):6.0f} "
          f"R3={st.mean(h[2]):6.0f} FINAL={st.mean(f):6.0f} (n={len(sub)})")


def kmeans(pts, k, iters=80):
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


out = {"grid": GRID, "maps": {}, "regions": {}, "stages": {}}

for mp in sorted({r["map"] for r in recs}):
    rows = [r for r in recs if r["map"] == mp]
    n = len(rows)
    finals = [r["final_ring"] for r in rows]
    pts = [(c["x"], c["y"]) for c in finals]
    k = max(4, min(9, round(n ** 0.5 / 1.6)))
    cl = sorted(kmeans(pts, k), key=lambda t: -t[1])
    arch = [{"id": i, "x": c[0], "y": c[1], "count": cnt, "pct": cnt / n * 100}
            for i, (c, cnt) in enumerate(cl, 1)]

    mx = st.mean([p[0] for p in pts]); my = st.mean([p[1] for p in pts])
    spread = st.mean([math.dist(p, (mx, my)) for p in pts]) / GRID * 100

    out["maps"][mp] = {
        "map_name": MAP_NAME[mp], "n": n,
        "final_r": st.mean([c["r"] for c in finals]),
        "spread": spread,
        "archetypes": arch,
        "finals": finals,
        "regions": dict(Counter(r["region"] for r in rows)),
    }

    print()
    print("=" * 76)
    print(f"{MAP_NAME[mp]}  n={n}  终圈半径 {st.mean([c['r'] for c in finals]):.0f}  "
          f"离散度 {spread:.1f}%")
    for a in arch:
        print(f"  #{a['id']}  {a['pct']:5.1f}%  {a['count']:>4}局  ({a['x']:.0f},{a['y']:.0f})")

# region x map cross tab
print()
print("=" * 76)
print("赛区 × 地图")
regions = sorted({r["region"] for r in recs})
maps = sorted({r["map"] for r in recs})
print(f"{'赛区':<24}" + "".join(f"{MAP_NAME[m][:12]:>14}" for m in maps) + f"{'合计':>8}")
for rg in regions:
    row = [sum(1 for r in recs if r["region"] == rg and r["map"] == m) for m in maps]
    print(f"{rg:<24}" + "".join(f"{v:>14}" for v in row) + f"{sum(row):>8}")
tot = [sum(1 for r in recs if r["map"] == m) for m in maps]
print(f"{'合计':<24}" + "".join(f"{v:>14}" for v in tot) + f"{sum(tot):>8}")

out["regions"] = {rg: dict(Counter(r["map"] for r in recs if r["region"] == rg))
                  for rg in regions}
out["stages"] = {s: dict(Counter(r["map"] for r in recs if r["stage"] == s))
                 for s in sorted({r["stage"] for r in recs})}
out["records"] = [{k: r[k] for k in ("game_id", "game_desc", "map", "region", "stage",
                                    "final_ring", "hint_rings")} for r in recs]

Path("data/final_ring_analysis.json").write_text(
    json.dumps(out, ensure_ascii=False), encoding="utf-8")
print("\nsaved data/final_ring_analysis.json")
