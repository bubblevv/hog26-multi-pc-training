# 离线战场识别

> 文中 `output/` 路径指向本地实验产物，未随仓库发布。

仅处理本地 720 × 1280 的 BGR 图像数组。代码不会连接设备、打开游戏或操作账号。每场比赛新建一个 Vision，按时间顺序调用 find、observe_hp 和 markers。读取 last_units 可以复用当帧识别结果。

## 安装与复验

使用 Python 3.11，安装 numpy、opencv-python、onnxruntime。已有模型运行下列首条命令即可。第二条仅在两个预期目录均没有模型且需要联网安装时使用。

    python setup_field_vision.py
    python setup_field_vision.py --download
    python -m unittest test_field_vision test_field_agent test_field_hand
    python vision_check.py

安装脚本先检查 .lib/field_vision/units_tiles.onnx，也接受 .lib/cr_dec/units_tiles.onnx。默认不联网。固定版本为 [PBatch23888/clashroyale](https://huggingface.co/PBatch23888/clashroyale/tree/f485dc2d99f2b6f1a5fe91f2483dd9e2d408701f)，模型为 16,288,517 字节。SHA-256 为 65600908b448a72d94d470b234868105a3425059bbaddb365b7976d71f7d3c67。脚本校验哈希、输入输出名称和尺寸，实际输入为 1 × 480 × 352 × 3 的 uint8 RGB。使用 ONNX Runtime CPU 单线程。

回放复验依赖本地 output/field/tv1 下的 400 张 JPG 和 0035.png、0055.png 两份等级标记参考。缺失 PNG 时模型和塔定位仍可工作，等级标记补充关闭。没有模型或模型版本不匹配时 detector.error 提示原因，单靠等级标记无法确定单位类型。手牌模板由独立的 field_hand 模块按需加载。源码及复验结果均不含游戏截图。

## 调用示例

    from field_vision import Vision, HOG26_UNITS, load
    from field_common import FIELD

    v = Vision()
    im = load(FIELD/'tv1'/'0055.jpg')
    if v.find(im) is not None:
        hp = v.observe_hp(im)
        markers = v.markers(im)
        details = v.last_units

仅当确定己方是 2.6 时可用 Vision(rosters={0: HOG26_UNITS})。rosters 是各阵营允许出现的完整模型单位名集合。未提供的一侧不受限。未知对手不能把目前已看到的几张牌当作完整集合。复验全程不传 rosters。

- markers 保留旧策略的五项列表 [team, x, y, hp, kind]。己方为 0，对方为 1。kind 为 0 地面、1 空中、2 建筑。未知候选仅保留在 last_units，也可通过 units(im) 单独读取。
- name 为模型单位名，如 hog_rider。card 与本地卡牌目录的 hog-rider 等键对齐。无法从召唤物确定唯一来源卡时为 None。模型只区分部分单位状态，例如灵魂女帝的两种移动方式。模型没有普通、进化、英雄的独立通道，form 保持 unknown。layer 表示 ground、air、building 或 unknown。
- confidence 是该帧最强模型格点分数，未经概率校准。纯等级标记分数为 0。source 可区分 onnx、badge、ambiguous、low_confidence 和 outside_roster。HP 为按 11 级折算的满血先验，不能代表当前单位剩余血量。
- 同阵营同层的相邻格点按脚下位置合并。低分、双方冲突及无法区分移动状态的加农炮战车等不进入策略。飞行候选需要至少 0.75，或有同阵营的高位等级标记且得分至少 0.55。法术和爆炸物不算可攻击单位。

## 本地复验结果

vision_check.py 输出 output/dec25/vision_frames.jsonl 和 vision_summary.json。单段电视回放共 400 帧，371 帧定位棋盘，256 帧有确认目标。共 249 条地面、171 条建筑、0 条空军，805 条未知候选。跨帧会重复观测同一单位。识别耗时中位 136.0 毫秒，P95 为 202.6 毫秒，未计入读图、定位棋盘、读取塔血和手牌。

12 个手工选取的可见单位中有 10 个帧内名称和阵营命中。第 57 帧骑士和第 200 帧 X 连弩未通过阈值。420 条确认标签中有 62 条与画面牌组不符，其中 22 条为 furnace。牌组一致性不足以证明单个目标识别正确。这段回放双方均无空军，未检出空军只能评价本片误报。气球、蝙蝠、空地重叠及灵魂女帝形态的正例使用构造的模型输出测试，尚无实拍空军召回率。样本用于调试阈值，不能外推整体准确率。

## 可选的连续帧核对

对已保存的识别记录运行 `python -X utf8 vision_check.py --history` 即可生成 对比结果（`output/dec25/vision_history.json`），不读取回放图像。按顺序处理同一段等间隔采样的回放时也可以在原识别器后调用下列代码。

    from field_units import UnitHistory

    history = UnitHistory()
    for index, im in enumerate(frames):
        board = v.find(im)
        units = history.update(index, board is not None, v.units(im))

每场比赛重新创建 `UnitHistory`，对每一个采样帧只调用一次。索引须严格递增，掉帧时保留真实索引差，丢失棋盘时清空历史。已通过单帧门槛且置信分数至少 0.75 的目标可立即保留。较弱的目标需要在前两帧有同阵营、同类、同层且位置相近的记录。每个历史目标最多匹配一个当前目标。没有佐证的标签转为未知，缺失帧不会补出单位。检测结果不能直接当成出牌事件。

同一段 400 帧调试样本中，保留标签从 420 条降至 293 条，卡组外标签从 62 条降至 11 条，卡组内标签从 358 条降至 282 条。两种方式均命中 12 个抽查点中的 10 个。参数是在这段回放上调试的。过滤既会抑制误报，也可能延迟确认或漏掉短暂出现的单位。尚未用独立录屏测量召回率，默认保留单帧接口。

## 来源

单位通道次序参照 [ClashRoyaleBuildABot 的 DETECTOR_UNITS](https://github.com/Pbatch/ClashRoyaleBuildABot/blob/main/clashroyalebuildabot/detectors/unit_detector.py)，本地 field_units.py 固定记录对应的 110 类。类型与血量参考本地 .lib/cr_dec/game_data.json。模型及相关元数据附上游 MIT 许可。

MIT License

Copyright (c) [2022] [Peter Batchelor]

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
