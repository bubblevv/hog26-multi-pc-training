"""Learn reactions to displaced Barrels. Only the public drop, hand and mana are inputs."""
from functools import lru_cache
from itertools import product
from pathlib import Path

from . import data, offline_lessons as ls, offline_next_wave as nxt, offline_push as push, waves as w
from .offline_options import C, E, F, H, I, L, M, S
from .offline_review import check

OUT = ls.OUT/'barrel-map'
BASE = 2020000000
CELLS = tuple(product(range(7), (2, 3, 1, 4, 8, 9, 10, 11, 5, 6, 7)))
ORDERS = ((S, E, I, L, H, M, F, C), (C, M, F, H, I, S, L, E))
TASKS = tuple((cell, b) for b in range(2) for cell in CELLS)


def stamp():
    return data.signature(Path(__file__), Path(ls.__file__), Path(nxt.__file__), Path(push.__file__))


def deal(seed, order, mana, cell, side):
    x, y = cell
    return w.Wave(seed, order, mana, ((0, 'goblin-barrel', 'base', 17-x if side else x, y),))


def singles(cell, card):
    x, y = cell
    # Split out off-centre drops: deep ones can be pulled inward, short ones
    # can be intercepted on the way to the tower. Keep a direct drop as control.
    if card == L:
        for t, u, v in product((38, 45, 52, 59), {x, 3}, {max(0, y-2), max(0, y-1)}):
            yield t, L, u, v
        return
    if card == F:
        for t, u, v in product((40, 47, 54, 61), {x, 3}, {y, max(1, y-1)}):
            yield t, F, u, v
        return
    points = {(x, y), (x, max(1, y-1)), (x, y+1), (3, 4 if y < 6 else 8),
              (max(0, x-1), y), (min(7, x+1), y)}
    if y <= 4:
        points.update(((4, 2), (5, 2), (6, 2), (5, 3), (6, 3), (6, 1), (5, 1)))
    if card in (C, M):
        points.update(((5, 6), (5, 7), (5, 5), (1, 6), (3, 4), (3, 8)))
    for t, (u, v) in product((23, 30, 36, 40, 44, 49, 54, 60), sorted(points)):
        yield t, card, u, v


def fast(c, move):
    t, k, x, y = move
    c.b.load(c.snapshot)
    if t > c.now:
        c.b.step([], t-c.now)
    cmd = (c.seat, c.public.hand.index(k), *w.e.S.L.centre(x, y, c.seat))
    r, = c.b.step([cmd], 215-t)
    if tuple(r[:3]) != (w.e.keys()[w.ORDER[k]], 0, w.START+t):
        return None
    state = c.state()
    while w.threats(state, c.foe):
        check(state['tick'] < w.START+1600, '飞桶未清场')
        c.b.step([], 50)
        state = c.state()
    hp, full = (s['players'][c.seat]['tower_hp'] for s in (state, c.initial))
    return sum(full[1:])-sum(hp[1:]), full[0]-hp[0]


def train(task):
    cell, b = task
    pair = w.pair(deal(BASE+TASKS.index(task), ORDERS[b], 7200, cell, False), ())
    rows = {}
    for card in ORDERS[b][:4]:
        if card == H:
            continue
        tried = {}
        def test(m):
            if m not in tried:
                scores = tuple(fast(c, m) for c in pair)
                tried[m] = None if None in scores else scores
            return tried[m]
        for m in sorted(set(singles(cell, card))):
            test(m)
        keep = []
        for activate in (False, True):
            def rank(scores):
                if not scores or activate and not all(k > 0 and not p for p, k in scores):
                    return (99999, 99999)
                loss = [p+k for p, k in scores]
                return max(loss), sum(loss)
            pool = sorted((rank(v), abs(m[0]-40), m) for m, v in tried.items() if v)
            if not pool or pool[0][0][0] == 99999:
                continue
            top = []
            for score, _, m in pool[:6]:
                if score != pool[0][0]:
                    continue
                robust = sum(rank(test((m[0]+dt, *m[1:]))) <= score for dt in (-2, -1, 1, 2))
                top.append((-robust, abs(m[0]-40), m))
            margin, _, m = min(top)
            hp = test(m)
            # Include the mirrored lane before publishing any label.
            keep.append(dict(open=activate, move=m, hp=hp, margin=-margin))
        rows[card] = dict(tried=len(tried), choices=keep)
    return rows


def key(cell):
    return '%d/%d' % cell


def run(jobs=2):
    tag = stamp()
    model = {}
    total = 0
    for (cell, b), rows in nxt.blocks(OUT/'train', TASKS, tag, train, jobs):
        cases = [w.pair(deal(BASE+1000+TASKS.index((cell, b))*2+side,
                             ORDERS[b], 7200, cell, side), ()) for side in (False, True)]
        keep = model.setdefault(key(cell), [])
        for k, r in rows.items():
            total += r['tried']
            for row in r['choices']:
                m = tuple(row['move'])
                check(m[1] == int(k), '训练错牌')
                plans = [push.mirror((m,), side) for side in (False, True)]
                rr = [o for pair, plan in zip(cases, plans, strict=True) for o in nxt.resolve(pair, plan)]
                hp = [[o['princess'], o['king']] for o in rr]
                check(hp[:2] == row['hp'], '快算与实打不同')
                if row['open'] and not all(not p and h > 0 for p, h in hp):
                    continue
                keep.append(dict(row, hp=hp))
    nxt.freeze(OUT/'policy.json', tag, model)
    print('total', total, 'cells', len(model), 'activation', sum(any(r['open'] for r in a)
          for a in model.values()), flush=True)


@lru_cache(1)
def model():
    return data.read(OUT/'policy.json', stamp())['model']


def identify(v):
    if (v.played or len(v.seen) != 1 or v.seen[0][:3] != (0, 'goblin-barrel', 'base')
            or v.tick != w.DELAY or v.ready != w.DELAY or len(v.hand) != 4
            or type(v.mana) is not int or not 0 <= v.mana <= 10000
            or len(set((*v.hand, v.next_card))) != 5):
        return None
    x, y = v.seen[0][3:]
    cell = (min(x, 17-x), y)
    return (cell, x > 8) if cell in CELLS else None


def respond(v, activate=False):
    info = identify(v)
    if not info:
        return None
    cell, side = info
    pool = []
    for r in model()[key(cell)]:
        if r['open'] and not activate:
            continue
        p = push.mirror((tuple(r['move']),), side)
        if not ls.available(v, p):
            continue
        losses = [a+b for a, b in r['hp']]
        pool.append((int(activate and not r['open']), max(losses), sum(losses), nxt.cost(p),
                     -r['margin'], int(p[0][1] == L), p))
    return min(pool)[-1] if pool else ()


if __name__ == '__main__':
    run()
