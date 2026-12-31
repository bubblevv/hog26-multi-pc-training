# 2.6 速猪离线训练引擎

在仓库根目录运行 `python -m hog_engine`。引擎训练一个决定等待、选牌和落点的策略网络，以及一个只在训练时使用的价值网络。两者都用 NumPy 在 CPU 上运行。对局由本项目已有的 C++17 数值模拟器推进。整个流程无需游戏客户端、账号、模拟器设备或 GPU。

## 从干净的仓库开始

推荐 Python 3.11。Windows 需要 Visual Studio 的 C++ 桌面开发工具，Linux 需要支持 OpenMP 的 C++17 编译器。macOS 走单线程构建。首次构建通过 `setup_arena.py` 获取并校验固定版本的上游头文件，之后可离线运行。

```bash
python -m pip install "numpy>=1.24"
python -m hog_engine build
python -m hog_engine check --workers 2
python -m unittest -v test_hog_engine
```

`check` 让批量接口执行原策略的建议，与 `hog_cpu` 对照六套卡组、两组起手和两个席位，共 24 局。每局核对胜负、结束时刻、塔血、出牌和费用等 22 个字段。12 月专用测试在缺少对应本地环境时跳过。

如需在 MuMu 中运行对局，见[安卓端构建、训练和续训](ANDROID_TRAINING.md)。安卓模式保留经典版的观测、动作和规则，使用独立存档记录实际执行的设备架构和程序摘要。

### 无回放试跑

```bash
python -m hog_engine train --run quick --pairs 4 --updates 2 --gate-deals 2 --workers 2
python -m hog_engine status --run quick
python -m hog_engine train --run quick --resume --updates 4 --workers 2
python -m hog_engine select --run quick --deals 8 --workers 2
python -m hog_engine eval --run quick --checkpoint selected --deals 8 --workers 2
python -m hog_engine trace --run quick --checkpoint selected --deck 1 --seat 0 --seed 2600010000
```

每轮 4 组起手，各交换一次席位，共 8 局训练。小样本适合检查流程。验证没通过时，`best.npz` 可能仍为第 0 轮。可用 `--checkpoint latest` 单独评测或复盘最近的策略。

### 从高分回放训练

已有 `samples/hog26-v2/part-*.jsonl.gz` 可跳过数据准备。没有样本时先装 DuckDB，下载一个分片检查环境，完整实验再改用 `--fetch 32`。原始数据的来源和容量见[回放说明](../data/IL_Replay_1115/README.zh-CN.md)。

```bash
python -m pip install --target .lib duckdb==1.4.4
python prepare.py --fetch 1
python -m hog_engine train --run replay_01 --il-epochs 6 --pairs 16 --updates 100 --gate-every 5 --gate-deals 24 --seed 2602 --workers 3
python -m hog_engine select --run replay_01 --deals 1024 --workers 3
python -m hog_engine eval --run replay_01 --checkpoint selected --deals 512 --first-seed 3500000000 --workers 3
```

可用 `--samples` 指定其他分片目录。只做预训练时用 `--il-epochs 6 --updates 0`，再用 `--resume --updates 100` 开始 PPO。经典模式默认采用原版零权重规则提供战术建议，也可在新训练时传 `--guide output/arena/hog26_03/g0084.json` 加载已校验的 56 权重模型。该历史模型未随仓库发布。

### 12 月修正规则

这个模式需要已有的 12 月目录、教师权重、战报频率、冻结的第 96 代及其选模记录。可先运行 `python -c "from dec_eval import BEST, locked; print(locked(BEST)['generation'])"` 验证本地存档。缺少这批文件时请使用经典模式。构建与训练从独立文件加载修正后的范围治疗规则，保留原训练程序和历史策略。

```bash
python build_holdout.py
python -m hog_engine build --december
python -m unittest -v test_coach test_hog_engine
python -m hog_engine train --run dec_01 --rules december --il-epochs 6 --pairs 16 --updates 64 --gate-every 8 --gate-deals 24 --seed 2605 --workers 2
python -m hog_engine select --run dec_01 --deals 1024 --workers 2
python -m hog_engine eval --run dec_01 --checkpoint selected --deals 512 --first-seed 3600000000 --workers 2
python -m hog_engine trace --run dec_01 --checkpoint selected --seed 3600040000 --deck 4 --seat 1
```

