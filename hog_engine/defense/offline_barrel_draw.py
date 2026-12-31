"""Spend a preview Log only after the Skeletons have brought it into hand."""
from functools import lru_cache
from pathlib import Path

from . import data, offline_barrel_rim as fit, offline_next_wave as nxt, waves as w
from .offline_options import C, E, F, H, I, L, M, S
from .offline_review import check

prev, ice = fit.base, fit.ice
first = prev.first
OUT = fit.OUT/'draw'
BASE = 2016200000


def stamp():
    return data.signature(Path(__file__), Path(fit.__file__), Path(prev.__file__),
                          Path(prev.old.__file__), Path(fit.edge.__file__), Path(nxt.__file__),
                          Path(ice.lessons.__file__), fit.OUT/'policy.json', prev.OUT/'test'/'verified.json')


@lru_cache(1)
def model():
    return data.read(fit.OUT/'policy.json', fit.stamp())['model']


@lru_cache(None)
def pool(x, band, other):
    table = model()[fit.key((x, band, other))]
    plans = []
    for name, top in table.items():
        count = 0
        for a, b, j in top:
            p = fit.PLANS[j]
            if name == 'draw-log':
                if not a:
                    plans.append(p)
                continue
            if count >= (8 if a else 12):
                break
            plans.append(p)
            count += 1
    # If the last elixir is still charging, put a body on the unsupported
    # front corner after the first two cards engage. No second preview.
    for u, a, b, c in ((43, 3, 8, 1), (26, 5, 7, 1), (35, 2, 8, 5), (52, 1, 7, 5)):
        for z in (76, 79, 82):
            plans.append(((21, S, 3, 4), (u, E, a, b), (z, I, c, 7)))
    return tuple(sorted(dict.fromkeys(plans), key=nxt.cost))


def candidates(v):
    a, b, f = v.seen
    side = a[3] > 8
    x = 17-b[3] if side else b[3]
    other = int(side != (f[3] > 8))
    band = min(fit.TIMES, key=lambda t: abs(t-(f[0]-b[0])))
    for raw in pool(x, band, other):
        p = ice.action(raw, f[0], f[3] > 8)
        if prev.old.allowed(v, p):
            yield p


@lru_cache(8)
def fireball_field(seen, opening):
    return w.pair(w.Wave(BASE, (C, S, E, M, F, H, I, L), 10000, seen), opening)


@lru_cache(8192)
def predict(seen, opening, p):
    if not any(k == F for _, k, _, _ in p):
        return prev.predict(seen, opening, p)
    result = tuple(fit.edge.fast(c, p) for c in fireball_field(seen, opening))
    return None if None in result else result


def choose(v, original, probe):
    if not original or nxt.identify(v.seen[-1])[0] != 'barrel':
        return original
    before = probe(original)
    check(before is not None, '旧动作不能推演')
    if not any(before):
        return original

    def rank(hp, p):
        return max(hp), sum(hp), nxt.cost(p), len(p)

    best, score = original, rank(before, original)
    for p in candidates(v):
        if p == original:
            continue
        hp = probe(p)
        if hp is None or any(a > b for a, b in zip(hp, before, strict=True)):
            continue
        if rank(hp, p) < score:
            best, score = p, rank(hp, p)
            if not any(hp):
                break
    return best


def trace(v, original):
    forecasts = []

    def probe(p):
        loss = predict(v.seen, v.played, p)
        forecasts.append(loss)
        return loss

    return choose(v, original, probe), forecasts


def defend(v):
    return trace(v, prev.defend(v))[0]
