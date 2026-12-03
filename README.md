# ALGS 圈型实验室 · Apex Ring Lab

把 ALGS 职业对局的**真实六圈数据**做成教练复盘 / 指挥踩圈的工具。

- **全图总览（默认首页 `index.html`）**：四张图、七赛段、五赛区的真实落点分布；锁定任意 POI 可查看前圈→尾圈去向，或在终圈视图**以终圈反查前 3 圈**并画出中位代表圈；单局回放支持 **`R1–R6` 自由多选**与 6 圈平滑缩圈播放。
- **实时探圈（`scout.html`）**：按你看到的圈心放圈（**R1 → R5 五层都能放**），ML 引擎（LightGBM + MLP，离线自动降级为页内 KDE）给出圈内**空间条件概率**——靶盘 9 区 / 4 象限 / 概率云 + 等高线 / POI 积分，并列出最相似的历史对局。
- **猜圈训练（第 3 页 `quiz.html`）**：随机抽一局真实 2026 职业赛，只给真实的第 1 圈（常规难度再加第 2 圈），让你在地图上**摆一个「真实终圈大小」的圆**（半径取该图 R5 决战圈中位半径，圆心被物理约束在已知圈内，中心十字是 R6 缩死点）。揭晓时同时画出你的圈与真实终圈，给出**圈内命中 / 重叠覆盖 / 偏移（偏了约 N 个终圈宽）**三档判定 + 0–100 分，支持战绩统计、完整双圆历史复盘与一键开关「对照 ML 预测」。
- **单局回放可平滑播放**：R1→R6 按真实缩圈过程插值动画（播放 / 暂停 / 步进 / 重播），两页共用同一套播放器。
- **完整中英双语**：顶栏一键切换，地图标注、排行榜、Tooltip 全部跟着换。
- **所有关键线条双层描边**（深色底边 + 高亮前景），在风暴点、世界尽头、电力区域、奥林匹斯四张明暗差异很大的底图上都看得清。

数据范围：**2026（Year 6）全年高含金量 ALGS 职业赛，不含 Challenger Circuit**，
日期 **2026-04-04 → 2026-11-23**，四张 ALGS 竞技图（World's Edge / Storm Point / E-District / Olympus），
**942 场对局、5491 条圈记录、87 个官方 POI（100% 中英双语）**。

七个赛段，全部可在筛选栏里独立开关：

| 赛段 | 场次 | 日期 | 说明 |
|---|---|---|---|
| Split 1 联赛 | 240 | 04-04 → 06-08 | 四大区常规赛 + 赛区决赛 |
| EWC 季后赛 | 56 | 07-07 → 07-11 | Split 1 Playoffs 即 EWC，同一站 |
| PLQ | 107 | 07-24 → 07-27 | 赛段之间的职业联赛资格赛 |
| Split 2 联赛 | 249 | 08-21 → 09-14 | 四大区常规赛 + 赛区决赛 |
| 拉斯维加斯 LAN | 63 | 10-29 → 11-02 | Split 2 季后赛 |
| LCQ | 155 | 11-20 → 11-23 | 最终资格赛 |
| ENC 预选 | 72 | 08-02 → 08-04 | 国家杯预选（默认勾选，可关掉） |

地图分布：风暴点 322 · 电力区域 306 · 世界尽头 181 · 奥林匹斯 133。

---

## 快速开始

**1. 双击 `start.bat`**（推荐）→ 起本地服务并自动打开 <http://127.0.0.1:8900/index.html>

服务启动后默认打开 **全图总览**（`index.html`），点顶栏「实时探圈」即进入 ML 模式。

**2. 自己起服务**

```bash
cd app
python -m http.server 8900
```

- 全图总览（首页）→ <http://127.0.0.1:8900/index.html>
- 实时探圈 → <http://127.0.0.1:8900/scout.html>

**3. 完整 ML 引擎（可选但推荐）**

