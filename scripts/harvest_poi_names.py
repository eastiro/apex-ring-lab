"""Harvest the official POI name list per map from ALS game pages.

ALS renders a `pois-stats` table listing every POI by its canonical name for
the current map version, which is exactly the naming the pros use.
"""
import requests, re, json, sys, time, html as H
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "raw" / "poi_names"; OUT.mkdir(parents=True, exist_ok=True)

HDR = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                     "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
       "Accept": "text/html,application/xhtml+xml,*/*;q=0.8",
       "Accept-Language": "en-US,en;q=0.9"}

# one game page per map (full path form works, short form is Cloudflare-gated)
GAMES = {
    "mp_rr_desertlands_hu": "Y6-Split2/Pro-League/NA/GroupStage/Day1/AvB",
    "mp_rr_tropic_island_mu2": "Y6-Split2/Pro-League/NA/GroupStage/Day1/AvB",
    "mp_rr_district": "Y5-Split2/ALGS-Championships/Global/Finals/Finals",
}

s = requests.Session(); s.headers.update(HDR)


def poi_names_from(html_text):
    """Extract {map_name: [poi names]} from every pois-stats table on the page."""
    t = H.unescape(html_text)
    out = {}
    # each block: <h2 class="algs-table_subtitle">MAP</h2> ... table ... rows
    for m in re.finditer(r'<h2 class="algs-table_subtitle">([^<]+)</h2>(.{0,40000}?)</table>',
                         t, re.S):
        mapname = m.group(1).strip()
        body = m.group(2)
        names = re.findall(r'fa\.png"\s*/>\s*([^<]+)</p>', body)
        names = [n.strip() for n in names if n.strip()]
        if names:
            out.setdefault(mapname, [])
            for n in names:
                if n not in out[mapname]:
                    out[mapname].append(n)
    return out


all_names = {}
for code, path in GAMES.items():
    url = f"https://apexlegendsstatus.com/algs/{path}"
    for attempt in range(3):
        try:
            r = s.get(url, timeout=90)
            if r.status_code == 200:
                got = poi_names_from(r.text)
                print(f"{code}: {len(got)} map blocks, {sum(len(v) for v in got.values())} names")
                for k, v in got.items():
                    all_names.setdefault(k, [])
                    for n in v:
                        if n not in all_names[k]:
                            all_names[k].append(n)
                (OUT / f"{code}.html").write_text(r.text, encoding="utf-8")
                break
            print(f"  {code}: HTTP {r.status_code}")
        except Exception as e:
            print(f"  {code}: {repr(e)[:70]}")
        time.sleep(3)

(OUT / "names.json").write_text(json.dumps(all_names, ensure_ascii=False, indent=1),
                                encoding="utf-8")
print("\n=== collected ===")
for k, v in all_names.items():
    print(f"{k}: {len(v)}")
    for n in v:
        print(f"   {n}")
