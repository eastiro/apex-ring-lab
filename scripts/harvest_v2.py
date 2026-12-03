"""Harvest v2: force the captcha modal open ourselves, solve, then fetch.

The page does not always surface its Turnstile modal (loader stalls on 429 and
never calls openCaptchaGate). We therefore mount a Turnstile widget in the page
using the site key the API hands back, solve it, POST /captcha/verify to obtain
the grant cookie, then pull matches.
"""
import asyncio, json, sys, time
from pathlib import Path
from playwright.async_api import async_playwright

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "raw" / "replay"; OUT.mkdir(parents=True, exist_ok=True)
BASE = "https://algs-replay-api.apexlegendsstatus.com"
PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 9240
NTABS = int(sys.argv[2]) if len(sys.argv) > 2 else 6
PER = 2

queue = json.loads((ROOT / "data" / "harvest_queue_full.json").read_text(encoding="utf-8"))
ALL = [q["match_id"] for q in queue]
CL = OUT / "_claims_v2.json"

def have():
    return {f.name.split("__")[0] for f in OUT.glob("*__winnerjourney.json") if f.stat().st_size > 5000}

def claims():
    try: return json.loads(CL.read_text(encoding="utf-8"))
    except Exception: return {}

def save_claims(c):
    CL.write_text(json.dumps(c), encoding="utf-8")

# Mount our own Turnstile widget inside the page, using the site key.
MOUNT = """
async () => {
  const key = '0x4AAAAAAAi2s2jBCPHLeHq0';
  if (window.__TS_READY__) return 'already';
  const mk = () => {
    let box = document.getElementById('__ts_box');
    if (!box) {
      box = document.createElement('div');
      box.id = '__ts_box';
      box.style.cssText = 'position:fixed;z-index:2147483647;left:20px;top:20px;'
        + 'background:#000;padding:10px;border:1px solid #333;';
      document.body.appendChild(box);
    }
    return box;
  };
  const box = mk();
  if (!window.turnstile) {
    await new Promise((res, rej) => {
      const s = document.createElement('script');
      s.src = 'https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit';
      s.onload = res; s.onerror = rej;
      document.head.appendChild(s);
      setTimeout(res, 8000);
    });
  }
  for (let i = 0; i < 40 && !window.turnstile; i++) await new Promise(r => setTimeout(r, 250));
  if (!window.turnstile) return 'no-turnstile';
  window.__TS_READY__ = true;
  window.__TS_TOKEN__ = null;
  window.turnstile.render(box, {
    sitekey: key, theme: 'dark',
    callback: (tok) => { window.__TS_TOKEN__ = tok; },
    'error-callback': () => { window.__TS_TOKEN__ = 'ERR'; }
  });
  return 'mounted';
}
"""

GET_TOKEN = "() => window.__TS_TOKEN__ || null"

VERIFY = """
async (tok) => {
  try {
    const r = await fetch('https://algs-replay-api.apexlegendsstatus.com/captcha/verify', {
      method: 'POST', credentials: 'include',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({token: tok})
    });
    return {status: r.status, body: (await r.text()).slice(0, 120)};
  } catch (e) { return {status: -1, body: String(e)}; }
}
"""

FETCH = """async (a)=>{try{const r=await fetch(a.base+'/'+a.gid+'/api/winnerjourney',{credentials:'include'});
const t=await r.text();return {s:r.status,l:t.length,b:(r.status===200&&t.length>2000)?t:''};}
catch(e){return {s:-1,l:0,b:''};}}"""

stats = {}
stop = False

async def solve_and_verify(pg):
    """Mount widget -> click checkbox -> get token -> verify. Returns True on grant."""
    try:
        # clear the previous widget/token so we mount a fresh challenge
        await pg.evaluate("""() => { window.__TS_READY__=false; window.__TS_TOKEN__=null;
            const b=document.getElementById('__ts_box'); if(b) b.innerHTML=''; }""")
        mount = await pg.evaluate(MOUNT)
    except Exception as e:
        return False, f"mount-err {e}"
    if mount not in ("mounted", "already"):
        return False, mount
    # find the turnstile iframe and click its checkbox
    for attempt in range(22):
        await asyncio.sleep(1.6)
        tok = await pg.evaluate(GET_TOKEN)
        if tok and tok != 'ERR':
            r = await pg.evaluate(VERIFY, tok)
            return (r["status"] in (200, 204)), f"verify {r['status']} {r['body'][:60]}"
        for fr in pg.frames:
            if "challenges.cloudflare.com" in (fr.url or ""):
                try:
                    el = await fr.frame_element(); box = await el.bounding_box()
                    if box:
                        cx, cy = box["x"] + 28, box["y"] + box["height"] / 2
                        await pg.mouse.move(cx - 120, cy - 40); await pg.wait_for_timeout(150)
                        await pg.mouse.move(cx, cy, steps=16); await pg.wait_for_timeout(220)
                        await pg.mouse.click(cx, cy)
                except Exception:
                    pass
    return False, "no-token"

async def tab_worker(idx, pg):
    global stop
    name = f"T{idx+1}"
    stats[name] = 0
    while not stop:
        c = claims()
        h = have()
        batch = []
        for g in ALL:
            if len(batch) >= PER: break
            if g in h or g in c: continue
            c[g] = time.time(); batch.append(g)
        save_claims(c)
        if not batch:
            if len(h) >= len(ALL): stop = True
            await asyncio.sleep(4); continue
        try:
            await pg.goto(f"https://algswj.apexlegendsstatus.com/{batch[0]}",
                          wait_until="domcontentloaded", timeout=90000)
        except Exception:
            await asyncio.sleep(2); continue
        ok, why = await solve_and_verify(pg)
        if not ok:
            await asyncio.sleep(2); continue
        granted = 0
        for g in batch:
            r = await pg.evaluate(FETCH, {"base": BASE, "gid": g})
            if r["b"]:
                (OUT / f"{g}__winnerjourney.json").write_text(r["b"], encoding="utf-8")
                stats[name] += 1
                granted += 1
            elif r["s"] == 429 and granted == 0:
                # grant was already dead on the first try -> don't waste the batch
                break
            await asyncio.sleep(0.6)

async def monitor():
    global stop
    t0 = time.time()
    while not stop:
        await asyncio.sleep(60)
        n = len(have())
        print(f"{n}/{len(ALL)}  {(time.time()-t0)/60:.0f}m  " +
              " ".join(f"{k}:{v}" for k, v in stats.items()), flush=True)
        if n >= len(ALL): stop = True

async def main():
    print(f"port={PORT} tabs={NTABS} have={len(have())}/{len(ALL)}", flush=True)
    async with async_playwright() as p:
        br = await p.chromium.connect_over_cdp(f"http://127.0.0.1:{PORT}")
        ctx = br.contexts[0]
        while len(ctx.pages) < NTABS:
            await ctx.new_page()
        pages = ctx.pages[:NTABS]
        print("tabs:", len(pages), flush=True)
        await asyncio.gather(*[tab_worker(i, pg) for i, pg in enumerate(pages)], monitor())

asyncio.run(main())
