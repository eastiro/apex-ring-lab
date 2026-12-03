"""Faster harvest: parallel sessions, dedupe by gameId, merge into existing file.

Each worker keeps its own requests.Session (cookies are per-session), so
startGame/getRandomRing/submitGuess stay consistent.
"""
import sys, json, time, threading, queue
from pathlib import Path
import requests

sys.stdout.reconfigure(encoding="utf-8")

H = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": "https://apexlegendsstatus.com/algs/ring-guessr",
    "X-Requested-With": "XMLHttpRequest",
    "Content-Type": "application/json",
}
B = "https://apexlegendsstatus.com/algs/ringguesser/api"
TARGET = int(sys.argv[1]) if len(sys.argv) > 1 else 1500
WORKERS = int(sys.argv[2]) if len(sys.argv) > 2 else 6

OUT = Path("raw/final_rings.json")
lock = threading.Lock()
recs = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else []
seen = {r["game_id"] for r in recs if r.get("game_id")}
print(f"start: {len(recs)} records, target {TARGET}, workers {WORKERS}", flush=True)

stats = {"new": 0, "dup": 0, "err": 0}


def worker(wid: int, stop: threading.Event):
    s = requests.Session()
    s.headers.update(H)
    try:
        s.get("https://apexlegendsstatus.com/algs/ring-guessr", timeout=40)
    except Exception:
        pass

    while not stop.is_set():
        with lock:
            if len(recs) >= TARGET:
                stop.set()
                return
        try:
            sg = s.get(f"{B}/startGame?mode=ALGS", timeout=25).json()
            tok = sg.get("token")
            if not tok:
                time.sleep(1.2)
                continue
            d = s.get(f"{B}/getRandomRing?mode=ALGS&token={tok}", timeout=25).json()
            if not d.get("success"):
                time.sleep(0.9)
                continue
            g = s.post(f"{B}/submitGuess",
                       data=json.dumps({"token": tok, "round": 1, "guessX": 8000,
                                        "guessY": 8000, "time": 0, "mode": "ALGS"}),
                       timeout=25).json()
            try:
                s.post(f"{B}/endGame", data=json.dumps({"token": tok, "mode": "ALGS"}), timeout=12)
            except Exception:
                pass

            gid = g.get("gameId")
            fr = g.get("finalRing")
            if not gid or not fr:
                with lock:
                    stats["err"] += 1
                continue
            with lock:
                if gid in seen:
                    stats["dup"] += 1
                    dup = True
                else:
                    seen.add(gid)
                    recs.append({
                        "game_id": gid,
                        "game_desc": g.get("gameDesc", ""),
                        "map": d["map"],
                        "hint_rings": d["rings"],
                        "final_ring": fr,
                    })
                    stats["new"] += 1
                    dup = False
                    if len(recs) % 40 == 0:
                        OUT.write_text(json.dumps(recs, ensure_ascii=False), encoding="utf-8")
                        print(f"  {len(recs)}/{TARGET} dup={stats['dup']} "
                              f"{g.get('gameDesc','')[:52]}", flush=True)
            if dup:
                time.sleep(0.25)
        except Exception:
            with lock:
                stats["err"] += 1
            time.sleep(0.8)


stop = threading.Event()
ths = [threading.Thread(target=worker, args=(i, stop), daemon=True) for i in range(WORKERS)]
for t in ths:
    t.start()
for t in ths:
    t.join()

OUT.write_text(json.dumps(recs, ensure_ascii=False), encoding="utf-8")

from collections import Counter
print(f"\nFINAL: {len(recs)} records  new={stats['new']} dup={stats['dup']} err={stats['err']}")
print("maps:", Counter(r["map"] for r in recs))
