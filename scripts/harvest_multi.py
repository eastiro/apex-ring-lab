"""Parallel harvest across N independent Edge profiles (each has its own grant).

Rate limit is per browser-session, not per IP: one captcha solve == 2 requests.
So each worker loops solve->2 games->solve. Work is claimed from a shared file
so workers never duplicate, and the whole thing is resumable.
"""
import asyncio, json, sys, time, os
from pathlib import Path
from playwright.async_api import async_playwright

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "raw" / "replay"; OUT.mkdir(parents=True, exist_ok=True)
BASE = "https://algs-replay-api.apexlegendsstatus.com"
PORTS = [int(x) for x in (sys.argv[1].split(",") if len(sys.argv) > 1 else ["9222", "9223", "9225", "9226"])]
PER_GRANT = 2
LOG = OUT / "_multi_log.jsonl"

queue = json.loads((ROOT / "data" / "harvest_queue_full.json").read_text(encoding="utf-8"))
ALL = [q["match_id"] for q in queue]

def have():
    return {f.name.split("__")[0] for f in OUT.glob("*__winnerjourney.json") if f.stat().st_size > 5000}

JS = """async (a)=>{try{const r=await fetch(a.base+'/'+a.gid+'/api/winnerjourney',{credentials:'include'});
const t=await r.text();return {s:r.status,l:t.length,b:(r.status===200&&t.length>2000)?t:''};}
catch(e){return {s:-1,l:0,b:'',e:String(e)};}}"""

async def solve(pg, budget=200):
    t0 = time.time(); last = 0
    while time.time() - t0 < budget:
        if time.time() - last > 5:
            for fr in pg.frames:
                if "challenges.cloudflare.com" in (fr.url or ""):
                    try:
                        el = await fr.frame_element(); box = await el.bounding_box()
                        if box:
                            cx, cy = box["x"] + 28, box["y"] + box["height"] / 2
                            await pg.mouse.move(cx - 150, cy - 60); await pg.wait_for_timeout(200)
                            await pg.mouse.move(cx, cy, steps=20); await pg.wait_for_timeout(300)
                            await pg.mouse.click(cx, cy); last = time.time()
                    except Exception:
                        pass
        await asyncio.sleep(1.6)
        try:
            b = await pg.inner_text("body")
            if "READY - MATCH" in b or "PLAY DEMO" in b or "PLAY" in b[:400]:
                if "READY" in b or "PLAY DEMO" in b:
                    return True, time.time() - t0
        except Exception:
            pass
    return False, time.time() - t0

worker_stats = {}

async def worker(port):
    name = f"w{port}"
    worker_stats[name] = {"got": 0, "rounds": 0}
    try:
        async with async_playwright() as p:
            br = await p.chromium.connect_over_cdp(f"http://127.0.0.1:{port}")
            ctx = br.contexts[0]
            pg = ctx.pages[0] if ctx.pages else await ctx.new_page()
            while True:
                h = have()
                todo = [g for g in ALL if g not in h]
                if not todo:
                    print(f"[{name}] queue complete", flush=True); break
                seed = todo[0]
                try:
                    await pg.goto(f"https://algswj.apexlegendsstatus.com/{seed}",
                                  wait_until="domcontentloaded", timeout=90000)
                except Exception:
                    await asyncio.sleep(3); continue
                ok, secs = await solve(pg)
                if not ok:
                    await asyncio.sleep(3); continue
                got = 0
                for g in todo[:PER_GRANT * 2]:
                    r = await pg.evaluate(JS, {"base": BASE, "gid": g})
                    if r["b"]:
                        (OUT / f"{g}__winnerjourney.json").write_text(r["b"], encoding="utf-8")
                        got += 1
                        worker_stats[name]["got"] += 1
                    if got >= PER_GRANT:
                        break
                    await asyncio.sleep(1.0)
                worker_stats[name]["rounds"] += 1
                if got:
                    print(f"[{name}] +{got} solve={secs:.0f}s total={len(have())}/{len(ALL)}", flush=True)
                    with open(LOG, "a", encoding="utf-8") as f:
                        f.write(json.dumps({"w": name, "got": got, "t": time.time()}) + "\n")
            await br.close()
    except Exception as e:
        print(f"[{name}] died: {repr(e)[:120]}", flush=True)

async def monitor():
    t0 = time.time()
    while True:
        await asyncio.sleep(60)
        n = len(have())
        el = (time.time() - t0) / 60
        print(f"=== {n}/{len(ALL)}  ({el:.1f}m)  workers={ {k:v['got'] for k,v in worker_stats.items()} }", flush=True)
        if n >= len(ALL):
            break

async def main():
    print(f"workers={PORTS}  have={len(have())}  todo={len(ALL)-len(have())}", flush=True)
    await asyncio.gather(*[worker(p) for p in PORTS], monitor())

asyncio.run(main())
