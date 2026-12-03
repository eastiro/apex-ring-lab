"""Assemble the compact payload the interactive scouting app loads.

Scope is HARD-CODED on purpose (see SCOPE below): the app shows **every 2026
(Year 6) high-value ALGS pro game on the four competitive maps** — Split 1 Pro
League, the EWC mid-season playoffs, the between-split PLQ, Split 2 Pro League,
the Las Vegas LAN and the final LCQ — plus the ENC national-cup qualifiers as a
separately toggleable stage.  Challenger Circuit is never included.

raw/replay/ is never touched. rings6.json is never modified. Everything that
does not belong to the window is dropped here, and the drop is reported so the
number on the page can be audited.

Outputs:
  app/data.json   compact JSON for the HTTP-served build
  app/data.js     same payload wrapped as `window.RING_DATA` so the pages also
                  work when opened straight from disk (file:// blocks fetch)
  data/poi_anchors.json  rewritten with the official zh-CN names injected
"""
import json, sys, math, re, collections
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
ROOT = Path(__file__).resolve().parent.parent

# ---------------------------------------------------------------- scope ----
# All four ALGS competitive maps, each independently calibrated.
MAPS_IN_SCOPE = ["mp_rr_desertlands_hu", "mp_rr_tropic_island_mu2",
                 "mp_rr_district", "mp_rr_olympus_mu3"]
SPLITS_IN_SCOPE = ("Y6-Split1", "Y6-Split2")
# Nothing is excluded by league any more (LCQ is in).  What IS excluded, hard:
# Challenger Circuit.  It is not in the index today; the assert below keeps it
# that way if the index is ever rebuilt.
CHALLENGER_RE = re.compile(r"challenger|\bCC\b|challenger.?circuit", re.I)
LEAGUES_EXCLUDED = set()
# Safety net: anything outside this window is dropped even if metadata lies.
DATE_FROM, DATE_TO = "2026-01-01", "2026-12-31"
MAX_RING_ALLOWED = 6

# ------------------------------------------------------------ stage tags ---
# (split, league) -> stable stage id.  The order of STAGE_ORDER drives the
# filter chips in both pages, so it reads like the calendar.
STAGE_MAP = {
    ("Y6-Split1", "Pro-League"):    "split1-league",
    ("Y6-Split1", "ALGS-Playoffs"): "ewc",
    ("Y6-Split2", "PLQ"):           "plq",
    ("Y6-Split2", "Pro-League"):    "split2-league",
    ("Y6-Split2", "ALGS-Playoffs"): "vegas",
    ("Y6-Split2", "LCQ"):           "lcq",
    ("Y6-Split2", "ENC-Qualifiers"): "enc",
}
STAGE_ORDER = ["split1-league", "ewc", "plq", "split2-league", "vegas", "lcq", "enc"]
STAGE_LABEL = {
    "split1-league": ("Split 1 联赛", "Split 1 League"),
    "ewc":           ("EWC 季后赛", "EWC Playoffs"),
    "plq":           ("PLQ", "PLQ"),
    "split2-league": ("Split 2 联赛", "Split 2 League"),
    "vegas":         ("拉斯维加斯 LAN", "Las Vegas LAN"),
    "lcq":           ("LCQ", "LCQ"),
    "enc":           ("ENC 预选", "ENC Qualifiers"),
}

LEAGUE_LABEL = {
    "Pro-League":      ("职业联赛", "Pro League"),
    "ALGS-Playoffs":   ("季后赛", "Playoffs"),
    "PLQ":             ("职业联赛资格赛", "Pro League Qualifier"),
    "ENC-Qualifiers":  ("ENC 预选", "ENC Qualifiers"),
    "LCQ":             ("最后机会赛", "Last Chance Qualifier"),
}
# Chinese esports spelling: EMEA is never expanded, Global is 国际赛.
REGION_LABEL = {
    "NA":     ("北美", "NA"),
    "EMEA":   ("EMEA", "EMEA"),
    "APAC_N": ("亚太北", "APAC N"),
    "APAC_S": ("亚太南", "APAC S"),
    "Global": ("国际赛", "Global"),
}
MAP_ZH_FALLBACK = {
    "mp_rr_desertlands_hu": "世界尽头",
    "mp_rr_tropic_island_mu2": "风暴点",
    "mp_rr_district": "电力区域",
    "mp_rr_olympus_mu3": "奥林匹斯",
}

