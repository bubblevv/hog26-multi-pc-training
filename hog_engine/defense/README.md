# 2.6 速猪单牌与组合解场

只用 [固定八张牌](../../deck.json)。每次敌方出牌后 21 刻，查看四张手牌、下一张、圣水、已亮的敌牌、己方已出牌和场上单位等信息。排序网络给合法候选排优先级，RoyaleSim 在同一起手的两个席位推演短名单。正式对照每次最多接受 8 套合法出牌，含留费。候选池和预算有限，结果是已比较方案中的较优解。

## 黄金落点单牌试训

打开[黄金落点与解牌](../../output/hog_engine/hog26_defense_golden_1229/黄金落点与解牌.html)。默认先看野猪骑士外侧桥头。换手牌时看点位是否相同，双方费用、第五张和种子也会随场景改变。原席与换边则保持同一场景。点击「查看模型抽查」可比较同样最多 8 套合法方案的模型排序与固定顺序。之后再看正式独立验收。

[落点生成器](golden.py)只统计真人训练分区的对手出牌，按速猪在下方统一方向，合并左右镜像和不同形态。按用途筛选后优先使用对应格的高频点，部分牌指定冲桥、分路、沉底等不同打法。表中的次数是观察值，不保证该点最优。样本不足时使用预设点。每个点位都交给引擎核对两席回执。来源、各牌样本量和每对镜像格的使用次数保存在 [golden.json](golden.json)。只有更新源数据时才需重新运行 `python -B -X utf8 -m hog_engine.defense.golden`。

## 桥头野猪卡位专项

`bridge_pair.py` 为单张基础野猪的精确桥头格训练独立旁路排序模型，不改通用 `single.npz` 或整局冠军。它要求冰人和小骷髅都在当前四张手牌内，固定 10 费、16 级、公主塔；每次出牌后仍按引擎结算，并比较两席塔损和用费。训练用 32 组，开发 8 组，留出 16 组；训练和留出复用 4 种预设起手顺序，留出种子未参与拟合，但尚未覆盖全新的起手组合。可从新输出目录重建：

```powershell
python -B -X utf8 -m hog_engine.defense.bridge_pair --out output/hog_engine/hog26_hog_bridge_pair_repro --epochs 80
```

当前权重与逐组记录在 [`hog26_hog_bridge_pair_timing_1229`](../../output/hog_engine/hog26_hog_bridge_pair_timing_1229/README.md)。验收留出集的 16 组中，旁路模型 16 组均选出 3 费路线并守到两席零塔损；通用单牌模型在同一候选集上 10 组零损、平均最坏一席塔损 190.12、平均用费 6.875。两条路线不同：左桥在第 1.05 秒下小骷髅 `(3,10)`，50 毫秒后冰人 `(3,10)`；右桥在第 2.00 秒下冰人 `(16,10)`，50 毫秒后小骷髅 `(14,11)`。

这里的“同帧”不能按本地模拟器直接复现：RoyaleSim 不接受同一模拟刻对同一玩家提交两张牌，训练使用最短可执行间隔 50 毫秒。另将桥头点击格横向偏一格或向场内偏一格作压力检查，32 组中只有精确左右桥头格的 8 组零损。因此该模型目前只覆盖敌方野猪落在 `(1,17)` 或 `(16,17)`、且两张牌都在手的场景；它不能替代其他野猪点位的通用解法。

```powershell
$d = 'output/hog_engine/hog26_defense_golden_1229'
$env:OPENBLAS_NUM_THREADS = '1'
$env:OMP_NUM_THREADS = '1'
python -B -X utf8 -m hog_engine.defense.data --out $d --jobs 10 --budget 10 --blocks 2
python -B -X utf8 -m hog_engine.defense.fit --out $d --stage 1 --blocks 2 --epochs 20
python -B -X utf8 -m hog_engine.defense.golden_report --out $d --blocks 2 --check --jobs 8
```

每个分块有每种形态的 10 种不同起手。试训使用前两个分块，权重保存在 `pilot-1-2.npz`。抽查从后续训练区取 8 张常见敌牌各 12 组，每个训练点各 2 组。不读正式留出集。继续全量时在同一目录保持预算和数据签名不变，先用 `--blocks 6` 生成其余分片，再做全量拟合。正式验收需重新运行下方流程，不能直接套用原目录的分数。

训练分片的 `overflow_milli[方案][席位]` 依次为速猪和敌方溢出的千分之一费，从第一个脚本动作算到威胁清完。统计只计自然回费，用引擎实际费率和封顶前后余额估算，不含采集器等额外产费的溢出。整局统计按决策间隔估算，决胜扣血阶段除外。等待也可能是合理选择，记录不改变单牌选优规则。

## 用本机存档试牌

从项目根目录运行。默认目录为 `output/hog_engine/hog26_defense_exact_1229/`。使用双击入口见[本机复盘](../../tools/hog_lab/README.md)。命令行可单独指定每张敌牌、手牌和圣水。

