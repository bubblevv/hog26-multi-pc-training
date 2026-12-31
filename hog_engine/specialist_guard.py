"""Paired, evaluation-only changes to the Hog player's decisions."""
import hashlib
import json
from pathlib import Path

from . import ladder as L, specialist_league as league, specialist_review as review, specialist_train as tr
from .specialist import ABILITY, ORDER
from .specialist_assessment import Journal


def opening_wait_choice(state, choice):
    """Suppress an opening Hog for exactly one decision, then consult the actor again."""
    x, bias, action, _ = choice
    if (state["tick"] == L.native.START and 0 < action < ABILITY
            and ORDER[((action-1) % 48)//6] == "hog-rider"):
        return x, bias, 0, 0.
    return choice


class _OpeningWait:
    changed = False

    def decide(self, state, owner, actor, rng, legacy=False):
        if rng is not None:
            raise ValueError("开局等待只用于确定性评测")
        command, choice = super().decide(state, owner, actor, rng, legacy)
        # Match.play also calls self.decide for the rival in a mirror.
        if owner == self.seat and not legacy:
            guarded = opening_wait_choice(state, choice)
            if guarded[2] != choice[2]:
                self.changed = True
                return None, guarded
        return command, choice


class _Fixed(_OpeningWait, league.Match):
    pass


class _Rotating(_OpeningWait, league.RotatingMatch):
    pass


GUARDED_SPARRING = {"fixed": _Fixed, "rotate": _Rotating}


def guarded_pair(task):
    spec, cfg, actor, rival, legacy, training = task
    if training or legacy:
        raise ValueError("开局等待只用于专项策略的独立评测")
    style = cfg.get("sparring", "fixed")
    factory = GUARDED_SPARRING[style]
    key = spec["opponent"]
    opponent = key if key in league.FIXED else "giant"
    games = []
    for seat in (0, 1):
        match = factory(spec["seed"], seat, opponent, L.Side(**cfg["mine"]), L.Side(**cfg["enemy"]),
                        forms=cfg["forms"], deck=spec["deck"])
        result, _ = match.play(actor, rival, stride=cfg["stride"],
                               rival_legacy=spec["rival"] == "initial" and cfg["legacy"])
        games.append({**result, **spec, "sparring": style, "changed": match.changed})
    return games, []


class _GuardPool:
    """Use the standard seat-pair journal without mutating the league's worker globals."""

    def __init__(self, executor):
        self.executor = executor

    def map(self, fn, tasks):
        if fn is not league.play_pair:
            raise ValueError("仅支持成对独立评测")
        return self.executor.map(guarded_pair, tasks)


def _summary(report, games, *, against_warmup=False):
    warmup, ppo = report["reference_games"], report["candidate_games"]
    for ref, game in zip(warmup if against_warmup else ppo, games, strict=True):
        if (type(game.get("changed")) is not bool or game["outcome"] not in (-1, 0, 1)
                or any(game[k] != ref[k] for k in ("bucket", "rival", "sparring"))
                or len(game["cards"]) != len(ORDER) or sum(game["cards"]) != game["plays"]
                or sum(game["opponent_cards"].values()) != game["other_plays"]):
            raise ValueError("对照的陪练或出牌记录不符")
        review._check_game(game, set(ref["deck"] or L.slugs(ref["opponent"])))
        if not game["changed"] and any(game[k] != v for k, v in ref.items()):
            raise ValueError("未触发干预的对局与原策略不一致")
    # Score summaries omit timing, HP, intervention flags and attack windows.
    digest = hashlib.sha256(json.dumps(games, sort_keys=True, allow_nan=False,
                                       separators=(",", ":")).encode()).hexdigest()
    return dict(warmup_vs_ppo=league.compare(warmup, ppo), ppo_vs_guard=league.compare(ppo, games),
                warmup_vs_guard=league.compare(warmup, games), reference_games=warmup,
                ppo_games=ppo, guarded_games=games, games_sha256=digest)


def render_guard_markdown(result):
    lines = ["# 2.6 速猪开局等待对照", "",
             f"运行 `{result['run']}`，种子 `{result['first_seed']}～{result['last_seed']}`。"
             f"只在第 {result['update']} 轮 PPO 首步选择野猪时等 {result['stride']/20:g} 秒，随后重新决策。"
             "镜像陪练保持原策略。", "",
             "胜平负按速猪视角统计，胜计 1 分，平计半分。差值和近似 95% 区间以百分点表示，"
             "按同一起手的两个席位平均后计算。", "",
             "| 对手 | 触发/局数 | 预训练 | PPO | 等待 | 等待减 PPO | 等待减预训练 |",
             "| --- | ---: | ---: | ---: | ---: | ---: | ---: |"]

    def score(s):
        return f"{s['score']:.2%}（{s['wins']}/{s['draws']}/{s['losses']}）"

    def delta(s):
        return f"{s['delta']*100:+.2f}（{review._interval(s['interval'])}）"

    for key in [*result["ppo_vs_guard"]["groups"], None]:
        warm, base, guard = [[g for g in result[name] if key is None or g["opponent"] == key]
                             for name in ("reference_games", "ppo_games", "guarded_games")]
        p, w = league.compare(base, guard), league.compare(warm, guard)
        lines.append(f"| {review.LABELS.get(key, '合计')} | {sum(g['changed'] for g in guard)}/{len(guard)} | "
                     f"{score(w['reference'])} | {score(p['reference'])} | {score(p['candidate'])} | "
                     f"{delta(p)} | {delta(w)} |")
    return "\n".join(lines + ["", "仅用于本地模拟器对照，不改写模型和晋级记录。", ""])


def guard_eval(run, first_seed, deals=8, workers=1, root=tr.ck.OUT):
    """Create or reuse a verified latest-vs-warmup panel, then replay the intervention."""
    if not 1 <= workers <= 16 or not 1 <= deals <= 256 or not 1_500_000_000 <= first_seed <= 2_099_998_720:
        raise ValueError("请指定 1 到 16 个进程、1 到 256 个起手和有效的独立评测种子")
    folder = tr.ck.folder(root or tr.ck.OUT, run)
    source = folder / f"assessment-{first_seed}.json"
    if not source.exists():
        meta, models = tr.read(folder)
        if ("warmup" not in models or not meta["update"]
                or (meta["history"][-1].get("rollback") and meta["best_stage"] != "ppo")):
            raise ValueError("开局对照需要同一存档中的真人预训练和 PPO 策略")
        tr.evaluate(run, root=root or tr.ck.OUT, workers=workers, first_seed=first_seed,
                    deals=deals, checkpoint="latest", baseline="warmup")
    with tr.native_train.exclusive(folder):
        meta, models = tr.read(folder)
        raw = source.read_bytes()
        report = json.loads(raw)
        archive = hashlib.sha256((folder / tr.ARCHIVE).read_bytes()).hexdigest()
        if (report.get("archive_sha256") != archive or report.get("evaluation_version") != tr.version()
                or report["checkpoint"] != "latest" or report["baseline"] != "warmup"
                or report["stage"] != "ppo" or report["deals"] != deals):
            raise ValueError("请使用当前存档和相同起手数的 latest 对 warmup 独立评测")
        review.verify(meta, report, first_seed)
        cfg = dict(meta["config"], sparring=report["sparring"])
        jobs = league.panel(first_seed, deals, meta["reserved"])
        if jobs[-1]["seed"] != report["last_seed"]:
            raise ValueError("开局对照起手数不匹配")
        plan = dict(run=run, first_seed=first_seed, last_seed=jobs[-1]["seed"], deals=deals,
                    update=report["update"], stride=cfg["stride"], sparring=cfg["sparring"],
                    guard="opening_wait_on_hog", guard_version=tr.build.digest(Path(__file__)),
                    archive_sha256=archive, assessment_sha256=hashlib.sha256(raw).hexdigest())
        target = folder / "guard"
        target.mkdir(exist_ok=True)
        out = target / f"guard-eval-{first_seed}-opening-wait.json"
        if out.exists():
            result = json.loads(out.read_bytes())
            if (any(result.get(k) != v for k, v in plan.items())
                    or result != dict(plan, **_summary(report, result["guarded_games"]))):
                raise ValueError("已有开局对照与本次评测不符")
        else:
            tasks = [(job, cfg, models["actor"], models["initial"], False, False) for job in jobs]
            with tr.workers_context(workers) as pool, Journal(target, plan, _GuardPool(pool)) as journal:
                games = [g for pair, _ in journal.map(league.play_pair, tasks) for g in pair]
                result = dict(plan, **_summary(report, games))
                journal.finish(out, result)
        md = out.with_suffix(".md")
        md.write_text(render_guard_markdown(result), "utf8")
    print(md)
    print(out)
    return result
