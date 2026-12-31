"""Resumable native PPO, replay feedback, and paired promotion on one offline lane."""
from contextlib import contextmanager
import os
from pathlib import Path
import shutil
import time

import numpy as np

import arena
from prepare import SAMPLES
from . import build, checkpoint as ck, learning, replays
from . import native_battle as battle, native_eval as match, native_replays as human
from .features import ORDER


def version():
    files = ["native_battle.py", "native_eval.py", "native_replays.py", "native_train.py",
             "features.py", "env.py", "learning.py", "replays.py"]
    shared = ["daybreak_check.py", "setup_daybreak.py", "prepare.py", "teacher.py", "deck.json"]
    return build.digest(*(build.HERE / f for f in files), *(arena.ROOT / f for f in shared))


def initialize(source, samples, seed=2602, pairs=3, gate_deals=1):
    if not (0 <= seed < 2**32 and 2 <= pairs <= 32 and 1 <= gate_deals <= 32):
        raise ValueError("需要 32 位非负种子、2 至 32 组训练起手和 1 至 32 组晋级起手。")
    selection, candidates = ck.confirmed(source)
    key = selection["selected"]
    origin, actor = candidates[key]
    if actor is None or selection["rules"] not in ("classic", "android"):
        raise ValueError("需要已选模的经典版或安卓经典版神经网络。")
    transfer = dict(run=source.name, update=origin["update"], policy=key, sha256=selection["hashes"][key])
    config = dict(rules="daybreak", seed=seed, pairs=pairs, gate_deals=gate_deals, transfer=transfer)
    critic = learning.network(np.random.default_rng(seed), 1)
    models = dict(actor=actor, critic=critic, initial=ck.clone(actor), champion=ck.clone(actor),
                  opt_actor=learning.optimizer(actor), opt_critic=learning.optimizer(critic))
    meta = dict(config=config, version=version(), samples=str(samples.resolve()), data_id=None,
                update=0, best=0, step=0, games=0, gate_games=0, decisions=0, rollbacks=0,
                losses=0, history=[], last=None)
    return meta, models


def read(folder):
    meta, models = ck.unpack(folder / "latest.npz")
    if meta.get("config", {}).get("rules") != "daybreak" or meta.get("version") != version():
        raise ValueError("存档与原生训练代码版本不一致。")
    if set(models) != {"actor", "critic", "initial", "champion", "opt_actor", "opt_critic"}:
        raise ValueError("原生存档缺少模型或优化器状态。")
    if not meta.get("data_id") or not 0 <= meta["best"] <= meta["update"]:
        raise ValueError("原生存档缺少数据摘要或轮数不一致。")
    return meta, models


def data(meta, initial):
    paths, fingerprint = replays.sources(Path(meta["samples"]))
    if meta["data_id"] is not None and fingerprint != meta["data_id"]:
        raise ValueError("回放分片已变化，请还原分片或使用新的运行名。")
    train, matchups = human.extract(replays.rows(paths, "train"), "train")
    val, _ = human.extract(replays.rows(paths, "validation"), "validation")
    if not meta["data_id"]:
        meta.update(data_id=fingerprint, shards=len(paths), matchups=matchups,
                    train_plays=len(train), validation_plays=len(val),
                    initial_validation=human.audit(initial, val))
    return train, val


def save(folder, meta, models):
    # Commit the single source of truth first. Derived files are rebuilt on
    # resume even after an interruption between any two of these renames.
    ck.write(folder / "latest.npz", meta, models)
    info = {k: meta[k] for k in ("version", "config", "data_id")}
    ck.write(folder / "best.npz", dict(info, update=meta["best"]), {"actor": models["champion"]})
    arena.save(folder / "history.json", meta["history"])
    if meta["last"]:
        arena.save(folder / "last.json", meta["last"])


