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
         "teams":[{"id","name","raw","grp","tag","poi","poi_zh","pl","pp",
                   "elimT","win",
                   "players":[{"name","char","dieT","nF","tiers"}]}]}

    teams 按 pl 升序（1..20）；帧区按 teams 顺序 → players 顺序 → 该选手
    nF 帧顺序，每帧写 (dx, dy)：
        t   = fi*1        （STEP=1，全场逐秒）
        qx  = clamp(round(grid_x/4), 0, 4096)
        dx  = qx - prev_qx（每人从 (0,0) 起一阶差分）
    解码即 cumsum。int16 足够：差分最大 4096，远小于 ±32767。

    "tag" 是队伍官方队标（2–4 位），来自选手 in-game name 的真实前缀统计
    （WOL_QQ / FLCN_Zero / ALL_Hakis / E36_Ily ...）加人工核验，见 TEAM_TAG。

    "tiers" 只出现在吃鸡队选手身上，是真实护甲进化时间轴：
        [[t, lv], ...]   t = 整数秒，lv = 1 蓝甲 / 2 紫甲 / 3 红甲
    按 t 升序、同一等级保留最早到达时间；空数组表示有监控且全程白甲。
    非吃鸡队没有 tier 日志，因此不写该字段（前端据此不显示护甲标）。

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
import collections
import os
import random
import re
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


# ================================================================ A1b 队标 Tag
# 官方队标（2–4 位）。第一手证据是选手 in-game name 的真实前缀
# （WOL_QQ / FLCN_Zero / ALL_Hakis / E36_Ily / VKG_Kasssa ...），
# 下表是对 40 强 + 主力职业队人工核验后的定稿；其余队伍由前缀投票自动推导。
TEAM_TAG = {
    # ---- 40 强（A 组）
    "Crazy Thieves": "CRT",        # CRT_Phony / CRT_Koy（曾用 100T）
    "ForFun Esports": "FFUN",      # FFUN_*
    "NinjasinPyjamas": "NIP",      # NIP_*
    "NRG": "NRG",
    "PVISION": "PV",               # PV_*
    "PXX": "PXX",
    "SLG": "SLG",
    "Team RRQ": "RRQ",             # RRQ_*
    "Team Vision": "VSN",          # VSN_*
    "TOP": "TOP",                  # 无前缀，官方名即 TOP
    # ---- 40 强（B 组）
    "AG GLOBAL": "AG",             # AG_*
    "ALTERNATIVE": "ALT",          # ALT_*
    "Aurora": "AUR",               # AUR_* / AURA_*（同队两种写法，取短形式）
    "DINOS": "DINO",               # DINO_*
    "ENTER FORCE.36": "E36",       # E36_*
    "Gen.G Citadel": "GEN",        # GEN_*（官方 Gen.G 惯用 GEN）
    "REJECT": "RC",                # RC_*
    "ShopifyRebellion": "SR",      # SR_*
    "Team WaR": "WaR",             # 特例：官方大小写保留
    "UNLIMIT": "UNL",              # UNL_*
    # ---- 40 强（C 组）
    "CPR": "CPR",                  # 无前缀，官方名即 CPR
    "Daylight Savings": "DS",      # 无前缀，官方惯用 DS
    "GaiminGladiators": "GG",      # GG_*
    "GuangZhou Wolves": "WOL",     # WOL_*
    "KINOTROPE CLUB": "KNC",       # KNC_*（900 票，强证据）
    "S8UL": "S8UL",                # 特例：官方写法保留
    "Stallions": "STL",            # 无稳定前缀（JDG_ 属 JD GAMING，不抢）
    "Team Falcons": "FLCN",        # FLCN_*
    "Team Liquid": "TL",           # TL_*
    "WhiteGrimReaper": "WGR",      # WGR_*
    # ---- 40 强（D 组）
    "Alliance": "ALL",             # ALL_*
    "FFS": "FFS",                  # 无前缀，官方名即 FFS
    "Forged Wolves": "FWG",        # FWG_*（402 票）
    "Geekay Esports": "GK",        # GK_*
    "NOEZ FOXX": "NFX",            # NFX_*
    "Relove DCG": "DCG",           # DCG_*
    "Sentinels": "SEN",            # SEN_*
    "TLN PIRATES": "TLNP",         # TLNP_*
    "VK GAMING": "VKG",            # VKG_*
    "ZETA DIVISION": "ZETA",       # ZETA_*
    # ---- 其它主力职业队（前缀强证据）
    "Nice Guys": "NICE",
    "ZIPLINE MAFIA": "ZIP",
    "TIE": "TIE",
    "LawsonTicketXone": "LTX",
    "KINOTROPE gaming": "KN",
    "TitanEsportsClub": "TEC",
    "Dogred": "DOG",
    "BLACK Sheeps": "BS",
    "JD GAMING": "JDG",
    "FENNEL": "FL",
    "REIGNITE": "RIG",
    "SYRALE": "SRL",
    "Meteor": "MTR",
    "World Wide": "WRLD",
    "XECT": "XECT",
    "TEAM ECLIPSE": "ECL",
    "Pixel Lumina": "PXL",
    "RRX": "RRX",
    "Take Flyte": "TF",
    "RED Rams": "RR",
    "2c1m": "2C1M",
    "7VEN": "7VEN",
    "AELIX": "ALX",
    "Autobotz eSports": "ABZ",
    "Bacalhau": "RST",
    "BRAINROTTING": "DV",
    "BRAND NEW DAY": "TIR",
    "TuBoShu": "TBUU",
    "RENDANG": "TYG",
    "HAVOC": "HAVOC",
    "Kirisame": "KRS",
    "Kirisame Havoc": "KSH",
    "TEC Black": "TECB",
    "SaWeiQi": "SWQ",              # SWQ_*（320 票，强证据）
    "MaMa Clubs": "MAMA",          # MAMA_*（102 票）
    "black hole": "BJJS",          # 无 BH 前缀；选手用 BJJS_ 前缀
    "Buckle Boys": "99",
    "Inside The Ring": "QUID",
    "BANDITS": "BND",              # 无稳定前缀（ELITE 是选手名），用队名派生
}

