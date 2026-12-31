# 在 MuMu 上运行离线训练

主机上的 Python 负责策略推理、PPO 更新、存档和选模。安卓端的 [C++ 进程](../hog_engine/android_worker.cpp)使用仓库已有的经典数值模拟器，负责双方出牌、战斗推进和终局结算。每秒 10 刻，每次决策最多推进 5 刻，动作仍为等待和 48 个候选落点。安卓端无需登录账号、安装 APK 或取得 root 权限。

视频中的原生战斗服务采用另一套规则和接口。文末说明如何单独检查它。`android-train` 的训练、测速和选模结果仅适用于本项目数值模拟器。要用原生引擎做连续训练和回放纠偏，请看 [native-train 使用说明](NATIVE_TRAINING.md)。

## 首次构建

在仓库根目录打开 PowerShell。需要 Python 3.11、NumPy、Android SDK Platform-Tools、NDK 和已授权的 64 位 Android 设备。编译目标为 API 24，支持 x86_64 和 arm64-v8a。本机验证使用 MuMu、Android API 32、x86_64 和 NDK 28.2.13676358。SDK 不在默认位置时可设置 `ANDROID_SDK_ROOT`，固定 NDK 时用 `ANDROID_NDK_HOME`。

```powershell
python -m pip install "numpy>=1.24"
$sdk = if ($env:ANDROID_SDK_ROOT) { $env:ANDROID_SDK_ROOT } else { "$env:LOCALAPPDATA\Android\Sdk" }
& "$sdk\platform-tools\adb.exe" devices -l
$device = "127.0.0.1:16416"
python -X utf8 -m hog_engine android-build --serial $device
python -X utf8 -m hog_engine android-check --serial $device --workers 2
```

将 `$device` 设为列表中状态为 `device` 的目标序列号。所有命令均使用本机 5037 端口上的 ADB 服务。构建会校验上游头文件，首次缺少缓存时需要联网。程序保存在 `.lib/arena-ec28641b59e0/hog-android-<ABI>`，另存同名的 `.sha256` 校验文件。

检查会对六套卡组、两组起手和两个席位执行 24 局，核对批量接口与同一设备上的单局入口，每局比较 22 个结果字段。同时检查提前结束的对局保持不变、重复重置复现初始状态。不同 C++ 标准库可能采用不同洗牌实现，同一随机种子在 Windows 和安卓上的起手可能不同。

以种子 41 的经典版镜像局为例，本机 Windows 侧起手是冰人、骷髅兵、火球和滚木，MuMu 侧是野猪骑士、骷髅兵、冰精灵和火球。安卓侧记录双方引导动作并重新执行，两个席位的 360 步输出都能逐字段复现。评估策略差异时，应在同一构建上重跑基线和候选。

## 训练和恢复

以下用一个新运行名试跑。每轮 4 组起手，每组交换席位，共 8 局。第二条训练命令将累计轮数增加至 4。

```powershell
$run = "android_quick"
python -X utf8 -m hog_engine android-train --serial $device --run $run --pairs 4 --updates 2 --gate-deals 2 --workers 2
python -X utf8 -m hog_engine android-train --serial $device --run $run --resume --updates 4 --workers 2
python -X utf8 -m hog_engine status --run $run
python -X utf8 -m hog_engine select --serial $device --run $run --deals 8 --workers 2
python -X utf8 -m hog_engine eval --serial $device --run $run --checkpoint selected --deals 8 --first-seed 3700000000 --workers 2
python -X utf8 -m hog_engine trace --serial $device --run $run --checkpoint selected --seed 3700050000 --deck 4 --seat 1
```

准备正式训练时选用新运行名。可加 `--il-epochs 6` 从[回放分片](HOG_ENGINE.md)学习，也可加 `--from-run` 使用同一存档根目录下已经通过独立选模的经典版网络。这两种初始化方式只能取其一。若原选模保留的是纯规则策略，则没有神经网络权重可以迁移。

```powershell
python -X utf8 -m hog_engine android-train --serial $device --run android_transfer --from-run bilibili_engine_20261226 --updates 64 --pairs 16 --gate-every 8 --gate-deals 16 --workers 2 --seed 4217
```

迁移复制选中的策略和配套引导权重，另建价值网络、优化器、对手池和晋级记录。源模型保持原样。安卓运行中的 `initial` 是迁入的网络，`best` 是训练期冠军，`latest` 包含恢复所需的最新状态。独立选模会将实际选择写入 `selection.json`，评测和复盘时建议使用 `--checkpoint selected`。正式评测可将上例选模和评测的 `--deals` 各提高至 256。

### 连接和版本排查