def schedule(meta):
    """One mirror, one replay/native weakness, then rotating coverage."""
    cfg, k = meta["config"], meta["update"]
    difficulty = {}
    for name, (views, losses) in meta["matchups"].items():
        # Shrink sparse human counts towards a neutral score.
        difficulty[name] = (losses + 5) / (views + 10)
        if meta["last"]:
            group = meta["last"]["gate"]["groups"][name]
            side = "reference" if meta["last"]["rollback"] else "candidate"
            difficulty[name] += 1 - group[side]["score"]
    focus = max(difficulty, key=difficulty.get)
    others = [name for name in difficulty if name != focus]
    opponents = ["mirror", focus] + [others[(k+i) % len(others)] for i in range(cfg["pairs"]-2)]
    # Never borrow seeds from promotion (1.0-1.4 billion) or independent tests.
    start = 100000 + ((cfg["seed"] + k*32) % 900000000)
    return [(start+i, name) for i, name in enumerate(opponents)]


def update(engine, template, meta, models, train, val):
    started = time.monotonic()
    cfg, k = meta["config"], meta["update"] + 1
    rng = np.random.default_rng([cfg["seed"], k, 1])
    games, paths = [], []
    schedule_now = schedule(meta)
    print(f"Round {k} | training {schedule_now}", flush=True)
    for seed, name in schedule_now:
        for seat in (0, 1):
            game, path = battle.play(engine, template, seed, seat, models["actor"], name,
                                     models["champion"], rng)
            games.append(game)
            paths.append(path)
    train_stats = match.summary(games)
    optimizers = {name: models["opt_"+name] for name in ("actor", "critic")}
    meta["step"], stats = learning.ppo(models, optimizers, meta["step"], battle.batch(paths), rng)

    # The previous greedy games reflect the deployed behavior better than
    # sampling with exploration. Round one only has rollout evidence.
    evidence = train_stats
    if meta["last"]:
        previous = meta["last"]
        evidence = previous["gate"]["reference" if previous["rollback"] else "candidate"]
    report = human.audit(models["actor"], train)
    focus = human.focus(report, evidence["cards"])
    correction = human.correct(models["actor"], train, focus, np.random.default_rng([cfg["seed"], k, 2]))
    correction.update(evidence_round=k-1 if meta["last"] else k, source="gate" if meta["last"] else "training",
                      cards=evidence["cards"], available=evidence["available"])
    validation = human.audit(models["actor"], val)
    print(f"  PPO decisions={stats['decisions']} | replay={focus} | validation NLL={validation['nll']:.4f}",
          flush=True)

    first = 1_000_000_000 + (cfg["seed"] + (k-1)*128) % 400_000_000
    gate = match.compare(engine, template, models["champion"], models["actor"], models["initial"],
                         first, cfg["gate_deals"])
    # Small promotion batches are for scheduling, never for reporting test strength.
    promote = gate["delta"] > 0 and all(g["delta"] >= 0 for g in gate["groups"].values())
    reference_round = meta["best"]
    if promote:
        models["champion"] = ck.clone(models["actor"])
        meta["best"] = k
    meta["losses"] = meta["losses"] + 1 if gate["delta"] < 0 else 0
    rollback = meta["losses"] >= 3
    if rollback:
        models["actor"] = ck.clone(models["champion"])
        for name in ("actor", "critic"):
            models["opt_"+name] = learning.optimizer(models[name])
        meta.update(step=0, losses=0, rollbacks=meta["rollbacks"]+1)
    meta["update"] = k
    meta["games"] += len(games)
    meta["gate_games"] += 2*gate["candidate"]["games"]
    meta["decisions"] += stats["decisions"]
    row = dict(update=k, best=meta["best"], promote=promote, rollback=rollback, reference_round=reference_round,
               seconds=round(time.monotonic()-started, 2), train=train_stats, focus_opponent=schedule_now[1][1],
               correction=correction, validation=validation, candidate=gate["candidate"], reference=gate["reference"],
               scores={n: [v["reference"]["score"], v["candidate"]["score"]] for n, v in gate["groups"].items()},
               **stats)
    meta["last"] = dict(row, gate=gate, games=games, train_audit=report)
    meta["history"].append(row)
    del meta["history"][:-128]
    return row


