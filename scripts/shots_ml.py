"""Deliverable screenshots for the ML zone-scouting layer (needs server.py)."""
import os
import sys

from playwright.sync_api import sync_playwright

BASE = sys.argv[1] if len(sys.argv) > 1 and sys.argv[1].startswith("http") else "http://127.0.0.1:8899"
OUT = "recon/final4"
PLACE = [(0.50, 0.50), (0.545, 0.47), (0.565, 0.535), (0.585, 0.50), (0.60, 0.52)]


def main():
    os.makedirs(OUT, exist_ok=True)
    with sync_playwright() as p:
        br = p.chromium.launch()
        pg = br.new_page(viewport={"width": 1600, "height": 950})
        errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.goto(f"{BASE}/scout.html?lang=zh", wait_until="networkidle")
        pg.wait_for_timeout(1500)

        box = pg.eval_on_selector("#cv", "el => { const r = el.getBoundingClientRect(); return [r.left, r.top, r.width, r.height]; }")

        RINGS = [(9020, 7420), (9720, 7760), (10380, 7980), (10720, 8090), (10980, 8150)]

        def place(n, wait=700):
            pg.evaluate("""([n, rings]) => {
                S.placed = []; S.nextLevel = 1;
                for (let i = 0; i < n; i++) placeRing(rings[i][0], rings[i][1]);
            }""", [n, RINGS])
            pg.wait_for_function("() => S.pred && S.pred.level === S.placed.length", timeout=8000)
            pg.wait_for_timeout(300)

        def mode(m):
            pg.eval_on_selector(f'#probSeg button[data-mode="{m}"]', "el => el.click()")
            pg.wait_for_timeout(350)

        place(1, 900)
        mode("sector9")
        pg.screenshot(path=f"{OUT}/1-zh-R1-sector9.png")
        print("shot 1")
        place(3, 800)
        mode("cloud")
        pg.screenshot(path=f"{OUT}/1b-zh-R3-cloud.png")
        print("shot 1b")

        place(5, 700)
        for m, name in (("sector9", "2-zh-R5-sector9"), ("cloud", "3-zh-R5-cloud"),
                        ("quad4", "4-zh-R5-quad4"), ("poi", "5-zh-R5-poi")):
            mode(m)
            pg.screenshot(path=f"{OUT}/{name}.png")
            print("shot", name)

        pg.eval_on_selector("#btnEval", "el => el.click()")
        pg.wait_for_timeout(500)
        pg.screenshot(path=f"{OUT}/6-zh-eval.png")
        print("shot 6")
        pg.keyboard.press("Escape")

        pg.goto(f"{BASE}/scout.html?lang=en", wait_until="networkidle")
        pg.wait_for_timeout(1200)
        box = pg.eval_on_selector("#cv", "el => { const r = el.getBoundingClientRect(); return [r.left, r.top, r.width, r.height]; }")
        place(5, 650)
        mode("sector9")
        pg.screenshot(path=f"{OUT}/7-en-R5-sector9.png")

        pg2 = br.new_page(viewport={"width": 420, "height": 900})
        pg2.goto(f"{BASE}/scout.html?lang=zh", wait_until="networkidle")
        pg2.wait_for_timeout(1200)
        b2 = pg2.eval_on_selector("#cv", "el => { const r = el.getBoundingClientRect(); return [r.left, r.top, r.width, r.height]; }")
        for fx, fy in PLACE[:4]:
            pg2.mouse.click(b2[0] + b2[2] * fx, b2[1] + b2[3] * fy)
            pg2.wait_for_timeout(450)
        pg2.wait_for_timeout(500)
        pg2.screenshot(path=f"{OUT}/8-mobile.png")
        print("shot 8")
        print("errors:", errs[:3])
        br.close()


if __name__ == "__main__":
    main()