import asyncio
from playwright.async_api import async_playwright
async def main():
    async with async_playwright() as p:
        br=await p.chromium.connect_over_cdp("http://127.0.0.1:9222")
        ctx=br.contexts[0]
        tgt=None
        for i,pg in enumerate(ctx.pages):
            u=pg.url
            mark = "  <== 这个" if "algswj.apexlegendsstatus.com" in u else ""
            print(f"[{i+1}] {u[:70]}{mark}")
            if "algswj.apexlegendsstatus.com" in u: tgt=pg
        if tgt:
            await tgt.bring_to_front()
            print("\n已把该标签切到最前面:", tgt.url)
            # also make the window itself foreground via a tiny focus nudge
        await br.close()
asyncio.run(main())
