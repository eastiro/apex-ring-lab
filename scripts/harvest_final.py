"""Resumable harvest of the 150-game Y6-Split2 Pro League queue.

Runs inside the human-verified Edge (CDP). Each pass:
  * waits for you to click the captcha if the grant is missing,
  * pulls as many games as the rate limit allows,
  * saves every payload immediately, then stops when 429 persists.
Re-running continues where it left off.
"""
import asyncio, json, sys, time
from pathlib import Path
from playwright.async_api import async_playwright

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "raw" / "replay"; OUT.mkdir(parents=True, exist_ok=True)
BASE = "https://algs-replay-api.apexlegendsstatus.com"
GAP = float(sys.argv[1]) if len(sys.argv) > 1 else 4.0     # seconds between requests

queue = json.loads((ROOT / "data" / "harvest_queue.json").read_text(encoding="utf-8"))
ids = [q["match_id"] for q in queue]
have = {f.name.split("__")[0] for f in OUT.glob("*__winnerjourney.json") if f.stat().st_size > 5000}
todo = [g for g in ids if g not in have]
print(f"queue={len(ids)}  have={len(ids)-len(todo)}  todo={len(todo)}", flush=True)

JS = """
async (a) => {
  try {
    const r = await fetch(a.base + '/' + a.gid + '/api/winnerjourney', {credentials:'include'});
    const t = await r.text();
    return {s: r.status, l: t.length, b: (r.status===200 && t.length>2000) ? t : ''};
  } catch (e) { return {s:-1, l:0, b:'', e:String(e)}; }
}
"""

async def get_page(br):
    ctx = br.contexts[0]
    for pg in ctx.pages:
        if "algswj.apexlegendsstatus.com" in pg.url:
            return pg
    pg = await ctx.new_page()
    await pg.goto(f"https://algswj.apexlegendsstatus.com/{ids[0]}",
                  wait_until="domcontentloaded", timeout=120000)
    return pg

async def main():
    async with async_playwright() as p:
        br = await p.chromium.connect_over_cdp("http://127.0.0.1:9222")
        pg = await get_page(br)
        print("tab:", pg.url[:70], flush=True)

        def ready_body(txt):
            return "READY - MATCH" in txt or "PLAY DEMO" in txt

        got = 0
        streak429 = 0
        for k, gid in enumerate(todo):
            res = await pg.evaluate(JS, {"base": BASE, "gid": gid})
            if res["b"]:
                (OUT / f"{gid}__winnerjourney.json").write_text(res["b"], encoding="utf-8")
                got += 1; streak429 = 0
                print(f"  OK  [{k+1}/{len(todo)}] {gid[:12]} {res['l']/1024:.0f}KB  total={got}", flush=True)
                await asyncio.sleep(GAP)
            else:
                streak429 = streak429 + 1 if res["s"] == 429 else 0
                if streak429 >= 5:
                    # grant is exhausted -> ask the human again
                    try:
                        body = await pg.inner_text("body")
                    except Exception:
                        body = ""
                    print(f"\n  !! grant exhausted ({got} new). Reloading for a fresh captcha...", flush=True)
                    await pg.goto(f"https://algswj.apexlegendsstatus.com/{gid}",
                                  wait_until="domcontentloaded", timeout=120000)
                    print("  " + "=" * 58)
                    print("  >>> CLICK 'Verify you are human' IN THE EDGE WINDOW <<<")
                    print("  " + "=" * 58, flush=True)
                    t0 = time.time()
                    while time.time() - t0 < 480:
                        await asyncio.sleep(1.5)
                        try:
                            b2 = await pg.inner_text("body")
                        except Exception:
                            continue
                        if ready_body(b2):
                            print(f"  verified after {time.time()-t0:.0f}s, resuming...", flush=True)
                            break
                    else:
                        print("  timed out waiting for captcha", flush=True)
                    streak429 = 0
                    await asyncio.sleep(1)
                else:
                    await asyncio.sleep(min(3 + streak429 * 3, 15))
        saved = len([f for f in OUT.glob("*__winnerjourney.json") if f.stat().st_size > 5000])
        print(f"\nDONE this pass: +{got}   queue coverage {saved}/{len(ids)}", flush=True)
        await br.close()

asyncio.run(main())