# 前缀投票的最低票数（低于此值改用队名派生，避免单场噪声）
TAG_MIN_VOTES = 6
# 非队标的常见前缀：直播平台标记 / 泛用缩写 / 赞助商，不能当队标
TAG_STOP = {
    "TTV", "TEN", "LIVE", "TV", "YT", "YTB", "KICK",          # 直播平台
    "THE", "TEAM", "CLAN", "ESPORTS", "GG", "EZ", "PRO",       # 泛用词
    "LFT", "LFG", "SUB", "MOM", "DAD", "AFK", "DC",            # 状态/口头语
    "NIP", "SR", "TL", "GG", "RC", "GK", "AG", "TL",           # 已被强队占用，弱队不得抢
}


def derive_tag_from_name(name):
    """无前缀证据时的兜底：取队名各词首字母，2–4 位大写。"""
    words = [w for w in str(name).replace("-", " ").replace(".", " ").split() if w]
    if not words:
        return "?"
    letters = "".join(w[0] for w in words).upper()
    letters = "".join(ch for ch in letters if ch.isalnum())
    if len(letters) >= 2:
        return letters[:4]
    # 单词队名：取前 3 个字母数字
    core = "".join(ch for ch in words[0].upper() if ch.isalnum())
    return (core[:3] or "?")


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


def extract_evacs(events, pos, pos_of, win_tid, win_hashes, kx, bx, ky, by):
    """抽吃鸡队起伞（Evac Tower）坐标，并用 Z 轴高度抬升判断是否真的坐伞起飞。

    返回 [{"t": 492, "x": 8420, "y": 6120, "p": 0, "rode": 2}, ...]（按 t 升序）：
      - p: 放伞选手在吃鸡队 players 中的下标（0/1/2）
      - rode: 放伞后 2~40 秒内 Z 轴拉升 >= 900 单位的吃鸡队队员人数（0=未坐，1..3=坐飞人数）
    """
    if not win_hashes:
        return []
    raw_evacs = []
    for e in events:
        if not isinstance(e, dict) or e.get("type") != "use":
            continue
        if "evac" not in str(e.get("item") or "").lower():
            continue
        h, t = e.get("hash"), e.get("t")
        if h not in win_hashes or t is None:
            continue
        raw_evacs.append((float(t), h))
    if not raw_evacs:
        return []

    raw_evacs.sort(key=lambda z: z[0])
    out = []
    for t0, h0 in raw_evacs:
        if out and abs(t0 - out[-1]["t"]) <= 3.0:
            continue
        gx, gy = _interp(pos.get(h0) or [], np.array([t0], dtype=np.float64), kx, bx, ky, by)
        if gx is None:
            continue
        x = int(max(0, min(16384, round(float(gx[0])))))
        y = int(max(0, min(16384, round(float(gy[0])))))
        loc = pos_of.get(h0)
        p_idx = loc[1] if (loc and loc[0] == win_tid) else 0

        # 检查吃鸡队 3 人中谁在 [t0+2, t0+40] 内有明显升空（Δz >= 900）
        rode = 0
        for wh in win_hashes:
            pts = [pt for pt in (pos.get(wh) or []) if "z" in pt and "t" in pt]
            if not pts:
                continue
            base = [pt["z"] for pt in pts if t0 - 6.0 <= pt["t"] <= t0 + 2.0]
            if not base:
                bef = [pt["z"] for pt in pts if pt["t"] <= t0 + 2.0]
                if bef:
                    base = [bef[-1]]
            after = [pt["z"] for pt in pts if t0 + 2.0 <= pt["t"] <= t0 + 40.0]
            if base and after and (max(after) - (sum(base) / len(base))) >= 900.0:
                rode += 1
        out.append({"t": int(round(t0)), "x": x, "y": y, "p": p_idx, "rode": rode})
    return out


