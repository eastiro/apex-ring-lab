"""Derive and verify the replay->grid transform using games in BOTH datasets."""
import json, sys, math
from pathlib import Path
sys.stdout.reconfigure(encoding="utf-8")
ROOT = Path(__file__).resolve().parent.parent
guessr = {r["game_id"]: r for r in
          json.loads((ROOT / "raw" / "final_rings.json").read_text(encoding="utf-8"))}
files = list((ROOT / "raw" / "replay").glob("*__winnerjourney.json"))
print(f"replay files: {len(files)}  guessr games: {len(guessr)}")

xs, ys, ratios, mismatches = [], [], [], []
common = 0
for f in files:
    gid = f.name.split("__")[0]
    if gid not in guessr:
        continue
    d = json.loads(f.read_text(encoding="utf-8"))
    g = guessr[gid]
    if d["metadata"]["map"] != g["map"]:
        mismatches.append((gid, d["metadata"]["map"], g["map"]))
        continue
    common += 1
    ref = [g["hint_rings"][0], g["hint_rings"][1], g["hint_rings"][2], g["final_ring"]]
    for ring in d["rings"]:
        idx = ring["idx"]
        if idx > 4:
            continue
        c = ring["center"]
        r = ref[idx - 1]
        xs.append((c["x"], r["x"]))
        ys.append((c["y"], r["y"]))
        if ring["endRadius"]:
            ratios.append(r["r"] / ring["endRadius"])

print(f"games in both: {common}  map mismatches: {len(mismatches)}")
print(f"centre pairs: {len(xs)}")

def lsq(ps):
    n = len(ps)
    sa = sum(a for a, _ in ps); saa = sum(a * a for a, _ in ps)
    sb = sum(b for _, b in ps); sab = sum(a * b for a, b in ps)
    k = (sab - sa * sb / n) / (saa - sa * sa / n)
    return k, sb / n - k * sa / n

kx, bx = lsq(xs)
ky, by = lsq(ys)
print(f"\ngrid_x = {bx:9.3f} + {kx:+.9f} * replay_x")
print(f"grid_y = {by:9.3f} + {ky:+.9f} * replay_y")

errs = sorted(math.hypot(bx + kx * a - p, by + ky * b - q) for (a, p), (b, q) in zip(xs, ys))
print(f"\nresiduals n={len(errs)} median={errs[len(errs)//2]:.2f} "
      f"p90={errs[int(len(errs)*.9)]:.2f} max={errs[-1]:.2f} (grid units of 16384)")

ratios.sort()
print(f"radius grid/replay: median={ratios[len(ratios)//2]:.6f} "
      f"min={ratios[0]:.6f} max={ratios[-1]:.6f}  |k_x|={abs(kx):.6f}")

calib = {"k_x": kx, "b_x": bx, "k_y": ky, "b_y": by,
         "samples": len(xs), "games": common,
         "median_residual": round(errs[len(errs)//2], 3),
         "max_residual": round(errs[-1], 3),
         "radius_ratio_median": round(ratios[len(ratios)//2], 6),
         "formula": "grid_x = b_x + k_x*replay_x ; grid_y = b_y + k_y*replay_y"}
(ROOT / "data" / "ring_calibration.json").write_text(json.dumps(calib, indent=1), encoding="utf-8")
print("\nwrote data/ring_calibration.json")
