"""Evaluate a single half-second wait before a possible Royal Giant return."""
import hashlib
import json
from pathlib import Path
from statistics import mean

from . import specialist_defense as defense, specialist_guard as guard, specialist_league as league
from . import specialist_review as review, specialist_train as tr
from .specialist_assessment import Journal


def opportunity(state, seat, tap, log, names):
    """Only earlier receipts, the Hog hand, and visible live units are needed."""
    if tap is None or tap[0] != seat or tap[1] == 4:
        return None
    p = state["players"][seat]
    if (p["elixir_milli"] >= 3000 or p["hand_costs"][tap[1]] not in (1, 2)
            or not any(names[c] == "cannon" for c in p["hand"])):
        return None
    recent = []
    for row in reversed(log):
        if row["owner"] == seat or row["kind"] != "play_card" or row["tick"] >= state["tick"]:
            continue
        if row["card"] == "royal-giant":
            break
        recent.append(row["card"])
    else:
        return None
    if len(recent) < 4 or any(
            e[7] > 0 and (e[1], names.get(e[3])) in ((seat, "cannon"), (1-seat, "royal-giant"))
            for e in state["entities"]):
        return None
    return dict(tick=state["tick"], elixir=p["elixir_milli"], card=names[p["hand"][tap[1]]],
                since_rg=len(recent), last_four=recent[:4][::-1])


def receipts(log, seat, start, stop):
    plays = [r for r in log if start <= r["tick"] < stop and r["kind"] == "play_card"]
    first = next((r for r in plays if r["owner"] == seat), None)

    def delay(owner, card):
        return next((r["tick"]-start for r in plays if r["owner"] == owner and r["card"] == card), None)

    return dict(first_card=first["card"] if first else None, first_tick=first["tick"]-start if first else None,
                cannon=delay(seat, "cannon"), royal_giant=delay(1-seat, "royal-giant"))


def cannon_times(events):
    pairs = [(e["before"]["cannon"], e["after"]["cannon"]) for e in events]
    deltas = [(b-a)/20 for a, b in pairs if a is not None and b is not None]
    return dict(earlier=sum(d < 0 for d in deltas), same=deltas.count(0), later=sum(d > 0 for d in deltas),
                before_only=sum(a is not None and b is None for a, b in pairs),
                after_only=sum(a is None and b is not None for a, b in pairs), neither=pairs.count((None, None)),
                mean_seconds=mean(deltas) if deltas else None)


def _factory(style):
    class Reserve(defense.FACTORIES[style]):
        def decide(self, state, owner, actor, rng, legacy=False):
            if rng is not None:
                raise ValueError("留费对照只用于确定性评测")
            # Reuse the defense spending/HP windows, bypass its intervention.
            tap, choice = league.SPARRING[style].decide(self, state, owner, actor, rng, legacy)
            if owner == self.seat and not legacy and self.event is None:
                self.event = opportunity(state, owner, tap, self.log, self.names)
                if self.event:
                    self.snapshots = [defense._snapshot(state, owner, 0, 0)]
                    if self.intervene:
                        return None, (choice[0], choice[1], 0, 0.)
            return tap, choice

    return Reserve


FACTORIES = {style: _factory(style) for style in league.SPARRING}


def _pair(task):
    spec, cfg, actor, rival = task
    key = spec["opponent"]
    style = cfg["sparring"]

    def play(seat, intervene):
        match = FACTORIES[style](spec["seed"], seat, key if key in league.FIXED else "giant",
                                 tr.L.Side(**cfg["mine"]), tr.L.Side(**cfg["enemy"]),
                                 forms=cfg["forms"], deck=spec["deck"])
        match.intervene = intervene
        game, _ = match.play(actor, rival, stride=cfg["stride"],
                             rival_legacy=spec["rival"] == "initial" and cfg["legacy"])
        return {**game, **spec, "sparring": style}, match.log

    games = []
    for seat in (0, 1):
        trial, after = play(seat, True)
        if trial["changed"]:
            original, before = play(seat, False)
            event = trial["event"]
            old = original.pop("event", {})
            new_windows = event.pop("windows")
            old_windows = old.pop("windows", None)
            start = event["tick"]
            if (not original.pop("changed") or old != event
                    or [r for r in before if r["tick"] < start] != [r for r in after if r["tick"] < start]):
                raise ValueError("两条路径在留费前的出牌或干预机会不同")
            stop = min(start + 2*defense.WINDOW, original["tick"], trial["tick"])
            event["before"] = dict(receipts(before, seat, start, stop), windows=old_windows)
            event["after"] = dict(receipts(after, seat, start, stop), windows=new_windows)
            if (event["before"]["first_tick"] != 0 or event["before"]["first_card"] != event["card"]
                    or any(r["owner"] == seat and r["tick"] == start for r in after)):
                raise ValueError("小牌出牌或等待回执不符")
            trial["original"] = original
        games.append(trial)
    return games, []


