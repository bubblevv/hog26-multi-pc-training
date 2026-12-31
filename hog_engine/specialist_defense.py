"""Paired tests of defense and counterattack timing against a visible Royal Giant."""
import hashlib
import json
from pathlib import Path
from statistics import mean

from . import specialist as S, specialist_guard as guard, specialist_league as league
from . import specialist_review as review, specialist_train as tr
from .specialist_assessment import Journal

CANNON = tuple(a for a in range(1, S.ABILITY) if S.ORDER[((a-1) % 48)//6] == "cannon")
HOG = tuple(a for a in range(1, S.ABILITY) if S.ORDER[((a-1) % 48)//6] == "hog-rider")
WINDOW = 300  # 15 seconds at 20 ticks/s
FOLLOW_UP = 200  # 10 seconds from the first decision with no live Royal Giant


def exposed(entities, seat, names):
    visible = {(e[1], names.get(e[3])) for e in entities if e[7] > 0}
    return (1-seat, "royal-giant") in visible and (seat, "cannon") not in visible


def _best_legal(actions, logits, bias):
    legal = [a for a in actions if bias[a] > -1e8]
    return max(legal, key=lambda a: logits[a] + bias[a], default=None)


def cannon_action(logits, bias):
    return _best_legal(CANNON, logits, bias)


class Survivors:
    """Track the same live Musketeer across the end of a visible RG wave."""

    def __init__(self):
        self.ids = set()
        self.cleared = None

    def observe(self, tick, entities, seat, names):
        # A hero's turret shares its source card. Only mobile troops (kind 0)
        # can survive this defense and accompany the counterattack.
        live = [(e[0], e[1], names.get(e[3])) for e in entities if e[2] == 0 and e[7] > 0]
        musk = {uid for uid, owner, card in live if owner == seat and card == "musketeer"}
        if any(owner != seat and card == "royal-giant" for _, owner, card in live):
            self.ids = musk
            self.cleared = None
            return None
        self.ids.intersection_update(musk)
        if any(owner == seat and card == "hog-rider" for _, owner, card in live):
            self.ids.clear()
        if not self.ids:
            return None
        if self.cleared is None:
            self.cleared = tick
        elapsed = tick - self.cleared
        return elapsed if elapsed <= FOLLOW_UP else None


def windows(rows):
    """Difference consecutive snapshots. The final snapshot is carried forward at game end."""
    mid = next((r for r in rows if r[0] >= rows[0][0] + WINDOW), rows[-1])
    return [dict(ticks=b[0]-a[0], spent=b[1]-a[1], hogs=b[2]-a[2],
                 taken=a[3]-b[3], dealt=a[4]-b[4]) for a, b in ((rows[0], mid), (mid, rows[-1]))]


def _snapshot(state, seat, spent, hogs):
    hp = [sum(p["tower_hp"]) for p in state["players"]]
    return state["tick"], spent, hogs, hp[seat], hp[1-seat]


class _FirstResponse:
    event = None
    intervene = True
    counterpush = False

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.survivors = Survivors()

    def play(self, *args, **kwargs):
        result, path = super().play(*args, **kwargs)
        result["changed"] = self.event is not None
        if self.event:
            result["event"] = dict(self.event, windows=windows(self.snapshots))
        return result, path

    def decide(self, state, owner, actor, rng, legacy=False):
        if rng is not None:
            raise ValueError("攻防对照只用于确定性评测")
        cmd, choice = super().decide(state, owner, actor, rng, legacy)
        x, bias, action, _ = choice
        if owner != self.seat or legacy or self.event is not None:
            return cmd, choice
        if self.counterpush:
            elapsed = self.survivors.observe(state["tick"], state["entities"], owner, self.names)
            if elapsed is None or action != 0:
                return cmd, choice
            card = "hog-rider"
            alternative = _best_legal(HOG, tr.learning.forward(actor, x[None])[0][0], bias)
            opportunity = dict(hog=alternative, since_clear=elapsed)
        else:
            if action not in HOG or not exposed(state["entities"], owner, self.names):
                return cmd, choice
            card = "cannon"
            alternative = cannon_action(tr.learning.forward(actor, x[None])[0][0], bias)
            opportunity = dict(hog=action, cannon=alternative)
        if alternative is None:
            return cmd, choice
        player = state["players"][owner]
        slot = player["hand"].index(self.by_slug[card])
        tap = (owner, slot, *self.point(alternative, owner, state))
        if self.battle.check_deploy(*tap):
            raise RuntimeError("攻防对照落点无法部署")
        self.event = dict(tick=state["tick"], elixir_milli=player["elixir_milli"], **opportunity)
        self.snapshots = [_snapshot(state, owner, 0, 0)]
        if self.intervene:
            return tap, (x, bias, alternative, 0.)
        return cmd, choice

    def advance(self, state, commands, stride):
        after = super().advance(state, commands, stride)
        if self.event and state["tick"] < self.event["tick"] + 2*WINDOW:
            _, spent, hogs, _, _ = self.snapshots[-1]
            p = state["players"][self.seat]
            for owner, slot, *_ in commands:
                if owner != self.seat:
                    continue
                if slot == 4:
                    spent += S.CATALOG["musketeer"]["forms"]["hero"]["ability"]["cost"]
                else:
                    spent += p["hand_costs"][slot]
                    hogs += self.names[p["hand"][slot]] == "hog-rider"
            self.snapshots.append(_snapshot(after, self.seat, spent, hogs))
        return after


class _Fixed(_FirstResponse, league.Match):
    pass


class _Rotating(_FirstResponse, league.RotatingMatch):
    pass


FACTORIES = {"fixed": _Fixed, "rotate": _Rotating}


def _pair(task):
    spec, cfg, actor, rival, counterpush = task
    factory = FACTORIES[cfg["sparring"]]
    key = spec["opponent"]
    games = []
    for seat in (0, 1):
        def play(intervene):
            match = factory(spec["seed"], seat, key if key in league.FIXED else "giant",
                            tr.L.Side(**cfg["mine"]), tr.L.Side(**cfg["enemy"]),
                            forms=cfg["forms"], deck=spec["deck"])
            match.intervene = intervene
            match.counterpush = counterpush
            game, _ = match.play(actor, rival, stride=cfg["stride"],
                                 rival_legacy=spec["rival"] == "initial" and cfg["legacy"])
            return {**game, **spec, "sparring": cfg["sparring"]}

        trial = play(True)
        if trial["changed"]:
            original = play(False)
            event = original.pop("event")
            original_windows = event.pop("windows")
            if not original.pop("changed") or event != {k: v for k, v in trial["event"].items() if k != "windows"}:
                raise ValueError("两次重放的首次干预机会不同")
            trial["original"] = original
            trial["event"]["original_windows"] = original_windows
        games.append(trial)
    return games, []


class _DefensePool:
    def __init__(self, executor):
        self.executor = executor

    def map(self, fn, tasks):
        if fn is not league.play_pair:
            raise ValueError("仅支持换边评测")
        return self.executor.map(_pair, tasks)


def _summary(report, games, counterpush):
    control = report["reference_games" if counterpush else "candidate_games"]
    for base, trial in zip(control, games, strict=True):
        if trial["changed"]:
            if trial["original"] != base or "royal-giant" not in base["opponent_cards"]:
                raise ValueError("触发局的原策略重放与原始评测不一致")
            event = trial["event"]
            if (event["hog"] not in HOG or (counterpush and not 0 <= event["since_clear"] <= FOLLOW_UP)
                    or (not counterpush and event["cannon"] not in CANNON)):
                raise ValueError("攻防对照的出牌或时机不匹配")
    return guard._summary(report, games, against_warmup=counterpush)


def render(result):
    if result["guard"] == "counterpush":
        title, original, adjusted = "皇家巨人离场后是否立即反打", "等待", "立即下猪"
        intro = ("以真人预训练为对照。敌方最后一名皇家巨人离场后的 10 秒内，若之前同场的火枪手仍存活，"
                 "离场后未见己方野猪，且预训练模型选择等待，改为在模型评分最高的合法位置下猪。"
                 "PPO 仅列作参照。")
    else:
        title, original, adjusted = "皇家巨人进攻时先架炮还是下猪", "下猪", "先架炮"
        intro = (f"第 {result['update']} 轮 PPO 想下野猪时，若敌方皇家巨人存活、己方场上没有存活的加农炮且有合法炮位，"
                 "改用原策略评分最高的合法炮位。")
    lines = [f"# {title}", "",
             f"运行 `{result['run']}`，种子 `{result['first_seed']}～{result['last_seed']}`。"
             f"{intro}每局最多干预一次，之后继续由原模型决策。未叠加其他规则。", "",
             f"胜平负按速猪视角排列。差值为{adjusted}减各列对照，单位为百分点。括号为按双席起手估计的近似 95% 区间。", "",
             f"| 对手 | 触发/局数 | 预训练 | 原 PPO | {adjusted} | 相对 PPO | 相对预训练 |",
             "| --- | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for key in [*result["ppo_vs_guard"]["groups"], None]:
        warm, base, trial = [[g for g in result[name] if key is None or g["opponent"] == key]
                             for name in ("reference_games", "ppo_games", "guarded_games")]
        p, w = league.compare(base, trial), league.compare(warm, trial)
        scores = " | ".join(f"{s['score']:.2%}（{s['wins']}/{s['draws']}/{s['losses']}）"
                            for s in (w["reference"], p["reference"], p["candidate"]))
        delta = " | ".join(f"{100*v['delta']:+.2f}（{review._interval(v['interval'])}）" for v in (p, w))
        lines.append(f"| {review.LABELS.get(key, '合计')} | {sum(g['changed'] for g in trial)}/{len(trial)} | "
                     f"{scores} | {delta} |")
    changed = [g for g in result["guarded_games"] if g["changed"]]
    focus = [g["event"] for g in changed if g["opponent"] == "royal-giant"]
    if focus:
        lines.extend(["", f"## 皇家巨人组的 {len(focus)} 局触发样本", "",
                      "从出手前开始，前后两个 15 秒窗口分别统计。提前终局时按终局塔血结算，之后的窗口记零。"
                      "费用包含窗口内全部己方出牌和技能，塔伤包含双方所有来源。净塔伤为对方塔损减己方塔损。", "",
                      "| 时间 | 行为 | 平均用费 | 平均下猪次数 | 己方塔损 | 对方塔损 | 净塔伤 | 完整窗口 |",
                      "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |"])
        for i, span in enumerate(("0～15 秒", "15～30 秒")):
            for k, name in (("original_windows", original), ("windows", adjusted)):
                rows = [e[k][i] for e in focus]
                spent, hogs, taken, dealt = (mean(r[field] for r in rows)
                                             for field in ("spent", "hogs", "taken", "dealt"))
                lines.append(f"| {span} | {name} | {spent:.2f} | {hogs:.2f} | {taken:.1f} | "
                             f"{dealt:.1f} | {dealt-taken:+.1f} | {sum(r['ticks']==WINDOW for r in rows)} |")
    lines.extend(["", "## 触发后整局得分变化的样本", "",
                  f"| 对手 | 种子 | 席位 | 时刻（刻） | 圣水 | {original} | {adjusted} |",
                  "| --- | --- | ---: | ---: | ---: | ---: | ---: |"])
    for g in changed:
        if g["outcome"] != g["original"]["outcome"]:
            e = g["event"]
            lines.append(f"| {review.LABELS[g['opponent']]} | {g['seed']} | {g['seat']} | {e['tick']} | "
                         f"{e['elixir_milli']/1000:.3f} | {g['original']['outcome']:+d} | {g['outcome']:+d} |")
    return "\n".join(lines+["", "逐局结果用 +1、0、−1 表示胜、平、负。评测不修改权重。", ""])


def compare(run, first_seed, root=tr.ck.OUT, workers=1, counterpush=False):
    folder = tr.ck.folder(root, run)
    source = folder / f"assessment-{first_seed}.json"
    if not source.is_file() or not 1 <= workers <= 16:
        raise ValueError("请指定已有独立评测的首种子和 1～16 个进程")
    with tr.native_train.exclusive(folder):
        meta, models = tr.read(folder)
        raw = source.read_bytes()
        report = json.loads(raw)
        archive = hashlib.sha256((folder / tr.ARCHIVE).read_bytes()).hexdigest()
        if (report.get("archive_sha256") != archive or report.get("evaluation_version") != tr.version()
                or report["checkpoint"] != "latest" or report["baseline"] != "warmup"
                or report["stage"] != "ppo"):
            raise ValueError("需要当前存档 latest 的 PPO 对 warmup 的独立评测")
        review.verify(meta, report, first_seed)
        cfg = dict(meta["config"], sparring=report["sparring"])
        jobs = league.panel(first_seed, report["deals"], meta["reserved"])
        if jobs[-1]["seed"] != report["last_seed"]:
            raise ValueError("攻防对照起手数不匹配")
        variant = "counterpush" if counterpush else "first_cannon"
        plan = dict(run=run, first_seed=first_seed, last_seed=report["last_seed"], update=report["update"],
                    sparring=cfg["sparring"], stride=cfg["stride"], guard=variant,
                    archive_sha256=archive, assessment_sha256=hashlib.sha256(raw).hexdigest(),
                    defense_version=tr.build.digest(Path(__file__), Path(guard.__file__)))
        target = folder / ("counterpush" if counterpush else "defense")
        target.mkdir(exist_ok=True)
        out = target / f"{variant.replace('_', '-')}-{first_seed}.json"
        if out.exists():
            result = json.loads(out.read_bytes())
            if (any(result.get(k) != v for k, v in plan.items())
                    or result != dict(plan, **_summary(report, result["guarded_games"], counterpush))):
                raise ValueError("已有攻防对照与评测不符")
        else:
            actor = models["warmup" if counterpush else "actor"]
            tasks = [(job, cfg, actor, models["initial"], counterpush) for job in jobs]
            with tr.workers_context(workers) as pool, Journal(target, plan, _DefensePool(pool)) as journal:
                games = [g for pair, _ in journal.map(league.play_pair, tasks) for g in pair]
                result = dict(plan, **_summary(report, games, counterpush))
                journal.finish(out, result)
        md = out.with_suffix(".md")
        md.write_text(render(result), "utf8")
    print(md)
    return result


def commands(sub):
    cmd = sub.add_parser("specialist-defense", help="在已有换边对局中验证速猪对皇家巨人的架炮或反打时机")
    cmd.add_argument("--run", required=True)
    cmd.add_argument("--counterpush", action="store_true", help="对真人预训练单测皇家巨人离场后有火枪手存活时立即下猪")
    cmd.add_argument("--root", type=Path, default=tr.ck.OUT)
    cmd.add_argument("--first-seed", type=int, required=True)
    cmd.add_argument("--workers", type=int, default=1)
