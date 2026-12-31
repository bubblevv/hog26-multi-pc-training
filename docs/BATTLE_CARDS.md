# 国际服离线卡牌库

在仓库根目录执行下列命令。查卡和导出只需要 Python 3.11 或更高版本的标准库。双击生成的 `output/cards/cards.html` 就能离线查看，不需要本地服务。使用压缩包时先解压，页面和表格在 `output/cards/` 下。

```powershell
python -X utf8 -m hog_engine cards 蛮羊骑士
python -X utf8 -m hog_engine cards 火球 --level 15
python -X utf8 -m hog_engine cards 公主塔 --level 11
python -X utf8 -m hog_engine cards 煎饼塔
python -X utf8 -m hog_engine cards 飞刀公爵塔
python -X utf8 -m hog_engine cards "P.E.K.K.A" --form ev1
python -X utf8 -m hog_engine cards 26000014 --form hero --json
python -X utf8 -m hog_engine.card_report
```

支持中文名、已收录的别名、英文名、标准名和 API ID。单卡默认查询基础形态。形态参数用 `base`、`ev1`、`hero`。未登记形态可以查资料，实际不存在的形态会报错。查询页按当前标签页搜索，选中任意一行即可查看各单位、副攻击和完整 JSON。

## 数据范围

本次核查日期为 2026 年 12 月 28 日。国际服图鉴按 12 月 16 日前的平衡调整修订，提供 11～16 级。网页、查卡命令和分级训练默认 16 级，统一等级的联赛可选 11 级。国服同步情况未核实。

在网页顶部切换等级，列表、详情和完整参数一起更新。打开“等级对照”可分别指定攻守等级，查看同级、相差一级以及两端等级的单次命中结果。以火球打满血火枪手为例，16 级打 16 级剩 53 点生命，16 级打 15 级可击败并溢出 51 点伤害，15 级打 16 级剩 153 点，11 级打 11 级剩 33 点。多段、护盾、对塔折减和建筑有各自口径。

“地图落点”可切换 8 张速猪卡牌、两个席位和敌方边塔存活状态。点击格子或按方向键查看原地出牌、自动移位或受限原因。深绿色框表示分级训练候选点，紫色圆点是跨时段的回放频次。详见[训练用法和地图实测](LADDER_TRAINING.md)。

| 类别 | 参考库 | 原 C++ 模拟器登记 |
| --- | ---: | ---: |
| 基础牌 | 124 | 122 |
| 觉醒 | 46 | 41 |
| 精英 | 18 | 10 |
| 塔 | 5 | 单独列出 |

基础牌包括 91 张部队、12 张建筑和 21 张法术。烈焰熔炉、治疗精灵、灵体女皇按实际出场单位归为部队。亡灵巨人和野蛮人之王的原模拟器 ID 为空。登记只代表有对应的 ID，技能和特殊机制的还原程度需另行验证。

| 文件 | 用途 |
| --- | --- |
| `data/battle_cards.json` | 11 级基准、来源、版本以及卡牌和单位的层级关系 |
| `data/arena_1v1.json` | 两席位的地图、四种破塔状态的落点规则、候选格与匿名回放计数 |
| `output/cards/arena-validation.json` | 本地截图的桥面估计值和回放核对摘要，含地图校验值 |
| `output/cards/cards.html` | 内嵌数据和图标的中文查询页，可筛选目标、卡牌类型、登记状态和历史差异 |
| `data/card_icons/sources.json` | 各图标的原始出处和本地 WebP 文件的 SHA-256 校验值 |
| `output/cards/cards-16.csv` | 16 级满级表，269 行，按施放、单位和副攻击分行 |
| `output/cards/cards-by-level.csv` | 六个等级共 1,614 行，可按“等级”筛选 |
| `output/cards/battle_cards-by-level.json` | 以字符串 `"11"` 至 `"16"` 为键的完整参数 |
| `output/cards/cards.csv` | 保留 11 级、269 行、61 列的兼容格式，末尾 7 列为充能参数 |
| `output/cards/royaleapi/` | RoyaleAPI 发布的 15 份原始 JSON，文件内容保持原样 |
| `output/cards/royaleapi_comparison.csv` | 每张基础牌的旧表覆盖、实际核对字段与差异值 |
| `output/cards/royaleapi_comparison.json` | `comparisons` 中的值按旧表、当前参考值排列，`changes` 只保留不同项 |
| `data/royaleapi_sha256.json` | 每份原始文件的 SHA-256 校验值 |

有已校验的 15 份原表时，运行 `python -X utf8 -m hog_engine.card_report --bundle` 可重新生成网页、表格、对照和离线包。资料包的 `SHA256SUMS.txt` 列出其余文件的校验值。只有校验值与当前地图一致的截图和回放核对摘要才会随包分发。

## 塔的充能时间

