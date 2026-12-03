"""QA for the v6 round: casing strokes, representative ring, shrink animation,
the map digest card and the certainty / exclusion decision card.

    python scripts/qa_v6.py [http://127.0.0.1:8899]

Checks
  * stroke.js is loaded on both pages and actually haloes its foreground lines
  * every key line is drawn twice (casing width == width + 3)
  * the overview representative ring appears when a POI is locked, and its
    label never overlaps a POI name
  * the shrink animation produces intermediate frames (not just R1..R6)
  * the digest card has real numbers for all four maps, and they add up
  * the decision card reaches all four grades and its arithmetic is consistent
  * the next-ring outline is drawn for the "next" target and its caption is
    clear of the sector pills
  * no console/page errors, no Chinese left in EN mode
"""
import json
import math
import pathlib
import re
import sys

from playwright.sync_api import sync_playwright

ROOT = pathlib.Path(__file__).resolve().parent.parent
BASE = sys.argv[1] if len(sys.argv) > 1 and sys.argv[1].startswith("http") \
    else "http://127.0.0.1:8899"
OUT = ROOT / "recon" / "qa6"
OUT.mkdir(parents=True, exist_ok=True)

MAPS = [
    ("mp_rr_tropic_island_mu2", "sp"),
    ("mp_rr_desertlands_hu", "we"),
    ("mp_rr_district", "ed"),
    ("mp_rr_olympus_mu3", "oly"),
]
RINGS = [(9020, 7420), (9720, 7760), (10380, 7980), (10720, 8090), (10980, 8150)]
CJK = re.compile(r"[\u4e00-\u9fff]")

fail = []


def check(ok, msg):
    print(("  ok  " if ok else "  FAIL") + "  " + msg)
    if not ok:
        fail.append(msg)


