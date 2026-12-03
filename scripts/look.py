import asyncio
from playwright.async_api import async_playwright
async def main():
    async with async_playwright() as p:
        br=await p.chromium.connect_over_cdp("http://127.0.0.1:9222")
        ctx=br.contexts[0]
        pg=None
        for page in ctx.pages:
            if "algswj.apexlegendsstatus.com" in page.url:
                pg=page
        if not pg:
            print("no journey tab"); 
            for page in ctx.pages: print("  ", page.url[:70])
            await br.close(); return
        await pg.bring_to_front()
        await pg.screenshot(path="recon/look.png")
        print("shot saved")
        try:
            txt=await pg.inner_text("body")
            print("BODY:", txt[:400].replace("\n"," | "))
        except Exception as e: print(e)
        # any iframe present?
        for fr in pg.frames:
            print("FRAME:", (fr.url or "")[:100])
        await br.close()
asyncio.run(main())
