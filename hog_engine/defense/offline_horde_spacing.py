"""PC only. Fit relative delays for successive distractions against deep Minion Hordes."""
from functools import lru_cache
from itertools import product
from pathlib import Path

from . import data, offline_horde_stable as prior, offline_next_wave as nxt, waves as w
from .offline_review import check

OUT = prior.OUT / 'spacing'
VIEWS = prior.base.base.VIEWS
TASKS = tuple(product(prior.cycle.LANES, range(17, 31)))
# Synthetic precomputation is independent of the tested opening order, seed,
# mana, mirror and outcomes. Check both mirrors and both seats in prior.safe.
DELTAS = (1, -1, 2, -2, 3, -3, 4, -4, 6, -6, 8, -8, 10, -10, 13, -13, 16, -16, 20, -20)


def stamp():
    return data.signature(Path(__file__), Path(prior.__file__), Path(prior.base.__file__),
                          Path(prior.cycle.__file__), Path(prior.h.__file__), Path(nxt.__file__),
                          Path(prior.h.lessons.__file__), prior.OUT/'policy.json',
                          prior.base.OUT/'policy.json', prior.cycle.OUT/'policy.json')


def key(hand, draw):
    return ''.join(map(str, sorted(hand))) + '/' + str(draw)


def changes(plans):
    # Shifting the entire defence keeps the same gap. Vary the gap first,
    # then move one of the units a tile to change its approach.
    for dx, dy in ((0, 0), (1, 0), (-1, 0), (0, 1), (0, -1)):
        for dt in ((0,) if dx or dy else ()) + DELTAS:
            for p in plans:
                for i in reversed(range(len(p))):
                    t, card, x, y = p[i]
                    yield p[:i] + ((t+dt, card, x+dx, y+dy),) + p[i+1:]


def fit(x, y, hand, draw):
    # The simulator is used only on synthetic boards with a fixed seed.
    # Admission at actual elixir is checked again in defend().
    v = w.Public(w.DELAY, w.DELAY, hand, draw, 10000,
                 ((0, 'minion-horde', 'base', x, y),), (), (), ())
    original = prior.defend(v)
    if original is not None:
        return original, 0
    pool = tuple(prior.candidates(v, x, y))
    count = 0
    for raw in changes(pool):
        if not prior.base.legal(raw, hand, draw):
            continue
        p = prior.cycle.translate(raw, y, False)
        if not prior.h.lessons.available(v, p):
            continue
        count += 1
        if prior.safe(x, y, raw):
            return p, count
    return None, count


def sample(task):
    x, y = task
    return {key(hand, draw): fit(x, y, hand, draw) for hand, draw in VIEWS}


def train(jobs=4):
    table = {}
    tag = stamp()
    for (x, y), rows in nxt.blocks(OUT/'train', TASKS, tag, sample, jobs):
        check(len(rows) == len(VIEWS), '缺少起手')
        table[f'{x}/{y}'] = {k: p for k, (p, count) in rows.items()}
        changed = sum(n > 0 for _, n in rows.values())
        missing = [k for k, (p, _) in rows.items() if not p]
        if changed or missing:
            print(x, y, 'searched', changed, 'missing', missing, flush=True)
    return nxt.freeze(OUT/'policy.json', tag, table)


@lru_cache(1)
def model():
    return data.read(OUT/'policy.json', stamp())['model']


def defend(v):
    if (v.played or len(v.seen) != 1 or v.tick != w.DELAY or len(v.seen[0]) != 5
            or type(v.mana) != int or not 0 <= v.mana <= 10000 or len(v.hand) != 4
            or any(type(k) != int or k not in range(8) for k in (*v.hand, v.next_card))
            or len(set((*v.hand, v.next_card))) != 5):
        return None
    t, troop, form, u, y = v.seen[0]
    if type(u) != int or type(y) != int or (t, troop, form) != (0, 'minion-horde', 'base'):
        return None
    x = min(u, 17-u)
    if (x, y) not in TASKS:
        return None
    raw = model()[f'{x}/{y}'][key(v.hand, v.next_card)]
    if raw:
        p = prior.h.ice.action(data.tuples(raw), 0, u > 8)
        if prior.base.legal(p, v.hand, v.next_card) and prior.h.lessons.available(v, p):
            return p
    return None


if __name__ == '__main__':
    train()
