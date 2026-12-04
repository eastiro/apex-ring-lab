"""ALGS Ring Lab —— 全场 2D 战术回放导出器（多进程）。

把 raw/replay/*__winnerjourney.json 里 60 名选手的逐秒坐标，压成每场一个
gzip 二进制，外加一个总索引 app/replays/index.json。前端只读这两样东西。

产物
----
app/replays/index.json
    总索引：地图 / POI 字典、战队字典（下标即二进制里的 teamIdx）、
    每场 20 队的 (poi, 名次, 排名分)、终圈 POI、落点专精榜。
app/replays/m/<gid>.bin.gz
    gzip.compress(raw_bytes, compresslevel=9)。raw_bytes 布局：

        [0:4]        uint32 LE  headerLen
        [4:4+n]      UTF-8 JSON Header
        [4+n:]       紧凑 int16 LE 数组

    Header JSON:
        {"id","map","dur","step","div",
         "rings":[{"l","x","y","r","x0","y0","r0","ts","te"}],
         "teams":[{"id","name","raw","grp","poi","poi_zh","pl","pp",
                   "elimT","win","players":[{"name","char","dieT","nF"}]}],
         "ev":[{"t","k","x","y","ch","lbl"}]}

    teams 按 pl 升序（1..20）；帧区按 teams 顺序 → players 顺序 → 该选手
    nF 帧顺序，每帧写 (dx, dy)：
        t   = fi*1        （STEP=1，全场逐秒）
        qx  = clamp(round(grid_x/4), 0, 4096)
        dx  = qx - prev_qx（每人从 (0,0) 起一阶差分）
    解码即 cumsum。int16 足够：差分最大 4096，远小于 ±32767。

    "ev" 是吃鸡队的关键战术事件，按 t 升序、单场最多 40 条：
        k = "evac"  插撤离塔（use: Evac Tower）
          | "perk"  控圈/侦查天赋（perk: ring console / survey beacon / ...）
          | "scan"  侦查扫人技能（ability: Drone / Focus of Attention / ...）
          | "rot"   大范围转移大招（ability: Skyward Dive / Void Nexus / ...）
        x,y 为 0..16384 网格整数；ch 为选手英雄英文名；lbl 为事件原文标签。

坐标
----
grid_x = b_x + k_x*replay_x ；grid_y = b_y + k_y*replay_y（k_y 为负），
每图参数见 data/ring_calibration.json —— Olympus 的 b_y != b_x，必须分开用。

范围
----
只导出 app/data.json 里已入库的 942 场；raw/ 下多出来的 5 个文件直接跳过。

用法
----
    python scripts/export_replays.py
"""
import gzip
import json
import os
import random
import statistics
import struct
import subprocess
import sys
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

import numpy as np

sys.stdout.reconfigure(encoding="utf-8")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from map_alias import MAPNAME  # noqa: E402

STEP = 1            # 采样步长（秒）—— 1 秒 1 帧，全场逐秒回放
DIV = 4             # 量化除数：1 格 = 4 世界单位
GRID = 16384        # 网格边长
MAXQ = GRID // DIV  # 4096
DEFAULT_DUR = 1230
OUT = ROOT / "app" / "replays"
OUT_M = OUT / "m"
CAL_PATH = ROOT / "data" / "ring_calibration.json"
DATA_PATH = ROOT / "app" / "data.json"
RAW_GLOB = "*__winnerjourney.json"

# ================================================================ A1 队名归一
# 2027 札幌冠军赛 40 强分组。canon 队名逐字对齐这份名单。
GROUPS = {
    "A": ["Crazy Thieves", "ForFun Esports", "NinjasinPyjamas", "NRG", "PVISION",
          "PXX", "SLG", "Team RRQ", "Team Vision", "TOP"],
    "B": ["AG GLOBAL", "ALTERNATIVE", "Aurora", "DINOS", "ENTER FORCE.36",
          "Gen.G Citadel", "REJECT", "ShopifyRebellion", "Team WaR", "UNLIMIT"],
    "C": ["CPR", "Daylight Savings", "GaiminGladiators", "GuangZhou Wolves",
          "KINOTROPE CLUB", "S8UL", "Stallions", "Team Falcons", "Team Liquid",
          "WhiteGrimReaper"],
    "D": ["Alliance", "FFS", "Forged Wolves", "Geekay Esports", "NOEZ FOXX",
          "Relove DCG", "Sentinels", "TLN PIRATES", "VK GAMING", "ZETA DIVISION"],
}
TEAM_GROUP = {t: g for g, ts in GROUPS.items() for t in ts}
SAPPORO = set(TEAM_GROUP)

