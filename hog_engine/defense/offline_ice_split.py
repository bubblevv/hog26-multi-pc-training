"""Where can two cycle cards cover all three Goblins while both towers are busy?"""
from functools import lru_cache
from itertools import product
from pathlib import Path

from . import data, offline_ice_screen as screen, offline_ice_hog as ice
from . import offline_next_wave as nxt, waves as w
from .offline_options import C, E, S
from .offline_review import check

OUT = screen.OUT/'split'
BASE = 1991000000
TRAINS = (64,92,132,190)
SIZE = 192


def stamp():
    return data.signature(Path(__file__),Path(screen.__file__),Path(ice.__file__),
                          Path(nxt.__file__),Path(ice.lessons.__file__),screen.OUT/'scores.json')


def cannon(x):
    return (35 if x==1 else 25,C,8,9)


def tactics():
    for t,x,y in product((21,25,30,34,38,41), range(2,5), (4,5,6,7,8)):
        s = t,S,x,y
        yield (s,)
        for u,a,b in product((21,26,31,35,39,43,48),range(1,6),(4,5,6,7,8,9)):
            if u!=t:
                yield tuple(sorted((s,(u,E,a,b))))
    for t,x,y in product((21,26,31,35,39,43),range(1,6),(4,5,6,7,8,9)):
        yield ((t,E,x,y),)


PLANS = tuple(tactics())
# Mine placements on the earliest same-lane Barrel and a later one while
# the towers focus on the Golem. Rank on other times in a separate stage.
FIELDS = ((1,64),(3,92))
TASKS = tuple(product(FIELDS,range(0,len(PLANS),SIZE)))


def probe(c,plan):
    # Stop on a leaked hit as early as possible. Surviving lines must still
    # pass a full two-seat settlement, including any death damage.
    c.b.load(c.snapshot)
    for m in plan:
        ice.lessons.deploy(c,m)
    c.b.step([],c.now+90-(plan[-1][0]+1))
    s = c.state()
    if sum(s['players'][c.seat]['tower_hp'])!=w.e.HP:
        return False
    return ice.lessons.pc.damage(c)==0


@lru_cache(None)
def field(x,dt):
    return screen.field(x,cannon(x),dt,0,False,15,BASE+FIELDS.index((x,dt)))


def sample(task):
    (x,dt),i = task
    v,cases = field(x,dt)
    rows = []
    for raw in PLANS[i:i+SIZE]:
        p = ice.action(raw,v.seen[-1][0],False)
        check(ice.lessons.available(v,p),'训练起手费用不足')
        try:
            if not probe(cases[0],p):
                rows.append(0)
            else:
                rows.append(1+int(probe(cases[1],p)))
        except w.Rejected:
            rows.append(-1)
    return rows


def train(jobs=10):
    tag = stamp()
    keep = [set() for f in FIELDS]
    for (f,i),scores in nxt.blocks(OUT/'train',TASKS,tag,sample,jobs):
        for j,r in enumerate(scores,i):
            if r==2:
                keep[FIELDS.index(f)].add(j)
    print('tested',len(PLANS),'safe',list(map(len,keep)),'common',len(set.intersection(*keep)))
    for rows in keep:
        print([PLANS[i] for i in sorted(rows)[:5]])
    data.write(OUT/'pool.json',dict(id=tag,keep=[sorted(r) for r in keep]))


if __name__=='__main__':
    train()
