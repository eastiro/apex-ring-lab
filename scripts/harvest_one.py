"""Single-window, multi-tab harvester with a strict shared claim file.

One Edge window. Each tab is an independent captcha grant. Tabs claim work
atomically from a claim file so nothing is fetched twice and the run is
resumable. The tab count is fixed at launch; one window, N tabs, no stray UIs.
"""
import asyncio, json, sys, time, random
from pathlib import Path
from playwright.async_api import async_playwright

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "raw" / "replay"; OUT.mkdir(parents=True, exist_ok=True)
BASE = "https://algs-replay-api.apexlegendsstatus.com"
PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 9240
NTABS = int(sys.argv[2]) if len(sys.argv) > 2 else 6
PER_GRANT = int(sys.argv[3]) if len(sys.argv) > 3 else 2

queue = json.loads((ROOT / "data" / "harvest_queue_full.json").read_text(encoding="utf-8"))
ALL = [q["match_id"] for q in queue]
CLAIM = OUT / "_claims.json"

def have():
    return {f.name.split("__")[0] for f in OUT.glob("*__winnerjourney.json") if f.stat().st_size > 5000}

def load_claims():
    if CLAIM.exists():
        try: return json.loads(CLAIM.read_text(encoding="utf-8"))
        except Exception: return {}
    return {}

def save_claims(c):
    CLAIM.write_text(json.dumps(c), encoding="utf-8")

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
                            await pg.mouse.move(cx - 150, cy - 60); await pg.wait_for_timeout(150)
                            await pg.mouse.move(cx, cy, steps=18); await pg.wait_for_timeout(230)
                            await pg.mouse.click(cx, cy); last = time.time()
                    except Exception:
                        pass
        await asyncio.sleep(1.3)
        try:
            b = await pg.inner_text("body")
            if "READY - MATCH" in b or "PLAY DEMO" in b:
                return True
        except Exception:
            pass
    return False

stats = {}
stop = False

def claim(n, claims):
    """Atomically-ish reserve n unclaimed, unfetched ids; write claim file."""
    h = have()
    grabbed = []
    for g in ALL:
        if len(grabbed) >= n: break
        if g in h: continue
        if g in claims: continue
        claims[g] = time.time()
        grabbed.append(g)
    save_claims(claims)
    return grabbed

async def tab_worker(idx, pg):
    global stop
    name = f"T{idx+1}"
    stats[name] = {"fetched": 0, "rounds": 0}
    fail_streak = 0
    while not stop:
        claims = load_claims()
        batch = claim(PER_GRANT, claims)
        if not batch:
            if len(have()) >= len(ALL):
                stop = True
            await asyncio.sleep(4); continue
        seed = batch[0]
        try:
            await pg.goto(f"https://algswj.apexlegendsstatus.com/{seed}",
                          wait_until="domcontentloaded", timeout=90000)
        except Exception:
            await asyncio.sleep(2); continue
        if not await solve(pg):
            fail_streak += 1
            await asyncio.sleep(2); continue
        fail_streak = 0
        stats[name]["rounds"] += 1
        for g in batch:
            r = await pg.evaluate(JS, {"base": BASE, "gid": g})
            if r["b"]:
                (OUT / f"{g}__winnerjourney.json").write_text(r["b"], encoding="utf-8")
                stats[name]["fetched"] += 1
            await asyncio.sleep(0.6)

async def monitor():
    global stop
    t0 = time.time()
    while not stop:
        await asyncio.sleep(60)
        n = len(have()); el = (time.time() - t0) / 60
        rate = n / max(el, 1) * 60
        print(f"{n}/{len(ALL)}  {el:.0f}m  {rate:.0f}/h  " +
              " ".join(f"{k}:{v['fetched']}" for k, v in stats.items()), flush=True)
        if n >= len(ALL):
            stop = True

async def main():
    print(f"port={PORT} tabs={NTABS} have={len(have())}/{len(ALL)}", flush=True)
    async with async_playwright() as p:
        br = await p.chromium.connect_over_cdp(f"http://127.0.0.1:{PORT}")
        ctx = br.contexts[0]
        while len(ctx.pages) < NTABS:
            await ctx.new_page()
        pages = ctx.pages[:NTABS]
        print(f"tabs ready: {len(pages)}", flush=True)
        await asyncio.gather(*[tab_worker(i, pg) for i, pg in enumerate(pages)], monitor())
        print(f"DONE {len(have())}/{len(ALL)}", flush=True)

asyncio.run(main())