# 显式别名表：原始写法 -> canon。不做模糊匹配 / 编辑距离，只查表 + casefold 兜底。
ALIAS = {
    # 广州狼队（Forged Wolves 是另一支队，绝不合并）
    "Wolves Esports": "GuangZhou Wolves",
    # Aurora（Aura 是另一支队，不动）
    "AURORA": "Aurora",
    "Aurora Gaming": "Aurora",
    # PVISION
    "PARIVISION": "PVISION",
    "Parivision": "PVISION",
    # Team RRQ
    "Rex Regum Qeon": "Team RRQ",
    "RRQ": "Team RRQ",
    # REJECT（REJECT DIVISION 是另一支队，不抢）
    "Reject Winnity": "REJECT",
    # Gen.G Citadel（Citadel Gaming 是另一支队，不动）
    "Gen.G": "Gen.G Citadel",
    "GenG Esports": "Gen.G Citadel",
    "Gen.G Esports": "Gen.G Citadel",
    # TLN PIRATES
    "TLN Pirates": "TLN PIRATES",
    # 非 40 强，仅保持一致性
    "Virtus.pro": "Virtus Pro",
}


def _key(name):
    """折叠大小写与所有空白，仅用于兜底查表（不做任何近似匹配）。"""
    return "".join(str(name).split()).casefold()


_CFOLD = {_key(t): t for t in SAPPORO}
for _r, _c in ALIAS.items():
    _CFOLD[_key(_r)] = _c


def canon_team(raw):
    """原始 teamName -> canon 队名；未命中返回去空白的原名。"""
    if raw is None:
        return ""
    s = " ".join(str(raw).split())
    if not s:
        return ""
    if s in ALIAS:
        return ALIAS[s]
    return _CFOLD.get(_key(s), s)


# ================================================================ 排名分
def place_pts(pl):
    """ALGS 排名分：1st=12 2nd=9 3rd=7 4th=5 5th=4 6-7=3 8-10=2 11-15=1 16-20=0"""
    if not pl or pl < 1:
        return 0
    if pl == 1:
        return 12
    if pl == 2:
        return 9
    if pl == 3:
        return 7
    if pl == 4:
        return 5
    if pl == 5:
        return 4
    if pl <= 7:
        return 3
    if pl <= 10:
        return 2
    if pl <= 15:
        return 1
    return 0


# ================================================================ 几何
def point_in_poly(x, y, poly):
    """射线法（ray casting）；poly = [[x, y], ...]。不引第三方库。"""
    n = len(poly)
    if n < 3:
        return False
    inside = False
    j = n - 1
    for i in range(n):
        xi, yi = poly[i]
        xj, yj = poly[j]
        if (yi > y) != (yj > y):
            t = (y - yi) / (yj - yi)
            if x < xi + t * (xj - xi):
                inside = not inside
        j = i
    return inside


def poi_index_at(pois, x, y):
    """先做官方 polygon 内判定，未命中退化为最近 POI 中心。"""
    for i, p in enumerate(pois):
        if point_in_poly(x, y, p["polygon"]):
            return i
    best, bd = 0, None
    for i, p in enumerate(pois):
        d = (p["x"] - x) ** 2 + (p["y"] - y) ** 2
        if bd is None or d < bd:
            best, bd = i, d
    return best


# ================================================================ worker 侧
# initializer 注入；worker 内只读，不跨进程共享可变状态。
_CAL = None
_POIS = None


def _init(cal, pois):
    global _CAL, _POIS
    _CAL, _POIS = cal, pois


def _full_frames(frames):
    """只保留同时有 x/y 的帧。实测个别场次的尾帧只有 t/x/z，直接跳过。"""
    return [f for f in frames if "x" in f and "y" in f]


def _interp(frames, ts, kx, bx, ky, by):
    """把 [{t,x,y,z}] 线性插值到 ts 时间轴，返回映射后的 (gx, gy)；无数据返回 (None, None)。"""
    frames = _full_frames(frames)
    if not frames:
        return None, None
    n = len(frames)
    pt = np.fromiter((f["t"] for f in frames), dtype=np.float64, count=n)
    px = np.fromiter((f["x"] for f in frames), dtype=np.float64, count=n)
    py = np.fromiter((f["y"] for f in frames), dtype=np.float64, count=n)
    # 同一 t 可能重复（补点），保留最后一个
    keep = np.ones(n, dtype=bool)
    keep[:-1] = pt[1:] != pt[:-1]
    pt, px, py = pt[keep], px[keep], py[keep]
    return bx + kx * np.interp(ts, pt, px), by + ky * np.interp(ts, pt, py)


def _landing(frames_list, kx, bx, ky, by):
    """落点：t∈[20,65] 坐标中位数；无则 [15,100]；仍无则各人最早就位点的中位数。"""
    for lo, hi in ((20.0, 65.0), (15.0, 100.0)):
        xs, ys = [], []
        for frames in frames_list:
            for f in _full_frames(frames):
                if lo <= f["t"] <= hi:
                    xs.append(bx + kx * f["x"])
                    ys.append(by + ky * f["y"])
        if xs:
            return statistics.median(xs), statistics.median(ys)
    xs, ys = [], []
    for frames in frames_list:
        fr = _full_frames(frames)
        if fr:
            f = min(fr, key=lambda z: z["t"])
            xs.append(bx + kx * f["x"])
            ys.append(by + ky * f["y"])
    if xs:
        return statistics.median(xs), statistics.median(ys)
    return None, None