rings6 = json.loads((ROOT / "data" / "rings6.json").read_text(encoding="utf-8"))
poi = json.loads((ROOT / "data" / "poi_anchors.json").read_text(encoding="utf-8"))
i18n_path = ROOT / "data" / "poi_i18n.json"
if not i18n_path.exists():
    sys.exit("missing data/poi_i18n.json — the POI translation table is required")
poi_i18n = json.loads(i18n_path.read_text(encoding="utf-8"))

# ------------------------------------------------ inject zh-CN POI names ---
missing_zh = []
for code, m in poi["maps"].items():
    for p in m["pois"]:
        zh = poi_i18n.get(p["name"])
        if not zh:
            if code in MAPS_IN_SCOPE:
                missing_zh.append(p["name"])
            continue
        p["name_zh"] = zh
    if code in MAP_ZH_FALLBACK:
        m["name_zh"] = MAP_ZH_FALLBACK[code]
if missing_zh:
    sys.exit("poi_i18n.json is missing %d in-scope POIs: %s"
             % (len(missing_zh), ", ".join(missing_zh)))

# keep the on-disk anchor file in sync so every other script sees the same names
(ROOT / "data" / "poi_anchors.json").write_text(
    json.dumps(poi, ensure_ascii=False, indent=1), encoding="utf-8")


def point_in_poly(px, py, poly):
    inside = False
    n = len(poly)
    j = n - 1
    for i in range(n):
        xi, yi = poly[i]; xj, yj = poly[j]
        if ((yi > py) != (yj > py)) and (px < (xj - xi) * (py - yi) / (yj - yi + 1e-12) + xi):
            inside = not inside
        j = i
    return inside


def nearest_poi(x, y, pois):
    best, bd = None, 1e18
    for p in pois:
        d = math.hypot(p["x"] - x, p["y"] - y)
        if d < bd: bd, best = d, p
    return best, bd


def assign(x, y, pois):
    """POI containing the point, else the nearest by centroid."""
    for p in pois:
        if point_in_poly(x, y, p["polygon"]):
            return p, 0.0, True
    p, d = nearest_poi(x, y, pois)
    return p, d, False


def derive_day(rec, order_by_group):
    """Real match day, derived from the date ladder.

    ALS's own index puts every Pro-League game under `Finals/Finals`
    (691 of 957 records share that URL tail), so the scraped `day` field is
    useless for regular-season cards.  A competition day is a calendar date
    within one stage + region, so number them from the earliest date instead.
    Keep `Finals` only for the genuinely final day of a bracket stage.
    """
    key = (rec["split"], rec["league"], rec["region"])
    days = order_by_group.get(key) or []
    d = rec.get("date") or ""
    if d in days:
        return "Day%d" % (days.index(d) + 1), len(days)
    return "Day?", len(days) or 1


# ------------------------------------------------------------- filtering ---
kept, dropped = [], collections.Counter()
for rec in rings6["matches"]:
    why = None
    if rec["map"] not in MAPS_IN_SCOPE:
        why = "map_out_of_scope"
    elif rec["split"] not in SPLITS_IN_SCOPE:
        why = "split_out_of_scope"
    elif CHALLENGER_RE.search(str(rec.get("league")) + " " + str(rec.get("stage"))):
        why = "challenger_circuit"
    elif rec["league"] in LEAGUES_EXCLUDED:
        why = "league_out_of_scope"
    elif not (DATE_FROM <= rec.get("date", "") <= DATE_TO):
        why = "date_out_of_scope"
    elif rec.get("max_ring", 0) > MAX_RING_ALLOWED:
        why = "bad_max_ring"
    if why:
        dropped[why] += 1
        continue
    kept.append(rec)

out = {
    "generated_by": "scripts/build_app_data.py",
    "coordinate_system": "apex_world_16384",
    "scope": {},
    "maps": {},
    "matches": [],
}

for code in MAPS_IN_SCOPE:
    m = poi["maps"][code]
    out["maps"][code] = {
        "name_en": m["name_en"],
        "name_zh": m["name_zh"],
        "pois": [{"id": p["id"], "name": p["name"], "name_zh": p["name_zh"],
                  "x": p["x"], "y": p["y"], "polygon": p["polygon"]}
                 for p in m["pois"]],
    }

# date ladder per (split, league, region) -> the real competition days
_dates = collections.defaultdict(set)
for rec in kept:
    if rec.get("date"):
        _dates[(rec["split"], rec["league"], rec["region"])].add(rec["date"])
DAY_ORDER = {k: sorted(v) for k, v in _dates.items()}

