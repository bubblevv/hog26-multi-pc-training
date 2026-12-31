# 2.6 费速猪专家训练指南

**己方只练[2.6 费速猪固定八张牌](../deck.json)。** 真人回放用于学习速猪的决策，其他卡组用于训练速猪应对不同对手。选模只看速猪一方的表现。接手前从[项目大纲](PROJECT_OUTLINE.md)核对当前专项、推荐模型和验收标准。

一次训练先选定一个具体问题。例如练速猪防皇家巨人时，记录加农炮拉扯、火枪手留费和守住后下猪的时机，再检查下波能否继续守住。逐步行为需要重放核对，常规评测报告提供整局结果和操作计数。

在项目根目录运行。电脑专项模型用本地 RoyaleSim 0.1.76 对战，使用 Python 3.11、NumPy 和 [分级训练](LADDER_TRAINING.md) 同一份卡表。电脑训练和评测无需启动 MuMu。已有原生存档时只读迁入模型，专项模型不能直接交给旧的 49 动作入口使用。

## 电脑离线专项

多台电脑协作时先看[单炮拉住冰猪后接飞桶](MULTI_PC.md)。`distributed_reserve.py` 可在新克隆上独立生成专项策略。各机不必复制历史存档，也不要共同写入下面的既有运行目录。