- 每次运行时，主机会校验本地构建和上传文件，临时进程启动并握手后立即移除上传文件。对局数据走 ADB 二进制通道，无需新端口转发。退出时连接关闭，进程随之结束。
- 设备断线时不会自动重发最后一条动作。重新连接后使用 `--resume` 从最后一个完整存档继续。续训只需运行名、设备、累计轮数和可选线程数。若冠军发生变化，请重新选模。
- 安卓存档记录程序 SHA-256 和 ABI。保留对应的可执行文件及校验文件。若重建后摘要发生变化，恢复匹配的构建或另开运行。安卓存档无法静默切换到桌面环境。
- 运行 `python -X utf8 -m unittest -v test_hog_android` 可检查传输和迁移。设置 `$env:HOG_ANDROID_SERIAL = $device` 后同一命令还会实测两次训练，逐张量对比连续训练和断点恢复。

## 视频同版 Daybreak 客户端

```powershell
python -X utf8 setup_daybreak.py
python -X utf8 setup_daybreak.py --status
python -X utf8 -m unittest -v test_daybreak_client test_daybreak_check
```

安装命令只提取并核对[视频发布当天版本](https://github.com/Jason-XII/daybreak-cr/tree/f92ccbecd6a1c9ad1fa3abaca54a51110607b6df)的六个 Python 文件和一份标准对局配置。优先读取本地参考仓库，缺失时从固定提交下载，写入 `.lib/daybreak_f92ccbe`。测试使用合成消息检查客户端的步进、回执和单方视角。

`--status` 只向本机既有的服务发起状态请求，默认端口为 26789。连接失败或无法确认 `contentReady` 时退出码为 1。客户端本身不提供战斗服务，实际运行仍需匹配的战斗端和内容数据。视频当日的示例只支持标准示例牌组，采用每秒 20 刻和真实手牌槽，不能直接载入本项目的 49 动作速猪策略。详见[视频接口对照](BATTLE_ENGINE.md)。

### 在已准备好的 MuMu 上验证两局原生对战

如果设备已经安装了带 `f92ccbe` 预编译探针的 `nullsroyale.rel.free`，可用 [daybreak_check.py](../daybreak_check.py) 验证从启动到结算的完整流程。需要上述 Python、NumPy 和 ADB 环境，以及能通过 `su -c` 设置按 UID 路由的专用模拟器。请确认目标应用已停止。命令不会安装或卸载应用。替换已有安装前请先备份应用和数据，签名不同的包无法直接覆盖。

```powershell
python -X utf8 daybreak_check.py --serial "127.0.0.1:16416"
```

将序列号换成目标实例。命令检查 Android 用户 0 下的应用、`libg.so` 和 `libcrprobe.so` 摘要。它临时为目标 UID 设置 IPv4 和 IPv6 路由规则，验证外部地址不可达，再转发动态本地端口并启动应用。测试结束或发生异常时会停止本次启动的应用、移除转发和这两条规则。遇到已有进程、共享 UID 或规则冲突时会中止。测试结束后没有常驻服务，直接执行 `setup_daybreak.py --status` 可能无法连接。

命令默认输出 JSON 摘要。追加 `--trace output/daybreak-trace.json` 可保存两局比对通过后的一份完整观测序列。请使用已有目录中的新文件名，脚本不会覆盖原文件。用 `Get-FileHash output/daybreak-trace.json -Algorithm SHA256` 可与摘要的 `trace_sha256` 核对。

本机使用 APK `15.535.13` 和内置内容 `15.535.3`，有两处兼容性差异。

- 地图表共有 199 条记录，最后一项是 `15000198`。即使 `contentReady=true`，标准配置的 `15000199` 仍会被拒绝。检查脚本仅在内存中选择 `15000002`（PvP_goblin），保留原配置文件。
- 同一提交的预编译探针返回 `cr-minimal.v1`。每个实体依次给出 ID、所属方、卡牌、横坐标、纵坐标、当前生命值和生命上限。脚本使用客户端的 `request` 接口读取 7 个字段。原客户端的 `Engine.reset()` 和 `step()` 按 11 个字段解析，不能直接用于这份预编译探针。

脚本以种子 41 运行两次标准示例牌组，每次推进最多 20 刻。它检查出牌方、卡牌、费用和执行刻，核对终局状态，再去掉局次编号、将事件序号换算为局内序号，逐步比较全部观测。JSON 中的 `frames` 和 `plays_per_seat` 均按单局统计。本机两局各有 112 个观测点，第 91 刻首次出牌，双方各出 14 张牌，第 2292 刻以 1∶3 结束，座位 1 获胜。回执不包含精确落点。结果只覆盖无画面单局接口，未验证 FirstLight 指定的 `15.535.86` 更新资源、画面渲染或批量训练。