class _ReservePool:
    def __init__(self, pool):
        self.pool = pool

    def map(self, fn, tasks):
        if fn is not league.play_pair:
            raise ValueError("仅支持换边评测")
        return self.pool.map(_pair, tasks)


def _summary(panel, games):
    for base, trial in zip(panel["reference_games"], games, strict=True):
        if trial["changed"]:
            event = trial["event"]
            if (trial["original"] != base or "royal-giant" not in base["opponent_cards"]
                    or not 0 <= event["elixir"] < 3000 or event["since_rg"] < 4
                    or len(event["last_four"]) != 4 or "royal-giant" in event["last_four"]
                    or not set(event["last_four"]) <= base["opponent_cards"].keys()
                    or event["card"] not in ("ice-golem", "skeletons", "ice-spirit", "the-log")
                    or event["before"]["first_card"] != event["card"]
                    or event["before"]["first_tick"] != 0 or event["after"]["first_tick"] == 0):
                raise ValueError("留费机会、回执或预训练重放与原评测不符")
        elif trial != dict(base, changed=False):
            raise ValueError("未触发留费的逐局记录与预训练不符")
    return guard._summary(panel, games, against_warmup=True)


def _batch(target, plan, panel, meta, models, workers):
    seed = plan["first_seed"]
    out = target/f"reserve-{seed}.json"
    if out.exists():
        result = json.loads(out.read_bytes())
        if (any(result.get(k) != v for k, v in plan.items())
                or result != dict(plan, **_summary(panel, result["guarded_games"]))):
            raise ValueError("已有留费对照与基线、版本或逐局记录不符")
    else:
        jobs = league.panel(seed, panel["deals"], meta["reserved"])
        cfg = dict(meta["config"], sparring=plan["sparring"])
        tasks = [(job, cfg, models["warmup"], models["initial"]) for job in jobs]
        with tr.workers_context(workers) as pool, Journal(target, plan, _ReservePool(pool)) as journal:
            games = [g for pair, _ in journal.map(league.play_pair, tasks) for g in pair]
            result = dict(plan, **_summary(panel, games))
            journal.finish(out, result)
    return result


def compare(run, first_seed, root=tr.ck.OUT, workers=1):
    seeds = sorted([first_seed] if isinstance(first_seed, int) else first_seed)
    if not seeds or not 1 <= workers <= 16:
        raise ValueError("请指定已评测的首种子和 1～16 个进程")
    folder = tr.ck.folder(root, run)
    target = folder/"reserve"
    with tr.native_train.exclusive(folder):
        meta, models = tr.read(folder)
        if "warmup" not in models or meta["config"]["stride"] != 10:
            raise ValueError("留费半秒需要含真人预训练的 10 刻步长存档")
        archive = hashlib.sha256((folder/tr.ARCHIVE).read_bytes()).hexdigest()
        version = tr.build.digest(Path(__file__), Path(defense.__file__), Path(guard.__file__))
        batches = []
        for seed in seeds:
            raw = (folder/f"assessment-{seed}.json").read_bytes()
            panel = json.loads(raw)
            if (panel.get("archive_sha256") != archive or panel.get("evaluation_version") != tr.version()
                    or panel["baseline"] != "warmup" or panel["checkpoint"] != "latest"
                    or panel["stage"] != "ppo" or panel["update"] != meta["update"]):
                raise ValueError("请使用当前存档的 latest PPO 对 warmup 独立评测")
            review.verify(meta, panel, seed)
            if panel["deals"]*2 != panel["groups"]["mirror"]["reference"]["games"]:
                raise ValueError("留费对照起手数不符")
            if batches and (seed <= batches[-1][0]["last_seed"] or panel["sparring"] != batches[-1][0]["sparring"]):
                raise ValueError("不能合并种子重叠或陪练不同的留费对照")
            plan = dict(run=run, first_seed=seed, last_seed=panel["last_seed"], sparring=panel["sparring"],
                        guard="reserve", stride=10, update=panel["update"], reserve_version=version,
                        archive_sha256=archive, assessment_sha256=hashlib.sha256(raw).hexdigest())
            batches.append((plan, panel))
        target.mkdir(exist_ok=True)
        results = []
        for plan, panel in batches:
            result = _batch(target, plan, panel, meta, models, workers)
            results.append(result)
            _write_report(target, [result])
        if len(results) > 1:
            return _write_report(target, results)
        return results[0]


