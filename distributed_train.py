"""Deterministic multi-machine training for the classic arena policy.

The coordinator creates one manifest per generation. Every worker evaluates the
same candidate policies on a disjoint slice of the deterministic game schedule.
The coordinator then combines per-game scores and advances the optimizer.
This is a metric reduction, so no model-weight averaging is performed.

Use the same shared directory on all machines, e.g.:

    python distributed_train.py init --root /shared --run team --shards 2
    python distributed_train.py worker --root /shared --run team --shard 0
    python distributed_train.py worker --root /shared --run team --shard 1
    python distributed_train.py merge --root /shared --run team --follow

For manual exchange use worker --manifest and merge --generation instead.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import random
import statistics
import time
from pathlib import Path
import re
from typing import Iterable

import arena


VERSION = 2
ROOT = arena.ROOT
OUT = ROOT / "output" / "distributed"
ZERO = arena.ZERO


def implementation_hash() -> str:
    """Identify the coordinator/worker protocol as well as the native engine."""
    return hashlib.sha256(Path(__file__).read_bytes()).hexdigest()


def arena_hash() -> str:
    return hashlib.sha256((ROOT / "arena.py").read_bytes()).hexdigest()


def _json_bytes(value: object) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"), allow_nan=False).encode("utf8")


def digest(value: object) -> str:
    return hashlib.sha256(_json_bytes(value)).hexdigest()


def atomic_write(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".partial")
    tmp.write_bytes(json.dumps(value, ensure_ascii=False, indent=2,
                               allow_nan=False).encode("utf8"))
    tmp.replace(path)


def read_json(path: Path) -> dict:
    try:
        value = json.loads(path.read_text("utf8"))
    except FileNotFoundError:
        raise SystemExit(f"找不到文件: {path}")
    if not isinstance(value, dict):
        raise SystemExit(f"JSON 顶层必须是对象: {path}")
    return value


def safe_run_name(value: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}", value):
        raise argparse.ArgumentTypeError(
            "run 名称只能包含字母、数字、点、下划线和短横线，长度 1 到 64")
    return value


def run_dir(args: argparse.Namespace) -> Path:
    return args.root / safe_run_name(args.run)


def as_weights(value: Iterable[float], label: str = "policy") -> tuple[float, ...]:
    result = tuple(float(x) for x in value)
    if len(result) != len(ZERO) or not all(math.isfinite(x) for x in result):
        raise ValueError(f"Invalid {label}")
    return result


def config(seed: int, population: int, balanced: bool) -> dict:
    if not 0 <= seed <= 2**32 - 1:
        raise ValueError("seed 必须在 0 到 2^32-1 之间")
    if population < 4 or population % 2:
        raise ValueError("population 必须是至少 4 的偶数")
    result = dict(seed=seed, population=population, engine=arena.COMMIT,
                  source=arena.source_id(), arena_implementation=arena_hash(),
                  implementation=implementation_hash(),
                  games_per_policy=32)
    if balanced:
        result["coverage_penalty"] = .16
    return result


def _candidate_batch(state: dict, generation: int) -> tuple[list[list[float]], list[list[float]], float]:
    """Reproduce the candidate and noise generation from ``arena.train``."""
    cfg = state["config"]
    rng = random.Random(f"es:{cfg['seed']}:{generation}")
    center = as_weights(state["weights"], "center")
    population = cfg["population"]
    noise = [[rng.gauss(0, 1) for _ in center] for _ in range(population // 2)]
    sigma = .19 + .45 * math.exp(-generation / 53)
    candidates = [[m + sign * sigma * z for m, z in zip(center, direction)]
                  for direction in noise for sign in (1, -1)]
    return candidates, noise, sigma


def _schedule(state: dict, generation: int) -> list[tuple[tuple[float, ...], list[tuple[int, int, int]]]]:
    cfg = state["config"]
    rng = random.Random(f"es:{cfg['seed']}:{generation}")
    # Consume exactly the same random numbers as arena.train before its
    # schedule call. Candidate noise and schedule must stay bit-for-bit aligned.
    for _ in range(cfg["population"] // 2):
        for _ in ZERO:
            rng.gauss(0, 1)
    center = as_weights(state["weights"], "center")
    history = [as_weights(item, "history policy") for item in state["history"]]
    return [(tuple(opponent), list(games)) for opponent, games
            in arena.select_schedule(rng, center, history)]


def _tasks(schedule: list[tuple[tuple[float, ...], list[tuple[int, int, int]]]]) -> list[tuple[int, int, int]]:
    return [task for _, games in schedule for task in games]


def _manifest_digest(manifest: dict) -> str:
    body = {key: value for key, value in manifest.items() if key != "manifest_sha256"}
    return digest(body)


def _check_manifest(manifest: dict) -> None:
    if manifest.get("version") != VERSION:
        raise ValueError("不支持的 manifest 版本")
    if manifest.get("manifest_sha256") != _manifest_digest(manifest):
        raise ValueError("manifest_sha256 校验失败")
    cfg = manifest.get("config")
    if (not isinstance(cfg, dict) or cfg.get("engine") != arena.COMMIT
            or cfg.get("source") != arena.source_id() or cfg.get("games_per_policy") != 32
            or cfg.get("arena_implementation") != arena_hash()
            or cfg.get("implementation") != implementation_hash()):
        raise ValueError("manifest 来自不同的代码或模拟器版本")
    population = cfg.get("population")
    candidates = manifest.get("candidates")
    if (not isinstance(candidates, list) or type(population) is not int
            or population < 4 or population % 2 or len(candidates) != population):
        raise ValueError("候选策略数量与 population 不一致")
    for candidate in candidates:
        as_weights(candidate, "candidate")
    for opponent, games in manifest.get("schedule", ()):
        as_weights(opponent, "opponent")
        if not games:
            raise ValueError("schedule 中不能有空批次")
        for task in games:
            if (len(task) != 3 or not all(type(x) is int for x in task)
                    or not 100_000 <= task[0] < 999_999_999
                    or task[1] not in (0, 1) or task[2] not in (0, 1, 2)):
                raise ValueError("非法对局任务")
    if manifest.get("total_games") != len(_tasks(manifest["schedule"])) or manifest["total_games"] != 32:
        raise ValueError("total_games 与 schedule 不一致")
    shards = manifest.get("shards")
    if type(shards) is not int or not 1 <= shards <= manifest["total_games"]:
        raise ValueError("shards 必须在 1 到 32 之间")


def make_manifest(state: dict, generation: int, shards: int, target_generations: int) -> dict:
    cfg = state["config"]
    if not 1 <= shards <= cfg["games_per_policy"]:
        raise ValueError("shards 必须在 1 到 32 之间")
    candidates, noise, sigma = _candidate_batch(state, generation)
    schedule = _schedule(state, generation)
    manifest = dict(version=VERSION, run=state["run"], generation=generation,
                    target_generations=target_generations, shards=shards,
                    config=cfg, center=state["weights"], history=state["history"],
                    momentum=state["momentum"], candidates=candidates, noise=noise,
                    sigma=sigma, schedule=schedule,
                    total_games=len(_tasks(schedule)))
    manifest["manifest_sha256"] = _manifest_digest(manifest)
    return manifest


def _new_state(name: str, cfg: dict, generations: int, shards: int) -> dict:
    return dict(version=VERSION, run=name, target_generations=generations, shards=shards,
                config=cfg, generation=0, weights=list(ZERO), history=[list(ZERO)],
                momentum=list(ZERO), train_games=0, validation_games=0, seconds=0.,
                best=-1., best_generation=0, metrics=[], sampled_rss_mb=0,
                workers=0)


def init_run(args: argparse.Namespace) -> None:
    folder = run_dir(args)
    state_path = folder / "state.json"
    if folder.exists() and (not folder.is_dir() or any(folder.iterdir())):
        raise SystemExit(f"训练目录非空，请换一个 --run: {folder}")
    cfg = config(args.seed, args.population, args.balanced)
    state = _new_state(args.run, cfg, args.generations, args.shards)
    manifest = make_manifest(state, 1, args.shards, args.generations)
    atomic_write(state_path, state)
    # Keep the state name compatible with arena.py's existing eval/trace tools.
    atomic_write(folder / "latest.json", state)
    atomic_write(folder / "g0001" / "manifest.json", manifest)
    print(f"已创建 {folder}")
    print("manifest_sha256", manifest["manifest_sha256"])
    print("下一步由各台机器运行 worker，然后在协调机运行 merge。")


def _shard_tasks(manifest: dict, shard: int) -> list[tuple[tuple[float, ...], list[tuple[int, int, int]]]]:
    if not 0 <= shard < manifest["shards"]:
        raise ValueError("shard 必须在 0 到 shards-1 之间")
    # Round-robin keeps the number of games per shard within one of each other.
    out = []
    offset = 0
    for opponent, games in manifest["schedule"]:
        selected = [task for index, task in enumerate(games, offset)
                    if index % manifest["shards"] == shard]
        offset += len(games)
        if selected:
            out.append((tuple(opponent), selected))
    return out


def _metric(rows: list[list[int]]) -> dict:
    if not rows:
        raise ValueError("worker 没有得到任何对局")
    # Preserve individual scores: rounding each shard's partial sum can change
    # the optimizer update even if the games were identical.
    return dict(games=len(rows), fitness=[arena.fitness(row) for row in rows],
                card_counts=[sum(row[index] for row in rows) for index in range(14, 22)])


def worker(args: argparse.Namespace) -> None:
    path = Path(args.manifest).resolve()
    manifest = read_json(path)
    _check_manifest(manifest)
    destination = Path(args.output).resolve() if args.output else path.parent / f"shard-{args.shard:03d}.json"
    if destination == path:
        raise SystemExit("--output 不能覆盖输入清单")
    _evaluate_shard(args, manifest, destination)


def _engine_sample(engine: arena.Arena) -> str:
    # std::shuffle can vary across C++ libraries even with identical sources.
    # Probe fixed deals outside all training, validation and evaluation ranges.
    tasks = [(71, 0, 0), (72, 1, 1), (73, 0, 2)]
    return digest(arena.groups(engine, [ZERO], [(ZERO, tasks)]))


def _evaluate_shard(args: argparse.Namespace, manifest: dict, destination: Path) -> None:
    if not 0 <= args.shard < manifest["shards"]:
        raise SystemExit(f"shard 必须在 0 到 {manifest['shards'] - 1} 之间")
    groups = _shard_tasks(manifest, args.shard)
    expected = sum(len(games) for _, games in groups)
    if not expected:
        raise SystemExit("此 shard 没有任务")
    started = time.monotonic()
    with arena.Arena(args.workers) as engine:
        sample = _engine_sample(engine)
        rows = arena.groups(engine, manifest["candidates"], groups)
        metrics = [_metric(item) for item in rows]
        workers = len(engine.procs)
        sampled_rss = engine.peak_mb
    result = dict(version=VERSION, run=manifest["run"], generation=manifest["generation"],
                  shard=args.shard, shards=manifest["shards"],
                  manifest_sha256=manifest["manifest_sha256"], candidates=len(metrics),
                  games_per_candidate=expected, metrics=metrics, workers=workers,
                  sampled_rss_mb=sampled_rss, engine_sample=sample,
                  seconds=round(time.monotonic() - started, 3))
    atomic_write(destination, result)
    print(f"已完成 shard {args.shard}/{manifest['shards']}，每个候选 {expected} 局")
    print(destination, flush=True)


def _read_shard(manifest: dict, path: Path, shard: int) -> dict:
    item = read_json(path)
    if any(item.get(key) != manifest[key] for key in
           ("version", "run", "generation", "manifest_sha256")):
        raise ValueError(f"{path} 不属于当前 manifest")
    if item.get("shard") != shard or item.get("shards") != manifest["shards"]:
        raise ValueError(f"{path} 的 shard 编号不正确")
    if item.get("candidates") != manifest["config"]["population"]:
        raise ValueError(f"{path} 的候选数量不正确")
    expected = sum(len(games) for _, games in _shard_tasks(manifest, shard))
    if item.get("games_per_candidate") != expected:
        raise ValueError(f"{path} 的对局数不正确")
    if len(item.get("metrics", ())) != manifest["config"]["population"]:
        raise ValueError(f"{path} 的 metrics 数量不正确")
    return item


def _shard_paths(folder: Path, count: int) -> list[Path]:
    return [folder / f"shard-{i:03d}.json" for i in range(count)]


def _read_shards(manifest: dict, folder: Path) -> list[dict]:
    return [_read_shard(manifest, path, i)
            for i, path in enumerate(_shard_paths(folder, manifest["shards"]))]


def _reduce(manifest: dict, shards: list[dict]) -> list[dict]:
    population = manifest["config"]["population"]
    if sorted(item["shard"] for item in shards) != list(range(manifest["shards"])):
        raise ValueError("分片编号重复或不完整")
    totals = [dict(games=0, fitness=[], card_counts=[0] * 8) for _ in range(population)]
    for item in sorted(shards, key=lambda x: x["shard"]):
        for total, metric in zip(totals, item["metrics"], strict=True):
            if type(metric.get("games")) is not int or metric["games"] != item["games_per_candidate"]:
                raise ValueError("worker metrics 的 games 字段不一致")
            counts = metric.get("card_counts")
            if (not isinstance(counts, list) or len(counts) != 8
                    or any(type(n) is not int or n < 0 for n in counts)):
                raise ValueError("worker 的 card_counts 必须为 8 个非负整数")
            scores = metric.get("fitness")
            if (not isinstance(scores, list) or len(scores) != metric["games"]
                    or any(type(n) not in (float, int) or not math.isfinite(n) for n in scores)):
                raise ValueError("worker 必须为每局提供一个有限的 fitness")
            total["games"] += metric["games"]
            total["fitness"].extend(scores)
            total["card_counts"] = [a + b for a, b in zip(total["card_counts"], counts, strict=True)]
    expected = manifest["total_games"]
    for total in totals:
        if total["games"] != expected:
            raise ValueError("分片没有覆盖完整 schedule")
        total["fitness_sum"] = math.fsum(total["fitness"])
    return totals


def _advance(state: dict, manifest: dict, totals: list[dict]) -> dict:
    cfg = state["config"]
    population = cfg["population"]
    values = []
    for total in totals:
        raw = statistics.mean(total["fitness"])
        gap = sum(max(0., 1. - count / total["games"])
                  for count in total["card_counts"])
        values.append(raw - cfg.get("coverage_penalty", 0.) * gap)
    sd = max(.001, statistics.pstdev(values))
    noise = manifest["noise"]
    diffs = [(p - q) / sd for p, q in zip(values[::2], values[1::2], strict=True)]
    gradient = [sum(value * direction[index] for value, direction in zip(diffs, noise, strict=True)) / population
                for index in range(len(ZERO))]
    momentum = as_weights(state["momentum"], "momentum")
    velocity = [.57 * old + .43 * new for old, new in zip(momentum, gradient, strict=True)]
    scale = max(.05, math.sqrt(statistics.mean(x * x for x in velocity)))
    generation = manifest["generation"]
    eta = .035 + .105 * math.exp(-generation / 43)
    center = as_weights(state["weights"], "center")
    weights = [max(-3.2, min(3.2, .998 * m + eta * v / scale))
               for m, v in zip(center, velocity, strict=True)]
    total_games = sum(total["games"] for total in totals)
    entry = dict(generation=generation, fitness=round(statistics.mean(values), 6),
                 sigma=round(manifest["sigma"], 5), games=state["train_games"] + total_games)
    new_state = dict(state, generation=generation, weights=weights, momentum=velocity,
                     train_games=state["train_games"] + total_games)
    if generation % 6 == 0:
        new_state["history"] = [*state["history"], weights]
    # Keep raw reduction values for auditability without making them part of the
    # optimizer state used by future generations.
    entry["distributed"] = dict(shards=manifest["shards"], games_per_policy=manifest["total_games"],
                                values=[round(value, 9) for value in values],
                                fitness_sums=[round(total["fitness_sum"], 9) for total in totals])
    new_state["metrics"] = [*state["metrics"], entry]
    return new_state


def _coordinator_manifest(state: dict, path: Path, *, recover: bool = False) -> dict:
    expected = make_manifest(state, state["generation"] + 1, state["shards"], state["target_generations"])
    if recover and not path.exists():
        _check_manifest(expected)
        atomic_write(path, expected)
        print(f"已恢复清单: {path}", flush=True)
        return expected
    manifest = read_json(path)
    _check_manifest(manifest)
    if manifest["manifest_sha256"] != expected["manifest_sha256"]:
        raise ValueError(f"{path} 与当前训练状态不一致")
    return manifest


def merge(args: argparse.Namespace, generation: int | None = None) -> None:
    folder = run_dir(args)
    state = read_json(folder / "state.json")
    if generation is None:
        generation = args.generation
    if generation > state["target_generations"]:
        raise SystemExit("请求的代数超出训练目标")
    if generation != state["generation"] + 1:
        raise SystemExit(f"应合并第 {state['generation'] + 1} 代，当前请求第 {generation} 代")
    if state["run"] != args.run or state["version"] != VERSION:
        raise ValueError("训练目录或协议版本与 state 不符")
    directory = folder / f"g{generation:04d}"
    manifest = _coordinator_manifest(state, directory / "manifest.json", recover=args.follow)
    if args.follow:
        _wait_for(_shard_paths(directory, state["shards"]), args.timeout)
    shards = _read_shards(manifest, directory)
    sample = shards[0].get("engine_sample")
    if (not sample or any(item.get("engine_sample") != sample for item in shards)
            or state.get("engine_sample", sample) != sample):
        raise ValueError("各分片或历史代的模拟器校验结果不一致，请使用相同工具链重新编译并重跑分片")
    started = time.monotonic()
    new_state = _advance(state, manifest, _reduce(manifest, shards))
    need_validation = generation == 1 or generation % 6 == 0 or generation == state["target_generations"]
    if need_validation:
        with arena.Arena(args.workers) as engine:
            if _engine_sample(engine) != sample:
                raise ValueError("协调机与工作机的模拟器校验结果不一致，请使用相同工具链重新编译")
            new_state["engine_sample"] = sample
            scores, samples = arena.validation(engine, tuple(new_state["weights"]))
            sampled = engine.peak_mb
            actual_workers = len(engine.procs)
        score = .5 * scores[0] + .3 * scores[1] + .2 * scores[2]
        if "coverage_penalty" in new_state["config"]:
            score -= new_state["config"]["coverage_penalty"] * arena.coverage_gap(samples)
        entry = new_state["metrics"][-1]
        entry["validation"] = scores
        entry["cards"] = arena.stats(samples)["cards"]
        entry["selection_score"] = score
        checkpoint = dict(config=new_state["config"], weights=new_state["weights"],
                          generation=generation, validation=scores,
                          selection_score=score, train_games=new_state["train_games"])
        atomic_write(folder / f"g{generation:04d}.json", checkpoint)
        if score > new_state["best"]:
            new_state["best"] = score
            new_state["best_generation"] = generation
            atomic_write(folder / "best.json", checkpoint)
        new_state["validation_games"] += len(samples)
        new_state["workers"] = actual_workers
        new_state["sampled_rss_mb"] = sampled
    new_state["seconds"] = round(state["seconds"] + time.monotonic() - started, 3)
    atomic_write(folder / "latest.json", new_state)
    # Publish the latest model before advancing the shared generation counter.
    atomic_write(folder / "state.json", new_state)
    next_generation = generation + 1
    if next_generation <= new_state["target_generations"]:
        next_manifest = make_manifest(new_state, next_generation, new_state["shards"],
                                      new_state["target_generations"])
        atomic_write(folder / f"g{next_generation:04d}" / "manifest.json", next_manifest)
    print(f"已合并第 {generation} 代，共 {manifest['shards']} 个分片")
    print(f"下一代: {next_generation if next_generation <= new_state['target_generations'] else '训练完成'}",
          flush=True)


def plan(args: argparse.Namespace) -> None:
    """Recreate a missing next-generation manifest after a coordinator restart."""
    folder = run_dir(args)
    state = read_json(folder / "state.json")
    generation = state["generation"] + 1
    if generation > state["target_generations"]:
        raise SystemExit("训练已经完成，没有下一代 manifest")
    path = folder / f"g{generation:04d}" / "manifest.json"
    _coordinator_manifest(state, path, recover=True)
    print(f"清单已就绪: {path}")


def evaluate(args: argparse.Namespace) -> None:
    folder = run_dir(args)
    state = read_json(folder / "state.json")
    if not state["generation"]:
        raise SystemExit("请先合并至少一代训练结果")
    with arena.Arena(args.workers) as engine:
        if state.get("engine_sample") and state["engine_sample"] != _engine_sample(engine):
            raise ValueError("评测环境与训练时的模拟器校验结果不一致")
        arena.evaluate(engine, folder, args.deals, args.first_seed)
    print(folder / "evaluation.json")


def status(args: argparse.Namespace) -> None:
    folder = run_dir(args)
    state = read_json(folder / "state.json")
    print(json.dumps({key: state[key] for key in
                      ("run", "generation", "target_generations", "shards", "train_games",
                       "validation_games", "best_generation")}, ensure_ascii=False, indent=2))
    next_generation = state["generation"] + 1
    if next_generation <= state["target_generations"]:
        path = folder / f"g{next_generation:04d}"
        files = _shard_paths(path, state["shards"])
        missing = [i for i, item in enumerate(files) if not item.is_file()]
        print(f"待合并第 {next_generation} 代: {len(files)-len(missing)}/{len(files)} 个分片")
        if missing:
            print("缺少分片", *missing)


def _wait_for(paths: list[Path], timeout: int) -> None:
    deadline = time.monotonic() + timeout
    pending = paths
    announced = False
    while pending:
        pending = [path for path in pending if not path.is_file()]
        if not pending:
            return
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise SystemExit("等待超时，尚缺文件: " + ", ".join(map(str, pending)))
        if not announced:
            print(f"等待 {pending[0].parent} 中的 {len(pending)} 个文件…", flush=True)
            announced = True
        time.sleep(min(1., remaining))


def follow(args: argparse.Namespace) -> None:
    """Resume at the first unmerged generation using a shared run directory."""
    folder = run_dir(args)
    state = read_json(folder / "state.json")
    if state["run"] != args.run or state["version"] != VERSION:
        raise SystemExit("训练目录或协议版本与 state 不符")
    if args.command == "worker" and not 0 <= args.shard < state["shards"]:
        raise SystemExit(f"shard 必须在 0 到 {state['shards'] - 1} 之间")
    for generation in range(state["generation"] + 1, state["target_generations"] + 1):
        directory = folder / f"g{generation:04d}"
        path = directory / "manifest.json"
        if args.command == "merge":
            merge(args, generation)
        else:
            _wait_for([path], args.timeout)
            manifest = read_json(path)
            _check_manifest(manifest)
            if manifest["generation"] != generation or any(
                    manifest[key] != state[key] for key in ("run", "config", "shards", "target_generations")):
                raise ValueError(f"{path} 与训练状态不符")
            result = directory / f"shard-{args.shard:03d}.json"
            if result.is_file():
                _read_shard(manifest, result, args.shard)
                print(f"已完成，跳过 {result}", flush=True)
            else:
                _evaluate_shard(args, manifest, result)
    print(f"{args.run} 的 {args.command} 任务已完成。")


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="command", required=True)
    init = sub.add_parser("init", help="创建训练状态和第一代 manifest")
    init.add_argument("--run", required=True, type=safe_run_name)
    init.add_argument("--seed", type=int, default=491)
    init.add_argument("--generations", type=int, default=120)
    init.add_argument("--population", type=int, default=36)
    init.add_argument("--shards", type=int, default=2)
    init.add_argument("--balanced", action="store_true")
    worker_p = sub.add_parser("worker", help="运行单个清单或连续执行共享目录中的分片")
    source = worker_p.add_mutually_exclusive_group(required=True)
    source.add_argument("--manifest", type=Path, help="单次执行指定清单")
    source.add_argument("--run", type=safe_run_name, help="连续执行该训练的各代分片")
    worker_p.add_argument("--shard", required=True, type=int)
    worker_p.add_argument("--output", type=Path, help="仅用于单次执行")
    merge_p = sub.add_parser("merge", help="在协调机合并全部分片并生成下一代")
    merge_p.add_argument("--run", required=True, type=safe_run_name)
    mode = merge_p.add_mutually_exclusive_group(required=True)
    mode.add_argument("--generation", type=int, help="只合并指定代")
    mode.add_argument("--follow", action="store_true", help="等待分片并连续合并至训练结束")
    plan_p = sub.add_parser("plan", help="协调机重启后恢复缺失的下一代 manifest")
    plan_p.add_argument("--run", required=True, type=safe_run_name)
    status_p = sub.add_parser("status", help="查看分片和训练进度")
    status_p.add_argument("--run", required=True, type=safe_run_name)
    eval_p = sub.add_parser("eval", help="直接评测多机训练的最佳模型")
    eval_p.add_argument("--run", required=True, type=safe_run_name)
    eval_p.add_argument("--deals", type=int, default=256)
    eval_p.add_argument("--first-seed", type=int, default=2_100_000_000)
    for command in (init, worker_p, merge_p, plan_p, status_p, eval_p):
        command.add_argument("--root", type=Path, default=OUT, help="训练根目录，默认为 output/distributed")
    for command in (worker_p, merge_p, eval_p):
        command.add_argument("--workers", type=int, default=6, choices=range(1, 65))
    for command in (worker_p, merge_p):
        command.add_argument("--timeout", type=int, default=3600, help="连续模式每代等待文件的秒数")
    return p


def main() -> None:
    args = parser().parse_args()
    if args.command == "init":
        if args.generations < 1:
            raise SystemExit("generations 必须为正整数")
        init_run(args)
    elif ((args.command == "worker" and args.run) or
          (args.command == "merge" and args.follow)):
        if args.timeout <= 0:
            raise SystemExit("--timeout 必须为正整数")
        if args.command == "worker" and args.output:
            raise SystemExit("--output 只能与 --manifest 一起使用")
        follow(args)
    elif args.command == "worker":
        worker(args)
    elif args.command == "merge":
        merge(args)
    elif args.command == "plan":
        plan(args)
    elif args.command == "eval":
        evaluate(args)
    else:
        status(args)


if __name__ == "__main__":
    try:
        main()
    except ValueError as error:
        raise SystemExit(str(error)) from error