def status(folder):
    meta, _ = read(folder)
    print(f"{folder.name} | Daybreak | round={meta['update']} best={meta['best']} "
          f"rollbacks={meta['rollbacks']} | training={meta['games']} gate={meta['gate_games']} "
          f"decisions={meta['decisions']}")
    print(f"Replay plays | train wins={meta['train_plays']} validation={meta['validation_plays']}")
    if meta["last"]:
        row = meta["last"]
        print(f"Last gate {row['reference']['score']:.1%} -> {row['candidate']['score']:.1%} "
              f"| feedback={row['correction']['card']} | validation NLL={row['validation']['nll']:.4f}")
        print("Cards", dict(zip(ORDER, row["candidate"]["cards"])))
    print("Next training pairs", schedule(meta))
    return meta


@contextmanager
def exclusive(folder):
    # Kernel locks are released on process exit, including after a crash.
    with (folder / ".writer").open("a+b") as handle:
        try:
            if os.name == "nt":
                import msvcrt
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            raise RuntimeError("当前运行已有写入进程。") from error
        yield


def run(folder, serial, updates=None, forever=False, resume=False, from_run=None, samples=None, **options):
    if forever == (updates is not None) or (updates is not None and updates < 1):
        raise ValueError("请选择 --forever 或正数 --updates。")
    if resume:
        if from_run or samples or any(v is not None for v in options.values()):
            raise ValueError("续训自动沿用原训练配置、回放路径和初始策略。")
        if not (folder / "latest.npz").is_file():
            raise ValueError("指定目录中没有原生存档。")
    else:
        if not from_run or folder.exists():
            raise ValueError("新训练需要 --from-run 和未使用的 --run。已有存档请使用 --resume。")
        cfg = {k: v for k, v in options.items() if v is not None}
        meta, models = initialize(ck.folder(folder.parent, from_run), samples or SAMPLES, **cfg)
        train, val = data(meta, models["initial"])
        folder.mkdir(parents=True)

    with exclusive(folder):
        if resume:
            meta, models = read(folder)
            if updates is not None and updates <= meta["update"]:
                raise ValueError("--updates 必须大于已完成的累计轮数。")
            train, val = data(meta, models["initial"])
        save(folder, meta, models)
        stop = folder / "STOP"
        if stop.exists():
            raise ValueError("检测到 STOP 文件。继续训练前请移走该文件。")
        print(f"Saved round {meta['update']} | {folder}", flush=True)
        try:
            with match.session(serial) as (engine, template):
                while forever or meta["update"] < updates:
                    if stop.exists():
                        print("STOP | 保留最后一轮完整存档。", flush=True)
                        break
                    if shutil.disk_usage(folder).free < 128 * 1024**2:
                        raise RuntimeError("可用磁盘空间少于 128 MiB，已保留最后一轮存档。")
                    row = update(engine, template, meta, models, train, val)
                    save(folder, meta, models)
                    print(f"Saved round {row['update']} | best={row['best']} | "
                          f"gate {row['reference']['score']:.1%} -> {row['candidate']['score']:.1%}"
                          f" | {row['seconds']}s", flush=True)
        except KeyboardInterrupt:
            print("已中断，未完成的轮次不会计入训练。", flush=True)
    return status(folder)


def evaluate(folder, serial, first_seed, deals, which):
    if not 1 <= deals <= 1000 or not 1_500_000_000 <= first_seed <= 2_100_000_000:
        raise ValueError("独立评测每组需要 1 至 1000 个起手，首个种子范围为 15 亿至 21 亿。")
    meta, models = read(folder)
    target = folder / f"evaluation-{which}-{first_seed}.json"
    if target.exists():
        raise ValueError("该评测文件已存在，请使用新的独立种子。")
    policy = {"best": "champion", "latest": "actor"}[which]
    with match.session(serial) as (engine, template):
        result = match.compare(engine, template, models["initial"], models[policy],
                               models["initial"], first_seed, deals)
    result.update(split="independent", checkpoint=which, run_update=meta["update"], best=meta["best"],
                  version=meta["version"], transfer=meta["config"]["transfer"], cards=list(ORDER))
    arena.save(target, result)
    print(f"{result['candidate']['games']} games per policy | {result['reference']['score']:.1%} "
          f"-> {result['candidate']['score']:.1%} | {target}")
    return result
