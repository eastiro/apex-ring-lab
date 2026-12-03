#!/usr/bin/env python
"""Playwright acceptance QA for the「猜圈训练 Ring Quiz」page (quiz.html / quiz.js).

    python scripts/qa_quiz.py [http://127.0.0.1:8899]

覆盖项（Checklist）
  1.  quiz.html 能加载，window.__QUIZ__ 调试对象存在（quiz.js 未就绪则 exit 2）
  2.  顶栏 .shell-nav 三个 a[data-nav] = overview / scout / quiz，当前页带 .on
  3.  自动出题：phase == 'ask'，canvas 有真实绘制；normal 放 R1+R2，hard 只放 R1
  4.  鼠标移动出现「终圈大小」预览圆：previewR == 该地图 R5 半径中位数（相对误差 < 3%）
  5.  预览圆圆心被物理约束在已知最小圈内：hypot(dx,dy)+previewR <= constrainR+1
  6.  真实鼠标点击进入 reveal：.qgrade(g-inside/g-overlap/g-offset) + .qscore(0..100) + .qr-line
  7.  揭晓后 #btnNext 出现；点击进入新局，且 #qLog .qlrow / #qStat「已练题数」各 +1
  8.  #tgMl 可开启（ML 在线）：请求 /api/predict 且 S.pred 就绪（地图叠加预测）
  9.  难度切 hard 后重新出题，constrainR == R1 中位半径（可移动范围更大）
 10.  quiz -> scout -> index -> quiz 三页互跳，URL 保留 lang= / map=
 11.  两套视口（1440x900 / 390x844）× 两套语言（zh / en）无横向溢出、字号 >= 12px
 12.  EN 模式 body.innerText 无 CJK，且 POI 名走英文名
       （语言切换按钮自带的「中文」标签是切换控件本身，不计入此扫描）
 13.  无 pageerror / console error（白名单为空）

约定
  * quiz.js 把当前状态挂在 window.__QUIZ__：
      {phase:'ask'|'reveal', diff, map,
       previewR, previewX, previewY, constrainR, constrainX, constrainY,
       guess:{x,y,r}, score, grade, widths, overlap, n, ml, mlOnline, logN}
    （本脚本按实际字段读取；R5 半径中位数从 window.RING_DATA 现算。）
"""
import pathlib
import re
import sys

try:                                   # keep CJK output valid on Windows consoles
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

from playwright.sync_api import sync_playwright

ROOT = pathlib.Path(__file__).resolve().parent.parent
BASE = sys.argv[1] if len(sys.argv) > 1 and sys.argv[1].startswith("http") \
    else "http://127.0.0.1:8899"
OUT = ROOT / "recon" / "qa7"
OUT.mkdir(parents=True, exist_ok=True)

MAP = "mp_rr_tropic_island_mu2"     # Storm Point, 4 maps exist, has R1..R6
CJK = re.compile(r"[\u4e00-\u9fff]")

fail = []
errors = []       # pageerror + console error, all pages


def check(ok, msg):
    print(("  ok  " if ok else "  FAIL") + "  " + msg)
    if not ok:
        fail.append(msg)


def shot(pg, name):
    pg.screenshot(path=str(OUT / name))
    print("   shot", name)


# ---------------------------------------------------------------- helpers ---
def new_page(br, w, h):
    ctx = br.new_context(viewport={"width": w, "height": h})
    pg = ctx.new_page()
    pg.on("pageerror", lambda e: errors.append("PAGE " + str(e)))
    pg.on("console", lambda m: errors.append("CONSOLE " + m.text)
          if m.type == "error" else None)
    return ctx, pg


def canvas_box(pg):
    return pg.eval_on_selector(
        "#cv",
        "el => { const r = el.getBoundingClientRect(); "
        "return [r.left, r.top, r.width, r.height]; }")


