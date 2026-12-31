"""Imitation warm start, PPO, prioritized opponents, and paired selection."""
import json
from pathlib import Path
import time

import numpy as np

import arena
from prepare import SAMPLES
from . import checkpoint as ck
from . import learning, replays, rollout
from .env import BattleBatch

DEFAULTS = dict(seed=2602, pairs=8, gate_every=4, gate_deals=8, il_epochs=0, rules="classic")


def config(options, previous=None):
    settings = {**(previous or DEFAULTS), **{k: v for k, v in options.items() if v is not None}}
    if previous and settings != previous:
        raise ValueError("续训参数与存档不一致。只需传入 --run、--resume 和累计 --updates。")
    if settings["rules"] not in ("classic", "december"):
        raise ValueError("Unknown rule set")
    limits = dict(seed=(0, 2**32-1), pairs=(2, 128), gate_every=(1, 1000000),
                  gate_deals=(1, 128), il_epochs=(0, 1000))
    for key, (low, high) in limits.items():
        if not low <= settings[key] <= high:
            raise ValueError(f"{key} must be in [{low}, {high}]")
    return settings


def initialize(settings, guide_path, samples):
    rng = np.random.default_rng(settings["seed"])
    guide = arena.ZERO
    if settings["rules"] == "december":
        if guide_path:
            raise ValueError("12 月模式使用冻结的 96 代引导策略。")
        guide = None
    elif guide_path:
        guide = arena.load_policy(guide_path.parent, guide_path.stem)["weights"]
    actor, critic = learning.network(rng), learning.network(rng, 1)
    models = dict(actor=actor, critic=critic, opt_actor=learning.optimizer(actor),
                  opt_critic=learning.optimizer(critic))
    meta = dict(version=ck.version(settings["rules"]), config=settings, guide=guide, phase="il",
                update=0, best=0, step=0, games=0, gate_games=0, scores={}, pool=[],
                il_epochs_done=0, il=None, last=None, bad_gates=0, rollbacks=0)
    if settings["il_epochs"]:
        meta.update(samples=str(samples.resolve()), data_id=replays.sources(samples)[1])
    return meta, models


def warm_start(folder, meta, models):
    settings = meta["config"]
    if settings["il_epochs"]:
        paths, data_id = replays.sources(Path(meta["samples"]))
        if data_id != meta["data_id"]:
            raise ValueError("续训的回放分片已变化。")
        train, train_size = replays.dataset(paths, "train")
        val, val_size = replays.dataset(paths, "validation")
        print(f"IL train={train_size} validation={val_size}", flush=True)
        for epoch in range(meta["il_epochs_done"]+1, settings["il_epochs"]+1):
            rng = np.random.default_rng([settings["seed"], 1, epoch])
            step, stats = learning.imitate(models["actor"], models["opt_actor"],
                                           train, val, rng, meta["step"])
            if meta["il"] is None or stats["nll"] < meta["il"]["nll"]:
                models["il_best"] = ck.clone(models["actor"])
                meta["il"] = dict(epoch=epoch, train=train_size, validation=val_size, **stats)
            meta.update(il_epochs_done=epoch, step=step)
            ck.write(folder / "latest.npz", meta, models)
            print(f"IL {epoch}  val nll={stats['nll']:.4f}  card={stats['card_accuracy']:.2%}  "
                  f"card+tile={stats['action_accuracy']:.2%}", flush=True)
        models["actor"] = models.pop("il_best")
        # Replays had no hand or affordability mask. Temper their timing prior
        # when adding those constraints and the tactical guide for the first time.
        for key in ("u", "c"):
            models["actor"][key] *= .35
        models["opt_actor"] = learning.optimizer(models["actor"])
    meta.update(phase="ppo", step=0)
    models["initial"] = ck.clone(models["actor"])
    models["champion"] = ck.clone(models["actor"])
    ck.write(folder / "latest.npz", meta, models)


def _log(folder, entry, recover=False):
    path = folder / "metrics.jsonl"
    if recover:
        # A crash can occur between the authoritative rename and log append.
        # Drop a partial last line, then restore that entry from latest.npz.
        with path.open("a+b") as log:
            log.seek(0)
            pos = 0
            for line in log:
                if not line.endswith(b"\n") or not entry or json.loads(line)["update"] >= entry["update"]:
                    break
                pos += len(line)
            log.truncate(pos)
    if entry:
        with path.open("a", encoding="utf8") as log:
            log.write(json.dumps(entry, ensure_ascii=False, allow_nan=False)+"\n")


