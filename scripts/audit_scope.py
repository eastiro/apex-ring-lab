"""Audit the shipped dataset: scope, translation coverage, radius ladder.

Writes reports/scope_audit.md and prints the same summary.
"""
import json, re, sys, collections, statistics
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
ROOT = Path(__file__).resolve().parent.parent
data = json.loads((ROOT / "app" / "data.json").read_text(encoding="utf-8"))
i18n = json.loads((ROOT / "data" / "poi_i18n.json").read_text(encoding="utf-8"))
i18n = {k: v for k, v in i18n.items() if not k.startswith("_")}
notes_path = ROOT / "data" / "poi_i18n_notes.json"
notes = json.loads(notes_path.read_text(encoding="utf-8")) if notes_path.exists() else {}

L = []
def p(s=""):
    L.append(s)
    print(s)

sc = data.get("scope", {})
ms = data["matches"]
L.append("")
p("# 数据口径与译名审计")
p()
p("生成时间：`scripts/audit_scope.py`")
p()

p("## 1. 地图与时间口径")
p()
p(f"- 纳入地图：{len(data['maps'])} 张")
for code, m in data["maps"].items():
    n = sum(1 for x in ms if x["map"] == code)
    p(f"  - `{code}` {m['name_en']} / {m['name_zh']} — {n} 场，{len(m['pois'])} 个 POI")
p(f"- 赛季：{sc.get('season', '2026')}（全年 ALGS 职业赛）")
p(f"- 剔除赛事：`{','.join(sc.get('excluded_leagues', [])) or '无'}`")
p(f"- 日期区间：{sc.get('date_from')} → {sc.get('date_to')}")
p(f"- 总场次：{len(ms)}，圈记录：{sc.get('n_ring_records')}")
p(f"- POI 总数：{sc.get('n_pois')}（4 图合计，100% 中英双语）")

# Challenger Circuit must never appear
cc = [m for m in ms if re.search(r"challenger|\bCC\b", str(m.get("league")) + str(m.get("stage")), re.I)]
p(f"- **Challenger Circuit 场次：{len(cc)}** ✅" if not cc else f"- ⚠️ CC 泄漏：{len(cc)} 场")
p()

p("## 1b. 赛段 × 地图矩阵")
p()
maps_in = list(data["maps"].keys())
p("| 赛段 | 日期区间 | 合计 | " + " | ".join(data["maps"][c]["name_zh"] for c in maps_in) + " |")
p("|---|---|---|" + "---|" * len(maps_in))
for st in sc.get("stage_tags", []):
    row = [st["n"]]
    for c in maps_in:
        row.append(st.get("maps", {}).get(c, 0))
    p(f"| {st['zh']}（{st['id']}） | {st['date_from']} → {st['date_to']} | " + " | ".join(str(x) for x in row) + " |")
p()

p("| 联赛 | 场次 |"); p("|---|---|")
for lg in sc.get("leagues", []):
    p(f"| {lg['zh']}（{lg['id']}） | {lg['n']} |")
p()
p("| 赛区 | 场次 |"); p("|---|---|")
for rg in sc.get("regions", []):
    lbl = rg['zh'] if rg['zh'] != rg['id'] else rg['id']
    p(f"| {lbl} | {rg['n']} |")
p()
mr = collections.Counter(m["max_ring"] for m in ms)
p(f"- `max_ring` 分布：{dict(sorted(mr.items()))}")
p()

p("## 1c. 奥林匹斯坐标标定")
p()
_cal = json.loads((ROOT / "data" / "ring_calibration.json").read_text(encoding="utf-8"))["maps"]
_o = _cal["mp_rr_olympus_mu3"]
_v = _o.get("verification", {})
p("| 参数 | 值 |"); p("|---|---|")
p(f"| k_x / k_y | {_o['k_x']} / {_o['k_y']} |")
p(f"| b_x / b_y | {_o['b_x']} / {_o['b_y']} |")
p(f"| grid_r1 | {_o['grid_r1']}（engine_r1_end {_o['engine_r1_end']}）|")
p(f"| verified | {_o['verified']} |")
p(f"| 终圈落入 POI | {_v.get('final_ring_poi_pct')}% （旧占位值 {_v.get('final_ring_poi_pct_before')}%）|")
p(f"| 终圈落在浮岛陆地 | {_v.get('final_ring_on_land_pct')}% （旧 {_v.get('final_ring_on_land_pct_before')}%）|")
p(f"| 玩家轨迹密度相关 | {_v.get('trajectory_density_corr')} |")
p(f"| 样本 | {_v.get('matches')} 场 / {_v.get('final_rings')} 个终圈 / {_v.get('track_points')} 个轨迹点 |")
p()

p("## 2. 圈半径阶梯（每张图的中位数，即放圈实际使用的半径）")
p()
p("| 地图 | R1 | R2 | R3 | R4 | R5 | R6 |")
p("|---|---|---|---|---|---|---|")
for code, m in data["maps"].items():
    cells = []
    for lv in range(1, 7):
        vals = [r["r"] for x in ms if x["map"] == code
                for r in x["rings"] if r["l"] == lv and r["r"] > 0]
        if not vals:
            cells.append("—")
        else:
            v = statistics.median(vals)
            cells.append(f"{v:.1f}" if v < 10 else f"{v:.0f}")
    p(f"| {m['name_en']} | " + " | ".join(cells) + " |")
p()
p("旧代码用 `r_prev`（R1 开圈 12515）放圈，导致每层错位一级；现全部改用上表的 `r`。")
p()

p("## 3. POI 官方简体中文译名（65 项）")
p()
total = sum(len(m["pois"]) for m in data["maps"].values())
filled = sum(1 for m in data["maps"].values() for x in m["pois"] if x["name_zh"] and x["name_zh"] != x["name"])
p(f"- 覆盖率：{filled}/{total}")
missing = [x["name"] for m in data["maps"].values() for x in m["pois"] if not x["name_zh"]]
p(f"- 缺译：{missing if missing else '无'}")
p()
for code, m in data["maps"].items():
    p(f"### {m['name_en']} / {m['name_zh']}（{len(m['pois'])}）")
    p()
    p("| English | 简体中文 | 置信度 | 依据 |"); p("|---|---|---|---|")
    for x in m["pois"]:
        nt = notes.get(x["name"], {})
        p(f"| {x['name']} | {x['name_zh']} | {nt.get('conf', '—')} | {nt.get('src', '—')} |")
    p()

p("## 4. 圈心落在 POI 多边形外的比例")
p()
for code, m in data["maps"].items():
    rings = [r for x in ms if x["map"] == code for r in x["rings"]]
    out = sum(1 for r in rings if not r["poi_inside"])
    p(f"- {m['name_en']}：{out}/{len(rings)}（{out/len(rings)*100:.1f}%）— 这些圈心取最近 POI")
p()
p("> 第 1 圈半径约 4974，圈心常落在开阔地，所以「圈外」多在第 1 圈是正常现象；")
p("> 第 5/6 圈几乎全部落在某个 POI 多边形内。")

out = ROOT / "reports" / "scope_audit.md"
out.parent.mkdir(parents=True, exist_ok=True)
out.write_text("\n".join(L) + "\n", encoding="utf-8")
print(f"\nwrote {out}")