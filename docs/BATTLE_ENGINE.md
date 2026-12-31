# 从视频里的单步对战到本地离线训练

本仓库已用完整观测接口接入 2.6 速猪策略。[原生训练和验证说明](NATIVE_TRAINING.md)包含运行命令、回放分区、晋级规则及停止方法。下文保留对视频原接口和本地数值模拟器的对照。

[Jasonmoonw 的演示](https://www.bilibili.com/video/BV1SRYD6VEK2)把已有的战斗逻辑封装成了 Python 可以控制的环境。**战斗端负责结算，Python 负责决定双方做什么、让时间前进多少、检查动作是否生效。** 这使得同一局既可以停下来逐步检查，也可以在无画面模式下快速推进。

视频发布于 2026 年 9 月 12 日。简介中的项目后来改名为 Daybreak CR。要看视频里的实现，请从[发布当天的版本 `f92ccbe`](https://github.com/Jason-XII/daybreak-cr/tree/f92ccbecd6a1c9ad1fa3abaca54a51110607b6df)开始。该版基于 [FirstLight CR](https://gitlab.com/firstlight3/FirstLight_CR) 的工作，使用安卓模拟器中的 Null’s Royale 战斗运行时。后来的 [`cr/engine.py`](https://github.com/Jason-XII/daybreak-cr/blob/693057d14dd6f82f193050659a2bf20479f6f5e2/cr/engine.py) 已改用独立的 Linux 原生适配器 `clapha-engine`，还需要匹配的引擎和数据。直接下载当前主分支无法独立重现视频。

## 看懂一次出牌

| 视频位置 | 演示和同期源码说明了什么 |
|---|---|
| [00:12](https://www.bilibili.com/video/BV1SRYD6VEK2?t=12) | `RenderedEngine.reset(seed=41)` 配置标准对局，固定随机种子，停在可操作的第 90 刻。Python 提交玩家、当前手牌槽和落点，要求推进 20 刻。 |
| [01:03](https://www.bilibili.com/video/BV1SRYD6VEK2?t=63) | 事件记录显示第 91 刻出牌，回执为 `executed=(True,)`。这一步结束于第 110 刻。能确认牌已打出，是否命中、造成多少伤害要在后续状态中检查。 |
| [01:45](https://www.bilibili.com/video/BV1SRYD6VEK2?t=105) | 画面展示当时的仓库和提交。单局、批量对战、状态定义、玩家视角和测速各自独立。 |
| [02:10](https://www.bilibili.com/video/BV1SRYD6VEK2?t=130) | 架构图把安卓端的原生战斗逻辑、C++ 中间层和宿主机 Python 分开。Python 通过本地连接发指令、读结构化状态，训练可以关闭画面。 |
| [02:46](https://www.bilibili.com/video/BV1SRYD6VEK2?t=166) | 幻灯片给出作者的约数。内部推进约 20 万刻/秒，计入交互后约 2 万刻/秒。两项都是作者环境的数据。 |

下面按演示中的时钟画出一次交互。策略读取玩家视角，回放核验才使用完整状态。

```mermaid
sequenceDiagram
    participant P as Python 控制器
    participant B as C++ 适配层
    participant E as 安卓端战斗引擎
    P->>B: reset，传入对局配置和种子
    B->>E: 初始化并推进到可操作时刻
    E-->>B: 第 90 刻完整局面
    B-->>P: 状态和事件游标
    P->>P: 按双方各自的视角选动作
    P->>B: 双方动作，推进 20 刻
    B->>E: 排定出牌并推进
    E-->>B: 第 91 刻出牌事件及第 110 刻的状态
    B-->>P: 新状态和增量事件
    P->>P: 核对每条指令，记录实际推进量
```

### 代码各管哪一层

1. [`engine.py`](https://github.com/Jason-XII/daybreak-cr/blob/f92ccbecd6a1c9ad1fa3abaca54a51110607b6df/engine.py#L76-L103) 管单局。开局读标准对局配置并设置种子。每次 `step` 先按出牌前的手牌槽确定卡牌，再推进并读取新状态。`advanced` 取实际刻数差。该版的 `executed` 通过玩家、卡牌和预期执行刻匹配新增事件，不能单独证明落点完全一致。
2. [`protocol.py`](https://github.com/Jason-XII/daybreak-cr/blob/f92ccbecd6a1c9ad1fa3abaca54a51110607b6df/protocol.py) 定义完整状态。除双方手牌、轮转、圣水和皇冠，还有每个实体的 ID、阵营、坐标、血量、当前目标、部署倒计时和攻击冷却。局次与事件序号用于区分重开和增量事件。
3. [`observation.py`](https://github.com/Jason-XII/daybreak-cr/blob/f92ccbecd6a1c9ad1fa3abaca54a51110607b6df/observation.py) 从完整状态生成单方视角。保留己方手牌和圣水、战场实体、已经亮出的敌方牌。换局清空已知牌，避免对手私有信息进入策略。
4. [`batch.py`](https://github.com/Jason-XII/daybreak-cr/blob/f92ccbecd6a1c9ad1fa3abaca54a51110607b6df/batch.py) 让多局常驻，一次请求提交各局动作，一次返回各局状态和回执。按[同期测试记录](https://github.com/Jason-XII/daybreak-cr/blob/f92ccbecd6a1c9ad1fa3abaca54a51110607b6df/BATCH.md)，每 10 刻决策、带出牌时，单局约 1.15 万刻/秒，16 局合计约 2.6 万刻/秒。批量减少通信往返。可视化复盘需要用相同配置、种子和动作时刻重新演算。

## 和当前项目的区别

[安卓训练说明](ANDROID_TRAINING.md)提供两条独立路径。`setup_daybreak.py` 准备视频同版的 Python 客户端并可只读检查已有服务。已安装该版预编译探针的 MuMu 可用 `daybreak_check.py` 复核两局原生对战。实测预编译探针使用 v1 协议，缺少下表中源码定义的目标、冷却、实体类型和部署倒计时。`android-train` 在安卓端执行本项目的经典版数值模拟器，沿用下表右栏的时钟和动作约定。

本地 [`BattleBatch`](../hog_engine/env.py) 通过 ctypes 调用 [C++ 批量接口](../hog_engine/batch_api.h)，底层是 [GameManager 数值模拟器](../hog_cpu.cpp)。策略、训练和批量环境已经分开。迁移时最需要核对以下约定。

| 约定 | 视频当日的接口 | 经典版 `hog_engine` |
|---|---|---|
| 时间 | 每秒 20 刻。示例从 90 开始，推进 20 刻是一秒 | 每秒 10 刻。从 0 开始，每次最多推进 5 刻，提前终局时更短 |
| 出牌 | 玩家、手牌槽、原始坐标 | 0 等待，1 到 48 表示八张牌各六个候选位置，−1 交给规则策略。动作号没有编码真实手牌槽 |
| 落点 | 用对局坐标提交 | [观测代码](../hog_engine/observation.h)可以用规则策略的精确位置替换最近候选。同一编号在不同局面下可能对应不同位置 |
| 状态 | 逐实体信息和增量事件 | 每方一条固定长度观测。非塔单位归入两路特征，无法从中还原具体单位在攻击谁 |
| 确认执行 | 单局匹配出牌事件，批量另有逐动作回执 | 经典版可比对出牌计数、上次出牌刻和事件。12 月版有[延迟和技能日志](../hog_engine/december.cpp)，需要跨步匹配 |

同样是半秒决策，视频接口应推进 10 刻，本地推进 5 刻。第 90 刻是该版标准对局的起点。回放数据的时间原点要另行校准，不能统一加 90。视频的“下一刻执行”也只适用于演示的单步接口，后续[回放转换说明](https://github.com/Jason-XII/daybreak-cr/blob/693057d14dd6f82f193050659a2bf20479f6f5e2/docs/CONVERSION.md)将指令发出和实际生效分开处理。

## 本地做一次可验证的对局

在仓库根目录按[构建说明](HOG_ENGINE.md)准备经典版。下面的 Python 例子只使用现有接口。双方都是速猪，从同一决策前状态各取自己的引导动作。第二遍用记录下来的动作重放，逐步比较双方的全部输出字段。

```python
import numpy as np
from hog_engine.env import BattleBatch, TILES

task = [(41, 0, 0, 1)]  # 种子、己方席位、镜像卡组、双方可传动作
steps = []
first_play = None
with BattleBatch() as env:
    initial = state = env.reset(task)
    while not state["done"].all():
        actions = state["guide"].astype("i4")
        after = env.step(actions)
        np.testing.assert_array_equal(after["plays"] - state["plays"], actions > 0)
        action = int(actions[0, 0])
        if action and first_play is None:
            tick = int(state["history"][0, 0, 0])
            card, slot = divmod(action - 1, 6)
            actual = after["event"][0, 0, 1:3]
            first_play = tick, action, TILES[card, slot].tolist(), actual.tolist()
        steps.append((actions, after))
        state = after
    np.testing.assert_array_equal(env.reset(task), initial)
    for actions, expected in steps:
        np.testing.assert_array_equal(env.step(actions), expected)

print(first_play)
print(len(steps), int(state["history"][0, 0, 0]), state["plays"][0].tolist())
```

本机这局在第 45 刻首次打出己方骷髅兵。动作 25 的静态候选为 `(7, 3)`，引导策略实际落在 `(3, 4)`。共 558 步，终局第 2,788 刻，双方各出 74 和 73 张牌。最后一步只走了 3 刻。相同版本、配置、引导和种子下，重放的每一步都一致。相同种子在不同引擎间不保证产生相同起手。

`python -m hog_engine check --workers 2` 另核对了 24 局、每局 22 个结果字段。两项检查分别验证本地重放和本地两套调用入口的一致性。它们没有验证原生战斗规则的还原程度。

## 优先保留哪些信息

本机 32 个 `samples/hog26-v2` 分片的训练划分共有 3,603 局、3,638 个速猪视角。沿用[预训练的朝向和分窗逻辑](../hog_engine/replays.py)，跳过 2 个无法判断朝向的视角，另有 4,069 次出牌与己方其他出牌落在同一个半秒窗口。剩余 191,870 次单次出牌中，29,785 次与本卡的六个静态候选格之一完全重合，覆盖率 **15.52%**。其中野猪骑士为 72.32%，加农炮为 32.05%，火球为 1.70%。这项统计只衡量静态坐标表示能力，未计算引导替换、合法性或战术效果。

<details>
<summary>用已有的训练分片复算落点覆盖率</summary>

```python
from collections import Counter
from prepare import SAMPLES, base
from hog_engine.env import TILES
from hog_engine.features import ORDER
from hog_engine.replays import examples, rows, sources

total, hits = Counter(), Counter()
paths, _ = sources(SAMPLES)
for row in rows(paths, "train"):
    plays = [(t, base(c), x // 1000, y // 1000)
             for t, own, kind, c, x, y in row["actions"] if own and kind == "play_card"]
    direction = sum(1 if y >= 16 else -1 for _, c, _, y in plays
                    if c not in ("fireball", "the-log"))
    if not direction:
        continue
    labels = {s[0] // 5: s[10] for s in examples(row) if s[10]}
    for tick, card, x, y in plays:
        action = labels.get(tick // 10)
        if action is None:
            continue
        tile = TILES[ORDER.index(card), (action - 1) % 6]
        target = (x, (31 - y if direction > 0 else y) + 1)
        total[card] += 1
        hits[card] += int(tuple(tile) == target)
for card in total:
    print(card, hits[card], total[card], f"{hits[card] / total[card]:.2%}")
print(hits.total(), total.total(), f"{hits.total() / total.total():.2%}")
```

</details>

## 建议的接入顺序

1. **把原始动作和策略编号分开保存。** 每局保留规则、资源和引导版本、双方配置、种子及起手信息。每条指令保留玩家、序号、发出时刻、卡牌形态、手牌槽和原始落点，回执另记受理状态、实际执行时刻与坐标。缺失项标为未知。旧的 49 动作模型继续使用已有输入，新数据单独存放。
2. **先在单局核对结果。** 用相同版本和起手重放双方指令，逐条检查执行记录，最后比胜负、皇冠和六塔血量。报告第一个不同的时刻、事件和单位状态。原始 [IL_Replay_1115](../data/IL_Replay_1115/README.zh-CN.md) 有双方牌组和终局塔血，但没有真实种子和起手。[当前精简样本](../prepare.py)还省去了对手完整牌组和塔血。做精确复盘需要保留原始记录及校准结果，仅凭精简样本无法验收。
3. **再接批量训练。** 用单局与批量运行同一批指令，比较逐步事件和终局，让已结束的对局保持不变。按实际推进量统计模拟秒数，另计每秒完整对局数、请求数和实际执行数。策略只消费自己的观测，实体级快照用于解释例如“加农炮落下后对方单位何时换目标”这类问题。

**第一个验收场景可以选一次加农炮防守。** 固定开局和双方输入，按顺序比较下牌时间、实际落点、部署完成时间、进攻单位首次转向的目标、首次伤害和终局塔血。若落点已经不同，先修正坐标映射。若落点相同但攻击目标不同，再查索敌或部署时序。当前两路汇总特征不足以判定转向时刻，这正是下一步值得增加的观测。
