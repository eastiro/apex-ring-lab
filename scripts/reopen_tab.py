import asyncio
from playwright.async_api import async_playwright
URL="https://algswj.apexlegendsstatus.com/04d731cfbdcb00dbc9af67714d8e8e11"
async def main():
    async with async_playwright() as p:
        br=await p.chromium.connect_over_cdp("http://127.0.0.1:9222")
        ctx=br.contexts[0]
        pg=await ctx.new_page()
        await pg.goto(URL, wait_until="domcontentloaded", timeout=120000)
        await pg.bring_to_front()
        print("opened:", pg.url)
        for i in range(6):
            await asyncio.sleep(1)
            try:
                ti=await pg.title()
                txt=(await pg.inner_text("body"))[:120].replace("\n"," ")
                print(f"  [{i}] {ti[:40]} | {txt}")
            except Exception as e:
                print("  ",e)
        await br.close()
asyncio.run(main())
