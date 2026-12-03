"""Build the multi-level zone-type dashboard with per-level toggles."""
import sys, json, base64
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

L = json.load(open("data/level_types.json", encoding="utf-8"))
A = json.load(open("data/final_ring_analysis.json", encoding="utf-8"))

COLOR = {
    "mp_rr_tropic_island_mu2": "#4A9DB5",
    "mp_rr_desertlands_hu": "#D9553F",
    "mp_rr_district": "#E8A33D",
}
ORDER = [c for c in ["mp_rr_tropic_island_mu2", "mp_rr_desertlands_hu", "mp_rr_district"]
         if c in L["maps"]]

# map images (clean, dark) + anchor images
imgs, anchors = {}, {}
for c in ORDER:
    p = Path(f"reports/img/final_{c}.jpg")
    if p.exists():
        imgs[c] = "data:image/jpeg;base64," + base64.b64encode(p.read_bytes()).decode()
    q = Path(f"reports/img/anchor_{c}.jpg")
    if q.exists():
        anchors[c] = "data:image/jpeg;base64," + base64.b64encode(q.read_bytes()).decode()

# per-level map images
level_imgs = {}
for c in ORDER:
    level_imgs[c] = {}
    for lk in ("L1", "L2", "L3", "L4"):
        p = Path(f"reports/img/lvl_{c}_{lk}.jpg")
        if p.exists():
            level_imgs[c][lk] = "data:image/jpeg;base64," + base64.b64encode(
                p.read_bytes()).decode()

maps_payload = {}
for c in ORDER:
    m = L["maps"][c]
    maps_payload[c] = {
        "name": m["map_name"],
        "n": m["n"],
        "levels": {k: {
            "name": v["name"],
            "radius": round(v["radius_mean"], 1),
            "radius_sd": round(v["radius_sd"], 1),
            "types": v["types"],
            "tightness": v["tightness"],
            "top_pct": v["top_pct"],
            "centres": v["centres"],
            "img": level_imgs.get(c, {}).get(k),
        } for k, v in m["levels"].items()},
        "color": COLOR.get(c, "#888"),
        "img": imgs.get(c),
        "anchor": anchors.get(c),
    }

payload = {
    "maps": maps_payload,
    "order": ORDER,
    "grid": L["grid"],
    "regions": A["regions"],
    "total": sum(m["n"] for m in maps_payload.values()),
    "levels": [["L1", "第 1 圈"], ["L2", "第 2 圈"], ["L3", "第 3 圈"], ["L4", "终圈"]],
}
DATA = json.dumps(payload, ensure_ascii=False)

html = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>ALGS 圈型类型 · 逐圈分布</title>
<style>
:root{
  --bg:#08090B;--panel:#101216;--panel2:#16191F;
  --line:rgba(255,255,255,.07);--line2:rgba(255,255,255,.15);
  --ink:#EDEBE7;--ink2:#A6ACB4;--muted:#6B727B;--red:#E8452F;--amber:#F0A93D;
}
*{box-sizing:border-box;margin:0;padding:0}
body{background:var(--bg);color:var(--ink);
  font-family:"Inter","Segoe UI","PingFang SC","Microsoft YaHei",sans-serif;
  font-feature-settings:"tnum" 1;line-height:1.6;-webkit-font-smoothing:antialiased}
.wrap{max-width:1460px;margin:0 auto;padding:0 28px 90px}

header{padding:50px 0 30px;border-bottom:1px solid var(--line)}
.eyebrow{font-size:11px;letter-spacing:.22em;text-transform:uppercase;color:var(--red);font-weight:700}
h1{font-size:clamp(28px,4.4vw,48px);line-height:1.1;font-weight:800;letter-spacing:-.025em;margin:14px 0 0}
h1 .dim{color:var(--muted);font-weight:300}
.sub{margin-top:14px;color:var(--ink2);font-size:15px;max-width:720px}
.sub b{color:var(--ink);font-weight:600}

section{padding-top:46px}
.sec-head{display:flex;align-items:baseline;gap:13px;margin-bottom:7px}
.sec-num{font-size:11px;color:var(--red);font-weight:700;letter-spacing:.1em;
  border:1px solid rgba(232,69,47,.35);padding:2px 7px;border-radius:2px}
h2{font-size:21px;font-weight:700;letter-spacing:-.015em}
.sec-note{color:var(--muted);font-size:13.5px;margin-bottom:20px;max-width:820px}

