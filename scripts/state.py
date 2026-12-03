import asyncio, json, sys
from playwright.async_api import async_playwright
async def main():
    async with async_playwright() as p:
        br = await p.chromium.connect_over_cdp("http://127.0.0.1:9222")
        ctx = br.contexts[0]
        for pg in ctx.pages:
            u = pg.url
            if "algswj" in u or "apexlegendsstatus" in u:
                try: ti = await pg.title()
                except Exception as e: ti = f"<{e}>"
                print(f"{u[:80]}\n    title={ti}")
                try:
                    txt = await pg.inner_text("body")
                    print("    body:", txt[:200].replace("\n"," "))
                except Exception as e:
                    print("    body err", e)
        await br.close()
asyncio.run(main())
