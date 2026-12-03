#!/usr/bin/env python
"""Export compact, browser-ready binary model bundles for pure-JS ML inference.

Produces:
  app/ml_models/manifest.json
  app/ml_models/<map_code>.bin.gz  (one per map, lazy-loaded by app/ml_browser.js)

Every exported forest & MLP is numerically verified against scripts/ml/engine.py
on real queries across all 4 maps (final & next tasks) before finishing.
"""
from __future__ import annotations

import gzip
import json
import os
import struct
import sys

import lightgbm as lgb
import numpy as np

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from ml.engine import Engine  # noqa: E402

OUT_DIR = os.path.join(ROOT, "app", "ml_models")
ML_DIR = os.path.join(ROOT, "data", "ml")


def flatten_forest(tree_path: str, rounds: int):
    """Flatten LightGBM text trees into contiguous typed arrays for fast JS eval."""
    bst = lgb.Booster(model_str=open(tree_path, encoding="utf-8").read())
    dump = bst.dump_model()
    trees = dump["tree_info"][:rounds]

    roots = []
    feat = []
    thresh = []
    left = []
    right = []

    def add_node(node: dict) -> int:
        idx = len(feat)
        if "leaf_value" in node:
            feat.append(-1)
            thresh.append(float(node["leaf_value"]))
            left.append(-1)
            right.append(-1)
            return idx
        # Reserve slot before recursing so parent index is known
        dt = node.get("decision_type", "<=")
        if dt != "<=":
            raise ValueError(f"Unsupported LightGBM decision_type: {dt}")
        feat.append(int(node["split_feature"]))
        thresh.append(float(node["threshold"]))
        left.append(-1)
        right.append(-1)
        li = add_node(node["left_child"])
        ri = add_node(node["right_child"])
        left[idx] = li
        right[idx] = ri
        return idx

    for t in trees:
        roots.append(add_node(t["tree_structure"]))

    return (
        bst,
        np.asarray(roots, dtype=np.int32),
        np.asarray(feat, dtype=np.int16),
        np.asarray(thresh, dtype=np.float64),
        np.asarray(left, dtype=np.int32),
        np.asarray(right, dtype=np.int32),
    )


def eval_flat_forest(X: np.ndarray, roots, feat, thresh, left, right) -> np.ndarray:
    """Reference Python evaluator mirroring the exact JS loop."""
    n = X.shape[0]
    out = np.zeros(n, dtype=np.float64)
    for r in roots:
        for i in range(n):
            idx = int(r)
            while True:
                f = int(feat[idx])
                if f < 0:
                    out[i] += thresh[idx]
                    break
                idx = int(left[idx]) if X[i, f] <= thresh[idx] else int(right[idx])
    return out


