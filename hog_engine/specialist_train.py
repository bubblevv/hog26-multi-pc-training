"""Specialist training, validation gates and read-only evaluations on the local CPU."""
from concurrent.futures import ProcessPoolExecutor
from contextlib import nullcontext
from dataclasses import asdict
import hashlib
import io
import json
from pathlib import Path
import time
from types import SimpleNamespace

import numpy as np

from prepare import SAMPLES
from . import build, checkpoint as ck, ladder as L, ladder_train, learning, native_train, replays
from . import specialist as S, specialist_league as league, specialist_replays as human
from .specialist_assessment import Journal
from .specialist_versions import EVALUATORS, FIXED_COMPAT, STYLE_COMPAT, ALWAYS_GATE

ARCHIVE = "specialist.npz"
SNAPSHOTS = 4


def training_version():
    names = ("specialist.py", "specialist_train.py", "specialist_replays.py", "specialist_league.py",
             "specialist_assessment.py", "elixir.py",
             "ladder.py", "ladder_train.py", "levels.py", "cards.py", "features.py", "native_battle.py",
             "learning.py", "replays.py", "env.py")
    return build.digest(*(build.HERE / name for name in names), L.cards.DATABASE,
                        *(L.ROOT / name for name in ("deck.json", "prepare.py", "teacher.py")))


def version():
    """Independent evaluator signature shared only across audited training-only changes."""
    current = training_version()
    return EVALUATORS.get(current, current)


def start(seed, pairs, gate_every, gate_deals, source, samples, forms, stride, delay, mine, enemy,
          ladder_source=None, pretrain_epochs=None, sparring="rotate"):
    if sparring not in league.SPARRING:
        raise ValueError("未知陪练模式")
    if pretrain_epochs is None:
        pretrain_epochs = 2 if samples else 0
    if not 0 <= pretrain_epochs <= 100 or (pretrain_epochs and not samples):
        raise ValueError("预训练需要真人回放，轮数须为 0 到 100")
    if (not 0 <= seed < 2**32 or not 2 <= pairs <= 32 or not 1 <= gate_every <= 1000
            or not 1 <= gate_deals <= 32 or stride not in (5, 10) or not 0 <= delay <= 60):
        raise ValueError("无效的种子、训练局数、晋级参数或回放时钟")
    rng = np.random.default_rng(seed)
    origin = None
    if source is not None:
        m, src = native_train.read(source)
        actor = S.expand(src["champion"])
        origin = dict(kind="native", run=source.name, update=m["best"])
    elif ladder_source is not None:
        m, src = ladder_train.read(ladder_source)
        actor = S.expand(src["actor"])
        origin = dict(kind="ladder", run=ladder_source.name, update=m["update"])
    else:
        actor = S.expand(ladder_train.network(rng))
    if origin:
        origin["sha256"] = hashlib.sha256(b"".join(actor[k].tobytes() for k in sorted(actor))).hexdigest()
    critic = learning.network(rng, 1)
    critic["w"] = rng.normal(0, S.OBS**-.5, (S.OBS, learning.WIDTH)).astype("f4")
    models = dict(actor=actor, critic=critic, initial=ck.clone(actor), champion=ck.clone(actor),
                  opt_actor=learning.optimizer(actor), opt_critic=learning.optimizer(critic))
    cfg = dict(seed=seed, pairs=pairs, gate_every=gate_every, gate_deals=gate_deals, source=origin,
               mine=asdict(mine), enemy=asdict(enemy), forms=forms, stride=stride, reveal_delay=delay,
               legacy=bool(origin), samples=str(samples.resolve()) if samples else None,
               pretrain_epochs=pretrain_epochs, sparring=sparring)
    if pretrain_epochs:
        cfg["warmup_gate"] = "always"
    meta = dict(version=training_version(), runtime=L.VERSION, table=L.TABLE, config=cfg, update=0, best=0, step=0,
                games=0, gate_games=0, best_stage="initial", rollbacks=0, losses=0, history=[], snapshots=[], difficulty={},
                data=None, reserved=[])
    return meta, models


