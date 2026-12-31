# 2.6 费速猪专家 · 离线训练

**本项目只训练一套牌，目标是把 AI 练成 2.6 费速猪专家。** 己方固定使用野猪骑士、火枪手、戈仑冰人、加农炮、骷髅兵、冰雪精灵、火球和复仇滚木。其他卡组只用来陪练，检验速猪如何应对不同打法。

[项目大纲](docs/PROJECT_OUTLINE.md)列出要练的五项能力、推荐存档、当前对阵和验收标准。[专项训练指南](docs/SPECIALIST_TRAINING.md)提供训练、续训和复盘命令。训练和评测在本地 CPU 上完成，无需游戏账号或 GPU。

## 多台电脑一起练冰猪接桶

从 [多机训练指南](docs/MULTI_PC.md) 开始。速猪用一座加农炮拉住冰人和野猪，接着练怎样以更低的塔损和费用防住正桶或偏桶。每个候选由同一台电脑完成换边，协调机收齐 96 个任务后统一选招。**新机不需要旧模型、真人回放、游戏安装包或模拟器。**

每台电脑使用 Python 3.11 和同一份代码。先下载依赖，之后训练可以断网。

```bash
git clone https://github.com/bubblevv/hog26-multi-pc-training.git
cd hog26-multi-pc-training
python -m pip install numpy==2.4.6 royalesim==0.1.76
python -B -X utf8 -m unittest test_distributed_reserve
```

