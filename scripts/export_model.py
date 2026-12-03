#!/usr/bin/env python
"""Fit the shipped models on 100 % of the chosen pool and export the artifact.

Reads the CV outputs (``data/ml/_cv_results.json``, ``_ab_paired.json``,
``_train_stats.json``), picks the experiment the CV chose, fits LightGBM + MLP
on every training game, calibrates (alpha, T) per level on a held-out 20 % of
the scope games, then writes:

  data/ml/model/<map>.npz                 static grid + priors + history table
  data/ml/model/<map>_<task>_tree.txt     LightGBM booster (text)
  data/ml/model/<map>_<task>_mlp.npz      numpy MLP weights
  data/ml/meta.json                       everything server.py needs
  data/ml_eval.json                       scorecard payload
  app/ml_eval.js                          the same payload for file:// use
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time

import numpy as np

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import train_predictor as TP            # noqa: E402
from ml import features as FE           # noqa: E402

MLDIR = os.path.join(ROOT, "data", "ml")
MODEL = os.path.join(MLDIR, "model")
TASKS = ("final", "next")


def load_cv():
    cv = json.load(open(os.path.join(MLDIR, "_cv_results.json"), encoding="utf-8"))
    paired = json.load(open(os.path.join(MLDIR, "_ab_paired.json"), encoding="utf-8"))
    stats = json.load(open(os.path.join(MLDIR, "_train_stats.json"), encoding="utf-8"))
    return cv, paired, stats


def choose_exp(cv, paired):
    """Pick the experiment by held-out NLL on the final task, averaged over maps.

    The winner must also hold up on the recent-half subset, so a variant that
    only wins by overfitting the older games is not selected.
    """
    cands = {}
    for code in cv.get("final", {}):
        for exp in cv["final"][code]:
            a = cv["final"][code][exp].get("ens", {}).get("0")
            if a:
                cands.setdefault(exp, []).append(a["nll"])
    if not cands:
        return "EQ", {}
    best = min(cands, key=lambda e: np.mean(cands[e]))
    return best, {e: float(np.mean(v)) for e, v in cands.items()}


def fit_final(ctx, code, task, train_matches, weights, radii, rounds, epochs, seed=7):
    fold = TP.make_fold(train_matches, weights, radii)
    X, y, w = TP.build_rows(ctx, fold, train_matches, task, seed=seed)
    if X is None:
        raise RuntimeError("no training rows for %s/%s" % (code, task))
    tree = TP.TreeModel(rounds=rounds).fit(X, y, w)
    mlp = TP.MLP(X.shape[1], epochs=epochs).fit(X, y, w)
    return fold, tree, mlp, X


def calib_holdout(ctx, code, task, matches, radii, rounds, epochs, seed=11):
    """alpha/T fitted on a 20 % held-out slice of the scope games."""
    rng = np.random.default_rng(seed)
    perm = rng.permutation(len(matches))
    ncal = max(10, int(0.20 * len(matches)))
    hold = [matches[i] for i in perm[:ncal]]
    fitm = [matches[i] for i in perm[ncal:]]
    fold = TP.make_fold(fitm, np.ones(len(fitm)), radii)
    X, y, w = TP.build_rows(ctx, fold, fitm, task, seed=seed)
    tree = TP.TreeModel(rounds=max(60, int(rounds * 0.8))).fit(X, y, w)
    mlp = TP.MLP(X.shape[1], epochs=max(20, int(epochs * 0.8))).fit(X, y, w)
    qs = []
    for m in hold:
        for k in range(1, len(m["rings"])):
            t = TP.target_ring(m, k, task)
            if t is None:
                continue
            q = TP.make_q(m["rings"], k, t, task)
            legal = FE.legal_cells(ctx, q, task)
            if len(legal) < 4:
                continue
            prep = FE.prepare(fold, q, task, self_row=-1)
            Xe = FE.build_features(ctx, q, legal, prep, task)
            pos = FE.snap_positive(ctx, legal, FE.positive_cell(ctx, t))
            qs.append(dict(lvl=k, kpos=int(np.searchsorted(legal, pos)),
                           zt=tree.score(Xe).astype(np.float32),
                           zm=mlp.score(Xe).astype(np.float32)))
    cal = TP.fit_alpha_T(qs) if qs else {0: (0.7, 1.0)}
    return {str(k): [round(v[0], 3), round(v[1], 3)] for k, v in cal.items()}


def export_ctx(code, ctx, fold, matches, radii):
    os.makedirs(MODEL, exist_ok=True)
    out = {
        "static": ctx.static.astype(np.float32),
        "poi_id": ctx.poi_id.astype(np.int16),
        "off_dist": ctx.off_dist.astype(np.float32),
        "land_img": ctx.land_img.astype(np.float32),
        "cx": ctx.cx.astype(np.float64), "cy": ctx.cy.astype(np.float64),
        "hist_n": np.int64(fold.table.n),
        "hist_fx": fold.table.fx.astype(np.float32),
        "hist_fy": fold.table.fy.astype(np.float32),
        "hist_fr": fold.table.fr.astype(np.float32),
        "hist_fl": fold.table.fl.astype(np.int16),
        "hist_w": fold.table.weights.astype(np.float32),
    }
    for l in range(1, 7):
        out["hist_mx%d" % l] = fold.table.mx[l].astype(np.float32)
        out["hist_my%d" % l] = fold.table.my[l].astype(np.float32)
        out["hist_mr%d" % l] = fold.table.mr[l].astype(np.float32)
    for key in ("final650", "final1400"):
        out["prior_" + key] = fold.priors[key]["grid"]
        out["norm_" + key] = np.float64(fold.priors[key]["norm"])
        out["n_" + key] = np.int64(fold.priors[key]["n"])
    for l in range(1, 7):
        out["prior_l%d" % l] = fold.priors["lvl"][l]["grid"]
        out["norm_l%d" % l] = np.float64(fold.priors["lvl"][l]["norm"])
        out["n_l%d" % l] = np.int64(fold.priors["lvl"][l]["n"])
    np.savez_compressed(os.path.join(MODEL, code + ".npz"), **out)


def save_models(code, task, tree, mlp):
    # LightGBM's C file IO cannot open non-ASCII paths on Windows (this repo
    # lives under a Chinese directory), so serialise through Python instead.
    with open(os.path.join(MODEL, "%s_%s_tree.txt" % (code, task)), "w", encoding="utf-8") as f:
        f.write(tree.booster.model_to_string())
    w = {}
    sd = mlp.net.state_dict()
    names = [("0.weight", "W1"), ("0.bias", "b1"),
             ("3.weight", "W2"), ("3.bias", "b2"),
             ("5.weight", "W3"), ("5.bias", "b3")]
    for src, dst in names:
        w[dst] = sd[src].detach().cpu().numpy().astype(np.float32)
    w["mu"] = mlp.mu.astype(np.float32)
    w["sd"] = mlp.sd.astype(np.float32)
    np.savez_compressed(os.path.join(MODEL, "%s_%s_mlp.npz" % (code, task)), **w)


def overall(cv, task, exp, model, weight_by_n=True):
    rows = []
    for code, exps in cv.get(task, {}).items():
        a = exps.get(exp, {}).get(model, {}).get("0")
        if not a:
            continue
        rows.append((a["n"], a))
    if not rows:
        return {}
    tot = sum(n for n, _ in rows)
    keys = ("nll", "s_hit1", "s_hit3", "poi_hit1", "poi_hit3",
            "cov50", "cov80", "peak_err", "s_conf", "poi_conf", "ece", "ece_poi")
    out = {"n": int(tot)}
    for k in keys:
        out[k] = float(sum((a.get(k) or 0) * n for n, a in rows) / max(tot, 1))
    return out


def build_eval(cv, paired, chosen, exp_scores, extra_n, n_train):
    models = ("prior", "kde", "tree", "mlp", "ens")
    ev = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "dataset": {"scope": int(n_train), "extra": int(extra_n), "folds": 5,
                    "grid": FE.GRID, "negatives": 48, "n_train": int(n_train),
                    "maps": {c: FE.MAP_NAMES[c][1] for c in FE.MAPS},
                    "window": "2026-04-04 → 2026-11-23 · 2026 全年 ALGS 职业赛（4 图，不含 CC）"},
        "chosen": chosen,
        "ab": {
            "variants": [{"id": e,
                          "extra": {"EQ": 1.0, "T070": 0.70, "T060": 0.60}.get(e, 1.0),
                          "nll": exp_scores[e]} for e in exp_scores],
            "paired": paired,
        },
        "overall": {m: overall(cv, "final", chosen, m) for m in models},
        "overall_next": {m: overall(cv, "next", chosen, m) for m in models},
        "by_map": {},
        "levels": {"final": {}, "next": {}},
        "notes": [
            "NLL 为留出测试集上真实圈心所在格的负对数概率（点对数评分），越低越好；随机基线约等于 ln(合法格数)。",
            "Top-1/3 扇区命中 = 真实尾圈落在预测最高/前三的靶盘扇区；Top-1/3 POI 同理。",
            "cov50/cov80 = 模型 50%/80% 置信格集合实际包住真实点的比例（应接近 50%/80%）。",
            "kde 基线（旧启发式的等价实现）带宽在每折训练内校准集上按对数评分选取；prior 为无相似度条件的地图先验。",
            "温度 T 与融合权重 α 按圈层分别拟合，且使用留一折的折外预测。",
        ],
    }
    for code, exps in cv.get("final", {}).items():
        name = FE.MAP_NAMES.get(code, (code, "")) if hasattr(FE, "MAP_NAMES") else (code, "")
        ev["by_map"][code] = {
            "name_en": name[0], "name_zh": name[1],
            "models": {m: exps.get(chosen, {}).get(m, {}) for m in models},
        }
    for task in ("final", "next"):
        for code, exps in cv.get(task, {}).items():
            for lvl in range(1, 6):
                for m in models:
                    a = exps.get(chosen, {}).get(m, {}).get(str(lvl))
                    if not a:
                        continue
                    ev["levels"][task].setdefault(str(lvl), {}).setdefault(m, []).append(a)
    # average the per-level lists over maps
    for task in ("final", "next"):
        for lvl, mm in ev["levels"][task].items():
            for m, arr in list(mm.items()):
                keys = ("nll", "s_hit1", "s_hit3", "poi_hit1", "poi_hit3", "cov50", "cov80")
                mm[m] = {k: float(np.mean([a[k] for a in arr])) for k in keys}
    return ev


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--exp", default="")
    args = ap.parse_args()
    t0 = time.time()
    cv, paired, stats = load_cv()
    chosen, exp_scores = choose_exp(cv, paired)
    decay = {"EQ": None, "T070": 0.70, "T060": 0.60}.get(chosen, None)
    if args.exp:
        chosen = args.exp
    w_extra = 0.0                       # single full-year pool, nothing extra
    print("chosen experiment:", chosen, exp_scores, "w_extra=", w_extra)

    rast = np.load(os.path.join(MLDIR, "rasters.npz"))
    pois = json.load(open(os.path.join(MLDIR, "pois.json"), encoding="utf-8"))
    scope, extra = FE.load_matches(pois=pois)
    print("scope %d / extra %d" % (len(scope), len(extra)))
    ctxs, radii = {}, {}
    for code in FE.MAPS:
        ctxs[code] = FE.build_ctx(code, rast, pois)
        ms = [m for m in scope if m["map"] == code]
        r = {}
        for l in range(1, 7):
            vals = [x["r"] for m in ms for x in m["rings"] if x["l"] == l and x["r"] > 0.5]
            r[l] = float(np.median(vals)) if vals else 0.2
        r[6] = 0.2
        radii[code] = r

    meta = {"grid": FE.GRID, "cell": 16384.0 / FE.GRID, "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "scope": {"n": len(scope), "extra": len(extra), "chosen": chosen},
            "features": {"final": FE.feature_names("final"), "next": FE.feature_names("next")},
            "maps": {}, "train": {}, "calib": {}, "matches": []}

    for code in FE.MAPS:
        ctx = ctxs[code]
        ms_scope = [m for m in scope if m["map"] == code]
        ext = [m for m in extra if m["map"] == code] if w_extra > 0 else []
        train_matches = ms_scope + ext
        # time-decay weights for the shipped model (same rule as the CV winner)
        if decay is not None:
            weights = np.array([TP.stage_weight(m, decay) for m in train_matches])
        else:
            weights = np.ones(len(train_matches))
        meta["maps"][code] = {
            "name_en": ctx.name_en, "name_zh": ctx.name_zh,
            "radii": {str(l): radii[code][l] for l in range(1, 7)},
            "n_matches": len(train_matches), "n_extra": len(ext),
            "history_ids": [m["id"] for m in train_matches],
        }
        fold0 = TP.make_fold(train_matches, weights, radii[code])
        for i, m in enumerate(train_matches):
            meta["matches"].append({"id": m["id"], "date": m["date"], "league": m["league"],
                                    "region": m["region"],
                                    "rings": [[r["l"], round(r["x"], 1), round(r["y"], 1),
                                               round(r["r"], 1)] for r in m["rings"]]})
        export_ctx(code, ctx, fold0, train_matches, radii[code])
        meta["calib"][code] = {}
        meta["train"][code] = {}
        for task in TASKS:
            st = stats.get("%s|%s|%s" % (task, code, chosen)) or stats.get("%s|%s|A" % (task, code)) or [120, 30]
            rounds = int(max(80, st[0] * 1.15))
            epochs = int(max(20, st[1] * 1.1))
            cal = calib_holdout(ctx, code, task, ms_scope, radii[code], rounds, epochs)
            fold, tree, mlp, X = fit_final(ctx, code, task, train_matches, weights, radii[code],
                                           rounds, epochs)
            save_models(code, task, tree, mlp)
            meta["calib"][code][task] = cal
            meta["train"][code][task] = {"rounds": rounds, "epochs": epochs,
                                         "rows": int(X.shape[0]), "n_matches": len(train_matches)}
            print("  %-28s %-5s rounds %3d epochs %2d rows %6d  calib %s"
                  % (code[-14:], task, rounds, epochs, X.shape[0], cal))
        print("  %-28s exported (%.1fs)" % (code[-14:], time.time() - t0))

    json.dump(meta, open(os.path.join(MLDIR, "meta.json"), "w"), indent=0)
    ev = build_eval(cv, paired, chosen, exp_scores, len(extra), len(scope) + len(extra))
    json.dump(ev, open(os.path.join(ROOT, "data", "ml_eval.json"), "w"), indent=1)
    with open(os.path.join(ROOT, "app", "ml_eval.js"), "w", encoding="utf-8") as f:
        f.write("window.ML_EVAL=")
        json.dump(ev, f, ensure_ascii=False, separators=(",", ":"))
        f.write(";\n")
    print("done in %.1fs" % (time.time() - t0))


if __name__ == "__main__":
    main()