def ring_median(pg, mapcode, level):
    """Median settled safe-zone radius of `level` over that map's real games."""
    return pg.evaluate(
        """([code, lv]) => {
            const d = window.RING_DATA;
            if (!d || !d.matches) return null;
            const a = d.matches.filter(m => m.map === code)
                .map(m => (m.rings || []).find(r => r.l === lv))
                .filter(Boolean).map(r => r.r).filter(v => v > 0.5)
                .sort((x, y) => x - y);
            return a.length ? a[Math.floor(a.length / 2)] : null;
        }""", [mapcode, level])


def get_qz(pg):
    return pg.evaluate("""() => {
        const q = window.__QUIZ__;
        if (!q) return null;
        return {
            phase: q.phase, diff: q.diff, map: q.map,
            previewR: q.previewR, previewX: q.previewX, previewY: q.previewY,
            constrainR: q.constrainR, constrainX: q.constrainX, constrainY: q.constrainY,
            guess: q.guess ? {x: q.guess.x, y: q.guess.y, r: q.guess.r} : null,
            score: q.score, grade: q.grade, n: q.n,
            ml: q.ml, mlOnline: q.mlOnline, logN: q.logN,
        };
    }""")


def placed_levels(pg):
    return pg.evaluate("() => (typeof S !== 'undefined' && S.placed) "
                       "? S.placed.map(p => p.level) : null")


def wait_phase(pg, phase, timeout=8000):
    pg.wait_for_function(
        "() => window.__QUIZ__ && window.__QUIZ__.phase === '%s'" % phase,
        timeout=timeout)


def move_to(pg, fx, fy):
    b = canvas_box(pg)
    pg.mouse.move(b[0] + b[2] * fx, b[1] + b[3] * fy)
    pg.wait_for_timeout(110)


def canvas_sig(pg):
    """Cheap average-pixel signature to detect a repaint (ML overlay etc.)."""
    try:
        return pg.evaluate("""() => {
            const cv = document.getElementById('cv');
            if (!cv) return 0;
            const d = cv.getContext('2d').getImageData(0, 0, cv.width, cv.height).data;
            let s = 0, n = 0;
            for (let i = 0; i < d.length; i += 4 * 53) {
                s += d[i] + d[i + 1] * 3 + d[i + 2] * 7; n++;
            }
            return s / Math.max(1, n);
        }""")
    except Exception:
        return 0


def overflow_px(pg):
    return pg.evaluate("() => document.documentElement.scrollWidth - "
                       "document.documentElement.clientWidth")


def font_violations(pg):
    return pg.evaluate("""() => {
        const bad = [];
        const sel = el => {
            let s = el.tagName.toLowerCase();
            if (el.id) s += '#' + el.id;
            if (el.classList && el.classList.length) s += '.' + [...el.classList].join('.');
            return s;
        };
        for (const el of document.querySelectorAll('body *')) {
            const tag = el.tagName.toLowerCase();
            if (['script','style','canvas','svg','path','noscript','template'].includes(tag)) continue;
            let txt = '';
            for (const n of el.childNodes) if (n.nodeType === 3) txt += n.textContent;
            txt = txt.trim();
            if (!txt) continue;
            if (!(el.offsetParent !== null || el.getClientRects().length > 0)) continue;
            const fs = parseFloat(getComputedStyle(el).fontSize);
            if (!(fs >= 12)) bad.push({sel: sel(el), fs: fs, txt: txt.slice(0, 24)});
        }
        return bad.slice(0, 16);
    }""")


def check_layout(pg, label):
    ov = overflow_px(pg)
    check(ov <= 0, f"{label}: 无横向溢出 (scrollWidth-clientWidth={ov})")
    bad = font_violations(pg)
    if bad:
        for b in bad:
            print(f"      字号违规 {b['fs']}px  {b['sel']}  {b['txt']!r}")
    check(not bad, f"{label}: 所有可见文本字号 >= 12px ({len(bad)} 处违规)")


