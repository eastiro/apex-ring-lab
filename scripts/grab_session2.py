import asyncio, json, sys
from pathlib import Path
from playwright.async_api import async_playwright

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "raw" / "replay"; OUT.mkdir(parents=True, exist_ok=True)
GID = sys.argv[1] if len(sys.argv) > 1 else "04d731cfbdcb00dbc9af67714d8e8e11"

async def main():
    async with async_playwright() as p:
        br = await p.chromium.connect_over_cdp("http://127.0.0.1:9222")
        print("contexts:", len(br.contexts))
        target = None
        for ci, ctx in enumerate(br.contexts):
            for pg in ctx.pages:
                url = pg.url
                print(f"  [{ci}] {url[:90]} :: {(await pg.title())[:50]}")
                if "algswj.apexlegendsstatus.com" in url:
                    target = (ctx, pg)
        if not target:
            print("!! no algswj tab found"); return
        ctx, pg = target
        print("\nUSING:", pg.url)

        cookies = await ctx.cookies()
        print("cookies:", len(cookies))
        for c in cookies:
            if "apexlegendsstatus" in c["domain"]:
                print(f"   {c['domain']:34s} {c['name'][:26]:28s} len={len(c['value'])}")

        jwt = await pg.evaluate("() => window.REPLAY_API_JWT || null")
        print("jwt:", "yes" if jwt else "no")

        res = await pg.evaluate("""async (gid) => {
            const base = 'https://algs-replay-api.apexlegendsstatus.com/' + gid;
            const h = {};
            if (window.REPLAY_API_JWT) h.Authorization = 'Bearer ' + window.REPLAY_API_JWT;
            const a = await fetch(base + '/api/winnerjourney', {credentials:'include', headers:h});
            const b = await fetch(base + '/api/summary', {credentials:'include', headers:h});
            return {wjStatus:a.status, wjBody: a.ok ? await a.text() : (await a.text()).slice(0,200),
                    sumStatus:b.status, sumBody: b.ok ? await b.text() : ''};
        }""", GID)
        print("winnerjourney:", res["wjStatus"], len(res["wjBody"]))
        print("summary:", res["sumStatus"], len(res["sumBody"]))
        if res["wjStatus"] == 200 and res["wjBody"]:
            (OUT / f"{GID}__winnerjourney.json").write_text(res["wjBody"], encoding="utf-8")
        else:
            print("body:", res["wjBody"][:300])
        if res["sumStatus"] == 200 and res["sumBody"]:
            (OUT / f"{GID}__summary.json").write_text(res["sumBody"], encoding="utf-8")

        (OUT / "session.json").write_text(
            json.dumps({"cookies": cookies, "jwt": jwt}, indent=1), encoding="utf-8")
        print("saved session.json")

        if res["wjStatus"] == 200 and res["wjBody"]:
            doc = json.loads(res["wjBody"])
            print("\n=== STRUCTURE ===")
            if isinstance(doc, dict):
                print("keys:", list(doc.keys())[:30])
                for k, v in doc.items():
                    if isinstance(v, list):
                        print(f"  {k}: list[{len(v)}] {json.dumps(v[0], ensure_ascii=False)[:200] if v else ''}")
                    elif isinstance(v, dict):
                        print(f"  {k}: dict {list(v.keys())[:14]}")
                    else:
                        print(f"  {k}: {repr(v)[:100]}")
            else:
                print(type(doc), json.dumps(doc, ensure_ascii=False)[:400])
        await br.close()

asyncio.run(main())