def _validate(meta, models):
    current = training_version()
    style = meta["config"].get("sparring")
    # Pre-rotation archives have no style field. They retain their original
    # training, gate, resume and evaluation defaults under a pinned code pair.
    compatible = ((meta.get("version") == current or (meta.get("version"), current) in STYLE_COMPAT)
                  and style in league.SPARRING
                  or "sparring" not in meta["config"] and (meta.get("version"), current) in FIXED_COMPAT)
    if meta.get("runtime") != L.VERSION or meta.get("table") != L.TABLE or not compatible:
        raise ValueError("专项模型与引擎、训练代码或卡表不匹配")
    persistent = (meta["version"] == current or meta["version"] in ALWAYS_GATE) and meta["config"]["pretrain_epochs"]
    if meta["config"].get("warmup_gate") != ("always" if persistent else None):
        raise ValueError("真人预训练晋级规则与存档版本不匹配")
    if (not 0 <= meta["best"] <= meta["update"] or len(meta["snapshots"]) > SNAPSHOTS
            or len(set(meta["snapshots"])) != len(meta["snapshots"])):
        raise ValueError("专项模型轮次异常")
    groups = {"actor", "critic", "champion", "initial", "opt_actor", "opt_critic", *meta["snapshots"]}
    if meta["config"]["pretrain_epochs"]:
        groups.add("warmup")
        if meta["warmup"]["epochs"] != meta["config"]["pretrain_epochs"]:
            raise ValueError("真人预训练轮数不匹配")
    if set(models) != groups:
        raise ValueError("专项训练模型组不完整")
    for name, model in models.items():
        out = 1 if name.endswith("critic") else S.MOVES
        expected = dict(w=(S.OBS, learning.WIDTH), b=(learning.WIDTH,), u=(learning.WIDTH, out), c=(out,))
        if name.startswith("opt_"):
            expected = {p+k: shape for k, shape in expected.items() for p in ("m", "v")}
        if set(model) != set(expected):
            raise ValueError("模型参数缺失")
        for k, arr in model.items():
            if arr.dtype != np.float32 or arr.shape != expected[k] or not np.isfinite(arr).all():
                raise ValueError(f"专项模型参数异常 {name}.{k}")


def save(folder, meta, models):
    _validate(meta, models)
    arrays = {f"{name}.{k}": v for name, group in models.items() for k, v in group.items()}
    tmp = folder/"specialist.partial"
    with tmp.open("wb") as fp:
        np.savez(fp, metadata=json.dumps(meta, ensure_ascii=False, allow_nan=False), **arrays)
    # Concurrent readers on Windows may briefly deny delete sharing on the
    # destination. Never truncate or unlink the last committed checkpoint.
    deadline = time.monotonic() + 3
    while True:
        try:
            tmp.replace(folder/ARCHIVE)
            break
        except PermissionError as exc:
            if getattr(exc, "winerror", None) not in (5, 32, 33) or time.monotonic() >= deadline:
                raise
            time.sleep(.05)


def read(folder):
    models = {}
    with np.load(io.BytesIO((folder/ARCHIVE).read_bytes()), allow_pickle=False) as archive:
        meta = json.loads(archive["metadata"].item())
        for key in archive.files:
            if key != "metadata":
                group, k = key.split(".")
                models.setdefault(group, {})[k] = archive[key]
    _validate(meta, models)
    return meta, models


