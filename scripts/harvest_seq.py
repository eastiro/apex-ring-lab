"""Sequential single-tab harvest for the tail of the queue.

Multi-tab concurrency destabilises Turnstile (widgets compete for the same
challenge state). With only a few dozen games left, one tab stepping through
them is both simpler and faster in wall-clock terms.
"""
import asyncio, json, sys, time
from pathlib import Path
from playwright.async_api import async_playwright

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "raw" / "replay"
BASE = "https://algs-replay-api.apexlegendsstatus.com"
SITEKEY = "0x4AAAAAAAi2s2jBCPHLeHq0"
PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 9250

queue = json.loads((ROOT / "data" / "harvest_queue_full.json").read_text(encoding="utf-8"))
ALL = [q["match_id"] for q in queue]

FRESH = """
async (key) => {
  const old = document.getElementById('__ts_box');
  if (old) old.remove();
  window.__TS_TOKEN__ = null; window.__TS_ERR__ = null;
  const box = document.createElement('div');
  box.id = '__ts_box';
  box.style.cssText = 'position:fixed;z-index:2147483647;left:24px;top:24px;background:#000;padding:8px;border:1px solid #444;';
  document.body.appendChild(box);
  if (!window.turnstile) {
    await new Promise((res) => {
      const s = document.createElement('script');
      s.src = 'https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit';
      s.onload = res; s.onerror = res; document.head.appendChild(s);
      setTimeout(res, 8000);
    });
  }
  for (let i = 0; i < 40 && !window.turnstile; i++) await new Promise(r => setTimeout(r, 200));
  if (!window.turnstile) return 'no-lib';
  try { window.turnstile.remove(); } catch (e) {}
  window.turnstile.render(box, {
    sitekey: key, theme: 'dark',
    callback: (t) => { window.__TS_TOKEN__ = t; },
    'error-callback': (e) => { window.__TS_ERR__ = String(e); }
  });
  return 'ok';
}
"""

VERIFY = """async (tok) => {
  const r = await fetch('https://algs-replay-api.apexlegendsstatus.com/captcha/verify',
    {method:'POST',credentials:'include',
     headers:{'Content-Type':'application/json'},
     body:JSON.stringify({token:tok})});
  return {s:r.status, b:(await r.text()).slice(0,60)};
}"""

FETCH = """async (a)=>{const r=await fetch(a.base+'/'+a.gid+'/api/winnerjourney',{credentials:'include'});
const t=await r.text();return {s:r.status,l:t.length,b:(r.status===200&&t.length>2000)?t:''};}"""


def have():
    return {f.name.split("__")[0] for f in OUT.glob("*__winnerjourney.json")
            if f.stat().st_size > 5000}


async def grant(pg):
    st = await pg.evaluate(FRESH, SITEKEY)
    if st != "ok":
        return False
    for _ in range(18):
        await asyncio.sleep(1.4)
        info = await pg.evaluate("() => ({t:!!window.__TS_TOKEN__, e:window.__TS_ERR__||null})")
        if info["e"]:
            return False
        if info["t"]:
            tok = await pg.evaluate("() => window.__TS_TOKEN__")
            v = await pg.evaluate(VERIFY, tok)
            return v["s"] in (200, 204)
        for fr in pg.frames:
            if "challenges.cloudflare.com" in (fr.url or ""):
                try:
                    el = await fr.frame_element()
                    bx = await el.bounding_box()
                    if bx:
                        await pg.mouse.click(bx["x"] + 28, bx["y"] + bx["height"] / 2)
                except Exception:
                    pass
    return False


async def main():
    todo = [g for g in ALL if g not in have()]
    print(f"todo={len(todo)}", flush=True)
    if not todo:
        return
    async with async_playwright() as p:
        br = await p.chromium.connect_over_cdp(f"http://127.0.0.1:{PORT}")
        ctx = br.contexts[0]
        pg = [x for x in ctx.pages if "algswj" in (x.url or "")][0]
        t0 = time.time()
        done = 0
        i = 0
        while i < len(todo):
            gid = todo[i]
            try:
                await pg.goto(f"https://algswj.apexlegendsstatus.com/{gid}",
                              wait_until="domcontentloaded", timeout=60000)
            except Exception:
                i += 1
                continue
            if not await grant(pg):
                print(f"  grant failed for {gid[:12]}, retry", flush=True)
                await asyncio.sleep(3)
                continue
            got = 0
            while i < len(todo) and got < 2:
                g = todo[i]
                r = await pg.evaluate(FETCH, {"base": BASE, "gid": g})
                if r["b"]:
                    (OUT / f"{g}__winnerjourney.json").write_text(r["b"], encoding="utf-8")
                    got += 1
                    done += 1
                i += 1
                await asyncio.sleep(0.4)
            el = (time.time() - t0) / 60
            print(f"  {len(have())}/{len(ALL)}  +{done}  {el:.1f}m  "
                  f"{(done/max(el,0.01)):.0f}/min", flush=True)
        print(f"DONE total={len(have())}/{len(ALL)}", flush=True)
        await br.close()

asyncio.run(main())