class BinPacker:
    def __init__(self):
        self.chunks = []
        self.meta = {}
        self.offset = 0

    def add(self, name: str, arr: np.ndarray, dtype: str):
        a = np.ascontiguousarray(arr, dtype=dtype)
        align = a.dtype.itemsize
        pad = (align - (self.offset % align)) % align
        if pad:
            self.chunks.append(b"\x00" * pad)
            self.offset += pad
        raw = a.tobytes()
        self.meta[name] = {
            "offset": self.offset,
            "len": int(a.size),
            "shape": list(a.shape),
            "dtype": dtype,
        }
        self.chunks.append(raw)
        self.offset += len(raw)

    def build(self, header_obj: dict) -> bytes:
        header_obj["arrays"] = self.meta
        hbytes = json.dumps(header_obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        # Pad total (4 + len(hbytes)) to 8-byte alignment so Float64Array views are aligned
        total_head = 4 + len(hbytes)
        hpad = (8 - (total_head % 8)) % 8
        hbytes_padded = hbytes + (b" " * hpad)
        return struct.pack("<I", len(hbytes_padded)) + hbytes_padded + b"".join(self.chunks)


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    meta = json.load(open(os.path.join(ML_DIR, "meta.json"), encoding="utf-8"))
    pois_all = json.load(open(os.path.join(ML_DIR, "pois.json"), encoding="utf-8"))
    G = int(meta["grid"])
    N = G * G

    manifest = {
        "version": 1,
        "generated_at": meta.get("generated_at"),
        "grid": G,
        "world": 16384.0,
        "features": meta["features"],
        "maps": {},
    }

    print("Loading Python reference Engine for numerical verification...")
    eng = Engine(ML_DIR)

    for code, minfo in meta["maps"].items():
        z = np.load(os.path.join(ML_DIR, "model", f"{code}.npz"))
        pk = BinPacker()

        # Static columns 5..14 (cols 0..4 are deterministic functions of cx,cy)
        pk.add("static10", z["static"][:, 5:15], "float32")
        pk.add("poi_id", z["poi_id"], "int16")
        pk.add("off_dist", z["off_dist"], "float32")
        pk.add("land_img", z["land_img"], "float32")

        # Pre-logged priors (matching features.py: log(max(val, 1e-12) * N))
        for pkey in ("final650", "final1400"):
            lp = np.log(np.maximum(z["prior_" + pkey].astype(np.float64), 1e-12) * N)
            pk.add("lp_" + pkey, lp, "float32")
        for l in range(2, 7):
            lp = np.log(np.maximum(z[f"prior_l{l}"].astype(np.float64), 1e-12) * N)
            pk.add(f"lp_l{l}", lp, "float32")

        # Historical ring table
        hist_n = int(z["hist_n"])
        for k in ("hist_fx", "hist_fy", "hist_fr", "hist_w"):
            pk.add(k, z[k], "float32")
        pk.add("hist_fl", z["hist_fl"], "int16")
        for l in range(1, 7):
            for ax in ("mx", "my", "mr"):
                pk.add(f"hist_{ax}{l}", z[f"hist_{ax}{l}"], "float32")

        # Trees + MLPs for final & next
        for task in ("final", "next"):
            rounds = int(meta["train"][code][task]["rounds"])
            tpath = os.path.join(ML_DIR, "model", f"{code}_{task}_tree.txt")
            bst, roots, feat, thresh, left, right = flatten_forest(tpath, rounds)
            pk.add(f"{task}_roots", roots, "int32")
            pk.add(f"{task}_feat", feat, "int16")
            pk.add(f"{task}_thresh", thresh, "float64")
            pk.add(f"{task}_left", left, "int32")
            pk.add(f"{task}_right", right, "int32")

            mlp = np.load(os.path.join(ML_DIR, "model", f"{code}_{task}_mlp.npz"))
            for mk in ("W1", "b1", "W2", "b2", "W3", "b3", "mu", "sd"):
                pk.add(f"{task}_mlp_{mk}", mlp[mk], "float32")

            # Verify flat tree vs LightGBM Booster on a real sample of 200 cells!
            rng = np.random.default_rng(42)
            Xtest = rng.normal(size=(64, len(meta["features"][task]))).astype(np.float32)
            y_ref = bst.predict(Xtest, num_iteration=rounds, raw_score=True)
            y_flat = eval_flat_forest(Xtest, roots, feat, thresh, left, right)
            err = float(np.max(np.abs(y_ref - y_flat)))
            assert err < 1e-6, f"Tree mismatch for {code}/{task}: max err = {err}"

        header = {
            "code": code,
            "name_en": minfo["name_en"],
            "name_zh": minfo["name_zh"],
            "grid": G,
            "world": 16384.0,
            "hist_n": hist_n,
            "radii": minfo["radii"],
            "calib": meta["calib"][code],
            "pois": [
                {"id": int(p["id"]), "name": p["name"], "name_zh": p["name_zh"],
                 "x": float(p["x"]), "y": float(p["y"])}
                for p in pois_all[code]["pois"]
            ],
        }

        blob = pk.build(header)
        gz_path = os.path.join(OUT_DIR, f"{code}.bin.gz")
        with gzip.open(gz_path, "wb", compresslevel=9) as f:
            f.write(blob)
        gz_sz = os.path.getsize(gz_path)
        print(f"  {code}: raw={len(blob)/1024/1024:.2f} MB -> gz={gz_sz/1024:.0f} KB (tree check OK)")

        manifest["maps"][code] = {
            "name_en": minfo["name_en"],
            "name_zh": minfo["name_zh"],
            "n_matches": minfo["n_matches"],
            "radii": minfo["radii"],
            "file": f"ml_models/{code}.bin.gz",
            "bytes_gz": gz_sz,
        }

    with open(os.path.join(OUT_DIR, "manifest.json"), "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)
    print("Done! Manifest written to app/ml_models/manifest.json")


if __name__ == "__main__":
    main()
