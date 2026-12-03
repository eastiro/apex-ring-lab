#!/usr/bin/env python
"""ALGS ring lab — local ML inference service + static host.

    python server.py [--port 8899] [--no-open]

GET  /api/health     model version, maps, latency of a warm-up call
POST /api/predict    {"map": ..., "rings": [{level,x,y,r}], "target": "final"|"next"}
GET  /api/eval       the CV scorecard (same payload as app/ml_eval.js)
GET  /              the app (app/ is the document root)

Pure stdlib + numpy + lightgbm.  Single-query latency is measured in the
response (`latency_ms`).
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import threading
import time
import webbrowser
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.abspath(os.path.dirname(__file__))
APP = os.path.join(ROOT, "app")
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import numpy as np                      # noqa: E402
from ml.engine import Engine            # noqa: E402

STATE = {"engine": None, "err": None, "loaded_at": None, "warm_ms": None}


def load_engine():
    t0 = time.perf_counter()
    STATE["engine"] = Engine()
    e = STATE["engine"]
    code = next(iter(e.meta["maps"]))
    r = e.meta["maps"][code]["radii"]
    try:
        out = e.predict(code, [{"level": 1, "x": 8000.0, "y": 8000.0, "r": r["1"]}], "final")
        STATE["warm_ms"] = out["latency_ms"]
    except Exception as ex:              # pragma: no cover
        STATE["warm_ms"] = None
        print("warm-up failed:", ex)
    STATE["loaded_at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    print("engine ready in %.1fs (warm-up %.1f ms)" % (time.perf_counter() - t0,
                                                       STATE["warm_ms"] or -1))


def _json(handler, code, payload):
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    handler.send_response(code)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(len(body)))
    handler.send_header("Access-Control-Allow-Origin", "*")
    handler.send_header("Cache-Control", "no-store")
    handler.end_headers()
    handler.wfile.write(body)


def clamp_rings(rings, radii):
    """Server-side physics guard: a deeper ring must sit inside its parent."""
    out = []
    for r in sorted(rings, key=lambda z: z["level"]):
        l = int(r["level"])
        rk = float(radii.get(str(l)) or 500)
        x, y = float(r["x"]), float(r["y"])
        if out:
            prev = out[-1]
            maxd = max(prev["r"] - rk, 0.0)
            d = ((x - prev["x"]) ** 2 + (y - prev["y"]) ** 2) ** 0.5
            if d > maxd + 1e-6:
                k = (maxd / d) if d > 0 else 0.0
                x, y = prev["x"] + (x - prev["x"]) * k, prev["y"] + (y - prev["y"]) * k
        if l != len(out) + 1:
            raise ValueError("rings must be contiguous starting at level 1")
        out.append({"level": l, "x": x, "y": y, "r": rk})
    return out


class Handler(SimpleHTTPRequestHandler):
    server_version = "ALGSRingLab/1.0"

    def __init__(self, *a, **kw):
        super().__init__(*a, directory=APP, **kw)

    def log_message(self, fmt, *args):
        pass

    def _cors(self):
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")

    def do_OPTIONS(self):
        self.send_response(204)
        self._cors()
        self.end_headers()

    def do_GET(self):
        path = self.path.split("?")[0]
        if path == "/api/health":
            e = STATE["engine"]
            if not e:
                return _json(self, 503, {"ok": False, "engine": "none", "error": STATE["err"]})
            return _json(self, 200, {
                "ok": True, "engine": "ml",
                "generated_at": e.meta.get("generated_at"),
                "loaded_at": STATE["loaded_at"], "warm_ms": STATE["warm_ms"],
                "maps": {c: {"name_en": e.meta["maps"][c]["name_en"],
                             "name_zh": e.meta["maps"][c]["name_zh"],
                             "n": e.meta["maps"][c]["n_matches"]} for c in e.meta["maps"]},
                "grid": e.grid, "features": e.meta["features"]["final"],
            })
        if path == "/api/eval":
            p = os.path.join(ROOT, "data", "ml_eval.json")
            try:
                return _json(self, 200, json.load(open(p, encoding="utf-8")))
            except Exception as ex:
                return _json(self, 500, {"ok": False, "error": str(ex)})
        return super().do_GET()

    def do_POST(self):
        path = self.path.split("?")[0]
        if path != "/api/predict":
            return _json(self, 404, {"ok": False, "error": "not found"})
        try:
            n = int(self.headers.get("Content-Length") or 0)
            req = json.loads(self.rfile.read(n) or b"{}")
        except Exception as ex:
            return _json(self, 400, {"ok": False, "error": "bad json: %s" % ex})
        e = STATE["engine"]
        if not e:
            return _json(self, 503, {"ok": False, "error": "model not loaded: %s" % STATE["err"]})
        try:
            code = req.get("map") or next(iter(e.meta["maps"]))
            if code not in e.meta["maps"]:
                return _json(self, 400, {"ok": False, "error": "unknown map %s" % code})
            radii = e.meta["maps"][code]["radii"]
            rings = clamp_rings(req.get("rings") or [], radii)
            if not rings:
                return _json(self, 400, {"ok": False, "error": "no rings"})
            target = req.get("target") or "final"
            out = e.predict(code, rings, target)
            out["clamped"] = any(abs(a["x"] - float(b["x"])) > 1e-6 or abs(a["y"] - float(b["y"])) > 1e-6
                                 for a, b in zip(rings, sorted(req.get("rings") or [], key=lambda z: z["level"])))
            return _json(self, 200, out)
        except ValueError as ex:
            return _json(self, 422, {"ok": False, "error": str(ex)})
        except Exception as ex:           # pragma: no cover
            import traceback
            traceback.print_exc()
            return _json(self, 500, {"ok": False, "error": "%s: %s" % (type(ex).__name__, ex)})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=int(os.environ.get("PORT", 8899)))
    ap.add_argument("--host", default=os.environ.get("HOST", "127.0.0.1"))
    ap.add_argument("--no-open", action="store_true")
    args = ap.parse_args()

    try:
        load_engine()
    except Exception as ex:
        STATE["err"] = "%s: %s" % (type(ex).__name__, ex)
        print("\n[!] 模型产物缺失或损坏: %s" % STATE["err"])
        print("    先运行:  python scripts/train_predictor.py")
        print("             python scripts/export_model.py\n")

    srv = ThreadingHTTPServer((args.host, args.port), Handler)
    # land on the overview: it is the coach's default page, and the nav bar
    # switches to the ML scouting page in one click
    url = "http://%s:%d/index.html" % (args.host, args.port)
    print("serving %s at %s" % (APP, url))
    if not args.no_open:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\nbye")


if __name__ == "__main__":
    main()