/* controls */
.controls{display:flex;flex-wrap:wrap;gap:22px;margin-bottom:16px;align-items:flex-start}
.cgroup{display:flex;flex-direction:column;gap:7px}
.clabel{font-size:10px;letter-spacing:.14em;text-transform:uppercase;color:var(--muted)}
.chips{display:flex;gap:5px;flex-wrap:wrap}
.chip{border:1px solid var(--line2);background:transparent;color:var(--ink2);
  font:inherit;font-size:12.5px;padding:6px 13px;cursor:pointer;border-radius:2px;
  display:flex;align-items:center;gap:6px;transition:all .15s}
.chip:hover{border-color:rgba(255,255,255,.3);color:var(--ink)}
.chip.on{background:var(--panel2);color:var(--ink);border-color:rgba(255,255,255,.4)}
.chip .dot{width:7px;height:7px;border-radius:50%}
.chip .r{font-size:10.5px;color:var(--muted)}
.chip.on .r{color:var(--ink2)}

.stage{display:grid;grid-template-columns:1fr 336px;gap:18px;align-items:start}
@media(max-width:1080px){.stage{grid-template-columns:1fr}}
.mapbox{border:1px solid var(--line);background:#05060a;overflow:hidden;position:relative}
.mapbox img{display:block;width:100%;height:auto}
.badge{position:absolute;top:10px;left:10px;background:rgba(8,9,11,.88);
  border:1px solid var(--line2);padding:6px 11px;font-size:11.5px;color:var(--ink2);border-radius:2px}
.badge b{color:var(--ink)}

.side{display:flex;flex-direction:column;gap:10px}
.metric{background:var(--panel);border:1px solid var(--line);padding:12px 14px}
.metric .k{font-size:10px;letter-spacing:.12em;text-transform:uppercase;color:var(--muted)}
.metric .v{font-size:23px;font-weight:800;letter-spacing:-.03em;margin-top:2px;line-height:1.2}
.metric .v small{font-size:11.5px;font-weight:500;color:var(--ink2);margin-left:3px;letter-spacing:0}
.metric .h{font-size:10.5px;color:var(--muted);margin-top:3px;line-height:1.5}

.types{background:var(--panel);border:1px solid var(--line);padding:3px 0 7px}
.types .ttl{font-size:10px;letter-spacing:.12em;text-transform:uppercase;
  color:var(--muted);padding:9px 14px 7px;display:flex;justify-content:space-between}
.trow{display:grid;grid-template-columns:30px 1fr 48px 40px;gap:7px;align-items:center;
  padding:4px 14px;font-size:12px}
.trow .id{color:var(--muted);font-size:10.5px}
.trow .bar{height:6px;background:rgba(255,255,255,.055);position:relative}
.trow .bar i{position:absolute;inset:0 auto 0 0;display:block}
.trow .pct{text-align:right;color:var(--ink);font-variant-numeric:tabular-nums}
.trow .cnt{text-align:right;color:var(--muted);font-size:10.5px}
.trow .nm{grid-column:2/-1;font-size:10.5px;color:var(--muted);margin-top:-2px}

table{width:100%;border-collapse:collapse;font-size:12.5px}
th{text-align:left;font-weight:600;font-size:10px;letter-spacing:.1em;text-transform:uppercase;
  color:var(--muted);padding:8px 10px;border-bottom:1px solid var(--line2);white-space:nowrap}
td{padding:8px 10px;border-bottom:1px solid var(--line);color:var(--ink2)}
td.num{text-align:right;font-variant-numeric:tabular-nums;color:var(--ink)}
td.name{color:var(--ink);font-weight:600}

.note{margin-top:30px;padding:14px 17px;background:rgba(232,69,47,.05);
  border-left:2px solid rgba(232,69,47,.5);font-size:12.5px;color:var(--ink2)}
.note b{color:var(--ink)}
footer{margin-top:60px;padding-top:18px;border-top:1px solid var(--line);font-size:11.5px;color:var(--muted)}

@media(max-width:820px){
  .wrap{padding:0 16px 60px}
  h1{font-size:clamp(24px,7vw,34px)}
  .stage{grid-template-columns:1fr}
  table{display:block;overflow-x:auto;white-space:nowrap}
}
</style>
</head>
<body>
<div class="wrap">

<header>
  <div class="eyebrow">ALGS · Zone Types by Ring Level</div>
  <h1>同一张图，<br><span class="dim">每一圈分别爱落在哪</span></h1>
  <p class="sub">
    <b id="tot">—</b> 场职业对局，每场都有 4 层圈：
    第 1/2/3 圈 + 该局真正的终圈（半径 ~640-760）。
    可以按圈层切换，看每一层的类型分布。
  </p>
</header>

<section>
  <div class="sec-head"><span class="sec-num">01</span><h2>选地图 · 选圈层</h2></div>
  <p class="sec-note">
    切换圈层后，地图与右侧类型榜会同步更新。百分比＝该类型占本图样本的比例。
  </p>

  <div class="controls">
    <div class="cgroup">
      <div class="clabel">地图</div>
      <div class="chips" id="mapChips"></div>
    </div>
    <div class="cgroup">
      <div class="clabel">圈层</div>
      <div class="chips" id="lvlChips"></div>
    </div>
    <div class="cgroup">
      <div class="clabel">视图</div>
      <div class="chips" id="viewChips"></div>
    </div>
  </div>

  <div class="stage">
    <div class="mapbox">
      <img id="mapimg" alt="圈型分布">
    </div>
    <div class="side">
      <div class="metric">
        <div class="k">当前圈层</div>
        <div class="v" id="curLvl">—</div>
        <div class="h" id="curLvlH">—</div>
      </div>
      <div class="metric">
        <div class="k">最大类型占比</div>
        <div class="v"><span id="topPct">—</span><small>%</small></div>
        <div class="h">这一层最主流的落点占多少</div>
      </div>
      <div class="metric">
        <div class="k">紧致度</div>
        <div class="v"><span id="tight">—</span><small>%</small></div>
        <div class="h">类型内部的实际离散程度，越小越容易预判</div>
      </div>
      <div class="types">
        <div class="ttl"><span>类型分布</span><span id="nTypes">—</span></div>
        <div id="typeRows"></div>
      </div>
    </div>
  </div>
</section>

<section>
  <div class="sec-head"><span class="sec-num">02</span><h2>四层对比</h2></div>
  <p class="sec-note">
    同一张图从第 1 圈到终圈，最大类型占比与紧致度的变化。
    占比升高＝圈越收越集中；紧致度升高＝位置越准。
  </p>
  <table id="cmp">
    <thead><tr><th>地图</th><th>圈层</th><th class="num">半径</th>
      <th class="num">类型数</th><th class="num">最大占比</th><th class="num">紧致度</th></tr></thead>
    <tbody></tbody>
  </table>
</section>

<section>
  <div class="sec-head"><span class="sec-num">03</span><h2>赛区样本</h2></div>
  <p class="sec-note">各赛区样本接近，避免单一赛区偏好影响结论。</p>
  <table id="cross">
    <thead><tr><th>赛区</th><th class="num">Storm Point</th>
      <th class="num">World's Edge</th><th class="num">E-District</th><th class="num">合计</th></tr></thead>
    <tbody></tbody>
  </table>
</section>

<div class="note">
  <b>圈层说明：</b>接口每局给出 3 层提示圈（半径 ~4900 / ~2400 / ~1300-1520）
  加该局实际终圈（~640-760）。按 Apex 的收圈阶梯，这四层对应
  <b>第 1、2、3 圈与终圈</b>。<br>
  <b>类型命名：</b>类型目前用 <b>#编号 + 精确世界坐标</b> 表示，尚未绑定资源点名称
  ——因为公开渠道拿不到官方 POI 的坐标对照表（已试过 wiki / 官方地图 / 第三方站点）。
  切到「参考视图」可看带坐标网格的底图，用于人工核对点位。
</div>

<footer>ALGS 职业对局圈型统计 · 地图底图 © EA / Respawn</footer>
</div>

<script>
const D = __DATA__;
const el=(t,c)=>{const e=document.createElement(t);if(c)e.className=c;return e;};
document.getElementById('tot').textContent = D.total;

let curMap = D.order[0];
let curLvl = 'L4';
let curView = 'heat';

/* map chips */
const mc = document.getElementById('mapChips');
D.order.forEach(c=>{
  const m = D.maps[c];
  const b = el('button','chip'+(c===curMap?' on':''));
  b.innerHTML = `<span class="dot" style="background:${m.color}"></span>${m.name}<span class="r">${m.n}</span>`;
  b.onclick = ()=>{curMap=c; syncChips(mc,c); draw();};
  mc.appendChild(b);
});
/* level chips */
const lc = document.getElementById('lvlChips');
D.levels.forEach(([k,name])=>{
  const b = el('button','chip'+(k===curLvl?' on':''));
  b.textContent = name;
  b.dataset.k = k;
  b.onclick = ()=>{curLvl=k; syncChips(lc,k,'k'); draw();};
  lc.appendChild(b);
});
/* view chips */
const vc = document.getElementById('viewChips');
[['heat','热力视图'],['anchor','参考视图（坐标网格）']].forEach(([k,name])=>{
  const b = el('button','chip'+(k===curView?' on':''));
  b.textContent = name; b.dataset.k = k;
  b.onclick = ()=>{curView=k; syncChips(vc,k,'k'); draw();};
  vc.appendChild(b);
});
function syncChips(host, val, attr){
  [...host.children].forEach(x=>{
    const v = attr ? x.dataset.k : (x.textContent||'');
    x.classList.toggle('on', attr ? v===val : v.includes(D.maps[val].name));
  });
}

function draw(){
  const m = D.maps[curMap];
  const L = m.levels[curLvl];

  // image
  const img = document.getElementById('mapimg');
  if(curView==='anchor' && m.anchor){ img.src = m.anchor; }
  else if(L.img){ img.src = L.img; }
  else { img.src = m.img; }
  document.getElementById('badge') && (document.getElementById('badge').innerHTML =
    `<b>${m.name}</b> · ${L.name} · n=${m.n}`);

  document.getElementById('curLvl').innerHTML =
    `${L.name}<small>r≈${Math.round(L.radius)}</small>`;
  document.getElementById('curLvlH').textContent =
    `半径标准差 ±${Math.round(L.radius_sd)}（引擎固定值）`;
  document.getElementById('topPct').textContent = L.top_pct.toFixed(1);
  document.getElementById('tight').textContent = L.tightness.toFixed(2);
  document.getElementById('nTypes').textContent = L.types.length + ' 类';

  const box = document.getElementById('typeRows');
  box.innerHTML = '';
  const mx = Math.max(...L.types.map(t=>t.pct));
  L.types.forEach(t=>{
    const r = el('div','trow');
    r.innerHTML = `<div class="id">#${t.id}</div>
      <div class="bar"><i style="width:${t.pct/mx*100}%;background:${m.color}"></i></div>
      <div class="pct">${t.pct.toFixed(1)}%</div>
      <div class="cnt">${t.count}</div>
      <div class="nm">${t.poi ? t.poi : `(${Math.round(t.x)}, ${Math.round(t.y)})`}</div>`;
    box.appendChild(r);
  });
}

/* comparison table */
(function(){
  const tb = document.querySelector('#cmp tbody');
  D.order.forEach(c=>{
    const m = D.maps[c];
    D.levels.forEach(([k,name],i)=>{
      const L = m.levels[k];
      const tr = el('tr');
      tr.innerHTML = `${i===0?`<td class="name" rowspan="4">${m.name}</td>`:''}
        <td>${L.name}</td>
        <td class="num">${Math.round(L.radius)}</td>
        <td class="num">${L.types.length}</td>
        <td class="num">${L.top_pct.toFixed(1)}%</td>
        <td class="num">${L.tightness.toFixed(2)}</td>`;
      tb.appendChild(tr);
    });
  });
})();

/* cross tab */
(function(){
  const tb = document.querySelector('#cross tbody');
  const regions = Object.keys(D.regions).sort();
  const maps = ['mp_rr_tropic_island_mu2','mp_rr_desertlands_hu','mp_rr_district'];
  const maxv = Math.max(...regions.flatMap(r=>maps.map(m=>(D.regions[r]||{})[m]||0)));
  regions.forEach(rg=>{
    let tot=0;
    let cells = `<td class="name">${rg}</td>`;
    maps.forEach(mp=>{
      const v = (D.regions[rg]||{})[mp]||0; tot+=v;
      const a = v/maxv;
      cells += `<td class="num"><span style="display:inline-block;padding:1px 8px;border-radius:2px;background:rgba(232,69,47,${(a*0.55).toFixed(2)});color:${a>0.55?'#fff':'var(--ink2)'}">${v}</span></td>`;
    });
    const tr = el('tr');
    tr.innerHTML = cells + `<td class="num">${tot}</td>`;
    tb.appendChild(tr);
  });
})();

draw();
</script>
</body>
</html>
"""

Path("reports/algs-zone-types.html").write_text(html.replace("__DATA__", DATA), encoding="utf-8")
print("written reports/algs-zone-types.html", f"({len(html)/1024:.0f} KB)")
