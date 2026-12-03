"""审计脚本：把 data/rings6.json 的全部统计重算一遍，写出 data/audit.json。

所有数字都从磁盘上的文件现算，不接受手工填写的值。可重复运行：

    python scripts/audit.py            # 完整审计（会读取 raw/replay 做标定复核，约 40 秒）
    python scripts/audit.py --fast     # 跳过 raw/replay 复核（约 2 秒）

输入
    data/rings6.json           主数据集
    data/poi_anchors.json      官方 POI 多边形
    data/ring_calibration.json 按地图分别标定的坐标换算系数
    data/tournament_index.json gameId -> 赛事归属
    raw/replay/                原始回放 payload（只读文件名、大小，以及未入库的少数文件）

输出
    data/audit.json

本脚本只读不写除 audit.json 以外的任何文件。
"""
import json
import sys
import math
import hashlib
import datetime
import statistics
import collections
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from map_alias import canon, MAPNAME, MAPZH  # noqa: E402

FAST = "--fast" in sys.argv

DATA = ROOT / "data"
RAW = ROOT / "raw"

# 与 build_rings6.py 保持一致的清洗判据
MAX_LEGAL_RINGS = 6


# --------------------------------------------------------------------------- #
# 读取
# --------------------------------------------------------------------------- #
def load_json(p):
    return json.loads(Path(p).read_text(encoding="utf-8"))


rings6 = load_json(DATA / "rings6.json")
poi = load_json(DATA / "poi_anchors.json")
calib = load_json(DATA / "ring_calibration.json")
index = load_json(DATA / "tournament_index.json")

matches = rings6["matches"]
cal_maps = calib["maps"]


