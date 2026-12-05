'use strict';
/* =========================================================
   Shared bilingual (zh / en) layer for the whole ALGS app.
   Both index.html (Zone Scouting) and overview.html (Ring
   Overview) load this first and read every visible string
   from here, so a language switch can never leave a stray
   word behind in the other language.
   ========================================================= */
(function (global) {

  const DICT = {
    /* ---- navigation / shell ---- */
    'nav.scout':        ['实时探圈', 'Zone Scouting'],
    'nav.overview':     ['全图总览', 'Ring Overview'],
    'nav.quiz':         ['猜圈训练', 'Ring Quiz'],
    'nav.replay':       ['战术回放', 'Tactical Replay'],
    'nav.lang':         ['中文', 'EN'],
    'brand.name':       ['Ring Lab', 'Ring Lab'],

    /* ---- shared ---- */
    'map.label':        ['地图', 'Map'],
    'region.label':     ['赛区', 'Region'],
    'region.all':       ['全部', 'All'],
    'stage.label':      ['赛段', 'Stage'],
    'level.label':      ['圈层', 'Ring'],
    'view.label':       ['视图', 'View'],
    'ring.all':         ['全部', 'Full path'],
    'reset':            ['复位', 'Reset'],
    'undo':             ['撤销', 'Undo'],
    'clear':            ['清空', 'Clear'],
    'close':            ['关闭', 'Close'],
    'loading':          ['加载中…', 'Loading…'],
    'loadFail':         ['数据加载失败：{msg}', 'Failed to load data: {msg}'],
    'scope.line':       ['{n} 场 · {m} 图 · {from} → {to}', '{n} games · {m} maps · {from} → {to}'],
    'scope.season':     ['2026 ALGS 职业赛', '2026 ALGS Pro'],
    'scope.window':     ['2026 全年 · Split 1 联赛 → EWC → PLQ → Split 2 联赛 → 拉斯维加斯 LAN → LCQ（不含 CC）',
                         '2026 season · Split 1 → EWC → PLQ → Split 2 → Las Vegas LAN → LCQ (no CC)'],
    'scope.cc':         ['', ''],
    'unit':             ['格', 'u'],

    /* ---- ring names ---- */
    'ring.1':           ['第 1 圈', 'Ring 1'],
    'ring.2':           ['第 2 圈', 'Ring 2'],
    'ring.3':           ['第 3 圈', 'Ring 3'],
    'ring.4':           ['第 4 圈', 'Ring 4'],
    'ring.5':           ['第 5 圈', 'Ring 5'],
    'ring.6':           ['终圈 R6', 'Final R6'],

    /* ---- mode A : zone scouting ---- */
    'scout.title':      ['Ring Lab', 'Ring Lab'],
    'scout.h1':         ['实时探圈', 'Zone Scouting'],
    'scout.pageTitle':  ['ALGS 实时探圈 · Ring Lab', 'ALGS Zone Scouting'],
    'scout.sub':        ['', ''],
    'scout.src':        ['{n} 场对局 · {p} 个资源点', '{n} games · {p} POIs'],
    'day.label':        ['第 {n}/{t} 日', 'Day {n}/{t}'],
    'ring.finalDay':    ['决赛日', 'Finals'],
    'scout.hint':       ['滚轮缩放 · 拖拽平移 · 点击放圈', 'Scroll to zoom · drag to pan · click to place'],
    'scout.hintDrag':   ['拖动圆心可微调', 'Drag centre to adjust'],
    'scout.place':      ['放置圈', 'Place rings'],
    'scout.placedNone': ['未放置', 'None'],
    'scout.placeNote':  ['', ''],
    'scout.tol':        ['匹配严格度', 'Match strictness'],
    'scout.tolNote':    ['', ''],
    'scout.target':     ['预测目标', 'Target'],
    'scout.target.final': ['终圈', 'Final ring'],
    'scout.target.next':  ['下一圈', 'Next ring'],
    'scout.targetNote.final': ['', ''],
    'scout.targetNote.next':  ['', ''],
    'scout.pred':       ['终圈 POI 概率', 'Predicted POIs'],
    'scout.matches':    ['相似历史对局', 'Similar matches'],
    'scout.emptyA':     ['在地图上点击放置第 1 圈', 'Click the map to place Ring 1'],
    'scout.emptyB':     ['最多可放到第 5 圈', 'Up to Ring 5'],
    'scout.emptyMap':   ['该地图暂无历史对局', 'No historical games on this map'],
    'scout.emptyFallback': ['历史样本不足，先多放一圈', 'Place another ring to narrow down'],
    'scout.emptyNoMatch': ['暂无匹配的历史对局', 'No matching historical games'],
    'scout.emptyNoMatch2': ['调低严格度或微调圈心', 'Lower strictness or adjust the ring'],
    'scout.emptyMapWhole': ['该地图暂无历史对局', 'No historical games on this map'],
    'scout.layers':     ['图层', 'Layers'],
    'scout.poiNames':   ['资源点名', 'POI names'],
    'scout.poiPolys':   ['区域边界', 'POI outlines'],
    'scout.heat':       ['热点标注', 'Hotspots'],
    'scout.arrowNext':  ['平均拉圈方向', 'Mean pull'],
    'scout.arrowFinal': ['平均终圈方向', 'Mean pull to final'],
    'scout.cursorPoi':  ['圈心 · {poi}', 'centre · {poi}'],
    'scout.cursorFree': ['野区', 'Open ground'],
    'scout.winner':     ['胜者', 'Winner'],
    'scout.finalPoi':   ['终圈', 'Final'],
    'scout.ringsN':     ['{n} 圈', '{n} rings'],
    'scout.replayTitle':['单局回放', 'Match replay'],
    'scout.replayHint': ['可多选 R1–R6 · Esc 关闭', 'Multi-select R1–R6 · Esc close'],
    'scout.placeErr':   ['第 {n} 圈', 'Ring {n}'],
    'scout.noMatch':    ['—', '—'],

    /* ---- mode B : overview ---- */
    'ov.title':         ['Ring Lab', 'Ring Lab'],
    'ov.h1':            ['全图总览', 'Ring Overview'],
    'ov.pageTitle':     ['ALGS 全图总览 · Ring Lab', 'ALGS Ring Overview'],
    'ov.sub':           ['全图真实落点', 'All landings on the map'],
    'ov.view.both':     ['叠加', 'Overlay'],
    'ov.view.circles':  ['仅圈环', 'Rings only'],
    'ov.view.dots':     ['仅落点', 'Dots only'],
    'ov.stat.matches':  ['对局', 'Games'],
    'ov.stat.cover':    ['覆盖资源点', 'POIs hit'],
    'ov.stat.max':      ['最高占比', 'Top share'],
    'ov.stat.top3':     ['热门资源点（点击锁定）', 'Top POIs (click to lock)'],
    'ov.stat.matchesS': ['全部赛区', 'All regions'],
    'ov.stat.matchesS2':['占 {p}% · {n} 场', '{p}% of {n}'],
    'ov.stat.coverS':   ['均 {n} 场/点', '{n} / POI'],
    'ov.poiFreq':       ['资源点频次', 'POI frequency'],
    'ov.emptyA':        ['当前筛选下没有对局', 'No games under these filters'],
    'ov.emptyB':        ['换一张地图、赛段或赛区试试', 'Try another map, stage or region'],
    'ov.emptyBMap':     ['该筛选组合下没有采集到对局', 'No games in this filter'],
    'ov.legendLanding': ['{ring}', '{ring}'],
    'ov.legendSum':     ['<b>{n}</b> 场', '<b>{n}</b> games'],
    'ov.tip.radius':    ['半径', 'radius'],
    'ov.tip.region':    ['赛区', 'region'],
    'ov.tip.centre':    ['中心', 'centre'],
    'ov.tip.inside':    ['区域内', 'inside'],
    'ov.tip.nearest':   ['附近', 'nearby'],
    'ov.reload':        ['刷新数据', 'Reload data'],
    'ov.note':          ['{ring} · {a}/{b} 场', '{ring} · {a}/{b} games'],
    'ov.count':         ['{n} 场 · {p}%', '{n} · {p}%'],
    'ov.reloadFail':    ['重载失败：{msg}', 'Reload failed: {msg}'],

    /* ---- mode B : new IA ---- */
    'ov.hint':          ['滚轮缩放 · 拖拽平移 · 点击落点看单局 · Shift+拖拽框选',
                         'Scroll to zoom · drag to pan · click a dot to replay · Shift+drag to box-select'],
    'ov.mode.heat':     ['热力', 'Heat'],
    'ov.mode.rings':    ['圈环', 'Rings'],
    'ov.mode.dots':     ['落点', 'Dots'],
    'ov.level.final':   ['终圈', 'Final'],
    'ov.sample.on':     ['8 条典型', '8 routes'],
    'ov.sample.off':    ['抽样 8 条', 'Sample 8'],
    'ov.layer.poi':     ['资源点名', 'POI names'],
    'ov.layer.poly':    ['区域边界', 'Outlines'],
    'ov.legendNote':    ['', ''],
    'ov.cond.title':    ['尾圈去向', 'Final destinations'],
    'ov.cond.sub':      ['第 {lvl} 圈在 {poi} 的 {n} 场，最终落在：',
                         '{n} games with Ring {lvl} at {poi} ended at:'],
    'ov.cond.empty':    ['该点位在此圈层没有样本', 'No samples here'],
    'ov.cond.subBox':   ['框选区域第 {lvl} 圈的 {n} 场，最终落在：',
                         '{n} games in the box at Ring {lvl} ended at:'],
    'ov.back.title':    ['反查前圈', 'Earlier rings'],
    'ov.back.sub':      ['终圈在 {poi} 的 {n} 场，第 {lvl} 圈当时落在：',
                         '{n} games ending at {poi} had Ring {lvl} at:'],
    'ov.back.subFinal': ['已锁定终圈在 {poi} 的 {n} 场，切上方按钮反查前 3 圈',
                         '{n} games ending at {poi} — pick Ring 1–3 above to inspect earlier rings'],
    'ov.back.final':    ['看终圈', 'Final'],
    'ov.back.r':        ['看第 {l} 圈', 'Ring {l}'],
    'ov.cond.only':     ['只看这些', 'Only these'],
    'ov.cond.all':      ['全部', 'All'],
    'ov.lock':          ['已锁定', 'Locked'],
    'ov.lock.clear':    ['取消锁定', 'Clear'],
    'ov.box.label':     ['框选区域', 'Box filter'],
    'ov.scale.title':   ['六圈比例', 'Ring scale'],
    'ov.scale.foot':    ['R1→R5 逐层减半，R6 为缩死点', 'R1–R5 halve each round; R6 is a point'],
    'ov.tip.click':     ['点击看单局回放', 'Click to replay match'],
    'ov.tip.matches':   ['{n} 场', '{n} games'],
    'ov.stat.finalS':   ['R5 / R6', 'R5 / R6'],
    'ov.stat.dest':     ['去向数', 'Destinations'],
    'ov.ringsArea':     ['', ''],
    'ov.listHint':      ['点击锁定', 'Click to lock'],
    'ov.flow.note':     ['', ''],

    /* ---- mode A : direction / brief ---- */
    'scout.filter':     ['历史样本范围', 'Sample filter'],
    'scout.explain4':   ['', ''],
    'scout.dirWeight':  ['按拉圈方向加权', 'Direction-weighted'],
    'scout.brief':      ['拉圈简报', 'Pull brief'],
    'scout.brief.none': ['先放 2 圈，方向加权才有意义','Place ring 2 first — direction weighting needs a pull vector'],
    'scout.brief.same': ['同向', 'Same way'],
    'scout.brief.back': ['回拉', 'Pull-back'],
    'scout.brief.side': ['横切', 'Sideways'],
    'scout.brief.dir':  ['走向', 'Direction'],
    'scout.brief.edge': ['切边强度', 'Cut intensity'],
    'scout.brief.steady': ['稳中收圈', 'Steady'],
    'scout.brief.mid':  ['中等拉扯', 'Moderate'],
    'scout.brief.hard': ['强拉切边', 'Hard cut'],
    'scout.brief.dist': ['平均位移约为本圈的 {p}%','mean pull ≈ {p}% of this ring'],
    'scout.brief.n':    ['{n} 场', '{n} games'],
    'scout.blind':      ['未刷圈盲区', 'Cold blind spots'],
    'scout.blind.note': ['', ''],
    'scout.pool.note':  ['{n} 场', '{n} games'],
    'scout.explain5':   ['', ''],

    /* ---- ML probability layer ---- */
    'ml.prob.title':    ['概率分布', 'Probability'],
    'ml.mode.sector9':  ['靶盘 9 区', '9 sectors'],
    'ml.mode.quad4':    ['4 象限', '4 quadrants'],
    'ml.mode.cloud':    ['概率云', 'Heat cloud'],
    'ml.mode.poi':      ['POI 积分', 'By POI'],
    'ml.modeNote.sector9': ['', ''],
    'ml.modeNote.quad4':   ['', ''],
    'ml.modeNote.cloud':   ['白线 50% 核心 · 虚线 80% 覆盖', 'White 50% core · dashed 80%'],
    'ml.modeNote.poi':     ['', ''],
    'ml.prob.note':     ['', ''],
    'ml.panelNote':     ['最高 {top} {p}%', 'Top {top} {p}%'],
    'ml.empty':         ['放圈后显示概率', 'Place a ring to predict'],
    'ml.online':        ['ML 在线', 'ML online'],
    'ml.offline':       ['轻量预测', 'Lite model'],
    'ml.probing':       ['连接模型…', 'Connecting…'],
    'ml.eval.btn':      ['评测成绩单', 'Scorecard'],
    'ml.eval.title':    ['模型评测成绩单', 'Model scorecard'],
    'ml.eval.sub':      ['5 折交叉验证 · 留出测试集', '5-fold CV · held-out test'],
    'ml.eval.dataset':  ['数据集', 'Dataset'],
    'ml.eval.datasetLine': ['2026 全年 {n} 场（4 图，不含 CC）· 网格 {g}×{g}',
                            '2026 season {n} games (4 maps, no CC) · grid {g}×{g}'],
    'ml.eval.ab':       ['时间衰减对比', 'Time-decay ablation'],
    'ml.eval.exp':      ['实验', 'Run'],
    'ml.eval.extraW':   ['Split 1 / EWC 权重', 'Split 1 / EWC weight'],
    'ml.eval.overall':  ['终圈预测成绩（留出测试集）', 'Final-ring prediction (held-out)'],
    'ml.eval.model':    ['模型', 'Model'],
    'ml.eval.sector':   ['扇区', 'sector'],
    'ml.eval.byMap':    ['按地图 · NLL', 'By map · NLL'],
    'ml.eval.byLevel':  ['按圈层 · NLL', 'By level · NLL'],
    'ml.eval.notes':    ['口径说明', 'Notes'],
    'ml.eval.noPaired': ['', ''],
    'ml.eval.missing':  ['成绩单未生成', 'Scorecard missing'],
    'stage.noneOnMap':  ['该地图无此赛段对局', 'No games from this stage on this map'],
    'ml.poi.none':      ['圈内无命名资源点', 'No named POI inside ring'],
    'ml.peak.label':    ['#{n} {name} {p}%', '#{n} {name} {p}%'],
    'ml.peak.noname':   ['#{n} 野区 {p}%', '#{n} Open {p}%'],
    'ml.peak.note':     ['', ''],
    'ml.r5.locked':     ['已锁定 · R5 正中心', 'Locked · R5 centre'],
    'ml.r5.pill':       ['终圈已锁定（R5 正中心）', 'Final locked (R5 centre)'],
    'ml.r5.note':       ['第 5 圈确定后，第 6 圈固定向第 5 圈正中心缩死，不再随机偏移。',
                         'Once Ring 5 is set, Ring 6 always collapses to its exact centre.'],

    /* ---- ring quiz page (app/quiz.html) ---- */
    'qz.h1':            ['猜圈训练', 'Ring Quiz'],
    'qz.pagetitle':     ['ALGS 猜圈训练 · Ring Quiz', 'ALGS Ring Quiz'],
    'qz.src':           ['{n} 场真实对局 · 摆出一个终圈大小的圆',
                         '{n} real games · place a final-ring-sized circle'],
    'qz.set.title':     ['出题设置', 'Setup'],
    'qz.set.map':       ['地图', 'Map'],
    'qz.set.diff':      ['难度', 'Difficulty'],
    'qz.set.layers':    ['图层', 'Layers'],
    'qz.set.poi':       ['资源点名', 'POI names'],
    'qz.set.poly':      ['区域边界', 'POI outlines'],
    'qz.diff.normal':   ['给 R1+R2', 'R1+R2'],
    'qz.diff.hard':     ['仅给 R1', 'R1 only'],
    'qz.stat.title':    ['战绩统计', 'Your record'],
    'qz.stat.n':        ['已练题数', 'Tried'],
    'qz.stat.hit':      ['圈内命中率', 'Inside rate'],
    'qz.stat.streak':   ['当前连胜', 'Streak'],
    'qz.stat.avg':      ['平均得分', 'Avg score'],
    'qz.stat.reset':    ['重置战绩', 'Reset record'],
    'qz.res.title':     ['本题结果', 'This round'],
    'qz.res.next':      ['下一题', 'Next'],
    'qz.res.guide':     ['移动鼠标摆放终圈大小，点击确认',
                         'Move to size your final ring, click to lock'],
    'qz.res.poi':       ['当前资源点：{poi}', 'Over: {poi}'],
    'qz.grade.inside':  ['圈内命中', 'Inside hit'],
    'qz.grade.overlap': ['重叠覆盖', 'Overlap'],
    'qz.grade.offset':  ['偏移', 'Offset'],
    'qz.grade.inside.note':  ['真实缩死点落在你画的圈内',
                              'the real end point fell inside your circle'],
    'qz.grade.overlap.note': ['两个圈有交集', 'your circle overlaps the real one'],
    'qz.grade.overlap.same': ['同属{poi}', 'both in {poi}'],
    'qz.grade.overlap.ratio':['重叠约 {p}%', 'about {p}% overlap'],
    'qz.grade.offset.note':  ['偏了约 {n} 个终圈宽', 'off by about {n} final-ring widths'],
    'qz.score':         ['单题得分', 'Score'],
    'qz.score.unit':    ['分', 'pts'],
    'qz.actual.poi':    ['真实终圈：{poi}', 'Actual final: {poi}'],
    'qz.actual.src':    ['{date} · {stage} · {region} · 胜者 {winner}',
                         '{date} · {stage} · {region} · winner {winner}'],
    'qz.rep.hint':      ['播放缩圈 · Esc 关闭', 'Play shrink · Esc close'],
    'qz.rep.compare':   ['对比', 'Compare'],
    'qz.map.guess':     ['你的终圈', 'Your final'],
    'qz.map.actual':    ['真实终圈', 'Actual final'],
    'qz.map.dot':       ['缩死点', 'End point'],
    'qz.ml.toggle':     ['对照 ML 预测', 'Compare ML'],
    'qz.ml.off':        ['ML 服务离线，暂不能对照', 'ML offline — comparison unavailable'],
    'qz.ml.note':       ['模型在 R1+R2 下的预测', 'Model prediction from R1+R2'],
    'qz.log.title':     ['近期做题记录', 'Recent rounds'],
    'qz.log.empty':     ['还没有做题记录', 'No rounds yet'],
    'qz.log.inside':    ['圈内', 'Inside'],
    'qz.log.overlap':   ['重叠', 'Overlap'],
    'qz.log.offset':    ['偏移', 'Offset'],

    /* ---- shared: shrink animation ---- */
    'replay.play':      ['播放缩圈', 'Play shrink'],
    'replay.pause':     ['暂停', 'Pause'],
    'replay.step':      ['步进', 'Step'],
    'replay.reset':     ['重播', 'Replay'],
    'replay.now':       ['R{a}→R{b} {f}%', 'R{a}→R{b} {f}%'],
    'replay.again':     ['再播一次', 'Play again'],

    /* ---- overview: representative ring ---- */
    'ov.rep.title':     ['代表圈', 'Median ring'],
    'ov.rep.layer':     ['代表圈', 'Median ring'],
    'ov.rep.note':      ['中位圈轮廓', 'Median contour'],
    'ov.rep.tag':       ['{n} 场代表圈', '{n} games median'],
    'ml.next.outline':  ['预测下一圈', 'Predicted next ring'],

    /* ---- overview: map ring-pattern digest ---- */
    'ov.ins.title':     ['本图刷圈规律速览', 'Map ring-pattern digest'],
    'ov.ins.sub':       ['{m} · 按当前筛选的 {n} 场现算', '{m} · computed from {n} games under this filter'],
    'ov.ins.top3':      ['终圈最集中 Top 3', 'Final zone — top 3'],
    'ov.ins.top3.v':    ['{a}、{b}、{c} 合计 {p}%', '{a}, {b}, {c} — {p}% combined'],
    'ov.ins.same':      ['第 1 圈与终圈同半区', 'Ring 1 and final share a half'],
    'ov.ins.same.v':    ['{p}% 不掉头（{n}/{t} 场）', '{p}% hold the half ({n}/{t} games)'],
    'ov.ins.r5':        ['打到第 5 圈就结束', 'Ends at Ring 5'],
    'ov.ins.r5.v':      ['{p}% 停在 R5，{q}% 缩到 R6 缩死点', '{p}% stop at R5, {q}% shrink to the R6 point'],
    'ov.ins.cold':      ['边缘冷区', 'Edge cold zones'],
    'ov.ins.cold.v':    ['{list} 合计仅占 {p}%', '{list} — only {p}% combined'],
    'ov.ins.cold.none': ['没有明显冷区，终圈分布较均匀', 'No obvious cold zone — the finals are spread evenly'],
    'ov.ins.spread':    ['终圈收得多紧', 'How tight the final ring is'],
    'ov.ins.spread.v':  ['终圈半径约为第 2 圈的 {p}%', 'final radius ≈ {p}% of Ring 2'],
    'ov.ins.none':      ['该筛选下没有样本', 'No samples under this filter'],
    'ov.ins.foot':      ['全部数字按当前筛选的真实对局现算', 'Every number recomputed from the games under the current filter'],

    /* ---- scout: certainty grade + exclusion advice ---- */
    'ml.dec.title':     ['确定性评级 & 排除建议', 'Certainty & exclusions'],
    'ml.dec.grade.high':['高确定 · 适合提前抢点', 'High certainty · take the spot early'],
    'ml.dec.grade.mid': ['中等倾向 · 控半区', 'Moderate · hold the half'],
    'ml.dec.grade.low': ['方向发散 · 别赌死点，打边保机动',
                         'Dispersed · do not commit, play the edge'],
    'ml.dec.grade.hold':['圆心不动 · 原地防守', 'Zone holds · defend in place'],
    'ml.dec.top2label': ['Top-2 方向合计', 'Top-2 directions'],
    'ml.dec.ent':       ['方向不确定度', 'Direction uncertainty'],
    'ml.dec.coreBase':  ['圆心不动概率', 'Chance the zone stays'],
    'ml.dec.attack':    ['主攻方向', 'Main direction'],
    'ml.dec.grab':      ['建议抢占', 'Grab these'],
    'ml.dec.hold':      ['优先控住 {dir} 半区，别提前分兵', 'Hold the {dir} half — do not split early'],
    'ml.dec.holdzone':  ['圆心不动概率 {p} — 全队原地压点，别拉圈',
                         'Zone holds {p} — stack the point, do not rotate'],
    'ml.dec.exclude':   ['低概率排除（<{t}%）', 'Excluded (<{t}%)'],
    'ml.dec.exclude.n': ['{list} 合计仅 {p}%，基本可排除',
                         '{list} — only {p}% combined, safely ignored'],
    'ml.dec.exclude.hold': ['圆心不动占 {p}%，没有需要排除的方向',
                            'The zone holds {p}% — nothing to exclude'],
    'ml.dec.exclude.none': ['没有低于 {t}% 的方向，局面仍分散',
                            'No direction under {t}% — the field is still spread'],
    'ml.dec.note':      ['由当前概率场现算，不含人工规则', 'Computed from the current field only'],
    'ml.dec.empty':     ['放一圈后给出评级', 'Place a ring to get a grade'],

    'ml.model.prior':   ['地图先验', 'Map prior'],
    'ml.model.kde':     ['相似度 KDE（旧启发式）', 'Similarity KDE (old heuristic)'],
    'ml.model.tree':    ['LightGBM 网格打分', 'LightGBM grid scorer'],
    'ml.model.mlp':     ['MLP 平滑分支', 'MLP smooth branch'],
    'ml.model.ens':     ['融合 + 温度校准', 'Ensemble + temperature'],

    /* ---- page 4 : 2D tactical replay (app/replay.html) ---- */
    'rp.pageTitle':     ['ALGS 战术回放 · Ring Lab', 'ALGS Tactical Replay'],
    'rp.h1':            ['战术回放', 'Tactical Replay'],
    'rp.sub':           ['942 场 · 60 人全程轨迹', '942 games · all 60 players tracked'],
    'rp.src':           ['{n} 场 · 60 人全程轨迹', '{n} games · 60 players tracked'],
    'rp.loading':       ['加载中…', 'Loading…'],
    'rp.err.load':      ['回放数据加载失败', 'Failed to load replay data'],
    'rp.noIndex':       ['回放索引缺失', 'Replay index not found'],
    'rp.noMatch':       ['该筛选下暂无对局', 'No match in this filter'],
    'rp.empty':         ['先选一场对局', 'Select a match to start'],
    'rp.empty.match':   ['该筛选下暂无对局', 'No match in this filter'],
    'rp.empty.stand':   ['暂无本局数据', 'No team data'],
    'rp.match.unknown': ['未知对局', 'Unknown game'],

    'rp.sec.spec':      ['强队落点教科书', 'Landing textbook'],
    'rp.wolves':        ['只看广州狼队', 'Wolves only'],
    'rp.spec.empty':    ['该图暂无满足样本量的强队落点',
                         'No landing pattern has enough samples on this map'],
    'rp.spec.t5':       ['前五 {p}%', 'T5 {p}%'],
    'rp.spec.win':      ['{w} 鸡', '{w}W'],

    'rp.sec.filter':    ['筛选', 'Filters'],
    'rp.team.ph':       ['搜索战队', 'Search team'],
    'rp.poi.all':       ['全部落点', 'All landings'],
    'rp.allPoi':        ['全部落点', 'All landings'],
    'rp.stage.all':     ['全部', 'All'],
    'rp.stage.s1':      ['Split 1', 'Split 1'],
    'rp.stage.s2':      ['Split 2', 'Split 2'],
    'rp.stage.po':      ['季后赛', 'Playoffs'],
    'rp.stageTag.s1':   ['Split 1', 'Split 1'],
    'rp.stageTag.s2':   ['Split 2', 'Split 2'],
    'rp.stageTag.po':   ['Playoffs', 'Playoffs'],

    'rp.sec.matches':   ['对局', 'Matches'],
    'rp.sec.stand':     ['本局 20 队', 'This game · 20 teams'],
    'rp.stand.team':    ['战队', 'Team'],
    'rp.stand.poi':     ['落点', 'Landing'],
    'rp.stand.pl':      ['名次', 'Place'],
    'rp.stand.pp':      ['排名分', 'Place pts'],
    'rp.stand.focus':   ['设为焦点', 'Focus'],
    'rp.stand.cmp':     ['设为对比', 'Compare'],
    'rp.cmp.on':        ['对比', 'VS'],
    'rp.cmp.off':       ['取消', 'Off'],
    'rp.cmp.tip':       ['点选设为焦点队，按钮设为对比队',
                         'Click a row to focus, use the button to compare'],

    'rp.sec.layers':    ['显示图层', 'Layers'],
    'rp.layer.poi':     ['落点名', 'POIs'],
    'rp.layer.poly':    ['落点范围', 'Areas'],
    'rp.layer.allNames': ['全队简称', 'All tags'],
    'rp.layer.final':   ['终圈', 'Final'],
    'rp.layer.ml':      ['ML 终圈', 'ML zone'],
    'rp.layer.trail':   ['尾迹', 'Trails'],
    'rp.trail.90':      ['90 秒', '90 s'],
    'rp.trail.all':     ['全程', 'Full'],
    'rp.trail.off':     ['关闭', 'Off'],

    'rp.tab.browse':    ['选局', 'Matches'],
    'rp.tab.lobby':     ['本局', 'Lobby'],
    'rp.clearFilter':   ['清空', 'Clear'],
    'rp.sort.best':     ['按排名', 'Best'],
    'rp.sort.latest':   ['最新', 'Latest'],
    'rp.zoomRing':      ['追圈', 'Zone'],
    'rp.share':         ['复制链接', 'Share'],
    'rp.copied':        ['已复制', 'Copied'],
    'rp.phase.drop':    ['落地搜刮', 'Drop'],
    'rp.phase.wait':    ['等待 R{l}', 'Pre-R{l}'],
    'rp.phase.shrink':  ['R{l} 缩圈中', 'R{l} closing'],
    'rp.phase.end':     ['终圈决战', 'Endgame'],

    'rp.play':          ['播放', 'Play'],
    'rp.pause':         ['暂停', 'Pause'],
    'rp.speed':         ['倍速', 'Speed'],
    'rp.spd.2':         ['2x', '2x'],
    'rp.spd.5':         ['5x', '5x'],
    'rp.spd.10':        ['10x', '10x'],
    'rp.spd.20':        ['20x', '20x'],
    'rp.spd.40':        ['40x', '40x'],
    'rp.fit':           ['复位', 'Fit'],
    'rp.jump.drop':     ['落地', 'Drop'],
    'rp.jump.r1':       ['R1', 'R1'],
    'rp.jump.r2':       ['R2', 'R2'],
    'rp.jump.r3':       ['R3', 'R3'],
    'rp.jump.r4':       ['R4', 'R4'],
    'rp.jump.r5':       ['R5', 'R5'],
    'rp.jump.r6':       ['R6', 'R6'],
    'rp.time':          ['{a} / {b}', '{a} / {b}'],

    'rp.alive':         ['存活', 'Alive'],
    'rp.aliveN':        ['{n}/20 存活', '{n}/20 alive'],
    'rp.aliveFull':     ['{sq}/{sqt} 队 · {pl}/{plt} 人', '{sq}/{sqt} squads · {pl}/{plt} alive'],
    'rp.kill':          ['淘汰', 'Eliminated'],
    'rp.win':           ['吃鸡', 'Won'],

    'rp.ml.off':        ['ML 叠层关闭', 'ML overlay off'],
    'rp.ml.on':         ['ML 叠层开启', 'ML overlay on'],
    'rp.ml.calc':       ['正在计算终圈', 'Computing final ring'],
    'rp.ml.ready':      ['ML 终圈就绪 · 基于 R1–R{k}', 'ML final ring ready · from R1–R{k}'],
    'rp.ml.fail':       ['ML 叠层不可用', 'ML overlay unavailable'],

    'rp.pause.banner':  ['裁判暂停中 {a}–{b}', 'Match paused {a}–{b}'],
    'rp.pause.skip':    ['跳至恢复', 'Skip to resume'],
    'rp.pause.toast':   ['已跳过裁判暂停 {a}–{b}（{d}）', 'Skipped admin pause {a}–{b} ({d})'],
    'rp.pause.legend':  ['裁判暂停', 'Admin pause'],

    'rp.kf.down':       ['击倒', 'knocked'],
    'rp.kf.kill':       ['击杀', 'eliminated'],
    'rp.kf.rev':        ['拉起', 'revived'],
    'rp.kf.revd':       ['被拉起', 'revived'],
    'rp.kf.die':        ['阵亡', 'eliminated'],
    'rp.kf.resp':       ['复活', 'respawned'],
    'rp.kf.elim':       ['全队淘汰', 'Squad eliminated'],
    'rp.kf.evacRide':   ['起伞·坐飞 {n}人', 'Evac ({n} flew)'],
    'rp.kf.evacNo':     ['起伞·未坐', 'Evac (unused)'],
    'rp.evac.pinRide':  ['起伞·飞', 'Evac'],
    'rp.evac.pinNo':    ['起伞·未坐', 'Evac (no)'],

    'rp.legend.team':   ['本队', 'Own team'],
    'rp.legend.rival':  ['对手', 'Rivals'],
    'rp.legend.ring':   ['当前圈', 'Current ring'],
    'rp.legend.trail':  ['移动尾迹', 'Movement trail'],
    'rp.leg.focus':     ['焦点队', 'Focus team'],
    'rp.leg.other':     ['其余战队', 'Other teams'],
    'rp.leg.next':      ['下一圈', 'Next ring'],
  };

  /* ---- league / region labels come from the data payload ---- */
  const L = global.localStorage;
  const params = new URLSearchParams(location.search);

  function readLang() {
    const q = (params.get('lang') || '').toLowerCase();
    if (q === 'zh' || q === 'en') return q;
    try {
      const s = (L.getItem('algs.lang') || '').toLowerCase();
      if (s === 'zh' || s === 'en') return s;
    } catch (e) { /* private mode */ }
    return 'zh';
  }

  let lang = readLang();
  const listeners = [];

  function t(key, vars) {
    const row = DICT[key];
    let s = row ? row[lang === 'en' ? 1 : 0] : key;
    if (vars) for (const k in vars) s = s.split('{' + k + '}').join(vars[k]);
    return s;
  }

  function setLang(next, opts) {
    if (next !== 'zh' && next !== 'en') return;
    lang = next;
    try { L.setItem('algs.lang', next); } catch (e) { /* ignore */ }
    if (opts && opts.reload === false) {
      applyStatic();
      for (const fn of listeners) fn(next);
      document.documentElement.lang = next === 'en' ? 'en' : 'zh-CN';
      return;
    }
    // A full reload is the only way to guarantee nothing is half-translated.
    const u = new URL(location.href);
    u.searchParams.set('lang', next);
    // keep the map the user is looking at instead of falling back to the default
    let map = '';
    try { map = L.getItem('algs.map') || ''; } catch (e) { /* ignore */ }
    if (map) u.searchParams.set('map', map);
    location.replace(u.toString());
  }

  function applyStatic(root) {
    const scope = root || document;
    for (const el of scope.querySelectorAll('[data-i18n]')) {
      el.textContent = t(el.dataset.i18n);
    }
    for (const el of scope.querySelectorAll('[data-i18n-html]')) {
      el.innerHTML = t(el.dataset.i18nHtml);
    }
    for (const el of scope.querySelectorAll('[data-i18n-title]')) {
      el.title = t(el.dataset.i18nTitle);
    }
    for (const el of scope.querySelectorAll('[data-i18n-placeholder]')) {
      el.placeholder = t(el.dataset.i18nPlaceholder);
    }
    document.documentElement.lang = lang === 'en' ? 'en' : 'zh-CN';
  }

  function ringName(l) {
    if (l >= 6) return t('ring.6');
    return t('ring.' + l);
  }

  /* ---- compass helper for the pull-direction readout ---- */
  const DIR8 = {
    zh: ['东', '东南', '南', '西南', '西', '西北', '北', '东北'],
    en: ['E', 'SE', 'S', 'SW', 'W', 'NW', 'N', 'NE'],
  };
  function dir8(dx, dy) {
    const i = (Math.round(Math.atan2(dy, dx) / (Math.PI / 4)) + 8) % 8;
    return DIR8[lang === 'en' ? 'en' : 'zh'][i];
  }

  function poiName(p) {
    if (!p) return '—';
    if (lang === 'en') return p.name || p.poi || '—';
    return p.name_zh || p.name || p.poi_zh || p.poi || '—';
  }

  /* POI from a match ring record: {poi, poi_zh} */
  function ringPoi(r) {
    if (!r) return '—';
    if (lang === 'en') return r.poi || '—';
    return r.poi_zh || r.poi || '—';
  }

  function mapName(m) {
    if (!m) return '—';
    return lang === 'en' ? (m.name_en || m.name_zh) : (m.name_zh || m.name_en);
  }

  /* stage_tag -> label straight from the data payload (7 2026 stages) */
  function stageName(id) {
    const tags = (global.RING_SCOPE && global.RING_SCOPE.stage_tags) || [];
    const it = tags.find(x => x.id === id);
    if (it) return lang === 'en' ? it.en : it.zh;
    return leagueName(id);
  }

  /* "Day 3 / 10" instead of the scraped (wrong) Finals label */
  function dayLabel(m) {
    if (!m || !m.day) return '';
    const total = m.n_days || 1;              // NB: must not shadow t()
    const mm = /^Day(\d+)$/.exec(m.day);
    if (mm && total > 1) return t('day.label', { n: +mm[1], t: total });
    return m.day === 'Finals' ? t('ring.finalDay') : m.day;
  }

  function leagueName(id) {
    const d = global.RING_SCOPE && global.RING_SCOPE.leagues;
    const it = d && d.find(x => x.id === id);
    if (it) return lang === 'en' ? it.en : it.zh;
    return id;
  }

  function regionName(id) {
    if (!id || id === 'all') return t('region.all');
    const d = global.RING_SCOPE && global.RING_SCOPE.regions;
    const it = d && d.find(x => x.id === id);
    if (it) return lang === 'en' ? it.en : it.zh;
    return id;
  }

  /* ---- page navigation that keeps lang + map ---- */
  function go(page) {
    const u = new URL(page, location.href);
    u.searchParams.set('lang', lang);
    let map = '';
    try { map = L.getItem('algs.map') || ''; } catch (e) { /* ignore */ }
    if (map) u.searchParams.set('map', map);
    location.href = u.toString();
  }

  function paramMap() {
    return params.get('map') || '';
  }

  function storedMap() {
    try { return L.getItem('algs.map') || ''; } catch (e) { return ''; }
  }

  function rememberMap(code) {
    try { L.setItem('algs.map', code); } catch (e) { /* ignore */ }
  }

  global.I18N = {
    get lang() { return lang; },
    get isZh() { return lang !== 'en'; },
    t, setLang, applyStatic, ringName, poiName, ringPoi, mapName, dir8,
    leagueName, regionName, stageName, dayLabel,
    go, paramMap, rememberMap, storedMap,
    onChange(fn) { listeners.push(fn); },
  };
})(window);