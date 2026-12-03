"""Parallel harvest using N TABS inside ONE browser window.

Each tab runs its own solve->fetch->solve loop so a fresh grant is always used
immediately (batch-solving first wastes grants: they decay).
"""
import asyncio, json, sys, time
from pathlib import Path
from playwright.async_api import async_playwright

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "raw" / "replay"; OUT.mkdir(parents=True, exist_ok=True)
BASE = "https://algs-replay-api.apexlegendsstatus.com"
PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 9223
NTABS = int(sys.argv[2]) if len(sys.argv) > 2 else 5
PER_GRANT = 2

queue = json.loads((ROOT / "data" / "harvest_queue_full.json").read_text(encoding="utf-8"))
ALL = [q["match_id"] for q in queue]
LOG = OUT / "_tabs_log.jsonl"

def have():
    return {f.name.split("__")[0] for f in OUT.glob("*__winnerjourney.json") if f.stat().st_size > 5000}

JS = """async (a)=>{try{const r=await fetch(a.base+'/'+a.gid+'/api/winnerjourney',{credentials:'include'});
const t=await r.text();return {s:r.status,l:t.length,b:(r.status===200&&t.length>2000)?t:''};}
catch(e){return {s:-1,l:0,b:''};}}"""

async def solve(pg, budget=120):
    t0 = time.time(); last = 0
    while time.time() - t0 < budget:
        if time.time() - last > 4:
            for fr in pg.frames:
                if "challenges.cloudflare.com" in (fr.url or ""):
                    try:
                        el = await fr.frame_element(); box = await el.bounding_box()
                        if box:
                            cx, cy = box["x"] + 28, box["y"] + box["height"] / 2
                            await pg.mouse.move(cx - 150, cy - 60); await pg.wait_for_timeout(160)
                            await pg.mouse.move(cx, cy, steps=18); await pg.wait_for_timeout(240)
                            await pg.mouse.click(cx, cy); last = time.time()
                    except Exception:
                        pass
        await asyncio.sleep(1.4)
        try:
            b = await pg.inner_text("body")
            if "READY - MATCH" in b or "PLAY DEMO" in b:
                return True
        except Exception:
            pass
    return False

stats = {}

async def tab_worker(idx, pg):
    name = f"t{idx}"
    stats[name] = 0
    while True:
        todo = [g for g in ALL if g not in have()]
        if not todo:
            break
        # each tab takes a slice biased by its index so tabs rarely collide
        seed = todo[idx % len(todo)] if idx < len(todo) else todo[0]
        try:
            await pg.goto(f"https://algswj.apexlegendsstatus.com/{seed}",
                          wait_until="domcontentloaded", timeout=90000)
        except Exception:
            await asyncio.sleep(2); continue
        if not await solve(pg):
            continue
        got = 0
        for g in [x for x in todo if x not in have()][:6]:
            if g in have():
                continue
            r = await pg.evaluate(JS, {"base": BASE, "gid": g})
            if r["b"]:
                (OUT / f"{g}__winnerjourney.json").write_text(r["b"], encoding="utf-8")
                got += 1; stats[name] += 1
            if got >= PER_GRANT:
                break
            await asyncio.sleep(0.8)
        if got == 0:
            await asyncio.sleep(1.5)

async def monitor():
    t0 = time.time()
    while True:
        await asyncio.sleep(45)
        n = len(have())
        print(f"=== {n}/{len(ALL)}  {(time.time()-t0)/60:.1f}m  {stats}", flush=True)
        if n >= len(ALL):
            break

async def main():
    print(f"port={PORT} tabs={NTABS}  have={len(have())}/{len(ALL)}", flush=True)
    async with async_playwright() as p:
        br = await p.chromium.connect_over_cdp(f"http://127.0.0.1:{PORT}")
        ctx = br.contexts[0]
        pages = []
        for i in range(NTABS):
            pages.append(ctx.pages[i] if i < len(ctx.pages) else await ctx.new_page())
        while len(ctx.pages) < NTABS:
            await ctx.new_page()
        pages = ctx.pages[:NTABS]
        await asyncio.gather(*[tab_worker(i, pg) for i, pg in enumerate(pages)],
                             monitor())

asyncio.run(main())
