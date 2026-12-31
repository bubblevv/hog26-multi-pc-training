"""Replay the first counterpush to check supporting plays and river crossings."""
from collections import Counter
import hashlib
from itertools import repeat
import json
from pathlib import Path
from statistics import mean

from . import specialist_defense as defense, specialist_train as tr, specialist_review
from .specialist_diff import CARD_LABELS

DEFENSE = frozenset(CARD_LABELS) - {"hog-rider", "fireball"}
CORE = {"musketeer", "cannon"}


def first_reply(log, seat, start, ticks, cards=DEFENSE):
    for play in log:
        if (play["owner"] == seat and play["kind"] == "play_card" and play["card"] in cards
                and start <= play["tick"] < start + ticks):
            return dict(ticks=play["tick"]-start, card=play["card"])
    return None


def reply_stats(rows, suffix=""):
    pairs = [(r["observed_ticks"], r["warmup"+suffix], r["forced"+suffix]) for r in rows]
    delays = [(b["ticks"]-a["ticks"])/20 for _, a, b in pairs if a and b]
    full = [(a, b) for ticks, a, b in pairs if ticks >= 100]
    return dict(both=len(delays), only_warmup=sum(bool(a) and not b for _, a, b in pairs),
                only_forced=sum(bool(b) and not a for _, a, b in pairs),
                neither=sum(not a and not b for _, a, b in pairs),
                mean_delay_seconds=mean(delays) if delays else None,
                five_seconds=dict(eligible=len(full),
                                  warmup=sum(bool(a) and a["ticks"] < 100 for a, _ in full),
                                  forced=sum(bool(b) and b["ticks"] < 100 for _, b in full)))


def observe_crossings(crossing, entities, seat):
    """First observed position past the midline. Mirror y but not x on seat 1."""
    for uid, owner, kind, _, _, x, y, hp, *_ in entities:
        if owner == seat and kind == 0 and hp > 0 and (y-16*tr.L.TILE)*(1-2*seat) > 0:
            crossing.setdefault(uid, "left" if x < 9*tr.L.TILE else "right")


def replay(trial, cfg, warmup, initial):
    """Verify both full games. Only publish our replies and observations of our troops."""
    seed, seat = trial["seed"], trial["seat"]
    base, event = trial["original"], trial["event"]
    start = event["tick"]
    ticks = min(2*defense.WINDOW, min(base["tick"], trial["tick"])-start)
    if ticks <= 0 or trial["opponent"] != "royal-giant":
        raise ValueError("无有效的皇家巨人反打观察窗口")

    class Watch(defense.FACTORIES[trial["sparring"]]):
        def advance(self, state, commands, stride):
            if state["tick"] == start:
                p = state["players"][seat]
                slot = p["hand"].index(self.by_slug["hog-rider"])
                self.reserve = p["elixir_milli"] - 1000*p["hand_costs"][slot]
                self.musk = self.survivors.ids.copy()
                self.tap = list(self.point(event["hog"], seat, state))
            after = super().advance(state, commands, stride)
            if self.intervene and state["tick"] < start + 2*defense.WINDOW:
                observe_crossings(self.crossing, after["entities"], seat)
                if state["tick"] == start:
                    self.hog = next((e[0] for e in after["entities"] if e[1] == seat and e[2] == 0
                                     and e[3] == self.by_slug["hog-rider"] and e[7] > 0), None)
            return after

    row = dict(seed=seed, seat=seat, tick=start, observed_ticks=ticks,
               original=base["outcome"], trial=trial["outcome"])
    for forced, target, key in ((False, base, "warmup"), (True, trial, "forced")):
        match = Watch(seed, seat, "royal-giant", tr.L.Side(**cfg["mine"]), tr.L.Side(**cfg["enemy"]),
                      forms=cfg["forms"])
        match.counterpush, match.intervene, match.crossing = True, forced, {}
        game, _ = match.play(warmup, initial, stride=cfg["stride"], rival_legacy=cfg["legacy"])
        expected = {k: v for k, v in event.items() if k != "original_windows"}
        if not forced:
            expected["windows"] = event["original_windows"]
        if (not game.pop("changed") or game.pop("event") != expected
                or any(target[k] != value for k, value in game.items())):
            raise ValueError(f"反打重放与逐局记录不符，种子 {seed}，席位 {seat}，策略 {key}")
        taps = [r["tap"] for r in match.log if r["tick"] == start and r["owner"] == seat]
        if taps != ([match.tap] if forced else []):
            raise ValueError("反打回执不符")
        row[key] = first_reply(match.log, seat, start, ticks)
        row[key+"_core"] = first_reply(match.log, seat, start, ticks, CORE)
        if not forced:
            opportunity = match.tap, match.musk, match.reserve
        elif opportunity != (match.tap, match.musk, match.reserve) or not match.musk:
            raise ValueError("两次反打的火枪手、落点或费用不符")
    hog = match.crossing.get(match.hog)
    musks = sorted(match.crossing[i] for i in match.musk if i in match.crossing)
    row.update(after_hog_milli=match.reserve, tap=[v/tr.L.TILE for v in match.tap],
               hog_lane=hog, musk_lanes=musks, same_lane=hog in musks if hog and musks else None)
    return row