def _write_report(target, results):
    seeds = "-".join(str(r["first_seed"]) for r in results)
    base = [g for r in results for g in r["reference_games"]]
    trials = [g for r in results for g in r["guarded_games"]]
    full = league.compare(base, trials)
    lines = ["# 2.6 速猪在皇家巨人可能回手时留费半秒", "",
             f"运行 `{results[0]['run']}`，陪练采用{review.STYLES[results[0]['sparring']]}。"
             "对方上一次打出皇家巨人后又打出至少四张普通牌，场上没有敌方皇家巨人和己方加农炮。"
             "己方炮在手且不足 3 费，第一次要出 1 或 2 费牌时等半秒，随后由真人预训练模型重新决策。", "",
             "各批逐局记录按首末种子列出。", ""]
    for r in results:
        lines.append(f"- [{r['first_seed']}～{r['last_seed']}](reserve-{r['first_seed']}.json)")
    lines.extend(["", "## 同起手换边", "",
                  "胜计 1 分、平计半分。所有对局都计分，按每个起手双席平均分差估算 95% 区间。"
                  "分差和区间单位为百分点。", "",
                  "| 对手 | 触发/局数 | 预训练胜/平/负 | 留费胜/平/负 | 预训练 → 留费 | 分差 | 95% 区间 |",
                  "| --- | ---: | ---: | ---: | ---: | ---: | ---: |"])
    for key in [*full["groups"], None]:
        rows = [g for g in trials if key is None or g["opponent"] == key]
        pair = full if key is None else league.compare([g for g in base if g["opponent"] == key], rows)
        a, b = pair["reference"], pair["candidate"]
        records = " | ".join(f"{p['wins']}/{p['draws']}/{p['losses']}" for p in (a, b))
        lines.append(f"| {review.LABELS.get(key, '合计')} | {sum(g['changed'] for g in rows)}/{len(rows)} | "
                     f"{records} | {a['score']:.2%} → {b['score']:.2%} | {100*pair['delta']:+.2f} | "
                     f"{review._interval(pair['interval'])} |")
    hits = [g for g in trials if g["changed"]]
    if hits:
        lines.extend(["", "## 触发后两段攻防", "",
                      "每项为触发局均值，左为预训练，右为等待。提前终局后费用和塔损不再累加。", "",
                      "| 对手 | 触发 | 时段 | 用费 | 下猪次数 | 己方塔损 | 对方塔损 |",
                      "| --- | ---: | --- | ---: | ---: | ---: | ---: |"])
        for key in dict.fromkeys(g["opponent"] for g in hits):
            events = [g["event"] for g in hits if g["opponent"] == key]
            for i, label in enumerate(("0～15 秒", "15～30 秒")):
                values = [" → ".join(f"{mean(e[path]['windows'][i][k] for e in events):.2f}"
                                     for path in ("before", "after"))
                          for k in ("spent", "hogs", "taken", "dealt")]
                lines.append(f"| {review.LABELS[key]} | {len(events)} | {label} | " + " | ".join(values) + " |")
        lines.extend(["", "## 第一次架炮", "",
                      "普通出牌回执只观察到 30 秒或两边较早终局，截止时刻除外。"
                      "仅两边都架炮时计入时间差，负数表示提前。", "",
                      "| 对手 | 提前 | 同时 | 推迟 | 仅原策略 | 仅留费 | 均无 | 平均时差（秒） |",
                      "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"])
        for key in dict.fromkeys(g["opponent"] for g in hits):
            times = cannon_times(g["event"] for g in hits if g["opponent"] == key)
            avg = times["mean_seconds"]
            diff = "—" if avg is None else f"{avg:+.2f}"
            lines.append(f"| {review.LABELS[key]} | {times['earlier']} | {times['same']} | {times['later']} | "
                         f"{times['before_only']} | {times['after_only']} | {times['neither']} | {diff} |")
        lines.extend(["", "## 得分发生变化的对局", "",
                      "出牌时间为自干预起经过的秒数，横线表示共同窗口内未观察到回执。", "",
                      "| 对手 | 种子 | 席位 | 刻 | 圣水 | 原选牌 | 等后首牌 | 架炮时间 | 对方再下皇家巨人时间 | 结果 |",
                      "| --- | --- | ---: | ---: | ---: | --- | --- | --- | --- | --- |"])
        outcome = {-1: "负", 0: "平", 1: "胜"}
        for g in hits:
            old = g["original"]["outcome"]
            if old == g["outcome"]:
                continue
            e = g["event"]
            times = [" → ".join("—" if n is None else f"{n/20:g}" for n in (e["before"][k], e["after"][k]))
                     for k in ("cannon", "royal_giant")]
            lines.append(f"| {review.LABELS[g['opponent']]} | {g['seed']} | {g['seat']} | {e['tick']} | "
                         f"{e['elixir']/1000:.3f} | {e['card']} | {e['after']['first_card'] or '—'} | "
                         f"{times[0]} | {times[1]} | {outcome[old]} → {outcome[g['outcome']]} |")
    md = target/f"reserve-{seeds}.md"
    md.write_text("\n".join(lines+["", "仅用于本地模拟器评测，不改训练权重和默认决策。", ""]), "utf8")
    print(md)
    return full


def commands(sub):
    cmd = sub.add_parser("specialist-reserve", help="以真人预训练为对照，检验皇家巨人可能回手时是否该留费半秒")
    cmd.add_argument("--run", required=True)
    cmd.add_argument("--root", type=Path, default=tr.ck.OUT)
    cmd.add_argument("--first-seed", type=int, nargs="+", required=True, help="一批或多批独立评测的首种子")
    cmd.add_argument("--workers", type=int, default=1)
