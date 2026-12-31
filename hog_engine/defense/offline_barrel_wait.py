"""Wait for the third elixir before dropping Cannon, or split two low-cost defenders."""
from functools import lru_cache
from itertools import product
from pathlib import Path

from . import data, offline_barrel_pairs as old, offline_next_wave as nxt, waves as w
from .offline_options import C, E, F, H, I, L, M, S
from .offline_review import check

base, ls = old.base, old.ls
OUT = old.OUT/'wait'
BASE = 2020800000
# Two-cost pulls that do not depend on the clock of any test game.
DUOS = ((S, E), (E, S), (E, I), (I, E), (S, I), (I, S), (E, L), (S, L),
        (C, I), (I, C), (M, E), (E, M), (C, E), (E, C))


def stamp():
    return data.signature(Path(__file__), Path(base.__file__), Path(old.__file__),
                          Path(ls.__file__), Path(nxt.__file__), base.OUT/'policy.json', old.OUT/'policy.json')


def candidates(cell, a, b):
    x, y = cell
    if b == L:
        for t, u in ((21, 58), (24, 62), (30, 65), (33, 70)):
            yield ((t, a, 3, 4), (u, L, x, max(0, y-2)))
        return
    front = ((3,8), (2,8), (4,8), (1,7), (5,7), (3,9), (1,6), (5,6))
    rear = ((3,4), (2,4), (4,4), (3,3))
    cells = list(old.points(cell)) + [((3,4), u) for u in front] + [(u, (3,4)) for u in front]
    if cell == (3,6):
        cells.extend(product(front, rear))
        cells.extend(product(rear, front))
    for (t, u), (p, q) in product(((21, 56), (28, 58), (33, 55), (25, 63), (38, 60),
                                    (21, 65), (22, 43), (24, 51), (21, 35), (34, 39)),
                                   dict.fromkeys(cells)):
        yield (t, a, *p), (u, b, *q)


def cannon(cell, cases):
    x, y = cell
    points = ((x,y), (3, 4 if y < 6 else 8), (x,max(1,y-1)), (x,y+1), (1,6), (5,6),
              (3,4), (3,8), (1,7), (5,7), (5,5), (1,5), (max(0,x-1),y), (min(7,x+1),y))
    best = None
    count = 0
    for t, (u, v) in product((57, 55, 60, 63, 66, 70, 74), dict.fromkeys(points)):
        plan = ((t,C,u,v),)
        count += 1
        results = []
        for side, pair in enumerate(cases):
            p = base.push.mirror(plan, side)
            scores = [base.fast(c,p[0]) for c in pair]
            if None in scores:
                break
            results.extend(scores)
        if len(results) < 4:
            continue
        score = (*old.risks(results), abs(t-57), plan, results)
        if not best or score < best:
            best = score
            if score[0] == 0:
                break
    check(best, '没有有效炮位')
    plan, expected = best[-2:]
    # Compare against full settlement to catch death effects or delayed hits.
    actual = [(o['princess'], o['king']) for s, g in enumerate(cases)
              for o in nxt.resolve(g, base.push.mirror(plan, s))]
    check(actual == expected, '加农炮分席回执不符')
    return count, plan, actual


def train_one(cell):
    i = base.CELLS.index(cell)
    def boards(k, order, mana):
        return [w.pair(base.deal(BASE+i*100+k*2+s, order, mana, cell, s), ()) for s in old.SIDE]

    field = boards(0, (C,M,F,H,L,S,I,E), 2020)
    count, single, hp = cannon(cell, field)
    plans = []
    opts = old.proposals(cell, False)
    solved = {p[0][1] for _, loss, _, _, _, _, _, p in opts if len(p) == 1 and loss == 0}
    if len(solved) < 5:
        for k,(a,b) in enumerate(DUOS, 1):
            if a in solved or b in solved and b != L:
                continue
            order = (a,b,H,*sorted(set(range(8))-{a,b,H}))
            cases = boards(k, order, 5020 if w.COST[a]+w.COST[b] > 3 else 2020)
            # When a card would be the preview, it must be reachable with a single tap.
            best = None
            for p in candidates(cell, a, b):
                v = cases[0][0].public
                if not ls.available(v, p):
                    continue
                count += 1
                if old.simulate(cases, p):
                    best = p
                    break
            if best:
                plans.append(best)
    return dict(checked=count, cannon=single, hp=hp, pairs=plans)


def train(jobs=2):
    tag = stamp()
    pool = {}
    for cell, r in nxt.blocks(OUT/'train', base.CELLS, tag, train_one, jobs):
        pool[base.key(cell)] = r
    nxt.freeze(OUT/'policy.json', tag, pool)
    print('tested', sum(d['checked'] for d in pool.values()), 'clean cannon',
          sum(not old.risks(d['hp'])[0] for d in pool.values()), 'clean pairs',
          sum(len(d['pairs']) for d in pool.values()))


@lru_cache(1)
def model():
    return data.read(OUT/'policy.json', stamp())['model']


@lru_cache(None)
def options(cell, activate):
    r = model()[base.key(cell)]
    choices = list(old.proposals(cell, activate))
    p = data.tuples(r['cannon'])
    choices.append((1, *old.risks(r['hp']), 3, 1, 0, 0, p))
    for plan in r['pairs']:
        p = data.tuples(plan)
        choices.append((1, 0, 0, nxt.cost(p), 2, 0, int(p[1][1] == L), p))
    return tuple(sorted(choices))


def respond(v, activate=False):
    info = base.identify(v)
    if not info or any(type(i) is not int or i not in range(8) for i in (*v.hand, v.next_card)):
        return None
    cell, side = info
    for *_, p in options(cell, activate):
        if len(p) == 2 and p[1][1] == v.next_card and p[1][0] < p[0][0]+20:
            continue
        if ls.available(v,p):
            return base.push.mirror(p, side)
    return ()


if __name__ == '__main__':
    train()
