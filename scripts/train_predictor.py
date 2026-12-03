#!/usr/bin/env python
"""Train + cross-validate the ALGS spatial conditional ring predictor.

Pipeline
--------
1. Five folds per map over the clean Y6 Split2 -> Las Vegas scope (447 games).
   Every fold trains on 64 %, early-stops on 16 %, and is scored on the held
   out 20 %.  The same folds are used for every experiment and every model, so
   the comparison is paired.
2. Experiments: A = scope only, B = scope + same-season Split 1 / LCQ pool at
   a down-weight w (grid searched over .35 / .50).
3. Models: heuristic similarity-KDE baseline, LightGBM grid scorer, MLP grid
   scorer, and a temperature-calibrated ensemble of the two.
4. Calibration (alpha, T) is fitted *leave-one-fold-out*: a fold's predictions
   are only calibrated with the other four folds' out-of-fold scores, so the
   reported numbers never see their own tuning targets.
5. Exports the shipped artifact (trained on 100 % of the chosen pool) plus
   data/ml_eval.json for the in-app scorecard.

Run:  python scripts/train_predictor.py [--quick] [--no-export] [--task final]
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from dataclasses import dataclass

import numpy as np

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from ml import features as FE          # noqa: E402
from ml import geom                    # noqa: E402

DATA = os.path.join(ROOT, "data")
MLDIR = os.path.join(DATA, "ml")
SEED = 20261102
NEG = 48
SIGMAS = (0.09, 0.12, 0.18)
TS = np.concatenate([np.arange(0.25, 2.01, 0.1), np.arange(2.4, 12.1, 0.4)])
ALPHAS = (0.45, 0.55, 0.65, 0.75, 0.85, 1.0)


def log(msg):
    print(msg, flush=True)


def softmax(z):
    z = np.asarray(z, dtype=np.float64)
    z = z - z.max()
    e = np.exp(z)
    return e / e.sum()


# --------------------------------------------------------------- loading
def load_all():
    rast = np.load(os.path.join(MLDIR, "rasters.npz"))
    pois = json.load(open(os.path.join(MLDIR, "pois.json"), encoding="utf-8"))
    scope, extra = FE.load_matches(pois=pois)
    ctxs = {}
    for code in FE.MAPS:
        t0 = time.time()
        ctxs[code] = FE.build_ctx(code, rast, pois)
        log("  ctx %-28s %6.1f MB  %.2fs" % (code, ctxs[code].static.nbytes / 1e6, time.time() - t0))
    radii = {}
    for code in FE.MAPS:
        ms = [m for m in scope if m["map"] == code]
        r = {}
        for l in range(1, 7):
            vals = [x["r"] for m in ms for x in m["rings"] if x["l"] == l and x["r"] > 0.5]
            r[l] = float(np.median(vals)) if vals else 0.0
        r[6] = 0.2
        radii[code] = r
    return rast, pois, scope, extra, ctxs, radii


def target_ring(m, k, target):
    if target == "final":
        t = m["rings"][-1]
        return t if t["l"] > k else None
    for r in m["rings"]:
        if r["l"] == k + 1:
            return r
    return None


def make_q(rings, k, t, target):
    return {"k": k, "rings": rings[:k], "t": t, "target": target}


@dataclass
class Fold:
    table: FE.RingTable
    priors: dict
    rows: dict


def make_fold(matches, weights, radii):
    table = FE.build_ring_table(matches, weights)
    return Fold(table=table, priors=FE.prior_grids(table, radii),
                rows={m["id"]: i for i, m in enumerate(matches)})


# ----------------------------------------------------------------- rows
def build_rows(ctx, fold, matches, target, neg=NEG, seed=SEED):
    rng = np.random.default_rng(seed)
    Xs, ys, ws = [], [], []
    for m in matches:
        row = fold.rows.get(m["id"], -1)
        w_match = float(fold.table.weights[row]) if row >= 0 else 1.0
        for k in range(1, len(m["rings"])):
            t = target_ring(m, k, target)
            if t is None:
                continue
            q = make_q(m["rings"], k, t, target)
            legal = FE.legal_cells(ctx, q, target)
            if len(legal) < 4:
                continue
            pos = FE.snap_positive(ctx, legal, FE.positive_cell(ctx, t))
            negs = legal[legal != pos]
            if len(negs) == 0:
                continue
            if len(negs) > neg:
                negs = rng.choice(negs, neg, replace=False)
            else:
                negs = np.concatenate([negs, rng.choice(negs, neg - len(negs), replace=True)])
            idx = np.concatenate([[pos], negs])
            prep = FE.prepare(fold, q, target, self_row=row)
            Xs.append(FE.build_features(ctx, q, idx, prep, target))
            ys.append(np.concatenate([[1.0], np.zeros(len(negs))]))
            ws.append(np.full(len(negs) + 1, w_match, dtype=np.float32))
    if not Xs:
        return None, None, None
    return np.vstack(Xs), np.concatenate(ys), np.concatenate(ws)


# --------------------------------------------------------------- models
class TreeModel:
    def __init__(self, rounds=None):
        import lightgbm as lgb
        self.lgb = lgb
        self.params = dict(
            objective="binary", metric="binary_logloss", learning_rate=0.05,
            num_leaves=31, min_child_samples=120, feature_fraction=0.85,
            bagging_fraction=0.85, bagging_freq=1, lambda_l2=1.0,
            verbosity=-1, num_threads=4, seed=SEED,
        )
        self.rounds = rounds
        self.best_iter = rounds or 200

    def fit(self, X, y, w, Xv=None, yv=None, wv=None):
        dt = self.lgb.Dataset(X, y, weight=w)
        if self.rounds:
            self.booster = self.lgb.train(self.params, dt, num_boost_round=self.rounds)
            self.best_iter = self.rounds
            return self
        dv = self.lgb.Dataset(Xv, yv, weight=wv, reference=dt)
        self.booster = self.lgb.train(self.params, dt, num_boost_round=900,
                                      valid_sets=[dv], valid_names=["cal"],
                                      callbacks=[self.lgb.early_stopping(40, verbose=False)])
        self.best_iter = self.booster.best_iteration or 300
        return self

    def score(self, X):
        # raw margin, NOT the sigmoid: the softmax below expects logits
        return self.booster.predict(X, num_iteration=self.best_iter, raw_score=True)


class MLP:
    def __init__(self, nfeat, epochs=45, seed=SEED):
        import torch
        import torch.nn as nn
        self.torch = torch
        self.net = nn.Sequential(
            nn.Linear(nfeat, 64), nn.ReLU(), nn.Dropout(0.10),
            nn.Linear(64, 32), nn.ReLU(),
            nn.Linear(32, 1),
        )
        self.epochs, self.seed = epochs, seed

    def fit(self, X, y, w, Xv=None, yv=None, wv=None):
        torch = self.torch
        torch.manual_seed(self.seed)
        self.mu = X.mean(0).astype(np.float32)
        self.sd = (X.std(0) + 1e-6).astype(np.float32)
        Xn = np.clip((X - self.mu) / self.sd, -6, 6).astype(np.float32)
        Xvn = None if Xv is None else np.clip((Xv - self.mu) / self.sd, -6, 6).astype(np.float32)
        opt = torch.optim.Adam(self.net.parameters(), lr=2e-3, weight_decay=1e-4)
        lossf = torch.nn.BCEWithLogitsLoss(reduction="none")
        n = len(Xn)
        best, best_state, bad, best_ep = 1e9, None, 0, 0
        for ep in range(self.epochs):
            perm = np.random.permutation(n)
            self.net.train()
            for i in range(0, n, 2048):
                b = perm[i:i + 2048]
                opt.zero_grad()
                out = self.net(torch.from_numpy(Xn[b])).squeeze(1)
                loss = (lossf(out, torch.from_numpy(y[b]).float())
                        * torch.from_numpy(w[b]).float()).mean()
                loss.backward()
                opt.step()
            if Xvn is None:
                self.best_ep = ep + 1
                continue
            self.net.eval()
            with torch.no_grad():
                ov = self.net(torch.from_numpy(Xvn)).squeeze(1).numpy()
            p = np.clip(1 / (1 + np.exp(-ov)), 1e-6, 1 - 1e-6)
            vl = float((-(yv * np.log(p) + (1 - yv) * np.log(1 - p)) * wv).sum() / max(wv.sum(), 1e-9))
            if vl < best - 1e-5:
                best, bad, best_ep = vl, 0, ep
                best_state = {k: v.clone() for k, v in self.net.state_dict().items()}
            else:
                bad += 1
                if bad >= 6:
                    break
        if best_state:
            self.net.load_state_dict(best_state)
        self.best_val = best
        self.best_ep = best_ep + 1 if Xvn is not None else self.epochs
        return self

    def score(self, X):
        torch = self.torch
        Xn = np.clip((X - self.mu) / self.sd, -6, 6).astype(np.float32)
        self.net.eval()
        with torch.no_grad():
            out = [self.net(torch.from_numpy(Xn[i:i + 16384])).squeeze(1).numpy()
                   for i in range(0, len(Xn), 16384)]
        return np.concatenate(out)


# ------------------------------------------------------------- baseline
SIG_GRID = (0.05, 0.07, 0.10, 0.14, 0.19, 0.26, 0.35, 0.48, 0.65, 0.85, 1.10)


def _kde(ctx, fold, q, cells, sigma):
    cur = q["rings"][-1]
    sim = np.nan_to_num(FE.similarity(fold.table, q), nan=0.0)
    order = np.argsort(-sim)[:40]
    sim = sim[order]
    keep = sim > 0
    if not keep.any():
        return np.zeros(len(cells))
    hx = fold.table.fx[order][keep]
    hy = fold.table.fy[order][keep]
    w = sim[keep]
    d2 = ((ctx.cx[cells][:, None] - hx[None, :]) ** 2
          + (ctx.cy[cells][:, None] - hy[None, :]) ** 2)
    return (np.exp(-d2 / (2 * sigma * sigma)) * w[None, :]).sum(1)


def tune_sigma(ctx, fold, cal, task):
    """Pick the heuristic KDE bandwidth per level on the calibration split.

    The score is the proper log-score at the realised centre (normalisation
    included, estimated on a regular subsample of the legal window), so the
    baseline cannot be accused of being a badly-tuned straw man.
    """
    acc = {l: {s: [] for s in SIG_GRID} for l in range(1, 6)}
    for m in cal:
        for k in range(1, len(m["rings"])):
            t = target_ring(m, k, task)
            if t is None:
                continue
            q = make_q(m["rings"], k, t, task)
            legal = FE.legal_cells(ctx, q, task)
            if len(legal) > 1400:
                sub = legal[::int(np.ceil(len(legal) / 1400))]
                scale = len(legal) / len(sub)
            else:
                sub, scale = legal, 1.0
            pos = FE.snap_positive(ctx, legal, FE.positive_cell(ctx, t))
            for s in SIG_GRID:
                sig = max(s * q["rings"][-1]["r"], 80.0)
                f = _kde(ctx, fold, q, sub, sig)
                den = max(float(f.mean()) * len(legal), 1e-30)
                fp = float(_kde(ctx, fold, q, np.array([pos]), sig)[0])
                acc[k][s].append(-np.log(max(fp / den, 1e-30)))
    out = {}
    for l, d in acc.items():
        best = min(SIG_GRID, key=lambda s: np.mean(d[s]) if d[s] else 9e9)
        out[l] = best
    return out


def baseline_scores(ctx, fold, q, legal, sigma_mult):
    cur = q["rings"][-1]
    sim = np.nan_to_num(FE.similarity(fold.table, q), nan=0.0)
    order = np.argsort(-sim)[:40]
    sim = sim[order]
    keep = sim > 0
    if not keep.any():
        return np.zeros(len(legal))
    hx = fold.table.fx[order][keep]
    hy = fold.table.fy[order][keep]
    w = sim[keep]
    sig = max(sigma_mult * cur["r"], 80.0)
    d2 = ((ctx.cx[legal][:, None] - hx[None, :]) ** 2
          + (ctx.cy[legal][:, None] - hy[None, :]) ** 2)
    return (np.exp(-d2 / (2 * sig * sig)) * w[None, :]).sum(1)


# --------------------------------------------------------------- metrics
def truth_sector(dx, dy, r):
    d = np.hypot(dx, dy)
    if d > r:
        dx, dy = dx * (r * 0.999 / d), dy * (r * 0.999 / d)
    return int(geom.sector_index(np.array([dx]), np.array([dy]), r)[0])


def eval_dist(ctx, q, legal, p, kpos):
    cur = q["rings"][-1]
    rk = cur["r"]
    t = q["t"]
    cx = ctx.cx[legal]; cy = ctx.cy[legal]

    p = np.asarray(p, dtype=np.float64)
    p = np.maximum(p, 1e-30)
    p = p / p.sum()

    # primary metric: the log score of the realised centre under the model.
    # (a "region" NLL smoothed at 10 % of the ring radius was tried first and
    #  rejected: with a *correct* sharp model it averages the peak away and
    #  punishes confidence, which inverted the ranking of every model.)
    nll = float(-np.log(max(p[kpos], 1e-30)))
    sig = 60.0
    d2 = (cx - t["x"]) ** 2 + (cy - t["y"]) ** 2
    qg = np.exp(-d2 / (2 * sig * sig))
    qg /= qg.sum()
    nll_smooth = float(-(qg * np.log(p)).sum())

    dx = cx - cur["x"]; dy = cy - cur["y"]
    si = geom.sector_index(dx, dy, rk)
    spi = np.bincount(si[si >= 0], weights=p[si >= 0], minlength=9)
    spi /= max(spi.sum(), 1e-30)
    ts = truth_sector(float(t["x"] - cur["x"]), float(t["y"] - cur["y"]), rk)
    top1 = int(np.argmax(spi))
    top3 = set(np.argsort(-spi)[:3].tolist())

    pid = ctx.poi_id[legal].astype(np.int64)
    inpoi = pid >= 0
    ppi = np.bincount(pid[inpoi], weights=p[inpoi], minlength=len(ctx.pois)).astype(np.float64)
    ppi = ppi / max(ppi.sum(), 1e-30)
    tp = int(ctx.poi_id[FE.snap_positive(ctx, legal, FE.positive_cell(ctx, t))])
    order = np.argsort(-ppi)

    srt = np.argsort(-p)
    rank = int(np.where(srt == kpos)[0][0])
    cum = np.cumsum(p[srt])
    cov50 = float(rank <= int(np.searchsorted(cum, 0.50 - 1e-12)))
    cov80 = float(rank <= int(np.searchsorted(cum, 0.80 - 1e-12)))
    peak = int(np.argmax(p))

    return dict(
        nll=nll, nll_smooth=nll_smooth, nll_hard=nll,
        s_hit1=float(top1 == ts), s_hit3=float(ts in top3),
        s_conf=float(spi[top1]), s_truth=float(spi[ts]),
        poi_hit1=float(tp >= 0 and order[0] == tp),
        poi_hit3=float(tp >= 0 and tp in set(order[:3].tolist())),
        poi_conf=float(ppi[order[0]]), poi_in=float(tp >= 0),
        cov50=cov50, cov80=cov80,
        peak_err=float(np.hypot(cx[peak] - t["x"], cy[peak] - t["y"])),
    )


def agg(rows):
    keys = ("nll", "nll_smooth", "s_hit1", "s_hit3", "s_conf", "s_truth",
            "poi_hit1", "poi_hit3", "poi_conf", "poi_in", "cov50", "cov80", "peak_err")
    out = {}
    for k in keys:
        vals = [r[k] for r in rows if r.get(k) is not None]
        out[k] = float(np.mean(vals)) if vals else None
    out["n"] = len(rows)
    return out


def ece(pairs, bins=10):
    if not pairs:
        return None
    conf = np.array([p for p, _ in pairs])
    hit = np.array([h for _, h in pairs])
    edges = np.linspace(0, 1, bins + 1)
    e = 0.0
    for i in range(bins):
        hi = edges[i + 1] + (1e-9 if i == bins - 1 else 0)
        m = (conf >= edges[i]) & (conf < hi)
        if m.sum() == 0:
            continue
        e += m.mean() * abs(hit[m].mean() - conf[m].mean())
    return float(e)


def _fit_alpha_T(queries, alphas=ALPHAS, ts=TS):
    """Joint (alpha, T) by held-out NLL on out-of-fold queries."""
    if not queries:
        return 0.7, 1.0
    best = (1e9, 0.7, 1.0)
    zts = [q["zt"] for q in queries]
    zms = [q["zm"] for q in queries]
    kps = [q["kpos"] for q in queries]
    for a in alphas:
        zs = [a * zt + (1 - a) * zm for zt, zm in zip(zts, zms)]
        for T in ts:
            nll = 0.0
            for z, kp in zip(zs, kps):
                e = np.exp((z - z.max()) / T)
                nll -= np.log(max(e[kp] / e.sum(), 1e-30))
            nll /= len(zs)
            if nll < best[0]:
                best = (nll, float(a), float(T))
    return best[1], best[2]


def fit_alpha_T(queries, min_n=12):
    """Per-level calibration: R1 is diffuse, R5 is sharp, one T cannot fit both."""
    by = {}
    for q in queries:
        by.setdefault(q["lvl"], []).append(q)
    out = {lvl: _fit_alpha_T(qs) for lvl, qs in by.items() if len(qs) >= min_n}
    glob = _fit_alpha_T(queries[::max(1, len(queries) // 120)]) if queries else (0.7, 1.0)
    out[0] = glob
    return out


# ------------------------------------------------------------------ main
RECENT = {"split2-league", "vegas", "lcq"}


def stage_weight(m, decay):
    """1.0 for the recent half of 2026, ``decay`` for Split 1 / EWC."""
    tag = m.get("stage_tag") or ""
    if not tag:                      # fall back to the split string
        return 1.0 if m.get("split") == "Y6-Split2" else decay
    return 1.0 if tag in RECENT else decay


def build_folds(scope, k=5):
    out = {}
    for code in FE.MAPS:
        ms = sorted([m for m in scope if m["map"] == code], key=lambda m: m["id"])
        rng = np.random.default_rng(SEED + sum(map(ord, code)))
        perm = rng.permutation(len(ms))
        folds = []
        for f in range(k):
            test = [ms[i] for i in perm if i % k == f]
            rest = [ms[i] for i in perm if i % k != f]
            r2 = np.random.default_rng(SEED + 31 * f + 7)
            idx = r2.permutation(len(rest))
            ncal = max(6, int(0.20 * len(rest)))
            folds.append(([rest[i] for i in idx[ncal:]], [rest[i] for i in idx[:ncal]], test))
        out[code] = folds
    return out


def run(args):
    t_start = time.time()
    log("loading …")
    rast, pois, scope, extra, ctxs, radii = load_all()
    log("scope %d  extra %d" % (len(scope), len(extra)))

    # Time-decay A/B: "EQ" treats every 2026 game equally; T070 / T060 give the
    # older Split 1 + EWC half of the year 0.70 / 0.60 of the weight of the
    # Split 2 / Las Vegas / LCQ half.  Winner is chosen on the held-out NLL.
    exps = [("EQ", None), ("T070", 0.70), ("T060", 0.60)]
    if args.exp:
        exps = [e for e in exps if e[0] in args.exp.split(",")]
    tasks = args.task.split(",") if args.task else ["final", "next"]
    maps = args.map.split(",") if args.map else FE.MAPS
    folds_per_map = build_folds(scope, args.folds)

    train_stats = {}
    results, ab_nll, per_query = {}, {}, {}
    for task in tasks:
        results[task] = {}
        ab_nll[task] = {}
        for code in maps:
            ctx, rad, folds = ctxs[code], radii[code], folds_per_map[code]
            results[task][code] = {}
            ab_nll[task][code] = {}
            for ename, ew in exps:
                t0 = time.time()
                per_fold, iters, epochs = [], [], []
                for f, (fit, cal, test) in enumerate(folds):
                    train_matches = list(fit)
                    if ew is not None:
                        # older half of the season down-weighted (never the
                        # held-out test games, they are not in `fit` at all)
                        weights = np.array([stage_weight(m, ew) for m in fit])
                    else:
                        weights = np.ones(len(fit))
                    fold = make_fold(train_matches, weights, rad)
                    Xtr, ytr, wtr = build_rows(ctx, fold, train_matches, task, seed=SEED + f)
                    Xca, yca, wca = build_rows(ctx, fold, cal, task, seed=SEED + 77 + f)
                    if Xtr is None or Xca is None:
                        log("    !! empty rows")
                        continue
                    sig_map = tune_sigma(ctx, fold, cal, task)
                    tree = TreeModel().fit(Xtr, ytr, wtr, Xca, yca, wca)
                    mlp = MLP(Xtr.shape[1]).fit(Xtr, ytr, wtr, Xca, yca, wca)
                    iters.append(tree.best_iter); epochs.append(mlp.best_ep)
                    ev = []
                    for m in test:
                        for kk in range(1, len(m["rings"])):
                            t = target_ring(m, kk, task)
                            if t is None:
                                continue
                            q = make_q(m["rings"], kk, t, task)
                            legal = FE.legal_cells(ctx, q, task)
                            if len(legal) < 4:
                                continue
                            prep = FE.prepare(fold, q, task, self_row=-1)
                            Xe = FE.build_features(ctx, q, legal, prep, task)
                            pos = FE.snap_positive(ctx, legal, FE.positive_cell(ctx, t))
                            kpos = int(np.searchsorted(legal, pos))
                            bm = {
                                "kde": eval_dist(ctx, q, legal,
                                                 baseline_scores(ctx, fold, q, legal,
                                                                 sig_map.get(kk, 0.12)), kpos),
                                "prior": eval_dist(ctx, q, legal,
                                                   fold.priors["final650"]["grid"][legal], kpos),
                            }
                            ev.append(dict(m=m["id"], kk=kk, lvl=kk, tag=m.get("stage_tag", ""),
                                           q=q, legal=legal,
                                           kpos=kpos, bm=bm,
                                           zt=tree.score(Xe).astype(np.float32),
                                           zm=mlp.score(Xe).astype(np.float32)))
                    per_fold.append(ev)
                # leave-one-fold-out calibration
                for f in range(len(per_fold)):
                    others = [q for g, ev in enumerate(per_fold) if g != f for q in ev]
                    if not others or not per_fold[f]:
                        cal = {0: (0.7, 1.0)}
                    else:
                        sub = others[::max(1, len(others) // 150)]
                        cal = fit_alpha_T(sub)
                    for q in per_fold[f]:
                        a, t = cal.get(q["lvl"]) or cal.get(0) or (0.7, 1.0)
                        q["alpha"], q["T"] = a, t
                acc = {}
                abn = []
                ecep = {}
                for ev in per_fold:
                    for q in ev:
                        p_tree = softmax(q["zt"] / q["T"])
                        p_mlp = softmax(q["zm"] / q["T"])
                        p_ens = softmax((q["alpha"] * q["zt"] + (1 - q["alpha"]) * q["zm"]) / q["T"])
                        res = {
                            "tree": eval_dist(ctx, q["q"], q["legal"], p_tree, q["kpos"]),
                            "mlp": eval_dist(ctx, q["q"], q["legal"], p_mlp, q["kpos"]),
                            "ens": eval_dist(ctx, q["q"], q["legal"], p_ens, q["kpos"]),
                            "kde": q["bm"]["kde"],
                            "prior": q["bm"]["prior"],
                        }
                        recent = (q.get("tag") or "") in RECENT
                        for mm, r in res.items():
                            acc.setdefault(mm, {}).setdefault(q["lvl"], []).append(r)
                            acc.setdefault(mm, {}).setdefault(0, []).append(r)
                            # Split 2 / Las Vegas / LCQ only: what the model
                            # will actually be judged on this season
                            if recent:
                                acc.setdefault(mm, {}).setdefault("recent", []).append(r)
                            else:
                                acc.setdefault(mm, {}).setdefault("old", []).append(r)
                            ecep.setdefault(mm, []).append((r["s_conf"], r["s_hit1"]))
                            ecep.setdefault(mm + "_poi", []).append((r["poi_conf"], r["poi_hit1"]))
                        abn.append(res["tree"]["nll"])
                for mm in acc:
                    results[task][code].setdefault(ename, {})[mm] = {
                        lvl: agg(rows) for lvl, rows in acc[mm].items()}
                    results[task][code][ename][mm][0]["ece"] = ece(ecep.get(mm, []))
                    results[task][code][ename][mm][0]["ece_poi"] = ece(ecep.get(mm + "_poi", []))
                ab_nll[task][code][ename] = np.array(abn)
                train_stats["%s|%s|%s" % (task, code, ename)] = [
                    int(np.mean(iters)) if iters else 0, int(np.mean(epochs)) if epochs else 0]
                log("  %-5s %-28s exp %-4s  %5.1fs  iters %d  ep %d"
                    % (task, code[-12:], ename, time.time() - t0,
                       int(np.mean(iters)) if iters else 0,
                       int(np.mean(epochs)) if epochs else 0))
                if ename == exps[0][0]:
                    per_query[(task, code)] = [dict(lvl=q["lvl"], nll=q["bm"]["kde"]["nll"],
                                                    zt=q["zt"], zm=q["zm"], kpos=q["kpos"],
                                                    legal=q["legal"], q=q["q"],
                                                    T=q["T"], alpha=q["alpha"])
                                               for ev in per_fold for q in ev]

    # -------------------------------------------------------------- report
    log("\n" + "=" * 100)
    log("held-out results — final task (NLL = spatial log-loss, lower is better)")
    log("=" * 100)
    for code in maps:
        log("\n  %-28s %s" % (code, FE.MAP_NAMES[code][0]))
        log("  %-12s" % "" + "".join("%8s" % ("R%d" % l) for l in range(1, 6)) + "%8s" % "all")
        for ename, _ in exps:
            for mm in ("prior", "kde", "tree", "mlp", "ens"):
                row = results.get("final", {}).get(code, {}).get(ename, {}).get(mm)
                if not row:
                    continue
                vals = [row.get(str(l)) or row.get(l) for l in range(1, 6)]
                allv = row.get("0") or row.get(0)
                log("  %-4s %-7s" % (ename, mm) + "".join(
                    "%8.3f" % v["nll"] if v else "%8s" % "-" for v in vals)
                    + "%8.3f" % (allv["nll"] if allv else 0))

    summary = {}
    for task in tasks:
        summary[task] = {}
        for code in maps:
            summary[task][code] = {}
            for ename in results[task][code]:
                summary[task][code][ename] = {}
                for mm, row in results[task][code][ename].items():
                    summary[task][code][ename][mm] = {
                        str(lvl): {k: (round(v, 5) if isinstance(v, float) else v)
                                   for k, v in a.items()}
                        for lvl, a in row.items()}
    json.dump(summary, open(os.path.join(MLDIR, "_cv_results.json"), "w"), indent=1)

    # paired bootstrap A vs B on per-query NLL
    pairs = {}
    for task in tasks:
        for code in maps:
            if not ab_nll[task][code]:
                continue
            base_key = exps[0][0]
            base = ab_nll[task][code].get(base_key)
            if base is None:
                continue
            for ename, _ in exps:
                if ename == base_key or ename not in ab_nll[task][code]:
                    continue
                other = ab_nll[task][code][ename]
                if len(base) != len(other):
                    continue
                d = other - base
                rng = np.random.default_rng(SEED)
                boots = [d[rng.integers(0, len(d), len(d))].mean() for _ in range(400)]
                pairs["%s|%s" % (task, ename)] = {
                    "delta_nll": float(d.mean()),
                    "ci95": [float(np.percentile(boots, 2.5)), float(np.percentile(boots, 97.5))],
                    "win": float((d < 0).mean()), "n": int(len(d))}
                log("  paired %-6s %-5s  dNLL %+.4f  CI95 [%+.4f, %+.4f]  win %.0f%%"
                    % (task, ename, d.mean(), np.percentile(boots, 2.5),
                       np.percentile(boots, 97.5), 100 * (d < 0).mean()))

    json.dump(pairs, open(os.path.join(MLDIR, "_ab_paired.json"), "w"), indent=1)
    json.dump(train_stats, open(os.path.join(MLDIR, "_train_stats.json"), "w"), indent=1)
    log("\nCV done in %.1fs" % (time.time() - t_start))
    return results, pairs, per_query


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--folds", type=int, default=5)
    ap.add_argument("--exp", default="")
    ap.add_argument("--task", default="")
    ap.add_argument("--map", default="")
    ap.add_argument("--quick", action="store_true")
    ap.add_argument("--no-export", action="store_true")
    args = ap.parse_args()
    if args.quick:
        args.folds = 2
        args.exp = "A"
        args.task = "final"
    run(args)


if __name__ == "__main__":
    main()