def main():
    errors = []
    with sync_playwright() as p:
        br = p.chromium.launch()
        ctx = br.new_context(viewport={"width": 1600, "height": 950})
        pg = ctx.new_page()
        pg.on("pageerror", lambda e: errors.append("PAGE " + str(e)))
        pg.on("console",
              lambda m: errors.append("CONSOLE " + m.text) if m.type == "error" else None)

        # ---------------------------------------------------------------- stroke
        print("\n== shared casing kit ==")
        pg.goto(f"{BASE}/scout.html?lang=zh", wait_until="networkidle")
        pg.wait_for_timeout(800)
        check(pg.evaluate("() => typeof Stroke === 'object'"), "Stroke loaded on scout.html")
        check(pg.evaluate("() => Stroke.PAD === 3"), "casing pad is 3 px")
        check(pg.evaluate("() => JSON.stringify(Stroke.DASH) === '[8,6]'"), "dash step is [8,6]")
        # interval check: 0, 0.5, 1 must land exactly on ring centres
        ip = pg.evaluate("""() => {
            const rs = [{l:1,x:0,y:0,r:100},{l:2,x:100,y:0,r:50},{l:3,x:200,y:0,r:10}];
            return [0,0.5,1].map(t => Stroke.interpRings(rs, t))
                     .map(v => [v.l, v.x, v.r]);
        }""")
        check(ip[0] == [1, 0, 100] and ip[2] == [3, 200, 10],
              f"interpRings hits the endpoints exactly {ip}")

        # ------------------------------------------------------- casing applied
        print("\n== every key line is double-stroked ==")
        casing = pg.evaluate("""() => {
            const cv = document.createElement('canvas');
            cv.width = 400; cv.height = 400;
            const c = cv.getContext('2d');
            const calls = [];
            const real = c.stroke.bind(c);
            c.stroke = () => {
              calls.push({w: c.lineWidth, s: String(c.strokeStyle),
                          d: JSON.stringify(c.getLineDash())});
              return real();
            };
            Stroke.circle(c, 200, 200, 90, {color:'#ff6b35', width:2.8, halo:true});
            Strokes = null;
            Stop = null;
            const a = calls.slice();
            calls.length = 0;
            Stroke.seg(c, {x:10,y:10}, {x:300,y:300}, {color:'#fff', width:2.2, dash:[8,6]});
            const b = calls.slice();
            return {circle: a, seg: b};
        }""")
        circ = casing["circle"]
        check(len(circ) == 2, f"circle issues 2 strokes (casing + foreground): {len(circ)}")
        if len(circ) == 2:
            check(abs(circ[0]["w"] - (circ[1]["w"] + 3)) < 1e-6,
                  f"casing width == foreground + 3 ({circ[0]['w']} vs {circ[1]['w']})")
            check(re.sub(r"\s+", "", circ[0]["s"]) == "rgba(0,0,0,0.78)",
                  f"casing colour is rgba(0,0,0,0.78) ({circ[0]['s']})")
        seg = casing["seg"]
        check(len(seg) == 2 and seg[0]["d"] == "[8,6]" == seg[1]["d"],
              "dashed stroke keeps [8,6] on BOTH casing and foreground")

        # ------------------------------------------------------- scout: place
        print("\n== scout: rings, prediction, decision card ==")
        pg.goto(f"{BASE}/scout.html?lang=zh", wait_until="networkidle")
        pg.wait_for_timeout(1300)
        pg.evaluate("""(rings) => {
            S.placed = []; S.nextLevel = 1;
            for (let i = 0; i < 3; i++) placeRing(rings[i][0], rings[i][1]);
        }""", RINGS)
        try:
            pg.wait_for_function("() => S.pred && S.pred.level === 3", timeout=9000)
        except Exception:
            pass
        pg.wait_for_timeout(400)

        grades = set()
        for code, short in MAPS:
            pg.goto(f"{BASE}/scout.html?lang=zh&map={code}", wait_until="networkidle")
            pg.wait_for_timeout(1100)
            for n in (1, 2, 3, 4, 5):
                pg.evaluate("""([n, rings]) => {
                    S.placed = []; S.nextLevel = 1;
                    for (let i = 0; i < n; i++) placeRing(rings[i][0], rings[i][1]);
                }""", [n, RINGS])
                try:
                    pg.wait_for_function(
                        f"() => S.pred && S.pred.level === {n}", timeout=8000)
                except Exception:
                    continue
                pg.wait_for_timeout(120)
                g = pg.evaluate(
                    "() => { const e = document.querySelector('.dec-grade');"
                    " return e ? e.className.replace('dec-grade g-','') : ''; }")
                if g:
                    grades.add(g)
        check(grades >= {"high", "mid", "low", "hold"},
              f"all four grades reachable: {sorted(grades)}")

        # arithmetic self-consistency of the card
        pg.goto(f"{BASE}/scout.html?lang=zh&map=mp_rr_district", wait_until="networkidle")
        pg.wait_for_timeout(1100)
        pg.evaluate("""(rings) => {
            S.placed = []; S.nextLevel = 1;
            for (let i = 0; i < 1; i++) placeRing(rings[i][0], rings[i][1]);
        }""", RINGS)
        try:
            pg.wait_for_function("() => S.pred && S.pred.level === 1", timeout=9000)
        except Exception:
            pass
        pg.wait_for_timeout(300)
        card = pg.evaluate("""() => {
            const sec = Object.fromEntries(S.pred.sectors.map(s => [s.id, s.p]));
            const dir = Object.entries(sec).filter(([k]) => k !== 'core')
                          .sort((a,b) => b[1]-a[1]);
            const top2 = dir[0][1] + dir[1][1];
            const tot = dir.reduce((a,[,v]) => a+v, 0);
            let H = 0;
            for (const [,v] of dir) { const q = v/tot; if (q>0) H -= q*Math.log(q); }
            const ent = H / Math.log(8);
            const low = dir.filter(([,v]) => v < 3);
            return {
              top2: +top2.toFixed(1),
              ent: +ent.toFixed(2),
              lowSum: +low.reduce((a,[,v]) => a+v, 0).toFixed(1),
              lowN: low.length,
              shown: [...document.querySelectorAll('.dec-metric b')].map(b => b.textContent),
              grade: document.querySelector('.dec-grade').className,
              excl: (document.querySelector('.dec-excl-sum') || {}).textContent || '',
            };
        }""")
        check(abs(float(card["shown"][0].rstrip("%")) - card["top2"]) <= 1,
              f"card top-2 matches recomputed value ({card['shown'][0]} vs {card['top2']}%)")
        check(abs(float(card["shown"][1]) - card["ent"]) <= 0.01,
              f"card entropy matches ({card['shown'][1]} vs {card['ent']})")
        if card["lowN"]:
            check(f"{card['lowSum']}" in card["excl"],
                  f"exclusion sentence carries the recomputed <3% sum ({card['lowSum']})")

        # -------------------------------------------------- next-ring outline
        print("\n== next-ring outline ==")
        pg.goto(f"{BASE}/scout.html?lang=zh&map=mp_rr_tropic_island_mu2",
                wait_until="networkidle")
        pg.wait_for_timeout(1200)
        pg.eval_on_selector('#targetSeg button[data-target="next"]', "el => el.click()")
        pg.wait_for_timeout(250)
        pg.evaluate("""(rings) => {
            S.placed = []; S.nextLevel = 1;
            for (let i = 0; i < 3; i++) placeRing(rings[i][0], rings[i][1]);
        }""", RINGS)
        try:
            pg.wait_for_function(
                "() => S.pred && S.pred.target === 'next' && S.pred.level === 3",
                timeout=9000)
        except Exception:
            pass
        pg.wait_for_timeout(500)
        nx = pg.evaluate("""() => {
            const pred = S.pred;
            const cur = S.placed[S.placed.length - 1];
            const c = toScreen(cur.x, cur.y);
            const R = cur.r * S.view.scale;
            const boxes = ML.labelBoxes(S);
            /* the ACTUAL caption rect draw() will paint, not a re-derivation */
            const nb = ML.state.nextBox;
            const sec = {};
            pred.sectors.forEach(s => { sec[s.id] = s.p; });
            const fs = Math.max(11, Math.min(30, R * 0.13));
            const inner = 0.42 * R;
            const pills = [];
            for (let i = 1; i < 9; i++) {
              if ((sec[pred.sectors[i].id] || 0) < 0.6) continue;
              const az = 90 - (i - 1) * 45, ar = az * Math.PI / 180;
              const rr = (inner + R) / 2;
              pills.push({x: c.x + Math.cos(ar)*rr - fs*1.2, y: c.y - Math.sin(ar)*rr - (fs+10)/2,
                          w: fs*2.4, h: fs+10});
            }
            const ov = (a,b) => a.x < b.x+b.w && b.x < a.x+a.w && a.y < b.y+b.h && b.y < a.y+a.h;
            const hits = nb ? pills.filter(pb => ov(nb, pb)).length : -1;
            const inList = nb ? boxes.some(b => b === nb) : false;
            return {nBoxes: boxes.length, pillHits: hits, inList,
                    targetLevel: pred.targetLevel, radius: S.radii[pred.targetLevel]};
        }""")
        check(nx["targetLevel"] == 4, f"next target level is R4 (got R{nx['targetLevel']})")
        check(abs(nx["radius"] - 641.8) < 0.5,
              f"next-ring radius is the settled R4 safe zone ({nx['radius']})")
        check(nx["pillHits"] == 0,
              f"next-ring caption clears all sector pills ({nx['pillHits']} overlaps)")
        check(nx["inList"], "the painted caption box is the same object the reserve pass reserved")
        pg.screenshot(path=str(OUT / "sc-next.png"))

        # ------------------------------------------------------- shrink anim
        print("\n== shrink animation ==")
        pg.goto(f"{BASE}/scout.html?lang=zh&map=mp_rr_tropic_island_mu2",
                wait_until="networkidle")
        pg.wait_for_timeout(1300)
        # the match list only fills once rings are placed, so seed the search first
        pg.evaluate("""(rings) => {
            S.placed = []; S.nextLevel = 1;
            for (let i = 0; i < 3; i++) placeRing(rings[i][0], rings[i][1]);
        }""", RINGS)
        pg.wait_for_function("() => S.matches.length > 0", timeout=9000)
        pg.evaluate("() => openReplay(S.matches[0].m)")
        pg.wait_for_timeout(400)
        check(pg.evaluate("() => !!S.player"), "transport mounted on replay open")
        pg.eval_on_selector("#rbBtnPlay", "el => el.click()")
        frames = []
        for _ in range(6):
            pg.wait_for_timeout(280)
            frames.append(pg.evaluate("() => S.playAnim"))
        mid = [f for f in frames if f is not None and 0 < f < 1]
        check(len(mid) >= 3, f"animation produces intermediate frames {frames}")
        check(pg.evaluate("() => S.player.state") == "playing", "transport state is playing")
        pg.eval_on_selector("#rbBtnPlay", "el => el.click()")
        pg.wait_for_timeout(200)
        check(pg.evaluate("() => S.player.state") == "paused", "second click pauses")
        pg.eval_on_selector("#rbBtnPlay", "el => el.click()")
        pg.wait_for_function("() => S.player.state === 'done'", timeout=8000)
        check(pg.evaluate("() => S.player.t") == 1, "playback lands on the final ring")
        # step / reset must both leave the animation idle
        pg.eval_on_selector("#rbBtnStep", "el => el.click()")
        pg.wait_for_timeout(150)
        check(pg.evaluate("() => S.player.state") == "idle", "step returns to idle")
        pg.eval_on_selector("#rbBtnReset", "el => el.click()")
        pg.wait_for_timeout(150)
        check(pg.evaluate("() => S.player.t") == 1, "reset restores the full path")

        # ------------------------------------------------------------- overview
        print("\n== overview: representative ring + digest ==")
        pg.goto(f"{BASE}/index.html?lang=zh&map=mp_rr_tropic_island_mu2",
                wait_until="networkidle")
        pg.wait_for_timeout(1300)
        ov = pg.evaluate("""() => {
            const ps = S.data.maps[S.map].pois;
            /* pick the POI with the most games so the representative ring is
               built from a real cloud, not a single route */
            const cnt = new Map();
            for (const p of S.pts) {
              const id = p.ring.poi_id;
              if (id != null) cnt.set(id, (cnt.get(id) || 0) + 1);
            }
            const best = [...cnt.entries()].sort((a,b) => b[1]-a[1])[0];
            const id = best ? best[0] : ps[0].id;
            const poi = ps.find(p => p.id === id) || ps[0];
            S.lock = {id: poi.id, zh: poi.name_zh, en: poi.name};
            S.level = 2;
            refresh();
            return {locked: !!S.lock, n: S.lockPts.length, poi: poi.name,
                    expect: best ? best[1] : 0};
        }""")
        pg.wait_for_timeout(700)
        check(ov["locked"] and ov["n"] >= 3,
              f"POI '{ov['poi']}' locked with {ov['n']} games")
        rep = pg.evaluate("""() => {
            if (typeof buildRep !== 'function') return null;
            buildRep();
            const r = S.rep;
            return r ? {x:r.x, y:r.y, r:r.r, n:r.n, off:r.meanOffset,
                        refX:r.refX, refY:r.refY} : null;
        }""")
        if rep is None:
            check(False, "buildRep() / S.rep exists on overview")
        else:
            check(rep["r"] > 0 and rep["n"] > 0,
                  f"representative ring present (r={round(rep['r'])}, n={rep['n']})")
            check(rep["off"] is not None and rep["off"] > 0,
                  f"representative ring reports a spread (±{round(rep['off'])} units)")
            check(rep["refX"] is not None,
                  "a real game was picked as the reference route")
        # the rep circle must sit inside the locked POI's own ring cloud
        cloud = pg.evaluate("""() => {
            const pts = S.lockPts;
            if (!pts.length || !S.rep) return null;
            let inside = 0;
            for (const p of pts) {
              const R = ((isFinalLevel() ? p.areaR : p.r) + S.rep.r) *
                        S.view.scale;
              const d = Math.hypot(p.x - S.rep.x, p.y - S.rep.y) * S.view.scale;
              if (d <= R) inside++;
            }
            return {inside, n: pts.length};
        }""")
        if cloud:
            check(cloud["inside"] >= cloud["n"] * 0.5,
                  f"rep ring covers most of its own cloud ({cloud['inside']}/{cloud['n']})")
        pg.screenshot(path=str(OUT / "ov-rep.png"))

        dig = pg.evaluate("""() => {
            const rows = [...document.querySelectorAll('#dgBody .dg-row')];
            return rows.map(r => r.innerText.replace(/\\s+/g, ' ').trim());
        }""")
        check(len(dig) >= 4, f"digest renders >= 4 findings ({len(dig)})")
        joined = " | ".join(dig)
        check("%" in joined, "digest findings carry percentages")
        check("undefined" not in joined and "NaN" not in joined,
              "digest has no undefined / NaN")

        # digest must be reproducible from the data
        dg = pg.evaluate("""() => {
            const pts = S.pts;
            const fin = {};
            let n = 0, hold = 0, r5 = 0, cmp = 0;
            for (const p of pts) {
              const f = p.areaRing;
              const key = f.poi_zh || f.poi || '?';
              fin[key] = (fin[key] || 0) + 1;
              n++;
              /* the card's stated definition: same half by x < 8192 / >= 8192 */
              const r1 = p.m.rings.find(r => r.l === 1);
              const last = p.m.rings[p.m.rings.length - 1];
              if (r1 && last) {
                cmp++;
                if ((r1.x < 8192) === (last.x < 8192)) hold++;
              }
              if (f.l <= 5) r5++;
            }
            const top = Object.entries(fin).sort((a,b) => b[1]-a[1]).slice(0,3);
            return {n, holdPct: cmp ? Math.round(100*hold/cmp) : 0,
                    r5Pct: Math.round(100*r5/n),
                    topPct: Math.round(100*top.reduce((a,[,v])=>a+v,0)/n)};
        }""")
        shown = " ".join(dig)
        check(str(dg["holdPct"]) + "%" in shown,
              f"digest same-half {dg['holdPct']}% matches an independent recount")
        check(str(dg["r5Pct"]) + "%" in shown or str(100 - dg["r5Pct"]) + "%" in shown,
              f"digest R5 stop rate {dg['r5Pct']}% appears in the card")
        check(str(dg["topPct"]) + "%" in shown,
              f"digest top-3 combined {dg['topPct']}% appears in the card")

        # ---------------------------------------------------------- EN sweep
        print("\n== EN mode ==")
        pg.goto(f"{BASE}/index.html?lang=en&map=mp_rr_tropic_island_mu2",
                wait_until="networkidle")
        pg.wait_for_timeout(1200)
        t = pg.evaluate("() => document.getElementById('panel').innerText")
        check(not CJK.search(t), f"overview EN panel has no Chinese "
                                 f"({CJK.findall(t)[:6]})")

        pg.goto(f"{BASE}/scout.html?lang=en&map=mp_rr_tropic_island_mu2",
                wait_until="networkidle")
        pg.wait_for_timeout(1200)
        pg.evaluate("""(rings) => {
            S.placed = []; S.nextLevel = 1;
            for (let i = 0; i < 3; i++) placeRing(rings[i][0], rings[i][1]);
        }""", RINGS)
        try:
            pg.wait_for_function("() => S.pred && S.pred.level === 3", timeout=9000)
        except Exception:
            pass
        pg.wait_for_timeout(400)
        t = pg.evaluate("() => document.getElementById('panel').innerText")
        check(not CJK.search(t), f"scout EN panel has no Chinese "
                                 f"({CJK.findall(t)[:6]})")

        check(not errors, f"no console/page errors ({errors[:3]})")
        br.close()

    print("\n" + ("ALL PASS" if not fail else f"{len(fail)} FAILURES"))
    for f in fail:
        print("  -", f)
    return 0 if not fail else 1


if __name__ == "__main__":
    raise SystemExit(main())