def datasets(meta):
    cfg = meta["config"]
    if cfg["samples"] is None:
        return None, None, {}
    paths, digest = replays.sources(Path(cfg["samples"]))
    if meta["data"] is not None and digest != meta["data"]["sha256"]:
        raise ValueError("真实回放分片已改变，请使用原数据或新运行名")
    def extract(part, exclude=()):
        return human.extract(replays.rows(paths, part), part, cfg["stride"], cfg["reveal_delay"], exclude)
    initial, counts = extract("train")
    pool, held = league.split_pool(counts)
    train = extract("train", held)[0] if held else initial
    val, _ = extract("validation")
    if not len(train) or not len(val):
        raise ValueError("训练胜局或验证出牌为空")
    info = dict(sha256=digest, train_plays=len(train), validation_plays=len(val),
                train_exact=int((train[:,16] >= 0).sum()), training_decks=len(pool), reserved_decks=len(held))
    reserved = [list(k) for k in sorted(held)]
    if meta["data"] is not None and (meta["data"] != info or meta["reserved"] != reserved):
        raise ValueError("卡组划分或回放统计不一致")
    meta.update(data=info, reserved=reserved)
    return train, val, pool


def workers_context(workers):
    if not 1 <= workers <= 16:
        raise ValueError("并行进程数须为 1 到 16")
    if workers == 1:
        return nullcontext(SimpleNamespace(map=map))
    return ProcessPoolExecutor(max_workers=workers)


