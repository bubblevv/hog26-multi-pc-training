# IL_Replay_1115

[English](https://huggingface.co/datasets/A1A2CV3/IL_Replay_1115)

这是 2026 年 11 月 15 日冻结的《皇室战争》匿名回放集，共 **156,160 局 1v1 回放**和 **10,976,839 条出牌及技能动作**。时间跨度为 11 月 4 日至 15 日（UTC）。数据可用于离线对局分析和模仿学习研究。

## 收录范围

| 模式或分组 | 局数 |
| --- | ---: |
| 天梯 · Grand Champion | 365 |
| 天梯 · Royal Champion | 35,506 |
| 天梯 · Ultimate Champion | 119,539 |
| 终极挑战 · 胜方第 10 胜 | 287 |
| 终极挑战 · 胜方第 11 胜 | 243 |
| 终极挑战 · 胜方第 12 胜 | 220 |
| **合计** | **156,160** |

天梯共 155,410 局，终极挑战共 750 局。两张表均使用 `train` split。用于评估时，按 `replay_tag` 分组切分，使同一局的双方视角和全部动作归入同一集合。

## 文件和字段

结构参考 VanguardX101/IL_Replay。

| 路径 | 内容 |
| --- | --- |
| `replays/part-*.parquet` | 每局一行，记录模式、赛果、皇冠数、动作数、段位或挑战胜场，以及完整的 `payload_json`。 |
| `actions/part-*.parquet` | 每个动作一行。以 `replay_tag` 关联回放，以 `source_index` 恢复局内原始标记顺序。 |
| `manifest.json`、`SHA256SUMS` | 收录统计、匿名化说明、读取校验结果，以及全部 64 个 Parquet 分片的 SHA-256。 |
| `LICENSE` | 适用于下文所述原创贡献的 Apache License 2.0 正文。 |

回放保留双方卡组与展示等级、塔兵与等级、终局塔血、皇冠数、赛果、可用的相对时长和完整动作。
动作时钟为 20 Hz。

## 读取数据

从本地数据集目录运行。

```python
import json
from datasets import load_dataset

replays = load_dataset("parquet", data_files="replays/*.parquet", split="train", streaming=True)
actions = load_dataset("parquet", data_files="actions/*.parquet", split="train", streaming=True)

row = next(iter(replays))
payload = json.loads(row["payload_json"])
assert payload["source"]["replay_tag"] == row["replay_tag"]
assert len(payload["events"]) == row["event_count"]
```
## 适配 FirstLight 引擎

使用 FirstLight 的读者需要为自己的引擎版本编写适配层。先核对目标版本接受的字段和验证口径。以原 IL_Replay 导入器为例，它要求 `royaleapi-battle-actions.v1`，字段与校验计数和本数据集存在差异。

- **引擎与资源版本。** 采集批次以客户端版本号 `160635007`、资源基线 `16.635.8-062a11e0` 进行过兼容性抽样。按目标运行时版本和主机架构核对对应的客户端和资源。卡牌形态、塔兵、模式 ID 与等级上限由目标目录解析。
- **代码与执行语义。** 根据 `data_i` 将 `team`、`opponent` 映射到引擎阵营。核对坐标转换、来源动作顺序、20 Hz tick 的含义、输入提交与动作执行的时序，以及技能来源如何绑定到运行时对象。卡组形态和单次出牌形态分别处理。
- **初始化与准入。** 校准一组可执行的候选开局与随机种子。导出训练缓存前核对实际执行的动作、胜负、皇冠数和终局塔血，按目标引擎的格式报告缺失字段和拒收场次。

## 匿名化与数据边界

回放 ID 为仅在本版本内使用的随机 UUID4。玩家代号 `player-1` 和 `player-2` 每局重置。记录中已移除原始标识、链接、精确对局与采集时间、原始网页、来源路径和逐局来源哈希。持有原始轨迹的一方仍可能通过相同动作序列匹配对局。数据包含离散动作和终局结果，未收录原始随机种子、开局手牌、循环牌序和连续战斗状态。

## 许可与来源

原创说明文档和可授权的整理成果采用 Apache License 2.0。