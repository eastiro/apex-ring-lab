"""QA the zone-types dashboard: switch maps and levels, verify images change."""
import sys, asyncio
from pathlib import Path
from playwright.async_api import async_playwright

sys.stdout.reconfigure(encoding="utf-8")

F = Path("reports/algs-zone-types.html").resolve().as_uri()


async def main() -> None:
    async with async_playwright() as p:
        b = await p.chromium.launch(headless=True)
        c = await b.new_context(viewport={"width": 1440, "height": 1050},
                                device_scale_factor=2)
        pg = await c.new_page()
        errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.on("console", lambda m: errs.append("c:" + m.text) if m.type == "error" else None)
        await pg.goto(F, wait_until="networkidle")
        await pg.wait_for_timeout(1200)

        print("title:", await pg.title())
        print("errors:", errs or "none")
        print("total:", await pg.inner_text("#tot"))
        print("map chips:", await pg.eval_on_selector_all("#mapChips .chip", "e=>e.length"))
        print("lvl chips:", await pg.eval_on_selector_all("#lvlChips .chip", "e=>e.length"))
        print("cmp rows:", await pg.eval_on_selector_all("#cmp tbody tr", "e=>e.length"))

        async def snap(tag):
            src = await pg.evaluate("()=>document.getElementById('mapimg').src.length")
            lvl = await pg.inner_text("#curLvl")
            top = await pg.inner_text("#topPct")
            rows = await pg.eval_on_selector_all(".trow", "e=>e.length")
            return f"{tag}: img_len={src} lvl={lvl.split(chr(10))[0]} top={top} types={rows}"

        print(await snap("default"))
        # switch level L1
        await pg.click("#lvlChips .chip:nth-child(1)")
        await pg.wait_for_timeout(500)
        print(await snap("L1"))
        # switch to World's Edge
        await pg.click("#mapChips .chip:nth-child(2)")
        await pg.wait_for_timeout(500)
        print(await snap("WE+L1"))
        # switch to final
        await pg.click("#lvlChips .chip:nth-child(4)")
        await pg.wait_for_timeout(500)
        print(await snap("WE+L4"))

        ow = await pg.evaluate("document.documentElement.scrollWidth")
        vw = await pg.evaluate("window.innerWidth")
        print("desktop overflow:", ow > vw + 2, f"({ow}/{vw})")
        await pg.screenshot(path="raw/qa_types.png")

        # mobile
        c2 = await b.new_context(viewport={"width": 420, "height": 900}, device_scale_factor=2)
        p2 = await c2.new_page()
        await p2.goto(F, wait_until="networkidle")
        await p2.wait_for_timeout(900)
        ow2 = await p2.evaluate("document.documentElement.scrollWidth")
        print("mobile overflow:", ow2 > 422, f"({ow2}/420)")
        await p2.screenshot(path="raw/qa_types_mob.png")
        await b.close()


asyncio.run(main())
