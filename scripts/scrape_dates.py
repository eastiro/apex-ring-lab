import requests, re, json, sys, time, html as H_
from pathlib import Path
sys.stdout.reconfigure(encoding="utf-8")
ROOT = Path(__file__).resolve().parent.parent
H = {"User-Agent":"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
     "Accept":"text/html,*/*","Accept-Language":"en-US,en;q=0.9"}
s = requests.Session(); s.headers.update(H)

targets = [
 ("Y4-Split2","ALGS-Championships","Global"),
 ("Y5-Split1","ALGS-Playoffs","Global"),
 ("Y5-Split2","ALGS-Championships","Global"),
 ("Y5-Split2","ALGS-Playoffs","Global"),
 ("Y6-Split1","ALGS-Playoffs","Global"),
 ("Y6-Split2","ALGS-Playoffs","Global"),
 ("Y6-Split2","ALGS-Championships","Global"),
 ("Y6-Split2","Pro-League","NA"),
 ("Y6-Split1","Pro-League","NA"),
]
out = {}
for split, league, region in targets:
    u = f"https://apexlegendsstatus.com/algs/{split}/{league}/{region}/Overview"
    try:
        r = s.get(u, timeout=60)
        if r.status_code != 200:
            print(f"{split} {league} {region}: HTTP {r.status_code}"); continue
        t = H_.unescape(r.text)
        ts = sorted(set(re.findall(r'creation_timestamp"?\s*:\s*"?(20\d\d-\d\d-\d\d)', t)))
        games = sorted(set(re.findall(r'/algs/game/([a-f0-9]{32})', t)))
        out[f"{split}|{league}|{region}"] = {"n_games": len(games), "dates": ts}
        print(f"{split:10s} {league:20s} {region:8s} games={len(games):4d}  {ts[0] if ts else '?'} .. {ts[-1] if ts else '?'}  ({len(ts)} stamps)")
    except Exception as e:
        print(split, league, region, "ERR", repr(e)[:80])
    time.sleep(1)
(ROOT/"data"/"stage_dates.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