# ================================================================ A5 关键事件
# 吃鸡队的 use / perk / ability 日志 -> header 顶层 "ev"（四类战术事件）。
# 前端 app/replay.js 按下列字段名读取，严禁改名。
EV_MAX = 40                  # 单场最多保留条数，优先保 evac/perk/rot，余额给 scan
SCAN_COOL_S = 25.0           # 同名选手同类 scan 去重窗口
ROT_COOL_S = 20.0            # 同名选手同类 rot 去重窗口

# evac：item 含此串
EVAC_ITEM = "evac tower"

# perk：name + desc 命中任一即算「控圈/侦查」天赋
PERK_WORDS = ("ring console", "survey beacon", "next ring", "ringmaster",
              "controller", "recon", "beacon", "scan")
# 排除纯复活信标类 perk（与控圈/侦查无关）
PERK_DENY = ("mobile respawn beacon", "respawn beacon", "revive")

# scan：linked 命中任一即算侦查技能
SCAN_WORDS = ("surveillance drone", "drone emp", "focus of attention", "exhibit",
              "eye of the allfather", "beast of the hunt", "tracker dart",
              "stinger bolt", "echo relocation", "sniper's mark", "scan",
              "survey", "recon", "drone", "exhibit", "tracker")
# rot：只保留大范围转移类（Mobile Shield / Gravity Lift 等不算）
# 注：实测数据里没有 "Dimensional Rift" / "Jump Pad" / "Gravity Lift" 这几个字面量，
#     Wraith 的传送大招在 ALGS 日志中记作 "Ultimate (Rift Portals)"（全库 1092 条），
#     与规格里 "Dimensional Rift" 指向同一个大范围转点技能，故一并收入。
ROT_WORDS = ("skyward dive", "dimensional rift", "rift portals", "void nexus",
             "zipline gun", "phase breach", "jump pad")


def _has(text, words):
    return any(w in text for w in words)


def _ev_pos(e, frames, kx, bx, ky, by, t):
    """事件坐标 -> 0..16384 网格整数。自带 x/y 优先，否则按该选手 t 时刻插值。"""
    if e.get("x") is not None and e.get("y") is not None:
        gx = bx + kx * float(e["x"])
        gy = by + ky * float(e["y"])
        return int(round(gx)), int(round(gy))
    if not frames:
        return None
    gx, gy = _interp(frames, np.array([t], dtype=np.float64), kx, bx, ky, by)
    if gx is None:
        return None
    return int(round(float(gx[0]))), int(round(float(gy[0])))


def extract_events(events, allp, pos, kx, bx, ky, by):
    """抽 evac / perk / scan / rot 四类。只从原始 events 提取，不补造。

    返回 (ev_list, stat)。ev_list 按 t 升序，最多 EV_MAX 条。
    """
    stat = {"evac": 0, "perk": 0, "scan": 0, "rot": 0}
    cand = []                                            # (t, order, rec)
    last = {"scan": {}, "rot": {}}                       # 冷却去重：hash -> t

    for e in events:
        if not isinstance(e, dict):
            continue
        typ = e.get("type")
        t = e.get("t")
        if t is None:
            continue
        t = float(t)
        h = e.get("hash") or e.get("attHash") or e.get("vicHash")
        if not h or h not in allp:
            continue
        pl = allp[h]
        ch = pl.get("character")
        frames = pos.get(h) or []
        kind = lbl = None

        if typ == "use":
            item = str(e.get("item") or "")
            if EVAC_ITEM in item.casefold():
                kind, lbl = "evac", item.split("(")[0].strip() or item
        elif typ == "perk":
            blob = f"{e.get('name') or ''} {e.get('desc') or ''}".casefold()
            if _has(blob, PERK_DENY):
                continue
            if _has(blob, PERK_WORDS):
                kind, lbl = "perk", (e.get("name") or "").strip()
        elif typ == "ability":
            linked = str(e.get("linked") or "").casefold()
            char = str(ch or "").casefold()
            if _has(linked, ROT_WORDS):
                kind, lbl = "rot", str(e.get("linked") or "")
            elif _has(linked, SCAN_WORDS) or (
                    char == "crypto" and "drone" in linked) or (
                    char == "vantage" and "echo" in linked):
                kind, lbl = "scan", str(e.get("linked") or "")

        if kind is None:
            continue
        # 冷却去重：同名选手同类事件在窗口内只留第一条
        cool = SCAN_COOL_S if kind == "scan" else (ROT_COOL_S if kind == "rot" else 0.0)
        if cool:
            prev = last[kind].get(h)
            if prev is not None and t - prev < cool:
                continue
            last[kind][h] = t

        xy = _ev_pos(e, frames, kx, bx, ky, by, t)
        if xy is None:                                   # 无坐标：跳过，不编造
            continue
        stat[kind] += 1
        lbl = lbl.replace("Tactical (", "").replace("Ultimate (", "").rstrip(")")
        cand.append((t, len(cand), {"t": int(round(t)), "k": kind,
                                    "x": xy[0], "y": xy[1],
                                    "ch": ch, "lbl": lbl}))

    cand.sort(key=lambda z: (z[0], z[1]))
    kept = [c[2] for c in cand]
    if len(kept) > EV_MAX:
        # 优先保 evac / perk / rot，剩余配额给 scan
        pri = [r for r in kept if r["k"] != "scan"]
        scn = [r for r in kept if r["k"] == "scan"]
        room = max(EV_MAX - len(pri), 0)
        merged = sorted(pri + scn[:room], key=lambda r: (r["t"],))
        kept = merged[:EV_MAX]
    return kept, stat



