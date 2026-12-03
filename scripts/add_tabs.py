"""Grow the harvester by adding tabs to the existing window (same script logic)."""
import asyncio, json, sys, time
from pathlib import Path
from playwright.async_api import async_playwright
ROOT=Path(__file__).resolve().parent.parent
OUT=ROOT/"raw"/"replay"
PORT=int(sys.argv[1]); EXTRA=int(sys.argv[2])
async def main():
    async with async_playwright() as p:
        br=await p.chromium.connect_over_cdp(f"http://127.0.0.1:{PORT}")
        ctx=br.contexts[0]
        before=len(ctx.pages)
        for _ in range(EXTRA):
            await ctx.new_page()
        print(f"tabs {before} -> {len(ctx.pages)}")
        await br.close()
asyncio.run(main())
