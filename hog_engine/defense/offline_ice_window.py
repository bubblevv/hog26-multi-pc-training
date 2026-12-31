"""Cover the Goblin deployment window, including taps after the Barrel has landed."""
from itertools import product
from pathlib import Path

from . import data, offline_ice_split as split, offline_next_wave as nxt, waves as w
from .offline_options import E,S

OUT = split.OUT/'window'
SIZE = 144


def stamp():
    return data.signature(Path(__file__),Path(split.__file__),split.OUT/'pool.json')


def tactics():
    for x,y in ((3,8),(3,4),(2,4),(4,4),(2,8),(4,8),(3,9),(3,3),(3,6)):
        for u,z in ((3,4),(3,8),(1,7),(5,7),(1,6),(5,6),(3,6),(2,8),(4,8)):
            for t,j in product((21,30,36,39,41,44,48,52,56,59,62,65,69,73,76),
                               (21,26,32,40,46,50,54,58,60,62,64,66,68,70,72,74,76,78)):
                if t!=j and max(t,j)>43:
                    yield tuple(sorted(((t,S,x,y),(j,E,u,z))))


PLANS = tuple(tactics())
TASKS = tuple(product(split.FIELDS,range(0,len(PLANS),SIZE)))


def sample(task):
    (x,dt),i = task
    v,cases = split.field(x,dt)
    scores = []
    for raw in PLANS[i:i+SIZE]:
        p = split.ice.action(raw,v.seen[-1][0],False)
        try:
            scores.append(0 if not split.probe(cases[0],p) else 1+int(split.probe(cases[1],p)))
        except w.Rejected:
            scores.append(-1)
    return scores


def train(jobs=10):
    tag = stamp()
    keep = [set() for f in split.FIELDS]
    for (f,i),scores in nxt.blocks(OUT/'train',TASKS,tag,sample,jobs):
        for j,r in enumerate(scores,i):
            if r==2:
                keep[split.FIELDS.index(f)].add(j)
    print('tested',len(PLANS),'safe',list(map(len,keep)),'common',len(set.intersection(*keep)))
    for rows in keep:
        print([PLANS[i] for i in sorted(rows)[:5]])
    data.write(OUT/'pool.json',dict(id=tag,keep=[sorted(r) for r in keep]))


if __name__=='__main__':
    train()
