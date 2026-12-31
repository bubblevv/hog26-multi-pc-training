"""Share the 2.6 Hog Cannon → Barrel search across offline RoyaleSim workers."""
import argparse
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from hashlib import sha256
import json
from pathlib import Path
from uuid import uuid4

from hog_engine.defense import offline_ice_reserve as reserve
from hog_engine.defense import data

ROOT = data.ROOT
# Centre / offset × same / opposite lane, on both bridge approaches.
SMOKE = (2, 35, 53, 90)


def digest(obj):
    return sha256(json.dumps(obj, sort_keys=True, separators=(',', ':'),
                             allow_nan=False).encode()).hexdigest()


def policy_id():
    # Match reserve.stamp() without opening a private run directory.
    modules = (reserve, reserve.split, reserve.relay, reserve.ice, reserve.lessons,
               reserve.nxt, reserve.split.screen)
    return data.signature(*(Path(m.__file__) for m in modules),
                          ROOT / 'data/ice_cannon_scores.json')


def source_id():
    files = [Path(__file__), ROOT / 'tools/hog_lab/engine.py']
    files.extend(ROOT.glob('hog_engine/*.py'))
    files.extend(ROOT.glob('hog_engine/defense/*.py'))
    files.extend(ROOT.glob('hog_engine/*.json'))
    return digest({f.resolve().relative_to(ROOT.resolve()).as_posix():
                   sha256(f.read_bytes().replace(b'\r\n', b'\n')).hexdigest()
                   for f in files})


def plan(shards, smoke, run):
    tasks = SMOKE if smoke else range(len(reserve.TASKS))
    if type(shards) is not int or not 1 <= shards <= len(tasks) or type(smoke) is not bool:
        raise ValueError(f'分片数须在 1 到 {len(tasks)} 之间')
    if not isinstance(run, str) or len(run) != 32:
        raise ValueError('实验编号错误')
    # Balance by number of candidate moves, never separate seats or mirrors.
    weights = {n: len(reserve.pool(*reserve.TASKS[n][2:])) for n in tasks}
    groups = [[] for _ in range(shards)]
    loads = [0] * shards
    for n in sorted(tasks, key=lambda i: -weights[i]):
        worker = loads.index(min(loads))
        groups[worker].append(n)
        loads[worker] += weights[n]
    return dict(version=1, run=run, engine=reserve.w.e.S.L.VERSION, policy=policy_id(),
                source=source_id(), smoke=smoke, shards=shards, groups=groups)


def init(folder, shards, smoke=False):
    manifest = plan(shards, smoke, uuid4().hex)
    folder.mkdir(parents=True, exist_ok=True)
    if any(folder.iterdir()):
        raise ValueError('请为新实验选择空目录，已有实验直接执行 worker 或 status')
    data.write(folder / 'manifest.json', manifest)
    print('已分配任务', [len(g) for g in manifest['groups']])


def load(folder):
    manifest = data.read(folder / 'manifest.json')
    expected = plan(manifest['shards'], manifest['smoke'], manifest['run'])
    if digest(manifest) != digest(expected):
        raise ValueError('工作清单、源码或数值表不匹配，请使用相同提交与原始清单')
    return expected


def part(folder, shard, n):
    return folder / f'shard-{shard:03d}' / f'{n:04d}.json.gz'


def validate(n, rows):
    moves = reserve.pool(*reserve.TASKS[n][2:])
    if (not isinstance(rows, list) or len(rows) != len(moves)
            or any(not isinstance(row, list) or len(row) not in (0, 2, 4, 6, 8)
                   or any(type(v) is not int or v < 0 for v in row) for row in rows)
            or not any(len(row) == 8 for row in rows)):
        raise ValueError(f'任务 {n} 的候选数量或两席回执错误')


def read_part(path, token, n):
    doc = data.read(path, token)
    rows = doc['rows']
    task = reserve.TASKS[n]
    if tuple(doc['task']) != task or doc['checksum'] != digest([token, task, rows]):
        raise ValueError(f'任务 {n} 错位或回执损坏')
    validate(n, rows)
    return rows


def sample(n):
    return reserve.sample(reserve.TASKS[n])


def worker(folder, shard, workers):
    manifest = load(folder)
    if not 0 <= shard < manifest['shards'] or not 1 <= workers <= 61:
        raise ValueError('分片编号越界或本机进程数不在 1 到 61 之间')
    token = digest(manifest)
    pending = []
    for n in manifest['groups'][shard]:
        path = part(folder, shard, n)
        if path.exists():
            read_part(path, token, n)
        else:
            pending.append(n)
    if not pending:
        print('本片已完成并校验')
        return
    with ProcessPoolExecutor(min(workers, len(pending))) as pool:
        for i, (n, rows) in enumerate(zip(pending, pool.map(sample, pending), strict=True), 1):
            validate(n, rows)
            task = reserve.TASKS[n]
            data.write(part(folder, shard, n), dict(id=token, task=task, rows=rows,
                       checksum=digest([token, task, rows])))
            print(f'分片 {shard} 新完成 {i}/{len(pending)}，任务 {n}', flush=True)


def select(n, rows):
    # Same tie breaking and per-cost limit as offline_ice_reserve.train.
    best = defaultdict(list)
    for raw, losses in zip(reserve.pool(*reserve.TASKS[n][2:]), rows, strict=True):
        if len(losses) == 8:
            best[reserve.nxt.cost(raw)].append(reserve.rank(raw, losses))
    ranked = sorted(item for items in best.values() for item in sorted(items)[:12])
    return [[score, [list(move) for move in raw]] for *score, raw in ranked]


def collect(folder, merge=False):
    manifest = load(folder)
    token = digest(manifest)
    choices = {}
    missing = []
    for shard, group in enumerate(manifest['groups']):
        done = 0
        for n in group:
            path = part(folder, shard, n)
            if not path.exists():
                missing.append(n)
                continue
            rows = read_part(path, token, n)
            if merge:
                choices[n] = select(n, rows)
            done += 1
        print(f'分片 {shard} 已校验 {done}/{len(group)}')
    if missing:
        print('缺少任务', sorted(missing))
        if merge:
            raise ValueError('缺少回执，未合并')
    if merge:
        model = {reserve.key(*reserve.TASKS[n]): choices[n] for n in sorted(choices)}
        smoke = manifest['smoke']
        name = 'smoke.json' if smoke else 'policy.json'
        reserve.nxt.freeze(folder / name, token if smoke else manifest['policy'], model)
        print(f'{name} 共 {len(model)} 项，模型摘要 {digest(model)}')
    return missing


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    for name in ('init', 'worker', 'status', 'merge'):
        p = sub.add_parser(name)
        p.add_argument('--dir', required=True, type=Path, help='本次实验的共享目录或本地副本')
        if name == 'init':
            p.add_argument('--shards', required=True, type=int)
            p.add_argument('--smoke', action='store_true', help='只联调四个任务，不发布策略')
        elif name == 'worker':
            p.add_argument('--shard', required=True, type=int)
            p.add_argument('--workers', type=int, default=2)
    args = parser.parse_args()
    try:
        if args.command == 'init':
            init(args.dir, args.shards, args.smoke)
        elif args.command == 'worker':
            worker(args.dir, args.shard, args.workers)
        else:
            collect(args.dir, args.command == 'merge')
    except (ValueError, OSError, KeyError, TypeError, RuntimeError, EOFError) as exc:
        parser.error(str(exc))


if __name__ == '__main__':
    main()
