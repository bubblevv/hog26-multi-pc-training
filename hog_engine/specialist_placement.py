"""Compare a deterministic placement adjustment on an existing independent panel."""
from concurrent.futures import ProcessPoolExecutor
import hashlib
import json
from pathlib import Path

import numpy as np

from . import specialist_league as league, specialist_review as review, specialist_train as trainer
from . import specialist
from .specialist_assessment import Journal


def rerank(action, logits, bias):
    """Keep card and time fixed. Fireball has its own targeting logic."""
    if not 1 <= action < specialist.ABILITY:
        return action
    index = ((action - 1) % 48) // 6
    if specialist.ORDER[index] == "fireball":
        return action
    first = 1 + 6 * index
    ids = np.r_[first:first+6, first+48:first+54]
    prior = bias[ids].copy()
    prior[6:] += 1
    prior[prior > 0] *= .5
    scores = logits[ids] + prior
    scores[bias[ids] < -1e8] = -np.inf
    return int(ids[scores.argmax()])


class _HalfGuide:
    def decide(self, state, owner, actor, rng, legacy=False):
        if rng is not None:
            raise ValueError("落点重排只用于确定性评测")
        command, choice = super().decide(state, owner, actor, rng, legacy)
        x, bias, action, _ = choice
        if legacy or owner != self.seat or not 1 <= action < specialist.ABILITY:
            return command, choice
        logits = trainer.learning.forward(actor, x[None])[0][0]
        alternative = rerank(action, logits, bias)
        if alternative == action:
            return command, choice
        tap = (*command[:2], *self.point(alternative, owner, state))
        if self.battle.check_deploy(*tap):
            raise RuntimeError("重排落点无法部署")
        # A deterministic override never contributes a sampled PPO trajectory.
        return tap, (x, bias, alternative, 0.)


class _Fixed(_HalfGuide, league.Match):
    pass


class _Rotate(_HalfGuide, league.RotatingMatch):
    pass


def _setup_worker():
    # This pool is private to the comparison, including when workers=1.
    # Keep training, ordinary evaluation and the scripted rival unchanged.
    league.SPARRING.update(fixed=_Fixed, rotate=_Rotate)


def _check(report, games):
    for g, ref in zip(games, report["candidate_games"], strict=True):
        if (any(g[field] != ref[field] for field in ("rival", "bucket", "sparring"))
                or g["outcome"] not in (-1, 0, 1)
                or len(g["cards"]) != len(specialist.ORDER)
                or sum(g["cards"]) != g["plays"] or sum(g["opponent_cards"].values()) != g["other_plays"]):
            raise ValueError("落点对照的陪练或结果不符")
        review._check_game(g, set(g["deck"] or trainer.L.slugs(g["opponent"])))
    return league.compare(report["candidate_games"], games)


def compare(run, first_seed, root=trainer.ck.OUT, workers=1):
    if not 1 <= workers <= 16 or not 1_500_000_000 <= first_seed <= 2_099_998_720:
        raise ValueError("请指定 1 到 16 个进程和已有独立评测的首种子")
    folder = trainer.ck.folder(root, run)
    with trainer.native_train.exclusive(folder):
        raw = (folder/f"assessment-{first_seed}.json").read_bytes()
        report = json.loads(raw)
        archive = hashlib.sha256((folder/trainer.ARCHIVE).read_bytes()).hexdigest()
        if report.get("archive_sha256") != archive or report.get("evaluation_version") != trainer.version():
            raise ValueError("需要当前存档和当前代码生成的带摘要评测，请先使用新种子做独立评测")
        meta, models = trainer.read(folder)
        review.verify(meta, report, first_seed)
        style = report["sparring"]
        cfg = dict(meta["config"], sparring=style)
        actor = models["champion" if report["checkpoint"] == "best" else "actor"]
        jobs = league.panel(first_seed, report["deals"], meta["reserved"])
        if len(jobs) != report["pairs"] or jobs[-1]["seed"] != report["last_seed"]:
            raise ValueError("独立评测起手数不匹配")
        plan = dict(first_seed=first_seed, last_seed=report["last_seed"], archive_sha256=archive,
                    assessment_sha256=hashlib.sha256(raw).hexdigest(), stage=report["stage"],
                    update=report["update"], sparring=style, variant="half_guide",
                    placement_version=trainer.build.digest(Path(__file__)))
        target = folder/"placement"
        target.mkdir(exist_ok=True)
        out = target/f"half-guide-{first_seed}.json"
        if out.exists():
            result = json.loads(out.read_text("utf8"))
            if (any(result[key] != value for key, value in plan.items())
                    or any(result[key] != value for key, value in _check(report, result["games"]).items())):
                raise ValueError("已有落点对照与评测记录不符")
        else:
            tasks = [(job, cfg, actor, models["initial"], False, False) for job in jobs]
            with ProcessPoolExecutor(max_workers=workers, initializer=_setup_worker) as executor:
                with Journal(target, plan, executor) as journal:
                    games = [g for pair, _ in journal.map(league.play_pair, tasks) for g in pair]
                    result = dict(plan, **_check(report, games), games=games)
                    journal.finish(out, result)
    for key, group in result["groups"].items():
        print(f"{review.LABELS[key]} | {group['reference']['score']:.2%} → {group['candidate']['score']:.2%}")
    print(f"位置提示减半 | 每个策略 {result['candidate']['games']} 局 | "
          f"得分差 {100*result['delta']:+.2f} 个百分点 | 95% 区间 {review._interval(result['interval'])} | {out}")
    return result


def commands(sub):
    cmd = sub.add_parser("specialist-placement", help="对已有独立评测做同牌落点重排对照")
    cmd.add_argument("--run", required=True)
    cmd.add_argument("--first-seed", type=int, required=True)
    cmd.add_argument("--root", type=Path, default=trainer.ck.OUT)
    cmd.add_argument("--workers", type=int, default=1)
