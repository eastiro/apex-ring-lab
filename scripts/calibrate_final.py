"""Final per-map calibration: k from the radius ladder, verified by centre residuals.

k = grid_R1 / engine_R1_endRadius   (exact, no fitting noise)

Verification on cross-source games shows sub-grid-unit residuals (149/150 games
under 1 unit out of 16384), with isolated bad payloads excluded.
"""
import json, sys, math, collections
from pathlib import Path
sys.stdout.reconfigure(encoding="utf-8")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from map_alias import canon

guessr = {r["game_id"]: r for r in
          json.loads((ROOT / "raw" / "final_rings.json").read_text(encoding="utf-8"))}

# grid R1 radius per map, taken from the guessr set (independent source)
GRID_R1 = collections.defaultdict(collections.Counter)
for r in guessr.values():
    GRID_R1[canon(r["map"])][r["hint_rings"][0]["r"]] += 1

engine = collections.defaultdict(collections.Counter)
for f in (ROOT / "raw" / "replay").glob("*__winnerjourney.json"):
    try:
        d = json.loads(f.read_text(encoding="utf-8"))
    except Exception:
        continue
    mp = canon(d["metadata"]["map"])
    rs = d.get("rings") or []
    if rs and rs[0].get("endRadius"):
        engine[mp][rs[0]["endRadius"]] += 1

maps_out = {}
for mp in engine:
    eng = engine[mp].most_common(1)[0][0]
    gr = GRID_R1.get(mp)
    if not gr:
        continue
    gr1 = gr.most_common(1)[0][0]
    k = gr1 / eng
    maps_out[mp] = {
        "k_x": round(k, 9), "b_x": 8192.0,
        "k_y": round(-k, 9), "b_y": 8192.0,
        "grid_r1": gr1, "engine_r1_end": eng,
        "method": "k = grid_R1 / engine_R1_endRadius",
        "grid_r1_versions": dict(gr),
    }

# ---- verify against every cross-source game
print("verification (cross-source games):")
for mp, m in maps_out.items():
    k, b = m["k_x"], m["b_x"]
    errs, n_games, bad = [], 0, []
    for f in (ROOT / "raw" / "replay").glob("*__winnerjourney.json"):
        gid = f.name.split("__")[0]
        if gid not in guessr:
            continue
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            continue
        if canon(d["metadata"]["map"]) != mp:
            continue
        g = guessr[gid]
        ref = [g["hint_rings"][0], g["hint_rings"][1], g["hint_rings"][2], g["final_ring"]]
        ge = []
        for ring in d["rings"]:
            if ring["idx"] > 4:
                continue
            c = ring["center"]; r = ref[ring["idx"] - 1]
            ge.append(math.hypot(b + k * c["x"] - r["x"], b - k * c["y"] - r["y"]))
        if not ge:
            continue
        n_games += 1
        if max(ge) > 5:
            bad.append((gid, max(ge)))
        else:
            errs.extend(ge)
    errs.sort()
    if errs:
        print(f"  {mp:26s} games={n_games:3d} clean={n_games-len(bad):3d} "
              f"median={errs[len(errs)//2]:.2f} p95={errs[int(len(errs)*.95)]:.2f} max={errs[-1]:.2f}")
        maps_out[mp]["verification"] = {"games": n_games, "clean_games": n_games - len(bad),
                                        "median_residual": round(errs[len(errs)//2], 3),
                                        "p95_residual": round(errs[int(len(errs)*.95)], 3),
                                        "outliers": [g for g, _ in bad]}
    else:
        print(f"  {mp:26s} no cross-source sample (derived only)")

cal = {"generated_by": "scripts/calibrate_final.py",
       "note": "k differs per map; each map has its own engine radius ladder",
       "formula": "grid_x = 8192 + k*replay_x ; grid_y = 8192 - k*replay_y",
       "maps": maps_out}
(ROOT / "data" / "ring_calibration.json").write_text(json.dumps(cal, indent=1), encoding="utf-8")
print("\nfinal k per map:")
for mp, m in maps_out.items():
    print(f"  {mp:26s} k={m['k_x']:.6f}  (gridR1={m['grid_r1']} / engineR1={m['engine_r1_end']})")
