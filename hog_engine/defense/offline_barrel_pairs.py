"""Fill one-card coverage gaps and discount King activations which happen without a tap."""
from functools import lru_cache
from itertools import product, permutations
from pathlib import Path

from . import data, offline_barrel_map as base, offline_next_wave as nxt, waves as w
from .offline_options import C, E, F, H, I, L, M, S
from .offline_review import check

OUT = base.OUT/'pairs'
BASE = 2020100000
ls = base.ls
SIDE = (False, True)


def stamp():
    return data.signature(Path(__file__), Path(base.__file__), base.OUT/'policy.json', Path(ls.__file__),
                          Path(nxt.__file__), Path(base.push.__file__))


def points(cell):
    x, y = cell
    yield (3, 4), (3, 8)
    yield (3, 8), (3, 4)
    yield (x, y), (3, 4)
    yield (3, 4), (1, 7)
    yield (3, 4), (5, 7)
    yield (1, 7), (5, 7)
    yield (5, 7), (1, 7)
    yield (5, 5), (1, 7)
    yield (1, 5), (5, 7)
    yield (2, 8), (4, 4)
    yield (4, 8), (2, 4)
    yield (3, 4), (0, 7)


def lines(cell, a, b):
    if b == L:
        for t, u in ((21, 46), (23, 55), (31, 59), (22, 66)):
            yield (t, a, 3, 4), (u, b, cell[0], cell[1]-2)
        return
    if b == F:
        for t, u in ((21, 46), (23, 53), (27, 58)):
            yield (t, a, 3, 4), (u, b, *cell)
        return
    for (t, u), (p, q) in product(((21, 46), (21, 55), (26, 48), (32, 56), (36, 60),
                                    (21, 41), (21, 60), (24, 32), (31, 38), (38, 42)), points(cell)):
        yield (t, a, *p), (u, b, *q)


def risks(scores):
    a = [p+k for p, k in scores]
    return max(a), sum(a)


def simulate(cases, plan):
    results = []
    try:
        for side, pair in enumerate(cases):
            p = base.push.mirror(plan, side)
            for c in pair:
                c.b.load(c.snapshot)
                for m in p:
                    ls.deploy(c, m)
                if ls.pc.damage(c):
                    return False
    except w.Rejected:
        return False
    return True


def cover(cell):
    idx = base.CELLS.index(cell)
    def pair(order, n):
        return [w.pair(base.deal(BASE+1000*idx+2*n+s, order, 8200, cell, s), ()) for s in SIDE]
    control = [o for field in pair(base.ORDERS[0], 0) for o in nxt.resolve(field, ())]
    # A natural activation is useful to know about, but is never a learned pull.
    natural = any(o['king'] for o in control)
    singles = base.model()[base.key(cell)]
    good = {r['move'][1] for r in singles if not r['open'] and not risks(r['hp'])[0]}
    choices = []
    count = 0
    if len(good) < 5 or not good.intersection((S, E)):
        for n, (a,b) in enumerate(permutations((S,E,I,C,M,L,F), 2), 1):
            if a in (L,F) or a in good or w.COST[a]+w.COST[b] > 5:
                continue
            order = (a,b,H,*sorted(set(range(8))-{a,b,H}))
            cases = pair(order, n)
            best = {}
            for plan in lines(cell, a, b):
                drawn = plan[1][0] >= plan[0][0]+20
                if drawn in best:
                    continue
                count += 1
                if simulate(cases, plan):
                    best[drawn] = plan
                    if drawn:
                        break
            if best:
                plan = best.get(True) or best[False]
                details = [o for s, g in enumerate(cases) for o in nxt.resolve(g, base.push.mirror(plan, s))]
                check(len(details) == 4 and not any(o['loss'] for o in details), '连招复核不符')
                choices.append(plan)
    return dict(natural=natural, control=control, tried=count, pairs=choices)


def train(jobs=2):
    tag = stamp()
    model = {}
    for cell, doc in nxt.blocks(OUT/'train', base.CELLS, tag, cover, jobs):
        model[base.key(cell)] = doc
    nxt.freeze(OUT/'policy.json', tag, model)
    print('natural', sum(r['natural'] for r in model.values()), 'tried', sum(r['tried'] for r in model.values()),
          'pairs', sum(len(r['pairs']) for r in model.values()))


@lru_cache(1)
def model():
    return data.read(OUT/'policy.json', stamp())['model']


@lru_cache(16384)
def proposals(cell, activate):
    row = model()[base.key(cell)]
    pool = []
    for r in base.model()[base.key(cell)]:
        if r['open'] and (not activate or row['natural']):
            continue
        plan = (tuple(r['move']),)
        pool.append((int(not r['open']), *risks(r['hp']), nxt.cost(plan), 1,
                     -r['margin'], int(plan[0][1] == L), plan))
    for p in row['pairs']:
        plan = data.tuples(p)
        pool.append((1, 0, 0, nxt.cost(plan), 2, 0, 0, plan))
    return tuple(sorted(pool))


def respond(v, activate=False):
    info = base.identify(v)
    if not info or any(type(i) is not int or i not in range(8) for i in (*v.hand, v.next_card)):
        return None
    cell, side = info
    for *_, p in proposals(cell, activate):
        # Only the fifth card is visible. Allow a conservative draw window for two taps.
        if len(p) == 2 and p[1][1] == v.next_card and p[1][0] < p[0][0]+20:
            continue
        if ls.available(v, p):
            return base.push.mirror(p, side)
    return ()


if __name__ == '__main__':
    train()