双击 **`start_ml.bat`** → 起本地推理服务并自动打开 <http://127.0.0.1:8899/scout.html>。
不启动也能用：页面右上角会显示 **「离线 KDE」**，改用页内轻量核密度模型（同样的 9 区 / 象限 / 等高线，只是精度低一档），绝不白屏。

**4. 直接双击 `app/index.html`**
同目录有一份 `app/data.js`（把数据包成 `window.RING_DATA`），所以 `file://` 下也能打开，不会被 `fetch` 跨域拦住。

URL 参数：`?lang=zh` / `?lang=en` 语言，`?map=<地图代码>` 地图，`?api=<后端地址>` 临时指定远程 ML 接口，可组合分享。

---

## 免费在线部署（GitHub Pages + Hugging Face Spaces）

仓库已内置完整零成本上线配置（免买域名）：

1. **前端（GitHub Pages）**：
   - 本仓库自带 `.github/workflows/pages.yml`，推送到 `main` 后，在 GitHub 仓库 `Settings → Pages → Source` 选择 **GitHub Actions**，几分钟内即可生成 `https://<用户名>.github.io/<仓库名>/`。
   - 纯静态下，全图总览、猜圈训练、实时探圈（内置浏览器端 KDE 回退模型）全部开箱即用。
2. **完整 ML 后端（Hugging Face Spaces，免费 Docker CPU）**：
   - 本仓库根目录已备好 `Dockerfile`（监听 `7860` 端口）与 `requirements.txt`。
   - 在 [Hugging Face Spaces](https://huggingface.co/new-space) 新建一个 **Docker** Space，把本仓库代码推送或关联过去即可自动构建上线，获得免费 HTTPS 接口地址 `https://<hf用户名>-<space名>.hf.space`。
   - 将该地址填入 `app/config.js` 的 `window.RING_API_BASE` 并推送到 GitHub，GitHub Pages 前端就会自动连接完整 LightGBM + MLP 推理服务（若后端休眠则自动无缝兜底回退到前端模型）。

---

## 全图总览（index.html）——教练复盘主界面

顶栏筛选：**地图 / 圈层 / 赛段 / 赛区 / 视图**，外加三个图层开关（`POI 名称` / `POI 边界` / `抽样展示`）。

### 圈层

`第 1 圈 … 第 5 圈` + **`真实终圈`**。
「真实终圈」取每场对局真正结束的那一层 —— 打在 R6 的取 R6，**在 R5 提前打完的取 R5**，不会把它们漏掉。

> **R6 是缩死点**（半径 ≈ 0.2，没有圆环）；**R5 是最后一层还有面积的安全区**。
> 因此「智能圈环」在「真实终圈」这一层画的是每场最后那层有面积的圈（R5），图例里有说明。

### 三种视图

| 视图 | 用途 |
|---|---|
| **热力 + 落点**（默认） | 密度热区 + 真实落点散点，一眼看分布 |
| **智能圈环** | 圈环按**局部密度自适应透明度**（稀疏几乎透明、密集处才成轮廓），不再是蜘蛛网；锁定点位或开「抽样展示」后只高亮那一撮 |
| **仅落点** | 只看点，最干净 |

「抽样展示」用 k-means 挑出 **8 条代表性路线**，每条画当前圈 + 虚线 + 尾圈落点，适合课堂上讲"这个圈的三条典型走法"。

### 前圈 → 尾圈流向透视（核心教练功能）

1. 圈层选 **第 1 / 2 / 3 圈**；
2. 点右侧 POI 行（例如「第 2 圈 · 发射场地 22 场」）→ 地图只保留这 22 场，无关对局全部暗掉；
3. 地图上拉出**每场从当前圈指向真实尾圈的半透明轨迹线**，并在尾圈聚集处打出热区 + 百分比；
4. 右侧出现 **「尾圈去向统计」**：55% 去毁灭海岸、45% 留发射场地……；
5. 点任意一个去向 → 展开该去向的具体对局列表，再点就进逐圈回放。

不想按 POI？**Shift + 拖拽**在地图上框一个区域，同样会给出框内对局的尾圈去向。

### 单局 6 圈套娃

**点地图上任意一个落点** → 立刻展开该场的 R1 → R2 → … → R6 完整套圈，
底部弹出逐圈控制条（`全部 / R1 … R6`，`←` `→` 切圈、`Esc` 退出）。

### 六圈真实比例卡

右上角常驻一张小卡，按当前地图把 R1–R5 的真实半径套在一起画（R6 = 一个点），
新用户一眼就能看懂"第 1 圈就是落地后那个大白圈，逐层约减半，最后缩成一个点"。

---

## 实时探圈（scout.html）

1. 顶栏选地图；侧栏可选**赛段 / 赛区**，只拿拉斯维加斯 LAN + 职业联赛正赛来匹配（默认全部）。
2. 点地图放第 1 圈 → 立刻出现概率分布；继续放到 **R5**，分布随圈收敛（每一圈都严格被上一圈的安全区包含）。
3. **预测目标**在 `终圈落点`（默认）/ `下一圈落点` 之间切换。
4. 放完可以直接拖动圈心微调；放深圈时视图会自动跟到当前圈（滚轮仍可自由缩放）。

### 四种概率图层（`概率图层` 分段开关）

| 图层 | 画面 | 用途 |
|---|---|---|
| **靶盘 9 区**（默认） | 内圈 0–42 % R + 外环 8×45°（北/东北/东…），每格标精确百分比，Top1/Top2 描边 | 一眼看出"往哪个方向抢点" |
| **4 象限** | 十字切四份，四个大数字 | 极简报点 |
| **概率云 + 等高线** | 连续密度云（圈外严格裁掉）+ **白实线 50 % 核心包络** + 虚线 80 % 覆盖线 + `#1/#2/#3` 波峰（黄圈 = R5 尺度） | 硬核，抢占区边界 |
| | 波峰百分比 = **以该峰为中心、R5 决战圈半径（约 362 格）圆盘内的累计概率**，不是单格密度；落点在 POI 外时标注最近的官方 POI | |
| **POI 积分** | 按官方 POI 多边形积分填色 + 百分比 | 与右侧 POI 排行榜完全一致 |

右侧还有一块 **3×3 罗盘读数板**（NW/N/NE · W/核心/E · SW/S/SE），无论哪种图层都能看到 9 个数字，并且和地图上的标注同源。

### 效果（5 折交叉验证 · 留出测试集 942 场 · 4 图）

| 模型 | NLL ↓ | Top1 扇区 | Top3 扇区 | Top1 POI | Top3 POI | cov50 | cov80 | ECE |
|---|---|---|---|---|---|---|---|---|
| 地图先验（无相似度） | 6.669 | 38.1% | 57.3% | 57.6% | 70.7% | 46.9% | 83.5% | 18.1% |
| **相似度 KDE（旧启发式）** | 6.553 | 38.1% | 63.9% | 60.2% | 73.7% | 50.1% | 81.9% | 15.4% |
| LightGBM 网格打分 | 5.291 | 51.2% | 77.5% | 63.8% | 75.5% | 53.6% | 85.2% | 3.7% |
| MLP 平滑分支 | 5.466 | 50.8% | 77.8% | 63.7% | 75.2% | 43.4% | 71.5% | 6.2% |
| **融合 + 温度校准（交付）** | **5.166** | **51.4%** | **78.1%** | **64.0%** | **75.4%** | **54.4%** | **82.6%** | **3.4%** |

- 相比旧启发式：**NLL −1.39（−21.2%）**，Top1 扇区 **+13.3 pt**，Top3 扇区 **+14.2 pt**，ECE **15.4% → 3.4%**；
  圈层越深差距越大：R1 8.04 vs 8.46，R4 4.20 vs 5.45，**R5 0.22 vs 4.08**（旧启发式在 R5 基本等于乱猜）。
- 分图（融合）：电力区域 5.030 / 风暴点 5.137 / 世界尽头 5.312 / **奥林匹斯 5.350**（最难，但仍比该图先验好 1.27 nats）。
- 时间衰减 A/B：等权重（EQ）5.166、T070 5.185、T060 5.190 —— **等权重双赢，最终采用**。
- 单次推理（本机，HTTP 端到端）：**R1 约 30–45 ms · R5 约 10 ms**（4 图模型）。

### 引擎：Physics-Constrained Spatial ML Predictor

- **候选集就是约束**：只在「当前圈内、且满足 `‖p − c_k‖ ≤ r_k − r_{k+1}`（预测下一圈）或 `≤ r_k`（预测终圈）」的网格上打分，圈外概率**恒等于 0**；圈内 softmax 归一化，9 区 / 4 象限各自严格 `= 100 %`。
- **网格**：192×192（每格 85.3 单位），特征 38/39 维（地形亮度/水域/边缘、POI 距离、`ρ = d/r_k`、拉圈向量与切边强度、折内多尺度历史核密度、折内先验）。
- **模型**：LightGBM 网格打分（主）+ 正则 MLP（平滑分支）+ 逐圈层温度 `T` 与融合权重 `α`（留一折拟合）。
- **训练**：`scripts/train_predictor.py`，5 折交叉验证、防泄露（先验与历史核在每个训练折内重算，训练样本留一局）、训练池 A/B 对比实验。
- **成绩单**：页面右上「模型评测成绩单」按钮打开 `data/ml_eval.json`（NLL / Top1-3 扇区 / Top1-3 POI / 50-80 % 覆盖 / ECE / 按图按层明细）。

> 没有启动服务时，页面用**同一套物理约束**的页内 KDE（相似度加权 + 高斯核）给出一致口径的分布，并在状态标签上写明「离线 KDE」。

### 相似对局（仍然保留）

右侧「匹配到的历史对局」＝按位置 + **拉圈方向**打分的历史局，可点开逐圈回放对照验证模型直觉：

```
位置项  = exp(−0.5 · (d / r)²)        # 以该圈半径为尺度的高斯核
方向项  = (1 + cos(θ)) / 2            # 用户拉圈向量 vs 历史拉圈向量
总分    = 位置项 · (0.35 + 0.65 · 方向项)
```

**半径一律用收缩完成后的真实安全区**（R1 约 4825–5036、R2 ≈ 2407、R3 ≈ 1284、R4 ≈ 642、R5 ≈ 321、R6 收成一个点），
已放圈标签上直接写着 `r=4974` 这样的数值，可以和地图比例尺对照。

---

## 目录

```
apex-ring-lab/
├─ app/                     前端（纯静态）
│  ├─ index.html  overview.js  overview.css      全图总览（默认首页）
│  ├─ scout.html  app.js  app.css                实时探圈（自由摆圈 + 概率预测）
│  ├─ quiz.html   quiz.js  quiz.css              猜圈训练（摆真实终圈大小的圆 · 独立第 3 页）
│  ├─ ml.js                 ML 概率图层 + 离线 KDE 降级 + 评测弹窗
│  ├─ ml_eval.js            成绩单数据（window.ML_EVAL，脚本导出）
│  ├─ i18n.js               中英字典（两页共用）
│  ├─ shell.css             顶栏 / 导航 / 语言切换
│  ├─ data.json             应用数据包（942 场 · 4 图）
│  ├─ data.js               同一份数据的 window.RING_DATA 版本（供 file:// 打开）
│  └─ maps/                 4 张底图（WE / SP / ED / Olympus）
├─ server.py                本地推理服务（静态托管 + /api/predict）
├─ start_ml.bat             双击启动 ML 引擎
├─ data/
│  ├─ ml/                   模型产物（栅格 / 先验 / 历史表 / LightGBM / MLP / meta）
│  ├─ ml_eval.json          训练成绩单（CV 指标）
│  ├─ rings6.json           原始六圈数据集（942 场，含全部赛段）
│  ├─ poi_anchors.json      DGS 落点分区多边形 + 官方简中名
│  ├─ poi_i18n.json         ★ 中英对照表，改叫法只动这里
│  ├─ poi_i18n_notes.json   每条译名的置信度与出处
│  ├─ ring_calibration.json 逐图坐标标定 k
│  └─ tournament_index.json 957 场比赛的赛段/赛区/日期索引
├─ scripts/                 采集、构建、审计、QA
│  ├─ ml/rasters.py         底图 → 80×80 地形 / POI 栅格
│  ├─ ml/features.py        192 网格静态特征 + 折内先验 / 历史核
│  ├─ ml/geom.py            网格几何 / 9 区 4 象限 /  marching squares
│  ├─ ml/engine.py          推理（服务端与训练共用同一套特征代码）
│  ├─ train_predictor.py    5 折 CV + AB 实验 + 指标
│  ├─ export_model.py       全量重训 + 导出产物 + 成绩单
│  ├─ apply_poi_zh.py       ★ 译名提案 → 四个数据面一键落地（默认 dry-run）
│  ├─ qa_ml.py              ML 图层 / 物理约束 / 双语 / 弹窗 QA
│  └─ qa_v6.py              描边 / 代表圈 / 缩圈动画 / 规律速览 / 决策卡 QA
├─ raw/replay/              原始回放 payload（约 1.5 GB，未改动）
├─ reports/scope_audit.md   数据口径 + 译名审计（脚本生成）
├─ reports/poi_zh_diff.md   87 个 POI 简中译名「修改前 → 修改后」对照表
├─ recon/                   过程截图（交付截图在 recon/final6/）
├─ REPORT.md                精修 + 重构报告
└─ start.bat                一键起本地服务
```

---

## 常用脚本

| 命令 | 作用 |
|---|---|
| `python scripts/build_app_data.py` | 按口径清洗 → 生成 `app/data.json` 与 `app/data.js` |
| `python scripts/audit_scope.py` | 生成 `reports/scope_audit.md`（口径 + 译名 + 半径阶梯） |
| `python scripts/qa_v3.py` | 总览页：落点/高亮/圈环/回放/尾圈透视/框选/双语 |
| `python scripts/qa_v2.py` | 探圈页：半径阶梯/双语/导航/`file://`/移动端 |
| `python scripts/qa_interact.py` | 预览圈/拖拽圈心/回放条/图层开关/热力层偏移 |
| `python scripts/qa_v6.py` | 双层描边/代表圈/缩圈动画/规律速览/决策卡/下一圈轮廓 |
| `python scripts/qa_quiz.py` | 猜圈页：三页导航/预览圆 R5 半径与 R2 约束/提交揭晓/ML 对照/战绩/双语/字号与溢出 |
| `python scripts/qa_ml.py [--port 8899 --live]` | ML 图层四模式 / 9 区求和 / 中英 / 移动端 / 在线与离线降级 |
| `python scripts/apply_poi_zh.py` | 译名提案 dry-run 对照（`--write` 才落盘并重建） |
| `python scripts/shots_final.py` | 出交付截图到 `recon/final/` |
| `python scripts/ml/rasters.py` | 底图 → `data/ml/rasters.npz` + `pois.json` |
| `python scripts/train_predictor.py` | 5 折 CV + A/B 训练池对比（约 10 分钟）→ `data/ml/_cv_results.json` |
| `python scripts/export_model.py` | 全量重训 + 导出 `data/ml/model/*`、`meta.json`、`ml_eval.js` |
| `python server.py` | 本地推理服务（8899），`/api/predict` 单次 < 80 ms |
| `python scripts/build_ml_report.py` | 从 CV 结果生成 `reports/ml_report.md`（数字同源，不手写） |
| `python scripts/calibrate_olympus.py` | Olympus 三信号标定（浮岛掩膜 + 轨迹密度 + POI 归属），写回 `ring_calibration.json` |
| `python scripts/qa_ml.py [url] --live` | ML 图层 QA（R1–R5 / 归一化 / 圈外 0 / 双语 / 弹窗 / Olympus） |
| `python scripts/shots_ml.py` | 出交付截图到 `recon/final4/` |

### 改口径

`scripts/build_app_data.py` 顶部：

```python
MAPS_IN_SCOPE = ["mp_rr_desertlands_hu", "mp_rr_tropic_island_mu2", "mp_rr_district"]
SPLIT_IN_SCOPE = "Y6-Split2"
LEAGUES_EXCLUDED = {"LCQ"}
DATE_FROM, DATE_TO = "2026-07-24", "2026-11-02"
```

赛区显示名同样在该文件里（`REGION_LABEL`：`北美 / EMEA / 亚太北 / 亚太南 / 国际赛`，英文 `NA / EMEA / APAC N / APAC S / Global`）。
改完重跑一次，顶栏的场次、赛区与页面筛选全部跟着变。

### 改译名

```jsonc
// data/poi_i18n.json
{ "Energy Bank": "能量银行", "Lava Siphon": "岩浆汲取器" }
```

改完重跑 `scripts/apply_poi_zh.py --write`，它会依次重建
`data/poi_anchors.json` → `app/data.json` / `app/data.js` → `data/ml/pois.json`，
并断言四个数据面完全一致；地图标注、排行榜、Tooltip、ML 波峰标签四处同时生效。**改完要重启 `server.py`**，
ML 服务的 POI 名是启动时加载进内存的。

不加 `--write` 时是 dry-run，只打印「修改前 → 修改后」对照表，不落盘。

### 现有译名的出处

`data/poi_i18n_notes.json` 里每条都带 `conf`（high / medium / low）、`src` 与 `is_dgs_subzone`。

**权威来源是游戏客户端本身**：`paks/Win64/localization_schinese.rpak`（Oodle 解压后的 UTF-16LE 值池），
不是攻略站、不是 wiki、不是繁中。本轮已按客户端原文全量核对 87 个 POI，变更 33 项，
明细见 [reports/poi_zh_diff.md](reports/poi_zh_diff.md) 与 [reports/poi_zh_audit.md](reports/poi_zh_audit.md)。

5 个 `low` 项（`Bean` / `Jurassic` / `Lift` / `Staging` / `Vibe Isle`）的英文串在客户端里不存在或另有含义，
属于 DGS/ALGS 额外细分的野区小点，沿用社区报点译名并标 `is_dgs_subzone: true`，按战队习惯自行微调即可。

---

## 坐标与半径说明

- 世界坐标：Apex 世界网格 **16384 × 16384**，原点左上，底图 1:1 对齐。
- 回放坐标 → 网格坐标是**逐图**标定：`grid = 8192 ± k · replay`，
  `k = grid_R1 / engine_R1_endRadius`（SP 0.160452、WE 0.182075、ED 0.190038）。
- 圈层半径按"收缩完成后的安全区"计，与游戏里看到的白圈一致；收缩前的毒圈半径（R1 = 12515）不参与任何计算。

---

## 数据来源与免责

- 回放数据：`algs-replay-api.apexlegendsstatus.com/{gameId}/api/winnerjourney`（Winner's Journey，含完整六圈）。
- POI 多边形：`apexlegendsstatus.com/tournament/local-api/landingGetZones`（赛事 DGS 落点分区）。
- 统计只反映历史落点分布，不含队伍实力、地形优势、枪线等权重，**不构成任何"必胜"结论**。

MIT。