# ================================================================ worker 侧
# initializer 注入；worker 内只读，不跨进程共享可变状态。
_CAL = None
_POIS = None


def _init(cal, pois, tags):
    global _CAL, _POIS, _TAGS
    _CAL, _POIS, _TAGS = cal, pois, tags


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


# ================================================================ A5 护甲进化
# 吃鸡队 3 名选手的 tier 事件 -> header.teams[i].players[j]["tiers"]
# 格式 [[t, lv], ...]：t 为整数秒、lv 为 1(蓝甲)/2(紫甲)/3(红甲)，按 t 升序去重。
# 前端 app/replay.js 按此契约读取；非吃鸡队选手一律不写该字段（无监控数据）。
def extract_tiers(events, team_hashes):
    """只抽指定队伍（吃鸡队）选手的 tier 事件。

    返回 {hash: [[t, lv], ...]}。同一 lv 保留最早到达时间；按 t 升序。
    若该队选手整局没有 tier 事件，返回空列表（表示有监控、全程白甲）。
    """
    raw = {}
    for e in events:
        if not isinstance(e, dict) or e.get("type") != "tier":
            continue
        h, t, lv = e.get("hash"), e.get("t"), e.get("level")
        if h not in team_hashes or t is None or lv is None:
            continue
        try:
            lv = int(lv)
        except (TypeError, ValueError):
            continue
        if lv not in (1, 2, 3):            # 只收蓝/紫/红三档
            continue
        raw.setdefault(h, []).append((float(t), lv))

    out = {}
    for h in team_hashes:
        rows = sorted(raw.get(h) or [], key=lambda z: (z[0], z[1]))
        first = {}
        for t, lv in rows:
            if lv not in first:            # 同一 lv 保留最早到达时间
                first[lv] = t
        out[h] = [[int(round(t)), lv] for lv, t in sorted(first.items(), key=lambda z: (z[1], z[0]))]
    return out


# ================================================================ A5b 战斗播报
# 精简 killfeed -> header["kf"]，按 t 升序。短 key 是为了省体积，不加任何多余字段：
#     t  整数秒；k  事件类型；at/ap 攻击方 teamId / players 下标；vt/vp 受害方同构
# 五类：
#     down  吃鸡队参与的击倒        at/ap 可缺省（毒死/摔死无 attHash）
#     kill  吃鸡队参与的击杀        at/ap 可缺省
#     rev   吃鸡队内部拉人          byHash -> at/ap，revHash -> vt/vp
#     die   非吃鸡队队员阵亡        gKill，只有 vt/vp
#     resp  队员复活                gRespawn，只有 vt/vp
# 去重约定：吃鸡队的阵亡/被拉只走 kill/revive（下面 gKill/gRevive 分支显式排除
# win_tid），因此同队事件不会重复收一遍；另外再用 (t,k,at,ap,vt,vp) 元组兜底去重。
KF_KINDS = ("down", "kill", "rev", "die", "resp")