12 月模式使用冻结策略提供战术建议。觉醒按模拟器周期触发，英雄技能由原 12 月策略处理。训练对手来自 17 至 22 日的战报分布，验证采用 23 日数据，最终评测才读取 24 至 25 日的测试分布。按战报频率抽样，构造变体的英雄和觉醒槽位由代码生成。战报没有真人逐步操作记录。版本与覆盖限制见 [DECEMBER.md](../DECEMBER.md)。

## 存档和恢复

每次新训练选择独立的 `--run`，默认根目录为 `output/hog_engine`。可用 `--root` 改变位置。一个训练进程管理一份存档，`--workers` 设置该进程的本机仿真线程数。原有的 `distributed_train.py` 用于进化搜索，不能合并 PPO 存档。

| 文件 | 用途 |
|---|---|
| `latest.npz` | 当前策略、价值网络、Adam 状态、选中模型、最近对手、对局记录和恢复所需配置 |
| `initial.npz` | 进入 PPO 前的策略，含模仿学习时采用验证损失最低的轮次 |
| `best.npz` | 训练期间的冠军，评测与复盘未指定 `--checkpoint` 时默认使用它 |
| `metrics.jsonl` | 每轮的对手与赛果、训练得分、用牌、决策数、损失、熵、KL、晋级和回退 |
| `selection.json` | 独立验证的三组成对比较、候选文件摘要、种子和选中的策略来源 |
| `evaluation-*.json` | 同一批测试起手下与原规则、PPO 起点的成对对照，含实际来源 `source`、各分组和 95% 区间 |
| `trace-*.json` | 指定种子的双方事件和终局，12 月模式另含每 0.2 秒及终局的状态 |

每个模仿学习周期和每轮 PPO 结束后原子替换存档。中断时使用同一个根目录和运行名，加 `--resume`，`--updates` 是**累计目标**。可改变线程数。种子、规则、批量大小、晋级频率等参数自动沿用。模仿学习阶段还会检查分片摘要。PPO 开始后无需再读取回放。程序拒绝不兼容的引擎版本、张量形状和非有限权重。模型只包含数值数组和 JSON，加载时关闭 pickle。

## 训练和评测怎样工作

1. **回放**。沿用 `prepare.split` 按整局划分，镜像双方留在同一组。20 Hz 事件每 10 个 tick 形成一次决策，输入只包含窗口开始前的历史。同窗多张己方牌只更新后续历史。保留所有单次出牌窗口，按每局固定相位抽取六分之一的等待窗口，损失按 6 倍权重还原。能力不推进轮转。回放缺少真实起手、单位血量和连续费用，这些字段置空。回放朝向只用来换算落点标签。
2. **观测和动作**。双方每 0.5 秒从同一出牌前局面决策。输入含时间、最近四张己方牌、对手最近一次出牌及时间、己方手牌和下一张牌、圣水、六座塔血和两路单位特征。对方手牌和真实圣水不进入网络。动作 0 为等待，其余为八张牌各六个候选落点。引导策略可用真实建议坐标替换最近的候选。手牌、费用、冷却、落点和 1 秒出牌间隔共同限定可用动作。
3. **策略学习**。两个独立的 64 隐藏单元网络分别预测动作和价值。预训练按验证集加权负对数似然选代，输出层乘 0.35 后与战术建议叠加。PPO 从合法动作分布抽样，使用同一分布的历史对数概率。终局奖励取胜平负的 +1、0、−1，另计净塔伤和满费等待。采用 GAE、0.2 的概率比裁剪、熵奖励及相对于初始策略的 KL 惩罚。
4. **对手和选模**。每四组起手安排一组当前策略自对弈、一组轮换固定对手，其余优先抽取近期难以战胜的固定对手、初始策略、冠军或最近四次快照。每组两局换边。第 1 轮及每个 `--gate-every` 的倍数复测。挑战者直接交手得分率至少 55%，且固定对手得分率下降不超过 3 个百分点时晋级。若直接交手低于 45% 或固定对手下降超过 6 个百分点，记作一次明显退步。连续三次明显退步后恢复冠军策略、清空优化器动量，保留价值网络。
5. **训练后复核**。`select` 从 18 亿开始为各组预留独立种子，与训练和历次晋级赛分开。经典版只用前三套固定对手。12 月版只用 23 日的基础牌组和构造变体。每组起手双方换边，三种策略的对手和席位一致。用同一起手两局得分的平均差计算配对 95% 区间。冠军相对引导策略和 PPO 起点的两个区间下限都大于零才选 `best`。否则，起点相对引导策略的区间下限大于零就选 `initial`，其余情况选 `guide`。这是保守的选择规则，区间未经多重比较校正。
6. **独立评测**。训练种子小于 10 亿，验证种子在 10 亿到 20 亿之间，评测起始种子限定在 20 亿至 40 亿。每套条件打 `2 × --deals` 局。得分率为胜局加半数平局再除以总局数。差值区间只反映起手抽样变化。评测结果只用于报告，不用于选模。离线得分不代表真人对战胜率。