```powershell
python -B -X utf8 -m hog_engine.defense.practice --mana 9300 --play 0:royal-giant:3:17 --budget 80
python -B -X utf8 -m hog_engine.defense.practice --deal 3,1,2,4,5,0,6,7 --mana 7607 --play 0:royal-giant:3:17 --play 45:bats:14:17
python -B -X utf8 -m hog_engine.defense.practice --play 0:giant:3:21 --play 44:musketeer:3:17 --play 81:zap:3:7
```

- `--deal` 按起手四张、下一张和后三张填满速猪八张牌。0 到 7 依次代表野猪骑士、火枪手、戈仑冰人、加农炮、骷髅兵、冰雪精灵、火球和复仇滚木。可直接用卡表中文名或英文键。每次规划只用当时四张和过牌可得的下一张。未抽到的牌不能先打。
- `--play` 每次添加一张敌牌，格式为 `刻:牌名[:形态]:x:y`，例如 `0:皇家巨人:ev1:3:17`。可用形态为 base、ev1、hero，以卡表为准。从 0 刻起，每刻 0.05 秒。按速猪在下的视角，左下角格为 (0, 0)，右上角格为 (17, 31)。坐标是点击格，实际部署由引擎判定。
- `--mana` 按千分之一费填初始圣水。敌方起始 10 费。双方 16 级，使用公主塔，未启用主动技能。`--budget` 默认 8。调整预算会改变每一次亮牌时的搜索，不能和正式评测混报。
- 命令行把多张敌牌当作连续进攻。单牌表中的镜像、克隆、圣水收集器需要前置出牌，单牌验收只在最后一张亮出后开始决策。要复现这三类的单牌口径，请用复盘页的「单牌」。

## 自动错题闭环第一课

`distill.py` 先处理一个具体的速猪问题。沉底巨人已经出现、加农炮在四张手牌里时，模型是否应该立即架炮，还是保留加农炮等待推进。它从巨人训练分片建立错题，把一组晚架炮时间网格加入同一起手的两个席位，由 RoyaleSim 复算并记录塔损、用费和参防结果。

训练和开发起手来自训练分片的不同区间，巨人测试分片只用于最后验收。拟合出的 `timing-pilot.npz` 是旁路模型，不能直接替换 `single.npz` 或整局冠军。只有在新的起手上稳定优于冻结模型并且没有明确退步时，才继续做整局接入。

在项目根目录运行下面的命令。

```powershell
$d = 'output/hog_engine/hog26_distill_timing_1229'
$env:OPENBLAS_NUM_THREADS = '1'
$env:OMP_NUM_THREADS = '1'
python -B -X utf8 -m hog_engine.defense.distill --out $d --epochs 15
```

结果保存在 `coach-queue.json`、`timing-pilot-fit.json` 和 `timing-evaluation.json`。`README.md` 会列出冻结模型、增加候选后的模型和旁路小模型在未参与拟合起手上的逐项对照。没有达到门槛时只保留错题和旁路权重，不晋级冠军。

第一波真实教师数据可单独生成。

```powershell
python -B -X utf8 -m hog_engine.defense.real_wave --out $d
```

`real-wave.json` 只记录训练回放中实际发生的对手巨人后接加农炮事件、压缩刻时差、历史出牌和实际点击格。回放没有完整手牌快照，因此它用于确定蒸馏问题和候选时间分布，最终标签仍需由同一起手换边的 RoyaleSim 复算。

## 最优解如何判定

1. 优先降低换边后较高的己方塔损，再比较两席塔损之和。塔损涵盖三塔，包含敌方部队退场后的弹道、法术和持续扣血。防守从出牌推进到第一次威胁结清。对方塔攻击我方推进部队不延迟清场。
2. 在塔损打平时，分别比较两席中较低的综合值、两席总值、最后才比最高用费。单席综合值为参防残兵血量（上限 2,500）加每个至少半血的参防残兵 220 分，加清场后打塔伤害（上限 3,000）的 0.6 倍，减每费 225 分。这些系数是可复算的取舍假设。只有曾锁定或被敌方非塔单位锁定、清场时仍存活的己方参防部队计入血量。加农炮和野猪不计入。
3. 在有参防残兵且没有后置出牌时，清场后新增的敌塔损失计为反打。它是这条路线的总效果，不能归因到某个单兵。打塔总量也包括清场前的伤害。
4. 补猪单独复算。两席均须有至少半血的参防部队，野猪已在手，留费至少 2 费，同一时刻、同侧能下猪，且两席都不增加我方塔损并提高打塔量。另用同一张敌牌在同一时刻和位置拦截两条路线，记录补猪相对留猪的收益。拦截只用于复盘，不参与前面的选牌。

## 重建与核验

以下为独立重建示例。使用新的目录可保留旧结果。先检查每一步的退出状态，再进入下一步。模型训练依赖本机数值表、RoyaleSim 0.1.76 与冻结的 `hog26_specialist_warmup_1228/specialist.npz`。不要改动正在生成分片时的卡表和签名源文件。

