"""Interaction QA: hover preview, centre drag, replay bar, layer toggles."""
import pathlib
from playwright.sync_api import sync_playwright

ROOT = pathlib.Path(__file__).resolve().parent.parent
BASE = "http://127.0.0.1:8900"
OUT = ROOT / "recon" / "qa2"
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

    page.goto(BASE + "/scout.html?lang=zh", wait_until="networkidle")
    page.wait_for_timeout(700)

    print("\n== hover preview ==")
    box = page.locator("#cv").bounding_box()
    cx, cy = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    page.mouse.move(cx - 60, cy - 40)
    page.wait_for_timeout(200)
    check(page.evaluate("!!S.hoverW"), "hover world position tracked")
    cur = page.evaluate("document.getElementById('cursorPos').textContent")
    check("圈心" in cur, f"cursor readout: {cur!r}")
    page.screenshot(path=str(OUT / "A-zh-preview.png"))

    print("\n== place + drag centre ==")
    page.mouse.click(cx - 60, cy - 40)
    page.wait_for_timeout(300)
    check(page.evaluate("S.placed.length") == 1, "click placed ring 1")
    before = page.evaluate("[S.placed[0].x, S.placed[0].y]")
    s = page.evaluate("(()=>{const p=S.placed[0];const v=toScreen(p.x,p.y);"
                      "const r=document.getElementById('cv').getBoundingClientRect();"
                      "return {x:r.left+v.x, y:r.top+v.y};})()")
    page.mouse.move(s["x"], s["y"])
    page.mouse.down()
    page.mouse.move(s["x"] + 70, s["y"] + 40, steps=8)
    page.mouse.up()
    page.wait_for_timeout(300)
    after = page.evaluate("[S.placed[0].x, S.placed[0].y]")
    check(after != before, f"centre dragged {before} -> {after}")
    check(page.evaluate("S.placed.length") == 1, "drag did not place an extra ring")

    print("\n== replay bar ==")
    rows = page.evaluate("document.querySelectorAll('#matchList .mrow').length")
    check(rows > 0, f"{rows} match rows")
    page.evaluate("document.querySelector('#matchList .mrow').click()")
    page.wait_for_timeout(300)
    check(page.evaluate("document.getElementById('replayBar').classList.contains('show')"),
          "replay bar shown")
    steps = page.evaluate("document.querySelectorAll('#rbSteps button').length")
    check(steps >= 2, f"replay steps = {steps}")
    page.keyboard.press("ArrowRight")
    page.wait_for_timeout(150)
    lv = page.evaluate("S.playLevel")
    check(lv == 1, f"ArrowRight -> level {lv}")
    page.screenshot(path=str(OUT / "A-zh-replay.png"))
    page.keyboard.press("Escape")
    page.wait_for_timeout(200)
    check(not page.evaluate("document.getElementById('replayBar').classList.contains('show')"),
          "Esc closes replay")

    print("\n== layer toggles ==")
    page.click("#tgPoi")
    page.wait_for_timeout(150)
    check(page.evaluate("S.layers.poi") is False, "POI names toggled off")
    page.screenshot(path=str(OUT / "A-zh-nolabels.png"))
    page.click("#tgPoi")
    page.click("#tgPoly")
    page.wait_for_timeout(150)
    check(page.evaluate("S.layers.poly") is False, "POI outlines toggled off")
    page.click("#tgPoly")

    print("\n== overview drag ==")
    page.goto(BASE + "/index.html?lang=zh", wait_until="networkidle")
    page.wait_for_timeout(800)
    b2 = page.locator("#cv").bounding_box()
    ox0 = page.evaluate("S.view.ox")
    page.mouse.move(b2["x"] + b2["width"] / 2, b2["y"] + b2["height"] / 2)
    page.mouse.down()
    page.mouse.move(b2["x"] + b2["width"] / 2 - 90, b2["y"] + b2["height"] / 2 - 50, steps=10)
    # mid-drag the cached heat layer must be reused, i.e. its origin differs
    midox = page.evaluate("[S.view.ox, dens.ox]")
    page.mouse.up()
    page.wait_for_timeout(400)
    ox = page.evaluate("S.view.ox")
    check(abs(ox - ox0) > 10, f"pan moved view ({ox0:.1f} -> {ox:.1f})")
    check(abs(midox[0] - midox[1]) > 10,
          f"mid-drag layer reuse offset {midox[0]:.1f} vs {midox[1]:.1f}")
    page.screenshot(path=str(OUT / "B-zh-pan2.png"))
    # hover a dot for the tooltip
    page.mouse.move(b2["x"] + b2["width"] / 2, b2["y"] + b2["height"] / 2)
    page.wait_for_timeout(400)
    page.screenshot(path=str(OUT / "B-zh-hover.png"))

    br.close()

print("\npage errors:", errors[:5] if errors else "none")
if errors:
    fail.append("runtime errors")
print("\nRESULT:", "ALL PASS" if not fail else f"{len(fail)} FAILURES")
for f in fail:
    print("  -", f)