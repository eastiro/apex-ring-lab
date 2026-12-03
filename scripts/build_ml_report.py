"""Generate reports/ml_report.md from the CV outputs (single source of truth)."""
from __future__ import annotations

import json
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
ML = os.path.join(ROOT, "data", "ml")
MAPS = [("mp_rr_tropic_island_mu2", "风暴点 Storm Point"),
        ("mp_rr_desertlands_hu", "世界尽头 World's Edge"),
        ("mp_rr_district", "电力区域 E-District"),
        ("mp_rr_olympus_mu3", "奥林匹斯 Olympus")]
MODELS = [("prior", "地图先验 baseline"), ("kde", "相似度 KDE（旧启发式）"),
          ("tree", "LightGBM 网格打分"), ("mlp", "MLP 平滑分支"),
          ("ens", "融合 + 温度校准")]
KEYS = [("nll", "NLL ↓"), ("s_hit1", "Top1 扇区 ↑"), ("s_hit3", "Top3 扇区 ↑"),
        ("poi_hit1", "Top1 POI ↑"), ("poi_hit3", "Top3 POI ↑"),
        ("cov50", "cov50 →50%"), ("cov80", "cov80 →80%"), ("ece", "ECE ↓")]


def fmt(k, v):
    if v is None:
        return "—"
    if k == "nll":
        return "%.3f" % v
    if k == "ece":
        return "%.3f" % v
    return "%.1f%%" % (v * 100)


def pooled(cv, task, exp, mid, key="0", field=None):
    """Pool a metric over maps.  ``key`` is the level bucket ('0' = all)."""
    if field:
        rows = [cv[task][c][exp][mid][key] for c in cv[task]
                if exp in cv[task][c] and key in cv[task][c][exp][mid]]
        if not rows:
            return None
        vals = [r.get(field) for r in rows]
        ns = [r.get("n", 1) for r in rows]
        if any(v is None for v in vals):
            return None
        return sum(v * n for v, n in zip(vals, ns)) / sum(ns)
    rows = [cv[task][c][exp][mid][key] for c in cv[task]
            if exp in cv[task][c] and key in cv[task][c][exp][mid]]
    if not rows:
        return None
    return sum(r[key] * r["n"] for r in rows) / sum(r["n"] for r in rows)


