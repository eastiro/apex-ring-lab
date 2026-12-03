"""HTTP-only replay harvester using the human-cleared cf_clearance_replay cookie.

429 == rate limit, not denial. We back off and retry; every payload is saved.
"""
import requests, json, sys, time, random
from pathlib import Path
sys.stdout.reconfigure(encoding="utf-8")
ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "raw" / "replay"
BASE = "https://algs-replay-api.apexlegendsstatus.com"

sess = json.loads((OUT / "cookies_after_verify.json").read_text(encoding="utf-8"))
jar = {}
for c in sess:
    if "apexlegendsstatus" in c["domain"]:
        jar[c["name"]] = c["value"]
print("cookies loaded:", list(jar))

s = requests.Session()
s.cookies.update(jar)
s.headers.update({
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36 Edg/158.0.0.0",
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9",
    "Origin": "https://algswj.apexlegendsstatus.com",
    "Referer": "https://algswj.apexlegendsstatus.com/",
})

idx = json.loads((ROOT / "data" / "tournament_index.json").read_text(encoding="utf-8"))
ALL = list(idx.keys())
done = {f.name.split("__")[0] for f in OUT.glob("*__winnerjourney.json") if f.stat().st_size > 5000}
TODO = [g for g in ALL if g not in done]
print(f"index={len(ALL)} done={len(done)} todo={len(TODO)}")

def fetch(gid, tries=3):
    url = f"{BASE}/{gid}/api/winnerjourney"
    for attempt in range(tries):
        try:
            r = s.get(url, timeout=90)
            if r.status_code == 200 and len(r.text) > 5000:
                return r.text
            if r.status_code == 429:
                return None, "429"
            return None, str(r.status_code)
        except Exception as e:
            time.sleep(2 + attempt * 3)
    return None, "timeout"

ok = fail = 0
consec429 = 0
t0 = time.time()
for i, gid in enumerate(TODO):
    body, err = fetch(gid)
    if body:
        (OUT / f"{gid}__winnerjourney.json").write_text(body, encoding="utf-8")
        ok += 1; consec429 = 0
        time.sleep(0.7 + random.random() * 0.5)
    else:
        fail += 1
        if err == "429":
            consec429 += 1
            time.sleep(min(2 + consec429 * 2, 20))
        else:
            time.sleep(0.5)
    if (i + 1) % 10 == 0:
        print(f"[{i+1}/{len(TODO)}] ok={ok} fail={fail} last={err} {time.time()-t0:.0f}s", flush=True)
    if consec429 >= 8:
        print("!! sustained 429 -> cookie/limit exhausted, stopping", flush=True)
        break
print(f"DONE ok={ok} fail={fail} total_saved={len(list(OUT.glob('*__winnerjourney.json')))}")
