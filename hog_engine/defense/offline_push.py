"""Train same-lane Hog pressure against a visible Cannon on local RoyaleSim."""
from concurrent.futures import ProcessPoolExecutor
from itertools import product
from pathlib import Path

from . import data, offline_collect as pc, offline_options as op, waves as w
from .offline_options import E, H, I, S
from .offline_review import check

OUT = pc.OUT / 'push'
BASE = 1940000000
CELLS = tuple(product(range(6, 10), range(19, 25)))
FRONT = (H, S, E, I)
HIT = 507


def mirror(plan, right):
    return op.mirror(plan) if right else plan


def cue(cell, right):
    x, y = cell
    return (0, 'cannon', 'base', 17-x if right else x, y)


def candidates():
    """A matching naked Hog for every tested support placement."""
    for x, y in product(range(4), range(12, 15)):
        hog = (30, H, x, y)
        yield (hog,)
        for k, t, (u, v) in product((I, S, E), (21, 23, 24, 25, 27, 29),
                                    ((1, 12), (1, 13), (2, 12), (2, 13), (2, 14),
                                     (3, 12), (3, 13), (3, 14))):
            yield (t, k, u, v), hog


def play(case, plan):
    case.b.load(case.snapshot)
    for move in plan:
        pc.tap(case, move)


def summary(case, plan, right):
    play(case, plan)
    state = pc.advance(case, 235)
    hp = state['players'][case.foe]['tower_hp']
    gain = case.initial['players'][case.foe]['tower_hp'][1+right] - hp[1+right]
    alive = any(u[1] == case.foe and u[3] == w.e.keys()['cannon'] and u[7] > 0
                for u in state['entities'])
    return gain, alive


def train_batch(task):
    index, n, plans = task
    rows = []
    for right in pc.SIDES:
        seed = BASE + index*1000 + n*2 + int(right)
        wave = w.Wave(seed, w.deal(seed, FRONT), op.MANA, (cue(CELLS[index], right),))
        cases = w.pair(wave, ())
        results = []
        for raw in plans:
            try:
                results.append([summary(c, mirror(raw, right), right) for c in cases])
            except w.Rejected:
                results.append(None)
        rows.append(dict(wave=wave, scores=results))
    return dict(plans=plans, lanes=rows)


def tasks():
    plans = tuple(candidates())
    check(len(set(plans)) == len(plans), '重复动作')
    for i in range(len(CELLS)):
        for j in range(0, len(plans), 64):
            yield i, j//64, plans[j:j+64]


def labels(out, jobs=6):
    stamp = data.signature(Path(__file__), Path(pc.__file__), Path(op.__file__))
    batch = list(tasks())

    def path(t):
        return out / 'train' / f'{t[0]:02}-{t[1]:02}.json.gz'

    todo = [t for t in batch if not path(t).exists()]
    print('CPU pressure', len(batch), 'remaining', len(todo),
          'plans per Cannon', len(tuple(candidates())), flush=True)
    if todo:
        with ProcessPoolExecutor(jobs) as pool:
            for n, (t, result) in enumerate(zip(todo, pool.map(train_batch, todo), strict=True), 1):
                data.write(path(t), dict(id=stamp, **result))
                if n % 40 == 0:
                    print(n, '/', len(todo), flush=True)
    rows = [[] for _ in CELLS]
    for t in batch:
        i, n, plans = t
        doc = data.read(path(t), stamp)
        check(data.tuples(doc['plans']) == plans, '候选动作不一致')
        for right, lane in zip(pc.SIDES, doc['lanes'], strict=True):
            seed = BASE + i*1000 + n*2 + int(right)
            expected = w.Wave(seed, w.deal(seed, FRONT), op.MANA, (cue(CELLS[i], right),))
            check(data.tuples(lane['wave']) == expected, '进攻训练起手不符')
        for p, a, b in zip(plans, *(lane['scores'] for lane in doc['lanes']), strict=True):
            if a is None or b is None:
                continue
            check(len(a) == len(b) == 2 and all(type(v) is int and 0 <= v <= 4858 and
                  type(ok) is bool for v, ok in a+b), '缺少换边结果')
            rows[i].append((p, a+b))
    for cell, table in zip(CELLS, rows, strict=True):
        eligible = [p for p, scores in table if all(v >= HIT and ok for v, ok in scores)]
        print(cell, len(table), 'viable', len(eligible), 'naked', sum(len(p)==1 for p in eligible),
              'helpers', sorted({p[0][1] for p in eligible if len(p)==2}), flush=True)
    data.write(out / 'labels.json', dict(id=stamp, rows=rows))


if __name__ == '__main__':
    labels(OUT)
