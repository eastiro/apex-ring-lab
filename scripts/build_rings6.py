"""Build the master dataset: real rings per ALGS match on the 16384 grid.

Per-map calibration is REQUIRED: each map has its own engine radius ladder, so a
single global factor is wrong (it misplaces World's Edge / E-District centres by
13-18%). data/ring_calibration.json holds the verified per-map k.
"""
import json, sys, math, datetime, collections
from pathlib import Path
sys.stdout.reconfigure(encoding="utf-8")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from map_alias import canon, MAPNAME, MAPZH

CAL = json.loads((ROOT / "data" / "ring_calibration.json").read_text(encoding="utf-8"))["maps"]
idx = json.loads((ROOT / "data" / "tournament_index.json").read_text(encoding="utf-8"))
guessr = {r["game_id"]: r for r in
          json.loads((ROOT / "raw" / "final_rings.json").read_text(encoding="utf-8"))}

records, skipped, unverified = [], [], []
for f in sorted((ROOT / "raw" / "replay").glob("*__winnerjourney.json")):
    gid = f.name.split("__")[0]
    try:
        d = json.loads(f.read_text(encoding="utf-8"))
    except Exception:
        skipped.append((gid, "bad json")); continue
    meta = d.get("metadata") or {}
    raw_mp = meta.get("map")
    mp = canon(raw_mp)
    if mp not in MAPNAME:
        skipped.append((gid, f"{raw_mp} -> {mp}")); continue
    c = CAL.get(mp)
    if not c:
        skipped.append((gid, f"no calibration for {mp}")); continue
    # x and y each have their own affine fit.  The three original maps happen
    # to share b = 8192, so using b_x for both axes went unnoticed; Olympus has
    # b_y != b_x and that silently shifted every Olympus ring 830 units.
    KX, BX = c["k_x"], c["b_x"]
    KY = c.get("k_y", -KX)
    BY = c.get("b_y", BX)
    if not c.get("verified", True):
        unverified.append(gid)

    rings = []
    for r in d.get("rings") or []:
        if r.get("idx") is None:
            continue
        end_c = r.get("endCenter") or r.get("center") or {}
        sx = BX + KX * end_c.get("x", 0.0)
        sy = BY + KY * end_c.get("y", 0.0)
        start_c = r.get("startCenter") or {}
        px = BX + KX * start_c.get("x", 0.0)
        py = BY + KY * start_c.get("y", 0.0)
        rings.append({
            "level": r["idx"],
            "x": round(sx, 1), "y": round(sy, 1),
            "r": round(r["endRadius"] * abs(KX), 1),
            "r_prev": round(r["currentRadius"] * abs(KX), 1),
            "x_start": round(px, 1), "y_start": round(py, 1),
            "t_start": r.get("tStart"), "t_end": r.get("tEnd"),
            "shrink_s": round(r.get("shrinkDuration") or 0, 1),
            "x_raw": end_c.get("x"), "y_raw": end_c.get("y"),
            "r_raw_end": r.get("endRadius"),
        })
    rings.sort(key=lambda z: z["level"])

    # Reject malformed payloads: a real match has a strictly shrinking ladder
    # (each ring smaller than the previous). Duplicated ladders mean the source
    # concatenated two games into one record.
    radii = [z["r_prev"] for z in rings]
    monotonic = all(radii[i] > radii[i + 1] for i in range(len(radii) - 1)) if len(radii) > 1 else True
    if not monotonic:
        skipped.append((gid, "non-monotonic radius ladder (duplicated match)"))
        continue
    if len(rings) > 6:
        skipped.append((gid, f"{len(rings)} rings (malformed)"))
        continue
    ts = meta.get("matchStartTs")
    date = datetime.datetime.fromtimestamp(ts, datetime.timezone.utc).strftime("%Y-%m-%d") if ts else None
    info = idx.get(gid, {})
    records.append({
        "match_id": gid, "map": mp, "map_raw": raw_mp,
        "map_name": MAPNAME[mp], "map_zh": MAPZH[mp],
        "split": info.get("split"), "league": info.get("league"),
        "region": info.get("region"), "stage": info.get("stage"),
        "day": info.get("day"), "game_title": info.get("game_title"),
        "date": date, "match_start_ts": ts, "duration_s": meta.get("durationSec"),
        "winner_team": d.get("winnerTeamName"),
        "max_ring": max((z["level"] for z in rings), default=0),
        "rings": rings,
        "source": "als_replay_api:winnerjourney",
        "calibration_verified": c.get("verified", True),
        "has_guessr_crosscheck": gid in guessr,
    })

records.sort(key=lambda r: (r["date"] or "", r["match_id"]))
out = {
    "generated_by": "scripts/build_rings6.py",
    "coordinate_system": "apex_world_16384 (grid)",
    "calibration": CAL,
    "ring_semantics": "rings[i] = settled circle after that zone closed "
                      "(endCenter/endRadius mapped through the per-map k)",
    "count": len(records),
    "unverified_calibration": unverified,
    "matches": records,
}
p = ROOT / "data" / "rings6.json"
p.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")

print(f"matches: {len(records)}   skipped: {len(skipped)}   unverified-cal: {len(unverified)}")
for g, why in skipped[:6]: print("   skip", g[:12], why)
print(f"size: {p.stat().st_size/1024:.0f} KB")
print("\nby map:")
for m, n in collections.Counter(r["map_name"] for r in records).most_common():
    print(f"  {m:16s} {n:4d}")
print("\nby region:")
for m, n in collections.Counter(str(r["region"]) for r in records).most_common():
    print(f"  {m:10s} {n:4d}")
print("\nmax_ring:", dict(sorted(collections.Counter(r["max_ring"] for r in records).items())))
print("\nR1 median radius per map (should match the ladder):")
for mp in MAPNAME:
    rs = [z["r"] for r in records if r["map"] == mp for z in r["rings"] if z["level"] == 1]
    if rs:
        rs.sort(); print(f"  {MAPNAME[mp]:16s} {rs[len(rs)//2]:8.1f}  (grid_R1 target {CAL[mp]['grid_r1']})")
