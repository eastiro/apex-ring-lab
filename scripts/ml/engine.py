"""Inference engine for the spatial ring predictor.

Loads the exported artifact (data/ml/model/<map>.npz + the LightGBM text
models + the numpy MLP weights) and answers a single query:

    predict(map_code, rings, target) -> the JSON payload served by server.py

Everything is computed on the 192 x 192 model grid; the physics constraint is
exact because the support of the distribution *is* the legal cell set, and the
payload exposes the 9-way board, the 4 quadrants, POI integrals, 50/80 %
contours, the top-3 peaks and the similar historical games.
"""
from __future__ import annotations

import base64
import json
import os
import time

import numpy as np

from . import features as FE
from . import geom

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))


def softmax(z):
    z = np.asarray(z, dtype=np.float64)
    z = z - z.max()
    e = np.exp(z)
    return e / e.sum()


class Engine:
    def __init__(self, ml_dir=None, only=None):
        self.dir = ml_dir or os.path.join(ROOT, "data", "ml")
        self.meta = json.load(open(os.path.join(self.dir, "meta.json"), encoding="utf-8"))
        if only:
            self.meta["maps"] = {k: v for k, v in self.meta["maps"].items() if k in only}
        self.pois = json.load(open(os.path.join(self.dir, "pois.json"), encoding="utf-8"))
        self.grid = self.meta["grid"]
        self.cell = geom.WORLD / self.grid
        self.models = {}
        self.ctxs = {}
        self.folds = {}
        for code in self.meta["maps"]:
            z = np.load(os.path.join(self.dir, "model", code + ".npz"))
            ctx = FE.MapCtx(
                code=code,
                name_en=self.meta["maps"][code]["name_en"],
                name_zh=self.meta["maps"][code]["name_zh"],
                pois=self.pois[code]["pois"],
                static=z["static"],
                cx=z["cx"], cy=z["cy"],
                poi_id=z["poi_id"],
                off_dist=z["off_dist"],
                land_img=z["land_img"],
                water_img=z["land_img"],
            )
            self.ctxs[code] = ctx
            table = FE.RingTable(n=int(z["hist_n"]))
            for l in range(1, 7):
                table.mx[l] = z["hist_mx%d" % l].astype(np.float64)
                table.my[l] = z["hist_my%d" % l].astype(np.float64)
                table.mr[l] = z["hist_mr%d" % l].astype(np.float64)
            table.fx = z["hist_fx"].astype(np.float64)
            table.fy = z["hist_fy"].astype(np.float64)
            table.fr = z["hist_fr"].astype(np.float64)
            table.fl = z["hist_fl"].astype(np.int64)
            table.weights = z["hist_w"].astype(np.float64)
            table.ids = self.meta["maps"][code]["history_ids"]
            priors = {}
            for key in ("final650", "final1400"):
                priors[key] = {"grid": z["prior_" + key],
                               "norm": float(z["norm_" + key]),
                               "n": int(z["n_" + key])}
            priors["lvl"] = {l: {"grid": z["prior_l%d" % l], "norm": float(z["norm_l%d" % l]),
                                 "n": int(z["n_l%d" % l])} for l in range(1, 7)}
            self.folds[code] = FE.Fold(table=table, priors=priors, rows={})
            self.models[code] = {}
            for task in ("final", "next"):
                info = self.meta["train"][code][task]
                self.models[code][task] = {
                    "tree": _load_tree(os.path.join(self.dir, "model",
                                                    "%s_%s_tree.txt" % (code, task))),
                    "mlp": dict(np.load(os.path.join(self.dir, "model",
                                                     "%s_%s_mlp.npz" % (code, task)))),
                    "rounds": info["rounds"],
                    "calib": self.meta["calib"][code][task],
                }
        self.matches = self.meta["matches"]

    # ------------------------------------------------------------------
    def _mlp_score(self, m, X):
        w = m["mlp"]
        x = np.clip((X - w["mu"]) / w["sd"], -6, 6).astype(np.float32)
        h = np.maximum(x @ w["W1"].T + w["b1"], 0)
        h = np.maximum(h @ w["W2"].T + w["b2"], 0)
        return (h @ w["W3"].T + w["b3"]).ravel()

    def _calib(self, code, task, k):
        c = self.models[code][task]["calib"]
        v = c.get(str(k)) or c.get("0") or [0.7, 1.0]
        return float(v[0]), float(v[1])

    # ------------------------------------------------------------------
    def predict(self, code, rings, target="final", grid_mode="auto", n_similar=12,
                tol=0.6):
        t0 = time.perf_counter()
        if code not in self.ctxs:
            raise KeyError("unknown map: %s" % code)
        ctx = self.ctxs[code]
        fold = self.folds[code]
        task = "next" if target == "next" else "final"
        rings = sorted(rings, key=lambda r: r["level"])
        if not rings:
            raise ValueError("no rings placed")
        k = len(rings)
        if rings[-1]["level"] != k:
            raise ValueError("rings must be contiguous from level 1")
        radii = self.meta["maps"][code]["radii"]
        qr = [{"l": int(r["level"]), "x": float(r["x"]), "y": float(r["y"]),
               "r": float(r.get("r") or radii[str(r["level"])])} for r in rings]
        if task == "final":
            q = {"k": k, "rings": qr, "t": {"l": 6, "r": 0.0, "x": 0.0, "y": 0.0}, "target": task}
        else:
            if k >= 6:
                raise ValueError("no ring after R6")
            tl = k + 1
            q = {"k": k, "rings": qr, "t": {"l": tl, "r": radii[str(tl)], "x": 0.0, "y": 0.0},
                 "target": task}

        legal = FE.legal_cells(ctx, q, task)
        if len(legal) < 3:
            raise ValueError("illegal placement: no cells inside the ring")
        prep = FE.prepare(fold, q, task, self_row=-1)
        X = FE.build_features(ctx, q, legal, prep, task)

        mdl = self.models[code][task]
        zt = mdl["tree"].predict(X, num_iteration=mdl["rounds"], raw_score=True)
        zm = self._mlp_score(mdl, X)
        alpha, T = self._calib(code, task, k)
        z = alpha * zt + (1 - alpha) * zm
        p = softmax(z / T)

        cur = qr[-1]
        cx = ctx.cx[legal]; cy = ctx.cy[legal]

        # ---- 9-way board / quadrants / POI integrals
        si = geom.sector_index(cx - cur["x"], cy - cur["y"], cur["r"])
        sec = np.bincount(si[si >= 0], weights=p[si >= 0], minlength=9)
        sec = sec / max(sec.sum(), 1e-30)
        qi = geom.quadrant_index(cx - cur["x"], cy - cur["y"])
        quad = np.bincount(qi, weights=p, minlength=4)
        quad = quad / max(quad.sum(), 1e-30)
        pid = ctx.poi_id[legal].astype(np.int64)
        inpoi = pid >= 0
        ppi = np.bincount(pid[inpoi], weights=p[inpoi], minlength=len(ctx.pois)).astype(np.float64)
        poi_sum = float(ppi.sum())
        ppi = ppi / max(poi_sum, 1e-30)

        # ---- grid payload (8-bit, log friendly)
        full = np.zeros(self.grid * self.grid, dtype=np.float32)
        full[legal] = p.astype(np.float32)
        pmax = float(full.max())
        g8 = np.zeros(self.grid * self.grid, dtype=np.uint8)
        if pmax > 0:
            rel = full / pmax
            g8 = (np.power(rel, 0.55) * 255.0).round().astype(np.uint8)

        # ---- confidence sets: smallest cell set holding 50 / 80 % of the mass
        order = np.argsort(-p)
        cum = np.cumsum(p[order])
        j50 = int(np.searchsorted(cum, 0.50 - 1e-12))
        j80 = int(np.searchsorted(cum, 0.80 - 1e-12))
        thr50 = float(p[order][j50])
        thr80 = float(p[order][j80])

        pg = full.reshape(self.grid, self.grid)
        cont50 = self._contour(pg, max(thr50, pmax * 0.02))
        cont80 = self._contour(pg, max(thr80, pmax * 0.005))

        # ---- peaks
        # The reported number is NOT the single-cell density (a 192x192 cell is
        # 85 units, so a peak cell reads ~0.7 % and looks like noise).  It is
        # the probability mass inside a disc of radius = that map's R5 ring,
        # i.e. "if the game ends here, how much of the field is this fight",
        # which is the scale an IGL actually reads.
        r5 = float(radii.get("5") or 350.0)
        # Local-mass field: convolve the full grid with a disc of radius R5, so
        # the peak we report IS the maximum of the number we display.  Ranking
        # by single-cell density instead produced peaks whose printed
        # percentages were out of order (#3 > #2), which reads as a bug.
        from scipy import ndimage
        full = np.zeros(self.grid * self.grid, dtype=np.float64)
        full[legal] = p
        fg = full.reshape(self.grid, self.grid)
        rad_cells = max(1, int(round(r5 / self.cell)))
        yy, xx = np.mgrid[-rad_cells:rad_cells + 1, -rad_cells:rad_cells + 1]
        # NOT normalised: the convolution must return the SUM of the disc, not
        # its mean, otherwise the percentage reads ~1 % instead of the real mass
        ker = ((xx * xx + yy * yy) <= rad_cells * rad_cells).astype(np.float64)
        local_field = ndimage.convolve(fg, ker, mode="constant")   # mass in R5 disc
        cand = np.argsort(-local_field.ravel())
        peaks = []
        used = []
        sep = max(1.5 * r5, 0.10 * cur["r"])       # keep the three discs distinct
        for g in cand:
            if len(peaks) >= 3:
                break
            if local_field.ravel()[g] <= 0:
                break
            x = float((g % self.grid + 0.5) * self.cell)
            y = float((g // self.grid + 0.5) * self.cell)
            # keep the peak inside the legal window
            if np.hypot(x - cur["x"], y - cur["y"]) > cur["r"]:
                continue
            if any((x - ux) ** 2 + (y - uy) ** 2 < sep * sep for ux, uy in used):
                continue
            used.append((x, y))
            near = ctx.poi_id[geom.cell_of(np.array([x]), np.array([y]), self.grid)[0]]
            poi = ctx.pois[int(near)] if near >= 0 else None
            if poi is None:
                # NB: do not shadow k (the number of placed rings) here
                dd = [np.hypot(d["x"] - x, d["y"] - y) for d in ctx.pois]
                ki = int(np.argmin(dd)) if dd else -1
                near_poi = ctx.pois[ki] if ki >= 0 else None
            else:
                near_poi = None
            nm = poi["name"] if poi else (near_poi["name"] if near_poi else None)
            # two peaks that would print the same name are noise on the map:
            # keep only the stronger one (it is already first in the order)
            if nm and any(pk["poi"] == nm for pk in peaks):
                continue
            li = int(np.clip(y / self.cell, 0, self.grid - 1)) * self.grid + \
                 int(np.clip(x / self.cell, 0, self.grid - 1))
            peaks.append({
                "x": x, "y": y,
                "p": float(full[li] * 100),            # single-cell density (debug)
                "local": round(float(local_field.ravel()[g] * 100), 1),  # R5 disc mass
                "localR": r5,
                "poi": nm,
                "poi_zh": poi["name_zh"] if poi else (near_poi["name_zh"] if near_poi else None),
                "poi_id": int(poi["id"]) if poi else (int(near_poi["id"]) if near_poi else None),
                "inPoi": poi is not None,
            })

        # ---- POI leaderboard
        idxs = np.argsort(-ppi)[:8]
        pois = []
        for i in idxs:
            if ppi[i] <= 0:
                continue
            d = ctx.pois[int(i)]
            pois.append({"id": int(d["id"]), "name": d["name"], "name_zh": d["name_zh"],
                         "x": d["x"], "y": d["y"], "p": float(ppi[i] * 100),
                         "cells": int((pid == i).sum())})

        # ---- similar historical games (same heuristic as the app)
        sim = np.nan_to_num(FE.similarity(fold.table, q), nan=0.0)
        cut = max(float(sim.max()) * tol, 0.02) if sim.max() > 0 else 1.0
        sel = [i for i in np.argsort(-sim) if sim[i] >= cut][:n_similar]
        sims = []
        for i in sel:
            m = self.matches[i]
            fin = {"x": float(fold.table.fx[i]), "y": float(fold.table.fy[i]),
                   "r": float(fold.table.fr[i]), "l": int(fold.table.fl[i])}
            sims.append({"id": m["id"], "date": m["date"], "league": m["league"],
                         "region": m["region"], "sim": float(sim[i]), "final": fin,
                         "rings": m["rings"]})

        inside = float(np.sum(p[np.hypot(cx - cur["x"], cy - cur["y"]) <= cur["r"]]))
        dt = (time.perf_counter() - t0) * 1000.0

        return {
            "ok": True,
            "engine": "ml",
            "latency_ms": round(dt, 1),
            "map": code,
            "mapName": ctx.name_en,
            "target": task,
            "level": k,
            "ring": {"x": cur["x"], "y": cur["y"], "r": cur["r"]},
            "targetLevel": (q["t"]["l"] if task == "next" else None),
            "calibration": {"alpha": alpha, "T": T},
            "grid": {"n": self.grid, "cell": self.cell, "pmax": pmax,
                     "b64": base64.b64encode(g8.tobytes()).decode("ascii")},
            "sectors": [{"id": geom.SECTORS[i], "p": float(sec[i] * 100)} for i in range(9)],
            "quadrants": [{"id": geom.QUADRANTS[i], "p": float(quad[i] * 100)} for i in range(4)],
            "pois": pois,
            "unassigned": float((1.0 - poi_sum) * 100),
            "contours": {"p50": cont50, "p80": cont80,
                         "thr50": thr50, "thr80": thr80, "pmax": pmax},
            "peaks": peaks,
            "similar": sims,
            "physics": {"sum": float(p.sum()), "inside": inside, "legalCells": int(len(legal))},
        }

    def _contour(self, pg, level):
        """Contour on a 2x downsampled + smoothed field.

        The display only needs a smooth envelope; contouring the raw 192 grid
        produced thousands of speckle segments (and cost ~40 ms at R1).
        """
        from scipy import ndimage
        g = pg.reshape(self.grid // 2, 2, self.grid // 2, 2).mean((1, 3))
        g = ndimage.uniform_filter(g, 3, mode="nearest")
        rings = geom.marching_squares(g, level)
        step = self.cell * 2
        out = []
        for r in rings:
            if len(r) < 8:
                continue
            w = (r + 0.5) * step
            out.append([[round(float(x), 1), round(float(y), 1)] for x, y in w])
        return out[:6]


def _load_tree(path):
    import lightgbm as lgb
    with open(path, encoding="utf-8") as f:
        return lgb.Booster(model_str=f.read())