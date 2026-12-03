"""QA for the rebuilt overview landing page + scout upgrades."""
import pathlib
from playwright.sync_api import sync_playwright

ROOT = pathlib.Path(__file__).resolve().parent.parent
BASE = "http://127.0.0.1:8900"
OUT = ROOT / "recon" / "v3"
OUT.mkdir(parents=True, exist_ok=True)

fail = []
def check(ok, msg):
    print(("  ok  " if ok else "  FAIL") + "  " + msg)
    if not ok:
        fail.append(msg)

with sync_playwright() as p:
    br = p.chromium.launch()
    ctx = br.new_context(viewport={"width": 1600, "height": 950})
    page = ctx.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("console", lambda m: errors.append("CONSOLE:" + m.text) if m.type == "error" else None)

    print("\n== landing page is the overview ==")
    page.goto(BASE + "/index.html?lang=zh", wait_until="networkidle")
    page.wait_for_timeout(900)
    check(page.evaluate("!!document.getElementById('ringChips')") and
          page.evaluate("!!document.getElementById('scaleCard')"), "index.html is the overview")
    nav = page.evaluate("[...document.querySelectorAll('.shell-nav a')].map(a=>a.textContent)")
    check(nav == ["全图总览", "实时探圈", "猜圈训练"], f"nav order {nav}")
    regs = page.evaluate("[...document.querySelectorAll('#regChips .chip')].map(c=>c.textContent.replace(/\\d+$/,''))")
    check("EMEA" in regs and "国际赛" in regs, f"regions {regs}")
    page.screenshot(path=str(OUT / "B-zh-heat.png"))

    print("\n== scale card ==")
    n = page.evaluate("document.querySelectorAll('#scSvg circle').length")
    check(n >= 6, f"scale card circles = {n}")

    print("\n== hover highlight (poi_id bug) ==")
    row = page.evaluate("""(()=>{const r=document.querySelector('#poiList .pr');
        const b=r.getBoundingClientRect(); return {x:b.x+b.width/2, y:b.y+b.height/2};})()""")
    page.mouse.move(row["x"], row["y"])
    page.wait_for_timeout(250)
    hi = page.evaluate("S.poiHover && S.poiHover.id")
    ok = page.evaluate("""(()=>{ if(!S.poiHover) return false;
        return S.pts.some(p=>p.ring.poi_id===S.poiHover.id); })()""")
    check(hi is not None and ok, f"hover aggregate carries id={hi}")
    page.screenshot(path=str(OUT / "B-zh-hover.png"))

    print("\n== smart rings mode ==")
    page.evaluate("S.mode='rings'; markOn('viewChips','rings'); refresh();")
    page.wait_for_timeout(500)
    page.mouse.move(800, 500)
    page.screenshot(path=str(OUT / "B-zh-rings.png"))

    print("\n== single-match 6-ring replay ==")
    page.evaluate("S.mode='heat'; markOn('viewChips','heat'); refresh();")
    page.wait_for_timeout(400)
    pt = page.evaluate("""(()=>{const p=S.pts[10]; const v=toScreen(p.x,p.y);
        const r=document.getElementById('cv').getBoundingClientRect();
        return {x:r.left+v.x, y:r.top+v.y, id:p.m.id};})()""")
    page.mouse.click(pt["x"], pt["y"])
    page.wait_for_timeout(500)
    check(page.evaluate("!!S.replay"), "click a dot opens replay")
    steps = page.evaluate("document.querySelectorAll('#rbSteps button').length")
    check(steps == page.evaluate("S.replay.rings.length") + 1,
          f"replay steps = {steps} = all + {steps-1} rings")
    page.keyboard.press("ArrowRight")
    page.keyboard.press("ArrowRight")
    page.wait_for_timeout(250)
    check(page.evaluate("S.replayLevel") == 2, "arrow keys step the ladder")
    page.screenshot(path=str(OUT / "B-zh-replay6.png"))
    page.keyboard.press("Escape")
    page.wait_for_timeout(250)
    check(not page.evaluate("!!S.replay"), "Esc closes replay")

    print("\n== conditional final zone ==")
    page.evaluate("""(()=>{ [...document.querySelectorAll('#ringChips .chip')]
        .find(c=>c.dataset.code==='2').click(); })()""")
    page.wait_for_timeout(500)
    page.evaluate("document.querySelector('#poiList .pr').click()")
    page.wait_for_timeout(600)
    check(not page.evaluate("document.getElementById('condSec').hidden"), "conditional block visible")
    rows = page.evaluate("document.querySelectorAll('#condList .crow').length")
    check(rows > 0, f"cond destinations = {rows}")
    tot = page.evaluate("S.condAgg.reduce((a,b)=>a+b.n,0)")
    check(tot == page.evaluate("S.lockPts.length"), f"percentages cover all {tot} games")
    check(page.evaluate("S.lockPts.length") > 3, f"locked games = {page.evaluate('S.lockPts.length')}")
    page.screenshot(path=str(OUT / "B-zh-cond.png"))
    # drill down
    page.evaluate("document.querySelector('#condList .crow').click()")
    page.wait_for_timeout(400)
    check(page.evaluate("document.querySelectorAll('#condList .cmrow').length") > 0, "drill-down match list")
    page.screenshot(path=str(OUT / "B-zh-cond-drill.png"))

    print("\n== box select ==")
    page.evaluate("S.lock=null; refresh();")
    b = page.locator("#cv").bounding_box()
    page.keyboard.down("Shift")
    page.mouse.move(b["x"] + 380, b["y"] + 220)
    page.mouse.down()
    page.mouse.move(b["x"] + 690, b["y"] + 470, steps=8)
    page.mouse.up()
    page.keyboard.up("Shift")
    page.wait_for_timeout(500)
    check(page.evaluate("!!S.box"), "shift+drag sets a box filter")
    print("     matches in box:", page.evaluate("S.pts.length"))

    print("\n== EN mode ==")
    page.goto(BASE + "/index.html?lang=en", wait_until="networkidle")
    page.wait_for_timeout(900)
    txt = page.evaluate("""(()=>{const b=document.body.cloneNode(true);
        b.querySelector('#langSw')?.remove(); return b.innerText})()""")
    zh = [c for c in txt if "\u4e00" <= c <= "\u9fff"]
    check(not zh, f"no CJK in EN overview ({len(zh)} found: {''.join(zh[:12])})")
    page.screenshot(path=str(OUT / "B-en-heat.png"))

    print("\n== scout page ==")
    page.goto(BASE + "/scout.html?lang=zh", wait_until="networkidle")
    page.wait_for_timeout(800)
    check(page.evaluate("document.querySelectorAll('#levelRow .btn').length") == 5,
          "5 place buttons (R1-R5)")
    page.evaluate("placeRing(9890,6590); placeRing(10000,6000);")
    page.wait_for_timeout(600)
    check(page.evaluate("S.matches.length") > 3, f"matches {page.evaluate('S.matches.length')}")
    brief = page.evaluate("document.getElementById('brief').innerText")
    check("同向" in brief or "回拉" in brief, f"brief card filled: {brief[:40]!r}")
    page.screenshot(path=str(OUT / "A-zh-brief.png"))

    print("\n== pool filter + blind layer ==")
    page.evaluate("""(()=>{const c=[...document.querySelectorAll('#stageChips .chip')]
        .find(x=>x.textContent.includes('拉斯维加斯')); if(c) c.click();})()""")
    page.wait_for_timeout(500)
    print("     pool after Vegas filter:", page.evaluate("pool().length"))
    check(page.evaluate("pool().length") < 175, "stage filter narrows the pool")
    page.evaluate("S.league='all'; S.region='all'; buildPoolChips(); refreshAll();")
    page.click("#tgBlind")
    page.wait_for_timeout(400)
    check(page.evaluate("S.layers.blind") is True, "blind layer toggled on")
    page.evaluate("fitView();")
    page.wait_for_timeout(300)
    page.screenshot(path=str(OUT / "A-zh-blind.png"))

    br.close()

print("\npage errors:", errors[:6] if errors else "none")
if errors:
    fail.append("runtime errors")
print("\nRESULT:", "ALL PASS" if not fail else f"{len(fail)} FAILURES")
for f in fail:
    print("  -", f)