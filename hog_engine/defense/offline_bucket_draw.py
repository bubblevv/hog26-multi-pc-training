"""Defend a centered Barrel with Skeletons in preview after both spells."""
from collections import Counter
from itertools import product
from pathlib import Path

from . import data, offline_collect as pc, offline_escort_exam as prev
from . import offline_next_wave as nxt, offline_options as op, waves as w
from .offline_options import E,S,I,C,M
from .offline_review import check

OUT = prev.OUT/'guard'
BASE = 1978000000


def stamp():
    return data.signature(Path(__file__),*(Path(m.__file__) for m in (pc,prev,nxt,op)),
                          prev.attack.OUT/'policy.json',prev.OUT/'verified.json')


def candidates():
    for k,x,y,at in product((E,I),range(2,5),(3,4,7,8,9),(21,26,31,36,41)):
        for u,z in ((3,4),(3,5),(3,7),(3,8),(2,6),(4,6),(3,6)):
            for dt in (2,6,11,16,22):
                yield ((at,k,x,y),(at+dt,S,u,z))


def sample(task):
    index,plans = task
    order = (I,C,E,M,S,0,6,7)
    cases = [w.pair(op.wave('barrel',side,order,BASE+index*2+side),()) for side in pc.SIDES]
    scores = []
    for p in plans:
        try:
            scores.append([pc.play(c,op.mirror(p) if s else p) for s in pc.SIDES for c in cases[s]])
        except w.Rejected:
            scores.append(None)
    return scores


def train(jobs=6):
    plans = tuple(candidates())
    tasks = [(i//64,plans[i:i+64]) for i in range(0,len(plans),64)]
    clean = set()
    for (i,group),rows in nxt.blocks(OUT/'train',tasks,stamp(),sample,jobs):
        for p,hp in zip(group,rows,strict=True):
            if hp is not None and len(hp)==4 and not any(hp):
                clean.add(p)
    def rank(p):
        adjacent = sum(tuple((t+(dt if i==j else 0),k,x,y) for i,(t,k,x,y) in enumerate(p)) in clean
                       for dt in range(-10,11) if dt for j in range(2))
        return nxt.cost(p),-adjacent,abs(p[0][0]-26),p
    print('two-seat defense',len(clean),'/',len(plans),Counter(p[0][1] for p in clean),
          sorted(clean,key=rank)[:3],flush=True)
    return nxt.freeze(OUT/'policy.json',stamp(),{'plans':[[list(m) for m in p] for p in sorted(clean,key=rank)]})


if __name__=='__main__':
    train()
