"""Offline level-aware PPO. Isolated from legacy simulator checkpoint formats."""
import argparse
from dataclasses import asdict
import json
from pathlib import Path

import numpy as np

from . import checkpoint as ck, learning, levels, cards, ladder
from .ladder import OBS, Match, Side, FLANKS, native


def network(rng, outputs=49):
    model = learning.network(rng, outputs)
    model["w"] = rng.normal(0, OBS**-.5, (OBS, learning.WIDTH)).astype("f4")
    return model


def batch(paths):
    dims = max(map(len, paths)), len(paths)
    x = np.zeros((*dims, OBS), "f4")
    offsets = np.zeros((*dims, 49), "f4")
    actions = np.zeros(dims, "i4")
    old, rewards = np.zeros(dims, "f4"), np.zeros(dims, "f4")
    valid, done = np.zeros(dims, bool), np.ones(dims, bool)
    for i, path in enumerate(paths):
        if not path:
            raise ValueError("训练轨迹为空")
        valid[:len(path), i] = True
        done[:len(path)-1, i] = False
        for t, row in enumerate(path):
            x[t, i], offsets[t, i], actions[t, i], old[t, i], rewards[t, i] = row
    return x, offsets, actions, old, rewards, done, valid



def settings(level=None, enemy_level=None, league=False, **kwargs):
    if league and (any(x not in (None, 11) for x in (level, enemy_level))
                   or any(v is not None and v != 11 for k, v in kwargs.items() if k.endswith("_level"))):
        raise ValueError("统一 11 级联赛不能指定其他等级或单卡覆盖")
    level = (11 if league else levels.DEFAULT) if level is None else level

    def side(prefix, default, names):
        overrides = {}
        for opt in kwargs.get(prefix+"card_level") or []:
            query, _, value = opt.rpartition("=")
            key = cards.get_card(query)["slug"]
            if key not in names or key in overrides:
                raise ValueError(f"重复配置或卡组未使用 {query}")
            overrides[key] = levels.check_level(int(value))
        return Side(default, kwargs.get(prefix+"tower") or "princess", kwargs.get(prefix+"tower_level"),
                    kwargs.get(prefix+"king_level"), overrides)

    return (side("", level, ladder.ORDER), side("enemy_", level if enemy_level is None else enemy_level,
                                            {k for name in native.DECKS for k in ladder.slugs(name)}))


def version():
    from .build import digest
    sources = ["levels.py", "ladder.py", "ladder_train.py", "native_battle.py",
               "learning.py", "features.py", "env.py", "cards.py"]
    return digest(*(Path(__file__).parent / p for p in sources), cards.DATABASE, ladder.ROOT / "deck.json")


def initialize(seed, source):
    rng = np.random.default_rng(seed)
    actor, critic = network(rng), network(rng, 1)
    if source is not None:
        from . import native_train
        _, previous = native_train.read(source)
        for key, value in previous["champion"].items():
            if key == "w":
                actor["w"][:len(value)] = value
                actor["w"][len(value):] = 0
            else:
                actor[key] = value.copy()
    return dict(actor=actor, critic=critic, initial=ck.clone(actor),
                opt_actor=learning.optimizer(actor), opt_critic=learning.optimizer(critic))


def save(folder, meta, models):
    arrays = {f"{key}.{k}": p for key, model in models.items() for k, p in model.items()}
    if not all(np.isfinite(a).all() for a in arrays.values()):
        raise FloatingPointError("梯度更新产生无效参数")
    tmp = folder/"ladder.partial"
    with tmp.open("wb") as f:
        np.savez(f, metadata=json.dumps(meta, ensure_ascii=False, allow_nan=False), **arrays)
    tmp.replace(folder/"ladder.npz")


def read(folder):
    with np.load(folder/"ladder.npz", allow_pickle=False) as archive:
        meta = json.loads(archive["metadata"].item())
        if meta["version"] != version() or meta["runtime"] != ladder.VERSION:
            raise ValueError("分级训练存档与程序版本不匹配")
        models = initialize(0, None)
        for key, model in models.items():
            for name, ref in model.items():
                a = archive[f"{key}.{name}"]
                if a.dtype != ref.dtype or a.shape != ref.shape or not np.isfinite(a).all():
                    raise ValueError("分级训练存档参数无效")
                model[name] = a
    return meta, models


