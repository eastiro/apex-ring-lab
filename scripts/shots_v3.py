"""Final v3 delivery screenshots (the 4 checklist items)."""
import pathlib
from playwright.sync_api import sync_playwright

ROOT = pathlib.Path(__file__).resolve().parent.parent
BASE = "http://127.0.0.1:8900"
OUT = ROOT / "recon" / "final3"
OUT.mkdir(parents=True, exist_ok=True)

fail = []
def check(ok, msg):
    print(("  ok  " if ok else "  FAIL") + "  " + msg)
    if not ok: fail.append(msg)

with sync_playwright() as p:
    br = p.chromium.launch()
    ctx = br.new_context(viewport={"width": 1600, "height": 950})
    page = ctx.new_page()
    errs = []
    page.on("pageerror", lambda e: errs.append(str(e)))
    page.on("console", lambda m: errs.append("C:" + m.text) if m.type == "error" else None)

    # ---------- 1. landing = overview ----------
    page.goto(BASE + "/index.html?lang=zh", wait_until="networkidle")
    page.wait_for_timeout(900)
    nav = page.evaluate("[...document.querySelectorAll('.shell-nav a')].map(a=>a.textContent)")
    check(nav == ["全图总览", "实时探圈"], f"1) nav order {nav}")
    check(page.evaluate("!!document.getElementById('scaleCard')"), "1) landing page has the scale card")
    page.screenshot(path=str(OUT / "1-B-zh-home.png"))

    # ---------- 2. hover highlight ----------
    row = page.evaluate("""(()=>{const r=document.querySelectorAll('#poiList .pr')[3];
        const b=r.getBoundingClientRect(); return {x:b.x+b.width/2,y:b.y+b.height/2};})()""")
    page.mouse.move(row["x"], row["y"])
    page.wait_for_timeout(350)
    hi = page.evaluate("S.poiHover && S.poiHover.id")
    check(hi is not None, f"2) hover highlight poi id = {hi}")
    page.screenshot(path=str(OUT / "2-B-zh-hover.png"))

    # ---------- 3. smart rings + sample ----------
    page.mouse.move(100, 900)
    page.evaluate("""(()=>{ [...document.querySelectorAll('#ringChips .chip')]
        .find(c=>c.dataset.code==='3').click(); })()""")
    page.wait_for_timeout(350)
    page.evaluate("S.mode='rings'; markOn('viewChips','rings'); refresh();")
    page.wait_for_timeout(600)
    page.screenshot(path=str(OUT / "3a-B-zh-rings.png"))
    page.evaluate("S.sample=true; refresh();")
    page.wait_for_timeout(500)
    page.screenshot(path=str(OUT / "3b-B-zh-rings-sample.png"))

    # ---------- 4. click a dot -> 6-ring nesting ----------
    page.evaluate("S.sample=false; S.mode='heat'; markOn('viewChips','heat'); refresh();")
    page.wait_for_timeout(400)
    pt = page.evaluate("""(()=>{const p=S.pts.find(x=>x.m.rings.length===6);
        const v=toScreen(p.x,p.y); const r=document.getElementById('cv').getBoundingClientRect();
        return {x:r.left+v.x, y:r.top+v.y};})()""")
    page.mouse.click(pt["x"], pt["y"])
    page.wait_for_timeout(500)
    check(page.evaluate("S.replay && S.replay.rings.length") == 6, "4) 6-ring replay opened")
    page.screenshot(path=str(OUT / "4-B-zh-replay.png"))
    page.keyboard.press("Escape")

    # ---------- 5. conditional final zone ----------
    page.evaluate("""(()=>{ [...document.querySelectorAll('#ringChips .chip')]
        .find(c=>c.dataset.code==='2').click(); })()""")
    page.wait_for_timeout(500)
    page.evaluate("document.querySelector('#poiList .pr').click()")
    page.wait_for_timeout(700)
    check(not page.evaluate("document.getElementById('condSec').hidden"), "5) conditional block shown")
    dests = page.evaluate("S.condAgg.slice(0,3).map(d=>[d.zh, d.n, Math.round(d.share*100)])")
    print("     destinations:", dests)
    page.screenshot(path=str(OUT / "5-B-zh-flow.png"))
    page.evaluate("document.querySelector('#condList .crow').click()")
    page.wait_for_timeout(400)
    page.screenshot(path=str(OUT / "5b-B-zh-flow-drill.png"))

    # ---------- 6. EN ----------
    page.goto(BASE + "/index.html?lang=en", wait_until="networkidle")
    page.wait_for_timeout(900)
    txt = page.evaluate("""(()=>{const b=document.body.cloneNode(true);
        b.querySelector('#langSw')?.remove(); return b.innerText})()""")
    zh = [c for c in txt if "\u4e00" <= c <= "\u9fff"]
    check(not zh, f"6) EN overview no CJK ({len(zh)})")
    page.screenshot(path=str(OUT / "6-B-en-home.png"))

    # ---------- 7. scout brief ----------
    page.goto(BASE + "/scout.html?lang=zh", wait_until="networkidle")
    page.wait_for_timeout(800)
    page.evaluate("placeRing(9890,6590); placeRing(10000,6000);")
    page.wait_for_timeout(700)
    brief = page.evaluate("document.getElementById('brief').innerText")
    check("同向" in brief, "7) brief card rendered")
    page.screenshot(path=str(OUT / "7-A-zh-brief.png"))

    # ---------- 8. blind layer ----------
    page.click("#tgBlind")
    page.wait_for_timeout(500)
    page.screenshot(path=str(OUT / "8-A-zh-blind.png"))

    # ---------- mobile ----------
    m = ctx.new_page(); m.set_viewport_size({"width": 420, "height": 900})
    m.goto(BASE + "/index.html?lang=zh", wait_until="networkidle"); m.wait_for_timeout(800)
    m.screenshot(path=str(OUT / "9-B-mobile.png"))

    br.close()

print("\nerrors:", errs[:5] if errs else "none")
print("RESULT:", "ALL PASS" if not fail and not errs else "ISSUES")
for f in fail: print("  -", f)