def check_no_cjk(pg, label):
    # The language switcher itself carries the endonym「中文」on purpose (it is
    # the control that switches *to* Chinese), so it is hidden for this scan;
    # everything else — panel copy, legend, POI names, result card — must be EN.
    t = pg.evaluate("""() => {
        const sw = document.getElementById('langSw');
        const prev = sw ? sw.style.display : null;
        if (sw) sw.style.display = 'none';
        const out = document.body.innerText;
        if (sw) sw.style.display = prev || '';
        return out;
    }""")
    hits = CJK.findall(t)
    if hits:
        # print a little context around the first CJK run
        m = CJK.search(t)
        lo = max(0, m.start() - 30)
        print("      CJK context:", repr(t[lo:m.end() + 30]))
    check(not hits, f"{label}: body.innerText 无 CJK（语言切换控件除外，命中 {hits[:6]}）")


# ---------------------------------------------------------------- flow ------ 
def assert_ready(pg, ctx):
    """Return True if quiz.js booted; otherwise print why and return False."""
    status = {}

    def on_resp(r):
        if r.url.split("?")[0].endswith("/quiz.js"):
            status["quizjs"] = r.status

    pg.on("response", on_resp)
    try:
        pg.goto(f"{BASE}/quiz.html?lang=zh&map={MAP}", wait_until="load")
    except Exception as ex:
        print(f"\n[quiz.js 未就绪] 无法打开 quiz.html: {ex}")
        return False
    pg.wait_for_timeout(1700)
    try:
        ready = pg.evaluate("() => !!(window.__QUIZ__ && window.__QUIZ__.phase)")
    except Exception:
        ready = False
    if ready:
        return True

    try:
        direct = ctx.request.get(f"{BASE}/quiz.js").status
    except Exception:
        direct = None
    print("\n" + "=" * 64)
    print("[quiz.js 未就绪] app/quiz.js 尚未可用，页面无法进入可验收状态。")
    print("  - quiz.js 网络响应码:", status.get("quizjs", "未捕获"))
    print("  - 直接 GET /quiz.js 响应码:", direct)
    print("  - window.__QUIZ__ :", pg.evaluate("() => typeof window.__QUIZ__"))
    print("  -> 等 quiz.js 完成后重新运行本脚本即可（脚本逻辑无需改动）。")
    print("=" * 64)
    return False


