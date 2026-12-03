"""Per-map calibration. k is NOT universal: every map has its own engine radius
ladder, so the replay->grid factor differs.

    k = grid_R1 / engine_R1_endRadius

Verified against cross-source samples (games present in both the guessr set and
the replay set). Residuals are sub-grid-unit when the map/version is separated.
"""
import json, sys, math, collections
from pathlib import Path
sys.stdout.reconfigure(encoding="utf-8")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from map_alias import canon

guessr = {r["game_id"]: r for r in
          json.loads((ROOT / "raw" / "final_rings.json").read_text(encoding="utf-8"))}

# ---- collect matched samples, keyed by (canonical map, guessr R1) to keep
#      different map versions from contaminating one another
samples = collections.defaultdict(lambda: {"x": [], "y": [], "r": [], "engine": collections.Counter()})
for f in (ROOT / "raw" / "replay").glob("*__winnerjourney.json"):
    gid = f.name.split("__")[0]
    if gid not in guessr:
        continue
    try:
        d = json.loads(f.read_text(encoding="utf-8"))
    except Exception:
        continue
    mp = canon(d["metadata"]["map"])
    g = guessr[gid]
    key = (mp, g["hint_rings"][0]["r"])
    ref = [g["hint_rings"][0], g["hint_rings"][1], g["hint_rings"][2], g["final_ring"]]
    for ring in d["rings"]:
        if ring["idx"] > 4:
            continue
        c = ring["center"]; r = ref[ring["idx"] - 1]
        samples[key]["x"].append((c["x"], r["x"]))
        samples[key]["y"].append((c["y"], r["y"]))
        if ring["endRadius"]:
            samples[key]["r"].append(r["r"] / ring["endRadius"])
        if ring["idx"] == 1 and ring.get("endRadius"):
            samples[key]["engine"][ring["endRadius"]] += 1

def lsq(ps):
    n = len(ps)
    sa = sum(a for a, _ in ps); saa = sum(a * a for a, _ in ps)
    sb = sum(b for _, b in ps); sab = sum(a * b for a, b in ps)
    k = (sab - sa * sb / n) / (saa - sa * sa / n)
    return k, sb / n - k * sa / n

maps_out = {}
for (mp, gr1), s in sorted(samples.items()):
    if len(s["x"]) < 8:
        continue
    kx, bx = lsq(s["x"]); ky, by = lsq(s["y"])
    errs = sorted(math.hypot(bx + kx * a - p, by + ky * b - q)
                  for (a, p), (b, q) in zip(s["x"], s["y"]))
    rk = sorted(s["r"])
    eng = s["engine"].most_common(1)[0][0] if s["engine"] else None
    ratio = gr1 / eng if eng else None
    maps_out[mp] = {
        "k_x": round(kx, 8), "b_x": round(bx, 3), "k_y": round(ky, 8), "b_y": round(by, 3),
        "grid_r1": gr1, "engine_r1_end": eng,
        "ratio_from_radius": round(ratio, 8) if ratio else None,
        "samples": len(s["x"]),
        "median_residual": round(errs[len(errs) // 2], 3),
        "max_residual": round(errs[-1], 3),
        "radius_ratio_median": round(rk[len(rk) // 2], 6),
        "method": "fitted",
    }
    print(f"{mp:28s} gridR1={gr1:5d} engineR1={eng} n={len(s['x']):3d} "
          f"k={kx:.6f} (radius-ratio {ratio:.6f}) resid={errs[len(errs)//2]:.2f}")

# ---- maps with no cross-source sample: derive from the radius ladder
engine_by_map = collections.defaultdict(collections.Counter)
for f in (ROOT / "raw" / "replay").glob("*__winnerjourney.json"):
    try:
        d = json.loads(f.read_text(encoding="utf-8"))
    except Exception:
        continue
    mp = canon(d["metadata"]["map"])
    rs = d.get("rings") or []
    if rs and rs[0].get("endRadius"):
        engine_by_map[mp][rs[0]["endRadius"]] += 1

GRID_R1 = {"mp_rr_desertlands_hu": 4825, "mp_rr_district": 5036,
           "mp_rr_olympus_mu3": 3529.8, "mp_rr_tropic_island_mu2": 4974}
for mp, cnt in engine_by_map.items():
    if mp in maps_out:
        continue
    eng = cnt.most_common(1)[0][0]
    gr1 = GRID_R1.get(mp)
    if not gr1:
        print(f"{mp}: no grid R1 known, skipped"); continue
    k = gr1 / eng
    maps_out[mp] = {"k_x": round(k, 8), "b_x": 8192.0, "k_y": round(-k, 8), "b_y": 8192.0,
                    "grid_r1": gr1, "engine_r1_end": eng,
                    "ratio_from_radius": round(k, 8),
                    "samples": 0, "method": "derived_from_radius_ladder"}
    print(f"{mp:28s} DERIVED gridR1={gr1} engineR1={eng} k={k:.6f}")

cal = {"generated_by": "scripts/calibrate_permap.py",
       "note": "k differs per map: each map has its own engine radius ladder",
       "formula": "grid_x = b_x + k_x*replay_x ; grid_y = b_y + k_y*replay_y",
       "maps": maps_out}
(ROOT / "data" / "ring_calibration.json").write_text(json.dumps(cal, indent=1), encoding="utf-8")
print("\nwrote data/ring_calibration.json")