def render(report):
    rows = report["rows"]
    lines = ["# 速猪防皇家巨人后的反打复盘", "",
             f"评测首种子 {'、'.join(map(str, report['seeds']))}。皇家巨人组共 {report['games']} 局，"
             f"其中 {len(rows)} 局触发立即下猪。原策略为真人预训练。以下只统计触发局。", "",
             "## 下一张防守牌", "",
             "按实际出牌回执计时。两条路径都从反打决策开始，取最早的终局时刻或第 30 秒为共同截止点，"
             "不含截止时刻。六张牌指加农炮、火枪手、骷髅兵、冰雪精灵、冰人和滚木。"
             "这些牌也能用于进攻或过牌，回执只说明出牌时间。技能另算，不当作出牌。", "",
             "| 牌类 | 都有 | 仅原策略 | 仅立即下猪 | 都没有 | 都有时平均延迟 | 满 5 秒局数 | 原策略前 5 秒出牌 | 立即下猪前 5 秒出牌 |",
             "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for key, label in (("reply", "六张牌"), ("core", "加农炮或火枪手")):
        s = report[key]
        five = s["five_seconds"]
        delay = s["mean_delay_seconds"]
        text = "无配对" if delay is None else f"{delay:+.2f} 秒"
        lines.append(f"| {label} | {s['both']} | {s['only_warmup']} | {s['only_forced']} | "
                     f"{s['neither']} | {text} | {five['eligible']} | {five['warmup']} | {five['forced']} |")
    lanes = report["lanes"]
    lines.extend(["", "## 立即下猪后的过河位置", "",
                  f"同侧 {lanes['same']} 局，异侧 {lanes['different']} 局，未观察到双方都过河 {lanes['unknown']} 局。"
                  "按单位编号记录首次观察到进入对方半场时的横坐标，追踪到反打后 30 秒或终局。"
                  "包括反打前已经过河的存活火枪手。同侧不代表同时到塔。", "",
                  "## 胜负发生变化的触发局", "",
                  "| 种子 | 席位 | 下猪后余费 | 过河 | 原策略首张 | 立即下猪后首张 | 原策略 → 立即下猪 |",
                  "| --- | ---: | ---: | --- | --- | --- | --- |"])
    def reply(r):
        return f"{CARD_LABELS[r['card']]} {r['ticks']/20:g} 秒" if r else "未观察到"
    for r in rows:
        if r["original"] != r["trial"]:
            lane = {True: "同侧", False: "异侧", None: "未知"}[r["same_lane"]]
            outcome = {-1: "负", 0: "平", 1: "胜"}
            lines.append(f"| {r['seed']} | {r['seat']} | {r['after_hog_milli']/1000:.3f} | {lane} | "
                         f"{reply(r['warmup'])} | {reply(r['forced'])} | "
                         f"{outcome[r['original']]} → {outcome[r['trial']]} |")
    return "\n".join(lines + [""])


def support_action(action, points, survivor_x):
    """Only mirror the original legal point, never move closer to a tower."""
    x, y = points[action]
    if not survivor_x or any((mx < 9*tr.L.TILE) == (x < 9*tr.L.TILE) for mx in survivor_x):
        return action
    other = 18*tr.L.TILE-x, y
    return next((a for a, point in points.items() if point == other), action)


def _lane_game(trial, cfg, warmup, initial):
    seat = trial["seat"]

    class Support(defense.FACTORIES[trial["sparring"]]):
        def decide(self, state, owner, actor, rng, legacy=False):
            prior = self.event
            tap, choice = super().decide(state, owner, actor, rng, legacy)
            if prior is not None or self.event is None:
                return tap, choice
            x, bias, action, _ = choice
            points = {a: self.point(a, seat, state) for a in defense.HOG if bias[a] > -1e8}
            musks = [e[5] for e in state["entities"] if e[0] in self.survivors.ids]
            selected = support_action(action, points, musks)
            self.before, self.after = points[action], points[selected]
            return (*tap[:2], *self.after), (x, bias, selected, 0.)

    match = Support(trial["seed"], seat, "royal-giant", tr.L.Side(**cfg["mine"]),
                    tr.L.Side(**cfg["enemy"]), forms=cfg["forms"])
    match.counterpush = True
    game, _ = match.play(warmup, initial, stride=cfg["stride"], rival_legacy=cfg["legacy"])
    game["deck"] = None
    changed = game.pop("changed")
    if changed != trial["changed"]:
        raise ValueError("换路对照的触发局不符")
    row = None
    if changed:
        event = game.pop("event")
        windows = event.pop("windows")
        if event != {k: v for k, v in trial["event"].items() if k not in ("windows", "original_windows")}:
            raise ValueError("换路对照的时刻、费用或原动作不同")
        receipts = [r for r in match.log if r["owner"] == seat and r["tick"] == event["tick"]]
        if (len(receipts) != 1 or receipts[0]["card"] != "hog-rider"
                or receipts[0]["tap"] != list(match.after)):
            raise ValueError("换路对照的野猪回执不符")
        row = dict(seed=game["seed"], seat=seat, tick=event["tick"],
                   tap=[v/tr.L.TILE for v in match.before], alternative=[v/tr.L.TILE for v in match.after],
                   warmup=trial["original"]["outcome"], forced=trial["outcome"], support=game["outcome"],
                   windows=windows)
    if not changed or match.before == match.after:
        if any(trial[k] != v for k, v in game.items()) or (changed and windows != trial["event"]["windows"]):
            raise ValueError("未换路时的整局或窗口与原记录不符")
    return game, row


def _lane_result(group, records):
    games, rows = zip(*records, strict=True)
    rows = [r for r in rows if r]
    original = [g.get("original", g) for g in group]
    return dict(rows=rows, mirrored=sum(r["tap"] != r["alternative"] for r in rows),
                vs_forced=tr.league.compare(group, games), vs_warmup=tr.league.compare(original, games))


def _lane_markdown(result):
    lines = ["# 速猪立即反打时，野猪要不要跟火枪手走同侧", "",
             f"首种子 {'、'.join(map(str, result['seeds']))}。皇家巨人组 {result['games']} 局，"
             f"其中 {len(result['rows'])} 局立即下猪，{result['mirrored']} 局调整了落点。"
             "只有所有存活火枪手都在野猪原落点另一侧且水平镜像格合法时才换路。"
             "依据出牌时可见位置，不保证实际一起过河。", "",
             "只对比立即下猪的两种落点才能单独估计换路收益。相对预训练的差异还包含出牌时机。"
             "分差和按双席起手计算的近似 95% 区间以百分点计。", "",
             "| 对照 | 对照胜/平/负 | 换路胜/平/负 | 换路后分差 | 95% 区间 |",
             "| --- | ---: | ---: | ---: | ---: |"]
    for name, key in (("立即下猪原落点", "vs_forced"), ("真人预训练", "vs_warmup")):
        pair = result[key]
        scores = " | ".join(f"{r['wins']}/{r['draws']}/{r['losses']}"
                            for r in (pair["reference"], pair["candidate"]))
        lines.append(f"| {name} | {scores} | {pair['delta']*100:+.2f} | "
                     f"{specialist_review._interval(pair['interval'])} |")
    lines.extend(["", "## 换路导致得分改变的对局", "",
                  "| 种子 | 席位 | 时刻（刻） | 横坐标（格） | 原落点 → 换路 |",
                  "| --- | ---: | ---: | --- | --- |"])
    for r in result["rows"]:
        if r["forced"] != r["support"]:
            score = {-1: "负", 0: "平", 1: "胜"}
            lines.append(f"| {r['seed']} | {r['seat']} | {r['tick']} | {r['tap'][0]} → {r['alternative'][0]} | "
                         f"{score[r['forced']]} → {score[r['support']]} |")
    return "\n".join(lines+[""])


def review(run, first_seed, root=tr.ck.OUT, workers=1, test_lane=False):
    folder = tr.ck.folder(root, run)
    target = folder / "counterpush"
    seeds = sorted(first_seed if isinstance(first_seed, list) else [first_seed])
    jobs, sources, count = [], [], 0
    last, style = -1, None
    for seed in seeds:
        path = target / f"counterpush-{seed}.json"
        if not path.is_file():
            raise FileNotFoundError(f"请先完成反打对照 {path}")
        if seed <= last:
            raise ValueError("反打对照种子重叠")
        # Reuse the defense command's full archive, baseline and per-game checks.
        panel = defense.compare(run, seed, root=root, counterpush=True)
        if style is not None and panel["sparring"] != style:
            raise ValueError("不能合并不同陪练模式")
        style, last = panel["sparring"], panel["last_seed"]
        sources.append(dict(first_seed=seed, games_sha256=panel["games_sha256"],
                            archive_sha256=panel["archive_sha256"], assessment_sha256=panel["assessment_sha256"]))
        group = [g for g in panel["guarded_games"] if g["opponent"] == "royal-giant"]
        count += len(group)
        jobs.extend(g for g in group if test_lane or g["changed"])
    with tr.native_train.exclusive(folder):
        meta, models = tr.read(folder)
        archive = hashlib.sha256((folder / tr.ARCHIVE).read_bytes()).hexdigest()
        if any(s["archive_sha256"] != archive for s in sources):
            raise ValueError("反打复盘期间存档发生变化")
        with tr.workers_context(workers) as pool:
            rows = list(pool.map(_lane_game if test_lane else replay, jobs, repeat(meta["config"]),
                                 repeat(models["warmup"]), repeat(models["initial"])))
        result = dict(run=run, seeds=seeds, sources=sources, games=count)
        if test_lane:
            result.update(_lane_result(jobs, rows))
            prefix, markdown = "lane-", _lane_markdown(result)
        else:
            lanes = Counter(r["same_lane"] for r in rows)
            result.update(rows=rows, reply=reply_stats(rows), core=reply_stats(rows, "_core"),
                          lanes=dict(same=lanes[True], different=lanes[False], unknown=lanes[None]))
            prefix, markdown = "followup-", render(result)
        out = target / (prefix + "-".join(map(str, seeds)))
        for suffix, content in ((".json", json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2)),
                                (".md", markdown)):
            tmp = out.with_suffix(".partial")
            tmp.write_text(content, "utf8")
            tmp.replace(out.with_suffix(suffix))
        print(out.with_suffix(".md"))
        return result


def commands(sub):
    cmd = sub.add_parser("specialist-followup", help="复核速猪反打后的防守牌回执和过河位置")
    cmd.add_argument("--run", required=True)
    cmd.add_argument("--root", type=Path, default=tr.ck.OUT)
    cmd.add_argument("--first-seed", type=int, nargs="+", required=True, help="已完成反打对照的一批或多批首种子")
    cmd.add_argument("--workers", type=int, default=1)
    cmd.add_argument("--test-lane", action="store_true", help="固定立即下猪时刻，单独检验跟随存活火枪手换侧")
