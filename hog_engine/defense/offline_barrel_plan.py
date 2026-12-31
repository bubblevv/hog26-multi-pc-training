"""Plan the Barrel response from public taps alone in a separate, fixed PC battle."""
from functools import lru_cache
from pathlib import Path

from . import data, offline_barrel_split as fit, offline_ice_margin as old
from . import offline_ice_hog as ice, offline_next_wave as nxt, waves as w
from .offline_options import C,E,F,H,I,L,M,S
from .offline_review import check

OUT = fit.OUT / 'plan'
BASE = 2006000000
first = old.fit.first


def stamp():
    return data.signature(Path(__file__),Path(fit.__file__),Path(old.__file__),
                          Path(old.fit.__file__),Path(nxt.__file__),Path(ice.lessons.__file__),
                          fit.OUT/'pool.json',old.OUT/'policy.json',old.fit.OUT/'policy.json')


@lru_cache(None)
def pool():
    return data.read(fit.OUT/'pool.json',fit.stamp())['model']


@lru_cache(None)
def tactics(x,i,k):
    choices = []
    for name in ('cycle','draw','held'):
        row = pool()[f'{x}/{i}/{k}/{name}']
        seen = set()
        for _,_,idx in row['rows']:
            p = fit.PLANS[idx]
            key = tuple((c,a,b) for t,c,a,b in p)
            if key not in seen:
                choices.append(p)
                seen.add(key)
            if len(seen)>=8:
                break
    for _,raw in old.model()[f'{x}/{i}/{k}']:
        choices.append(data.tuples(raw))
    for t in (21,23,26,29,33):
        for u in (35,39):
            choices.append(((t,M,3,4),(u,S,3,8)))
        for y in (4,8):
            choices.append(((t,M,3,y),))
    # Spend the next few ticks charging, not waiting for the next queue card.
    for t,u in ((21,26),(21,33),(23,27),(31,36),(36,39),(39,65)):
        for a,b in ((3,8),(2,8),(4,8),(3,10)):
            choices.append(((t,S,3,4),(u,E,a,b)))
    return tuple(dict.fromkeys(choices))


def allowed(v,p):
    if not p or not ice.lessons.available(v,p):
        return False
    return all(c in v.hand or (c==v.next_card and t>=p[0][0]+20) for t,c,a,b in p)


def options(v,baseline):
    a,b,f = v.seen
    x = 17-b[3] if a[3]>8 else b[3]
    kind,side = nxt.identify(f)
    k = int(side!=(a[3]>8))
    i = min(range(4),key=lambda n:abs(old.fit.DELAYS[n]-(f[0]-b[0])))
    if kind!='barrel' or i==3:
        return ()
    raw = list(tactics(x,i,k))
    if L in v.hand:
        raw = [((t,L,3,4),) for t in (39,41,43,45,49,51,53,55)]+raw
    replies = [old.fit.defend(v)]
    replies.extend(ice.action(p,f[0],side) for p in raw)
    return tuple(p for p in dict.fromkeys(replies) if p!=baseline and allowed(v,p))


@lru_cache(10)
def hypothetical(seen,opening,log):
    # Always use a fresh synthetic deal. No evaluation seed, hidden deck,
    # real snapshots, or future events can enter the planner. The Cannon was
    # already paid for. The extra mana here cannot authorize a tap in options().
    order = (S,M,E,C,L,I,F,H) if log else (S,M,E,C,I,L,F,H)
    return w.pair(w.Wave(BASE,order,10000,seen),opening)


@lru_cache(10000)
def predict(seen,opening,p):
    pair = hypothetical(seen,opening,any(k==L for t,k,x,y in p))
    result = fit.test(pair,p)
    return tuple(result) if result is not None else None


def decide(v,probe):
    current = old.defend(v)
    if current is None:
        return None
    if nxt.identify(v.seen[-1])[0]!='barrel':
        return current
    before = probe(current)
    check(before is not None,'原接桶动作在公开推演中无法执行')
    if not any(before):
        return current
    best = current
    def rank(p,loss):
        return max(loss),sum(loss),nxt.cost(p),len(p),int(p!=current)
    score = rank(current,before)
    for p in options(v,current):
        loss = probe(p)
        # No improvement on one seat may be paid for by a worse other seat.
        if loss is None or any(a>b for a,b in zip(loss,before,strict=True)):
            continue
        if rank(p,loss)<score:
            score,best = rank(p,loss),p
            if not any(loss):
                break
    return best


def defend(v):
    return decide(v,lambda p:predict(v.seen,v.played,p))


def trace(v):
    estimates = []
    def probe(p):
        result = predict(v.seen,v.played,p)
        estimates.append(result)
        return result
    return decide(v,probe),estimates


def verify(v,p,estimates):
    seq = iter(estimates)
    check(p==decide(v,lambda q:next(seq)) and list(seq)==[] and allowed(v,p),
          '推演回执不能重建决策')
    return True
