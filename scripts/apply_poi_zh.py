"""Apply a reviewed schinese POI-name proposal to every derived artefact.

    python scripts/apply_poi_zh.py                 # dry run, prints the diff
    python scripts/apply_poi_zh.py --write         # apply + rebuild

Pipeline (single source of truth = data/_poi_zh_proposal.json):

    data/_poi_zh_proposal.json
        -> data/poi_i18n.json          {"English": "简体中文"}
        -> data/poi_i18n_notes.json    {"English": {conf, src, is_dgs_subzone}}
        -> scripts/build_app_data.py   rewrites data/poi_anchors.json,
                                       app/data.json, app/data.js
        -> data/ml/pois.json           names patched in place (polygons kept)

data/ml/pois.json is patched rather than regenerated: the polygons and areas
are byte-identical to app/data.json, and a full `rasters.py build` would
re-rasterise every map feature for no reason.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PROPOSAL = ROOT / "data" / "_poi_zh_proposal.json"
I18N = ROOT / "data" / "poi_i18n.json"
NOTES = ROOT / "data" / "poi_i18n_notes.json"
ANCHORS = ROOT / "data" / "poi_anchors.json"
POIS_ML = ROOT / "data" / "ml" / "pois.json"
APP_DATA = ROOT / "app" / "data.json"

MAP_ORDER = [
    "mp_rr_desertlands_hu",
    "mp_rr_tropic_island_mu2",
    "mp_rr_district",
    "mp_rr_olympus_mu3",
]


def load(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def dump(path: Path, obj) -> None:
    path.write_text(
        json.dumps(obj, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
    )


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--write", action="store_true", help="apply and rebuild")
    ap.add_argument("--proposal", default=str(PROPOSAL))
    args = ap.parse_args()

    prop = load(Path(args.proposal))
    anchors = load(ANCHORS)["maps"]
    old = load(I18N)
    old_notes = load(NOTES) if NOTES.exists() else {}

    # ---- structural validation -------------------------------------------------
    errors: list[str] = []
    seen: dict[str, str] = {}
    total = 0
    for code in MAP_ORDER:
        if code not in prop["maps"]:
            errors.append(f"proposal missing map {code}")
            continue
        rows = prop["maps"][code]["pois"]
        anchor_names = [p["name"] for p in anchors[code]["pois"]]
        if len(rows) != len(anchor_names):
            errors.append(
                f"{code}: proposal has {len(rows)} POIs, anchors has {len(anchor_names)}"
            )
        got = [r["en"] for r in rows]
        if sorted(got) != sorted(anchor_names):
            miss = set(anchor_names) - set(got)
            extra = set(got) - set(anchor_names)
            if miss:
                errors.append(f"{code}: missing from proposal: {sorted(miss)}")
            if extra:
                errors.append(f"{code}: unknown POI in proposal: {sorted(extra)}")
        for r in rows:
            total += 1
            if r["en"] in seen:
                errors.append(f"duplicate POI across maps: {r['en']}")
            seen[r["en"]] = code
            for k in ("en", "zh_old", "zh_new", "conf", "src"):
                if not r.get(k):
                    errors.append(f"{code}/{r.get('en')}: empty field {k}")
            if r.get("conf") not in ("high", "medium", "low"):
                errors.append(f"{code}/{r.get('en')}: bad conf {r.get('conf')!r}")

    if errors:
        print("PROPOSAL REJECTED")
        for e in errors:
            print("  -", e)
        return 2

    missing_old = [n for n in seen if n not in old]
    if missing_old:
        print("PROPOSAL REJECTED — not in current poi_i18n.json:", missing_old)
        return 2

    # ---- build the new tables --------------------------------------------------
    new_i18n: dict[str, str] = {}
    new_notes: dict[str, dict] = {}
    changed: list[tuple[str, str, str, str, str]] = []   # en, old, new, conf, src
    same = 0
    dgs = 0
    for code in MAP_ORDER:
        for r in prop["maps"][code]["pois"]:
            en = r["en"]
            zh_old = old[en]
            zh_new = r["zh_new"].strip()
            new_i18n[en] = zh_new
            note = {
                "conf": r["conf"],
                "src": r["src"],
                "is_dgs_subzone": bool(r.get("is_dgs_subzone")),
            }
            new_notes[en] = note
            if note["is_dgs_subzone"]:
                dgs += 1
            if zh_new != zh_old:
                changed.append((en, zh_old, zh_new, r["conf"], code))
            else:
                same += 1

    # keep any extra keys that exist today but are out of scope, so a partial
    # proposal can never silently drop a translation
    for k, v in old.items():
        new_i18n.setdefault(k, v)
    for k, v in old_notes.items():
        if k not in new_notes and isinstance(v, dict):
            new_notes.setdefault(k, v)

    print(f"POIs checked : {total}")
    print(f"unchanged    : {same}")
    print(f"changed      : {len(changed)}")
    print(f"dgs subzones : {dgs}")
    if changed:
        print("\n{:<26} {:<16} -> {:<16} {}".format("English", "before", "after", "conf"))
        print("-" * 74)
        for en, a, b, conf, _code in changed:
            print(f"{en:<26} {a:<16} -> {b:<16} {conf}")

    low = [k for k, v in new_notes.items() if v["conf"] == "low"]
    if low:
        print(f"\nlow-confidence ({len(low)}): {', '.join(sorted(low))}")

    if not args.write:
        print("\ndry run — pass --write to apply")
        return 0

    # ---- write -----------------------------------------------------------------
    dump(I18N, dict(sorted(new_i18n.items(), key=lambda kv: kv[0].lower())))
    dump(NOTES, dict(sorted(new_notes.items(), key=lambda kv: kv[0].lower())))
    print(f"\nwrote {I18N.relative_to(ROOT)} and {NOTES.relative_to(ROOT)}")

    # build_app_data.py injects name_zh into poi_anchors.json / data.json / data.js
    r = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "build_app_data.py")],
        cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8",
    )
    print(r.stdout.strip()[-1500:])
    if r.returncode != 0:
        print(r.stderr[-3000:], file=sys.stderr)
        return r.returncode

    # ---- patch data/ml/pois.json names in place --------------------------------
    app = load(APP_DATA)
    ml = load(POIS_ML)
    patched = 0
    for code, m in app["maps"].items():
        if code not in ml:
            continue
        by_name = {p["name"]: p for p in ml[code]["pois"]}
        for p in m["pois"]:
            tgt = by_name.get(p["name"])
            if tgt is None:
                continue
            if tgt.get("name_zh") != p.get("name_zh"):
                patched += 1
            tgt["name_zh"] = p.get("name_zh", "")
        ml[code]["name_zh"] = m.get("name_zh", ml[code].get("name_zh", ""))
    dump(POIS_ML, ml)
    print(f"patched {patched} zh names in {POIS_ML.relative_to(ROOT)}")

    # ---- verify every surface agrees -------------------------------------------
    anchors2 = load(ANCHORS)["maps"]
    ml2 = load(POIS_ML)
    app2 = load(APP_DATA)
    bad = []
    for code in MAP_ORDER:
        for p in anchors2[code]["pois"]:
            want = new_i18n[p["name"]]
            if p.get("name_zh") != want:
                bad.append(f"anchors {code}/{p['name']}: {p.get('name_zh')} != {want}")
        for p in ml2[code]["pois"]:
            want = new_i18n[p["name"]]
            if p.get("name_zh") != want:
                bad.append(f"ml/pois {code}/{p['name']}: {p.get('name_zh')} != {want}")
        for p in app2["maps"][code]["pois"]:
            want = new_i18n[p["name"]]
            if p.get("name_zh") != want:
                bad.append(f"app/data {code}/{p['name']}: {p.get('name_zh')} != {want}")
    if bad:
        print("\nCROSS-FILE MISMATCH:")
        for b in bad[:40]:
            print("  -", b)
        return 3

    print("\nALL SURFACES AGREE: poi_i18n == poi_anchors == app/data.json == ml/pois.json")
    print("restart server.py to pick up the new POI names in the ML payload")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
