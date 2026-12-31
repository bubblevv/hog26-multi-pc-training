# 多台电脑共同训练冰猪接桶

目标是让 2.6 速猪单炮拉住冰人和野猪后，在公主塔仍被占用时选好下一手。训练涵盖两种野猪进桥位置、四个出桶时机、正桶与偏桶各自的同路和反路、三种可用手牌，共 96 个任务，21,472 个候选。每个候选先测一组换边，明显漏防或不能出牌的会提前停止。入选候选必须测完两种冰猪间隔、左右镜像和两席共八个结果。按受损席数、最高塔损、总塔损、用费和动作数排序，每档费用最多留 12 个方案。

**分工单位是任务。** 一台电脑既能协调也能计算。各台独立安装相同代码和依赖，GitHub 只负责分发源码。计算在本地 CPU 上运行，无需 MuMu、账号、真人录像或旧模型。协调机只收清单和回执，不对多份权重求平均。

## 首次安装

每台电脑都运行下面的命令。使用 64 位 Python 3.11，建议在空虚拟环境中安装。对照各机的提交号，整个实验期间保持一致。

```bash
git clone https://github.com/bubblevv/hog26-multi-pc-training.git
cd hog26-multi-pc-training
git rev-parse HEAD
python -m pip install numpy==2.4.6 royalesim==0.1.76
python -B -X utf8 -m unittest test_distributed_reserve
```

如果设备从头到尾不能联网，可在同系统、架构和 Python 版本的联网机器上运行 `python -m pip download --only-binary=:all: -d wheels numpy==2.4.6 royalesim==0.1.76`。将源码和 `wheels` 一起拷过去，在离线机器执行 `python -m pip install --no-index --find-links wheels numpy==2.4.6 royalesim==0.1.76`。

## 两台电脑先联调

示例用共享盘 `Z:/hog26`。替换成实际可读写路径，允许两台机器对同一文件夹使用不同盘符。先在 A 上初始化一次。每次使用空目录。

```bash
python -B -X utf8 distributed_reserve.py init --dir Z:/hog26/check01 --shards 2 --smoke
```

A 在自己的终端领第 0 片。

```bash
python -B -X utf8 distributed_reserve.py worker --dir Z:/hog26/check01 --shard 0 --workers 2
```

B 同时领第 1 片。

```bash
python -B -X utf8 distributed_reserve.py worker --dir Z:/hog26/check01 --shard 1 --workers 2
```

A 可随时查看进度，等两片都显示 `2/2` 后合并。联调只生成四个任务的 `smoke.json`。

```bash
python -B -X utf8 distributed_reserve.py status --dir Z:/hog26/check01
python -B -X utf8 distributed_reserve.py merge --dir Z:/hog26/check01
```

## 正式运行

换一个目录，去掉 `--smoke`。下面第一行由 A 执行，第二、三行分别交给 A、B，最后两行由 A 执行。

```bash
python -B -X utf8 distributed_reserve.py init --dir Z:/hog26/reserve01 --shards 2
python -B -X utf8 distributed_reserve.py worker --dir Z:/hog26/reserve01 --shard 0 --workers 2
python -B -X utf8 distributed_reserve.py worker --dir Z:/hog26/reserve01 --shard 1 --workers 2
python -B -X utf8 distributed_reserve.py status --dir Z:/hog26/reserve01
python -B -X utf8 distributed_reserve.py merge --dir Z:/hog26/reserve01
```

更多机器可在初始化时增加 `--shards`，正式任务最多 96 片。每片只运行一个工作进程组，编号从 0 开始。每台按空闲 CPU 调整 `--workers`。电脑掉线后，确认原进程已退出，再在任一台用原片号重跑。已通过校验的任务会跳过。

## 没有共享盘

1. A 把示例路径改成 `output/reserve01`，只在 A 初始化。将生成的 `manifest.json` 原样复制到 B 的同名目录。B 无需重新初始化。
2. 各自运行对应的 `worker`，把 `--dir` 改成本地路径。B 完成后把整个 `shard-001` 子目录复制回 A，和 `shard-000` 并列。可用 U 盘或私有文件同步工具传递。
3. A 执行 `status` 和 `merge`。留存清单、各片回执和最终策略以便复核。不要把回执推到公开仓库。

## 结果和边界

- 程序核对任务编号、实验编号、训练源文件、引擎和卡表版本、回执摘要与双席记录。缺片会列出任务编号并拒绝合并。错版或损坏时保留原文件，另存故障副本后用同一份清单补算。只与可信工作机共享写权限。
- `policy.json` 的格式与 [单机搜索](../hog_engine/defense/offline_ice_reserve.py) 相同。[炮位评分表](../data/ice_cannon_scores.json) 只含前序实验编号和 41 条数值记录，用于兼容原策略版本校验。无需复制任何私人训练目录。
- 对同一批 96 份旧回执重分 5 片后合并，策略文件与单机逐字节一致。此批模型内容摘要为 `f154b6c700e64f848f1127720e3be89e232eaef89ef0c35005018f9ce2012a88`，可与合并命令打印的摘要对照。平台差异或版本变化应单独排查。
- 产出为限定起手的局面策略，单独保存在本次目录。没有自动替换整局 PPO 模型。比较新打法时要换未参与训练的牌序和出桶时间，再按相同起手、队列、费用换边，检查单席退步和用费。
- [经典多机进化训练](DISTRIBUTED_TRAINING.md) 使用另一套命令和回执。已有旧仓副本请保留本地存档，在新目录重新克隆，避免混合历史。