打开“塔”标签，列表分别显示充能时间和普攻间隔。点击皇家厨师或飞刀女爵，在详情顶部查看充能条件。在默认的“基础”页搜索“煎饼塔”或“飞刀公爵塔”，点击搜索框下方的提示即可查看对应的塔。用 Excel 或 WPS 打开 CSV 后，按 Ctrl+F 搜索这两个别名也能定位到对应行。命令行查询塔时省略 `--form`，公主塔请用中文全名，`princess` 默认查询公主卡牌。

| 塔 | 条件 | 时间 |
| --- | --- | ---: |
| 皇家厨师 | 开局等待，仅计一次 | 13 秒 |
| 皇家厨师 | 双塔空闲，共用一条进度 | 23 秒 |
| 皇家厨师 | 仅一座塔空闲 | 约 35.4 秒（推算） |
| 皇家厨师 | 双塔持续攻击 | 76 秒（公告值） |
| 飞刀女爵 | 停火后逐把恢复，最多 8 把 | 0.9 秒/把 |
| 飞刀女爵 | 空仓持续停火至满仓 | 理论 7.2 秒 |

皇家厨师的开局等待时间取自数值表的 `chef_cooking.start_cooking_delay_ms`。两塔一直空闲时，第一张煎饼约在开局 36 秒充满（13 秒等待加 23 秒制作）。充满后还需有合适目标才能投掷。