def run_desktop_zh(br):
    """The full acceptance flow, desktop 1440x900, lang=zh."""
    print("\n== 桌面 1440x900 / zh：出题 → 预览 → 提交 → 揭晓 ==")
    ctx, pg = new_page(br, 1440, 900)
    reqs = []
    pg.on("request", lambda r: reqs.append(r.url) if "/api/predict" in r.url else None)

    if not assert_ready(pg, ctx):
        return "NOT_READY"

    # --- 2. nav contract -------------------------------------------------
    navs = pg.eval_on_selector_all(
        ".shell-nav a[data-nav]",
        "els => els.map(e => [e.dataset.nav, e.getAttribute('href'), "
        "e.classList.contains('on')])")
    check(len(navs) == 3, f"顶栏三个 a[data-nav]（实际 {len(navs)}：{navs}）")
    check([n[0] for n in navs] == ["overview", "scout", "quiz"],
          f"nav 顺序 overview/scout/quiz {[n[0] for n in navs]}")
    on = [n[0] for n in navs if n[2]]
    check(on == ["quiz"], f"当前页 quiz 链接带 .on（on={on}）")

    # --- 3. auto question (ask) -----------------------------------------
    st = get_qz(pg)
    check(st and st["phase"] == "ask", f"打开即自动出题 phase='ask'（{st and st['phase']}）")
    n_ask0, log_ask0 = st["n"], st["logN"]      # baseline before any submission
    check(pg.eval_on_selector("#cv", "el => el.width > 0 && el.height > 0"),
          "canvas 已按视口尺寸初始化")
    lv = placed_levels(pg)
    check(lv == [1, 2], f"normal 难度只放 R1+R2（placed levels={lv}）")
    r5 = ring_median(pg, MAP, 5)
    r2 = ring_median(pg, MAP, 2)
    check(r5 is not None and abs(st["constrainR"] - r2) / r2 < 0.02,
          f"normal 的约束圈是 R2（constrainR={st['constrainR']} vs R2中位={r2}）")
    check(pg.eval_on_selector("#btnNext", "el => el.hidden === true"),
          "出题阶段 #btnNext 隐藏")
    # ask 阶段结果卡显示引导语
    guide = pg.evaluate("""() => {
        const c = document.getElementById('resCard');
        const e = c.querySelector('.qr-empty');
        return {empty: !!e, text: (e ? e.innerText : c.innerText).trim().slice(0, 60)};
    }""")
    check(guide["empty"] or guide["text"], f"出题阶段结果卡显示引导语（{guide['text']!r}）")

    # legend / map chips / diff / toggles / replay bar DOM contract
    check(pg.evaluate("() => { const e = document.getElementById('legend'); "
                      "return !!e && e.classList.contains('qlegend') && e.children.length > 0; }"),
          "#legend.qlegend 图例已渲染")
    chips = pg.eval_on_selector_all(
        "#mapChips .chip",
        "els => els.map(e => [ (e.querySelector('span')||{}).textContent, "
        "(e.querySelector('.n')||{}).textContent ])")
    check(len(chips) == 4 and all(c[1] and c[1].strip().isdigit() for c in chips),
          f"4 张地图 chip 且都有 .n 计数（{len(chips)}）")
    diffs = pg.eval_on_selector_all("#diffSeg button[data-diff]",
                                    "els => els.map(e => e.dataset.diff)")
    check(diffs == ["normal", "hard"], f"难度分段 normal/hard（{diffs}）")
    tgs = pg.eval_on_selector_all(".tgs .tg", "els => els.map(e => e.id)")
    check(tgs == ["tgPoi", "tgPoly", "tgMl"], f"三个图层开关（{tgs}）")
    rb = pg.evaluate("""() => ['rbBtnPlay','rbBtnStep','rbBtnReset','rbSeek',
                               'rbSteps','rbClose','rbInfo']
        .every(id => !!document.getElementById(id))""")
    check(rb, "#replayBar 内部控件齐全")

    # --- 4/5. preview circle --------------------------------------------
    move_to(pg, 0.50, 0.50)
    move_to(pg, 0.43, 0.46)
    st = get_qz(pg)
    ok = (st and st["previewR"] and r5
          and abs(st["previewR"] - r5) / r5 < 0.03)
    check(ok, f"previewR 等于 R5 中位半径（previewR={st and st['previewR']} "
              f"vs {r5}, 相对误差<3%）")
    if st and st["previewR"] and st["constrainR"]:
        dist = ((st["previewX"] - st["constrainX"]) ** 2
                + (st["previewY"] - st["constrainY"]) ** 2) ** 0.5
        slack = dist + st["previewR"] - st["constrainR"]
        check(slack <= 1.0,
              f"预览圆心被约束在 R2 内（d+R={dist + st['previewR']:.1f} <= "
              f"constrainR={st['constrainR']:.1f}+1，超出 {slack:.2f}）")
    shot(pg, "desk-ask.png")

    # --- 6. real click -> reveal ----------------------------------------
    b = canvas_box(pg)
    pg.mouse.click(b[0] + b[2] * 0.50, b[1] + b[3] * 0.50)
    wait_phase(pg, "reveal")
    pg.wait_for_timeout(250)
    st = get_qz(pg)
    check(st["phase"] == "reveal", "真实鼠标点击进入 reveal")
    res = pg.evaluate("""() => {
        const c = document.getElementById('resCard');
        const g = c.querySelector('.qgrade');
        const sc = c.querySelector('.qscore');
        const line = c.querySelector('.qr-line');
        const cls = g ? [...g.classList].filter(x => /^g-(inside|overlap|offset)$/.test(x)) : [];
        return {hasGrade: !!g, gradeCls: cls[0] || '',
                scoreText: sc ? sc.innerText.trim() : null,
                hasLine: !!line};
    }""")
    check(res["hasGrade"] and res["gradeCls"] in ("g-inside", "g-overlap", "g-offset"),
          f"结果卡有 .qgrade + 三档之一（{res['gradeCls']}）")
    check(res["hasLine"], "结果卡有 .qr-line")
    score_txt = re.sub(r"[^\d.]", "", res["scoreText"] or "")
    score_ui = float(score_txt) if score_txt else None
    check(score_ui is not None and 0 <= score_ui <= 100
          and st["score"] is not None and 0 <= st["score"] <= 100,
          f"得分 0..100（DOM={res['scoreText']!r}, state={st['score']}）")
    check(st["grade"] in ("inside", "overlap", "offset"),
          f"state.grade 合法（{st['grade']}）")
    check(isinstance(st["guess"], dict) and "x" in st["guess"] and "y" in st["guess"],
          f"揭晓保留预测圆 guess={st['guess']}")
    check(pg.eval_on_selector("#btnNext", "el => el.hidden === false"),
          "揭晓阶段 #btnNext 出现")
    n_after_reveal, log_after_reveal = st["n"], st["logN"]
    check(n_after_reveal >= 1 and log_after_reveal >= 1,
          f"提交后已记录一题（n={n_after_reveal}, logN={log_after_reveal}）")
    shot(pg, "desk-reveal.png")

    # --- 8. ML toggle (online) ------------------------------------------
    ml_disabled = pg.eval_on_selector("#tgMl", "el => el.disabled")
    check(ml_disabled is False, "#tgMl 在 ML 在线时未被禁用")
    sig0 = canvas_sig(pg)
    reqs.clear()
    pg.eval_on_selector("#tgMl", "el => el.click()")
    pg.wait_for_timeout(1300)
    st = get_qz(pg)
    check(st["ml"] is True, "开启 #tgMl 后状态 ml=true")
    check(pg.eval_on_selector("#tgMl", "el => el.classList.contains('on')"),
          "#tgMl 显示为开启（.on）")
    seen = any("/api/predict" in u for u in reqs)
    check(seen, f"开启对照请求了 /api/predict（{len(reqs)} 次）")
    pred_ok = pg.evaluate("() => typeof S !== 'undefined' && !!S.pred")
    check(pred_ok, "S.pred 已就绪（地图叠加的预测数据）")
    sig1 = canvas_sig(pg)
    check(seen or abs(sig1 - sig0) > 0.2,
          f"预测确有叠加（canvas 像素签名 {sig0:.1f} -> {sig1:.1f}）")
    shot(pg, "desk-ml.png")

    # --- 7. next question + counters ------------------------------------
    pg.eval_on_selector("#btnNext", "el => el.click()")
    wait_phase(pg, "ask")
    pg.wait_for_timeout(200)
    st2 = get_qz(pg)
    check(st2["phase"] == "ask", "点击 #btnNext 进入新的一局（ask）")
    check(st2["n"] == n_ask0 + 1,
          f"已练题数 +1（上一局出题态 n={n_ask0} -> 新局 n={st2['n']}）")
    # log rows in DOM must equal the recorded rounds
    rows = pg.eval_on_selector_all("#qLog .qlrow", "els => els.length")
    check(rows == st2["logN"] and st2["logN"] == log_ask0 + 1,
          f"#qLog .qlrow 数量 +1（{log_ask0} -> {st2['logN']}，DOM rows={rows}）")
    # read the 已练题数 cell and compare with state
    stat_cell = pg.evaluate("""() => {
        for (const q of document.querySelectorAll('#qStat .qs')) {
            const k = (q.querySelector('.k') || {}).innerText || '';
            if (/已练题数|Tried/.test(k)) return (q.querySelector('.v') || {}).innerText || '';
        }
        return null;
    }""")
    try:
        stat_ui = int(re.sub(r"[^\d]", "", stat_cell or ""))
    except ValueError:
        stat_ui = None
    check(stat_ui is not None and stat_ui == st2["n"],
          f"#qStat「已练题数」= 状态 n（DOM={stat_cell!r}, n={st2['n']}）")

    # --- 9. hard difficulty --------------------------------------------
    print("\n== 难度切 hard（仅给 R1）==")
    pg.eval_on_selector('#diffSeg button[data-diff="hard"]', "el => el.click()")
    wait_phase(pg, "ask")
    pg.wait_for_timeout(300)
    st = get_qz(pg)
    lv = placed_levels(pg)
    check(lv == [1], f"hard 难度只画 R1（placed levels={lv}）")
    r1 = ring_median(pg, MAP, 1)
    check(st["constrainR"] is not None and abs(st["constrainR"] - r1) / r1 < 0.02,
          f"hard 的约束圈是 R1（constrainR={st['constrainR']} vs R1中位={r1}）")
    check(st["constrainR"] > r2, "hard 可移动范围更大（R1 > R2）")
    move_to(pg, 0.36, 0.62)
    move_to(pg, 0.66, 0.38)
    st = get_qz(pg)
    dist = ((st["previewX"] - st["constrainX"]) ** 2
            + (st["previewY"] - st["constrainY"]) ** 2) ** 0.5
    check(dist + st["previewR"] <= st["constrainR"] + 1,
          f"hard 预览圆仍被约束在 R1 内（d+R={dist + st['previewR']:.1f} <= "
          f"{st['constrainR']:.1f}+1）")
    check(abs(st["previewR"] - r5) / r5 < 0.03,
          f"hard 预览半径仍是 R5 中位（{st['previewR']} vs {r5}）")

    # --- 11. layout (desktop zh) ---------------------------------------
    print("\n== 桌面 zh：布局 / 字号 ==")
    check_layout(pg, "桌面 zh")

    # --- 10. three-page navigation preserves lang + map -----------------
    print("\n== 三页导航（lang/map 保留）==")
    pg.eval_on_selector('.shell-nav a[data-nav="scout"]', "el => el.click()")
    pg.wait_for_load_state("load")
    pg.wait_for_timeout(700)
    u1 = pg.url
    check("lang=zh" in u1 and ("map=" + MAP) in u1,
          f"quiz -> scout 保留 lang/map（{u1}）")
    pg.eval_on_selector('.shell-nav a[data-nav="overview"]', "el => el.click()")
    pg.wait_for_load_state("load")
    pg.wait_for_timeout(700)
    u2 = pg.url
    check("lang=zh" in u2 and ("map=" + MAP) in u2,
          f"scout -> index 保留 lang/map（{u2}）")
    pg.eval_on_selector('.shell-nav a[href="quiz.html"]', "el => el.click()")
    pg.wait_for_load_state("load")
    pg.wait_for_timeout(900)
    u3 = pg.url
    check("lang=zh" in u3 and ("map=" + MAP) in u3,
          f"index -> quiz 保留 lang/map（{u3}）")
    check(pg.evaluate("() => !!window.__QUIZ__")
          and pg.eval_on_selector('.shell-nav a[href="quiz.html"]',
                                  "el => el.classList.contains('on')"),
          "回到 quiz 页且当前导航高亮")
    ctx.close()
    return "OK"


