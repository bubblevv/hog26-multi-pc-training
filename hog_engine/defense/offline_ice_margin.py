"""Choose responses across neighbouring arrivals, with a penalty for a single bad seat."""
from functools import lru_cache
from itertools import product
from pathlib import Path

from . import data, offline_ice_hog as ice, offline_ice_reserve as fit
from . import offline_next_wave as nxt, waves as w
from .offline_options import C,E,F,H,I,L,M,S
from .offline_review import check

OUT=fit.OUT/'margin'
BASE=1996000000
WINDOWS=((62,64,67,70),(89,92,95,98),(129,132,136,140),(182,187,190,194))
TASKS=tuple(product(ice.LANES,range(4),range(4)))
ORDER=(M,S,E,C,H,I,F,L)


def stamp():
    return data.signature(Path(__file__),Path(fit.__file__),Path(ice.__file__),
                          Path(nxt.__file__),Path(ice.lessons.__file__),fit.OUT/'policy.json')


def choices(x,i,k):
    if k<2:
        for t,u in ((21,26),(21,33),(22,26),(23,27),(24,31),(25,32),(27,35),
                    (31,36),(35,42),(36,60),(38,59),(39,65),(40,64),(37,61)):
            for a,b,c,d in ((3,4,3,8),(2,4,3,8),(4,4,3,8),(3,4,3,10),(3,8,3,4),
                            (2,4,3,9),(3,4,2,8),(4,4,3,9)):
                yield (t,S,a,b),(u,E,c,d)
        for t,u in product((21,23,27),(35,37,39)):
            yield (t,M,3,4),(u,S,3,8)
        for t,u in ((21,26),(21,33),(31,36),(36,60)):
            for v,a,b in ((45,1,7),(47,5,7),(51,3,4),(49,3,8),(56,1,6)):
                yield tuple(sorted(((t,S,3,4),(u,E,3,8),(v,I,a,b))))
    else:
        for t in (21,23,25,27,29,31,33,35,37,39):
            for c,x0,y in ((S,1,2),(S,2,3),(E,1,6),(E,2,6)):
                yield ((t,c,x0,y),)
        for t,u in ((21,26),(23,31),(31,43),(33,47),(34,39),(39,44),(34,60)):
            for a,b in ((0,2),(1,2),(2,2),(2,3),(1,6),(0,6)):
                yield (t,S,a,b),(u,E,1,6 if b<=3 else 2)
                yield (t,E,a,b),(u,S,1,6 if b<=3 else 2)
    for score,p in fit.model()[fit.key(x,i,k,0)]:
        if score[3] in (1,2,4,5):
            yield data.tuples(p)


@lru_cache(None)
def pool(task):
    return tuple(dict.fromkeys(choices(*task)))


def sample(task):
    x,i,k=task
    rows=[[] for p in pool(task)]
    for j,(dt,side) in enumerate(product(WINDOWS[i],ice.SIDES)):
        gap=(15,20,22,15)[j//2]
        d=ice.deal(BASE+TASKS.index(task)*100+j,ORDER,x,gap,side,6020)
        p=fit.first(nxt.public(w.pair(d,())))
        wave=nxt.append(d,nxt.BARRELS[k//2],side^bool(k%2),gap+dt)
        pair=w.pair(wave,p)
        v=nxt.public(pair)
        for raw,loss in zip(pool(task),rows,strict=True):
            if loss and max(loss)>600:
                continue
            q=fit.act(v,raw)
            if q is None:
                loss.append(10000)
                continue
            try:
                for c in pair:
                    c.b.load(c.snapshot)
                    for m in q:
                        ice.lessons.deploy(c,m)
                    loss.append(ice.lessons.pc.damage(c))
            except w.Rejected:
                loss.append(10000)
    return rows


def train(jobs=7):
    tag=stamp()
    table={}
    for task,rows in nxt.blocks(OUT/'train',TASKS,tag,sample,jobs):
        x,i,k=task
        scores=[]
        for p,loss in zip(pool(task),rows,strict=True):
            if len(loss)!=16 or max(loss)>600:
                continue
            failures=sum(max(loss[j:j+2])>0 for j in range(0,16,2))
            cost=nxt.cost(p)
            scores.append(((sum(loss)+max(loss)*4+failures*200,max(loss),failures,cost,len(p)),p))
        top=[]
        for cost in range(1,6):
            top.extend(sorted(r for r in scores if r[0][3]==cost)[:6])
        print(task,[(s,p) for s,p in sorted(top)[:1]],'cheap',next((s for s,p in sorted(top) if s[3]<3),None),flush=True)
        table['/'.join(map(str,task))]=[[list(s),[list(m) for m in p]] for s,p in sorted(top)]
    return nxt.freeze(OUT/'policy.json',tag,table)


@lru_cache(None)
def model():
    return data.read(OUT/'policy.json',stamp())['model']


def defend(v):
    fallback=fit.defend(v)
    if fallback is None:
        return None
    a,b,f=v.seen
    right=a[3]>8
    x=17-b[3] if right else b[3]
    kind,side=nxt.identify(f)
    k=nxt.BARRELS.index(kind)*2+int(side!=right)
    i=min(range(4),key=lambda n:abs(fit.DELAYS[n]-(f[0]-b[0])))
    slot='/'.join(map(str,(x,i,k)))
    ranked=model()[slot]
    if L in v.hand:
        # A single cheap card is only preferable if it covers every timing.
        for s,raw in ranked:
            if s[0] or s[3]!=1:
                break
            p=fit.act(v,raw)
            if p is not None:
                return p
        p=fit.act(v,((47,L,3 if k<2 else 2,4 if k<2 else 2),))
        if p is not None:
            return p
    for s,raw in ranked:
        p=fit.act(v,raw)
        if p is not None:
            return p
    return fallback


if __name__=='__main__':
    train()
