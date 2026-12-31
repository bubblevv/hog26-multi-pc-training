"""Recheck paired assessments and produce a local Markdown review."""
import json
from pathlib import Path

import numpy as np

from prepare import DECK
from . import checkpoint as ck, replays, specialist_league as league, specialist_train as trainer
from . import specialist_replays as human
from .features import ORDER

LABELS = {"mirror": "速猪镜像", "giant": "巨人", "royal-giant": "皇家巨人",
          "graveyard": "墓园", "unseen": "留出卡组", "legacy": "原 49 动作",
          "initial": "扩展起点", "warmup": "真人预训练", "ppo": "PPO"}
STYLES = {"fixed": "固定优先级", "rotate": "轮换支援牌"}


def _check_game(game, roster):
    hands, queues = game["opening"], game["queues"]
    if (len(hands) != 2 or len(queues) != 2 or any(
            len(hand) != 4 or len(queue) != 4 or len(set(hand + queue)) != 8
            for hand, queue in zip(hands, queues))):
        raise ValueError("起手和轮转队列须合计八张不同牌")
    if not set(game["opponent_cards"]) <= roster:
        raise ValueError("陪练打出了卡组外的牌")
    keys = ("abilities", "skill_ready", "fireball_ready", "decisions", "extra", "plays", "other_plays")
    if (any(type(game[k]) is not int or game[k] < 0 for k in keys)
            or game["extra"] > game["plays"]
            or game["plays"] + game["abilities"] > game["decisions"]
            or not game["abilities"] <= game["skill_ready"] <= game["decisions"]
            or not game["cards"][6] <= game["fireball_ready"] <= game["decisions"]):
        raise ValueError("实际出牌、技能或可选步计数异常")
    for prefix in ("", "opponent_"):
        for key in ("overflow_milli", "overflow_ticks", "overflow_seconds", "capped_decisions", "capped_waits"):
            value = game.get(prefix+key, 0)
            if type(value) not in (int, float) or not np.isfinite(value) or value < 0:
                raise ValueError("费用溢出统计异常")
        if not game.get(prefix+"capped_waits", 0) <= game.get(prefix+"capped_decisions", 0) <= game["decisions"]:
            raise ValueError("费用封顶等待次数异常")