def _gate(executor, meta, models, row):
    cfg, k = meta["config"], row["update"]
    first = 1_000_000_000 + (k//cfg["gate_every"]-1)*128
    panel = league.panel(first, cfg["gate_deals"])
    report = league.evaluate(executor, panel, cfg, models["champion"], models["actor"],
                             models["initial"], False)
    meta["gate_games"] += report["pairs"]*4
    incumbent = report.pop("reference_games")
    candidate = report.pop("candidate_games")
    persistent = cfg.get("warmup_gate") == "always"
    first_gate = k == cfg["gate_every"]
    # Old runs compare warmup once. New runs keep it in contention, reusing
    # the incumbent's games when warmup is already champion.
    compare_warmup = meta["best_stage"] != "warmup" if persistent else first_gate
    if "warmup" in models and compare_warmup:
        tasks = [(j, cfg, models["warmup"], models["initial"], False, False) for j in panel]
        games = [g for pair, _ in executor.map(league.play_pair, tasks) for g in pair]
        meta["gate_games"] += len(games)
        warm = league.compare(incumbent, games)
        won = league.promote(warm)
        if first_gate:
            meta["warmup"].update(gate=warm, first=first, promoted=won)
        else:
            row.update(warmup_gate=warm, warmup_promoted=won, previous_best=meta["best"])
        if won:
            models["champion"] = ck.clone(models["warmup"])
            meta.update(best=0, best_stage="warmup")
            report = league.compare(games, candidate)
        elif persistent:
            # Neither control dominates the other. PPO must clear both.
            row["against_warmup"] = league.compare(games, candidate)
    passed = league.promote(report)
    if "against_warmup" in row:
        passed = passed and league.promote(row["against_warmup"])
    row.update(gate=report, first=first, incumbent=meta["best"], incumbent_stage=meta["best_stage"],
               promoted=passed)
    if passed:
        models["champion"] = ck.clone(models["actor"])
        meta.update(best=k, best_stage="ppo")
    meta["losses"] = meta["losses"]+1 if report["delta"] < 0 else 0
    if meta["losses"] >= 3:
        models["actor"] = ck.clone(models["champion"])
        for name in ("actor", "critic"):
            models["opt_"+name] = learning.optimizer(models[name])
        meta.update(losses=0, step=0, rollbacks=meta["rollbacks"]+1)
        row["rollback"] = True


def update(executor, meta, models, train, val, pool):
    cfg, k = meta["config"], meta["update"]+1
    jobs = league.schedule(cfg["seed"], k, cfg["pairs"], pool, meta["difficulty"], meta["snapshots"])
    rng = np.random.default_rng([cfg["seed"], k, 441])
    games, paths = league.rollouts(executor, jobs, cfg, models)
    league.record(meta["difficulty"], games)
    optimizers = {k:models["opt_"+k] for k in ("actor","critic")}
    # Anchor PPO to the policy that has seen the new observations and tiles.
    # The migrated model remains unchanged for sparring and paired comparisons.
    policy = dict(models, initial=models["warmup"]) if "warmup" in models else models
    meta["step"], stats = learning.ppo(policy, optimizers, meta["step"], S.batch(paths), rng)
    row = dict(update=k, train=league.summary(games), jobs=jobs, bc_samples=0, **stats)
    if train is not None:
        batch = train[rng.integers(0, len(train), size=1024)]
        human.correct(models["actor"], batch)
        row["bc_samples"] = len(batch)
        row["validation"] = human.score(models["actor"], val)
    meta["games"] += len(games)
    if k % cfg["gate_every"] == 0:
        _gate(executor, meta, models, row)
    name = f"snapshot_{k}"
    meta["snapshots"].append(name)
    models[name] = ck.clone(models["actor"])
    if len(meta["snapshots"]) > SNAPSHOTS:
        del models[meta["snapshots"].pop(0)]
    meta.update(update=k, history=(meta["history"]+[row])[-128:])
    return row


def run(run, updates, root=ck.OUT, workers=1, resume=False, from_native=None, from_ladder=None,
        samples=None, no_replays=False, seed=None, pairs=None, gate_every=None, gate_deals=None,
        forms=False, stride=None, reveal_delay=None, pretrain_epochs=None, sparring=None, **levels):
    folder = ck.folder(root, run)
    if not 0 <= updates <= 100000 or (updates == 0 and (resume or no_replays or pretrain_epochs == 0)):
        raise ValueError("累计轮数须为 1 到 100000，仅新运行使用真人预训练时可设为 0")
    context = workers_context(workers)
    L.runtime()
    if resume:
        opts = (seed, pairs, gate_every, gate_deals, from_native, from_ladder, samples,
                stride, reveal_delay, pretrain_epochs, sparring, no_replays, forms, *levels.values())
        if any(v is not None and v is not False for v in opts):
            raise ValueError("续训沿用原参数，只需指定累计轮数和并行进程数")
    else:
        if (from_native and from_ladder) or (samples and no_replays):
            raise ValueError("初始化来源或回放参数冲突")
        if folder.exists():
            raise ValueError("运行名已存在，请使用新名称或 --resume")
        mine, enemy = ladder_train.settings(**levels)
        meta, models = start(2602 if seed is None else seed, 6 if pairs is None else pairs,
                             4 if gate_every is None else gate_every, 2 if gate_deals is None else gate_deals,
                             ck.folder(root, from_native) if from_native else None,
                             None if no_replays else samples or SAMPLES, forms, 10 if stride is None else stride,
                             21 if reveal_delay is None else reveal_delay, mine, enemy,
                             ck.folder(root, from_ladder) if from_ladder else None, pretrain_epochs,
                             "rotate" if sparring is None else sparring)
        train, val, pool = datasets(meta)
        if val is not None:
            meta["initial_validation"] = human.score(models["initial"], val)
            epochs = meta["config"]["pretrain_epochs"]
            if epochs:
                meta["warmup"] = human.pretrain(models["actor"], train, epochs, meta["config"]["seed"])
                models["warmup"] = ck.clone(models["actor"])
                meta["warmup"]["validation"] = human.score(models["warmup"], val)
                if updates == 0:
                    models["champion"] = ck.clone(models["warmup"])
                    meta["best_stage"] = "warmup"
                print("真人胜局预训练", meta["warmup"], flush=True)
        folder.mkdir(parents=True)
    with native_train.exclusive(folder), context as executor:
        if resume:
            meta, models = read(folder)
            if updates < meta["update"]:
                raise ValueError("累计轮数不能小于已完成轮数")
            train, val, pool = datasets(meta)
        else:
            save(folder, meta, models)
        print(f"{run} | {meta['update']} → {updates} | {len(pool)} 套训练对手 | "
              f"{len(meta['reserved'])} 套留出对手 | 陪练 {meta['config'].get('sparring', 'fixed')}", flush=True)
        while meta["update"] < updates:
            if (folder/"STOP").exists():
                print("STOP | 已保留上次完整存档", flush=True)
                break
            row = update(executor, meta, models, train, val, pool)
            save(folder, meta, models)
            gate = row.get("gate")
            msg = f" | 换边差值 {gate['delta']:+.2%}" if gate else ""
            print(f"第 {meta['update']} 轮 | 训练 {row['train']['score']:.1%} | "
                  f"新增点 {row['train']['extra']} | 技能 {row['train']['abilities']}{msg}"
                  f" | 场均溢费 己方 {row['train']['overflow_milli']/1000/row['train']['games']:.2f}"
                  f" 对手 {row['train']['opponent_overflow_milli']/1000/row['train']['games']:.2f}"
                  f" | 最佳 {meta['best_stage']} {meta['best']}", flush=True)
    return meta

def evaluate(run, root=ck.OUT, workers=1, deals=8, first_seed=1700000000, checkpoint="best", baseline="initial",
             sparring=None):
    if not 1 <= deals <= 256 or not 1_500_000_000 <= first_seed <= 2_099_998_720:
        raise ValueError("独立评测每组 1 到 256 个起手，种子范围为 15 亿到 2099998720")
    if checkpoint not in ("latest", "best") or baseline not in ("initial", "legacy", "warmup", "all"):
        raise ValueError("未知策略")
    folder = ck.folder(root, run)
    with native_train.exclusive(folder), workers_context(workers) as executor:
        meta, models = read(folder)
        if baseline == "warmup" and "warmup" not in models:
            raise ValueError("该运行未执行真人预训练")
        jobs = league.panel(first_seed, deals, meta["reserved"])
        last = jobs[-1]["seed"]
        for name in folder.glob("assessment-*.json"):
            previous = json.loads(name.read_text("utf8"))
            if previous["first_seed"] <= last and first_seed <= previous["last_seed"]:
                raise ValueError("与已用评测种子重叠，请更换起始种子")
        style = meta["config"].get("sparring", "fixed") if sparring is None else sparring
        if style not in league.SPARRING:
            raise ValueError("未知陪练模式")
        cfg = dict(meta["config"], sparring=style)
        restored = bool(meta["history"] and meta["history"][-1].get("rollback"))
        use_best = checkpoint == "best" or restored
        stage = meta["best_stage"] if use_best else ("ppo" if meta["update"] else
                                                     "warmup" if "warmup" in models else "initial")
        candidate = models["champion" if checkpoint == "best" else "actor"]
        primary = "legacy" if baseline == "all" else baseline
        ref = models["warmup" if primary == "warmup" else "initial"]
        plan = dict(checkpoint=checkpoint, baseline=baseline, sparring=style, deals=deals,
                    first_seed=first_seed, last_seed=last, evaluation_version=version(),
                    archive_sha256=hashlib.sha256((folder/ARCHIVE).read_bytes()).hexdigest())
        with Journal(folder, plan, executor) as journal:
            report = league.evaluate(journal, jobs, cfg, ref, candidate, models["initial"], primary == "legacy")
            if baseline == "all":
                # Every control shares the candidate's openings, queues and seats.
                report["controls"] = {}
                for name in ("initial", "warmup"):
                    if name not in models:
                        continue
                    if name == stage and all(np.array_equal(v, candidate[k]) for k, v in models[name].items()):
                        games = report["candidate_games"]
                    else:
                        tasks = [(j, cfg, models[name], models["initial"], False, False) for j in jobs]
                        games = [g for pair, _ in journal.map(league.play_pair, tasks) for g in pair]
                    report["controls"][name] = dict(league.compare(games, report["candidate_games"]),
                                                     reference_games=games)
            report.update(plan)
            report.update(split="independent", baseline=primary, stage=stage,
                          update=meta["best"] if use_best else meta["update"],
                          version=meta["version"], config=meta["config"], cards=list(S.ORDER))
            out = folder/f"assessment-{first_seed}.json"
            journal.finish(out, report)
    for k, group in report["groups"].items():
        print(f"{k} | {group['candidate']['games']} 局 | {group['reference']['score']:.2%}"
              f" → {group['candidate']['score']:.2%}")
    print(f"合计 {report['pairs']} 组换边 | 得分差 {report['delta']:+.2%} | {out}")
    for name, control in report.get("controls", {}).items():
        print(f"对照 {name} | 得分差 {control['delta']:+.2%}")
    return report


def status(run, root=ck.OUT):
    meta, _ = read(ck.folder(root, run))
    print(f"{run} | 完成 {meta['update']} 轮 | 最佳 {meta['best_stage']} {meta['best']} | 训练 {meta['games']} 局"
          f" | 晋级 {meta['gate_games']} 局 | 回退 {meta['rollbacks']} 次"
          f" | 陪练 {meta['config'].get('sparring', 'fixed')}")
    if meta["data"]:
        print("回放", meta["data"])
    if "warmup" in meta:
        print("真人胜局预训练", {k:v for k,v in meta["warmup"].items() if k != "gate"})
    if meta["history"]:
        last = meta["history"][-1]
        print("最近训练出牌", dict(zip(S.ORDER, last["train"]["cards"])))
        if "validation" in last:
            print("回放验证", last["validation"])
    return meta


def commands(sub):
    train = sub.add_parser("specialist-train", help="分级速猪专项训练，支持真人胜局、历史对手和换边晋级")
    test = sub.add_parser("specialist-eval", help="专项策略与冻结起点的独立换边评测")
    show = sub.add_parser("specialist-status", help="读取速猪专项进度")
    for cmd in (train, test, show):
        cmd.add_argument("--run", required=True)
        cmd.add_argument("--root", type=Path, default=ck.OUT)
        if cmd is not show:
            cmd.add_argument("--workers", type=int, default=1)
    train.add_argument("--resume", action="store_true")
    train.add_argument("--updates", type=int, required=True, help="累计 PPO 轮数，新运行设为 0 仅保存真人预训练策略")
    source = train.add_mutually_exclusive_group()
    source.add_argument("--from-native", help="迁入原生最佳策略")
    source.add_argument("--from-ladder", help="迁入兼容的分级模型")
    data = train.add_mutually_exclusive_group()
    data.add_argument("--samples", type=Path, help="本地真人回放分片目录")
    data.add_argument("--no-replays", action="store_true", help="仅使用内置对手")
    train.add_argument("--pretrain-epochs", type=int, help="真人胜局预训练遍数，默认 2，0 关闭，续训不重复")
    train.add_argument("--sparring", choices=league.SPARRING, help="陪练支援牌优先级，默认轮换，续训沿用存档")
    train.add_argument("--seed", type=int)
    train.add_argument("--pairs", type=int, help="每轮换边组数，默认 6")
    train.add_argument("--gate-every", type=int, help="每隔几轮晋级，默认 4")
    train.add_argument("--gate-deals", type=int, help="每组晋级起手数，默认 2")
    train.add_argument("--forms", action="store_true", help="精英火枪手、觉醒加农炮与觉醒骷髅兵")
    train.add_argument("--stride", type=int, choices=(5,10), help="决策间隔，默认 10 刻即半秒")
    train.add_argument("--reveal-delay", type=int, help="仅回放对手出牌的可见延迟假设，默认 21 刻")
    train.add_argument("--league", action="store_true", help="双方统一 11 级")
    for prefix in ("", "enemy-"):
        for key in ("level", "king-level", "tower-level"):
            train.add_argument("--"+prefix+key, type=int, choices=range(11,17))
        train.add_argument("--"+prefix+"tower", choices=L.FLANKS)
        train.add_argument("--"+prefix+"card-level", action="append")
    test.add_argument("--deals", type=int, default=8)
    test.add_argument("--first-seed", type=int, required=True)
    test.add_argument("--sparring", choices=league.SPARRING, help="只在本次独立评测切换陪练，默认沿用存档")
    test.add_argument("--checkpoint", choices=("best", "latest"), default="best")
    test.add_argument("--baseline", choices=("initial", "legacy", "warmup", "all"), default="initial",
                      help="扩展起点、原 49 动作、真人预训练或所有可用对照")
