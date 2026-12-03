"""Map every ALGS gameId -> (split, league, region, stage, day, group, date, game title).

Walks selectionAvailability so we only touch pages that exist, then pulls the
per-group pages which embed a data-mapping of gameId -> 'Game #N'.
Dates come from the posting timestamps present on the stage pages.
"""
import requests, json, re, sys, time
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
ROOT = Path(__file__).resolve().parent.parent
BASE = "https://apexlegendsstatus.com"
H = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
     "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
     "Accept-Language": "en-US,en;q=0.9"}

SPLITS = ["Y6-Split2", "Y6-Split1"]
LEAGUES = ["ALGS-Championships", "ALGS-Playoffs", "Pro-League", "LCQ", "PLQ", "ENC-Qualifiers"]
REGIONS = ["Global", "NA", "EMEA", "APAC_N", "APAC_S", "SA"]

s = requests.Session(); s.headers.update(H)

def get(url, tries=3):
    for i in range(tries):
        try:
            r = s.get(url, timeout=60)
            if r.status_code == 200:
                return r.text
        except Exception:
            pass
        time.sleep(2 + i * 3)
    return None

index = {}
def record(gid, **meta):
    if gid not in index:
        index[gid] = meta
    else:
        index[gid].update({k: v for k, v in meta.items() if v})

def harvest_page(html, **meta):
    """A stage/group page carries data-mapping={\"<hash>\":\"Game #N\"}."""
    for m in re.finditer(r'data-mapping=\'(\{.*?\})\'', html):
        try:
            mp = json.loads(m.group(1))
        except Exception:
            continue
        for gid, title in mp.items():
            if re.fullmatch(r"[a-f0-9]{32}", gid):
                record(gid, **meta, game_title=title)
    # also catch plain replay links in case mapping is absent
    for gid in set(re.findall(r"/algs/game/([a-f0-9]{32})", html)):
        record(gid, **meta)

for split in SPLITS:
    for league in LEAGUES:
        regions = ["Global"] if league.startswith("ALGS") else REGIONS
        for region in regions:
            av = get(f"{BASE}/algs/api/selectionAvailability?split={split}&region={region}&league={league}")
            if not av:
                continue
            try:
                av = json.loads(av)
            except Exception:
                continue
            stages = [x for x in av.get("availableStages", []) if x != "Overview"]
            if not stages:
                continue
            print(f"{split} {league} {region}: {stages}", flush=True)
            for stage in stages:
                days = av.get("availableDays", {}).get(stage, [])
                for day in days:
                    if day == "Overview":
                        continue
                    groups = av.get("availableGroups", {}).get(day, [])
                    paths = []
                    if groups:
                        for g in groups:
                            paths.append(f"/algs/{split}/{league}/{region}/{stage}/{day}/{g}")
                    else:
                        paths.append(f"/algs/{split}/{league}/{region}/{stage}/{day}")
                    for p in paths:
                        html = get(BASE + p)
                        if not html:
                            continue
                        st = stage if stage != "Finals" else "Finals"
                        dd = day
                        gg = p.rsplit("/", 1)[-1] if len(p.rsplit("/", 1)[-1]) <= 20 else ""
                        harvest_page(html, split=split, league=league, region=region,
                                     stage=st, day=dd, group=gg, source_url=p)
            # always also grab the league Overview page (it lists dates + all games)
            html = get(f"{BASE}/algs/{split}/{league}/{region}/Overview")
            if html:
                harvest_page(html, split=split, league=league, region=region, stage="Overview")

out = ROOT / "data" / "tournament_index.json"
out.write_text(json.dumps(index, ensure_ascii=False, indent=0), encoding="utf-8")
print(f"\nindexed {len(index)} games -> {out}")
import collections
print("by split:", dict(collections.Counter(v.get("split") for v in index.values())))