def verify(meta, report, first):
    style = report.get("sparring", "fixed")
    extra = report.get("controls", {})
    if (report["split"] != "independent" or report["version"] != meta["version"]
            or report["config"] != meta["config"] or report["first_seed"] != first
            or style not in STYLES or report["baseline"] in extra
            or set(extra) - {"initial", "warmup"} or report["baseline"] not in {"legacy", "initial", "warmup"}
            or report["stage"] not in {"initial", "warmup", "ppo"}
            or report["checkpoint"] not in {"best", "latest"}
            or not 1_500_000_000 <= first <= 2_099_998_720
            or report["cards"] != list(ORDER) or not 0 <= report["update"] <= meta["update"]):
        raise ValueError("独立评测与运行存档不匹配")
    games = report["candidate_games"]
    deals = sum(g["opponent"] == "mirror" for g in games)//2
    jobs = league.panel(first, deals, meta["reserved"])
    if not 1 <= deals <= 256 or len(games) != 2*len(jobs) or jobs[-1]["seed"] != report["last_seed"]:
        raise ValueError("独立评测起手范围不完整")
    fixed = {k: set(trainer.L.slugs(k)) for k in league.FIXED}
    controls = {report["baseline"]: report, **extra}
    for rows in [games] + [c["reference_games"] for c in controls.values()]:
        if len(rows) != len(games):
            raise ValueError("独立评测局数不匹配")
        for i, g in enumerate(rows):
            job = jobs[i//2]
            if (any(g[k] != v for k, v in job.items()) or g["outcome"] not in (-1, 0, 1)
                    or g.get("sparring", "fixed") != style or len(g["cards"]) != len(ORDER)
                    or any(type(n) is not int or n < 0 for n in g["cards"])
                    or any(type(n) is not int or n <= 0 for n in g["opponent_cards"].values())
                    or len(g["opponent_cards"]) > 8
                    or sum(g["cards"]) != g["plays"] or sum(g["opponent_cards"].values()) != g["other_plays"]):
                raise ValueError("对手卡组或实际出牌数不匹配")
            _check_game(g, set(job["deck"]) if job["deck"] else fixed[job["opponent"]])
    for name, control in controls.items():
        if name == report["stage"] and control["reference_games"] != games:
            raise ValueError("同一冻结策略的逐局记录不一致")
        actual = league.compare(control["reference_games"], games)
        if any(control[k] != v for k, v in actual.items()):
            raise ValueError("评测统计与逐局结果不一致")
    return controls


def _interval(limits):
    return "～".join(f"{n*100:+.2f}" for n in limits) if limits else "起手不足"


def _stages(report, controls):
    games = {k: v["reference_games"] for k, v in controls.items()}
    games[report["stage"]] = report["candidate_games"]
    order = [k for k in ("legacy", "initial", "warmup", "ppo") if k in games]
    if len(order) < 2:
        return []
    steps = list(zip(order, order[1:]))
    lines = ["", "## 各阶段得分变化", "",
             "表内为后一个策略减前一个策略的得分差，单位为百分点。括号内为配对起手的近似 95% 区间。"
             "扩展起点同时改变候选点和场面提示，不能单独归因于增加落点。", "",
             "| 对手 | " + " | ".join(f"{LABELS[a]} → {LABELS[b]}" for a, b in steps) + " |",
             "| --- |" + " ---: |"*len(steps)]
    for key in [*report["groups"], None]:
        values = []
        group = {k: [g for g in rows if key is None or g["opponent"] == key] for k, rows in games.items()}
        for a, b in steps:
            pair = league.compare(group[a], group[b])
            values.append(f"{pair['delta']*100:+.2f}（{_interval(pair['interval'])}）")
        lines.append(f"| {LABELS.get(key, '合计')} | " + " | ".join(values) + " |")
    return lines


def _replay_review(meta, models, report):
    cfg = meta["config"]
    if not cfg["samples"] or not meta["data"]:
        raise ValueError("该运行没有真人回放，请省略 --with-replays")
    paths, digest = replays.sources(Path(cfg["samples"]))
    if digest != meta["data"]["sha256"]:
        raise ValueError("真人回放分片与训练存档不匹配")
    stage = report["stage"]
    states = {"initial": models["initial"]}
    if "warmup" in models:
        states["warmup"] = models["warmup"]
    if stage == "ppo":
        n = report["update"]
        if meta["best_stage"] == "ppo" and n == meta["best"]:
            states[stage] = models["champion"]
        elif n == meta["update"] and not meta["history"][-1].get("rollback"):
            states[stage] = models["actor"]
        else:
            raise ValueError("评测时的 PPO 权重已不在存档中，请省略 --with-replays")
    if stage not in states:
        raise ValueError("存档中没有评测时的冻结策略")
    rows, _ = human.extract(replays.rows(paths, "validation"), "validation",
                            cfg["stride"], cfg["reveal_delay"])
    if not len(rows) or len(rows) != meta["data"]["validation_plays"]:
        raise ValueError("真人验证集出牌数不匹配")
    labels = rows[:, 15].astype(int)
    tiles = rows[:, 16].astype(int)
    valid = tiles >= 0
    exact = int(valid.sum())
    lines = ["", "## 真人回放验证", "",
             f"共 {len(rows):,} 次出牌，其中 {exact:,} 次落在开局候选格内（{exact/len(rows):.2%}）。"
             "选牌以已知此时要出牌为条件。落点只统计已知牌名、真人落点在候选格内的样本。", "",
             "| 阶段 | 选牌命中率 | 落点命中率 |", "| --- | ---: | ---: |"]
    for name, model in states.items():
        scores = human.score(model, rows)
        tile_score = f"{scores['tile_accuracy']:.2%}" if exact else "—"
        lines.append(f"| {LABELS[name]} | {scores['accuracy']:.2%} | {tile_score} |")
        if name == stage:
            accuracy = scores["accuracy"]
    model = states[stage]
    masked = rows.copy()
    masked[:, 10:14] = -1
    hidden = human.score(model, masked)["accuracy"]
    lines.extend(["", f"对评测对象遮去新增的对手牌 ID 和近四张轮转特征后，选牌命中率为 {hidden:.2%}。"
                  f"保留这些特征的差值为 {(accuracy-hidden)*100:+.2f} 个百分点。"
                  "旧版历史特征仍保留。这是同一模型的输入遮挡检查，不能解释为重新训练的收益或对战胜率。", "",
                  "| 牌名 | 出牌数 | 落入候选格 | 真人选新增格 | 模型首选新增格 | 落点命中率 |",
                  "| --- | ---: | ---: | ---: | ---: | ---: |"])
    predictions = []
    for start in range(0, len(rows), 1024):
        _, _, cards, _, probs = human.distribution(model, rows[start:start+1024])
        predictions.append(probs[np.arange(len(cards)), cards].argmax(axis=1))
    selected = np.concatenate(predictions)
    for idx, card in enumerate(ORDER):
        played = labels == idx
        eligible = played & valid
        hits = f"{np.mean(selected[eligible] == tiles[eligible]):.2%}" if eligible.any() else "—"
        lines.append(f"| {DECK['cards'][card][0]} | {played.sum()} | {eligible.sum()} | "
                     f"{(tiles[eligible] >= 6).sum()} | {(selected[eligible] >= 6).sum()} | {hits} |")
    lines.extend(["", "新增格两列均只统计落入候选格的出牌。模型按真人牌名在 12 个点中选概率最高的一格。"
                  "回放没有完整场面、费用和塔倒塌时间线，不能用这些次数代替实际对战中的部署次数。"])
    return lines


def review(run, first_seed, root=ck.OUT, with_replays=False):
    folder = ck.folder(root, run)
    meta, models = trainer.read(folder)
    source = folder/f"assessment-{first_seed}.json"
    report = json.loads(source.read_text("utf8"))
    controls = verify(meta, report, first_seed)
    distinct = {k: v for k, v in controls.items() if k != report["stage"]}
    label = LABELS[report["stage"]]
    candidate = report["candidate"]
    base = LABELS[report["baseline"]]
    config = meta["config"]
    lines = [
        "# 2.6 速猪独立评测", "",
        f"运行 `{run}`，评测对象为 **{label}**（{report['checkpoint']}，第 {report['update']} 轮）。"
        f"双方默认等级为 {config['mine']['level']} 和 {config['enemy']['level']}，"
        f"决策间隔 {config['stride']/20:g} 秒。非镜像陪练采用{STYLES[report.get('sparring', 'fixed')]}。"
        f"种子 {first_seed}～{report['last_seed']}。", "",
        f"每个策略完成 {report['pairs']} 组换边，共 {candidate['games']} 局。"
        f"评测对象取得 {candidate['wins']} 胜、{candidate['draws']} 平、{candidate['losses']} 负，"
        f"得分率 **{candidate['score']:.2%}**。胜计 1 分，平计半分。", "",
        "## 同起手比较", "",
        "| 对照 | 对照得分率 | 评测对象减对照（百分点） | 近似 95% 区间（百分点） |",
        "| --- | ---: | ---: | ---: |",
    ]
    for name, ctrl in (distinct or controls).items():
        interval = _interval(ctrl["interval"])
        lines.append(f"| {LABELS[name]} | {ctrl['reference']['score']:.2%} | {ctrl['delta']*100:+.2f} | {interval} |")
    lines.extend(["", "按每个种子的双席平均得分差计算区间。区间包含零时，样本不足以确认增益。"
                  "同一冻结策略的重复对照不计为另一批样本。", "",
                  "## 各组得分", "",
                  "| 对手 | 局数 | " + " | ".join([*(LABELS[n] for n in distinct), label]) +
                  f" | 胜 / 平 / 负 | 相对{base}（百分点） |",
                  "| --- | ---: |" + " ---: |"*len(distinct) + " ---: | ---: | ---: |"])
    for key, g in report["groups"].items():
        c = g["candidate"]
        scores = [f"{ctrl['groups'][key]['reference']['score']:.2%}" for ctrl in distinct.values()]
        scores.append(f"{c['score']:.2%}")
        lines.append(f"| {LABELS[key]} | {c['games']} | {' | '.join(scores)} | "
                     f"{c['wins']} / {c['draws']} / {c['losses']} | {g['delta']*100:+.2f} |")
    lines.extend(_stages(report, controls))
    lines.extend(["", "## 各策略实际操作", "",
                  "| 阶段 | 胜 / 平 / 负 | 火球次数 | 技能次数 | 新增落点 / 总出牌 | 新增落点占比 | 场均溢费（己／敌） | 场均多溢 |",
                  "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"])
    summaries = {name: ctrl["reference"] for name, ctrl in distinct.items()}
    summaries[report["stage"]] = candidate
    for name, row in summaries.items():
        own, other = (row.get(prefix+"overflow_milli") for prefix in ("", "opponent_"))
        unit = row["games"] * 1000
        lost = "／".join("—" if v is None else f"{v/unit:.2f}" for v in (own, other))
        diff = "—" if None in (own, other) else f"{(own-other)/unit:+.2f}"
        share = f"{row['extra']/row['plays']:.2%}" if row["plays"] else "—"
        lines.append(f"| {LABELS[name]} | {row['wins']} / {row['draws']} / {row['losses']} | "
                     f"{row['cards'][6]} | {row['abilities']} | {row['extra']} / {row['plays']} | {share} | "
                     f"{lost} | {diff} |")
    lines.extend(["", "场均多溢为己方减对手，正数表示己方因封顶少回的圣水更多。"
                  "只计可操作时段的自然回费，旧记录缺项用破折号表示。主动等牌也会溢费。"])
    lines.extend(["", "## 陪练实际出牌", "",
                  "| 对手 | 每局平均牌种 | 打出八张不同牌的局数 / 总局数 |",
                  "| --- | ---: | ---: |"])
    for key in report["groups"]:
        used = [len(g["opponent_cards"]) for g in report["candidate_games"] if g["opponent"] == key]
        lines.append(f"| {LABELS[key]} | {sum(used)/len(used):.2f} | {used.count(8)} / {len(used)} |")
    lines.extend(["", "## 评测对象的实际操作", "",
                  "| 对手 | 对方主攻牌次数 | 野猪 | 冰人 | 火球 / 可选步 | 技能 / 可选步 | 新增落点 / 出牌 |",
                  "| --- | ---: | ---: | ---: | ---: | ---: | ---: |"])
    for key, g in report["groups"].items():
        c = g["candidate"]
        main = "hog-rider" if key == "mirror" else key
        used = c["opponent_cards"].get(main, 0) if key != "unseen" else "多卡组"
        lines.append(f"| {LABELS[key]} | {used} | {c['cards'][0]} | {c['cards'][2]} | "
                     f"{c['cards'][6]} / {c['fireball_ready']} | {c['abilities']} / {c['skill_ready']} | "
                     f"{c['extra']} / {c['plays']} |")
    lines.extend(["", "可选步按动作可用的决策次数统计，一个持续机会可能跨多步。"
                  "镜像对手使用冻结策略，其他对手使用脚本。留出组的卡组来自真人回放，"
                  "仅在本轮专项训练中按已识别的完整卡组隔离。模拟器结果不能换算成真人胜率。"])
    if with_replays:
        lines.extend(_replay_review(meta, models, report))
    lines.extend(["", f"[查看逐局记录]({source.name})", ""])
    out = folder/f"review-{first_seed}.md"
    out.write_text("\n".join(lines), encoding="utf8")
    print(out)
    return out


def commands(sub):
    cmd = sub.add_parser("specialist-review", help="核对专项独立评测并输出分组复盘")
    cmd.add_argument("--root", type=Path, default=ck.OUT)
    cmd.add_argument("--run", required=True)
    cmd.add_argument("--first-seed", type=int, required=True)
    cmd.add_argument("--with-replays", action="store_true", help="用原验证分区复核选牌、对手特征和逐牌落点")