只在本机用 RoyaleSim 和已有回执。先看[电脑专项记录](../output/hog_engine/hog26_pc_1231/README.md)。下方提到的原生命令只供历史追溯，默认不执行。电脑回放入口为 [8773 对局库](http://127.0.0.1:8773/matches?collection=pc)。若服务已经停止，在项目根目录运行 `python -B -X utf8 -m tools.hog_lab.serve --matches --no-browser --port 8773 --idle-minutes 240`。对局仅保存牌序、落点和分席结算。

固定开局最新策略看 `hog26_pc_1231/windows/last/royal/cycle/last`。入口为 `offline_full_cycle.respond(public)`，按 `offline_exam.execute` 的方式在每次指定观察刻读取实际手牌、下一张和费用。每手回补可能间隔 20 刻，暂时空的卡槽不能推定已回手。开王看 `activation`，同路绕炮看 `push`。留费、抢桥、反打依次看 `pressure`、`pressure/counter`、`pressure/transition` 及其 `bridge` 和 `followup` 子目录。进攻先看已亮出的炮位，当次选招不可读对手后续牌。抢桥策略只用于先攻，清场后出猪继续按 transition 策略，不能把两次下猪合并改点。电脑圣水按千分之一费记，满费归零小数余量。

攻略 68 题先看[验收记录](../output/hog_engine/hog26_pc_1231/lessons/README.md)。按可见敌方出牌、自己的已出牌和手牌选招。训练和验收使用相同课题、不同完整牌序。普通防守要求零损，开王单列国王塔损，绕炮要求敌炮存活时野猪敲到同路塔。护枪提前出牌与原题锁定前置动作分开记录。残局的法术伤害由本版本双方 16 级的单法术与不出牌对照测出，不能跨等级照搬。

以下模块仅在电脑运行。已有分块会按版本复核，缺失分块会在本机补算。更改策略时另建运行目录，保留原始回执和旧版对照。

```powershell
python -B -X utf8 -m hog_engine.defense.offline_counter_exam
python -B -X utf8 -m hog_engine.defense.offline_transition_exam
python -B -X utf8 -m hog_engine.defense.offline_bridge_exam
python -B -X utf8 -m hog_engine.defense.offline_followup
python -B -X utf8 -m hog_engine.defense.offline_attack_examples
python -B -X utf8 -m hog_engine.defense.offline_full_cycle
python -B -X utf8 -m hog_engine.defense.offline_eighth_matches
python -B -X utf8 -m hog_engine.defense.offline_escort_guard
python -B -X utf8 -m hog_engine.defense.offline_escort_recheck
python -B -X utf8 -m hog_engine.defense.offline_escort_trace
python -B -X utf8 -m hog_engine.defense.offline_escort_angles
python -B -X utf8 -m hog_engine.defense.offline_angle_exam
```

## 八卡技巧与名场面

[本轮记录和验收口径](../output/hog_engine/hog26_tactics_1230/README.md) · [原生对战平台](http://127.0.0.1:8776/matches) · [题库](../hog_engine/skillbook.py) · [选招](../hog_engine/tactics.py)

**最近的离线复核。** 从项目根目录运行以下命令，不启动设备。输出文件已经存在时核对内容，不覆盖不同版本。先从训练分区重建第十轮连续防守与开王策略，再重建第十一轮任意起手补防。仅运行 `tactic_specialist.build` 取到的是较早的基础版。

```powershell
$o='output/hog_engine/hog26_tactics_1230'
python -B -X utf8 -m hog_engine.tactic_certify --hands --library --report "$o/v11/verified.json"
python -B -X utf8 -m unittest test_hog_hands test_hog_tactics test_hog_specialist_actions test_hog_activations test_hog_reserve test_hog_sequences
```

在[任意起手示范](http://127.0.0.1:8776/matches?collection=hands&quick=1&id=full-native-16-skill-hand-hog-recheck-1962101234&seat=1&tick=10&play=0)查看「看旧策略」「换边」「对照不补牌」。[选招入口](../hog_engine/tactic_specialist.py)使用 `respond(model, history, hand, raw, next_card=draw)`，参数为单波截至最后一手公开落牌的历史、当前四张牌、以万分之一费计的圣水、可见的下一张。每手用 `(刻, 敌方为1, 卡, x, y)`，敌牌用英文短名，己方按 `deck.json` 从 0 编号。每秒 20 刻。只传给策略可见的下一张，执行前检查实际回手。未提供下一张时保留原来的固定题入口。中路气球和电龙开王额外用 `activate=True`。任意起手的 70 种组合不含四张牌显示次序的排列，每种只抽一条后续队列，固定落点和初始 7.602 费。两席都零塔损且清场才算通过。

训练从公开的双方出牌序列提取相对时间和落点。每个已见局面比较多种落点、时序及不补牌的两席代价。先按训练均值排序，再用己方当前四张牌、费用和可恢复圣水过滤。未识别局面返回无匹配。没有读取敌方起手或后续队列。前置出牌属于题设，计费分开。更换起手、队列和种子检验的是同一脚本下的执行与稳定性，不能说明已经学会任意落点。查阅报告时需要看具体选招。

复现时选用新目录，避免覆盖已经验收的样本。下面使用 0 号专用实例。最后一行只读取本地报告，可以在不启动实例时复核。指定 `--publish-mumu 0` 才会独立复算每题每路第一组的模型和不补牌对照，四次复算都通过后发布至共用对局库。不要与 2 号原生播放同时运行。

```powershell
$out='output/hog_engine/hog26_tactics_repro'
python -B -u -X utf8 -m hog_engine.tactic_train --out $out --mumu 0 --train 2 --start 10 --test 3
python -B -X utf8 -m hog_engine.tactic_review --out $out --start 10 --rounds 3 --report "$out/checked.json"
```

训练序号 0 至 99，开发序号 0 至 99，验收序号 0 至 99，各占互不相交的种子段。第一轮已看过验收序号 0 至 2。训练时不许从验收局面提取最佳动作。浏览器点「专项」查看各题，再点「对照不补牌」和「换边」保持同一时刻。带 `quick=1` 的地址只看指令，原生播放才会调用客户端。

## 高手蒸馏与原生离线验收

当前要判断速猪先下猪还是留费防守，以及转回第二座加农炮是否及时。用 [原生蒸馏入口](../hog_engine/native_distill.py) 将真人胜局与专项教师的选牌分布迁入 49 动作策略。复现参数与各批读数见[本轮记录](../output/hog_engine/hog26_native_distill_live_1230/README.md)。本机冻结起点为 `mumu_native_20261226`，候选另存为运行目录下的 `distilled.npz`，不会改写冠军。

- `--native-anchors --anchor-deals N` 使用专用 0 号实例的无画面原生结算，采集冻结模型在实际手牌、费用和可用动作下的决策。每组按同起手、同队列换边核验。只指定 `--anchor-deals` 时走电脑模拟，不能把它计作原生采样。
- `--record` 从已有候选做原生换边对照并保存指令。原陪练会在 4.8 费时先出付得起的牌。加 `--reserve-rg` 时陪练手里有皇家巨人就攒到够费，再按原脚本选牌。两种脚本分别存档。同一种子的重复试验不能增加独立样本数。
- `--review` 在不开设备时交叉核对指令与结算报告，打印两席首处分歧、皇家巨人、加农炮和野猪骑士的出牌刻及终局。复核留费陪练时也加 `--reserve-rg`。查看皇家巨人实际出现次数后再评价补防。已检查过的起手只用于诊断。
- [对局库](http://127.0.0.1:8775/matches)默认只读指令，搜索「蒸馏」、模型前六位或「留费陪练」。点「从这里原生播放」才启动独立的 2 号播放实例。两个席位共用小型 JSON，回放不读取模型。

## 对手先手的开局解牌

双击[速猪开局复盘.cmd](../速猪开局复盘.cmd)后选敌牌、点位和手牌。点「模型解」「参考解」「不出牌」比较同一组的结果，点「换边」保持手牌、队列、双方初始费用和敌方脚本。复盘时间从对方落牌起算。模型看到敌方首牌后在第 21 刻开始应对。下一张只显示一张。

[开局试训器](../hog_engine/defense/opening.py)只取对方严格先于速猪出牌的真人训练视角，左右合并后每张牌最多取 3 对，各至少 4 次。手牌和费用由推演设定，敌方使用基础形态，初始 10 费，第一手后不再补牌。每点 8 组拟合和 4 组抽查分别来自互不重叠的 50 种和 20 种四张手牌组合。抽查仍用已见点位，不能代替正式评测。参考解在最多 16 个合法候选里依次比较两席最高塔损、总塔损、费用和残兵反打价值。溢费只统计到清场。

已有存档可直接播放。要独立复现实验，使用单独的输出目录，保留回放服务读取的 `output/hog_engine/hog26_opening_first_1229/`。

```powershell
python -B -X utf8 -m hog_engine.defense.opening --jobs 8 --out output/hog_engine/hog26_opening_repro
python -B -X utf8 -m unittest test_opening
```

## 先练单牌不同落点，再练连续组合

原版双阶段对照目录为 `output/hog_engine/hog26_defense_exact_1229/`。先看 `single-fit.json` 和 `combo-fit.json` 中的权重摘要、父模型和选中轮次，再看 `stage-1-audit.json` 和 `stage-2-audit.json`。没有对应复核报告时，该阶段仍待验收。两阶段模型独立于整局 `specialist.npz`。双击[速猪全卡复盘.cmd](../速猪全卡复盘.cmd)后选「解牌训练」，或在终端[指定起手、费用和进攻脚本](../hog_engine/defense/README.md)。

新单牌试训使用 [黄金落点与解牌](../output/hog_engine/hog26_defense_golden_1229/黄金落点与解牌.html)，与原版对照分开存储。每张敌牌按用途选择 3 对镜像训练点和 2 对留出点。普通冲桥牌避开中线，皇家野猪等保留分路，建筑保留拉扯。页面中的样本数是训练分区对手出牌的左右合计，包含不同形态。每个训练点等量练习，避免低频而必要的分路被淹没。试训只取每种形态前 20 种起手，模型抽查使用另外 12 种训练区起手，正式留出起手和留出点均不参与拟合或试训抽查。全量方案每种形态配 60 种训练起手和 10 种留出起手。详见[运行方法](../hog_engine/defense/README.md)。

整局专项记录双方自然回费溢出、封顶决策与封顶等待。独立复盘列出场均溢费和己方减对手的差值。单牌训练按每个方案、每个席位统计至清场，注意敌方脚本在既定进攻后停手。溢费量不进入单牌排序或策略观察。整局原有的满费等待小额扣分未调整。

原有两阶段实验先学单牌。再用单牌模型应对组合的第一张，等下一张亮出后练补防。48 种组合训练，12 种额外组合只用于评测。防守重放等敌方部队、法术、弹道和持续伤害结算，统计参防残兵与后续打塔。成绩按同一起手的两个席位配对。双方 16 级，未启用主动技能。

原版对照两阶段均已复核。单牌以 `single.npz` 第 16 轮为准，组合 `combo.npz` 第 18 轮只用于敌方后续亮牌的补防实验。检查 `stage-1-verified.json` 和 `stage-2-verified.json` 中的 `scores`、`changes` 和 `intercepts`，分开比较已练组合和未见组合。查看[逐卡示范与验收精选](../tools/hog_lab/README.md)可双击[速猪单卡复盘.cmd](../速猪单卡复盘.cmd)。示范含训练起手和额外搜索，不参与正式成绩计算。

## 前期只读矩阵与固定解法

矩阵用于查看敌方在不同位置出牌时，2.6 费速猪的第一手解牌是否合理。

先查看只读矩阵 `output/hog_engine/hog26_specialist_defense_matrix_1228/DEFENSE_MATRIX.md`。矩阵固定敌方单张威胁、敌方落点、己方四张手牌和费用，读取真人预训练模型的全部合法动作排序，再逐个动作在同一场景推进 15 秒。它用于发现解牌类别和落点问题，不更新权重，也不做整局 PPO。

再打开[速猪全卡复盘](../tools/hog_lab/README.md)，用同一起手、牌序和费用换边看整波交战。候选由引擎搜索生成，和矩阵里的模型首选分开记录。先在「三路 × 五种起手」切换「准时候选」和「半秒内更稳」。筛「仅有加费备选」时，逐手检查能否通过调整时机或落点省费。筛「两档费用可选」时，点相同延时，比较原席和换边后的反打变化。气球要区分火枪手的对空输出与加农炮拉扯，觉醒飞桶要分两路看第一刀，墓园要看到骑士和最后一波骷髅退场。

矩阵中的短窗最低塔损只供排查。新专项使用另行生成的整波推演标签，未把短窗结果当作训练真值。以下命令用于整局专项，日常查看解牌无需启动整局 PPO。

## 首次运行

示例使用本机已有的原生训练目录和 `samples/hog26-v2/part-*.jsonl.gz`。运行名须未被占用。默认双方 16 级、公主塔，使用 `--league` 可统一为 11 级。

### 只做真人预训练

先用胜局训练两遍，将结果作为 `best` 保存。这个入口可以复现本次选中的速猪策略。复现还需要相同的原生起点、回放分片和数值表。

```powershell
python -X utf8 -m hog_engine specialist-train --run hog26_bc --from-native mumu_native_20261226 --forms --pretrain-epochs 2 --stride 10 --reveal-delay 21 --sparring rotate --seed 6319 --pairs 8 --gate-every 6 --gate-deals 8 --updates 0
python -X utf8 -m hog_engine specialist-status --run hog26_bc
python -X utf8 -m hog_engine specialist-eval --run hog26_bc --baseline all --deals 32 --first-seed 1732000000 --workers 8
python -X utf8 -m hog_engine specialist-review --run hog26_bc --first-seed 1732000000 --with-replays
```

`--updates 0` 只适用于启用了真人预训练的新运行。此时 `actor`、`warmup` 和 `champion` 的权重一致，`initial` 保留迁入起点。进度中的第 0 轮表示未做 PPO 更新，训练和晋级的模拟对局计数也为零。之后可用正数轮次续训，预训练模型会作为首任冠军。若要长期保留原存档，给 PPO 单独取一个运行名。

### 真人预训练后继续 PPO

```powershell
python -X utf8 -m hog_engine specialist-train --run hog26_new --from-native mumu_native_20261226 --forms --pretrain-epochs 2 --stride 10 --reveal-delay 21 --sparring rotate --seed 6319 --pairs 8 --gate-every 6 --gate-deals 8 --updates 36 --workers 8
```

- 没有原生存档时，去掉 `--from-native` 从随机初始化开始，或者用 `--from-ladder` 指定兼容的分级存档。来源与新运行在同一 `--root` 下，默认是 `output/hog_engine`。
- 指定 `--samples` 可换用其他本地回放目录。无回放时用 `--no-replays` 只练内置对手，并省略预训练遍数。指定 `--pretrain-epochs 0` 只关闭首次预训练，仍可用回放建卡组池和做每轮纠偏。
- `--forms` 启用精英火枪手、觉醒加农炮和觉醒骷髅兵，镜像双方同配置。非镜像陪练使用基础形态。训练库判断技能是否可用，技能消耗圣水，单独计数，不推进手牌轮转。
- `--stride 10` 每 0.5 秒决策一次，`--stride 5` 每 0.25 秒一次。两者仍沿用分级策略普通出牌间至少 20 刻的限制。改变采样间隔也会影响每秒折扣和脚本反应速度。
- 新运行默认 `--sparring rotate`。非镜像脚本优先为手中的主攻牌留费，支援牌按未出过、最久未出的顺序尝试。引擎照常决定起手、轮转和落点合法性。要复现原固定优先级可用 `--sparring fixed`。在固定优先级下，前三组非镜像陪练容易只循环五张牌，另外三张长期留在手中。

## 查进度、暂停和续训

```powershell
python -X utf8 -m hog_engine specialist-status --run hog26_new
python -X utf8 -m hog_engine specialist-train --run hog26_new --resume --updates 48 --workers 8
```

`--updates` 是累计轮数。每一轮完整保存到运行目录的 `specialist.npz`。续训沿用存档参数，可更改进程数。程序校验源码、数值表、训练库版本、张量及回放分片摘要。改动训练规则或数据后应另起运行。训练期间可以查进度。训练和独立评测对同一目录互斥。只有[已核验版本对](../hog_engine/specialist_versions.py)中的旧存档可跨版本续训。没有陪练字段的早期版本继续用固定优先级，有字段的存档保留原模式。续训时不能切换陪练。

要平稳暂停，在运行目录中创建名为 `STOP` 的空文件，程序会在下一轮开始前退出。确认已经退出并准备继续后，移走该文件再续训。如果写入中断，续训以最后成功替换的完整存档为准。

## 数据与决策

训练借鉴 [Daybreak 速猪记录](https://github.com/Jason-XII/daybreak-cr/blob/693057d14dd6f82f193050659a2bf20479f6f5e2/docs/TRAINING.md#L933-L996) 的胜局纠偏、历史对手、弱项重采样和配对评测。模拟器的部署合法性和结算由本地引擎提供。没有迁入上游巨人卡组模型。

1. **回放分区**按对局标识划分，同一局的双方视角在同一分区。仅从训练分区亮齐八张基础牌的非镜像对手建立卡组池，剔除固定对手，之后按整套卡组稳定留出约两成。能识别为留出卡组的训练视角也从真人监督样本中剔除。无法还原完整卡组的对局以及迁入模型的既往训练，不能保证从未见过相同组合。验证分区只打分，测试分区不参与学习或选模。
2. **预训练与纠偏**使用所有形态的训练胜局。只取时间窗内恰好一次己方普通出牌的样本。特征只含该窗之前的历史。对手事件按 `--reveal-delay` 延迟，默认 21 刻是回放时序假设。己方技能不充当普通出牌标签。无塔倒塌时间线的回放只监督能精确对齐开局候选格的落点。每轮 PPO 后抽 1,024 条胜局出牌纠偏。回放没有完整场面，等待与技能不直接使用回放标签。
3. **动作与观察**保留分级动作 0～48，49～96 为每张牌新增的 6 个点，97 为技能。共 124 张牌的身份特征取对手最近一次确认出牌及近四张轮转提示。模型看不到对手手牌、牌序或当前费用。记录起手与队列只用于核实配对。火球根据各候选点附近的可见敌方生命、火球等级及对塔斩杀线调整选择。估算没有预测弹道飞行期间的移动。火枪手在手且暂时缺费时偏向等待，仍允许低费响应。
4. **陪练安排**每轮一组镜像，按五轮循环在冻结起点、当前冠军、近四轮历史快照中按 2、2、1 次选择。其余组按十组循环安排 3 组热门、3 组弱项、4 组广泛抽样。热门取训练池前 20 套，弱项按最近最多 32 局训练得分加权，并轮流保证皇家巨人和墓园练习。广泛组含固定对手与训练池按频次抽取的卡组。脚本会为已在手的主攻牌留费。真人数据提供卡组，非镜像对手的操作由脚本完成。

## 晋级与独立评测

训练种子低于 10 亿。每轮按相同种子交换两个席位。晋级从 10 亿开始，使用独立于训练的四组固定对手。胜过一个对照的条件是总得分提高，且四组均不退步。总分打平时保留原冠军。

- 已启用预训练的新运行会把 `warmup_gate` 保存为 `always`。每次考核都保留真人预训练模型。它已是冠军时，只打冠军和 PPO 两份对局。否则，三个策略共用相同起手和席位。预训练模型若胜过现任冠军，可重新成为冠军。PPO 需同时胜过现任冠军和预训练模型才能晋级。每个策略在同一轮考核中只打一遍。
- 未启用预训练时，仅比较 PPO 与现任冠军。未保存 `warmup_gate` 字段的旧存档续训沿用旧规则，预训练模型只在第一次考核额外参赛。要启用新规则，使用新运行名从同一起点训练。
- 历史中的 `gate` 记录 PPO 与当次选定冠军的对照。首次预训练对照在 `warmup.gate`，后续三方考核在该轮的 `warmup_gate`。若预训练模型未取代冠军，`against_warmup` 记录 PPO 与它的额外比较。以 `promoted` 判断实际晋级。连续三次相对当次冠军的总得分下降后，训练策略回退到冠军并重置优化器。第 0 轮可能是扩展起点或预训练模型，以 `best_stage` 为准。

```powershell
python -X utf8 -m hog_engine specialist-eval --run hog26_new --checkpoint best --baseline all --deals 32 --first-seed 1731000000 --workers 8
python -X utf8 -m hog_engine specialist-review --run hog26_new --first-seed 1731000000 --with-replays
```

独立评测使用 15 亿以上的新种子，运行目录内拒绝与已有常规评测重叠。结果保存在 `assessment-<首种子>.json`。每组 `--deals` 个种子，每个种子打两个席位。除镜像、巨人、皇家巨人和墓园外，有留出卡组时再加入一组，随机抽取不重复的留出卡组。每种策略各打一次相同的起手、队列和席位，评测结果不回写训练。用 `--checkpoint latest` 可以评测未晋级的最新候选。

**同席配对和换边是两项检查。** 在 `specialist-eval` 及复用其记录的对照里，引擎按席位独立洗牌。同一席位的不同策略有相同的四张手牌和四张队列，换边后玩家拿到的牌序可能不同。统计时每个种子两个席位仍只算一组。要让双方各自保留牌序换边，用下文的 `specialist-tempo` 做皇家巨人专项诊断。常规评测不读取 `tempo/`，选新种子前还要查[已用范围](PROJECT_OUTLINE.md)和其他运行目录。

评测默认沿用训练时的陪练。也可在 `specialist-eval` 后附加 `--sparring rotate` 或 `--sparring fixed` 做额外检查，需换一个未用的首种子。切换只对这次评测生效，镜像陪练保持冻结。比较策略时优先看同一份评测中各策略的配对差值。不同陪练或不同起手下的分差不能直接归因于模型。

### 独立评测中断后继续

每打完一个策略的两个席位，主进程会把这一对结果写入 `assessment-<首种子>.progress`。若进程意外退出，直接重跑原来的 `specialist-eval` 命令，可更改 `--workers`。不需要训练命令的 `--resume`。程序会检查存档摘要、评测代码、种子和策略参数，校验每对已写完的记录，重算末尾未写完的一对。全部完成后才发布 JSON 并移除进度文件。日志中的累计局数包含所有已运行策略。

若要保留未完成的评测，请先完成它再续训。续训会改写存档，导致旧进度无法与新权重合并。完整记录的校验失败时，保留进度文件排查，另用不重叠的种子区间可启动新评测。已发布的 JSON 不会被原命令覆盖。再次查看结果只需运行 `specialist-review`。

### 读取复盘

复盘命令使用已完成评测的首种子，校验版本、陪练模式、卡组、起手、轮转队列、双方的出牌计数和汇总得分，再生成同目录的 `review-<首种子>.md`。它仅读取已有对局。表格按组列出实际亮牌种数、出齐八张的局数和各阶段的配对得分差，并列出各策略的火球、技能和新增落点用量。短局可能在陪练亮齐前结束。复盘会合并同一冻结策略的重复对照。若当轮触发回退，`latest` 显示实际恢复的冠军阶段和轮次，训练历史里的验证和晋级分数仍对应当时受考核的候选。

可选的 `--with-replays` 会核对原始分片摘要，只对验证分区的出牌重算各阶段命中率。它还会遮掉新增的对手身份和轮转输入，检查评测对象对这些特征的依赖，并按牌列出新增落点的真人使用数与模型首选数。这个检查不训练、不改权重，也不使用测试分区。没有原回放、当时的策略已被后续续训替换，或只需看对战时，省略该选项即可。

| 对照参数 | 比较对象 |
| --- | --- |
| `legacy` | 在同一个分级引擎、相同形态和陪练下运行迁入权重，只开放原 49 个动作 |
| `initial` | 扩展到 98 动作并启用场面提示的冻结起点，也是默认对照 |
| `warmup` | 只完成真人预训练的冻结策略，需要启用预训练 |
| `all` | 主结果对照 `legacy`，其余可用对照放在 `controls`，共用同一批候选对局 |

得分率按胜 1、平 0.5、负 0 计算。`interval` 是对每组起手的双席平均得分差做的近似 95% 区间。`skill_ready`、`fireball_ready` 统计动作可选的决策次数，一个持续机会可能被多次计入。`opponent_cards` 是陪练实际打出的牌。回放选牌准确率以已知此时要出牌为前提，落点准确率以已知牌名且真值在候选格内为前提。这两者和模拟器得分均不能当作真人对战胜率。

### 找出速猪第一次选得不同的地方

从同一份独立评测重放两种策略得分不同的局。下面的命令使用本机已保存的第 36 轮 PPO 和真人预训练对照。

```powershell
python -X utf8 -m hog_engine specialist-diff --run hog26_specialist_gate_1228 --first-seed 2012290000 --opponent royal-giant --limit 128
```

默认最多重放 16 局。指定的数量覆盖全部差异局时，运行目录下生成 `decision-diff-<首种子>-<对手>.md` 和同名 JSON。部分重放另带 `-first数量`，避免覆盖完整清单。可选对手为 `mirror`、`giant`、`royal-giant`、`graveyard`、`unseen`。报告的箭头从对照指向候选，落点按全场坐标显示。每行比较一个席位，换边后两种策略也可能取得相同结果，这些同分局不会列入清单。

重放使用原对局的引擎、卡组、陪练及决策节奏。存档和评测摘要需匹配。程序逐局校验起手、队列、出牌统计、终局时刻、塔血和胜负。轨迹保留己方手牌、圣水、合法动作、公开场面与实际出牌回执。对手手牌和队列仅用于配对校验，不写入轨迹。只看胜负不同的对局会放大部分差异，不能据此判断某个动作的收益。

### 验证首步下猪与防皇家巨人的选择

己方固定八张牌，镜像陪练保持冻结。使用含 `warmup` 且 `latest` 为 PPO 的存档。开局等待和先架炮分别对比原始 PPO，防守后立即下猪对比真人预训练。三项实验互不叠加。示例每组 128 个起手，换边后每个策略每组 256 局。

```powershell
python -X utf8 -m hog_engine specialist-guard-eval --run hog26_specialist_gate_1228 --first-seed 2012291000 --deals 128 --workers 8
python -X utf8 -m hog_engine specialist-defense --run hog26_specialist_gate_1228 --first-seed 2012291000 --workers 8
python -X utf8 -m hog_engine specialist-defense --counterpush --run hog26_specialist_gate_1228 --first-seed 2012293000 --workers 8
```

| 命令 | 只改变哪一步 | 输出位置 |
| --- | --- | --- |
| `specialist-guard-eval` | 首次决策若选野猪，改等一个步长，下一步由 PPO 重新选牌。半秒步长只等半秒 | `guard/guard-eval-<首种子>-opening-wait.md` 和同名 JSON |
| `specialist-defense` | 敌方皇家巨人已在场、己方没有存活的加农炮且可合法架炮时，第一次想下猪改为按原模型评分选炮位。每局至多干预一次 | `defense/first-cannon-<首种子>.md` 和同名 JSON |
| `specialist-defense --counterpush` | 敌方场上最后一名皇家巨人离场后 10 秒内，若同场的己方火枪手仍存活且离场后未见己方野猪，第一次能下猪却选择等待时改为下猪。只改真人预训练的一步 | `counterpush/counterpush-<首种子>.md` 和同名 JSON |

`specialist-guard-eval` 若找不到基线，会先运行标准的 `specialist-eval --checkpoint latest --baseline warmup`。已有同首种子评测时，起手数须与 `--deals` 相符。`specialist-defense` 的两种模式只读已完成的标准基线，无需先做等待实验。另选新起手前，核对各运行目录的历史种子区间，再执行下列命令。示例变量 `$first` 须预先设为未用的首种子。

```powershell
python -X utf8 -m hog_engine specialist-eval --run hog26_specialist_gate_1228 --checkpoint latest --baseline warmup --deals 128 --first-seed $first --workers 8
python -X utf8 -m hog_engine specialist-defense --counterpush --run hog26_specialist_gate_1228 --first-seed $first --workers 8
```

反打实验从第一次观察到皇家巨人全部离场的决策时刻计时。按单位编号跟踪前一刻在场的火枪手，排除新下的火枪手和技能炮台。若又出现皇家巨人，重新判断这一波。野猪落点由原模型在合法候选格中评分，未强制与火枪手同路。场上仍可能有敌方支援兵，这一条件不保证已经守住。

三种对照均可按原命令断点续跑，可调整进程数。已完成的对照会核对存档、源码、基线文件和逐局记录摘要后重新生成 Markdown，不会更改模型或晋级记录。读取 JSON 时，`guarded_games` 是干预组，`ppo_games` 是原 PPO，`reference_games` 是真人预训练。开局和架炮看 `ppo_vs_guard`，反打看 `warmup_vs_guard`。每组两席共用一个种子，合并多批时按种子和席位去重，使用各起手的双席平均分差重新估计区间。

看报告时先检查触发局数，再看全组和综合得分差。未触发的局应逐项复现各自原策略。架炮和反打会重打触发局的原策略，确认双方在同一刻遇到同一选择。前 15 秒和随后 15 秒分别统计己方总用费、下猪次数和双方塔损。提前结束时沿用终局塔血，结束后不再累加费用。窗口内还会发生其他交战，塔伤不能全部计在野猪或加农炮头上。

### 核对下猪后多久能再架炮，是否和火枪手同路

在同一存档下先完成各批 `specialist-defense --counterpush`，再运行下面的命令。可只给一批首种子。合并时需要相同的陪练模式和互不重叠的种子范围。程序会复核已保存的反打对照，再单独重放固定皇家巨人组。留出卡组里的皇家巨人不并入这组。

```powershell
python -X utf8 -m hog_engine specialist-followup --run hog26_specialist_gate_1228 --first-seed 2012293000 2012294000 --workers 6
python -X utf8 -m hog_engine specialist-followup --run hog26_specialist_gate_1228 --first-seed 2012293000 2012294000 --workers 6 --test-lane
```

- **核对回执。** `counterpush/followup-<首种子列表>.md` 和同名 JSON 记录原策略与立即下猪后首次使用防守牌的时间。六张牌包括加农炮、火枪手、冰人、骷髅兵、冰雪精灵和滚木，另列加农炮或火枪手。以引擎确认的普通出牌为准，技能不重复计入。出牌可能用于过牌或进攻，不能仅凭牌名认定防守成功。
- **统一观察时间。** 从两条路径分岔时刻开始，观察至第 30 秒或任一路径先终局，截止时刻不计入。平均延迟只算两条路径都有相应回执的局。单边出牌、都未出牌分别列出。前 5 秒的计数只用双方均观察满 5 秒的局。
- **区分落点和过河。** 立即下猪时按单位编号追踪这只野猪和存活的火枪手。以首次观察到进入对方半场时的左右位置判定，包括已过河的火枪手。无法同时确认野猪和至少一名火枪手过河时，记为未知。同侧过河也可能有时间差。
- **只换一路。** `--test-lane` 另写 `counterpush/lane-<首种子列表>.md` 和同名 JSON。沿用立即下猪的决策时刻，仅当存活火枪手全在另一侧、且原格的水平镜像格合法时才改落点。之后交回同一模型。换路只依据下猪前可见位置。用全部换边局比较换路与原落点，未换路的对局必须复现。与真人预训练的差距还包含强制下猪的影响。

这两条复盘命令都不会训练或修改模型。中断后重跑复盘命令即可，已完成的反打基线保留。本轮逐局清单和两批合并结果见本机 `output/hog_engine/hog26_specialist_gate_1228/RESPONSES.md`。

### 皇家巨人可能回手时，是否该为加农炮留费

`specialist-reserve` 只对照真人预训练模型。先完成同一存档下的 `specialist-eval --checkpoint latest --baseline warmup`。需要 10 刻步长、最新候选为 PPO 的存档。第 36 轮 PPO 只留作参考，不参与留费前后分差的计算。

对方最近一次打出皇家巨人后，又确认了至少四次对方普通出牌。场上没有存活的敌方皇家巨人和己方加农炮，己方加农炮在手、圣水不足 3 费，模型已选中合法的 1 或 2 费牌。第一次同时满足这些条件时，让速猪等半秒，再由原模型重新选择。每局只改这一步。对方的技能、己方出牌和本步尚未确认的命令均不计入四张轮转。达到四张只说明皇家巨人可能回手。

以下两批已有标准基线。可以只给一个首种子。换新起手时先在所有运行目录核对范围，再为每批分别运行标准评测。请勿重新生成已发布的基线。

```powershell
python -X utf8 -m hog_engine specialist-reserve --run hog26_specialist_gate_1228 --first-seed 2012300000 2012310000 --workers 12
```

- **文件与恢复。** 每批写入 `reserve/reserve-<首种子>.json` 和同名 Markdown。多批另写 `reserve/reserve-<首种子列表>.md`。合并要求陪练相同、种子范围互不重叠。中断后可按原命令继续，允许调整进程数。已完成时会复核版本、存档、基线和逐局摘要。
- **胜负与用费。** 看 `warmup_vs_guard`。所有起手均计分，每个起手先平均两个席位的分差。触发局重放原策略，核对分岔前的回执、触发条件及原始终局。未触发局须逐项复现。前后两个 15 秒分别累计双方塔损、己方费用和下猪次数，提前结束后沿用终局塔血。
- **时机。** `guarded_games` 中 `changed` 为真的局，在 `event.before` 和 `event.after` 记录原策略和留费后首次普通出牌、架炮和对方再出皇家巨人的时间。从干预起计，单位为刻，20 刻等于 1 秒。两条路径共用 30 秒或较早终局的截止点，截止时刻不计入。未见回执记为空，只有两边都架炮才计算平均时差。等半秒可能只是推迟原来的小牌，应结合实际架炮时刻判断。

### 固定双方牌序换边，检验皇家巨人支援节奏

`specialist-tempo` 从含 `warmup`、步长 10 刻的专项存档读取预训练模型。直接复用上述半秒等待条件，不需要先生成五组基线。只测固定皇家巨人组，不用于晋级或改写模型。

每个种子先按引擎原有的独立洗牌方式给双方分牌，然后把各自的 4 张手牌和 4 张队列固定下来。换边时牌序、等级、形态跟随玩家，陪练用于选择支援牌的优先级不变。对手手牌和队列只用于初始化和对账。在三种节奏内部，均对照原策略和首次符合条件时等半秒的候选。两种策略、两席、三种节奏共 12 局。

对手持有皇家巨人时，仍优先攒到 6 费。未持有时，出支援牌的圣水门槛依次为 4、4.8、6 费。4.8 费是原轮换脚本。首种子可指定一批或多批，`--deals` 是每批独立种子数，上限为 256。以下命令复核本轮已保存记录，生成合并表。若无已有记录则会运行模拟。

```powershell
python -X utf8 -m hog_engine specialist-tempo --run hog26_specialist_gate_1228 --first-seed 2012320000 2012330000 --deals 256 --workers 12
```

- **断点与复核。** 每个种子完成全部 12 局才写入一组断点。进度日志按双席计数，每个席位包含三种节奏的两条路径。中断后重复原命令，可调整进程数。程序检查同一运行目录的常规评测和本专项种子，按批写入 `tempo/tempo-<首种子>.json`。读取已完成结果时核对版本、存档、逐局摘要、双方起手、队列和各档配对分差。
- **读汇总。** 打开 `tempo/summary-<首种子列表>.md` 和同名 JSON。每档先平均同一种子两个席位的分差。比较不同节奏时先在同一种子内相减，再按种子计算近似 95% 区间。两种变速的等权平均也按此方式配对。三档重复使用同一批起手，不能拼成三倍独立样本。
- **读攻防。** 分组使用触发前的原选牌、己方半场内的存活敌兵。前后两个 15 秒统计用费、下猪次数和双方塔损。下一波判断从触发后起，限定在 30 秒与任一路径先终局的较早时刻之前，仅比较两边同刻观察到存活皇家巨人的局。场上已有炮或有合法炮位均算可用，缺失和时刻不同另列。

本机 [项目大纲](PROJECT_OUTLINE.md) 记录结论。运行目录中的 `TEMPO.md` 提供两批分表、正反例和原牌原位复盘命令。

### 单独比较落点提示

完成上述独立评测后，可用同一个首种子检验评测对象对落点提示的依赖。

```powershell
python -X utf8 -m hog_engine specialist-placement --run hog26_new --first-seed 1731000000 --workers 8
```

每个决策时刻先由原策略选定等待、技能或要出的牌。仅对已经选定的普通出牌，在该牌的合法候选点中取消新增格的固定扣分，同时把原有位置提示减半。火球保留原来的目标估值。新的落点会改变后续局面，因此整局的出牌次数和牌序可能变化。对方策略、起手、席位和等级与已存评测一致。比较使用该评测的候选策略作为对照，不重新打对照局。

只接受本版评测代码生成且存档摘要仍一致的独立评测。程序把结果写入运行目录下的 `placement/half-guide-<首种子>.json`，中断后用原命令继续。已完成时会核对摘要和逐局汇总后显示结果。该实验不改训练分布、晋级记录或权重。判断效果时应同时看总分和各组得分，单独增加新增格使用次数不代表策略更强。

### 如何选用模型

`best` 表示存档中当前选定的策略。选用前建议运行 `--baseline all`，检查它与真人预训练的配对得分差。每组 8 个起手时，一个席位从输到赢会让该组的得分率改变 6.25 个百分点。正式长训可增大 `--gate-deals`，例如设为 32，并在新的种子区间复核最终选出的策略。更换起手仍可能使用相同的留出卡组，不能把两批卡组数直接相加。

使用 Python 读取已保存的策略时，`champion` 是晋级冠军，`warmup` 是预训练结束时的冻结策略（启用过预训练才有），`actor` 是可续训的当前策略。

```python
from pathlib import Path
from hog_engine import specialist_train

meta, policies = specialist_train.read(Path("output/hog_engine/hog26_new"))
policy = policies["warmup"]
```

这些权重依赖专项观察、动作编号和对应的等级、形态配置。接入其他环境时需要同时适配这些输入和动作约束。