两台电脑共用一个可写的训练目录。下面用 `Z:/hog26/check01` 举例，也可以[手动传回执](docs/MULTI_PC.md#没有共享盘)。第一台电脑先创建清单，再分别执行各自的任务。

| 位置 | 联调命令 |
| --- | --- |
| A 先创建一次 | `python -B -X utf8 distributed_reserve.py init --dir Z:/hog26/check01 --shards 2 --smoke` |
| A | `python -B -X utf8 distributed_reserve.py worker --dir Z:/hog26/check01 --shard 0` |
| B | `python -B -X utf8 distributed_reserve.py worker --dir Z:/hog26/check01 --shard 1` |
| A 等两台都完成 | `python -B -X utf8 distributed_reserve.py merge --dir Z:/hog26/check01` |

联调只生成 `smoke.json`。正式运行换用新目录，初始化时去掉 `--smoke`。GitHub 同步源码，训练回执和模型留在本地或共享盘。需要训练早期的经典进化策略时，使用[另一套多机命令](docs/DISTRIBUTED_TRAINING.md)。

下文还记录了历史实验和本机回放流程。仓库不附带 `output/`、`samples/`、卡图、客户端素材或本机模型。指向本地服务及存档的链接需要相应环境。新机离线训练无需执行原生或 Android 命令。

## 离线打一整局，保存指令看回放

双击 [速猪原生对战.cmd](速猪原生对战.cmd)，在[对局库](http://127.0.0.1:8775/matches)选「游戏」开头的整局。**到 MuMu 的 Hog26-Render-15 窗口看战斗**。游戏客户端负责战场、动作、特效和结算。网页可以暂停、换边、定位出牌和查看塔血、手牌及圣水。找不到窗口时点「显示游戏窗口」。

原生新局双方的八张卡、国王塔、公主塔默认均为 **16 级**。看冰人＋小骷髅防野猪，可直接打开[右桥先下冰人](http://127.0.0.1:8775/matches?id=full-native-16-bridge-right-2026135006&seat=1&play=1)或[左桥先下小骷髅](http://127.0.0.1:8775/matches?id=full-native-16-bridge-left-2026134006&seat=1&play=1)。速猪在下方。点「＋」前进 0.05 秒，点「首波结束」看 30 秒时的塔损和反打。

[16 级皇家巨人换边局](http://127.0.0.1:8775/matches?id=full-native-16-royal-giant-20261229&seat=1&play=1)可直达[10.50 秒架炮](http://127.0.0.1:8775/matches?id=full-native-16-royal-giant-20261229&seat=1&tick=210&play=0)和[38.00 秒下猪](http://127.0.0.1:8775/matches?id=full-native-16-royal-giant-20261229&seat=1&tick=760&play=0)。点「新建整局」可指定陪练和种子。双方保留起手和队列，换边打两局，复算通过后入库。点「保存对局」可导出一份 JSON，皇家巨人这对共 1,149 字节，回放无需模型。[原有 968 字节旧局](http://127.0.0.1:8775/matches?id=full-native-royal-giant-20261229&seat=1&play=1)仍按原等级播放。

本机使用已配置的 **15.535.13 客户端**和配套离线接口，保留该版基础卡牌和观战界面。16.635.1 未通过这项验证。电脑模拟可双击 [速猪对战平台.cmd](速猪对战平台.cmd)，使用 RoyaleSim 和网页战场。详见[整局回放说明](tools/hog_lab/README.md#离线整局对战与回放)。

## 用 2.6 速猪解对手的牌

双击 [速猪单卡复盘.cmd](速猪单卡复盘.cmd)，从[逐卡示范](http://127.0.0.1:8767/defense.html?best=all)开始看。每种形态一局，共 188 局。点「清场」「换边」「下一张」逐张检查。示范包含训练起手和额外搜索。[验收精选](http://127.0.0.1:8767/defense.html?best=1)只用留出起手，保留模型当时的出牌。[离线总表](output/hog_engine/hog26_defense_exact_1229/速猪单卡防守总表.html)并列展示两席结果，还能按卡名、用费和塔损筛选或排序。

在「单牌」「组合」「未见组合」中选择起手，换边查看清场时的参防兵力，再对照留猪和接猪的结果。点「换手牌和落点」可改牌序、初始圣水与敌方点击格。训练口径和命令见[专项指南](docs/SPECIALIST_TRAINING.md)。

双击 [速猪全卡复盘.cmd](速猪全卡复盘.cmd)，打开[本机复盘页](http://127.0.0.1:8766/)。在 124 张基础牌、46 种觉醒和 18 种精英形态中选对手，展开「三路 × 五种起手」，点任一格看出牌顺序和两席塔损。点「下一手」看具体落点。可拖动时间、换边、改落点，再把自己的方案保存为一份小 JSON。画面在本机实时绘制，播放不需要视频。

想直接找稳妥的出牌，展开「三路 × 五种起手」，切到「半秒内更稳」，点对应格子。想比较用费，打开[中路气球起手 1](http://127.0.0.1:8766/?card=balloon%3Abase&lane=8&hand=1&pick=safe&lag=5)。整套晚 0.25 秒时，4 费炮加冰雪精灵能零塔损，5 费火枪手加冰雪精灵还能反打 1,041 点。点「方案对照」里的各行查看回放。

再试[中路皇家巨人起手 1](http://127.0.0.1:8766/?card=royal-giant%3Abase&lane=8&hand=1&pick=shift&lag=1)。在「整套试延时」里点同一列的两个格子，比较两套 4 费防守。候选晚 0.05 秒会掉 490 点，备选在 0 到 0.50 秒的全部 11 个时刻都能守住。展开「单步试时机」可单独移动某一手。

这里比较的是指定进攻下的单波防守，战斗由本地 RoyaleSim 计算。图集、卡表和小型对局库复用本机文件。详见[使用与重建说明](tools/hog_lab/README.md)。

## 用真人胜局和历史对手训练速猪

从真人速猪胜局学选牌和落点，再练低费防守、抢轮转下猪、防守反打和法术收尾。专项入口使用本地 RoyaleSim，每张牌有 12 个候选落点，可启用精英火枪手、觉醒加农炮和觉醒骷髅兵。

下面的短程示例用于检查流程。只做胜局预训练时，新运行可设 `--updates 0`，直接将预训练策略保存为 `best`。启用预训练的新运行会在后续晋级时持续与这份冻结策略比较。

```powershell
python -X utf8 -m hog_engine specialist-train --run hog26_new --forms --updates 8 --workers 4
python -X utf8 -m hog_engine specialist-status --run hog26_new
python -X utf8 -m hog_engine specialist-eval --run hog26_new --baseline all --deals 8 --first-seed 1730000000 --workers 4
python -X utf8 -m hog_engine specialist-review --run hog26_new --first-seed 1730000000
```

下文保留数值核对、其他训练环境和历史实验的用法，按具体的速猪问题选用。

## 离线查卡与 RoyaleAPI 对照

[国际服 11～16 级卡牌库](docs/BATTLE_CARDS.md)收录 124 张基础牌、46 种觉醒、18 种精英形态和 5 种塔。直接打开 `output/cards/cards.html`，默认显示 16 级。用“等级对照”分别设置攻击方和目标等级，用“地图落点”查看 18×32 格场地、两席位的部署区和真人回放。图标和数据都内嵌在网页里，复制这一份文件即可离线使用。查询或重新导出只需 Python 标准库。

在“塔”页查看[充能时间](docs/BATTLE_CARDS.md#塔的充能时间)和普攻间隔。网页、CSV 和命令行都能用“煎饼塔”或“飞刀公爵塔”查找对应的塔。

```powershell
python -X utf8 -m hog_engine cards 蛮羊骑士
python -X utf8 -m hog_engine cards 火球 --level 11
python -X utf8 -m hog_engine.card_report
```

如需从 RoyaleAPI 获取历史表，运行 `python -X utf8 collect_royaleapi.py --download`，然后重新生成页面。旧表用于核对名称、ID 和部分数值。当前参考值采用 2026 年 12 月的公开数值表和官方平衡公告，原训练存档和模拟器登记范围保持不变。

## 按实战等级训练

[分级训练与地图核验](docs/LADDER_TRAINING.md)使用本地 RoyaleSim 0.1.76。新入口默认双方八张牌、国王塔、塔兵均为 16 级。`--league` 统一为 11 级，也可以分别指定双方等级和单张牌的等级。旧引擎和旧存档沿用原规则。

```powershell
python -X utf8 -m hog_engine ladder-train --run ladder16 --updates 2
python -X utf8 -m hog_engine ladder-train --run league11 --league --updates 2
python -X utf8 -m hog_engine ladder-train --run mixed --enemy-level 15 --card-level 火球=14 --updates 2
python -X utf8 -m hog_engine ladder-eval --run ladder16 --deals 4 --first-seed 1680000000
```

## 在 MuMu 上持续训练和验证

[原生训练说明](docs/NATIVE_TRAINING.md)介绍如何让 2.6 速猪模型在已准备好的 Daybreak 离线引擎中对战，用真人回放找出漏用的牌，再通过换边对局决定是否替换最佳模型。每轮完成后自动保存，支持中断和续训。原生评测的对手是冻结模型和脚本，得分不能当作真人胜率。

已有原生存档时，在 PowerShell 中指定运行名和设备。首次训练需要指定源模型，见[首次运行](docs/NATIVE_TRAINING.md#首次运行)。

```powershell
python -X utf8 -m hog_engine native-status --run mumu_native_20261226
python -X utf8 -m hog_engine native-train --serial 127.0.0.1:16416 --run mumu_native_20261226 --resume --forever
```

## 模仿学习与 PPO 自对弈

新增的 [hog_engine 训练引擎](docs/HOG_ENGINE.md) 支持回放预训练、批量仿真、历史策略对练、换边选模和断点续训。只需 Python 3.11、NumPy 和 C++17 工具链就可以先跑经典模式。首次构建校验上游头文件。

```bash
python -m pip install "numpy>=1.24"
python -m hog_engine build
python -m hog_engine check --workers 2
python -m hog_engine train --run ppo_demo --pairs 4 --updates 2 --gate-deals 2 --workers 2
python -m hog_engine select --run ppo_demo --deals 8
python -m hog_engine eval --run ppo_demo --checkpoint selected --deals 8
```

上述小赛程用于检查流程。正式训练有 `prepare.py` 生成的回放时，加 `--il-epochs 6`。建议在训练完成后用 `select --run <运行名> --deals 1024` 独立复核，再用 `eval --checkpoint selected` 评测。若 PPO 没有稳定超过基线，复核会保留模仿学习起点或原规则。模型和报告写入 `output/hog_engine/<run>/`。

有完整 12 月本地存档的机器还可以使用 `--rules december`。下文的经典进化搜索和多机分片入口仍然可用。

也可以[把经典版对局放在 MuMu 或安卓设备上运行](docs/ANDROID_TRAINING.md)，由主机训练和选模。此模式使用仓库已有的 C++ 数值模拟器。视频同版 Daybreak Python 客户端有独立的安装和服务检查命令。已装预编译探针的 MuMu 可[验证两局原生对战](docs/ANDROID_TRAINING.md#在已准备好的-mumu-上验证两局原生对战)。

## 每台机器先做一次

推荐 Python 3.11 和 C++17 编译器。Windows 安装 Visual Studio 的“使用 C++ 的桌面开发”工具，Linux 或 macOS 需提供 `c++` 命令。经典训练只用 Python 标准库。首次构建需要联网下载并校验固定版本的上游头文件。

```bash
git clone https://github.com/bubblevv/hog26-multi-pc-training.git
cd hog26-multi-pc-training
git rev-parse HEAD
python -X utf8 setup_arena.py
python -X utf8 arena.py check --workers 2
python -X utf8 -m unittest -v test_arena.py test_distributed_train.py
```

各机应使用同一提交及一致的编译工具链。训练期间请保留该版本。只有本地历史模型缺失时，对应的存档测试会跳过。

## 先在本机试跑一代

下面五条命令顺序执行即可。两份结果都交给协调机后，合并 128 局训练数据，再用 384 局独立验证选择模型。

```bash
python -X utf8 distributed_train.py init --run demo --seed 2602 --generations 1 --population 4 --shards 2 --balanced
python -X utf8 distributed_train.py worker --run demo --shard 0 --workers 2
python -X utf8 distributed_train.py worker --run demo --shard 1 --workers 2
python -X utf8 distributed_train.py merge --run demo --follow --workers 2
python -X utf8 distributed_train.py eval --run demo --deals 8 --workers 2
```

打开 `output/distributed/demo/` 查看最佳模型 `best.json`、最新状态 `latest.json` 和测试结果 `evaluation.json`。再次新建训练时请换一个 `--run` 名称。

## 两台机器一起训练经典进化策略

把 `Z:/training` 换成每台机器上指向**同一共享目录**的路径。先由协调机执行一次初始化。

```bash
python -X utf8 distributed_train.py init --root Z:/training --run team --seed 2602 --generations 120 --population 36 --shards 2 --balanced
```

然后在三个终端分别启动下列命令。协调机可以兼任工作机 A。三个进程会连续运行到目标代数，**多代训练需要并行启动**。

| 角色 | 命令 |
| --- | --- |
| 协调机 | `python -X utf8 distributed_train.py merge --root Z:/training --run team --follow --workers 4` |
| 工作机 A | `python -X utf8 distributed_train.py worker --root Z:/training --run team --shard 0 --workers 4` |
| 工作机 B | `python -X utf8 distributed_train.py worker --root Z:/training --run team --shard 1 --workers 4` |

用 `python -X utf8 distributed_train.py status --root Z:/training --run team` 查看进度和缺少的分片。中断后重启对应命令即可。**没有共享目录时**，可以只传每代的清单和分片 JSON，详见[多机训练、手动传输与恢复](docs/DISTRIBUTED_TRAINING.md)。

参与者必须从同一份清单出发。协调机汇总每个候选的逐局评分和用牌计数，统一更新一次策略。不同团队独立训练的 `best.json` 不能直接合并。这里的 `distributed_train.py` 配合 `arena.py` 使用。RoyaleSim 接桶专项使用 [distributed_reserve.py](docs/MULTI_PC.md)，两种清单互不通用。

## 单机训练

```bash
python -X utf8 arena.py train --run my-run --seed 2602 --workers 6 --population 36 --generations 120 --balanced
```

## 历史实验说明

以下 `output/` 路径是原实验的本地存档，GitHub 不随源码发布历史模型、回放、编译产物或生成报告。上面的训练流程不依赖这些文件。另见[贡献说明](CONTRIBUTING.md)。

**12 月更新**　先看 12 月离线评测报告（`output/holdout/report.html`）和 [数据、结论及复验方法](DECEMBER.md)。推荐保留 run2605 第 96 代（`output/dec25/selected.json`）作为离线主模型。12 月 25 日新增的 308 套对手上，每个策略各模拟 8,160 局基础对局，第 96 代得分率 84.50%，第 84 代 79.11%。原第 84 代及旧版六套对手实验均已保留。两轮评测的对手、规则和起手不同，不能横向比较绝对分数。当前未启用实战。

## 旧版六套固定对手实验

打开 交互报告（`output/arena/report.html`）可查看训练曲线、六套对阵、八张牌的使用次数、卫队猪出牌统计、48 个胜负样例和模型互打结果。直接双击生成的 HTML 即可使用，数据已内嵌。查看原始文件时请保留同目录下的模型和数据表。

**hog26_03 第 84 代（`output/arena/hog26_03/g0084.json`）是后续训练的对照。** 它在六套固定对手中初测得分率最高，换一批起手复测 24,576 局，23,095 胜、0 平、1,481 负，得分率 93.97%。其中卫队猪变体最难，得分率 82.23%。旧版模型均为 56 个权重配合预设规则，需要本项目的离线程序来执行。全程使用本地 CPU，没有操作游戏账号。模拟分数不能外推到真人天梯。

## 四组训练的结果

| 存档 | 训练种子 | 训练方式 | 验证选出的代数 | 六套初测 | 六套复测 | 循环赛 |
| --- | ---: | --- | ---: | ---: | ---: | ---: |
| `hog26_02` | 2602 | 常规 | 102 | 91.48% | 91.26% | 59.16% |
| `hog26_03` | 2602 | 均衡 | 84 | 93.94% | 93.97% | 59.43% |
| `hog26_04` | 2603 | 常规 | 102 | 91.08% | 91.18% | 45.91% |
| `hog26_05` | 2603 | 均衡 | 96 | 91.50% | 91.71% | 35.49% |

得分率按每胜 1 分、平局 0.5 分、负局 0 分计算。四个模型各训练 120 代，每代 36 个候选策略，每个候选打 32 局。每次训练使用 6 个并行工作进程，合计 **552,960 局训练、32,256 局验证**。校准前的试跑 `hog26_01` 与单独的早期评测 `hog26_02/evaluation.json` 均未计入本报告。

- 训练时每个候选策略对当前、历史和初始速猪策略分别打 10、8、2 局，对卫队猪变体打 8 局，对巨人打 4 局。双方交换席位。常规组优化胜负、塔数和塔血，均衡组另对整批对局中场均打出不足一次的卡牌扣分。每次选代按初始速猪、卫队猪、巨人各占 50%、30%、20% 的验证得分率加权，均衡组再扣用牌不足的分数。
- 初测（`output/arena/games.csv`）从种子 2,200,000,000 开始。初始策略和四个模型各对六套固定对手打 12,288 局，共 61,440 局。未经训练的初始策略得分率为 34.20%。飞桶诱饵、皇家巨人和皮卡野猪三套未参加训练和选代。循环赛（`output/arena/duels.csv`）的六个配对各打 2,048 局，共 12,288 局。
- 2602 复测（`output/arena/confirmation_2602.csv`）和 2603 复测（`output/arena/confirmation_2603.csv`）从种子 2,300,000,000 开始，两组共享相同测试条件。每组两个模型各打 24,576 局固定对手，再互打 16,384 局，合计 131,072 局。两轮评测和循环赛共 204,800 局。双方使用同一测试种子换边打两局，区间估计以这两局的平均值为单位，只衡量测试起手的变化。
- 两个种子下，均衡组对皮卡野猪的复测得分率分别比常规组高 7.57 和 5.66 个百分点。2603 组对飞桶诱饵则低 3.13 个百分点。直接交手时，2602 和 2603 的均衡组得分率分别为 52.69% 和 43.45%。不能据此认为均衡训练在所有对阵中都有优势。

## 如何复盘卫队猪

打开报告默认的均衡 2602 模型，进入“出牌记录”，可在种子 `2200010000` 的两个席位间切换。胜局中，对手第 40.5 秒出皇家野猪，模型第 41 秒放加农炮、第 42 秒放戈仑冰人，180 秒结算时对手右塔已被摧毁。负局中，模型在对手首次下皇家野猪后 1.5 秒也放了加农炮。300 秒时双方都剩两塔，最低存活塔血为 1,512 对 1,757，模型落败。

汇总 卫队猪出牌日志（`output/arena/actions.csv.gz`）中该模型的 2,048 局，首次下野猪的中位时间为 25.5 秒，初始策略为 7 秒。对手下皇家野猪后还能观察完整 5 秒的 12,951 次中，模型有 9,728 次在这段时间内下加农炮，占 75.1%。可先复盘下猪时的余费及加农炮轮转。时间先后只能描述打法，无法证明单个动作决定胜负。

## 环境与复现

本机使用 Python 3.11 和已编译的 C++17 工作进程。运行评测和测试均可离线完成。迁移时可用 `python -X utf8 setup_arena.py` 获取并校验固定版本的 [ClashRoyaleAi 源码和 MIT 许可证](https://github.com/itzik123/ClashRoyaleAi/tree/ec28641b59e08967dca6b9b8c86d10f2f391182e)，再编译。Windows 使用 Visual Studio C++ 工具链。已有源码时直接校验本地文件。

| 命令 | 用途 |
| --- | --- |
| `python -X utf8 arena.py check --workers 6` | 检查双方独立伤害、同种子重放和换边结果 |
| `python -X utf8 arena.py trace --run hog26_03 --deck 1 --seed 2200010000 --seat 0` | 重放卫队猪胜局并写出 JSON，席位改为 1 可重放负局 |
| `python -X utf8 compare.py --refresh` | 核对存档、逐局塔血、胜平负、换边、出牌和汇总，重新生成 报告（`output/arena/report.html`）与 汇总（`output/arena/comparison.json`） |
| `python -X utf8 compare.py --rerun --workers 6` | 用四个已保存模型重跑完整评测，通过核验后更新报告与数据表 |
| `python -X utf8 audit_actions.py` | 独立复算卫队猪出牌指标，按胜负分组 |
| `python -X utf8 -m unittest -v test_arena.py test_distributed_train.py` | 测试换边、断点续训、结算、统计和多机分片协议 |

新训练请另取存档名，例如 `python -X utf8 arena.py train --run hog26_new --balanced --seed 2602 --workers 6 --population 36 --generations 120`。常规组去掉 `--balanced`。中断后使用相同参数追加 `--resume`，代数表示累计目标。`best.json` 是验证选择的模型，`latest.json` 保存续训状态，`gNNNN.json` 是各次验证的快照。`compare.py` 顶部的 `RUNS` 按同种子的常规、均衡顺序指定存档。

### 模拟边界

按 [经典八张牌](deck.json) 的基础形态与公主塔运行，国王塔和公主塔初始血量为 6,144 和 3,584。场景在 [hog_cpu.cpp](hog_cpu.cpp) 固定，法术对塔按 [RoyaleAPI 数值表](https://github.com/RoyaleAPI/cr-api-data/tree/master/docs/json) 的减伤比例调整。两侧独立测试的火球、滚木、火箭、小电伤害为 207、54、371、58，无人防守的野猪造成 1,902 点伤害。

双方每 0.5 秒根据同一出牌前局面决策，可用落点有限。120 秒起双倍圣水，180 秒起三倍圣水。国王塔被摧毁时结算，180 秒起存活塔数不同也结算。到 300 秒仍同塔数时，比存活塔中最低的绝对血量。2602 直接交手复测有 12,263 局打满时间，占 74.85%。若把这些局全部改计为平局，均衡组得分率会降至 49.56%。固定规则对手、模拟时序和卡牌数值均可能影响结果。

## 独立实验 · 高分回放的下一张牌预测

下面的回放数据和工具独立于上面的自对弈实验。训练四个离线策略时未使用这些回放。

在已知高手此刻要出牌的前提下，只看此前的出牌记录，能否猜中他接下来选哪张牌？先与“每次都猜最常用的牌”比较。这个实验可以在 CPU 上运行，不要求打开 MuMu。

筛选野猪骑士、火枪手、戈仑冰人、加农炮、骷髅兵、冰雪精灵、火球和复仇滚木。筛选时合并同名卡的进化和英雄形态，样本保留原始卡名。

### 数据与空间

使用 [IL_Replay_1115](https://huggingface.co/datasets/A1A2CV3/IL_Replay_1115) 的匿名高分天梯记录，详见[来源说明](data/IL_Replay_1115/README.zh-CN.md)。此批数据来自 RoyaleAPI，独立于皇室 TV 录屏。前期统计覆盖 119,539 局 Ultimate Champion 对战，双方按各自卡组计数，经典八张出现 4,530 次。镜像对战可贡献两个视角。

32 个原始回放分片合计约 455 MB，现仅保留清单、出处和本地读取依赖。后续逐份下载并校验，每份最多约 15 MB。成功保存压缩样本后清除本次新下载的分片，已有分片保留。预留空间还要考虑压缩样本、模型和运行时临时文件。

### 回放工具

| 命令 | 作用 |
| --- | --- |
| `python -X utf8 prepare.py` | 仅检查本地卡组和数据清单 |
| `python -X utf8 prepare.py --fetch 1` | 用第一份回放筛出同款卡组，检查规模 |
| `python -X utf8 prepare.py --fetch 32` | 按需扩展到全部分片，跳过已筛好的样本 |
| `python -X utf8 study.py --train` | 在已筛选样本上训练并验证，保存至 `output/imitation.json` |

准备脚本需要 DuckDB 1.4.4，可用 `python -m pip install --target .lib duckdb==1.4.4` 安装。初次运行先用一份，记录耗时、内存和命中率，再决定是否扩大样本。

### 结果怎么读

按整局 ID 稳定分组，约 80% 训练、10% 验证、10% 留作最终测试。同一局两边留在同一组。模型统计己方前两张、五秒内对手最近一张和野猪打出后已过几张牌，稀疏局面回退到更简单的统计。预测时只看更早时刻的动作。同一时刻出牌互不可见，赛果不进特征。

首选和前三命中率衡量模仿程度。回放没有真实起手、连续单位状态和完整实时费用信息，模型有可能猜到手中没有的牌。命中率不能代替胜率，也无法证明打法最优。

皇室 TV 录屏的独立识别检查见 [战场识别说明](FIELD_VISION.md)，其中的图像未用于训练上述选牌模型。
