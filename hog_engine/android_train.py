"""Start an Android experiment from a frozen classic policy or local replay data."""
from prepare import SAMPLES
from . import checkpoint as ck, train
from .android import AndroidBatch


def initialize(cfg, worker, source, samples):
    cfg = dict(cfg, rules="android", worker=worker)
    if source is not None:
        if cfg["il_epochs"] or samples is not None:
            raise ValueError("迁移策略与回放预训练不能同时使用。")
        selection, candidates = ck.confirmed(source)
        name = selection["selected"]
        origin, actor = candidates[name]
        if selection["rules"] != "classic" or actor is None:
            raise ValueError("迁移需要经典版选模通过的神经网络，不能使用规则引导或 12 月模型。")
        cfg["transfer"] = dict(run=source.name, policy=name, update=origin["update"],
                               sha256=selection["hashes"][name])
    meta, models = train.initialize(cfg, None, samples or SAMPLES)
    if source is not None:
        # Only the actor and its matching guide transfer. Reset critic, moments,
        # promotion statistics, RNG schedule and opponent history.
        models["actor"] = ck.clone(actor)
        meta["guide"] = origin["guide"]
    return meta, models


def run(folder, serial, workers, updates, resume, from_run=None, samples=None, **options):
    if not 1 <= updates <= 1_000_000:
        raise ValueError("--updates 必须是 1 到 1000000 的累计轮数。")
    path = folder / "latest.npz"
    expected = None
    if resume:
        if from_run or samples or any(v is not None for v in options.values()):
            raise ValueError("续训自动沿用源策略、回放与训练配置。")
        meta, models = ck.read(path)
        if meta["config"]["rules"] != "android":
            raise ValueError("只能续训 Android 存档。首次迁移请用 --from-run 和新的 --run。")
        if updates <= meta["update"]:
            raise ValueError("--updates 必须大于已完成的轮数。")
        expected = meta["config"]["worker"]
    else:
        if folder.exists():
            raise ValueError("同名存档已存在。请改用 --resume 或选择新的 --run。")
        cfg = train.config(options)
        source = ck.folder(folder.parent, from_run) if from_run is not None else None
    with AndroidBatch(serial, workers, expected) as env:
        print(f"Android classic | {serial} | {env.identity}", flush=True)
        if not resume:
            meta, models = initialize(cfg, env.identity, source, samples)
            folder.mkdir(parents=True)
            ck.write(path, meta, models)
        if meta["phase"] == "il":
            train.warm_start(folder, meta, models)
        ck.export(folder, meta, models)
        train._log(folder, meta["last"], recover=True)
        while meta["update"] < updates:
            entry = train.update(env, meta, models)
            ck.write(path, meta, models)
            if entry.get("gate", {}).get("promote"):
                ck.export(folder, meta, models)
            train._log(folder, entry)
            print(f"PPO {entry['update']:04d}  games={entry['games']}  "
                  f"train={entry['train']['score']:.1%}  best={entry['best']}  "
                  f"seconds={entry['seconds']:.2f}", flush=True)
    print(f"Saved {folder}")
    return meta
