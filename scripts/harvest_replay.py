"""Bulk-harvest the ALS replay API inside the human-verified browser session.

Flow
----
1. Load one match page in the already-open Edge (CDP).
2. Wait for YOU to click "Verify you are human".
3. The instant the page reports READY, fire requests for as many gameIds as the
   grant allows, in parallel, saving every payload as it arrives.
   A short probe first (3 games) tells us whether the grant is global or per-game.
4. Persist everything under raw/replay/ so the pipeline can resume.
"""
import asyncio, json, sys, time, os
from pathlib import Path
from playwright.async_api import async_playwright

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "raw" / "replay"; OUT.mkdir(parents=True, exist_ok=True)
PROGRESS = OUT / "_progress.json"

BASE = "https://algs-replay-api.apexlegendsstatus.com"
SEED = "04d731cfbdcb00dbc9af67714d8e8e11"

idx = json.loads((ROOT / "data" / "tournament_index.json").read_text(encoding="utf-8"))
ALL = list(idx.keys())

# resume: skip what we already have
done = {f.name.split("__")[0] for f in OUT.glob("*__winnerjourney.json")
        if f.stat().st_size > 2000}
TODO = [g for g in ALL if g not in done]
print(f"index={len(ALL)}  already={len(done)}  todo={len(TODO)}", flush=True)

FETCH_JS = """
async (args) => {
  const {gids, base} = args;
  const out = [];
  for (const g of gids) {
    const t0 = Date.now();
    try {
      const r = await fetch(base + '/' + g + '/api/winnerjourney', {credentials:'include'});
      const txt = await r.text();
      out.push({gid:g, status:r.status, len:txt.length, ms:Date.now()-t0,
                body: (r.status===200 && txt.length>2000) ? txt : ''});
    } catch (e) {
      out.push({gid:g, status:-1, len:0, ms:Date.now()-t0, body:'', err:String(e)});
    }
  }
  return out;
}
"""

async def wait_for_ready(pg, timeout_s=300):
    """Poll until the app reports READY (captcha cleared) or a 200 fetch is possible."""
    t0 = time.time()
    while time.time() - t0 < timeout_s:
        try:
            st = await pg.evaluate("""() => {
                const b = document.getElementById('startBtn');
                const done = document.querySelectorAll('.loader-steps li.ok').length;
                return {btn: b ? b.textContent.trim() : null, steps: done};
            }""")
            if st["btn"] and "PLAY" in (st["btn"] or "").upper():
                return True
            done_n = st["steps"] or 0
            if done_n >= 7:
                return True
        except Exception:
            pass
        await asyncio.sleep(0.4)
    return False

async def main():
    async with async_playwright() as p:
        br = await p.chromium.connect_over_cdp("http://127.0.0.1:9222")
        ctx = br.contexts[0]
        pg = None
        for page in ctx.pages:
            if "algswj.apexlegendsstatus.com" in page.url:
                pg = page; break
        if pg is None:
            pg = await ctx.new_page()
        print("tab:", pg.url, flush=True)

        # fresh load so the captcha gate is presented again
        await pg.goto(f"https://algswj.apexlegendsstatus.com/{SEED}",
                      wait_until="domcontentloaded", timeout=120000)
        print("\n" + "=" * 62)
        print("  >>> CLICK 'Verify you are human' IN THE EDGE WINDOW NOW <<<")
        print("=" * 62 + "\n", flush=True)

        ok = await wait_for_ready(pg, timeout_s=420)
        print(f"\npage ready={ok}  t={time() if False else ''}", flush=True)

        # grab cookies immediately
        ck = await ctx.cookies()
        (OUT / "cookies_after_verify.json").write_text(json.dumps(ck, indent=1), encoding="utf-8")
        rel = [c["name"] for c in ck if "apexlegendsstatus" in c["domain"]]
        print("cookies now:", rel, flush=True)

        # probe: 3 games, immediately
        probe = TODO[:3] if len(TODO) >= 3 else TODO
        got = await pg.evaluate(FETCH_JS, {"gids": probe, "base": BASE})
        print("\n--- PROBE (3 games) ---")
        for x in got:
            print(f"   {x['gid'][:12]} status={x['status']} len={x['len']:7d} {x['ms']}ms", flush=True)
        hits = [x for x in got if x["status"] == 200 and x["len"] > 2000]
        for x in hits:
            (OUT / f"{x['gid']}__winnerjourney.json").write_text(x["body"], encoding="utf-8")

        if not hits:
            print("\n!! grant did not survive even one fetch -> captcha is single-use per page load",
                  flush=True)
            await br.close(); return

        print(f"\n>>> GRANT WORKS: {len(hits)}/{len(probe)} succeeded. Bulk-harvesting {len(TODO)} games...",
              flush=True)
        # bulk in chunks of 8, stop as soon as the grant dies
        remaining = [g for g in TODO if g not in {x['gid'] for x in hits}]
        fine = 0
        dead = 0
        BATCH = 8
        t_start = time.time()
        for i in range(0, len(remaining), BATCH):
            chunk = remaining[i:i + BATCH]
            res = await pg.evaluate(FETCH_JS, {"gids": chunk, "base": BASE})
            for x in res:
                if x["status"] == 200 and x["len"] > 2000:
                    (OUT / f"{x['gid']}__winnerjourney.json").write_text(x["body"], encoding="utf-8")
                    fine += 1; dead = 0
                else:
                    dead += 1
            el = time.time() - t_start
            print(f"  [{i+len(chunk):4d}/{len(remaining)}] ok={fine:4d} dead={dead:3d} "
                  f"status={res[-1]['status']} {el:.0f}s", flush=True)
            if dead >= 16:
                print("\n!! grant appears exhausted; stopping.", flush=True)
                break
            PROGRESS.write_text(json.dumps({"ok": fine, "saved": len(list(OUT.glob('*__winnerjourney.json')))},
                                           indent=1), encoding="utf-8")
        print(f"\nDONE. saved {len(list(OUT.glob('*__winnerjourney.json')))} payloads", flush=True)
        await br.close()

asyncio.run(main())
