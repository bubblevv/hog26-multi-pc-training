"""PC training for a centre Barrel while the Princess Towers are still busy.

Coordinates are relative to the Barrel lane. Learn on synthetic hands first,
then check payments, the draw delay and both seats on the actual deal.
"""
from functools import lru_cache
from itertools import product
from pathlib import Path

from . import data, offline_barrel_support as base, offline_next_wave as nxt, waves as w
from .offline_options import C, E, F, H, I, L, M, S
from .offline_review import check

ice, edge = base.ice, base.edge
OUT = base.OUT/'rim'
BASE = 2016100000
TIMES = (64, 92, 132)
FIELDS = tuple(product(ice.LANES, TIMES, (0, 1)))
first = base.first


def stamp():
    return data.signature(Path(__file__), Path(ice.__file__), Path(ice.lessons.__file__),
                          Path(base.__file__), Path(edge.__file__), Path(nxt.__file__),
                          base.OUT/'test'/'verified.json')


def layouts():
    # Cover the rear first. Start the roll further forward when the money
    # for a just-drawn Log arrives after the Goblins have already appeared.
    for t, u, y in product((21, 26, 32), (53, 61, 68, 71, 73, 75, 77, 79), (4, 5, 6)):
        yield ((t, S, 3, 4), (u, L, 3, y))
    for t in (51, 58, 65, 70, 73):
        yield ((t, F, 3, 6),)
    for t, u in product((21, 23, 27, 32, 36, 39), (41, 45, 49, 52, 55, 57, 59, 61, 64, 69, 73)):
        for a, b in ((3, 8), (1, 7), (5, 7), (2, 8), (4, 8), (1, 6), (5, 6)):
            yield ((t, S, 3, 4), (u, I, a, b))
        for a, b in ((3, 8), (3, 9), (2, 8), (4, 8)):
            yield ((t, S, a, b), (u, I, 3, 4))
    # Try the sides and the longer approach to the outer Goblin. Avoid
    # jumping early onto the first wave and missing the drop entirely.
    for t, u in product((21, 22, 23, 24, 26, 28, 33, 36, 39), (22, 24, 26, 29, 32, 37, 40, 43, 48, 55, 60)):
        if t == u:
            continue
        for x, y in ((0, 7), (0, 8), (0, 9), (1, 6), (1, 7), (1, 8), (1, 9), (1, 10),
                     (2, 8), (2, 9), (2, 10), (2, 11), (3, 10), (3, 11), (4, 8), (5, 7)):
            yield tuple(sorted(((t, S, 3, 4), (u, E, x, y))))
    # Freeze the Hog first to release the tower. Use the Ice Golem to
    # occupy the front and keep the rear Skeletons alive for another swing.
    for t, u, z in product((21, 25, 32), (26, 35, 43, 52), (47, 54, 60, 65, 71, 75)):
        if z <= u:
            continue
        for a, b, r, s in ((1, 7, 5, 7), (5, 7, 1, 7), (2, 8, 5, 7), (3, 8, 1, 7), (3, 10, 3, 8)):
            yield tuple(sorted(((t, S, 3, 4), (u, E, a, b), (z, I, r, s))))


PLANS = tuple(sorted(set(layouts()), key=lambda p: (nxt.cost(p), p)))


@lru_cache(8)
def field(task, special):
    x, dt, k = task
    gap = 15
    order = (S, E, C, M, special) + tuple(i for i in (I, H, L, F) if i != special)
    d = ice.deal(BASE+FIELDS.index(task)*10+special, order, x, gap, False, 10000)
    opening = edge.opening(edge.CANNONS[x][0], gap, False)
    wave = nxt.append(d, 'barrel', bool(k), gap+dt)
    return w.pair(wave, opening)


def sample(task):
    rows = []
    for j, raw in enumerate(PLANS):
        special = next((c for _, c, _, _ in raw if c in (L, F)), I)
        pair = field(task, special)
        p = ice.action(raw, 15+task[1], bool(task[2]))
        loss = tuple(edge.fast(c, p) for c in pair)
        if None not in loss:
            rows.append((j, *loss))
    return rows


def key(task):
    return '/'.join(map(str, task))


def family(p):
    if any(k == L for _, k, _, _ in p):
        return 'draw-log'
    return str(nxt.cost(p)) if len(p) > 1 else 'fireball'


def train(jobs=3):
    tag = stamp()
    table = {}
    for task, rows in nxt.blocks(OUT/'train', FIELDS, tag, sample, jobs):
        best = {}
        for j, a, b in rows:
            p = PLANS[j]
            name = family(p)
            # Preserve several affordable windows, including the latest
            # two ticks of the delayed Log. Keep held and drawn Golems apart.
            shape = (name, p[-1][0], p[-1][1:], p[-1][0]-p[0][0] >= 20)
            rank = (max(a, b), a+b, j)
            if shape not in best or rank < best[shape]:
                best[shape] = rank
        choices = {}
        for name in ('2', '3', '4', 'draw-log', 'fireball'):
            ranked = sorted(v for shape, v in best.items() if shape[0] == name)
            check(ranked, '缺少塔边训练分支')
            choices[name] = [list(z) for z in ranked[:32]]
        table[key(task)] = choices
        print(key(task), {k: v[0][:2] for k, v in choices.items()}, flush=True)
    return nxt.freeze(OUT/'policy.json', tag, table)


if __name__ == '__main__':
    train()