```powershell
$d = 'output/hog_engine/hog26_defense_replica'
$env:OPENBLAS_NUM_THREADS = '1'
$env:OMP_NUM_THREADS = '1'
python -B -X utf8 -m hog_engine.defense.data --out $d --jobs 8
python -B -X utf8 -m hog_engine.defense.fit --out $d --stage 1
python -B -X utf8 -m hog_engine.defense.combos --out $d --jobs 6
python -B -X utf8 -m hog_engine.defense.chains --out $d --jobs 6
python -B -X utf8 -m hog_engine.defense.fit --out $d --stage 2
python -B -X utf8 -m hog_engine.defense.evaluate --out $d --stage 1 --jobs 6
python -B -X utf8 -m hog_engine.defense.audit --out $d --stage 1 --jobs 6
python -B -X utf8 -m hog_engine.defense.positions --out $d --jobs 6
python -B -X utf8 -m hog_engine.defense.hands --out $d --jobs 4
python -B -X utf8 -m hog_engine.defense.evaluate --out $d --stage 2 --jobs 6
python -B -X utf8 -m hog_engine.defense.audit --out $d --stage 2 --jobs 6
python -B -X utf8 -m hog_engine.defense.review --out $d --stage 1 --jobs 6
python -B -X utf8 -m hog_engine.defense.review --out $d --stage 2 --jobs 6
python -B -X utf8 -m hog_engine.defense.report --out $d --stage 1 --labels --jobs 6
python -B -X utf8 -m hog_engine.defense.report --out $d --stage 2 --labels --jobs 6
python -B -X utf8 -m hog_engine.defense.report --out $d --stage 1
python -B -X utf8 -m hog_engine.defense.report --out $d --stage 2
```

| 阶段 | 学习与验证 | 读什么 |
| --- | --- | --- |
| 单牌 | 188 种形态，每种 60 组。训练使用该卡牌的 6 个黄金落点，各 10 组，另留 4 个落点和 10 种四张起手。普通进攻牌使用左右路的桥头与后排点，建筑和攻城建筑保留中线拉扯点，法术和直达牌使用塔侧目标点。每种形态合计遍历全部 70 种四张组合。 | `single-source.json`、`single-fit.json`、`single.npz` |
| 组合 | 48 种双牌或三牌进攻，各 60 组。第一张用冻结单牌模型。每次后续亮牌保留已出步骤，重新比较留费、续守、换路或分路。拟合时混入一部分单牌样本。 | `combo-source.json`、`combo-fit.json`、`combo.npz` |
| 连续决策复核 | 只给出第一张敌牌，用原单牌模型重算第一轮。逐次对照下一次亮牌前实际打出的牌、时刻、落点和顺序。三牌进攻还会核对第二次选出的方案。只有所有分片通过才写总表。 | `chains.json` |
| 验收 | 每种形态或组合另外 10 组，额外 12 种组合只做测试。相同起手换边。试验单元是成对场景。 | `stage-1-audit.json`、`stage-2-audit.json` |
| 只改落点 | 每种形态固定两组起手，每组移到另外三个测试位置，比较原样照搬和重新选牌。 | `positions.json` |
| 只换一张手牌 | 每种形态选两组留出起手，把一张起手与第五张互换，两种四张组合都在留出集。另将不可见的后三张倒序，检查当前可见状态、模型首选及双席推演选择不变。 | `hands.json` |
| 诊断 | 对有塔损的方案仅扩搜最后一次决策，同时检查可补猪路线受拦截后的结果。不回填训练或八套候选的正式成绩。 | `stage-1-review.json`、`stage-2-review.json` |
| 复核 | 核对分片摘要、父权重、种子隔离、已出手步骤和换边结果。统计两席同时达成零损、保留至少半血参防部队和清场后打塔的组数。 | `stage-1-verified.json`、`stage-2-verified.json` |

单牌评测统一用 `evaluate.held_out`。原版对照的钻机有一次点击修正。新表已直接排除会重叠的钻机点位。两席原始回执见各自目录的 `verified-deployments.json.gz`。组合的「只守首波」对照只打出第二张敌牌亮出前已经执行的步骤，其后不再出牌。

落点和手牌实验复用留出种子，不计入独立验收组数。换牌实验在查看胜负前按牌序选两组。若原下一张与起手任一张互换都会落入该形态的训练集，先从队列中选一张能满足留出条件的牌放在第五位，再建立对照。两种情况的后续三张均保持一致。

训练样本每十组抽一组作开发集，用排序交叉熵选择轮数，再以全部训练样本从同一起点重拟合。开发集前五命中率表示搜索标签在排序前五内的比例。正式单牌对照是无模型的固定顺序搜索，组合对照是后续仍用单牌模型，两者与待检验模型使用相同的合法推演上限。冻结的真人预训练模型限制到相同可用手牌范围、关闭主动技能，按半秒重新查询，保留其进攻出牌。脚本推演只能说明本批局面下的表现。