def extract_killfeed(events, pos_of, win_tid):
    """从原始事件抽精简战斗播报。

    pos_of: hash -> (teamId, players 下标)。teams[tid] 已按 (name, hash) 排好序，
    下标与 header.teams[i].players[] 完全一致，无需按 order（吃鸡队第一）重排。
    """
    kf = []
    seen = set()

    def push(ti, kind, a, v):
        # a / v 为 (teamId, idx) 或 None。受害者查不到就整条丢弃（没有受害者没意义）；
        # 攻击者查不到（毒死/摔死）只省略 at/ap，事件照收。
        if v is None:
            return
        key = (ti, kind, None if a is None else a[0], None if a is None else a[1], v[0], v[1])
        if key in seen:
            return
        seen.add(key)
        e = {"t": ti, "k": kind}
        if a is not None:
            e["at"], e["ap"] = a[0], a[1]
        e["vt"], e["vp"] = v[0], v[1]
        kf.append(e)

    for e in events:
        if not isinstance(e, dict):
            continue
        ty = e.get("type")
        if ty not in ("down", "kill", "revive", "gKill", "gRevive", "gRespawn"):
            continue
        t = e.get("t")
        if t is None:
            continue
        try:
            ti = int(round(float(t)))
        except (TypeError, ValueError):
            continue

        if ty in ("down", "kill"):
            att, vic = e.get("attTeam"), e.get("vicTeam")
            if att != win_tid and vic != win_tid:      # 只留吃鸡队参与的战斗
                continue
            push(ti, "down" if ty == "down" else "kill",
                 pos_of.get(e.get("attHash")), pos_of.get(e.get("vicHash")))
        elif ty == "revive":
            a = pos_of.get(e.get("byHash"))
            v = pos_of.get(e.get("revHash"))
            if not ((a is not None and a[0] == win_tid)
                    or (v is not None and v[0] == win_tid)):
                continue
            push(ti, "rev", a, v)
        elif ty == "gKill":
            v = pos_of.get(e.get("vicHash"))
            if v is None or v[0] == win_tid:
                continue                               # 吃鸡队阵亡已由 kill 收，不重复
            push(ti, "die", None, v)
        elif ty == "gRevive":
            v = pos_of.get(e.get("hash"))
            if v is None or v[0] == win_tid:
                continue                               # 吃鸡队被拉已由 revive 收，不重复
            push(ti, "rev", None, v)
        else:                                          # gRespawn：不按队伍过滤
            push(ti, "resp", None, pos_of.get(e.get("hash")))

    kf.sort(key=lambda x: (x["t"], x["k"], x.get("at", -1), x.get("ap", -1),
                           x["vt"], x["vp"]))
    return kf


# ================================================================ A6 裁判暂停
# ALGS 线下赛的 Admin Pause：暂停期间 LiveAPI 墙钟仍在走，但全场 60 人都定格不动。
# 判定特征非常干净——把「全场所有选手」在 t>=40 之后出现过的时间戳并成一个集合，
# 正常比赛逐秒都有帧，相邻时间戳差值只可能是 1；一旦出现 >= 25 秒的空洞，
# 就是一次裁判暂停。全库实测：942 场里精准命中 13 场 / 15 段，
# 区间跨度 88s–557s，零误报（最小的 88s 也远大于任何正常掉帧）。
PAUSE_MIN_GAP = 25      # 秒；相邻时间戳差值达到此值即判为暂停
PAUSE_T0 = 40           # 秒；跳伞阶段个别选手还没落点数据，从 40s 起算


