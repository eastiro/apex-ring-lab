"""QA sweep for the refined app: logic, radius ladder, i18n, navigation."""
import json, sys, pathlib
from playwright.sync_api import sync_playwright

ROOT = pathlib.Path(__file__).resolve().parent.parent
APP = ROOT / "app"
BASE = "http://127.0.0.1:8900"
OUT = ROOT / "recon" / "qa2"
OUT.mkdir(parents=True, exist_ok=True)

fail = []
def check(ok, msg):
    print(("  ok  " if ok else "  FAIL") + "  " + msg)
    if not ok:
        fail.append(msg)

def run():
    with sync_playwright() as p:
        br = p.chromium.launch()
        ctx = br.new_context(viewport={"width": 1600, "height": 950})
        page = ctx.new_page()
        errors = []
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
        page.on("pageerror", lambda e: errors.append(str(e)))

        print("\n== mode A / zh ==")
        page.goto(BASE + "/scout.html?lang=zh", wait_until="networkidle")
        page.wait_for_timeout(700)
        n = page.evaluate("S.data.matches.length")
        check(n == 942, f"matches = {n} (2026 full season)")
        maps = page.evaluate("Object.keys(S.data.maps)")
        check(sorted(maps) == sorted(["mp_rr_desertlands_hu", "mp_rr_tropic_island_mu2",
                                     "mp_rr_district", "mp_rr_olympus_mu3"]),
              f"maps = {maps}")
        radii = page.evaluate("S.radii")
        check(abs((radii.get("1") or 0) - 4974) < 60, f"R1 radius = {radii.get('1')}")
        r2 = page.evaluate("(()=>{const a=S.data.matches.filter(m=>m.map===S.map).map(m=>m.rings.find(r=>r.l===2)).filter(Boolean).map(r=>r.r).sort((x,y)=>x-y);return a[a.length>>1]})()")
        check(2300 < r2 < 2500, f"R2 radius = {r2:.0f}")
        check(page.evaluate("document.getElementById('scopeLine').textContent").find("942") >= 0,
              "scope line shows 942")
        check(page.evaluate("document.querySelectorAll('#mapChips .chip').length") == 4,
              "4 map chips")

        # place R1 near Barometer-ish centre
        page.evaluate("placeRing(9890, 6590)")
        page.wait_for_timeout(300)
        m1 = page.evaluate("S.matches.length")
        p1 = page.evaluate("document.querySelectorAll('#predList .prow').length")
        check(m1 > 3, f"R1 -> {m1} matches")
        check(p1 > 0, f"R1 -> {p1} predicted POIs")
        ring = page.evaluate("S.placed[0].r")
        check(abs(ring - 4974) < 60, f"placed R1 r = {ring:.0f} (not 12515)")
        tgt_final = page.evaluate("JSON.stringify(S.predPOIs.map(p=>[p.name,p.share]))")

        page.evaluate("S.predTarget='final'; search()")
        page.wait_for_timeout(200)
        tf = page.evaluate("document.getElementById('predRing').textContent")
        page.evaluate("S.predTarget='next'; search()")
        page.wait_for_timeout(200)
        tn = page.evaluate("document.getElementById('predRing').textContent")
        check(tf != tn, f"final vs next label differ ('{tf}' / '{tn}')")

        # ladder R1..R4
        page.evaluate("S.predTarget='final'")
        page.evaluate("S.placed=[]; S.nextLevel=1; refreshAll();")
        page.evaluate("placeRing(9890,6590); placeRing(10000,6000); placeRing(10400,5600); placeRing(10700,5400);")
        page.wait_for_timeout(300)
        ladder = page.evaluate("S.placed.map(p=>[p.level, Math.round(p.r)])")
        print("     ladder:", ladder)
        check(len(ladder) == 4, f"placed {len(ladder)} rings")
        check(ladder[0][1] > ladder[1][1] > ladder[2][1] > ladder[3][1], "radii strictly shrink")
        check(abs(ladder[3][1] - 642) < 40, f"R4 radius = {ladder[3][1]}")
        # containment
        inside = page.evaluate("""(()=>{let bad=0;for(let i=1;i<S.placed.length;i++){const a=S.placed[i-1],b=S.placed[i];
            if(Math.hypot(a.x-b.x,a.y-b.y) > a.r-b.r+1e-6) bad++;}return bad;})()""")
        check(inside == 0, "every child ring sits inside its parent")
        page.screenshot(path=str(OUT / "A-zh-ladder4.png"))

        # drag a centre
        page.evaluate("moveCentre(0, 9200, 7000); search();")
        page.wait_for_timeout(150)
        moved = page.evaluate("Math.round(S.placed[0].x)")
        check(moved != 9890, f"centre drag moved ring1 to x={moved}")

        print("\n== mode A / en ==")
        page.goto(BASE + "/scout.html?lang=en", wait_until="networkidle")
        page.wait_for_timeout(600)
        txt = page.evaluate("(()=>{const c=document.querySelector('#langSw').cloneNode(true);c.remove();"
                            "const b=document.body.cloneNode(true);b.querySelector('#langSw')?.remove();"
                            "return b.innerText})()")
        zh_chars = [c for c in txt if "\u4e00" <= c <= "\u9fff"]
        check(not zh_chars, f"no CJK left in EN mode (found {len(zh_chars)}: {''.join(zh_chars[:20])})")
        check(page.evaluate("I18N.lang") == "en", "I18N.lang = en")
        page.evaluate("placeRing(9890,6590); placeRing(10000,6000)")
        page.wait_for_timeout(300)
        names = page.evaluate("[...document.querySelectorAll('#predList .nm')].map(n=>n.textContent)")
        check(all(all(ord(c) < 128 for c in s) for s in names), f"EN POI names ASCII: {names[:2]}")
        page.screenshot(path=str(OUT / "A-en.png"))

        print("\n== mode B / zh ==")
        page.goto(BASE + "/index.html?lang=zh", wait_until="networkidle")
        page.wait_for_timeout(800)
        check(page.evaluate("S.pts.length") > 0, f"overview pts = {page.evaluate('S.pts.length')}")
        rows = page.evaluate("document.querySelectorAll('#poiList .pr').length")
        check(rows > 5, f"overview POI rows = {rows}")
        check(page.evaluate("document.querySelectorAll('#stageChips .chip').length") >= 4,
              "stage chips present")
        page.screenshot(path=str(OUT / "B-zh.png"))

        # heat layer offset regression: pan then verify no crash / layer drawn
        page.evaluate("S.view.ox -= 40; S.view.oy -= 20;")
        page.wait_for_timeout(200)
        page.mouse.move(700, 500)
        page.wait_for_timeout(200)
        page.screenshot(path=str(OUT / "B-zh-pan.png"))

        print("\n== mode B / en ==")
        page.goto(BASE + "/index.html?lang=en", wait_until="networkidle")
        page.wait_for_timeout(800)
        txt = page.evaluate("(()=>{const c=document.querySelector('#langSw').cloneNode(true);c.remove();"
                            "const b=document.body.cloneNode(true);b.querySelector('#langSw')?.remove();"
                            "return b.innerText})()")
        zh = [c for c in txt if "\u4e00" <= c <= "\u9fff"]
        check(not zh, f"overview EN has no CJK ({len(zh)} found)")
        page.screenshot(path=str(OUT / "B-en.png"))

        print("\n== navigation ==")
        page.goto(BASE + "/scout.html?lang=en", wait_until="networkidle")
        page.wait_for_timeout(400)
        page.click(".shell-nav a[data-nav]")
        page.wait_for_timeout(900)
        check("index.html" in page.url and "lang=en" in page.url,
              f"nav to overview keeps lang: {page.url}")
        page.click(".shell-nav a[data-nav]")
        page.wait_for_timeout(900)
        check("scout.html" in page.url, f"nav back: {page.url}")

        print("\n== file:// double-click ==")
        fp = ctx.new_page()
        ferr = []
        fp.on("pageerror", lambda e: ferr.append(str(e)))
        fp.goto((APP / "scout.html").as_uri())
        fp.wait_for_timeout(900)
        check(fp.evaluate("S.data.matches.length") == 942, "file:// scout loads via data.js")
        check(not ferr, f"file:// no page errors {ferr}")

        print("\n== mobile 420 ==")
        m = ctx.new_page()
        m.set_viewport_size({"width": 420, "height": 900})
        m.goto(BASE + "/scout.html?lang=zh", wait_until="networkidle")
        m.wait_for_timeout(600)
        ov = m.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth")
        check(ov <= 1, f"no horizontal overflow ({ov})")
        m.screenshot(path=str(OUT / "A-mobile.png"))

        br.close()

    print("\nconsole errors:", errors[:6] if errors else "none")
    if errors:
        fail.append("console errors present")
    print("\nRESULT:", "ALL PASS" if not fail else f"{len(fail)} FAILURES")
    for f in fail:
        print("  -", f)

run()