两塔共用 23,000 点进度，每秒基础增加 300 点，每座存活且空闲的厨师塔另加 350 点。仅一座空闲时，23,000 ÷ (300 + 350) ≈ 35.4 秒。双塔持续攻击时，按参数推算为 23,000 ÷ 300 ≈ 76.7 秒，图鉴采用 [12 月官方公告](https://supercell.com/en/games/clashroyale/blog/release-notes/december-2026-balance-changes/) 标注的 76 秒。攻击状态变化时，按各阶段累计进度。

飞刀女爵的 `units.DaggerDuchess.burst_attack` 标明最多 8 把，每 900 毫秒补充 1 把。7.2 秒按连续停火 8 × 0.9 秒计算，实战会受出刀和计时步长影响。0.5 秒是基础普攻间隔。上述时间按国际服参考数据整理，未在国服实测。

## 离线图标

列表显示缩略图，点选卡牌或按回车可在详情中查看大图。切换形态时，同一张牌会显示相应的基础、觉醒或精英卡面。单独复制 `cards.html` 即可离线查看所有 193 张图。图片只内嵌在网页中，CSV 和卡牌参数 JSON 均不包含图片。

188 张卡面和 4 张塔兵卡面中，174 张来自 [RoyaleAPI 图库](https://github.com/RoyaleAPI/cr-api-assets/tree/b4530a1043b213ee2baf9c50a3d0d7fae22c2313/cards-150)，另 18 张来自 [Supercell 公开公告](https://supercell.com/en/games/clashroyale/blog/)。国王塔用该图库的[蓝色国王徽章](https://github.com/RoyaleAPI/cr-api-assets/blob/b4530a1043b213ee2baf9c50a3d0d7fae22c2313/badges/A_Char_King_03.png)标识。本图鉴为非官方作品，未获 Supercell 认可。详见 [Supercell 玩家内容条款](https://supercell.com/en/fan-content-policy/cn/)。

在项目中重新导出时，程序会先校验 `data/card_icons/` 下的图片。基础牌文件用标准名，觉醒和精英分别加 `-ev1`、`-hero` 后缀，塔加 `tower-` 前缀。例如公主用 `princess.webp`，公主塔用 `tower-princess.webp`。来源清单中以 `https://` 开头的地址指向公告原图，其余路径相对于清单中的 RoyaleAPI 固定版本。

## RoyaleAPI 提供了哪些数据

[RoyaleAPI](https://github.com/RoyaleAPI/cr-api) 已停止提供公共查询 API，仍可直接访问[静态资料库](https://royaleapi.github.io/cr-api-data/)和[基础卡表](https://royaleapi.github.io/cr-api-data/json/cards.json)。本次采用 [d5461b0 提交](https://github.com/RoyaleAPI/cr-api-data/tree/d5461b0a59bff33c4da2fc845b07275b66b2d6ff/docs/json)，卡表最后提交于 2023 年 10 月 18 日。无需账号或密钥。

原始文件包括 `cards`、`cards_evo`、`cards_i18n`、`cards_i18n_evo`、`cards_stats`、6 份属性分表及 `buildings_evo`、`projectiles_evo`、`rarities`、`spell_sets`。卡表中的 120 条记录与当前基础牌匹配 109 张，另有 11 张旧表独有牌，当前库中有 15 张在旧表未收录。旧表另列 8 种觉醒。

对照时先核对 API ID、内部名称和中文名，再比较双方都有且含义一致的字段。部队和建筑只对照首个单位。费用、类别、移动方式、移速、攻击目标、射程、索敌距离、攻击间隔、弹速、作用半径和飞行距离按适用性比较。旧表的生命值与伤害按稀有度分别起算，未直接拿来和当前 11 级数值比较。

本次共比较 784 项，其中 34 张牌有 43 项差异，75 张牌的可比值一致。未比较的字段不能据此认定相同。例如加农炮攻击间隔为 0.9 秒和 1 秒，哥布林小屋费用为 5 和 4。单箭的爆炸半径与整片箭雨范围分开处理。

### 重取和复核

```powershell
python -X utf8 collect_royaleapi.py --download
python -X utf8 collect_royaleapi.py
python -X utf8 -m hog_engine.card_report
python -X utf8 -m unittest -v test_card_catalog test_battle_cards
```

第一条命令联网重取固定版本。第二条只读取本地文件并重新生成对照表。两种方式均校验文件摘要，并逐一核对属性汇总和六张分表。生成页面时，若同目录下已有 `royaleapi/`，会从原始文件重新计算差异。没有该目录也能导出当前卡牌库。

## 数值与使用边界

- [RoyaleSim 公开数值表](https://raw.githubusercontent.com/RoyaleGym/RoyaleSim/55e3173ee015f8f2bd6b4578257149bd95a13cb5/data/derived/cards-172612006-20261207.json)的内容版本为 `17.456.261210`。换算参考[校准记录](https://raw.githubusercontent.com/RoyaleGym/RoyaleSim/55e3173ee015f8f2bd6b4578257149bd95a13cb5/data/calibration.json)。其许可文本保存在 `data/RoyaleSim-LICENSE.txt`。基础单位生命值和伤害按统一等级表换算，常规 11 级倍率为 256%，向下取整。塔另按塔等级曲线计算。距离由千分格换算为格，时间由毫秒换算为秒，常规移速和弹速由来源表的速度值除以 50 得到。
- [Supercell 12 月平衡公告](https://supercell.com/en/games/clashroyale/blog/release-notes/december-2026-balance-changes/)优先于较早的数值表。12 月 16 日追加更新将野蛮人之王的普攻伤害改为 419、间隔改为 1.4 秒、技能对塔伤害改为 419，并取消觉醒弓箭女皇随从的攻速加成。
- 上一条公告中的伤害为 11 级。图鉴逐级换算，训练库固定在 12 月 7 日的表，本次评测使用的四套基础卡组不包含上述两张牌。觉醒女武神的旋风伤害按原表和训练库逐次命中改为 11 级 40 点、16 级 65 点。精英女武神旋转先计算每次伤害，再换算每秒四次。觉醒女巫的生命上限按当级基础生命的 173% 向下取整。
- `range_tiles` 是出手距离，`sight_tiles` 是索敌距离，`travel_tiles` 是弹道长度，`radius_tiles` 是作用半径。迫击炮的最小射程为 3.5 格。觉醒哥布林牢笼的索敌距离为 7 格，实际抓取半径为 3 格。
- `move_tiles_s` 是常规移速，`interval_s` 是攻击间隔，`projectile_tiles_s` 是弹速。飞斧屠夫按 0.9 秒装填和 1.5 秒往返估算攻击周期。技能变身期间按对应倍率换算，例如精英法师升空时由 1.2 格/秒变为 1.8 格/秒。前摇和条件性技能参数属于参考值，未逐个在实战中测量。
- `targets` 表示可主动锁定的对象，`priority` 表示选择偏好。筛选可对空时包括副攻击、随从和衍生单位。溅射、反伤和阵亡效果与主动索敌分别存储。蛮羊只锁定建筑和塔，搭载的骑手可攻击地面和空中部队。
- 生命值按单个单位，伤害按单次、每枚弹丸或每波记录。虚空法术每波按 1、2 至 4、5 个及以上目标重新选档。镜像费用按上一张可复制牌加一，灵体女皇按地面 3 费或飞行 6 费二选一。多行记录的费用不能累加。空值表示不适用或缺少可靠数值，0 和空值应区分。

## 供程序读取

```python
from hog_engine.cards import get_card, load_catalog

ram, rider = get_card("蛮羊骑士", level=16)["units"]
print(ram["attack"]["targets"], rider["attack"]["range_tiles"])
print(get_card(26000014, "ev1")["evolution"])
print(load_catalog(level=16)["towers"]["princess"]["hp"])
```

Python 的 `get_card` 和 `load_catalog` 为兼容旧调用默认返回 11 级。处理实战等级时显式传入 `level`。有本地 12 月训练索引和上游登记表时，运行 `python -X utf8 card_catalog.py --battle` 可生成 `output/dec25/catalog_battle.json`。11 级属性在每张牌的 `battle` 下。旧版 `catalog.json` 参与存档校验，合并命令不改写它。分级训练通过 `ladder-train` 单独启动。
