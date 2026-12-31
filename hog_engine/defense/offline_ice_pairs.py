"""Train cheap, two-front defenses after the Cannon. No future Barrel in the opener."""
from functools import lru_cache
from itertools import product
from pathlib import Path

from . import data, offline_ice_relay as relay, offline_ice_hog as ice
from . import offline_ice_support as fit, offline_next_wave as nxt, waves as w
from .offline_options import E,S
from .offline_review import check

BASE = 1989000000
OUT = relay.OUT/'pairs'
TIMES = (64,92,132,190)
TASKS = tuple(product(ice.LANES,range(4),range(4)))


def stamp():
    return data.signature(Path(__file__),Path(relay.__file__),Path(ice.__file__),
                          Path(fit.__file__),Path(nxt.__file__),fit.OUT/'policy.json')


def wave(task,side,gap,delay,seed):
    x,i,k = task
    d = relay.deal((x,side,18,3300,1))
    first = ice.deal(seed,d.blue,x,gap,side,3300)
    return nxt.append(first,nxt.BARRELS[k//2],side^bool(k%2),gap+delay)


def choices(k):
    # In relative coordinates the push is on the left, the Barrel may switch lanes.
    def tap(t,c,x,y):
        return t,c,17-x if k%2 else x,y
    if k<2:
        for st,sx,sy in product((21,27,34,40,46), (2,3,4), (4,5,6,7,8)):
            s = tap(st,S,sx,sy)
            yield s,
            for et,ex,ey in product((21,26,32,38,44,52), (3,), (4,6,8,10)):
                if et!=st:
                    yield tuple(sorted((s,tap(et,E,ex,ey))))
    else:
        for c,t,x,y in ((S,33,1,2),(S,37,1,2),(S,31,2,3),(S,39,2,3),
                        (E,27,1,6),(E,25,1,6),(E,29,1,6),(E,32,2,6)):
            main = tap(t,c,x,y)
            yield main,
            for dt,u,v in product((21,32,43,53),(3,5,7,8),(7,9,11,13)):
                if dt!=t:
                    yield tuple(sorted((main,(dt,S if c==E else E,u,v))))
    yield ()


@lru_cache(maxsize=None)
def plans(k):
    return tuple(dict.fromkeys(choices(k)))


def public_plan(v,raw):
    p = ice.action(raw,v.seen[-1][0],v.seen[0][3]>8)
    if fit.lessons.available(v,p):
        return p


def cases(task,j):
    side,gap = ((False,15),(True,15),(False,20),(True,20))[j]
    wave1 = wave(task,side,gap,TIMES[task[1]],BASE+TASKS.index(task)*10+j)
    v = nxt.public(w.pair(w.prefix(wave1,2),()))
    first = fit.respond(v)
    pair = w.pair(wave1,first)
    seen = nxt.public(pair)
    check(seen.seen==wave1.red and first==seen.played,'首波不符')
    return seen,pair


def sample(task):
    field = [cases(task,j) for j in range(4)]
    rows = []
    for p in plans(task[2]):
        scores = []
        for v,pair in field:
            q = public_plan(v,p)
            if q is None:
                break
            try:
                values = nxt.resolve(pair,q)
            except w.Rejected:
                break
            scores.extend(a['loss'] for a in values)
            if any(scores) and len(scores)==2:
                break
        rows.append(scores)
    return rows


def train(jobs=9):
    tag = stamp()
    table = {}
    for task,rows in nxt.blocks(OUT/'train',TASKS,tag,sample,jobs):
        pool = {}
        for p,loss in zip(plans(task[2]),rows,strict=True):
            if len(loss)==8:
                pool[p] = (sum(v>0 for v in loss),max(loss),sum(loss),nxt.cost(p))
        top = sorted(pool,key=lambda p:(pool[p],p))
        good = sum(v[0]==0 for v in pool.values())
        name = '/'.join(map(str,task))
        table[name] = dict(tested=len(rows),first=len(pool),safe=good,
                           choices=[[[list(m) for m in p],list(pool[p])] for p in top[:20]])
        print(name,len(pool),good,top[:1],flush=True)
    return nxt.freeze(OUT/'policy.json',tag,table)


if __name__=='__main__':
    train()
