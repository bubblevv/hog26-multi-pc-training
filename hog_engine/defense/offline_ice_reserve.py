"""Train the visible-hand Barrel reply after a committed single Cannon, on CPU only."""
from collections import defaultdict
from functools import lru_cache
from itertools import product
from pathlib import Path

from . import data, offline_ice_split as split, offline_ice_relay as relay
from . import offline_ice_hog as ice, offline_lessons as lessons, offline_next_wave as nxt, waves as w
from .offline_options import C,E,F,H,I,L,M,S
from .offline_review import check

OUT = split.OUT/'reserve'
BASE = 1992000000
# One queue for each distinct available follow-up. Cards behind the preview
# never enter the action generator.
ORDERS = ((S,E,M,C,H,I,F,L),(S,E,M,C,I,F,L,H),(S,E,M,C,L,F,I,H))
DELAYS = split.TRAINS
TASKS = tuple(product(ice.LANES,range(4),range(4),range(3)))


def stamp():
    return data.signature(Path(__file__),*(Path(m.__file__) for m in
                          (split,relay,ice,lessons,nxt,split.screen)),split.screen.OUT/'scores.json')


def first(v):
    if (not isinstance(v.mana,int) or not 0<=v.mana<=10000 or
            set(v.hand)!={C,E,S,M} or len(v.hand)!=4 or v.next_card not in (H,I,L,F)
            or v.played or len(v.seen)!=2 or v.tick!=v.seen[1][0]+w.DELAY):
        return None
    a,b=v.seen
    side=a[3]>8
    x=17-b[3] if side else b[3]
    if (a!=(0,'ice-golem','base',14 if side else 3,17) or x not in ice.LANES
            or b[1:3]!=('hog-rider','base') or not 14<=b[0]<=22 or b[4]!=17):
        return None
    p=ice.action((split.cannon(x),),b[0],side)
    if lessons.available(v,p):
        return p


