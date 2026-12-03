"""Print markdown tables for the ML report straight from the CV output."""
import json
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
ML = os.path.join(ROOT, "data", "ml")
MODELS = [("prior", "地图先验"), ("kde", "相似度 KDE"), ("tree", "LightGBM"),
          ("mlp", "MLP"), ("ens", "融合")]
KEYS = [("nll", "NLL"), ("s_hit1", "Top1 扇区"), ("s_hit3", "Top3 扇区"),
        ("poi_hit1", "Top1 POI"), ("poi_hit3", "Top3 POI"),
        ("cov50", "cov50"), ("cov80", "cov80"), ("ece", "ECE")]
MAPS = {"mp_rr_tropic_island_mu2": "风暴点", "mp_rr_desertlands_hu": "世界尽头",
        "mp_rr_district": "电力区域"}


def fmt(k, v):
    if v is None:
        return "—"
    if k == "nll":
        return "%.3f" % v
    return "%.1f%%" % (v * 100)


def main():
    cv = json.load(open(os.path.join(ML, "_cv_results.json"), encoding="utf-8"))
    chosen = sys.argv[1] if len(sys.argv) > 1 else "A"
    task = sys.argv[2] if len(sys.argv) > 2 else "final"
    print("## 总成绩 · %s（留出测试集，exp %s）\n" % (task, chosen))
    print("| 模型 | " + " | ".join(lbl for _, lbl in KEYS) + " |")
    print("|---" * (len(KEYS) + 1) + "|")
    for mid, lbl in MODELS:
        rows = [cv[task][c][chosen][mid]["0"] for c in cv[task] if chosen in cv[task][c]]
        if not rows:
            continue
        agg = {k: sum(r[k] * r["n"] for r in rows) / sum(r["n"] for r in rows) for k, _ in KEYS}
        print("| %s | %s |" % (lbl, " | ".join(fmt(k, agg[k]) for k, _ in KEYS)))

    for code in cv[task]:
        if chosen not in cv[task][code]:
            continue
        print("\n## %s · 按圈层\n" % MAPS.get(code, code))
        print("| 模型 | R1 | R2 | R3 | R4 | R5 |")
        print("|---|---|---|---|---|---|")
        for mid, lbl in MODELS:
            r = cv[task][code][chosen].get(mid, {})
            print("| %s | %s |" % (lbl, " | ".join(fmt("nll", (r.get(str(l)) or {}).get("nll"))
                                                   for l in range(1, 6))))


if __name__ == "__main__":
    main()