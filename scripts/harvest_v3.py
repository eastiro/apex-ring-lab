"""Harvest v3: fresh Turnstile widget per attempt, verify immediately.

Root cause of the stall: Turnstile tokens are single-use. Reusing a token gives
403 captcha_failed, and the old code kept re-sending a stale token forever.

Per round we now: remove the old widget -> render a new one -> wait for a fresh
token -> POST /captcha/verify -> immediately pull matches (grant = 2 requests).
"""
import asyncio, json, sys, time
from pathlib import Path
from playwright.async_api import async_playwright

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "raw" / "replay"
BASE = "https://algs-replay-api.apexlegendsstatus.com"
PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 9240
NTABS = int(sys.argv[2]) if len(sys.argv) > 2 else 6
PER = 2
SITEKEY = "0x4AAAAAAAi2s2jBCPHLeHq0"

queue = json.loads((ROOT / "data" / "harvest_queue_full.json").read_text(encoding="utf-8"))
ALL = [q["match_id"] for q in queue]
CL = OUT / "_claims_v3.json"

FRESH_WIDGET = """
async (key) => {
  // tear down any previous widget and start clean
  const old = document.getElementById('__ts_box');
  if (old) old.remove();
  window.__TS_TOKEN__ = null;
  window.__TS_ERR__ = null;
  const box = document.createElement('div');
  box.id = '__ts_box';
  box.style.cssText = 'position:fixed;z-index:2147483647;left:24px;top:24px;'
    + 'background:#000;padding:8px;border:1px solid #444;';
  document.body.appendChild(box);
  if (!window.turnstile) {
    await new Promise((res) => {
      const s = document.createElement('script');
      s.src = 'https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit';
      s.onload = res; s.onerror = res;
      document.head.appendChild(s);
      setTimeout(res, 8000);
    });
  }
  for (let i = 0; i < 40 && !window.turnstile; i++) await new Promise(r => setTimeout(r, 200));
  if (!window.turnstile) return 'no-lib';
  try { window.turnstile.remove(); } catch (e) {}
  window.__TS_ID__ = window.turnstile.render(box, {
    sitekey: key, theme: 'dark',
    callback: (t) => { window.__TS_TOKEN__ = t; },
    'error-callback': (e) => { window.__TS_ERR__ = String(e); }
  });
  return 'ok';
}
"""

READ = "() => ({tok: window.__TS_TOKEN__||null, err: window.__TS_ERR__||null})"

VERIFY = """async (tok) => {
  try {
    const r = await fetch('https://algs-replay-api.apexlegendsstatus.com/captcha/verify', {
      method:'POST', credentials:'include',
      headers:{'Content-Type':'application/json'},
      body: JSON.stringify({token: tok})
    });
    return {status: r.status, body: (await r.text()).slice(0,80)};
  } catch(e) { return {status:-1, body:String(e)}; }
}"""

FETCH = """async (a)=>{try{const r=await fetch(a.base+'/'+a.gid+'/api/winnerjourney',{credentials:'include'});
const t=await r.text();return {s:r.status,l:t.length,b:(r.status===200&&t.length>2000)?t:''};}
catch(e){return {s:-1,l:0,b:''};}}"""


def have():
    return {f.name.split("__")[0] for f in OUT.glob("*__winnerjourney.json")
            if f.stat().st_size > 5000}


def claims():
    try:
        return json.loads(CL.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_claims(c):
    CL.write_text(json.dumps(c), encoding="utf-8")


stats = {}
stop = False


async def click_checkbox(pg):
    """Click the Turnstile checkbox inside its iframe."""
    for fr in pg.frames:
        if "challenges.cloudflare.com" in (fr.url or ""):
            try:
                el = await fr.frame_element()
                box = await el.bounding_box()
                if box:
                    cx, cy = box["x"] + 28, box["y"] + box["height"] / 2
                    await pg.mouse.move(cx - 110, cy - 40)
                    await pg.wait_for_timeout(140)
                    await pg.mouse.move(cx, cy, steps=14)
                    await pg.wait_for_timeout(200)
                    await pg.mouse.click(cx, cy)
                    return True
            except Exception:
                pass
    return False


async def fresh_grant(pg):
    """Render a NEW widget, solve it, verify. Returns (ok, detail)."""
    try:
        st = await pg.evaluate(FRESH_WIDGET, SITEKEY)
    except Exception as e:
        return False, f"widget-err {e}"
    if st != "ok":
        return False, st
    for _ in range(20):
        await asyncio.sleep(1.4)
        info = await pg.evaluate(READ)
        if info["err"]:
            return False, f"ts-err {info['err']}"
        if info["tok"]:
            v = await pg.evaluate(VERIFY, info["tok"])
            if v["status"] in (200, 204):
                return True, "ok"
            return False, f"verify {v['status']} {v['body'][:40]}"
        await click_checkbox(pg)
    return False, "no-token"


async def tab_worker(idx, pg):
    global stop
    name = f"T{idx+1}"
    stats[name] = 0
    while not stop:
        c = claims(); h = have()
        batch = []
        for g in ALL:
            if len(batch) >= PER:
                break
            if g in h or g in c:
                continue
            c[g] = time.time(); batch.append(g)
        save_claims(c)
        if not batch:
            if len(h) >= len(ALL):
                stop = True
            await asyncio.sleep(4)
            continue
        try:
            await pg.goto(f"https://algswj.apexlegendsstatus.com/{batch[0]}",
                          wait_until="domcontentloaded", timeout=90000)
        except Exception:
            await asyncio.sleep(2)
            continue
        ok, why = await fresh_grant(pg)
        if not ok:
            await asyncio.sleep(1.5)
            continue
        got = 0
        for g in batch:
            r = await pg.evaluate(FETCH, {"base": BASE, "gid": g})
            if r["b"]:
                (OUT / f"{g}__winnerjourney.json").write_text(r["b"], encoding="utf-8")
                stats[name] += 1
                got += 1
            elif r["s"] == 429 and got == 0:
                break
            await asyncio.sleep(0.5)


async def monitor():
    global stop
    t0 = time.time()
    while not stop:
        await asyncio.sleep(45)
        n = len(have())
        print(f"{n}/{len(ALL)}  {(time.time()-t0)/60:.0f}m  " +
              " ".join(f"{k}:{v}" for k, v in stats.items()), flush=True)
        if n >= len(ALL):
            stop = True


async def main():
    print(f"port={PORT} tabs={NTABS} have={len(have())}/{len(ALL)}", flush=True)
    async with async_playwright() as p:
        br = await p.chromium.connect_over_cdp(f"http://127.0.0.1:{PORT}")
        ctx = br.contexts[0]
        # only ever drive tabs that belong to the replay site: extension and
        # unrelated tabs fail navigation and silently stall the whole worker
        pages = [pg for pg in ctx.pages
                 if "algswj.apexlegendsstatus.com" in (pg.url or "")]
        while len(pages) < NTABS:
            np = await ctx.new_page()
            try:
                await np.goto("https://algswj.apexlegendsstatus.com/033dce2f43019b2a3b5b2b0d1a4c9e5f",
                              wait_until="domcontentloaded", timeout=60000)
            except Exception:
                pass
            pages.append(np)
        pages = pages[:NTABS]
        print("tabs:", len(pages), flush=True)
        await asyncio.gather(*[tab_worker(i, pg) for i, pg in enumerate(pages)], monitor())

asyncio.run(main())