poi_by_map = {c: m["pois"] for c, m in poi["maps"].items()}
missing = collections.Counter()
for rec in kept:
    pois = poi_by_map.get(rec["map"], [])
    rr = []
    for z in rec["rings"]:
        p, d, inside = assign(z["x"], z["y"], pois)
        if not inside:
            missing[rec["map"]] += 1
        rr.append({
            "l": z["level"],
            "x": round(z["x"], 1), "y": round(z["y"], 1),
            "r": round(z["r"], 1),
            "poi": p["name"] if p else None,
            "poi_zh": p["name_zh"] if p else None,
            "poi_id": p["id"] if p else None,
            "poi_d": round(d, 1), "poi_inside": inside,
        })
    tag = STAGE_MAP.get((rec["split"], rec["league"]), "")
    day_label, n_days = derive_day(rec, DAY_ORDER)
    out["matches"].append({
        "id": rec["match_id"], "map": rec["map"], "map_name": rec["map_name"],
        "split": rec["split"], "league": rec["league"], "region": rec["region"],
        "stage_tag": tag,
        "stage": rec["stage"], "day": day_label, "n_days": n_days,
        "date": rec["date"],
        "winner": rec["winner_team"], "max_ring": rec["max_ring"],
        "rings": rr,
    })

# ---------------------------------------------------------- scope header ---
lc = collections.Counter(m["league"] for m in out["matches"])
rc = collections.Counter(m["region"] for m in out["matches"])
mc = collections.Counter(m["map"] for m in out["matches"])
dates = sorted(m["date"] for m in out["matches"] if m.get("date"))
stage_rows = []
for tag in STAGE_ORDER:
    rows = [m for m in out["matches"] if m.get("stage_tag") == tag]
    if not rows:
        continue
    ds = sorted(r["date"] for r in rows if r.get("date"))
    zh, en = STAGE_LABEL[tag]
    stage_rows.append({"id": tag, "zh": zh, "en": en, "n": len(rows),
                       "date_from": ds[0], "date_to": ds[-1],
                       "maps": dict(collections.Counter(r["map"] for r in rows))})

out["scope"] = {
    "season": "2026",
    "split": "Y6",
    "date_from": dates[0], "date_to": dates[-1],
    "excluded_leagues": sorted(LEAGUES_EXCLUDED),
    "n_matches": len(out["matches"]),
    "n_ring_records": sum(len(m["rings"]) for m in out["matches"]),
    "n_pois": sum(len(v["pois"]) for v in out["maps"].values()),
    "stage_tags": stage_rows,
    "leagues": [{"id": k, "n": v,
                 "zh": LEAGUE_LABEL.get(k, (k, k))[0],
                 "en": LEAGUE_LABEL.get(k, (k, k))[1]}
                for k, v in sorted(lc.items(), key=lambda x: -x[1])],
    "regions": [{"id": k, "n": v,
                 "zh": REGION_LABEL.get(k, (k, k))[0],
                 "en": REGION_LABEL.get(k, (k, k))[1]}
                for k, v in sorted(rc.items(), key=lambda x: -x[1])],
    "maps": {k: v for k, v in mc.items()},
}

payload = json.dumps(out, ensure_ascii=False, separators=(",", ":"))
p = ROOT / "app" / "data.json"
p.parent.mkdir(parents=True, exist_ok=True)
p.write_text(payload, encoding="utf-8")
# file:// friendly twin so the pages open on a double click with no server
(ROOT / "app" / "data.js").write_text(
    "/* auto-generated by scripts/build_app_data.py — do not edit */\n"
    "window.RING_DATA=" + payload + ";\n", encoding="utf-8")

print(f"matches={len(out['matches'])}  rings={out['scope']['n_ring_records']}  "
      f"size={p.stat().st_size/1024:.0f} KB")
print("dropped:", dict(dropped))
print(f"window: {dates[0]} -> {dates[-1]}  season=2026  "
      f"excluded={sorted(LEAGUES_EXCLUDED)}  CC={0}")
print("stages:")
for r in stage_rows:
    print("  %-14s %3d  %s -> %s  maps=%s"
          % (r["id"], r["n"], r["date_from"], r["date_to"],
             {k.split("_")[-1]: v for k, v in r["maps"].items()}))
print("leagues:", dict(lc))
print("regions:", dict(rc))
print("maps:", dict(mc))
assert not any(CHALLENGER_RE.search(str(m.get("league", "")) + str(m.get("stage", "")))
               for m in out["matches"]), "Challenger Circuit leaked into the app scope"
print("rings outside every POI polygon (nearest used):", dict(missing))
for code, m in out["maps"].items():
    print(f"  {code:26s} {m['name_en']:14s} POIs={len(m['pois'])}")