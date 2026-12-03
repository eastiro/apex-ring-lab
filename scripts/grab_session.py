"""Attach to the human-verified Edge (port 9222), capture the replay session
(cookies + JWT + a sample winnerjourney payload) and persist it for HTTP replay."""
import asyncio, json, sys
from pathlib import Path
from playwright.async_api import async_playwright

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "raw" / "replay"; OUT.mkdir(parents=True, exist_ok=True)
GID = sys.argv[1] if len(sys.argv) > 1 else "04d731cfbdcb00dbc9af67714d8e8e11"

async def main():
    async with async_playwright() as p:
        br = await p.chromium.connect_over_cdp("http://127.0.0.1:9222")
        ctx = br.contexts[0]
        pg = ctx.pages[0]
        print("attached:", await pg.title())

        # 1. cookies + jwt straight from the live page
        cookies = await ctx.cookies()
        jwt = await pg.evaluate("() => window.REPLAY_API_JWT || null")
        print("cookies:", len(cookies), "| jwt:", "yes" if jwt else "no")

        # 2. re-request the endpoints from inside the page (same origin/cookies)
        res = await pg.evaluate("""async (gid) => {
            const base = 'https://algs-replay-api.apexlegendsstatus.com/' + gid;
            const h = {};
            if (window.REPLAY_API_JWT) h.Authorization = 'Bearer ' + window.REPLAY_API_JWT;
            const a = await fetch(base + '/api/winnerjourney', {credentials:'include', headers:h});
            const b = await fetch(base + '/api/summary', {credentials:'include', headers:h});
            return {
                wjStatus: a.status, wjBody: a.ok ? await a.text() : '',
                sumStatus: b.status, sumBody: b.ok ? await b.text() : ''
            };
        }""", GID)
        print("winnerjourney:", res["wjStatus"], len(res["wjBody"]))
        print("summary:", res["sumStatus"], len(res["sumBody"]))
        if res["wjBody"]:
            (OUT / f"{GID}__winnerjourney.json").write_text(res["wjBody"], encoding="utf-8")
        if res["sumBody"]:
            (OUT / f"{GID}__summary.json").write_text(res["sumBody"], encoding="utf-8")

        (OUT / "session.json").write_text(json.dumps(
            {"cookies": cookies, "jwt": jwt}, indent=1), encoding="utf-8")
        print("saved session.json")

        # 3. show what the payload looks like so we can build the parser
        if res["wjBody"]:
            try:
                doc = json.loads(res["wjBody"])
                print("top-level type:", type(doc).__name__)
                if isinstance(doc, dict):
                    print("keys:", list(doc.keys())[:25])
                    for k, v in doc.items():
                        if isinstance(v, list):
                            print(f"  {k}: list[{len(v)}] first={json.dumps(v[0], ensure_ascii=False)[:220] if v else None}")
                        elif isinstance(v, dict):
                            print(f"  {k}: dict keys={list(v.keys())[:12]}")
                        else:
                            print(f"  {k}: {repr(v)[:120]}")
            except Exception as e:
                print("parse err", e, res["wjBody"][:300])
        await br.close()

asyncio.run(main())
