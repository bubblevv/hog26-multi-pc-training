"""Train low-cost Hog and barrel replies when Cannon or Log was spent on air."""
from collections import Counter
from functools import lru_cache
from itertools import product
from pathlib import Path

from . import data, offline_collect as pc, offline_next_wave as nxt, offline_options as op, waves as w
from .offline_options import C, E, S, L, M, F
from .offline_review import check

OUT = pc.OUT/'lessons'/'cover'/'budget'
BASE = 1961000000


def candidates(key):
    yield from nxt.options()[key]
    if key=='hog':
        for k,b in ((E,L),(S,L),(E,F),(S,F),(E,C),(S,C),(L,C),(E,S),(S,E)):
            for t,x,y in product((21,25,31,38),(2,3,4),(9,11,13)):
                for last in (max(t+6,34),t+18,t+30,t+44):
                    if b==C:
                        if last>48:
                            continue
                        u,v=6,10
                    else:
                        u,v=3,{L:7,F:10,E:9,S:11}[b]
                    yield ((t,k,x,y),(last,b,u,v))
                    if b in (S,E):
                        yield ((t,k,x,y),(last,b,u,v),(last+14,L,3,7))
        for t,x,y,late in product((21,24,29),(2,3,4),(8,9,10,11),(35,43,53,61)):
            yield ((t,E,x,y),(late,L,3,5),(late+12,F,3,9))
    if key in nxt.BARRELS:
        x,y=(3,6) if key=='barrel' else (1,4)
        for k in (E,S):
            for t in (21,29,36,40):
                yield ((t,k,14,3),(49,L,x if x==3 else 2,y-2))
                yield ((t,k,14,3),(53,F,x,y))
            for t,u,v,lag in product((21,28,34,39),(x-1,x,x+1),(y-2,y+2),(5,12,20,26)):
                yield ((t,k,u,v),(t+lag,S if k==E else E,x,2*y-v))


def stamp():
    return data.signature(Path(__file__),Path(pc.__file__),Path(op.__file__),Path(nxt.__file__),nxt.LABELS)


@lru_cache(maxsize=1)
def tasks():
    jobs = []
    for key in ('hog',*nxt.BARRELS):
        groups = {}
        for plan in dict.fromkeys(candidates(key)):
            cards = tuple(sorted(m[1] for m in plan))
            if M in cards:
                continue
            groups.setdefault(cards,[]).append(plan)
        for cards,plans in sorted(groups.items()):
            for n in range(0,len(plans),64):
                jobs.append((len(jobs),key,cards,tuple(plans[n:n+64])))
    return tuple(jobs)


def train(task):
    n,key,cards,plans = task
    head = (*cards,*(k for k in range(8) if k not in cards))
    seed = BASE+n*2
    pairs = [w.pair(op.wave(key,side,head,seed+side),()) for side in pc.SIDES]
    rows = []
    for plan in plans:
        try:
            loss = [pc.play(c,op.mirror(plan) if side else plan)
                    for side in pc.SIDES for c in pairs[side]]
        except w.Rejected:
            loss = None
        rows.append(loss)
    return rows


def fit(jobs=6):
    tag = stamp()
    table = {}
    count = Counter()
    for (_,key,cards,plans),rows in nxt.blocks(OUT/'train',tasks(),tag,train,jobs):
        out = table.setdefault(key,{})
        for p,loss in zip(plans,rows,strict=True):
            count['total'] += 1
            if loss is not None and len(loss)==4 and not any(loss):
                count['clean'] += 1
                out[p] = 1
    model = {}
    for key,valid in table.items():
        def rank(p):
            # Count adjacent successful timings, disfavor spending another
            # defense card and break ties near the stable opening timing.
            neighbours = sum((*p[:i],(t+d,k,x,y),*p[i+1:]) in valid
                             for i,(t,k,x,y) in enumerate(p) for d in range(-8,9) if d)
            target = 49 if key in nxt.BARRELS else 25
            return (nxt.cost(p),len(p),-neighbours,abs(p[0][0]-target),p)
        model[key] = [[list(m) for m in p] for p in sorted(valid,key=rank)]
        print(key,Counter(tuple(m[1] for m in p) for p in valid),flush=True)
    print(count,flush=True)
    return nxt.freeze(OUT/'policy.json',tag,model)


if __name__=='__main__':
    fit()