def work(task):
    """解析并编码一场。task = (gid, path, match_row)。"""
    gid, path, mrow = task
    try:
        with open(path, "r", encoding="utf-8") as fh:
            d = json.load(fh)
    except Exception as e:                                     # noqa: BLE001
        return {"id": gid, "ok": False, "reason": f"bad json ({type(e).__name__})"}

    mp = mrow["map"]
    c = _CAL[mp]
    kx, bx, ky, by = c["k_x"], c["b_x"], c["k_y"], c["b_y"]
    pois = _POIS[mp]
    dur = int(round((d.get("metadata") or {}).get("durationSec") or DEFAULT_DUR))
    events = d.get("events") or []
    allp = d.get("allPlayers") or {}
    pos = d.get("positions") or {}
    # 少数场次收录不全（实测 34 场 19 队、41 场 59 人），不丢弃，按实际规模导出
    if not 1 <= len(allp) <= 60:
        return {"id": gid, "ok": False, "reason": f"{len(allp)} players (bad)"}

    # ---- 队伍 / 队员
    teams = {}
    for h, p in allp.items():
        tid = p.get("teamId")
        if tid is None or not p.get("name"):
            return {"id": gid, "ok": False, "reason": "player missing teamId/name"}
        teams.setdefault(tid, []).append((h, p))
    if not 1 <= len(teams) <= 20:
        return {"id": gid, "ok": False, "reason": f"{len(teams)} teams (bad)"}
    for v in teams.values():
        v.sort(key=lambda hp: (hp[1]["name"], hp[0]))

    # ---- 事件：队伍淘汰时间 / 选手最后一次死亡
    elim = {}
    for e in events:
        if e.get("type") == "squadEliminated":
            tid, t = e.get("teamId"), e.get("t")
            if tid is not None and t is not None:
                elim[tid] = max(elim.get(tid, 0.0), float(t))
    lastkill = {}
    for e in events:
        if e.get("type") in ("gKill", "kill"):
            h, t = e.get("vicHash"), e.get("t")
            if h and t is not None:
                lastkill[h] = max(lastkill.get(h, 0.0), float(t))
    win_tid = d.get("winnerTeamId")

    # ---- 落点 POI（每队一个）
    info = {}
    for tid, members in teams.items():
        lx, ly = _landing([pos.get(h) or [] for h, _ in members], kx, bx, ky, by)
        pi = 0 if lx is None else poi_index_at(pois, lx, ly)
        raw = members[0][1].get("teamName")
        info[tid] = {"poi": pi, "raw": raw, "name": canon_team(raw)}

    # ---- 名次：吃鸡第 1；其余按 squadEliminated 的 t 倒序；未捕获淘汰的最后
    order = []
    if win_tid in teams:
        order.append(win_tid)
    rest = [t for t in teams if t != win_tid]
    rest.sort(key=lambda t: (-elim.get(t, -1e12), t))
    order += rest
    placement = {tid: i + 1 for i, tid in enumerate(order)}

    # ---- rings：x0/y0/r0 取 raw rings[i].startCenter / currentRadius 经标定
    raw_rings = {r["idx"]: r for r in (d.get("rings") or []) if r.get("idx") is not None}
    rings_out = []
    for r in sorted(mrow.get("rings") or [], key=lambda z: z["l"]):
        rr = raw_rings.get(r["l"]) or {}
        sc = rr.get("startCenter") or {}
        if sc.get("x") is not None:
            x0 = bx + kx * sc["x"]
            y0 = by + ky * sc["y"]
        else:                                   # 退化：本圈 x/y/r
            x0, y0 = r["x"], r["y"]
        cur = rr.get("currentRadius")
        r0 = cur * abs(kx) if cur is not None else r["r"]
        rings_out.append({"l": r["l"],
                          "x": round(r["x"], 1), "y": round(r["y"], 1),
                          "r": round(r["r"], 1),
                          "x0": round(x0, 1), "y0": round(y0, 1), "r0": round(r0, 1),
                          "ts": rr.get("tStart"), "te": rr.get("tEnd")})
    if not rings_out:
        return {"id": gid, "ok": False, "reason": "no rings"}

    # ---- header + 帧区（teams 按 pl 升序）
    hteams, blocks, forms = [], [], []
    for tid in order:
        pl = placement[tid]
        ti = info[tid]
        forms.append((ti["name"], ti["raw"]))
        players, frames_nf = [], []
        for h, p in teams[tid]:
            die = lastkill.get(h)
            if die is None:
                die = elim.get(tid)
            horizon = dur if die is None else min(float(die), float(dur))
            nf = min(dur, int(horizon) + STEP) // STEP + 1
            players.append({"name": p.get("name"), "char": p.get("character"),
                            "dieT": None if die is None else int(round(die)),
                            "nF": nf})
            frames_nf.append((pos.get(h) or [], nf))
        hteams.append({"id": tid, "name": ti["name"], "raw": ti["raw"],
                       "grp": TEAM_GROUP.get(ti["name"], ""),
                       "poi": pois[ti["poi"]]["name"],
                       "poi_zh": pois[ti["poi"]]["name_zh"],
                       "pl": pl, "pp": place_pts(pl),
                       "elimT": None if tid not in elim else int(round(elim[tid])),
                       "win": tid == win_tid,
                       "players": players})
        pc = pois[ti["poi"]]
        for frames, nf in frames_nf:
            ts = np.arange(nf, dtype=np.float64) * STEP
            gx, gy = _interp(frames, ts, kx, bx, ky, by)
            if gx is None:
                # 无 position：整段钉在该队落点（首帧一跳、其后差分为 0）
                gx = np.full(nf, pc["x"], dtype=np.float64)
                gy = np.full(nf, pc["y"], dtype=np.float64)
            qx = np.clip(np.rint(gx / DIV), 0, MAXQ).astype(np.int32)
            qy = np.clip(np.rint(gy / DIV), 0, MAXQ).astype(np.int32)
            pair = np.empty((nf, 2), dtype="<i2")
            pair[:, 0] = np.diff(qx, prepend=0)
            pair[:, 1] = np.diff(qy, prepend=0)
            blocks.append(pair.tobytes())

    # ---- 吃鸡队关键事件（evac / perk / scan / rot）
    ev_list, ev_stat = extract_events(events, allp, pos, kx, bx, ky, by)

    header = {"id": gid, "map": mp, "dur": dur, "step": STEP, "div": DIV,
              "rings": rings_out, "teams": hteams, "ev": ev_list}
    hb = json.dumps(header, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    # mtime=0：gzip 头不留时间戳，否则重复运行字节不一致（幂等要求）
    blob = gzip.compress(struct.pack("<I", len(hb)) + hb + b"".join(blocks),
                         compresslevel=9, mtime=0)

    # ---- 索引记录（team 先记名字，主进程统一换下标）
    mrings = mrow.get("rings") or []
    if mrings:
        top = max(mrings, key=lambda z: z["l"])
        fp = [top["poi"], top["poi_zh"]]
    else:
        cnt = {}
        for t in hteams:
            cnt[t["poi"]] = cnt.get(t["poi"], 0) + 1
        z = next(t for t in hteams if t["poi"] == max(cnt, key=cnt.get))
        fp = [z["poi"], z["poi_zh"]]
    w = canon_team(mrow.get("winner") or "") or (d.get("winnerTeamName") or "")
    poi_idx = {p["name"]: i for i, p in enumerate(pois)}
    rec = {"id": gid, "m": mp, "d": mrow.get("date"), "s": mrow.get("split"),
           "lg": mrow.get("league"), "rg": mrow.get("region"), "dur": dur,
           "fp": fp, "w": w,
           "t": [[t["name"], poi_idx[t["poi"]], t["pl"], t["pp"]] for t in hteams]}
    spec = [(mp, mrow.get("date"), t["name"], t["poi"], t["poi_zh"], t["pp"], t["pl"])
            for t in hteams if t["grp"]]
    return {"id": gid, "ok": True, "blob": blob, "rec": rec, "spec": spec,
            "forms": forms, "ev_stat": ev_stat, "ev_n": len(ev_list)}


# ================================================================ 主流程
def write_atomic(path, data):
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "wb") as fh:
        fh.write(data)
    os.replace(tmp, path)