def training(task,side,gap,mana=6020):
    x,i,k,j=task
    seed=BASE+TASKS.index(task)*100+gap*2+side
    d=ice.deal(seed,ORDERS[j],x,gap,side,mana)
    p=first(nxt.public(w.pair(d,())))
    wave=nxt.append(d,nxt.BARRELS[k//2],side^bool(k%2),gap+DELAYS[i])
    cases=w.pair(wave,p)
    return nxt.public(cases),cases


def arrangements(k,j):
    if k<2:
        for t in (21,23,25,31,36,39,42):
            for x,y in ((3,4),(2,4),(4,4),(3,8)):
                s=(t,S,x,y)
                yield s,
                for u,z in ((26,8),(33,8),(26,10),(39,8),(60,4),(65,4)):
                    if t!=u:
                        yield tuple(sorted((s,(u,E,3,z))))
        if j!=2:
            # Hold the front or back Goblins with a Golem, including a
            # just-drawn Golem after a cycle card.
            for t,y in product((21,29,36,39),(4,8)):
                for u in (21,30,38,43,49,54,58,62,69,75):
                    if u!=t and (j or u>=t+20):
                        for c in (S,E):
                            yield tuple(sorted(((t,c,3,y),(u,I,3,12-y))))
            for t in (21,30,39):
                for x,y in ((3,8),(3,4),(1,7),(5,7),(3,9)):
                    m=(t,M,x,y)
                    yield m,
                    for u,a,b in ((21,3,4),(26,3,4),(38,3,8),(39,3,4),(35,3,8)):
                        if t!=u:
                            yield tuple(sorted((m,(u,S,a,b))))
            for t,u,x in ((21,26,3),(30,36,3),(39,44,3),(26,35,2)):
                for a,b in ((1,7),(5,7),(3,8),(3,4)):
                    for z in (45,54,62):
                        yield ((t,S,x,4),(u,E,3,8),(z,I,a,b))
    else:
        for t in (21,24,27,30,33,36,39):
            for c,x,y in ((E,1,6),(S,1,2),(S,2,3),(E,2,6)):
                yield ((t,c,x,y),)
        for t,u in ((21,26),(28,33),(31,43),(33,47),(39,44),(34,60)):
            for x,y in ((1,2),(2,3),(0,2),(1,6)):
                yield (t,S,x,y),(u,E,1,8-y if x!=2 else 6)
                yield (t,E,x,y),(u,S,1,8-y if x!=2 else 6)
    if j==2:
        for t in (39,43,47,51,55):
            yield ((t,L,3 if k<2 else 2,4 if k<2 else 2),)
    elif j==1:
        for t in (21,28,31):
            for c in (E,S):
                for u in (49,53,55):
                    yield (t,c,14,3),(u,F,3 if k<2 else 1,6 if k<2 else 4)


@lru_cache(None)
def pool(k,j):
    return tuple(dict.fromkeys(arrangements(k,j)))


def act(v,p):
    move=ice.action(p,v.seen[-1][0],v.seen[-1][3]>8)
    if lessons.available(v,move):
        return move


def test(pair,move):
    try:
        return [r['loss'] for r in nxt.resolve(pair,move)]
    except w.Rejected:
        return None


def sample(task):
    x,i,k,j=task
    fields=[training(task,side,gap) for gap,side in product((15,20),ice.SIDES)]
    rows=[]
    for raw in pool(k,j):
        result=[]
        for n,(v,pair) in enumerate(fields):
            p=act(v,raw)
            if p is None:
                break
            scores=test(pair,p)
            if scores is None:
                break
            result.extend(scores)
            if n==0 and max(scores)>400:
                break
        rows.append(result)
    return rows


def rank(raw,loss):
    return (sum(a>0 for a in loss),max(loss),sum(loss),nxt.cost(raw),len(raw),raw)


def key(x,i,k,j):
    return '/'.join(map(str,(x,i,k,j)))


def train(jobs=10):
    tag=stamp()
    model={}
    for task,rows in nxt.blocks(OUT/'train',TASKS,tag,sample,jobs):
        x,i,k,j=task
        best=defaultdict(list)
        for raw,loss in zip(pool(k,j),rows,strict=True):
            if len(loss)==8:
                best[nxt.cost(raw)].append(rank(raw,loss))
        # Keep the least damage for each spending level, plus variants with
        # other deployment times for cases that are a fraction short.
        choices=[]
        for cost,items in best.items():
            for *score,p in sorted(items)[:12]:
                choices.append((score,p))
        check(choices,'缺少候选')
        top=sorted(choices)
        model[key(*task)]=[[s,[list(m) for m in p]] for s,p in top]
        if j==0:
            print(task,[(cost,min(items)[:3]) for cost,items in sorted(best.items())],flush=True)
    return nxt.freeze(OUT/'policy.json',tag,model)


@lru_cache(None)
def model():
    return data.read(OUT/'policy.json',stamp())['model']


def defend(v):
    if (len(v.seen)!=3 or len(v.played)!=1 or len(v.hand)!=4 or
            len(set((*v.hand,v.next_card)))!=5 or
            any(type(c)!=int or c not in range(8) for c in (*v.hand,v.next_card)) or
            type(v.mana)!=int or not 0<=v.mana<=10000):
        return None
    a,b,f=v.seen
    side=a[3]>8
    x=17-b[3] if side else b[3]
    target=nxt.identify(f)
    if (a!=(0,'ice-golem','base',14 if side else 3,17) or x not in ice.LANES
            or b[1:3]!=('hog-rider','base') or not 14<=b[0]<=22 or b[4]!=17
            or v.played!=ice.action((split.cannon(x),),b[0],side)
            or v.tick!=f[0]+w.DELAY or not target or target[0] not in nxt.BARRELS
            or not 60<=f[0]-b[0]<=200 or not {E,M,S}.issubset(v.hand)):
        return None
    k=nxt.BARRELS.index(target[0])*2+int(side!=target[1])
    i=min(range(4),key=lambda n:abs(DELAYS[n]-(f[0]-b[0])))
    j=2 if L in v.hand else int(I in v.hand)
    for score,raw in model()[key(x,i,k,j)]:
        p=act(v,raw)
        if p is not None:
            return p
    return relay.replies.defend(v)


if __name__=='__main__':
    train()