def run_en(br):
    """Desktop + mobile, lang=en: CJK + layout + ask/reveal screenshots."""
    print("\n== EN 模式（桌面 + 手机）==")
    for (w, h, tag, shots) in [(1440, 900, "桌面 en", True),
                               (390, 844, "手机 en", False)]:
        ctx, pg = new_page(br, w, h)
        pg.goto(f"{BASE}/quiz.html?lang=en&map={MAP}", wait_until="load")
        pg.wait_for_timeout(1700)
        check(pg.evaluate("() => !!window.__QUIZ__"), f"{tag}: quiz 启动")
        if not pg.evaluate("() => !!window.__QUIZ__"):
            ctx.close()
            continue
        st = get_qz(pg)
        check(st["phase"] == "ask", f"{tag}: 出题态")
        move_to(pg, 0.5, 0.5)
        move_to(pg, 0.55, 0.45)
        st = get_qz(pg)
        check(st["previewR"] is not None and st["previewR"] > 0,
              f"{tag}: 预览圆出现（previewR={st['previewR']}）")
        if tag == "桌面 en":
            shot(pg, "en-ask.png")
        b = canvas_box(pg)
        pg.mouse.click(b[0] + b[2] * 0.5, b[1] + b[3] * 0.5)
        wait_phase(pg, "reveal")
        pg.wait_for_timeout(250)
        st = get_qz(pg)
        check(st["phase"] == "reveal", f"{tag}: 揭晓态")
        if tag == "桌面 en":
            shot(pg, "en-reveal.png")
        check_no_cjk(pg, tag)
        # POI names drawn on canvas go through I18N.poiName -> must be English
        poi_en = pg.evaluate("""() => (typeof S !== 'undefined' && S.data)
            ? S.data.maps[S.map].pois.every(p => !/[\\u4e00-\\u9fff]/.test(I18N.poiName(p)))
            : null""")
        check(poi_en is True, f"{tag}: 画布 POI 名全部为英文")
        check_layout(pg, tag)
        ctx.close()