def load_inputs():
    data = json.loads(DATA_PATH.read_text(encoding="utf-8"))
    cal = json.loads(CAL_PATH.read_text(encoding="utf-8"))["maps"]
    pois = {}
    for mp, mv in data["maps"].items():
        pois[mp] = [{"name": p["name"], "name_zh": p["name_zh"],
                     "x": p["x"], "y": p["y"],
                     "polygon": [[q[0], q[1]] for q in p["polygon"]]}
                    for p in mv["pois"]]
    return data, cal, pois


def run_pool(tasks, cal, pois):
    jobs = min(os.cpu_count() or 4, 8)
    recs, specs, forms, skip = [], [], {}, {}
    ev_tot = {"evac": 0, "perk": 0, "scan": 0, "rot": 0}
    ev_matches = 0
    ev_per = []
    t0 = time.time()
    with ProcessPoolExecutor(max_workers=jobs, initializer=_init,
                             initargs=(cal, pois)) as ex:
        futs = [ex.submit(work, t) for t in tasks]
        done = 0
        for fut in as_completed(futs):
            try:
                r = fut.result()
            except Exception as e:                             # noqa: BLE001
                k = f"worker {type(e).__name__}"
                skip[k] = skip.get(k, 0) + 1
                continue
            if not r["ok"]:
                skip[r["reason"]] = skip.get(r["reason"], 0) + 1
                continue
            write_atomic(OUT_M / f'{r["id"]}.bin.gz', r["blob"])
            recs.append(r["rec"])
            specs.extend(r["spec"])
            for name, raw in r["forms"]:
                forms.setdefault(name, {})
                forms[name][raw] = forms[name].get(raw, 0) + 1
            for k, v in (r.get("ev_stat") or {}).items():
                ev_tot[k] += v
            if r.get("ev_n"):
                ev_matches += 1
                ev_per.append(r["ev_n"])
            done += 1
            if done % 150 == 0:
                print(f"      {done}/{len(tasks)}   {time.time() - t0:.0f}s", flush=True)
    return (recs, specs, forms, skip, time.time() - t0,
            ev_tot, ev_matches, ev_per)


