"""Separate the Hog and the off-centre Barrel, and wait for exact Log payment."""
from pathlib import Path

from . import data, offline_barrel_draw as prev, offline_next_wave as nxt
from .offline_options import E, F, I, L, S

OUT = prev.OUT/'split'
first = prev.first
ice = prev.ice


def stamp():
    return data.signature(Path(__file__), Path(prev.__file__), Path(prev.fit.__file__),
                          Path(prev.prev.__file__), Path(nxt.__file__), Path(ice.lessons.__file__),
                          prev.OUT/'checked'/'verified.json', prev.fit.OUT/'policy.json')


def timing(v, cost):
    """First conservative affordable tick relative to seeing the enemy card."""
    return v.tick-v.seen[-1][0] + max(0, ((1000*cost-v.mana)*56+999)//1000)


def ideas(v, offset):
    t = timing(v, 3)
    if offset:
        # Arm the Skeletons at the landing site, but release the Spirit
        # upstream to stop the Hog, even if the Goblins are already gone.
        for u in (23, 24, 27, 30, 35, 38):
            yield ((u, S, 0, 2),)
            yield ((u, E, 1, 6),)
        for u in (42, 53, 61, 32):
            for b in (10, 12):
                yield ((21, S, 0, 2), (u, E, 3, b))
        return
    if v.next_card == L or L in v.hand:
        # Do not round to a coarse timing window when one tick matters.
        for u in range(max(52, t), min(80, max(52, t)+3)):
            for x, y, z in ((3, 4, 6), (3, 8, 4), (3, 4, 5), (3, 4, 4)):
                yield ((21, S, x, y), (u, L, 3, z))
    for t0, u in ((21, 60), (21, 59), (21, 61), (22, 60), (23, 60), (21, 58), (21, 62)):
        for x, y in ((0, 7), (0, 6), (1, 6), (1, 7), (5, 7)):
            yield ((t0, S, 3, 4), (u, E, x, y))
    if I in v.hand or I == v.next_card:
        for u in range(max(t, 41), min(81, max(t, 41)+3)):
            for x, y in ((1, 6), (1, 7), (5, 7)):
                yield ((21, S, 3, 4), (u, I, x, y))
        for u in range(max(65, timing(v, 4)), min(86, max(65, timing(v, 4))+3)):
            for a, b, x in ((3, 8, 1), (1, 7, 5), (5, 7, 1)):
                yield ((21, S, 3, 4), (43, E, a, b), (u, I, x, 7))
    if F in v.hand and 50 <= timing(v, 4) <= 75:
        yield ((timing(v, 4), F, 3, 6),)


def candidates(v):
    f = v.seen[-1]
    kind, right = nxt.identify(f)
    plans = sorted(dict.fromkeys(ideas(v, kind == 'offset')), key=nxt.cost)
    for raw in plans:
        p = ice.action(raw, f[0], right)
        if prev.prev.old.allowed(v, p):
            yield p


def choose(v, baseline, probe):
    if not baseline:
        return baseline
    eligible = prev.prev.old.allowed
    before = probe(baseline) if eligible(v, baseline) else None
    if before is not None and not any(before):
        return baseline

    def rank(hp, p):
        return max(hp), sum(hp), nxt.cost(p), len(p)

    best = baseline if before is not None else None
    top = before
    for p in candidates(v):
        if p == baseline:
            continue
        hp = probe(p)
        if hp is None or (before is not None and any(a > b for a, b in zip(hp, before, strict=True))):
            continue
        if best is None or rank(hp, p) < rank(top, best):
            best, top = p, hp
            if not any(hp):
                break
    return best


def trace(v, baseline):
    forecasts = []

    def probe(p):
        result = prev.predict(v.seen, v.played, p)
        forecasts.append(result)
        return result

    return choose(v, baseline, probe), forecasts


def defend(v):
    return trace(v, prev.defend(v))[0]