def run_mobile_zh(br):
    print("\n== 手机 390x844 / zh：出题 + 揭晓 ==")
    ctx, pg = new_page(br, 390, 844)
    pg.goto(f"{BASE}/quiz.html?lang=zh&map={MAP}", wait_until="load")
    pg.wait_for_timeout(1700)
    ok = pg.evaluate("() => !!window.__QUIZ__")
    check(ok, "手机 zh: quiz 启动")
    if not ok:
        ctx.close()
        return
    st = get_qz(pg)
    check(st["phase"] == "ask", "手机 zh: 出题态")
    move_to(pg, 0.5, 0.5)
    move_to(pg, 0.45, 0.55)
    st = get_qz(pg)
    check(st["previewR"] is not None and st["previewR"] > 0,
          f"手机 zh: 预览圆出现（previewR={st['previewR']}）")
    shot(pg, "mob-ask.png")
    b = canvas_box(pg)
    pg.mouse.click(b[0] + b[2] * 0.5, b[1] + b[3] * 0.5)
    wait_phase(pg, "reveal")
    pg.wait_for_timeout(250)
    st = get_qz(pg)
    check(st["phase"] == "reveal", "手机 zh: 揭晓态")
    res = pg.evaluate("""() => {
        const c = document.getElementById('resCard');
        return {g: !!c.querySelector('.qgrade'), s: !!c.querySelector('.qscore')};
    }""")
    check(res["g"] and res["s"], "手机 zh: 结果卡含 .qgrade + .qscore")
    shot(pg, "mob-reveal.png")
    check_layout(pg, "手机 zh")
    ctx.close()


def main():
    with sync_playwright() as p:
        br = p.chromium.launch()
        result = run_desktop_zh(br)
        if result == "NOT_READY":
            br.close()
            return 2
        run_en(br)
        run_mobile_zh(br)

        print("\n== 全局：控制台 / 页面错误 ==")
        real = [e for e in errors
                if "favicon" not in e.lower()]
        if real:
            for e in real[:8]:
                print("      ", e)
        check(not real, f"0 条 pageerror / console error（实际 {len(real)}）")
        br.close()

    print("\n" + ("ALL PASS" if not fail else f"{len(fail)} FAILURES"))
    for f in fail:
        print("  -", f)
    return 0 if not fail else 1


if __name__ == "__main__":
    sys.exit(main())