def extract_pauses(positions, min_gap=PAUSE_MIN_GAP):
    """从 positions 里检出裁判暂停区间。

    positions: {hash: [{"t":16,"x":..,"y":..,"z":..}, ...]}
    返回 [[t0, t1], ...]，按时间升序；无暂停返回 []。

    这里刻意只看「时间戳有没有空洞」，不看坐标是否不变——60 人同时定格虽然
    也会让坐标不变，但坐标复用、数据清洗都可能制造假静止；而时间戳空洞是硬证据。
    """
    ts = set()
    for frames in positions.values():
        for fr in frames or []:
            t = fr.get("t")
            if t is None:
                continue
            t = int(t)
            if t >= PAUSE_T0:
                ts.add(t)
    ordered = sorted(ts)
    out = []
    for t0, t1 in zip(ordered, ordered[1:]):
        if t1 - t0 >= min_gap:
            out.append([t0, t1])
    return out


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

    # ---- 裁判暂停：全场 60 人的时间戳出现 >=25s 空洞即为一次 Admin Pause
    pauses = extract_pauses(pos)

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
    # hash -> (teamId, players 下标)。teams[tid] 已排序，下标即 players[] 下标，
    # 与 header.teams[i].players[] 天然对齐（不需要按 order 重排）。
    pos_of = {}
    for tid_, members in teams.items():
        for i, (h, _p) in enumerate(members):
            pos_of[h] = (tid_, i)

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
    # 护甲进化：只有吃鸡队有完整 tier 日志，非吃鸡队不写该字段
    win_hashes = {h for h, _ in teams.get(win_tid, [])}
    tiers_map = extract_tiers(events, win_hashes) if win_tid in teams else {}
    kf = extract_killfeed(events, pos_of, win_tid)
    evacs = extract_evacs(events, pos, pos_of, win_tid, win_hashes, kx, bx, ky, by)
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
            rec = {"name": p.get("name"), "char": p.get("character"),
                   "dieT": None if die is None else int(round(die)),
                   "nF": nf}
            if h in win_hashes:                  # 吃鸡队：写 tiers（可能为空 = 全程白甲）
                rec["tiers"] = tiers_map.get(h, [])
            players.append(rec)
            frames_nf.append((pos.get(h) or [], nf))
        hteams.append({"id": tid, "name": ti["name"], "raw": ti["raw"],
                       "grp": TEAM_GROUP.get(ti["name"], ""),
                       "tag": _TAGS.get(ti["name"]) or derive_tag_from_name(ti["name"]),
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

    header = {"id": gid, "map": mp, "dur": dur, "step": STEP, "div": DIV,
              "rings": rings_out, "teams": hteams, "kf": kf, "evacs": evacs}
    # 只有真的发生过裁判暂停才写这个字段，其余场次保持体积零增长
    if pauses:
        header["pauses"] = pauses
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
    n_tier_players = sum(1 for t in hteams if t["win"]
                         for pl2 in t["players"] if "tiers" in pl2)
    n_tier_with = sum(1 for t in hteams if t["win"]
                      for pl2 in t["players"] if pl2.get("tiers"))
    n_tier_ev = sum(len(pl2.get("tiers") or [])
                    for t in hteams if t["win"] for pl2 in t["players"])
    kf_cnt = {k: 0 for k in KF_KINDS}
    for e in kf:
        kf_cnt[e["k"]] = kf_cnt.get(e["k"], 0) + 1
    return {"id": gid, "ok": True, "blob": blob, "rec": rec, "spec": spec,
            "forms": forms,
            "tier_stat": {"players": n_tier_players, "with": n_tier_with,
                          "ev": n_tier_ev},
            "kf_stat": {"n": len(kf), "max": len(kf), "cnt": kf_cnt},
            "pauses": pauses}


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


def run_pool(tasks, cal, pois, tags):
    jobs = min(os.cpu_count() or 4, 8)
    recs, specs, forms, skip = [], [], {}, {}
    tier_stat = {"players": 0, "with": 0, "ev": 0}
    kf_stat = {"n": 0, "max": 0, "matches": 0, "cnt": {k: 0 for k in KF_KINDS}}
    pause_stat = {"matches": 0, "segments": 0, "detail": []}
    t0 = time.time()
    with ProcessPoolExecutor(max_workers=jobs, initializer=_init,
                             initargs=(cal, pois, tags)) as ex:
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
            ts = r.get("tier_stat") or {}
            tier_stat["players"] += ts.get("players", 0)
            tier_stat["with"] += ts.get("with", 0)
            tier_stat["ev"] += ts.get("ev", 0)
            ks = r.get("kf_stat") or {}
            kf_stat["n"] += ks.get("n", 0)
            kf_stat["max"] = max(kf_stat["max"], ks.get("max", 0))
            kf_stat["matches"] += 1
            for kk, vv in (ks.get("cnt") or {}).items():
                kf_stat["cnt"][kk] = kf_stat["cnt"].get(kk, 0) + vv
            pz = r.get("pauses") or []
            if pz:
                pause_stat["matches"] += 1
                pause_stat["segments"] += len(pz)
                pause_stat["detail"].append((r["id"], pz))
            done += 1
            if done % 150 == 0:
                print(f"      {done}/{len(tasks)}   {time.time() - t0:.0f}s", flush=True)
    return (recs, specs, forms, skip, time.time() - t0,
            tier_stat, kf_stat, pause_stat)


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


def check_tiers(st):
    """护甲进化自检：吃鸡队 3 人 tiers 升序、非吃鸡队无该字段、抽样打印。"""
    print(f"      吃鸡队带 tiers 字段的选手 {st['players']} 人"
          f"（其中整局有升级 {st['with']} 人，共 {st['ev']} 条 tier 事件）")

    files = sorted(OUT_M.glob("*.bin.gz"))
    shown = 0
    bad_order = bad_field = bad_nonwin = 0
    for f in files:
        raw = gzip.decompress(f.read_bytes())
        hl = struct.unpack("<I", raw[:4])[0]
        hdr = json.loads(raw[4:4 + hl].decode("utf-8"))
        for team in hdr["teams"]:
            for pl in team["players"]:
                if team.get("win"):
                    if "tiers" not in pl:
                        bad_field += 1
                        continue
                    ts = pl["tiers"]
                    if [x[0] for x in ts] != sorted(x[0] for x in ts):
                        bad_order += 1
                    lv = [x[1] for x in ts]
                    if lv != sorted(lv):
                        bad_order += 1
                else:
                    if "tiers" in pl:
                        bad_nonwin += 1
        if shown < 3 and any(t.get("win") for t in hdr["teams"]):
            win = next(t for t in hdr["teams"] if t.get("win"))
            print(f"      抽样 {hdr['id']}  吃鸡队 {win['name']}:")
            for pl in win["players"]:
                print(f"        {str(pl['name'])[:24]:24s} {str(pl['char']):14s} "
                      f"tiers={pl.get('tiers')}")
            shown += 1
    print(f"      吃鸡队缺 tiers 字段 {bad_field} 处；非吃鸡队误带 tiers {bad_nonwin} 处；"
          f"时序/等级非升序 {bad_order} 处")
    return not (bad_field or bad_nonwin or bad_order)


def check_killfeed(st):
    """战斗播报自检：形状 + 升序 + 下标越界 + 抽 3 场读 raw 做真值反查。"""
    kinds = set(KF_KINDS)
    files = sorted(OUT_M.glob("*.bin.gz"))
    bad_field = bad_order = bad_kind = bad_team = bad_idx = 0
    n_match = n_ev = 0
    per, gids = [], []

    for f in files:
        raw = gzip.decompress(f.read_bytes())
        hl = struct.unpack("<I", raw[:4])[0]
        hdr = json.loads(raw[4:4 + hl].decode("utf-8"))
        kf = hdr.get("kf")
        n_match += 1
        if not isinstance(kf, list):
            bad_field += 1
            continue
        gids.append(hdr["id"])
        n_ev += len(kf)
        per.append(len(kf))
        team_by_id = {t["id"]: t for t in hdr["teams"]}
        prev = None
        for e in kf:
            t = e.get("t")
            if prev is not None and t < prev:
                bad_order += 1
            prev = t
            if e.get("k") not in kinds:
                bad_kind += 1
            for tk, pk in (("at", "ap"), ("vt", "vp")):
                if tk not in e:
                    continue
                tm = team_by_id.get(e[tk])
                if tm is None:
                    bad_team += 1
                elif not 0 <= e.get(pk, -1) < len(tm["players"]):
                    bad_idx += 1

    avg = n_ev / n_match if n_match else 0.0
    print(f"      kf 覆盖 {n_match} 场；事件 {n_ev} 条"
          f"（{n_ev} / {n_match} = 单场平均 {avg:.1f} 条，单场最多 {max(per) if per else 0} 条）")
    print("      分类：" + "  ".join(f"{k}={st['cnt'].get(k, 0)}" for k in KF_KINDS))
    print(f"      缺 kf/非 list {bad_field} 场；t 逆序 {bad_order} 处；未知 k {bad_kind} 处；"
          f"teamId 查不到 {bad_team} 处；下标越界 {bad_idx} 处")

    # ---- 抽检 3 场：读 raw json 真值，用下标反查还原选手名比对
    random.seed(20261205)
    pick = random.sample(gids, min(3, len(gids))) if gids else []
    bad_truth = checked = 0
    for gid in pick:
        raw = gzip.decompress((OUT_M / f"{gid}.bin.gz").read_bytes())
        hl = struct.unpack("<I", raw[:4])[0]
        hdr = json.loads(raw[4:4 + hl].decode("utf-8"))
        src = json.loads((ROOT / "raw" / "replay" /
                          f"{gid}__winnerjourney.json").read_text(encoding="utf-8"))
        nm = {h: (p.get("name") or "") for h, p in (src.get("allPlayers") or {}).items()}
        evs = []
        for e in src.get("events") or []:
            if not isinstance(e, dict) or e.get("t") is None:
                continue
            evs.append((int(round(float(e["t"]))), e))
        team_by_id = {t["id"]: t for t in hdr["teams"]}
        kf = hdr.get("kf") or []

        def name_of(tk, pk):
            return team_by_id[tk]["players"][pk]["name"]

        for e in kf:
            cand = [x for (tt, x) in evs if tt == e["t"]]
            vname = name_of(e["vt"], e["vp"])
            aname = name_of(e["at"], e["ap"]) if "at" in e else None
            k, ok = e["k"], False
            for x in cand:
                ty = x.get("type")
                if k in ("down", "kill"):
                    if ty != k or nm.get(x.get("vicHash")) != vname:
                        continue
                    if aname is None or nm.get(x.get("attHash")) == aname:
                        ok = True
                        break
                elif k == "rev" and aname is not None:
                    if ty == "revive" and nm.get(x.get("byHash")) == aname \
                            and nm.get(x.get("revHash")) == vname:
                        ok = True
                        break
                elif k == "rev":
                    if ty in ("gRevive", "revive") and \
                            nm.get(x.get("hash") if ty == "gRevive" else x.get("revHash")) == vname:
                        ok = True
                        break
                elif k == "die":
                    if ty == "gKill" and nm.get(x.get("vicHash")) == vname:
                        ok = True
                        break
                elif k == "resp":
                    if ty == "gRespawn" and nm.get(x.get("hash")) == vname:
                        ok = True
                        break
            checked += 1
            if not ok:
                bad_truth += 1
        print(f"      抽检 {gid}：kf {len(kf)} 条，下标反查全部比对完成")
        for e in kf[:5]:
            print(f"        {json.dumps(e, ensure_ascii=False, separators=(',', ':'))}"
                  f"   -> {name_of(e['at'], e['ap']) if 'at' in e else '—'}"
                  f"  ⇒  {name_of(e['vt'], e['vp'])}")
    print(f"      下标反查真值比对：{checked} 条中不一致 {bad_truth} 条"
          f" → {'100% 一致 ✓' if bad_truth == 0 else '存在不一致 ✗'}")
    ok_all = not (bad_field or bad_order or bad_kind or bad_team or bad_idx or bad_truth)
    return ok_all


def check_pauses(st):
    """裁判暂停自检：命中场数/段数 + 逐段读出产物复核 + 两个已知样本核对。"""
    print(f"      命中裁判暂停的对局 {st['matches']} 场 / 共 {st['segments']} 段"
          f"（预期 13 场 / 15 段）")
    for gid, pz in sorted(st["detail"]):
        print(f"        {gid}  {pz}")

    # 产物侧复核：header.pauses 必须与工作进程报回的一致，且没有暂停的场次不得有该字段
    bad_field = bad_match = 0
    n_with = n_seg = 0
    expect = {gid: pz for gid, pz in st["detail"]}
    for f in sorted(OUT_M.glob("*.bin.gz")):
        raw = gzip.decompress(f.read_bytes())
        hl = struct.unpack("<I", raw[:4])[0]
        hdr = json.loads(raw[4:4 + hl].decode("utf-8"))
        got = hdr.get("pauses")
        want = expect.get(hdr["id"])
        if want is None:
            if got:
                bad_field += 1
        else:
            if got != want:
                bad_match += 1
            else:
                n_with += 1
                n_seg += len(got)
        if got:
            for a, b in got:
                if not (0 < a < b <= hdr["dur"] + 1):
                    bad_field += 1

    # 两个已知真值样本
    checks = [
        ("47cc9c99034cd77f53dced07ced3e668", [[147, 270]]),
        ("0c639a02b73e72000e8adcc0f7d5abe9", [[385, 699], [719, 1276]]),
    ]
    bad_sample = 0
    for gid, want in checks:
        got = expect.get(gid)
        ok = got == want
        if not ok:
            bad_sample += 1
        print(f"        样本 {gid}  期望 {want}  实得 {got}  "
              f"{'✓' if ok else '✗'}")

    print(f"      产物复核：带 pauses 的 {n_with} 场 / {n_seg} 段；"
          f"无暂停场次误带 {bad_field} 处；与工作进程不一致 {bad_match} 处；"
          f"已知样本不符 {bad_sample} 处")
    return not (bad_field or bad_match or bad_sample)


def player_prefix(name):
    """从选手 in-game name 取队标候选（WOL_QQ / ALL Hakis / ZETA_YukaF）。

    只认「名字前面」的标记位：下划线前段、空格前段、以及紧贴 CamelCase 的大写串。
    名字后缀（cole_NlP 的 NlP、ZETA_YukaF 的 YukaF）一律不取——那通常就是选手本名，
    早期版本把后缀也算进来，导致 EXCITE 被写成 YUURI、HUSS 被写成 PHONY。
    """
    nm = str(name or "").strip()
    if not nm:
        return []
    cands = []
    if "_" in nm:
        cands.append(nm.split("_")[0])
    if " " in nm:
        cands.append(nm.split(" ")[0])
    m = re.match(r"^([A-Z0-9]{2,5})(?=[A-Z][a-z]|[_\s])", nm)
    if m:
        cands.append(m.group(1))
    out = []
    for c in cands:
        c = c.strip().upper().rstrip(".")
        if 2 <= len(c) <= 4 and re.fullmatch(r"[A-Z0-9]+", c) and not c.isdigit():
            out.append(c)
    return out


# 选手名收集（build_tags 填充，用于「队标不得等于选手名」的最终校验）
_PLAYER_NAMES = {}


def build_tags(tasks):
    """为全部出场队伍定队标。
    优先级：人工核验表 TEAM_TAG > 选手 ID 前缀投票（>= TAG_MIN_VOTES 票）
            > 队名派生。
    返回 (tags, source)，source 记录每支队的依据类型，便于自检汇报。
    """
    votes = {}
    games = {}
    _PLAYER_NAMES.clear()
    for _gid, path, mrow in tasks:
        try:
            with open(path, "r", encoding="utf-8") as fh:
                d = json.load(fh)
        except Exception:                                      # noqa: BLE001
            continue
        seen = set()
        # 同一场里同一队伍：候选必须由本场 2 名以上选手共用才计票。
        # 队标是全队一致的，选手名只属于一个人——这条规则挡掉了把名字当队标。
        per_team = {}
        for v in (d.get("allPlayers") or {}).values():
            tn = v.get("teamName")
            nm = v.get("name")
            if not tn:
                continue
            c = canon_team(tn)
            seen.add(c)
            per_team.setdefault(c, []).append(nm)
            if nm:
                _PLAYER_NAMES.setdefault(c, set()).add(nm)
        for c, nm_list in per_team.items():
            votes.setdefault(c, {})
            cnt = collections.Counter()
            for nm in nm_list:
                for p in player_prefix(nm):
                    cnt[p] += 1
            for p, k in cnt.items():
                if k >= 2:
                    votes[c][p] = votes[c].get(p, 0) + 1
        for c in seen:
            games[c] = games.get(c, 0) + 1

    tags, source = {}, {}
    # 先定人工核验的（强证据），弱队投票时不得抢占这些队标
    reserved = {t: tag for t, tag in TEAM_TAG.items()}
    for c in games:
        if c in TEAM_TAG:
            tags[c], source[c] = TEAM_TAG[c], "curated"

    for c in sorted(games):
        if c in tags:
            continue
        v = {p: n for p, n in (votes.get(c) or {}).items()
             if p not in TAG_STOP and p not in reserved.values()}
        picked = None
        if v:
            best, n = max(v.items(), key=lambda z: (z[1], -len(z[0])))
            if n >= TAG_MIN_VOTES:
                picked = best
        if picked:
            tags[c], source[c] = picked, "prefix"
        else:
            tags[c], source[c] = derive_tag_from_name(c), "derived"

    # 最终保险：队标不得等于任何选手名（防"名字被当队标"，人工表写错也拦得住）
    all_names = set()
    for nm_list in _PLAYER_NAMES.values():
        all_names.update(str(x).strip().upper() for x in nm_list if x)
    for c in list(tags):
        if tags[c].upper() in all_names:
            tags[c], source[c] = derive_tag_from_name(c), "derived"
    return tags, source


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

    tags, tag_src = build_tags(tasks)
    print(f"[1b] 队标：人工核验 {sum(1 for v in tag_src.values() if v == 'curated')} 支 / "
          f"选手前缀自动印证 {sum(1 for v in tag_src.values() if v == 'prefix')} 支 / "
          f"队名派生 {sum(1 for v in tag_src.values() if v == 'derived')} 支"
          f"（共 {len(tags)} 支）")

    recs, specs, forms, skip, secs, tier_stat, kf_stat, pause_stat = run_pool(tasks, cal, pois, tags)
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
        "team_tags": {t: tags.get(t) or derive_tag_from_name(t) for t in names},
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
    check_tiers(tier_stat)
    check_killfeed(kf_stat)
    check_pauses(pause_stat)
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
