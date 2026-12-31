"""Public rollouts for the two front Goblins and the rear Goblin. PC only."""
from functools import lru_cache
from pathlib import Path

from . import data, offline_barrel_cover as fit, offline_next_wave as nxt
from .offline_options import E, I, L, M, S
from .offline_review import check

old, edge, ice = fit.old, fit.edge, fit.ice
OUT = fit.OUT/'support'
first = old.first


def stamp():
    return data.signature(Path(__file__),Path(fit.__file__),Path(edge.__file__),Path(old.__file__),
                          Path(nxt.__file__),Path(ice.lessons.__file__),
                          fit.OUT/'policy.json',edge.OUT/'policy.json',old.OUT/'test'/'verified.json')


@lru_cache(1)
def front():
    return data.read(edge.OUT/'policy.json',edge.stamp())['model']


@lru_cache(96)
def responses(x,i,k,gap,side):
    options = []
    # Keep the original Cannon. Never choose a building after seeing a Barrel.
    loc = '/'.join(map(str,(x,*edge.CANNONS[x][0])))
    indices = front()[loc]['best'][2*i+k]
    options.extend(edge.PLANS[j] for j in indices)
    for n in sorted(fit.GAPS,key=lambda a:abs(gap-a)):
        for a,b,j in fit.model()[fit.key(x,i,k,n,side)]:
            options.append(fit.PLANS[j])
    # Transfer other tower-side patterns independently of their Hog lane.
    for z in ice.LANES:
        for c in edge.CANNONS[z]:
            idx = front()['/'.join(map(str,(z,*c)))]['best'][2*i+k]
            options.extend(edge.PLANS[j] for j in idx[:3])
    for t in (21,22,23,24,25):
        for u in (26,32,37,40,46):
            options.append(((t,S,3,4),(u,E,2,8)))
    return tuple(sorted(dict.fromkeys(options),key=nxt.cost))


def choose(v, baseline, probe):
    if not baseline or nxt.identify(v.seen[-1])[0] != 'barrel':
        return baseline
    before = probe(baseline)
    check(before is not None, '基线推演动作无效')
    if not any(before):
        return baseline
    a,b,f = v.seen
    side = a[3]>8
    x = 17-b[3] if side else b[3]
    k = int(side!=(f[3]>8))
    i = min(range(4),key=lambda n:abs(fit.TRAIN[n]-(f[0]-b[0])))

    def rank(p, hp):
        return max(hp),sum(hp),nxt.cost(p),len(p)
    best, score = baseline, rank(baseline,before)
    for raw in responses(x,i,k,b[0],side):
        p = ice.action(raw,f[0],f[3]>8)
        if p==baseline or not old.allowed(v,p):
            continue
        loss = probe(p)
        if loss is None or any(a>b for a,b in zip(loss,before,strict=True)):
            continue
        if rank(p,loss)<score:
            score,best = rank(p,loss),p
            if not any(loss):
                break
    return best


@lru_cache(24000)
def predict(seen,opening,p):
    # The hypothetical hand is held constant. Real affordability and card
    # return delay are enforced above, even if a synthetic card is in hand.
    pair = old.hypothetical(seen,opening,any(m[1]==L for m in p))
    result = tuple(edge.fast(c,p) for c in pair)
    return None if None in result else result


def trace(v):
    original, initial = old.trace(v)
    probes = []
    def probe(q):
        result = predict(v.seen,v.played,q)
        probes.append(result)
        return result
    p = choose(v, original, probe)
    return p, original, initial, probes


def defend(v):
    return trace(v)[0]
