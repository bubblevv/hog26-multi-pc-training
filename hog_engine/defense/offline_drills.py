"""Additional public-information candidates for the PC guide course, trained on deals 0 and 1."""
from concurrent.futures import ProcessPoolExecutor
from itertools import product
from pathlib import Path

from . import data, offline_collect as pc, offline_lessons as lessons
from . import offline_mastery as practice, offline_options as op, waves as w
from .offline_options import C, E, F, H, I, L, M, S
from .offline_review import check

OUT = lessons.OUT / 'drills'


def candidates(key):
    if key == 'no-cannon':
        for t, x, y, dt in product(range(21, 46, 3), (3, 4, 5), (10, 11, 12), (1, 4, 8)):
            yield ((t, S, x, y), (t+dt, I, x, y-1))
            yield ((t, S, x, y), (t+dt, E, 3, 9))
            yield ((t, M, x, y), (t+dt, E, 3, 10))
    if key == 'lava':
        for t, x, y, a in product(range(135, 297, 20), (1, 3, 5, 7), (8, 11, 14), range(250, 431, 12)):
            if a > t:
                yield ((21, H, 16, 14), (t, M, x, y), (a, E, 3, 12))
    if key == 'finish':
        # No resetting HP. The knight needs to be met at the bridge,
        # hundreds of ticks after the initial Hog and not at its deployment.
        for t, x, y in product(range(1370, 1501, 5), (10, 11, 12, 13, 14), (9, 11, 13)):
            yield ((1161, H, 1, 14), (t, S, x, y))
            yield ((1161, H, 1, 14), (t, S, x, y), (t+10, E, 14, 10))
            yield ((1161, H, 1, 14), (t, E, 14, 10), (t+10, S, x, y))
    if key == 'kite-loon':
        for k, x, y in product((C, E, I, H, F), range(1, 9), range(8, 16)):
            first = (134, k, x, y)
            yield (first, (160, H if k != H else I, 1, 14))
    if key in ('drill', 'drill-back'):
        for t, x, y, dt in product((24, 36, 47, 54, 62, 73), (2, 3, 4), (7, 8, 9, 10), (15, 28, 44, 60)):
            yield ((t, S, x, y), (t+dt, E, 3, 9))
            yield ((t, S, x, y), (t+dt, L, 3, 4))
    if key.startswith('push-') and key not in ('push-edge', 'push-tech'):
        for x, y in product((0, 1, 2), range(8, 16)):
            hog = (44, H, x, y)
            yield (hog,)
            for k, u, dt in product((E, S), range(0, 4), (1, 5, 9, 13, 17, 21)):
                yield ((44-dt, k, u, y), hog)
                yield ((44-dt, k, u, min(14, y+2)), hog)
        for t, u, v, x, y in product((22, 25, 28, 31), range(1, 4), range(1, 4), (0, 1), (12, 13, 14)):
            yield ((21, S, u, 13), (t, E, v, 13), (32, H, x, y))
            yield ((21, E, u, 13), (t, S, v, 13), (32, H, x, y))


def batch(task):
    i, side, _, plans = task
    topic = lessons.book()[i]
    cases = [c for j in (0, 1) for c in w.pair(*lessons.start(i, side, j))]
    controls = [lessons.simulate(c, (), topic.mode, side) for c in cases]
    survivors = []
    tested = invalid = 0
    for p in plans:
        p = op.mirror(p) if side else p
        if not all(practice.legal(c.public, p) for c in cases):
            continue
        tested += 1
        scores = []
        try:
            for c, control in zip(cases, controls, strict=True):
                r = lessons.simulate(c, p, topic.mode, side)
                if not lessons.success(topic.mode, [r], [control]):
                    break
                scores.append(r)
        except w.Rejected:
            invalid += 1
        if len(scores) == 4:
            survivors.append((p, scores))
    return dict(tested=tested, invalid=invalid, controls=controls, solved=survivors)


def tasks():
    for i, topic in enumerate(lessons.book()):
        plans = tuple(dict.fromkeys(candidates(topic.key)))
        for n in range(0, len(plans), 128):
            for side in pc.SIDES:
                yield i, side, n//128, plans[n:n+128]


def stamp():
    return data.signature(Path(__file__), Path(lessons.__file__), Path(practice.__file__),
                          Path(op.__file__), practice.OUT/'policy.json')


def fit(out=OUT, jobs=6):
    token = stamp()
    def dest(task):
        i, side, n, _ = task
        return out/'train'/f'{i:02}-{int(side)}-{n:03}.json.gz'
    todo = [t for t in tasks() if not dest(t).exists()]
    print('PC screening', len(todo), 'batches', sum(len(t[-1]) for t in todo), 'plans',flush=True)
    if todo:
        with ProcessPoolExecutor(jobs) as pool:
            for t, r in zip(todo, pool.map(batch, todo), strict=True):
                data.write(dest(t), dict(id=token, **r))
                if r['solved']:
                    print(t[:3], len(r['solved']), flush=True)
    model = data.read(practice.OUT/'policy.json')['model']
    summary = {}
    for i, side, n, plans in tasks():
        d = data.read(dest((i, side, n, plans)),token)
        info = summary.setdefault((i, side), dict(tested=0, invalid=0, solved=[],control=d['controls']))
        check(info['control'] == d['controls'], '对照变化')
        for k in ('tested','invalid','solved'):
            info[k] += d[k]
    table = []
    for (i,side), info in summary.items():
        topic = lessons.book()[i]
        rows = info.pop('solved')
        rows.sort(key=lambda row: lessons.rank(topic.mode, *row, info['control']))
        row = data.read(lessons.OUT/'train'/f'{i:02}-{int(side)}-0.json.gz',lessons.stamp())
        view = data.public(row)
        branch = model[lessons.history(view)]
        prior = practice.choose(model,view)
        if rows:
            new = [[[t-view.tick,k,x,y] for t,k,x,y in p] for p,_ in rows]
            branch[:0] = [p for p in new if p not in branch]
        best = practice.choose(model,view)
        print(topic.key,side,info['tested'],len(rows),best,flush=True)
        table.append(dict(key=topic.key,side=side,prior=prior,best=best,passed=len(rows),**info))
    path = out/'policy.json'
    if path.exists():
        check(data.read(path,token)['model']==model, '策略重建失败')
    else:
        data.write(path,dict(id=token,model=model))
    data.write(out/'summary.json',table)
    return model


if __name__=='__main__':
    fit()
