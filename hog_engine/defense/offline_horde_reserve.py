"""Fit cheaper or later fallback defences for sparse hands from adjacent lanes."""
from functools import lru_cache
from pathlib import Path

from . import data, offline_horde_spacing as spacing, offline_next_wave as nxt, waves as w
from .offline_review import check

prior, VIEWS, TASKS = spacing.prior, spacing.VIEWS, spacing.TASKS
OUT = spacing.OUT/'reserve'
MINIMUM = 5020


def stamp():
    return data.signature(Path(__file__), Path(spacing.__file__), Path(prior.__file__),
                          Path(prior.h.lessons.__file__), Path(prior.cycle.__file__),
                          spacing.OUT/'policy.json', prior.OUT/'policy.json')


def neighbours(x, y, v, original):
    if original:
        # Keep the pull. Wait to afford the second card after cycling.
        for dt in range(1, 30):
            yield original[:-1] + prior.shift(original[-1:], dt)
    for lane in sorted(prior.cycle.LANES, key=lambda u: abs(x-u)):
        if lane == x:
            continue
        for p in prior.candidates(v, lane, y):
            for dt in (0, *spacing.DELTAS, -15, 15):
                yield prior.cycle.translate(prior.shift(p, dt), y, False)


def train():
    table = {}
    for x, y in TASKS:
        loc = f'{x}/{y}'
        table[loc] = {}
        for hand, draw in VIEWS:
            k = spacing.key(hand, draw)
            v = w.Public(w.DELAY, w.DELAY, hand, draw, MINIMUM+w.DELAY*1000//56,
                         ((0, 'minion-horde', 'base', x, y),), (), (), ())
            p = spacing.defend(v)
            if p is not None:
                continue
            original = data.tuples(spacing.model()[loc][k])
            for q in neighbours(x, y, v, original):
                if not prior.base.legal(q, hand, draw) or not prior.h.lessons.available(v, q):
                    continue
                raw = prior.shift(q, -prior.cycle.timing(y))
                if prior.safe(x, y, raw):
                    table[loc][k] = [list(m) for m in q]
                    print(loc, k, q)
                    break
            check(k in table[loc], '没有可按时支付的候选')
    return nxt.freeze(OUT/'policy.json', stamp(), table)


@lru_cache(1)
def model():
    return data.read(OUT/'policy.json', stamp())['model']


def defend(v):
    p = spacing.defend(v)
    if p is not None:
        return p
    if (v.played or len(v.seen) != 1 or len(v.seen[0]) != 5 or v.tick != w.DELAY
            or type(v.mana) != int or not 0 <= v.mana <= 10000 or len(v.hand) != 4
            or any(type(c) != int or c not in range(8) for c in (*v.hand, v.next_card))
            or len(set((*v.hand, v.next_card))) != 5):
        return None
    t, key, form, u, y = v.seen[0]
    if type(u) != int or type(y) != int or (t, key, form) != (0, 'minion-horde', 'base'):
        return None
    x = min(u, 17-u)
    raw = model().get(f'{x}/{y}', {}).get(spacing.key(v.hand, v.next_card))
    if raw:
        q = prior.h.ice.action(data.tuples(raw), 0, u > 8)
        if prior.base.legal(q, v.hand, v.next_card) and prior.h.lessons.available(v, q):
            return q
    return None


if __name__ == '__main__':
    train()