def select(meta, models, gate):
    step = meta["update"]
    meta["gate_games"] += gate["games"]
    if gate["promote"]:
        models["champion"] = ck.clone(models["actor"])
        meta["best"] = step
        meta["scores"].pop("champion", None)
    name = f"snapshot_{step}"
    models[name] = ck.clone(models["actor"])
    meta["pool"].append(name)
    if len(meta["pool"]) > 4:
        oldest = meta["pool"].pop(0)
        del models[oldest]
        meta["scores"].pop(oldest, None)
    # Keep the failed snapshot as an opponent. Restore only after repeated
    # regressions, not after an inconclusive 50/50 comparison.
    poor = gate["duel"] < .45 or gate["benchmark"] < gate["previous"]-.06
    meta["bad_gates"] = meta["bad_gates"]+1 if poor else 0
    gate["rollback"] = meta["bad_gates"] >= 3
    if gate["rollback"]:
        models["actor"] = ck.clone(models["champion"])
        for key in ("actor", "critic"):
            models["opt_"+key] = learning.optimizer(models[key])
        meta.update(step=0, bad_gates=0, rollbacks=meta["rollbacks"]+1)


def update(env, meta, models):
    start = time.monotonic()
    cfg, step = meta["config"], meta["update"]+1
    rng = np.random.default_rng([cfg["seed"], 2, step])
    rivals = {k: models[k] for k in ["initial", "champion", *meta["pool"]]}
    games = rollout.schedule(cfg["seed"], step, cfg["pairs"], rivals, meta["scores"])
    rows, batch = rollout.play(env, models["actor"], meta["guide"], games, rivals, rng)
    opponents = {}
    for game, row in zip(games, rows):
        history = meta["scores"].setdefault(game.opponent, [])
        history.append(row[0])
        del history[:-64]
        opponents.setdefault(game.opponent, []).append(row[0])
    optimizers = {name: models["opt_"+name] for name in ("actor", "critic")}
    meta["step"], stats = learning.ppo(models, optimizers, meta["step"], batch, rng)
    meta["update"] = step
    meta["games"] += len(games)
    entry = dict(update=step, games=meta["games"], opponents=opponents, train=arena.stats(rows), **stats)
    if step == 1 or step % cfg["gate_every"] == 0:
        gate = rollout.gate(env, models["actor"], models["champion"], meta["guide"],
                            step, cfg["gate_deals"])
        entry["gate"] = gate
        select(meta, models, gate)
    entry.update(best=meta["best"], seconds=round(time.monotonic()-start, 3))
    meta["last"] = entry
    return entry


def train(folder, updates, workers, resume, samples, guide=None, **options):
    if not 0 <= updates <= 1000000:
        raise ValueError("--updates must be between 0 and 1000000")
    path = folder / "latest.npz"
    if resume:
        if guide is not None or samples is not None:
            raise ValueError("续训自动使用原来的引导权重和回放路径。")
        meta, models = ck.read(path)
        cfg = config(options, meta["config"])
        if updates <= meta["update"] and meta["phase"] == "ppo":
            raise ValueError("--updates 表示累计目标，必须大于已完成的轮数。")
    else:
        cfg = config(options)
        if not updates and not cfg["il_epochs"]:
            raise ValueError("Specify positive --updates or --il-epochs")
        if folder.exists():
            raise ValueError("同名存档已存在。请改用 --resume 或选择新的 --run。")
    engine = BattleBatch
    if cfg["rules"] == "december":
        from coach import League
        engine = League
    with engine(workers) as env:
        if not resume:
            meta, models = initialize(cfg, guide, samples or SAMPLES)
            folder.mkdir(parents=True)
            ck.write(path, meta, models)
        if meta["phase"] == "il":
            warm_start(folder, meta, models)
        ck.export(folder, meta, models)
        _log(folder, meta["last"], recover=True)
        while meta["update"] < updates:
            entry = update(env, meta, models)
            ck.write(path, meta, models)
            if entry.get("gate", {}).get("promote"):
                ck.export(folder, meta, models)
            _log(folder, entry)
            message = (f"PPO {entry['update']:04d}  games={entry['games']}  "
                       f"train={entry['train']['score']:.1%}  kl={entry['kl_initial']:.4f}  "
                       f"seconds={entry['seconds']:.2f}")
            if "gate" in entry:
                gate = entry["gate"]
                message += (f"  duel={gate['duel']:.1%}  bench={gate['benchmark']:.1%} "
                            f"vs {gate['previous']:.1%}  best={meta['best']}")
                if gate["rollback"]:
                    message += "  restored champion"
            print(message, flush=True)
    print(f"Saved {folder} (champion update {meta['best']})", flush=True)
    return meta