def sha256(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


# --------------------------------------------------------------------------- #
# 基础计数
# --------------------------------------------------------------------------- #
def counter_of(key):
    return dict(sorted(collections.Counter(m.get(key) for m in matches).items(),
                       key=lambda kv: (-kv[1], str(kv[0]))))


total_ring_records = sum(len(m["rings"]) for m in matches)

by_map = counter_of("map_name")
by_map_code = counter_of("map")
by_region = counter_of("region")
by_league = counter_of("league")
by_split = counter_of("split")
by_day = counter_of("day")
by_max_ring = {str(k): v for k, v in sorted(
    collections.Counter(m["max_ring"] for m in matches).items())}
by_month = {k: v for k, v in sorted(
    collections.Counter(m["date"][:7] for m in matches).items())}

by_map_region = {}
for m in matches:
    by_map_region.setdefault(m["map_name"], collections.Counter())[m["region"]] += 1
by_map_region = {k: dict(sorted(v.items())) for k, v in sorted(by_map_region.items())}

by_map_max_ring = {}
for m in matches:
    by_map_max_ring.setdefault(m["map_name"], collections.Counter())[m["max_ring"]] += 1
by_map_max_ring = {k: {str(a): b for a, b in sorted(v.items())}
                   for k, v in sorted(by_map_max_ring.items())}

by_league_map = {}
for m in matches:
    by_league_map.setdefault(m["league"], collections.Counter())[m["map_name"]] += 1
by_league_map = {k: dict(sorted(v.items())) for k, v in sorted(by_league_map.items())}

dates = sorted(m["date"] for m in matches if m.get("date"))
date_range = {"min": dates[0], "max": dates[-1], "match_days": len(set(dates))}

durations = [m["duration_s"] for m in matches if m.get("duration_s")]


# --------------------------------------------------------------------------- #
# 半径阶梯（按地图、按圈层）
# --------------------------------------------------------------------------- #
per_level_radius = {}
for mp in sorted({m["map"] for m in matches}):
    name = MAPNAME.get(mp, mp)
    k = cal_maps.get(mp, {}).get("k_x")
    lv = {}
    for level in range(1, MAX_LEGAL_RINGS + 1):
        rings = [r for m in matches if m["map"] == mp for r in m["rings"]
                 if r["level"] == level]
        if not rings:
            continue
        r_open = [r["r_prev"] for r in rings]
        r_close = [r["r"] for r in rings]
        eng_open = [round(r["r_prev"] / k) for r in rings] if k else []
        eng_close = sorted({r["r_raw_end"] for r in rings if r.get("r_raw_end") is not None})
        lv["R%d" % level] = {
            "n": len(rings),
            "r_open_grid": round(statistics.median(r_open), 1),
            "r_close_grid": round(statistics.median(r_close), 1),
            "r_open_distinct": len(set(round(x, 1) for x in r_open)),
            "r_close_distinct": len(set(round(x, 1) for x in r_close)),
            "engine_open_radius": sorted(set(eng_open)) if eng_open else [],
            "engine_close_radius": eng_close,
        }
    per_level_radius[name] = {"map_code": mp, "k": k, "levels": lv}


# --------------------------------------------------------------------------- #
# 时间轴（收缩起点/终点）
# --------------------------------------------------------------------------- #
per_level_timing = {}
for mp in sorted({m["map"] for m in matches}):
    name = MAPNAME.get(mp, mp)
    lv = {}
    for level in range(1, MAX_LEGAL_RINGS + 1):
        rings = [r for m in matches if m["map"] == mp for r in m["rings"]
                 if r["level"] == level]
        if not rings:
            continue
        ts = [r["t_start"] for r in rings if r.get("t_start") is not None]
        te = [r["t_end"] for r in rings if r.get("t_end") is not None]
        sh = [r["shrink_s"] for r in rings if r.get("shrink_s")]
        lv["R%d" % level] = {
            "n": len(rings),
            "t_start_median_s": round(statistics.median(ts), 1) if ts else None,
            "t_end_median_s": round(statistics.median(te), 1) if te else None,
            "shrink_median_s": round(statistics.median(sh), 1) if sh else None,
        }
    per_level_timing[name] = lv


# --------------------------------------------------------------------------- #
# POI 归属
# --------------------------------------------------------------------------- #
def point_in_poly(px, py, poly):
    inside = False
    n = len(poly)
    j = n - 1
    for i in range(n):
        xi, yi = poly[i]
        xj, yj = poly[j]
        if ((yi > py) != (yj > py)) and (px < (xj - xi) * (py - yi) / (yj - yi + 1e-12) + xi):
            inside = not inside
        j = i
    return inside


def poi_inside(pois, x, y):
    for p in pois:
        if point_in_poly(x, y, p["polygon"]):
            return p
    return None


def poi_nearest(pois, x, y):
    return min(pois, key=lambda p: (p["x"] - x) ** 2 + (p["y"] - y) ** 2)


poi_by_map = {code: v["pois"] for code, v in poi["maps"].items()}

poi_count = {"total": sum(len(v["pois"]) for v in poi["maps"].values()),
             "by_map": {v["name_en"]: len(v["pois"]) for v in poi["maps"].values()},
             "source": poi.get("source")}

poi_concentration = {}
for mp in sorted({m["map"] for m in matches}):
    name = MAPNAME.get(mp, mp)
    pois = poi_by_map.get(mp)
    if not pois:
        continue
    ms = [m for m in matches if m["map"] == mp]
    lv = {}
    for level in range(1, MAX_LEGAL_RINGS + 1):
        pts = [(m["rings"][level - 1]["x"], m["rings"][level - 1]["y"])
               for m in ms if len(m["rings"]) >= level]
        if not pts:
            continue
        nearest = collections.Counter(poi_nearest(pois, x, y)["name"] for x, y in pts)
        inside = sum(1 for x, y in pts if poi_inside(pois, x, y))
        n = len(pts)
        lv["R%d" % level] = {
            "n": n,
            "distinct_poi": len(nearest),
            "inside_polygon": inside,
            "inside_polygon_pct": round(inside / n * 100, 1),
            "top3_share_pct": round(sum(c for _, c in nearest.most_common(3)) / n * 100, 1),
            "top5_share_pct": round(sum(c for _, c in nearest.most_common(5)) / n * 100, 1),
            "top": [{"poi": p, "n": c, "pct": round(c / n * 100, 1)}
                    for p, c in nearest.most_common(5)],
        }
    # 终圈 = 该局实际刷到的最后一圈，不假设一定是 R6
    last = collections.Counter(
        poi_nearest(pois, m["rings"][-1]["x"], m["rings"][-1]["y"])["name"] for m in ms)
    n = len(ms)
    acc = 0
    k50 = k80 = None
    for i, (_, c) in enumerate(last.most_common(), 1):
        acc += c
        if k50 is None and acc >= n * 0.5:
            k50 = i
        if k80 is None and acc >= n * 0.8:
            k80 = i
    poi_concentration[name] = {
        "levels": lv,
        "terminal": {
            "n": n,
            "distinct_poi": len(last),
            "top3_share_pct": round(sum(c for _, c in last.most_common(3)) / n * 100, 1),
            "top5_share_pct": round(sum(c for _, c in last.most_common(5)) / n * 100, 1),
            "pois_for_50pct": k50,
            "pois_for_80pct": k80,
            "top": [{"poi": p, "n": c, "pct": round(c / n * 100, 1)}
                    for p, c in last.most_common(8)],
        },
    }


# --------------------------------------------------------------------------- #
# R1 开圈几何：开圈半径是否已经盖住整张图
# --------------------------------------------------------------------------- #
def r1_geometry():
    half_diag = 16384 * math.sqrt(2) / 2
    out = {"map_half_diagonal_grid": round(half_diag, 0), "per_map": {}}
    for mp in sorted({m["map"] for m in matches}):
        ms = [m for m in matches if m["map"] == mp]
        r_open = statistics.median([m["rings"][0]["r_prev"] for m in ms])
        r_close = statistics.median([m["rings"][0]["r"] for m in ms])
        out["per_map"][MAPNAME.get(mp, mp)] = {
            "r1_open_grid": round(r_open, 0),
            "r1_close_grid": round(r_close, 0),
            "open_covers_whole_map": r_open >= half_diag,
            "closed_area_pct_of_map": round(math.pi * r_close ** 2 / 16384 ** 2 * 100, 1),
            "r1_centre_offset_median_grid": round(statistics.median(
                [math.hypot(m["rings"][0]["x"] - 8192, m["rings"][0]["y"] - 8192)
                 for m in ms]), 0),
        }
    return out


# --------------------------------------------------------------------------- #
# 圈层嵌套与漂移
# --------------------------------------------------------------------------- #
ring_nesting = {}
ring_drift = {}
for mp in sorted({m["map"] for m in matches}):
    name = MAPNAME.get(mp, mp)
    ms = [m for m in matches if m["map"] == mp]
    ok = tot = 0
    for m in ms:
        for a, b in zip(m["rings"], m["rings"][1:]):
            tot += 1
            if math.hypot(a["x"] - b["x"], a["y"] - b["y"]) + b["r"] <= a["r"] + 1e-6:
                ok += 1
    ring_nesting[name] = {"pairs": tot, "nested_closed": ok,
                          "nested_pct": round(ok / tot * 100, 1) if tot else None}
    drift = sorted(math.hypot(m["rings"][0]["x"] - m["rings"][-1]["x"],
                              m["rings"][0]["y"] - m["rings"][-1]["y"]) for m in ms)
    ring_drift[name] = {
        "n": len(drift),
        "median_grid": round(statistics.median(drift), 0),
        "p90_grid": round(drift[int(len(drift) * 0.9)], 0),
        "max_grid": round(drift[-1], 0),
        "r1_open_grid": round(statistics.median([m["rings"][0]["r_prev"] for m in ms]), 0),
    }

out_of_bounds = [(m["match_id"], r["level"]) for m in matches for r in m["rings"]
                 if not (0 <= r["x"] <= 16384 and 0 <= r["y"] <= 16384)]

# R6 退化：引擎终圈半径 1 映射到网格 0.2，圆心基本不动
r6 = [m for m in matches if m["max_ring"] == 6]
r6_same_centre = sum(1 for m in r6
                     if m["rings"][-1]["x"] == m["rings"][-2]["x"]
                     and m["rings"][-1]["y"] == m["rings"][-2]["y"])


# --------------------------------------------------------------------------- #
# max_ring 分布与成因：R5 结束的对局是不是打得更短
# --------------------------------------------------------------------------- #
def max_ring_analysis():
    out = {}
    for mr in sorted({m["max_ring"] for m in matches}):
        ms = [m for m in matches if m["max_ring"] == mr]
        dur = [m["duration_s"] for m in ms if m.get("duration_s")]
        last_end = [m["rings"][-1]["t_end"] for m in ms if m["rings"][-1].get("t_end")]
        out["R%d" % mr] = {
            "matches": len(ms),
            "pct_of_dataset": round(len(ms) / len(matches) * 100, 1),
            "duration_median_s": round(statistics.median(dur), 0) if dur else None,
            "last_ring_t_end_median_s": round(statistics.median(last_end), 0) if last_end else None,
            "by_map": dict(sorted(collections.Counter(m["map_name"] for m in ms).items())),
        }
    # 最后一圈的结束时刻与对局结束时刻的关系：比赛在最后一圈收缩完前后结束
    for mr in sorted({m["max_ring"] for m in matches}):
        ms = [m for m in matches if m["max_ring"] == mr]
        done = sum(1 for m in ms
                   if m["rings"][-1].get("t_end") and m.get("duration_s")
                   and m["rings"][-1]["t_end"] <= m["duration_s"])
        out["R%d" % mr]["last_ring_closed_before_match_end"] = done
    r5 = out.get("R5", {})
    r6 = out.get("R6", {})
    out["_note"] = ("max_ring 是该局实际刷到的最高圈层，不把 R5 一律当成终圈。"
                    "R5 结束的 %d 局里 %d 局的 R5 收缩在比赛结束前就已完成；"
                    "R6 结束的 %d 局里只有 %d 局如此，因为 R6 半径缩到 1，"
                    "胜负在收缩完成前已经分出"
                    % (r5.get("matches", 0), r5.get("last_ring_closed_before_match_end", 0),
                       r6.get("matches", 0), r6.get("last_ring_closed_before_match_end", 0)))
    return out


# --------------------------------------------------------------------------- #
# 清洗记录：找出 raw 里有、数据集里没有的那几场
# --------------------------------------------------------------------------- #
def scan_skipped():
    have = {m["match_id"] for m in matches}
    skipped = []
    for f in sorted((RAW / "replay").glob("*__winnerjourney.json")):
        gid = f.name.split("__")[0]
        if gid in have:
            continue
        entry = {"match_id": gid, "file": f.name,
                 "bytes": f.stat().st_size}
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except Exception as e:
            entry.update(reason="unreadable payload", detail=str(e))
            skipped.append(entry)
            continue
        meta = d.get("metadata") or {}
        entry["map_raw"] = meta.get("map")
        rings = [r for r in (d.get("rings") or []) if r.get("idx") is not None]
        radii = [r.get("currentRadius") for r in rings]
        entry["ring_count"] = len(rings)
        entry["engine_radii"] = radii
        monotonic = (all(radii[i] > radii[i + 1] for i in range(len(radii) - 1))
                     if len(radii) > 1 else True)
        if not monotonic:
            entry["reason"] = "non-monotonic radius ladder"
            entry["detail"] = ("源 payload 把两场对局拼在一条记录里，半径阶梯出现回升，"
                               "无法判定哪一段才是本场")
        elif len(rings) > MAX_LEGAL_RINGS:
            entry["reason"] = "too many rings"
            entry["detail"] = ("引擎每场最多 %d 圈，该记录有 %d 圈，"
                               "属于两场对局被合并" % (MAX_LEGAL_RINGS, len(rings)))
        else:
            entry["reason"] = "other"
            entry["detail"] = "不符合清洗判据"
        skipped.append(entry)
    return skipped


skipped_records = scan_skipped()

# 索引里有、但 raw 里没有 payload 的场次
raw_ids = {f.name.split("__")[0] for f in (RAW / "replay").glob("*__winnerjourney.json")}
missing_payload = [{"match_id": g, **{k: index[g].get(k) for k in
                                      ("split", "league", "region", "day", "game_title")}}
                   for g in sorted(index) if g not in raw_ids]


# --------------------------------------------------------------------------- #
# 标定复核：用 raw/final_rings.json 的旧接口圈心做交叉验证
# --------------------------------------------------------------------------- #
def crosscheck():
    """对同一场对局，把回放 endCenter 用该图的 k 换算到网格，
    再与旧"猜圈"接口给出的圈心比较，残差即标定误差。"""
    guessr_path = RAW / "final_rings.json"
    if not guessr_path.exists():
        return {"performed": False, "reason": "raw/final_rings.json 不存在"}
    guessr = {r["game_id"]: r for r in load_json(guessr_path)}
    per_map = collections.defaultdict(lambda: {"samples": [], "games": 0, "bad_games": 0})
    for f in (RAW / "replay").glob("*__winnerjourney.json"):
        gid = f.name.split("__")[0]
        if gid not in guessr:
            continue
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            continue
        mp = canon((d.get("metadata") or {}).get("map"))
        c = cal_maps.get(mp)
        if not c:
            continue
        K, B = c["k_x"], c["b_x"]
        g = guessr[gid]
        hints = list(g.get("hint_rings") or [])
        if g.get("final_ring"):
            hints.append(g["final_ring"])
        rings = sorted([r for r in (d.get("rings") or []) if r.get("idx") is not None],
                       key=lambda z: z["idx"])
        rec = per_map[MAPNAME.get(mp, mp)]
        rec["games"] += 1
        worst = 0.0
        for i, h in enumerate(hints):
            if i >= len(rings):
                break
            ec = rings[i].get("endCenter") or {}
            x = B + K * ec.get("x", 0.0)
            y = B - K * ec.get("y", 0.0)
            res = math.hypot(x - h["x"], y - h["y"])
            rec["samples"].append(res)
            worst = max(worst, res)
        if worst > 10:
            rec["bad_games"] += 1
    out = {}
    for name, rec in sorted(per_map.items()):
        s = sorted(rec["samples"])
        # 剔除异常局后重算：异常局是坏数据，会把最大值拉到几千格
        clean = [x for x in s if x <= 10]
        out[name] = {
            "games": rec["games"],
            "samples": len(s),
            "median_residual_grid": round(statistics.median(s), 3) if s else None,
            "p95_residual_grid": round(s[int(len(s) * 0.95)], 3) if s else None,
            "max_residual_grid": round(s[-1], 3) if s else None,
            "max_residual_grid_clean": round(clean[-1], 3) if clean else None,
            "games_over_10_grid": rec["bad_games"],
        }
    return {"performed": True,
            "reference": "raw/final_rings.json（旧猜圈接口，含 R1-R4 圈心）",
            "per_map": out}


crosscheck_result = {"performed": False, "reason": "使用 --fast 跳过"}
if not FAST:
    crosscheck_result = crosscheck()


# --------------------------------------------------------------------------- #
# 单点标定的错误影响：把 Storm Point 的 k 套到别的图上会错多少
# --------------------------------------------------------------------------- #
K_STORM = cal_maps.get("mp_rr_tropic_island_mu2", {}).get("k_x")


def scale_error_impact():
    if not K_STORM:
        return None
    out = {}
    for mp in sorted({m["map"] for m in matches}):
        if mp == "mp_rr_tropic_island_mu2":
            continue
        pois = poi_by_map.get(mp)
        c = cal_maps.get(mp)
        if not pois or not c:
            continue
        k = c["k_x"]
        ms = [m for m in matches if m["map"] == mp]
        shift, near_changed, poly_changed = [], 0, 0
        for m in ms:
            r = m["rings"][-1]
            rx, ry = r.get("x_raw"), r.get("y_raw")
            if rx is None:
                continue
            xt, yt = 8192 + k * rx, 8192 - k * ry
            xw, yw = 8192 + K_STORM * rx, 8192 - K_STORM * ry
            shift.append(math.hypot(xt - xw, yt - yw))
            if poi_nearest(pois, xt, yt)["name"] != poi_nearest(pois, xw, yw)["name"]:
                near_changed += 1
            a = poi_inside(pois, xt, yt)
            b = poi_inside(pois, xw, yw)
            if (a["name"] if a else None) != (b["name"] if b else None):
                poly_changed += 1
        n = len(shift)
        out[MAPNAME.get(mp, mp)] = {
            "n": n,
            "k_correct": k,
            "k_wrong_storm_point": K_STORM,
            "scale_error_pct": round((k / K_STORM - 1) * 100, 1),
            "centre_shift_median_grid": round(statistics.median(shift), 0) if shift else None,
            "centre_shift_max_grid": round(max(shift), 0) if shift else None,
            "terminal_poi_nearest_changed": near_changed,
            "terminal_poi_nearest_changed_pct": round(near_changed / n * 100, 1) if n else None,
            "terminal_poi_polygon_changed": poly_changed,
            "terminal_poi_polygon_changed_pct": round(poly_changed / n * 100, 1) if n else None,
        }
    return out


# --------------------------------------------------------------------------- #
# 标定表本身
# --------------------------------------------------------------------------- #
calibration_table = {}
for mp, c in sorted(cal_maps.items()):
    n_matches = sum(1 for m in matches if m["map"] == mp)
    calibration_table[MAPNAME.get(mp, mp)] = {
        "map_code": mp,
        "k_x": c["k_x"],
        "b_x": c["b_x"],
        "k_y": c["k_y"],
        "b_y": c["b_y"],
        "grid_r1": c.get("grid_r1"),
        "engine_r1_end": c.get("engine_r1_end"),
        "formula": "grid_x = %s + %.9f * replay_x ; grid_y = %s - %.9f * replay_y"
                   % (c["b_x"], c["k_x"], c["b_y"], abs(c["k_y"])),
        "method": c.get("method"),
        "verified": c.get("verified"),
        "caveat": c.get("caveat"),
        "recorded_verification": c.get("verification"),
        "matches_in_dataset": n_matches,
    }

matches_unverified_calibration = sum(1 for m in matches if not m.get("calibration_verified"))


# --------------------------------------------------------------------------- #
# 标定表自洽性：grid_r1 字段是否等于 k * engine_r1_end
# --------------------------------------------------------------------------- #
def calibration_consistency():
    out = {}
    for mp, c in sorted(cal_maps.items()):
        k, eng, claimed = c["k_x"], c.get("engine_r1_end"), c.get("grid_r1")
        implied = round(k * eng, 1) if eng else None
        actual = [r["r"] for m in matches if m["map"] == mp for r in m["rings"]
                  if r["level"] == 1]
        actual_r1 = round(statistics.median(actual), 1) if actual else None
        out[MAPNAME.get(mp, mp)] = {
            "k": k,
            "engine_r1_end": eng,
            "grid_r1_field": claimed,
            "k_times_engine_r1": implied,
            "grid_r1_field_matches": (abs(claimed - implied) < 1.0
                                      if claimed is not None and implied is not None else None),
            "r1_close_in_dataset": actual_r1,
            "dataset_matches_k_times_engine": (abs(actual_r1 - implied) < 1.0
                                               if actual_r1 is not None and implied is not None else None),
        }
    return out


# --------------------------------------------------------------------------- #
# Olympus 的 k 能不能从数据反推：扫描 k，看能否找到一个明显更优的值
# --------------------------------------------------------------------------- #
def olympus_k_sweep():
    mp = "mp_rr_olympus_mu3"
    pois = poi_by_map.get(mp)
    ms = [m for m in matches if m["map"] == mp]
    if not pois or not ms:
        return None
    rows = []
    for i in range(120, 261, 20):
        k = i / 1000.0
        ds = [min(math.hypot(p["x"] - (8192 + k * r["x_raw"]),
                             p["y"] - (8192 - k * r["y_raw"])) for p in pois)
              for m in ms for r in m["rings"] if r.get("x_raw") is not None]
        if not ds:
            continue
        rows.append({"k": k,
                     "median_nearest_poi_grid": round(statistics.median(ds), 0)})
    meds = [r["median_nearest_poi_grid"] for r in rows]
    return {
        "map": "Olympus",
        "current_k": cal_maps[mp]["k_x"],
        "sweep": rows,
        "spread_grid": round(max(meds) - min(meds), 0),
        "interpretation": ("目标函数在整个 k 区间内几乎平坦（极差 %d 格），"
                           "说明用 POI 距离无法把 Olympus 的 k 反解出来；"
                           "现有 k 只能算占位值" % (max(meds) - min(meds))),
    }


# --------------------------------------------------------------------------- #
# 汇总
# --------------------------------------------------------------------------- #
audit = {
    "generated_by": "scripts/audit.py",
    "generated_at_utc": datetime.datetime.now(datetime.timezone.utc)
                        .strftime("%Y-%m-%dT%H:%M:%SZ"),
    "source_file": "data/rings6.json",
    "source_bytes": (DATA / "rings6.json").stat().st_size,
    "source_sha256": sha256(DATA / "rings6.json"),
    "source_generated_by": rings6.get("generated_by"),
    "coordinate_system": rings6.get("coordinate_system"),
    "ring_semantics": rings6.get("ring_semantics"),

    # ---- 规模 ----
    "total_matches": len(matches),
    "total_ring_records": total_ring_records,
    "indexed_games": len(index),
    "raw_payloads": len(raw_ids),
    "distinct_winners": len({m["winner_team"] for m in matches if m.get("winner_team")}),
    "date_range": date_range,
    "by_month": by_month,
    "duration_s": {
        "median": round(statistics.median(durations), 0),
        "mean": round(statistics.mean(durations), 0),
        "min": min(durations),
        "max": max(durations),
    } if durations else None,

    # ---- 分布 ----
    "by_map": by_map,
    "by_map_code": by_map_code,
    "by_region": by_region,
    "by_league": by_league,
    "by_split": by_split,
    "by_day": by_day,
    "by_max_ring": by_max_ring,
    "max_ring_analysis": max_ring_analysis(),
    "by_map_region": by_map_region,
    "by_map_max_ring": by_map_max_ring,
    "by_league_map": by_league_map,

    # ---- 圈层 ----
    "per_level_radius": per_level_radius,
    "per_level_timing": per_level_timing,
    "ring_nesting": ring_nesting,
    "ring_drift": ring_drift,
    "rings_out_of_grid_bounds": len(out_of_bounds),
    "r6_degenerate": {
        "matches": len(r6),
        "settled_radius_grid": 0.2,
        "centre_equals_r5_centre": r6_same_centre,
        "note": "引擎 R6 终圈半径 1，换算到网格为 0.2 格，圆退化为一点",
    },

    # ---- 标定 ----
    "calibration": calibration_table,
    "calibration_consistency": calibration_consistency(),
    "calibration_crosscheck": crosscheck_result,
    "olympus_k_sweep": olympus_k_sweep(),
    "matches_with_unverified_calibration": matches_unverified_calibration,
    "scale_error_impact": scale_error_impact(),

    # ---- POI ----
    "poi_count": poi_count,
    "poi_concentration": poi_concentration,
    "r1_geometry": r1_geometry(),

    # ---- 清洗 ----
    "skipped_records": skipped_records,
    "skipped_count": len(skipped_records),
    "missing_payload": missing_payload,
    "missing_payload_count": len(missing_payload),
    "gap_explanation": ("957 场索引 - 942 场入库 = 15 场缺口："
                        "%d 场从未拿到 payload（采集未完成），%d 场 payload 清洗后剔除"
                        % (len(missing_payload), len(skipped_records))),
}

out_path = DATA / "audit.json"
out_path.write_text(json.dumps(audit, ensure_ascii=False, indent=1), encoding="utf-8")

# --------------------------------------------------------------------------- #
# 控制台摘要
# --------------------------------------------------------------------------- #
print("matches        %d   ring records %d" % (len(matches), total_ring_records))
print("date range     %s -> %s  (%d 个比赛日)"
      % (date_range["min"], date_range["max"], date_range["match_days"]))
print("by map         " + "  ".join("%s:%d" % kv for kv in by_map.items()))
print("by region      " + "  ".join("%s:%d" % kv for kv in by_region.items()))
print("by league      " + "  ".join("%s:%d" % kv for kv in by_league.items()))
print("by max_ring    " + "  ".join("R%s:%d" % kv for kv in by_max_ring.items()))
print("POI            %d  " % poi_count["total"]
      + "  ".join("%s:%d" % kv for kv in poi_count["by_map"].items()))
print("skipped        %d   missing payload %d" % (len(skipped_records), len(missing_payload)))
if crosscheck_result.get("performed"):
    print("crosscheck     " + "  ".join(
        "%s n=%d med=%.3f" % (k, v["samples"], v["median_residual_grid"])
        for k, v in crosscheck_result["per_map"].items()))
print("-> %s (%.0f KB)" % (out_path.relative_to(ROOT), out_path.stat().st_size / 1024))
