"""Fully automated loop: reload -> auto-solve Turnstile -> pull 2 games -> repeat.

Hard limit discovered: one captcha grant = exactly 2 winnerjourney requests,
independent of spacing. So the loop trades captcha solves for data.
"""
import asyncio, json, sys, time
from pathlib import Path
from playwright.async_api import async_playwright

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "raw" / "replay"; OUT.mkdir(parents=True, exist_ok=True)
BASE = "https://algs-replay-api.apexlegendsstatus.com"
PER_GRANT = 2
LOG = OUT / "_harvest_log.jsonl"

queue = json.loads((ROOT / "data" / "harvest_queue.json").read_text(encoding="utf-8"))
IDS = [q["match_id"] for q in queue]

def saved():
    return {f.name.split("__")[0] for f in OUT.glob("*__winnerjourney.json") if f.stat().st_size > 5000}

JS = """async (a)=>{try{const r=await fetch(a.base+'/'+a.gid+'/api/winnerjourney',{credentials:'include'});
const t=await r.text();return {s:r.status,l:t.length,b:(r.status===200&&t.length>2000)?t:''};}
catch(e){return {s:-1,l:0,b:''};}}"""

async def solve(pg, budget=260):
    t0 = time.time()
    last = 0
    while time.time() - t0 < budget:
        if time.time() - last > 6:
            for fr in pg.frames:
                if "challenges.cloudflare.com" in (fr.url or ""):
                    try:
                        el = await fr.frame_element()
                        box = await el.bounding_box()
                        if box:
                            cx, cy = box["x"] + 28, box["y"] + box["height"] / 2
                            await pg.mouse.move(cx - 150, cy - 60)
                            await pg.wait_for_timeout(220)
                            await pg.mouse.move(cx, cy, steps=22)
                            await pg.wait_for_timeout(320)
                            await pg.mouse.click(cx, cy)
                            last = time.time()
                    except Exception:
                        pass
        await asyncio.sleep(2)
        try:
            b = await pg.inner_text("body")
            if "READY - MATCH" in b or "PLAY DEMO" in b:
                return True
        except Exception:
            pass
    return False

async def main():
    async with async_playwright() as p:
        br = await p.chromium.connect_over_cdp("http://127.0.0.1:9222")
        pg = br.contexts[0].pages[0]
        rounds = 0
        t_start = time.time()
        while True:
            have = saved()
            todo = [g for g in IDS if g not in have]
            if not todo:
                print("QUEUE COMPLETE", flush=True); break
            rounds += 1
            seed = todo[0]
            await pg.goto(f"https://algswj.apexlegendsstatus.com/{seed}",
                          wait_until="domcontentloaded", timeout=120000)
            t0 = time.time()
            ok = await solve(pg)
            solve_s = time.time() - t0
            if not ok:
                print(f"[r{rounds}] captcha FAILED in {solve_s:.0f}s, retrying", flush=True)
                await asyncio.sleep(5); continue
            got = 0
            for g in todo[:PER_GRANT * 2]:
                r = await pg.evaluate(JS, {"base": BASE, "gid": g})
                if r["b"]:
                    (OUT / f"{g}__winnerjourney.json").write_text(r["b"], encoding="utf-8")
                    got += 1
                if got >= PER_GRANT:
                    break
                await asyncio.sleep(1.2)
            have2 = saved()
            el = time.time() - t_start
            rate = len(have2) / max(el, 1) * 3600
            print(f"[r{rounds}] solve={solve_s:5.0f}s +{got}  total={len(have2)}/{len(IDS)}  "
                  f"{rate:.0f}/h  elapsed={el/60:.0f}m", flush=True)
            with open(LOG, "a", encoding="utf-8") as f:
                f.write(json.dumps({"round": rounds, "solve_s": round(solve_s), "got": got,
                                    "total": len(have2), "t": time.time()}) + "\n")
        print(f"DONE total={len(saved())}", flush=True)
        await br.close()

asyncio.run(main())
