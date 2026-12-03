"""Final verification screenshots + cross-checks for the delivery checklist."""
import pathlib
from playwright.sync_api import sync_playwright

ROOT = pathlib.Path(__file__).resolve().parent.parent
BASE = "http://127.0.0.1:8900"
OUT = ROOT / "recon" / "final"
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
    page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)

    # ---------- A: single R1 ----------
    page.goto(BASE + "/scout.html?lang=zh&map=mp_rr_tropic_island_mu2", wait_until="networkidle")
    page.wait_for_timeout(800)
    page.evaluate("S.predTarget='final'; placeRing(10000,6000);")
    page.wait_for_timeout(500)
    page.mouse.move(700, 500)
    page.screenshot(path=str(OUT / "A-zh-R1.png"))

    # ---------- A: nested ladder R1..R4 ----------
    page.evaluate("S.placed=[]; S.nextLevel=1; refreshAll();")
    page.evaluate("placeRing(9800,6400);")
    page.evaluate("placeRing(10100,6100);")
    page.evaluate("placeRing(10350,5900);")
    page.evaluate("placeRing(10520,5760);")
    page.wait_for_timeout(500)
    ladder = page.evaluate("S.placed.map(p=>[p.level, Math.round(p.r)])")
    print("     ladder:", ladder)
    page.screenshot(path=str(OUT / "A-zh-ladder.png"))

    # zoom in to show the nesting proportion clearly
    page.evaluate("""(()=>{const c=S.placed[3];const v=toScreen(c.x,c.y);
        const z=0.055/S.view.scale; S.view.scale=0.055;
        S.view.ox=S.cw/2-c.x*S.view.scale; S.view.oy=S.ch/2-c.y*S.view.scale;})()""")
    page.wait_for_timeout(400)
    page.screenshot(path=str(OUT / "A-zh-ladder-zoom.png"))
    page.evaluate("fitView()")

    # ---------- final vs next consistency ----------
    # the cramped 4-ring ladder matches nothing, so use a realistic R1+R2 pair
    page.evaluate("S.placed=[]; S.nextLevel=1; S.predTarget='final'; refreshAll();")
    page.evaluate("placeRing(9890,6590); placeRing(10000,6000);")
    page.wait_for_timeout(500)
    print("     matches:", page.evaluate("S.matches.length"))
    top_final = page.evaluate("S.predPOIs[0].name_zh")
    row_final = page.evaluate("document.querySelector('#predList .prow .nm').textContent")
    label_final = page.evaluate("document.getElementById('predRing').textContent")
    page.screenshot(path=str(OUT / "A-zh-final.png"))
    page.evaluate("S.predTarget='next'; document.querySelectorAll('#targetSeg button').forEach(b=>b.classList.toggle('on', b.dataset.target==='next')); search();")
    page.wait_for_timeout(400)
    top_next = page.evaluate("S.predPOIs[0].name_zh")
    label_next = page.evaluate("document.getElementById('predRing').textContent")
    page.screenshot(path=str(OUT / "A-zh-next.png"))
    print(f"     final: {label_final} -> {top_final} | next: {label_next} -> {top_next}")
    check(top_final in row_final, "ranking row 1 matches hotspot POI")
    check(label_final != label_next, "target switch changes the ring label")

    # ---------- EN ----------
    page.goto(BASE + "/scout.html?lang=en&map=mp_rr_tropic_island_mu2", wait_until="networkidle")
    page.wait_for_timeout(700)
    page.evaluate("placeRing(9890,6590); placeRing(10000,6000); placeRing(10200,5800);")
    page.wait_for_timeout(500)
    page.screenshot(path=str(OUT / "A-en.png"))

    # ---------- overview ----------
    for lang in ("zh", "en"):
        page.goto(BASE + f"/index.html?lang={lang}&map=mp_rr_tropic_island_mu2", wait_until="networkidle")
        page.wait_for_timeout(900)
        page.screenshot(path=str(OUT / f"B-{lang}-R6.png"))
        page.evaluate("S.level=4; markOn('ringChips',4); refresh();")
        page.wait_for_timeout(500)
        page.screenshot(path=str(OUT / f"B-{lang}-R4.png"))

    # ---------- mobile ----------
    m = ctx.new_page()
    m.set_viewport_size({"width": 420, "height": 900})
    for page_name, tag in (("scout.html", "A"), ("index.html", "B")):
        m.goto(BASE + f"/{page_name}?lang=zh", wait_until="networkidle")
        m.wait_for_timeout(700)
        m.screenshot(path=str(OUT / f"{tag}-mobile.png"), full_page=False)

    br.close()

print("\npage errors:", errors[:5] if errors else "none")
print("RESULT:", "ALL PASS" if not fail else f"{len(fail)} FAILURES")
for f in fail:
    print("  -", f)