复核完成后，评测和复盘使用 `--checkpoint selected`。它读取 `selection.json` 并核对 `initial.npz` 和 `best.npz` 的摘要。若续训更换了冠军，请重新运行 `select`。若复核选择 `guide`，对局直接执行该次训练的引导策略。复核不会更改训练状态或覆盖任一模型。相同策略名的 `eval` 会更新同名评测文件。

在 `evaluation-selected.json` 中，`source` 是复核决定使用的策略，`vs_initial` 和 `vs_guide` 比较它与两条基线。即使复核保留基线，报告仍用相同赛程测试训练冠军，记录在 `best_vs_initial` 和 `best_vs_guide`。终端的 `delta` 为复核所选策略相对 PPO 起点的得分率差。使用外部权重时，`guide` 指该文件里的策略。12 月版的 `guide` 指冻结的第 96 代。

经典版 `--deck 0..5` 依次为速猪镜像、卫队猪变体、巨人、飞桶诱饵、皇家巨人、皮卡野猪。后三套只参与最终评测。12 月版在测试种子下，0、1、2 分别为基础、精英冰人、精英火枪三种己方配置，3、4、5 为同样配置对构造变体。训练与验证种子下使用 0、1、2，分别表示镜像、按频率抽取的基础牌组和构造变体。

## Python 接口

```python
from hog_engine.env import BattleBatch
from hog_engine.features import encode

with BattleBatch(workers=2) as env:
    # 每行给出起手种子、己方席位、对手卡组和是否由神经网络控制对手。
    frames = env.reset([(2602, 0, 1, 0), (2602, 1, 1, 0)])
    state, prior = encode(frames[:, 0])
    frames = env.step([[0, -1], [0, -1]])  # 己方等待，对手执行内置策略
```

`frames[:, 0]` 始终是己方。调用方可读取 `mask` 获取合法动作。向策略传递单方观测，避免泄露对手信息。12 月的 `coach.League` 另支持 `Job`、部署延迟 `lag`、从指定 tick 起暂停两秒的 `hold` 以及全部 70 种四卡起手检查。

## 设计参考

[对战引擎视频拆解与本地复验](BATTLE_ENGINE.md) 对照作者发布当天的代码，说明单步推进、动作回执、批量通信及本地落点表示的限制，附可运行的重放和统计示例。

- [daybreak-cr · 693057d](https://github.com/Jason-XII/daybreak-cr/tree/693057d14dd6f82f193050659a2bf20479f6f5e2) 的回放学习、独立价值网络、历史对手优先抽样和冠军晋级流程。
- [FirstLight CR · 71944e3](https://gitlab.com/firstlight3/FirstLight_CR/-/tree/71944e3993b594b3cc89b38768b5e817dfbdbe0e) 的批量环境、观测和动作约束、专精卡组训练以及回放检查。

本实现沿用仓库现有的 [MIT 数值模拟器](https://github.com/itzik123/ClashRoyaleAi/tree/ec28641b59e08967dca6b9b8c86d10f2f391182e)，独立实现 NumPy 训练和本地批量接口。两个参考项目的原生客户端、权重格式和分布式服务未接入，外部 `.pt` 文件不能直接加载。
