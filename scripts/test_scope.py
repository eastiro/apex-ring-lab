"""Decisive test: does one human captcha cover many matches, or just one?"""
import asyncio, json, sys
from pathlib import Path
from playwright.async_api import async_playwright
ROOT=Path(__file__).resolve().parent.parent
idx = json.loads((ROOT/"data"/"tournament_index.json").read_text(encoding="utf-8"))
gids = list(idx.keys())
print("index has", len(gids), "games")

async def main():
    async with async_playwright() as p:
        br = await p.chromium.connect_over_cdp("http://127.0.0.1:9222")
        ctx = br.contexts[0]
        pg = None
        for page in ctx.pages:
            if "algswj.apexlegendsstatus.com" in page.url:
                pg = page; break
        print("tab:", pg.url if pg else None)

        # 1) does the ALREADY-loaded tab still hold a valid grant?
        r1 = await pg.evaluate("""async () => {
          const u='https://algs-replay-api.apexlegendsstatus.com/04d731cfbdcb00dbc9af67714d8e8e11/api/summary';
          const r=await fetch(u,{credentials:'include'});
          return {status:r.status, len:(await r.text()).length};
        }""")
        print("same page, same game  ->", r1)

        # 2) a DIFFERENT game on the same verified session
        other = [g for g in gids if g != "04d731cfbdcb00dbc9af67714d8e8e11"][:3]
        r2 = await pg.evaluate("""async (gids) => {
          const out=[];
          for (const g of gids) {
            const r = await fetch('https://algs-replay-api.apexlegendsstatus.com/'+g+'/api/summary',{credentials:'include'});
            const t = await r.text();
            out.push({gid:g, status:r.status, len:t.length, head:t.slice(0,90)});
          }
          return out;
        }""", other)
        print("\ndifferent games, same session:")
        for x in r2: print("   ", x)

        # 3) cookies that could carry the grant
        ck = await ctx.cookies()
        rel = [c for c in ck if "apexlegendsstatus" in c["domain"]]
        print("\nrelevant cookies:")
        for c in rel:
            print(f"   {c['domain']:32s} {c['name']:22s} httpOnly={c.get('httpOnly')} len={len(c['value'])}")
        await br.close()

asyncio.run(main())