def run(run, updates, root=ck.OUT, pairs=None, seed=None, resume=False, from_native=None, **options):
    folder = ck.folder(root, run)
    if not 1 <= updates <= 100000:
        raise ValueError("请指定 1 到 100000 轮")
    ladder.runtime()
    if resume:
        if any(v is not None and v is not False for v in [*options.values(), seed, pairs, from_native]):
            raise ValueError("续训沿用存档的等级、种子和对手设置，请仅传入运行名和累计轮数")
        meta, models = read(folder)
        mine, enemy = Side(**meta["mine"]), Side(**meta["enemy"])
        if updates < meta["update"]:
            raise ValueError("累计轮数不能小于存档轮数")
    else:
        mine, enemy = settings(**options)
        seed = 2602 if seed is None else seed
        pairs = 2 if pairs is None else pairs
        if not 0 <= seed < 2**32 or not 1 <= pairs <= 32:
            raise ValueError("请指定非负 32 位种子和 1 到 32 组换边对局")
        models = initialize(seed, ck.folder(root, from_native) if from_native else None)
        meta = dict(version=version(), runtime=ladder.VERSION, table=ladder.TABLE, mine=asdict(mine),
                    enemy=asdict(enemy), update=0, step=0, seed=seed, pairs=pairs, history=[], source=from_native)
        if folder.exists():
            raise ValueError("运行名已存在，请用 --resume 或更换运行名")
        folder.mkdir(parents=True)
        save(folder, meta, models)
    print(f"{run} | 我方 {mine.level} 级 / 对手 {enemy.level} 级 | {meta['update']} → {updates}", flush=True)
    for update in range(meta["update"]+1, updates+1):
        rng = np.random.default_rng([meta["seed"], update])
        paths, games = [], []
        for i in range(meta["pairs"]):
            name = tuple(native.DECKS)[((update-1)*meta["pairs"]+i) % len(native.DECKS)]
            deal = int(rng.integers(1, 1000000000))
            for seat in (0, 1):
                m = Match(deal, seat, name, mine, enemy)
                result, path = m.play(models["actor"], models["initial"], rng)
                paths.append(path)
                games.append(result)
        opts = {name: models["opt_"+name] for name in ("actor", "critic")}
        meta["step"], stats = learning.ppo(models, opts, meta["step"], batch(paths), rng)
        meta["update"] = update
        score = .5 + sum(g["outcome"] for g in games) / (2*len(games))
        meta["history"].append(dict(update=update, games=len(games), score=score, **stats))
        meta["last"] = games
        save(folder, meta, models)
        print(f"第 {update} 轮 · {len(games)} 局 · {stats['decisions']} 个决策 · 训练得分 {score:.1%}", flush=True)



def cases(mine, enemy):
    pairs = [(mine, enemy)]
    for a, b in ((16, 16), (16, 15), (15, 16), (11, 11)):
        pair = Side(a, mine.tower), Side(b, enemy.tower)
        if pair not in pairs:
            pairs.append(pair)
    return pairs


def evaluate(run, root=ck.OUT, deals=1, first_seed=1600000000):
    if not 1 <= deals <= 128 or not 1000000000 <= first_seed <= 2100000000:
        raise ValueError("评测需要 1 至 128 组起手和 10 亿到 21 亿之间的种子")
    folder = ck.folder(root, run)
    meta, models = read(folder)
    path = folder/f"levels-{meta['update']}-{first_seed}.json"
    if path.exists():
        raise ValueError("评测记录已存在，请指定新的 --first-seed")
    report = dict(update=meta["update"], first_seed=first_seed, runtime=meta["runtime"], cases=[])
    opening = {}
    for mine, enemy in cases(Side(**meta["mine"]), Side(**meta["enemy"])):
        games = []
        for i, name in enumerate(native.DECKS):
            for j in range(deals):
                seed = first_seed + i*deals + j
                for seat in (0, 1):
                    match = Match(seed, seat, name, mine, enemy)
                    result, _ = match.play(models["actor"], models["initial"])
                    if opening.setdefault((seed, seat), result["opening"]) != result["opening"]:
                        raise RuntimeError("等级对照组起手不一致")
                    if not games:
                        result["placements"] = match.log
                    games.append(result)
        score = .5 + sum(g["outcome"] for g in games) / (2*len(games))
        report["cases"].append(dict(mine=asdict(mine), enemy=asdict(enemy), games=games, score=score))
        print(f"{mine.level} 级对 {enemy.level} 级 · {len(games)} 局 · 得分 {score:.1%}", flush=True)
    with path.open("x", encoding="utf8") as dest:
        json.dump(report, dest, ensure_ascii=False, allow_nan=False, indent=2)
    print(path)


def commands(sub):
    train = sub.add_parser("ladder-train", help="实战等级离线训练，默认双方 16 级")
    test = sub.add_parser("ladder-eval", help="相同种子、卡组和席位比较等级差")
    for cmd in train, test:
        cmd.add_argument("--run", required=True)
        cmd.add_argument("--root", type=Path, default=ck.OUT)
    train.add_argument("--updates", required=True, type=int, help="累计轮数")
    train.add_argument("--resume", action="store_true")
    train.add_argument("--pairs", type=int, help="每轮换边起手数，默认 2")
    train.add_argument("--seed", type=int)
    train.add_argument("--from-native", help="可选的原生训练运行名，迁移已晋级模型")
    train.add_argument("--league", action="store_true", help="双方全部 11 级")
    for prefix, label in (("", "双方默认"), ("enemy-", "对手")):
        train.add_argument(f"--{prefix}level", type=int, choices=levels.LEVELS, help=f"{label}等级")
        who = "对手" if prefix else "我方"
        train.add_argument(f"--{prefix}tower", choices=FLANKS, help=f"{who}塔兵")
        train.add_argument(f"--{prefix}tower-level", type=int, choices=levels.LEVELS, help=f"{who}塔兵等级")
        train.add_argument(f"--{prefix}king-level", type=int, choices=levels.LEVELS, help=f"{who}国王塔等级")
        train.add_argument(f"--{prefix}card-level", action="append", help=f"{who}单卡等级，如 火球=15，可重复")
    test.add_argument("--deals", type=int, default=1)
    test.add_argument("--first-seed", type=int, default=1600000000)
