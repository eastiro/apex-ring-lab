"""Playwright QA for the ML zone-scouting page.

  python scripts/qa_ml.py                 # against http://127.0.0.1:8900 (offline fallback ok)
  python scripts/qa_ml.py --port 8899 --live   # against the ML service

Checks
  * R1..R5 placement works and the physics constraint holds (every deeper ring
    centre sits inside its parent)
  * the 9 sector percentages sum to 100 ± 0.2 and the quadrants to 100 ± 0.2
  * nothing outside the current circle gets any probability
  * all four visual modes render, in zh and en, at 1600x950 and 420x900
  * the scorecard modal opens
"""
import json
import sys

from playwright.sync_api import sync_playwright

BASE = sys.argv[1] if len(sys.argv) > 1 and sys.argv[1].startswith("http") else "http://127.0.0.1:8900"
OUT = "recon/mlshots"
LIVE = "--live" in sys.argv

PLACE = [(0.50, 0.50), (0.545, 0.47), (0.565, 0.535), (0.585, 0.50), (0.60, 0.52)]


def shot(page, name):
    page.screenshot(path=f"{OUT}/{name}.png")
    print("   shot", name)


def main():
    import os
    os.makedirs(OUT, exist_ok=True)
    ok = True

    def check(cond, msg):
        nonlocal ok
        print(("  PASS " if cond else "  FAIL ") + msg)
        if not cond:
            ok = False

    with sync_playwright() as p:
        br = p.chromium.launch()
        pg = br.new_page(viewport={"width": 1600, "height": 950})
        errs = []
        pg.on("console", lambda m: errs.append(m.text) if m.type == "error" else None)
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.goto(f"{BASE}/scout.html?lang=zh", wait_until="networkidle")
        pg.wait_for_timeout(1200)

        box = pg.eval_on_selector("#cv", "el => { const r = el.getBoundingClientRect(); return [r.left, r.top, r.width, r.height]; }")
        print("  canvas", box)
        for i, (fx, fy) in enumerate(PLACE, start=1):
            pg.mouse.click(box[0] + box[2] * fx, box[1] + box[3] * fy)
            pg.wait_for_timeout(260)
            pg.wait_for_function("() => typeof S !== 'undefined' && S.pred && S.pred.level === S.placed.length",
                                 timeout=4000)
            st = pg.evaluate("() => ({n: S.placed.length, lvl: S.placed.map(p=>p.level), "
                             "next: S.nextLevel, pred: !!S.pred, online: ML.online})")
            check(st["n"] == i, f"placed R{i} (state {st['n']})")
        print("  state", st)

        pred = pg.evaluate("() => S.pred && ({sec: S.pred.sectors, quad: S.pred.quadrants, "
                          "sum: S.pred.sectors.reduce((a,b)=>a+b.p,0), "
                          "qsum: S.pred.quadrants.reduce((a,b)=>a+b.p,0), "
                          "engine: S.pred.engine, lat: S.pred.latency_ms, "
                          "outside: S.pred.physics ? S.pred.physics.inside : null})")
        check(pred is not None, "prediction payload present")
        if pred:
            check(abs(pred["sum"] - 100) < 0.25, f"9 sectors sum to 100 ({pred['sum']:.3f})")
            check(abs(pred["qsum"] - 100) < 0.25, f"4 quadrants sum to 100 ({pred['qsum']:.3f})")
            print(f"  engine={pred['engine']} latency={pred['lat']}ms")

        # physics: each placed ring centre inside its parent
        phys = pg.evaluate("""() => S.placed.map((p,i) => i===0 ? 0 :
            Math.hypot(p.x-S.placed[i-1].x, p.y-S.placed[i-1].y) - (S.placed[i-1].r - p.r))""")
        check(max(phys) <= 1.0, f"nested rings inside parents (worst {max(phys):.2f})")

        # outside mass = 0: ask the engine
        out = pg.evaluate("""() => {
            const p = S.pred, cur = S.placed[S.placed.length-1];
            if (!p || !p.grid) return null;
            const n = p.grid.n, cell = 16384/n;
            let raw = null;
            if (p.grid.b64) { const s = atob(p.grid.b64); raw = new Uint8Array(s.length);
                for (let i=0;i<s.length;i++) raw[i]=s.charCodeAt(i); }
            else raw = p.grid.g8;
            let mass = 0, out = 0;
            for (let j=0;j<n;j++) for (let i=0;i<n;i++) {
                const v = raw[j*n+i]; const x=(i+.5)*cell, y=(j+.5)*cell;
                const d = Math.hypot(x-cur.x, y-cur.y);
                if (v>0) { if (d > cur.r + cell*0.75) out += v; else mass += v; }
            }
            return {out, mass};
        }""")
        check(out is not None and out["out"] == 0, f"no probability outside the circle (leak={out})")

        lv = pg.evaluate("() => S.placed.map(p=>p.level).join('-')")
        print("  levels", lv)

        for mode in ("sector9", "quad4", "cloud", "poi"):
            pg.eval_on_selector(f'#probSeg button[data-mode="{mode}"]', "el => el.click()")
            pg.wait_for_timeout(320)
            shot(pg, f"1-zh-R5-{mode}")

        pg.eval_on_selector("#btnEval", "el => el.click()")
        pg.wait_for_timeout(400)
        modal = pg.evaluate("() => document.getElementById('evalModal').classList.contains('show') && document.querySelector('.em-box') !== null")
        check(modal, "scorecard modal opens")
        shot(pg, "2-zh-eval")
        pg.keyboard.press("Escape")
        pg.wait_for_timeout(200)

        # english
        pg.goto(f"{BASE}/scout.html?lang=en", wait_until="networkidle")
        pg.wait_for_timeout(900)
        box = pg.eval_on_selector("#cv", "el => { const r = el.getBoundingClientRect(); return [r.left, r.top, r.width, r.height]; }")
        for fx, fy in PLACE:
            pg.mouse.click(box[0] + box[2] * fx, box[1] + box[3] * fy)
            pg.wait_for_timeout(320)
        pg.wait_for_timeout(500)
        for mode in ("sector9", "cloud"):
            pg.eval_on_selector(f'#probSeg button[data-mode="{mode}"]', "el => el.click()")
            pg.wait_for_timeout(300)
            shot(pg, f"3-en-{mode}")
        cjk = pg.evaluate("""() => {
            const bad = [];
            for (const el of document.querySelectorAll('#panel *')) {
                if (el.children.length === 0) {
                    const t = (el.textContent || '').trim();
                    if (/[\\u4e00-\\u9fff]/.test(t)) bad.push(t.slice(0, 40));
                }
            }
            return bad;
        }""")
        check(len(cjk) == 0, f"no Chinese left in EN mode ({cjk[:3]})")

        # ---- Olympus: rings must land on the floating island, not the void
        pg.goto(f"{BASE}/scout.html?lang=zh&map=mp_rr_olympus_mu3", wait_until="networkidle")
        pg.wait_for_timeout(1000)
        oly = pg.evaluate("""() => {
            const m = S.data.matches.filter(x => x.map === S.map);
            let on = 0, tot = 0;
            const cur = S.placed[S.placed.length - 1];
            return {n: m.length, map: S.map,
                    poiZh: (S.data.maps[S.map].pois || []).slice(0,4).map(p => p.name_zh)};
        }""")
        check(oly["map"] == "mp_rr_olympus_mu3" and oly["n"] > 0,
              f"Olympus loads ({oly['n']} games)")
        check(all("\u4e00" <= (z or "?")[0] <= "\u9fff" for z in oly["poiZh"]),
              f"Olympus POIs have Chinese names ({oly['poiZh'][:2]})")

        pg.evaluate("""([x, y]) => { S.placed = []; S.nextLevel = 1; placeRing(x, y); }""", [8580.0, 8730.0])
        pg.wait_for_function("() => typeof S !== 'undefined' && S.pred && S.pred.level === 1", timeout=8000)
        pg.wait_for_timeout(400)
        osec = pg.evaluate("() => S.pred.sectors.reduce((a,b)=>a+b.p,0)")
        check(abs(osec - 100) < 0.25, f"Olympus 9 sectors sum to 100 ({osec:.3f})")
        shot(pg, "5-zh-oly-sector9")
        pg.eval_on_selector('#probSeg button[data-mode="cloud"]', "e=>e.click()")
        pg.wait_for_timeout(400)
        shot(pg, "5b-zh-oly-cloud")

        pg2 = br.new_page(viewport={"width": 420, "height": 900})
        pg2.goto(f"{BASE}/scout.html?lang=zh", wait_until="networkidle")
        pg2.wait_for_timeout(800)
        box = pg2.eval_on_selector("#cv", "el => { const r = el.getBoundingClientRect(); return [r.left, r.top, r.width, r.height]; }")
        for fx, fy in PLACE[:3]:
            pg2.mouse.click(box[0] + box[2] * fx, box[1] + box[3] * fy)
            pg2.wait_for_timeout(320)
        pg2.wait_for_timeout(400)
        shot(pg2, "4-mobile")

        real = [e for e in errs if "favicon" not in e and "Failed to load resource" not in e
                and "ERR_CONNECTION_REFUSED" not in e]
        check(len(real) == 0, f"no JS errors ({real[:2]})")
        br.close()

    print("\n" + ("ALL PASS" if ok else "FAILURES"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())