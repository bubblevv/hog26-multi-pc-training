# 经典进化策略的多机共同训练

当前电脑专项请先看[单炮拉住冰猪后接飞桶](MULTI_PC.md)。本页的 C++ 编译和逐代合并只用于经典进化策略。

多台机器共同训练一个经典 `arena.py` 策略。每代由协调机生成候选策略、对手和赛程，工作机按分片计算，协调机收齐结果后统一更新权重。每台工作机都能从零开始参与，无需历史模型或回放数据。

**先约定一个协调机、一份代码、一个训练名和每台机器的分片编号。** 独立训练得到的 `best.json` 已经过不同的参数更新，无法作为同一代的分片合并。

## 1. 每台机器准备环境

推荐 Python 3.11、Git 和相同版本的 C++17 工具链。Windows 需要 Visual Studio C++ 桌面开发工具，Linux 或 macOS 需要能执行 `c++`。首次运行 `setup_arena.py` 需要联网，程序会校验固定版本的上游源码和许可证，再在本机编译。核心流程无需额外 Python 包。

```bash
git clone https://github.com/bubblevv/hog26-multi-pc-training.git
cd hog26-multi-pc-training
git rev-parse HEAD
python -X utf8 setup_arena.py
python -X utf8 arena.py check --workers 2
python -X utf8 -m unittest -v test_arena.py test_distributed_train.py
```

确认各台机器的 `git rev-parse HEAD` 输出完全相同。训练过程中保持这个版本。切换提交后先重新构建。仓库固定了 Python 和 C++ 源码的换行格式，以免 Windows 自动转换换行导致清单校验失败。

| 参数 | 如何选择 |
| --- | --- |
| `--run` | 整组实验使用同一名称，新实验另取名称。建议用字母、数字、下划线和短横线。 |
| `--root` | 存放所有训练目录的父目录。省略时为当前项目下的 `output/distributed`。 |
| `--shards` | 每个候选有 32 局，可分为 1 到 32 片。一般取机器数，建议先用 2 片试跑。 |
| `--shard` | 该进程负责的分片编号，从 0 开始。同代每片只安排一个工作进程。 |
| `--workers` | 当前机器允许启动的本地 CPU 进程数，范围 1 到 64，默认 6。根据空闲核心数选择。 |
| `--population` | 候选数量，至少 4 且为偶数。默认 36，每代训练 36 × 32 = 1,152 局。 |
| `--generations` | 指定本次训练的目标代数。初次联调可选 2，正式实验可选 120。 |
| `--balanced` | 启用整批用牌覆盖率惩罚，在协调机初始化时指定。 |

## 2. 共享目录下连续训练

适用于局域网共享盘、SMB 或 NFS。共享目录需要支持同目录文件原子替换，所有参与者需要能看到最新文件。每台机器各自保留本地的仓库、编译产物，仅共享训练目录。把下方的 `Z:/training` 换成各机器的挂载路径，例如协调机用 `D:/training`，工作机用映射到此目录的 `Z:/training`。

### 协调机先初始化一次

```bash
python -X utf8 distributed_train.py init --root Z:/training --run team --seed 2602 --generations 120 --population 36 --shards 2 --balanced
```

### 三个终端并行运行

协调机等待本代所有分片，合并后生成下一代清单。**仅启动一个合并进程。**

```bash
python -X utf8 distributed_train.py merge --root Z:/training --run team --follow --workers 4
```

工作机 A 可以和协调机共用一台电脑，在另一个终端执行。

```bash
python -X utf8 distributed_train.py worker --root Z:/training --run team --shard 0 --workers 4
```

工作机 B 在另一台电脑执行。

```bash
python -X utf8 distributed_train.py worker --root Z:/training --run team --shard 1 --workers 4
```

各进程会自动处理后续代数。工作机完成最后一片就退出，协调机完成最后一次验证才结束。若机器少于分片数，可在较快的机器上开多个终端，各领不同编号并相应降低 `--workers`。多代连续模式下，首个工作进程会等待其他分片，不能等它退出再启动下一台。

### 查看状态和评测最佳模型

