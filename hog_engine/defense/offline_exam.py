"""Freeze a CPU-only player, then test every order of the four remaining cards."""
import argparse
from concurrent.futures import ProcessPoolExecutor
from itertools import permutations
import json
from pathlib import Path
import random

from . import data, offline_options as op, offline_policy as policy, offline_collect as pc, waves as w

BASE = 1932000000
DEPTHS = (5, 6, 7)


def freeze(out):
    path = out / 'labels.json'
    labels = data.read(path, data.signature(Path(pc.__file__), Path(op.__file__)))['labels']
    result = dict(source=data.sha(path), model=policy.fit(labels))
    file = out / 'policy.json'
    if file.exists():
        if data.read(file) != json.loads(json.dumps(result)):
            raise ValueError('策略与训练标签不一致')
    else:
        data.write(file, result)
    print('CPU policy', data.sha(file), flush=True)


def deals(topic, index, right):
    """The same visible cards on both lanes and seats. Disjoint from label seeds."""
    seed = BASE + list(op.TOPICS).index(topic)*10000 + index*100
    head = list(w.HANDS[index])
    random.Random(seed).shuffle(head)
    for i, tail in enumerate(permutations(sorted(set(range(8))-set(head)))):
        yield op.wave(topic, right, head+list(tail), seed+int(right)*50+i)


def execute(case, action):
    """Only feed observations at the chosen branch points. Recheck each tap."""
    case.b.load(case.snapshot)
    taps = []
    observations = []
    while action is not None:
        for move in action.actions:
            pc.tap(case, move)
            taps.append(move)
        if action.observe_at is None:
            return dict(plan=taps, views=observations, loss=pc.damage(case),
                        cost=sum(w.COST[m[1]] for m in taps))
        view = pc.observe(case, pc.advance(case, action.observe_at))
        observations.append(view)
        action = action.resume(*view)
    raise RuntimeError(('手牌、预览或圣水不符', case.wave, taps, observations))


def run_deal(wave, model):
    cases = w.pair(wave, ())
    scores = []
    for case in cases:
        cache = {}
        entries = []
        for depth in DEPTHS:
            action = policy.respond(model, case.public, depth)
            route = repr(action)
            if route not in cache:
                cache[route] = execute(case, action)
            entries.append(cache[route])
        scores.append(entries)
    results = []
    for a, b in zip(*scores, strict=True):
        for key in ('plan', 'views', 'cost'):
            if a[key] != b[key]:
                raise RuntimeError(('换边决策不同', wave.seed, key))
        results.append(dict(a, loss=[a['loss'], b['loss']]))
    return dict(wave=wave, results=results)


def run_batch(task):
    topic, index, right, model = task
    rows = [run_deal(wave, {topic:model}) for wave in deals(topic, index, right)]
    return dict(topic=topic, index=index, right=right, rows=rows)


def filename(out, topic, index, right):
    return out / 'exam' / f'{topic}-{index:02d}-{int(right)}.json.gz'


def calculate(out, jobs, topics):
    path = out / 'policy.json'
    model = data.read(path)['model']
    signature = data.signature(Path(__file__), Path(pc.__file__), Path(op.__file__),
                               Path(policy.__file__), path)
    pending = [(topic, i, right, model[topic]) for topic in topics for i in range(70)
               for right in pc.SIDES if not filename(out, topic, i, right).exists()]
    print('paired test, remaining deals', len(pending)*24, flush=True)
    if pending:
        with ProcessPoolExecutor(jobs) as pool:
            for n, doc in enumerate(pool.map(run_batch, pending), 1):
                file = filename(out, doc['topic'], doc['index'], doc['right'])
                data.write(file, dict(doc, id=signature))
                if n % 10 == 0:
                    print(doc['topic'], n*24, '/', len(pending)*24, flush=True)
    for topic in topics:
        for i in range(70):
            for right in pc.SIDES:
                data.read(filename(out, topic, i, right), signature)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, default=pc.OUT)
    parser.add_argument('--jobs', type=int, default=4)
    parser.add_argument('--topics', nargs='+', choices=op.TOPICS, default=list(op.TOPICS))
    args = parser.parse_args()
    freeze(args.out)
    calculate(args.out, args.jobs, args.topics)


if __name__ == '__main__':
    main()
