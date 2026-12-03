"""Assemble the clean, auditable match dataset used by the scouting app.

Sources merge in priority order:
  1. raw/replay/<gameId>__winnerjourney.json   -> full R1..R6 when the replay API is available
  2. raw/final_rings.json                      -> ALGS-mode ring-guessr records (R1,R2,R3 + ring 4)

Every record carries provenance so the audit can prove where each ring came from.
Timezone: game dates are resolved from the tournament page metadata when known.
"""
import json, sys, re, statistics, collections
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
ROOT = Path(__file__).resolve().parent.parent
MAPS = {"mp_rr_desertlands_hu": "World's Edge",
        "mp_rr_tropic_island_mu2": "Storm Point",
        "mp_rr_district": "E-District"}

# ------------------------------------------------------------------ helpers
def parse_desc(desc):
    """'APAC North Pro League, A vs. C - Game #4' -> (tournament, stage, region, game_no)"""
    desc = (desc or "").strip()
    game_no = None
    m = re.search(r"Game #(\d+)\s*$", desc)
    if m:
        game_no = int(m.group(1))
        desc = desc[:m.start()].rstrip(" -")
    region = None
    for r, key in [("APAC North", "APAC North"), ("APAC South", "APAC South"),
                   ("Americas", "Americas"), ("EMEA", "EMEA"), ("Global", "Global")]:
        if desc.lower().startswith(r.lower()):
            region = key
            desc = desc[len(r):].lstrip()
            break
    tournament, stage = desc, ""
    if "," in desc:
        tournament, stage = [x.strip() for x in desc.split(",", 1)]
    return tournament, stage, region or "Global", game_no

STAGE_KIND = {
    "Pro League": "split2_regular",
    "ALGS Playoffs": "split2_playoffs",
    "ALGS Championship": "lan_final",
    "Midseason Playoffs/EWC": "ewc",
    "LCQ": "lcq", "PLQ": "plq", "ENC Qualifiers": "enc_qual",
}

def load_replay_records():
    """Full-ring records captured from the ALS replay API, if present."""
    out = {}
    d = ROOT / "raw" / "replay"
    if not d.exists():
        return out
    for f in d.glob("*__winnerjourney.json"):
        gid = f.name.split("__")[0]
        try:
            doc = json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            continue
        yield_rings = None
        # the payload shape is discovered lazily; handled by inspect script
        out[gid] = doc
    return out

def main():
    raw = json.loads((ROOT / "raw" / "final_rings.json").read_text(encoding="utf-8"))
    records, seen = [], set()
    for r in raw:
        if r["map"] not in MAPS or r["game_id"] in seen:
            continue
        seen.add(r["game_id"])
        h = r["hint_rings"]
        rings = [
            {"level": 1, "x": h[0]["x"], "y": h[0]["y"], "r": h[0]["r"]},
            {"level": 2, "x": h[1]["x"], "y": h[1]["y"], "r": h[1]["r"]},
            {"level": 3, "x": h[2]["x"], "y": h[2]["y"], "r": h[2]["r"]},
            {"level": 4, "x": r["final_ring"]["x"], "y": r["final_ring"]["y"], "r": r["final_ring"]["r"]},
        ]
        t, stage, region, gno = parse_desc(r["game_desc"])
        records.append({
            "match_id": r["game_id"],
            "map": r["map"],
            "map_name": MAPS[r["map"]],
            "tournament": t,
            "stage": stage,
            "stage_kind": STAGE_KIND.get(t, "other"),
            "region": region,
            "game_no": gno,
            "date": None,
            "game_desc": r["game_desc"],
            "rings": rings,
            "max_ring": 4,
            "source": "als_ring_guessr_algs_mode",
            "ring_levels_observed": 4,
        })

    # ---- audit
    print(f"records: {len(records)}")
    by_map = collections.Counter(x["map"] for x in records)
    for m, n in by_map.most_common():
        print(f"  {MAPS[m]:14s} {n:4d}")
    print("\nby tournament x stage:")
    ct = collections.Counter((x["tournament"], x["stage"]) for x in records)
    for (t, s), n in ct.most_common():
        print(f"  {t:34s} | {s:26s} {n:4d}")
    print("\nby region:", dict(collections.Counter(x["region"] for x in records)))
    print("\nradius per level per map (median):")
    for m in MAPS:
        recs = [x for x in records if x["map"] == m]
        vals = []
        for lv in (1, 2, 3, 4):
            vs = sorted(r["rings"][lv - 1]["r"] for r in recs)
            vals.append(f"R{lv}={vs[len(vs)//2]}")
        print(f"  {MAPS[m]:14s} n={len(recs):3d}  " + " ".join(vals))

    out = {
        "generated_by": "scripts/build_dataset.py",
        "coordinate_system": "apex_world_16384",
        "ring_levels_present": [1, 2, 3, 4],
        "note": "R1-R3 from the ALGS-mode guessr record, R4 from its finalRing field; "
                "R5/R6 require the replay API and are absent until that harvest lands.",
        "matches": records,
    }
    p = ROOT / "data" / "matches.json"
    p.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    print(f"\nwrote {p} ({p.stat().st_size/1024:.0f} KB)")

main()