```bash
python -X utf8 distributed_train.py status --root Z:/training --run team
python -X utf8 distributed_train.py eval --root Z:/training --run team --deals 256 --workers 4
```

训练目录为 `Z:/training/team/`。建议训练结束后再运行 `eval`，它读取最佳模型，在六套固定对手上用独立的测试种子换边评测，向该目录写入 `evaluation.json`。测试集不参与选模。

| 文件 | 用途 |
| --- | --- |
| `state.json` | 协调机已合并到哪一代、权重、动量、历史策略和验证记录。恢复训练要保留整个目录。 |
| `g0001/manifest.json` | 第一代所有工作机使用的同一份清单。 |
| `g0001/shard-000.json`、`g0001/shard-001.json` | 两台工作机各自回传的结果。 |
| `g0001.json` | 第一代验证快照。第 1 代、每 6 代及最后一代会验证并存档。 |
| `best.json`、`latest.json` | 验证选出的最佳策略与最近一次训练状态，两者可能属于不同代。 |

## 3. 没有共享目录时手动交换文件

协调机创建一个新实验。这里用两代示范，不指定 `--root`。

```bash
python -X utf8 distributed_train.py init --run offline --seed 2602 --generations 2 --population 4 --shards 2 --balanced
```

把 `output/distributed/offline/g0001/manifest.json` 原样发给两台工作机，各自放在本地项目的 `output/inbox/manifest.json`。只需清单，手动模式不需要 `state.json`。两台工作机各执行对应的一行。

```bash
python -X utf8 distributed_train.py worker --manifest output/inbox/manifest.json --shard 0 --workers 2
python -X utf8 distributed_train.py worker --manifest output/inbox/manifest.json --shard 1 --workers 2
```

默认结果在清单旁，也可用 `--output` 指定结果文件。将两个工作机的 `shard-000.json`、`shard-001.json` 原样放回协调机的 `output/distributed/offline/g0001/`，然后运行。

```bash
python -X utf8 distributed_train.py status --run offline
python -X utf8 distributed_train.py merge --run offline --generation 1 --workers 2
```

下一代改用 `g0002/manifest.json`。回传文件放入 `g0002/`，合并命令改为 `--generation 2`。每次确认拿到的是本代新文件。训练目录不要提交到 Git，手动接收清单时也可把 `inbox` 放在仓库外。

## 4. 中断与排错

- **进程被关闭或等待超时**　连续模式每代默认等待文件 3,600 秒。可以加 `--timeout 7200`。先用 `status` 查看缺失编号，重启停止的进程并沿用原参数。已经完成的分片会跳过，不需要重新 `init`。
- **缺少下一代清单**　`merge --follow` 会自动补回。手动模式用 `python -X utf8 distributed_train.py plan --run offline`，共享盘再加对应的 `--root`。
- **错代、分片错误或文件损坏**　先备份错误文件。用本代原始清单和正确的 `--shard` 单次重算，替换错误文件，再合并。`status` 统计预期文件名，完整校验发生在合并时。
- **模拟器校验不一致**　确认所有机器使用同一提交及相同工具链，重新运行 `setup_arena.py` 并重算有问题的分片。不同 C++ 标准库可能以不同方式洗牌。程序用三局固定样本检测差异，有限样本无法保证所有跨平台结果相同。
- **升级代码**　当前清单和结果使用协议 2，包含逐局评分。旧协议的未完成实验应在原提交继续，新实验用新名字初始化。已训练的模型仍可在相同引擎源码下读取。

### 合并计算和信任范围

每个候选都打同一组 16 个起手、每个起手双方换边各打一次，共 32 局。工作机按对局索引轮转分工。协调机汇总逐局评分后按单机算法计算均值，在整个批次计算用牌覆盖率。分片边界和结果到达顺序不会改变相同对局数据的更新结果。校验样本不计入训练或验证局数。

清单摘要、分片编号、候选数量和局数用于发现传输错误或混用实验。校验无法证明工作机确实运行了指定计算。请只与可信的参与者共享写权限，保留每代的原始清单和结果以便复核。