def median_date(values):
    """日期字符串的中位数：偶数个时取偏下的那个（字符串不能做除法）。"""
    s = sorted(values)
    return s[(len(s) - 1) // 2] if s else ""


def build_specialists(specs, recs):
    """每图 Top12 落点专精（仅札幌 40 强）+ 广州狼队专属落点。"""
    thr = {"mp_rr_tropic_island_mu2": 9, "mp_rr_district": 9,
           "mp_rr_desertlands_hu": 6, "mp_rr_olympus_mu3": 5}
    dates = {}
    for r in recs:
        dates.setdefault(r["m"], []).append(str(r["d"] or ""))
    med = {m: median_date(ds) for m, ds in dates.items()}

    agg = {}
    for mp, date, team, poien, poizh, pp, pl in specs:
        k = (mp, team, poien)
        a = agg.get(k)
        if a is None:
            a = agg[k] = {"map": mp, "team": team, "poi_en": poien, "poi_zh": poizh,
                          "n": 0, "s1": 0, "s2": 0, "pp": 0, "pl": 0,
                          "top5": 0, "wins": 0}
        a["n"] += 1
        a["pp"] += pp
        a["pl"] += pl
        a["top5"] += 1 if pl <= 5 else 0
        a["wins"] += 1 if pl == 1 else 0
        if (date or "") <= med[mp]:
            a["s1"] += 1
        else:
            a["s2"] += 1

    specialists, wolves = {}, {}
    for mp in MAPNAME:
        rows = [a for a in agg.values() if a["map"] == mp and a["n"] >= thr[mp]]
        rows.sort(key=lambda z: (-(z["pp"] + 4 * 2.5) / (z["n"] + 4),
                                 z["team"], z["poi_en"]))
        specialists[mp] = [{
            "team": a["team"], "grp": TEAM_GROUP.get(a["team"], ""),
            "poi_en": a["poi_en"], "poi_zh": a["poi_zh"], "n": a["n"],
            "s1": a["s1"], "s2": a["s2"],
            "avg_pp": round(a["pp"] / a["n"], 2), "avg_pl": round(a["pl"] / a["n"], 2),
            "top5": a["top5"], "wins": a["wins"],
        } for a in rows[:12]]

        wr = [a for a in agg.values()
              if a["map"] == mp and a["team"] == "GuangZhou Wolves"]
        wr.sort(key=lambda z: (-z["n"], z["poi_en"]))
        wolves[mp] = [{"poi_en": a["poi_en"], "poi_zh": a["poi_zh"], "n": a["n"]}
                      for a in wr[:2]]
    return specialists, wolves


def dir_bytes(p):
    return sum(f.stat().st_size for f in p.glob("*.bin.gz"))


# ================================================================ 自检
def check_decode(recs, cal):
    """抽检 5 场：读回 .bin.gz → header + cumsum 还原 → 与原始 positions 真值比对。"""
    random.seed(20261204)
    pick = random.sample(recs, 5)
    print(f"      {'match':34s} {'帧数':>7s} {'最大格':>7s} {'中位格':>7s} "
          f"{'最大世界单位':>13s} {'中位世界单位':>13s}")
    worst, worst_w = 0.0, 0.0
    for r in pick:
        gid = r["id"]
        raw = gzip.decompress((OUT_M / f"{gid}.bin.gz").read_bytes())
        hl = struct.unpack("<I", raw[:4])[0]
        hdr = json.loads(raw[4:4 + hl].decode("utf-8"))
        want = sum(pl["nF"] for t in hdr["teams"] for pl in t["players"]) * 4
        assert len(raw) - 4 - hl == want, (gid, "payload len", len(raw) - 4 - hl, want)
        arr = np.frombuffer(raw[4 + hl:], dtype="<i2").reshape(-1, 2).astype(np.int64)
        src = json.loads((ROOT / "raw" / "replay" /
                          f"{gid}__winnerjourney.json").read_text(encoding="utf-8"))
        c = cal[hdr["map"]]
        kx, bx, ky, by = c["k_x"], c["b_x"], c["k_y"], c["b_y"]
        pos = src["positions"]
        h_by = {(p["teamId"], p["name"]): h for h, p in src["allPlayers"].items()}
        qe, we, off, nfr = [], [], 0, 0
        for team in hdr["teams"]:
            for pl in team["players"]:
                nf = pl["nF"]
                dec = np.cumsum(arr[off:off + nf], axis=0)
                off += nf
                frames = pos.get(h_by.get((team["id"], pl["name"]))) or []
                ts = np.arange(nf, dtype=np.float64) * hdr["step"]
                gx, gy = _interp(frames, ts, kx, bx, ky, by)
                if gx is None:
                    continue
                tqx = np.clip(np.rint(gx / hdr["div"]), 0, MAXQ)
                tqy = np.clip(np.rint(gy / hdr["div"]), 0, MAXQ)
                qe += [np.abs(dec[:, 0] - tqx), np.abs(dec[:, 1] - tqy)]
                we += [np.abs(dec[:, 0] * hdr["div"] - gx),
                       np.abs(dec[:, 1] * hdr["div"] - gy)]
                nfr += nf
        e = np.concatenate(qe).astype(np.float64)
        w = np.concatenate(we)
        worst = max(worst, float(e.max()))
        worst_w = max(worst_w, float(w.max()))
        print(f"      {gid} {nfr:7d} {e.max():7.0f} {np.median(e):7.1f} "
              f"{w.max():13.1f} {np.median(w):13.1f}")
    ok = worst <= 4
    print(f"      结论：5 场最大解码误差 {worst:.0f} 格 / {worst_w:.1f} 世界单位"
          f"（1 格 = {DIV} 单位）→ 误差 <= 4 格，{'达成 ✓' if ok else '未达成 ✗'}")
    return ok


def check_gitignore():
    try:
        out = subprocess.run(["git", "check-ignore", "-v", "app/replays/index.json"],
                             cwd=ROOT, capture_output=True, text=True)
        txt = (out.stdout or "").strip()
        if txt:
            print(f"      警告：app/replays/index.json 被忽略 → {txt}")
            return False
        print("      git check-ignore -v app/replays/index.json 无输出 → 未被忽略 ✓")
        return True
    except Exception as e:                                     # noqa: BLE001
        print(f"      无法运行 git（{e}）")
        return False


def check_teams(forms):
    """40/40 匹配表：canon 名、场次、命中的原始写法集合。"""
    print("      40 支札幌队匹配表（canon ← 原始写法×场次）：")
    missing = []
    for grp in ("A", "B", "C", "D"):
        for team in GROUPS[grp]:
            c = forms.get(team)
            n = sum(c.values()) if c else 0
            s = "  ".join(f"{k}×{v}" for k, v in
                          sorted((c or {}).items(), key=lambda z: (-z[1], z[0]))) or "—"
            print(f"      {'  ' if n else '!!'}{grp}  {team:22s} {n:4d} 场   {s}")
            if not n:
                missing.append(team)
    print(f"      => 40/40 支札幌队全部匹配成功：{40 - len(missing)}/40"
          + ("" if not missing else f"   未匹配：{missing}"))
    if missing:
        print(f"      告警：以下队伍 0 场，请检查别名表 -> {missing}")
    return missing


def check_events(ev_tot, ev_matches, ev_per):
    """ev 抽取自检：四类分布、抽样打印一场的完整列表并校验坐标在 0..16384。"""
    total = sum(ev_tot.values())
    print(f"      ev 四类分布：evac={ev_tot['evac']}  perk={ev_tot['perk']}  "
          f"scan={ev_tot['scan']}  rot={ev_tot['rot']}   合计 {total} 条")
    print(f"      有 ev 的对局 {ev_matches}/{len(list(OUT_M.glob('*.bin.gz')))} 场"
          + (f"，单场均值 {total / ev_matches:.1f} 条，最多 {max(ev_per)} 条"
             if ev_matches else ""))

    # 抽样：优先挑 ev 条数接近均值的场次，打印完整列表
    files = sorted(OUT_M.glob("*.bin.gz"))
    pick, pick_n = None, None
    target = (total / ev_matches) if ev_matches else 0
    for f in files[::37]:
        raw = gzip.decompress(f.read_bytes())
        hl = struct.unpack("<I", raw[:4])[0]
        hdr = json.loads(raw[4:4 + hl].decode("utf-8"))
        ev = hdr.get("ev") or []
        if ev and (pick is None or abs(len(ev) - target) < abs(pick_n - target)):
            pick, pick_n = (hdr, ev), len(ev)
    if pick:
        hdr, ev = pick
        print(f"      抽样 {hdr['id']}（{hdr['map']}，ev {len(ev)} 条）：")
        for r in ev:
            print(f"        t={r['t']:5d}  {r['k']:5s}  ({r['x']:5d},{r['y']:5d})  "
                  f"{str(r['ch']):22s}  {r['lbl']}")
        bad = [r for r in ev if not (0 <= r["x"] <= GRID and 0 <= r["y"] <= GRID)]
        print(f"      坐标越界（应全在 0..{GRID}）：{len(bad)} 条"
              + ("  ✓" if not bad else f"  ✗ {bad[:3]}"))
        keys = {k for r in ev for k in r}
        if keys != {"t", "k", "x", "y", "ch", "lbl"}:
            print(f"      告警：字段集合异常 {sorted(keys)}")
    return True


def cleanup():
    for p in ROOT.glob("scripts/_tmp_proto.py"):
        try:
            p.unlink()
        except OSError:
            pass


def main():
    t0 = time.time()
    data, cal, pois = load_inputs()
    known = {m["id"]: m for m in data["matches"]}
    files = sorted((ROOT / "raw" / "replay").glob(RAW_GLOB))
    tasks, extra, unusable = [], [], []
    for f in files:
        gid = f.name.split("__")[0]
        mrow = known.get(gid)
        if mrow is None:                         # raw 里多出来的 5 个，明确排除
            extra.append(gid)
            continue
        mp = mrow["map"]
        if mp not in pois or mp not in cal:
            unusable.append((gid, mp))
            continue
        tasks.append((gid, str(f), {
            "map": mp, "date": mrow.get("date"), "split": mrow.get("split"),
            "league": mrow.get("league"), "region": mrow.get("region"),
            "winner": mrow.get("winner"), "rings": mrow.get("rings") or [],
        }))

    OUT_M.mkdir(parents=True, exist_ok=True)
    for old in OUT_M.glob("*.bin.gz"):           # 幂等：旧产物先清
        old.unlink()
    print(f"[1/6] raw 文件 {len(files)} 个 → 已入库可导出 {len(tasks)} 场；"
          f"排除未入库 {len(extra)} 个：{extra}"
          + (f"；无标定/POI 跳过 {unusable}" if unusable else ""), flush=True)

    recs, specs, forms, skip, secs, ev_tot, ev_matches, ev_per = \
        run_pool(tasks, cal, pois)
    print(f"[2/6] 导出 {len(recs)} 场，跳过 {sum(skip.values())} 场"
          + (f"：{skip}" if skip else "（无跳过）") + f"   解析+编码用时 {secs:.1f}s")

    if len(recs) != len(tasks) or skip:
        print(f"      警告：期望 {len(tasks)} 场，实得 {len(recs)} 场")

    # ---- teamIdx：按 canon 队名 sorted()，下标即 t 第一项
    names = sorted({t[0] for r in recs for t in r["t"]})
    tidx = {n: i for i, n in enumerate(names)}
    for r in recs:
        r["t"] = [[tidx[t[0]], t[1], t[2], t[3]] for t in r["t"]]
        r["t"].sort(key=lambda z: (z[2], z[0]))
    recs.sort(key=lambda z: (z["d"] or "", z["id"]))

    specialists, wolves = build_specialists(specs, recs)
    print(f"[3/6] specialists 条数：" + "  ".join(
        f"{m}={len(v)}" for m, v in specialists.items())
        + "   |   wolves_pois：" + "  ".join(f"{m}={len(v)}" for m, v in wolves.items()))

    index = {
        "generated_by": "scripts/export_replays.py",
        "version": 1, "step_s": STEP, "grid_div": DIV,
        "match_count": len(recs),
        "teams": names,
        "team_groups": {t: TEAM_GROUP[t] for t in names if t in TEAM_GROUP},
        "pois": {mp: [[p["name"], p["name_zh"]] for p in lst] for mp, lst in pois.items()},
        "specialists": specialists,
        "wolves_pois": wolves,
        "matches": recs,
    }
    blob = json.dumps(index, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    idx_path = OUT / "index.json"
    tmp = idx_path.with_suffix(".json.tmp")
    with open(tmp, "wb") as fh:
        fh.write(blob)
    os.replace(tmp, idx_path)

    mb_i = idx_path.stat().st_size / 1e6
    mb_m = dir_bytes(OUT_M) / 1e6
    print(f"[4/6] 体积：index.json {mb_i:.2f} MB  +  m/ {mb_m:.2f} MB "
          f"（{len(list(OUT_M.glob('*.bin.gz')))} 个文件）= 合计 {mb_i + mb_m:.2f} MB"
          f"   总耗时 {time.time() - t0:.1f}s")

    print("[5/6] 抽检 5 场解码误差：")
    check_decode(recs, cal)
    print("[6/6] 其它检查：")
    check_gitignore()
    missing = check_teams(forms)
    check_events(ev_tot, ev_matches, ev_per)
    cleanup()

    print(f"\n==== 汇总 ====")
    print(f"导出 {len(recs)} 场 / 期望 {len(tasks)} 场 / raw {len(files)} 个文件"
          f"（排除未入库 {len(extra)}）")
    print(f"index.json {mb_i:.2f} MB + m/ {mb_m:.2f} MB = {mb_i + mb_m:.2f} MB")
    print(f"40 强匹配 {40 - len(missing)}/40" + (f"，缺 {missing}" if missing else ""))
    print(f"specialists " + " ".join(f"{m}:{len(v)}" for m, v in specialists.items()))
    return 0 if (not missing and len(recs) == 942) else 1


if __name__ == "__main__":
    sys.exit(main())