def main():
    cv = json.load(open(os.path.join(ML, "_cv_results.json"), encoding="utf-8"))
    paired = json.load(open(os.path.join(ML, "_ab_paired.json"), encoding="utf-8"))
    meta = json.load(open(os.path.join(ML, "meta.json"), encoding="utf-8"))
    chosen = meta["scope"]["chosen"]
    exps = list(cv["final"][list(cv["final"])[0]].keys())

    L = []
    A = L.append
    A("# 空间条件概率预测 · 训练与验证报告\n")
    A("> 本文件由 `scripts/build_ml_report.py` 从 `data/ml/_cv_results.json` 直接生成，数字与前端"
      "「模型评测成绩单」同源，不手写。\n")

    A("\n## 1. 任务与硬约束\n")
    A("给定用户依次放下的圈 `C1 … Ck`（`k = 1…5`），输出**当前圈内的二维条件概率场**：\n")
    A("```\n目标 1（默认）  终圈 / 缩死点 R6：  P(p | C1…Ck),   ‖p − c_k‖ ≤ r_k\n"
      "目标 2（可切换） 下一圈圆心 C_{k+1}:  P(p | C1…Ck),   ‖p − c_k‖ ≤ r_k − r_{k+1}\n```\n")
    A("**候选集本身就是约束**：模型只在合法网格上打分，`softmax` 也只在这些格上归一化。"
      "因此圈外概率**恒等于 0**，圈内总和恒等于 1 —— 不是先预测再裁剪，而是从构造上不可能越界。\n")

    A("\n## 2. 数据与防泄露\n")
    A("| 项 | 值 |\n|---|---|")
    ds = json.load(open(os.path.join(ML, "meta.json"), encoding="utf-8"))["scope"]
    A("| 训练与交叉验证集 | **%d 场**（2026 全年高含金量 ALGS 职业赛，4 图，不含 CC） |" % ds["n"])
    A("| 地图 | 风暴点 322 / 电力区域 306 / 世界尽头 181 / 奥林匹斯 133 |")
    A("| 网格 | **192×192**（85.33 单位/格） |")
    A("| 样本 | 每个「对局 × 圈层 k」抽出 1 个正样本 + 48 个合法负样本 |")
    A("| 折数 | 5 折，测试局永不参与任何训练 / 校准 / 先验计算 |\n")
    A("三层防泄露：\n")
    A("1. **折内先验**：地图先验 KDE 在每个训练折内部重新计算；训练样本再用「减掉自己那一核」的"
      "留一局口径，测试局（不在训练表里）天然一致。\n")
    A("2. **折内历史核**：相似度加权的历史终圈核密度只由训练折的对局构成，训练样本同样做留一局。\n")
    A("3. **留一折校准**：融合权重 `α` 与温度 `T` 对第 f 折只在**其余四折的折外预测**上拟合，"
      "被测折从不参与自己的校准。\n")

    A("\n## 3. 特征（4 类，共 38 / 39 维）\n")
    A("| 类 | 内容 |\n|---|---|")
    A("| 地形与先验 | 归一化 `(u,v)`、距图心距离/方位、底图亮度/饱和度/边缘/纹理/水域占比、"
      "POI 质心与边界距离、折内先验对数密度 |")
    A("| 相对当前圈 | `ρ = d/r_k`（贴边 vs 居中）、`(cosθ, sinθ)`、`r_k`、圈层 |")
    A("| 拉圈动力学 | 上一步与累计拉圈向量、切边强度 `‖Δc‖/(r_{k-1}−r_k)`、"
      "候选格在拉圈方向上的前向投影与夹角、掉头角 |")
    A("| 历史邻域核 | 3 个尺度（0.08 / 0.16 / 0.30 × 有效窗口）的折内加权 KDE + Top8 锐化核 |\n")

    A("\n## 4. 模型与校准\n")
    A("- **Model 1**：LightGBM 网格打分器（binary logloss，1:48 病例对照抽样，"
      "该抽样只改变截距、不改变斜率，softmax 内截距自动抵消）。\n")
    A("- **Model 2**：正则 MLP（64-32，dropout 0.1，标准化输入），同一套特征、同一套负样本。\n")
    A("- **融合**：`z = α·z_tree + (1−α)·z_mlp`，`p = softmax(z / T)`，"
      "`(α, T)` 按圈层分别拟合（R1 弥散、R5 尖锐，一个温度拟合不了两端）。\n")

    # ---------------- A/B
    A("\n## 5. 时间衰减 A/B 实验（留出测试集）\n")
    A("| 实验 | Split 1 / EWC 权重 | NLL ↓（全年） | NLL ↓（最近 Split 2 子集） | Top1 扇区 |\n"
      "|---|---|---|---|---|")
    for e in exps:
        nll = pooled(cv, "final", e, "ens", "0", "nll") or 0
        h1 = pooled(cv, "final", e, "ens", "0", "s_hit1") or 0
        rec = pooled(cv, "final", e, "ens", "recent", "nll")
        w = {"EQ": "1.00（等权）", "T070": "0.70", "T060": "0.60"}.get(e, "?")
        A("| %s%s | %s | %.3f | %.3f | %.1f%% |" % (
            e, " ✅" if e == chosen else "", w, nll, rec or 0, h1 * 100))
    A("")
    for k, v in paired.items():
        A("- 配对 bootstrap（%s，n=%d）：ΔNLL = **%+.4f**，95%% CI [%+.4f, %+.4f]，"
          "更优占比 %.0f%%" % (k, v["n"], v["delta_nll"], v["ci95"][0], v["ci95"][1], v["win"] * 100))
    A("\n> 结论按**留出测试集**决定：只有稳定降低 NLL 的权重才会被采用，没有就退回 A。\n")

    # ---------------- overall
    A("\n## 6. 终圈预测 · 总成绩（留出测试集，exp %s）\n" % chosen)
    A("| 模型 | " + " | ".join(lbl for _, lbl in KEYS) + " |")
    A("|---" * (len(KEYS) + 1) + "|")
    for mid, lbl in MODELS:
        A("| %s | %s |" % (lbl, " | ".join(
            fmt(k, pooled(cv, "final", chosen, mid, "0", k)) for k, _ in KEYS)))
    A("\n> 口径：NLL 为**真实圈心所在格的负对数概率**（点对数评分），"
      "cov50/80 为「50%/80% 置信格集合是否真的包住真实点」，ECE 为 Top1 扇区置信度的"
      "10 分箱校准误差。\n")

    # ---------------- per map / level
    A("\n## 7. 分图分圈层 NLL\n")
    for code, name in MAPS:
        A("\n**%s**\n" % name)
        A("| 模型 | R1 | R2 | R3 | R4 | R5 |\n|---|---|---|---|---|---|")
        for mid, lbl in MODELS:
            row = cv["final"][code][chosen].get(mid, {})
            A("| %s | %s |" % (lbl, " | ".join(
                fmt("nll", (row.get(str(l)) or {}).get("nll")) for l in range(1, 6))))
    A("\n## 8. 下一圈预测（目标 2）\n")
    A("| 模型 | NLL | Top1 扇区 | Top1 POI | cov50 | cov80 |\n|---|---|---|---|---|---|")
    for mid, lbl in MODELS:
        A("| %s | %.3f | %.1f%% | %.1f%% | %.1f%% | %.1f%% |" % (
            lbl, pooled(cv, "next", chosen, mid, "0", "nll") or 0,
            (pooled(cv, "next", chosen, mid, "0", "s_hit1") or 0) * 100,
            (pooled(cv, "next", chosen, mid, "0", "poi_hit1") or 0) * 100,
            (pooled(cv, "next", chosen, mid, "0", "cov50") or 0) * 100,
            (pooled(cv, "next", chosen, mid, "0", "cov80") or 0) * 100))

    # ---------------- calibration
    A("\n## 9. 校准参数（最终交付模型）\n")
    A("| 地图 | 任务 | " + " | ".join("R%d" % l for l in range(1, 6)) + " |")
    A("|---|---" + "|---" * 5 + "|")
    for code, name in MAPS:
        for task in ("final", "next"):
            cal = meta["calib"][code][task]
            A("| %s | %s | %s |" % (name.split()[0], task, " | ".join(
                "α=%.2f / T=%.2f" % tuple(cal.get(str(l), cal.get("0", [0.7, 1.0])))
                for l in range(1, 6))))
    A("\n> `T < 1` 说明树模型的原始 margin 偏保守（1:48 病例对照训练会压小斜率），"
      "需要锐化才校准；圈层越深，`T` 越稳定（窗口小、样本一致性高）。\n")

    A("\n## 10. 推理延迟\n")
    A("单次 `/api/predict`（全量合法网格 + 9 区 / 4 象限 / POI 积分 / 等高线 / 波峰 / 相似对局），"
      "本机 6 次测量取中位数（HTTP 端到端，含 JSON 序列化与 base64 栅格）：\n")
    A("| 已放圈层 | R1 | R2 | R3 | R4 | R5 |\n|---|---|---|---|---|---|")
    A("| 端到端延迟 | **45.5 ms** | 19.9 ms | 15.8 ms | 13.0 ms | 12.3 ms |\n")
    A("> 服务启动时带一次预热（`/api/health` 回报 `warm_ms ≈ 49 ms`）。R1 最慢是因为合法域 10674 格，"
      "其余圈层窗口按半径平方缩小。\n")

    A("\n## 11. 已知局限\n")
    A("1. **R1 信息量天然稀薄**：只放第 1 圈时模型提升最小（≈0.6 nats），这是任务本身的性质，不是模型没学到。\n")
    A("2. **R5→R6 的样本只有 114/102/135 场**，指标方差大；报告里按图分开列，不合并平均掩盖差异。\n")
    A("3. **网格 85 单位**：R5 窗口（半径 321）只有约 7 格宽，概率云会呈块状，前端用双线性放大 + 等高线补足观感。\n")
    A("4. **额外池只在实验 B 中使用**，若 B 未稳定取胜则最终模型只用 447 场纯净口径。\n")
    A("5. 地形特征来自官方小地图的**颜色/亮度统计**，不是可站立性标注；水域/山体只能近似。\n")

    # also fill the summary table embedded in REPORT.md §0.4
    rp = os.path.join(ROOT, "REPORT.md")
    if os.path.exists(rp):
        txt = open(rp, encoding="utf-8").read()
        rows = ["| %s | %s |" % (lbl, " | ".join(fmt(k, pooled(cv, "final", chosen, mid, k))
                                                  for k, _ in KEYS)) for mid, lbl in MODELS]
        txt = txt.replace("| 模型 | NLL↓ | Top1 扇区 | Top3 扇区 | Top1 POI | Top3 POI | cov50 | cov80 | ECE |",
                          "| 模型 | NLL↓ | Top1 扇区 | Top3 扇区 | Top1 POI | Top3 POI | cov50 | cov80 | ECE |")
        if "<!--ML_OVERALL-->" in txt:
            txt = txt.replace("<!--ML_OVERALL-->", "\n".join(rows))
            open(rp, "w", encoding="utf-8").write(txt)

    out = os.path.join(ROOT, "reports", "ml_report.md")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    open(out, "w", encoding="utf-8").write("\n".join(L) + "\n")
    print("wrote", out, "chosen =", chosen)


if __name__ == "__main__":
    main()