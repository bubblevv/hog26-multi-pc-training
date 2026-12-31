# 速猪防皇家巨人 · 本机素材与回放

[打开总览](../../output/hog_engine/null_royale_1228/index.html) · [模型与骨骼](../../output/hog_engine/null_royale_1228/models.html) · [战场回放](../../output/hog_engine/null_royale_1228/battle.html) · [数据来源与结论](../../output/hog_engine/null_royale_1228/REVIEW.md)

本目录存放制作和核验脚本。交付物在本机 `output/hog_engine/null_royale_1228/`。原始 APK、解压资源、引擎依赖、冻结存档和原始回放均由本机提供。便携包可脱离这些输入播放。目录下的 `REVIEW.md` 和三个 HTML 源文件是构建模板，链接以交付目录为基准。

## 对照问题

敌方中路偏左下皇家巨人时，能否只移动加农炮，保住己方左塔的 490 点生命？固定速猪四张手牌和后续队列，双方换边。0.50 秒放炮，1.50 秒同点补精英火枪手，再等最后一发来袭炮弹结算。选「同费换位」观察炮位，选「换路试解」固定炮位、横移火枪手。「模型出牌」包括额外的补牌决策，不能用来单独估算炮位收益。

## 复核本机存档

在项目根目录使用 Python 3.11 和 Node.js。以下命令只读取既有模型，不训练、不连接设备。`audit.py --check` 依赖已解压的 600 份文本、本机 RoyaleSim、原始场景矩阵、同级回放目录中的 `collect_battle.py` 和冻结模型。GLB 校验器和 Three.js 由输出目录的 `renderer` 提供。浏览器检查使用可由 Node.js 加载的 Playwright 与本机 Chrome。

```powershell
python -B -X utf8 tools/null_royale/audit.py --check
python -B -X utf8 tools/null_royale/native_inventory.py
node tools/null_royale/verify-models.cjs
python -B -X utf8 tools/null_royale/verify_delivery.py
node tools/null_royale/test-offline.cjs
```

## 重新生成页面和压缩包

保留已生成的战斗轨迹、模型、动作图集、截图和视频时，可以单独重建页面。更换输入素材或轨迹后，需先用对应的 `test-gallery.cjs --video`、`test-battle.cjs --video` 重新导出受影响的视频和参考帧。打包时会逐帧解码视频，检查来源和文件摘要。

```powershell
node tools/null_royale/build.cjs models
node tools/null_royale/build.cjs battle
python -B -X utf8 tools/null_royale/verify_delivery.py --package
```

要检查解压副本，把解压后包含 `index.html` 的目录作为 `test-offline.cjs` 的第一个参数。脚本在同一无头 Chrome 会话里离线核对视频、末发近景、12 条换路链接和三维模型，退出时关闭会话。截图写入 `output/playwright/null-1228/`。

## 资源边界

原生库保留在 `runtime_core/lib/`，本次只检查 Android ELF 的格式、动态依赖和公开函数。两份 `libg.so` 都没有明确的独立对战入口。场景、角色和弹道使用所提供安装包的资源，实际战斗由 RoyaleSim 0.1.76 计算。静态原表不能证明两者寻路、仇恨切换和伤害时序完全相同。
