"""Open a real (headed) browser so a human can clear Cloudflare Turnstile once.

After the check passes the site issues a cookie for algs-replay-api; we dump
that cookie jar plus the first successfully captured payloads to disk, so the
bulk harvester can replay the session with plain HTTP.
"""
import asyncio, json, sys, os, time
from pathlib import Path
from playwright.async_api import async_playwright

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "raw" / "replay"
OUT.mkdir(parents=True, exist_ok=True)
PROFILE = ROOT / "recon" / "edgeprof_live"

# One game from each map so the first unlock also proves map coverage.
GAMES = [
    ("mp_rr_district", "04d731cfbdcb00dbc9af67714d8e8e11"),
    ("mp_rr_tropic_island_mu2", "ca349080d2424002676e751482df94fd"),
    ("mp_rr_desertlands_hu", "32b7143b88b5acec52ed70d053b313f4"),
]

async def main():
    async with async_playwright() as p:
        ctx = await p.chromium.launch_persistent_context(
            str(PROFILE), channel="msedge", headless=False,
            viewport={"width": 1280, "height": 860}, locale="en-US",
            timezone_id="Asia/Shanghai",
            args=["--disable-blink-features=AutomationControlled", "--start-maximized"])
        await ctx.add_init_script(
            "Object.defineProperty(navigator,'webdriver',{get:()=>undefined})")
        pg = ctx.pages[0] if ctx.pages else await ctx.new_page()

        captured = {}

        async def on_resp(resp):
            if "algs-replay-api" not in resp.url:
                return
            try:
                body = await resp.text()
            except Exception:
                return
            print(f"RESP {resp.status} {resp.url[-34:]} {len(body)}", flush=True)
            if resp.status == 200 and len(body) > 500:
                kind = resp.url.split("/")[-1].split("?")[0]
                gid = resp.url.split("/")[-3] if "/api/" in resp.url else "?"
                captured.setdefault(gid, {})[kind] = body

        pg.on("response", lambda r: asyncio.create_task(on_resp(r)))

        for map_code, gid in GAMES:
            url = f"https://algswj.apexlegendsstatus.com/{gid}"
            print(f"\n>>> {map_code}  {url}", flush=True)
            await pg.goto(url, wait_until="domcontentloaded", timeout=120000)
            print("    waiting for you to press 'Verify you are human' ...", flush=True)
            for i in range(100):          # up to ~5 min per game
                await pg.wait_for_timeout(3000)
                if gid in captured and "winnerjourney" in captured[gid]:
                    print(f"    GOT winnerjourney for {gid}", flush=True)
                    break
                if i % 5 == 0:
                    print(f"    ...{i*3}s", flush=True)
            if gid not in captured:
                print("    no data for this game yet", flush=True)
            # persist whatever we have after each game
            for g, payloads in captured.items():
                for kind, body in payloads.items():
                    fp = OUT / f"{g}__{kind}.json"
                    fp.write_text(body, encoding="utf-8")
            cookies = await ctx.cookies()
            (OUT / "cookies.json").write_text(json.dumps(cookies, indent=1), encoding="utf-8")
            print(f"    saved cookies ({len(cookies)}) + {sum(len(v) for v in captured.values())} payloads", flush=True)

        print("\nDONE. captured:", {k: list(v) for k, v in captured.items()}, flush=True)
        await ctx.close()

asyncio.run(main())
