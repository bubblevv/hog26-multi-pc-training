"""Rank stable Horde deployments. Plan from public coordinates and a canonical, independent deal."""
from functools import lru_cache
from itertools import product
from pathlib import Path

from . import data, offline_horde_cannon as base, offline_next_wave as nxt, waves as w
from .offline_options import C,E,F,H,I,L,M,S
from .offline_review import check

h,cycle = base.h,base.base.cycle
OUT = base.OUT/'margin'
BASE = 2008000000
# 17..23 are development rows. Deeper placements only enter the public
# planner when observed. No validation deal or hidden cards are consulted.
DEPTHS = tuple(range(17,24))
TASKS = tuple(product(cycle.LANES,DEPTHS))
VERSION = 'horde-visible-1'


def stamp():
    return data.signature(Path(__file__),Path(base.__file__),Path(base.base.__file__),
                          Path(h.__file__),Path(cycle.__file__),Path(nxt.__file__),
                          Path(h.lessons.__file__),base.OUT/'policy.json')


@lru_cache(None)
def pool(x):
    plans = list(map(data.tuples,base.model()[str(x)]))
    for k in (2,3):
        plans.extend(map(data.tuples,cycle.model()[f'{x}/{k}']['top']))
    return tuple(dict.fromkeys(plans))


@lru_cache(12)
def board(x,y,side,used):
    # All actions come from a synthetic opening hand, never an exam snapshot.
    order = tuple(dict.fromkeys((*used,*base.ORDER)))
    check(len(used)<=4 and len(order)==8,'练习手牌错误')
    return w.pair(h.wave(BASE,order,side,x,y,10000),())


def shift(raw,dt):
    return tuple((t+dt,c,a,b) for t,c,a,b in raw)


@lru_cache(10000)
def safe(x,y,raw):
    cards = tuple(sorted({m[1] for m in raw}))
    for side in h.ice.SIDES:
        p = cycle.translate(raw,y,side)
        if p[0][0]<w.DELAY:
            return False
        for c in board(x,y,side,cards):
            try:
                c.b.load(c.snapshot)
                for m in p:
                    h.lessons.deploy(c,m)
                if h.lessons.pc.damage(c):
                    return False
            except w.Rejected:
                return False
    return True


def sample(task):
    x,y = task
    rows = []
    for raw in pool(x):
        if not safe(x,y,raw):
            rows.append([False]*3)
        else:
            rows.append([True,safe(x,y,shift(raw,1)),safe(x,y,shift(raw,-1))])
    return rows


def run(jobs=5):
    scores = {x:[[0,0] for _ in pool(x)] for x in cycle.LANES}
    for (x,y),rows in nxt.blocks(OUT/'parts',TASKS,stamp(),sample,jobs):
        for (ok,late,early),r in zip(rows,scores[x],strict=True):
            r[0] += ok
            r[1] += late+early
    table = {}
    for x,totals in scores.items():
        def rank(row):
            p,(passes,margin) = row
            return (int(passes<len(DEPTHS)),nxt.cost(p),-passes,-margin,
                    int(any(m[1]==F for m in p)),len(p),p)
        table[str(x)] = [[list(score),[list(m) for m in p]]
                         for p,score in sorted(zip(pool(x),totals,strict=True),key=rank)]
        print(x,'safe',sum(r[0]==len(DEPTHS) for r in totals),'of',len(totals),flush=True)
    return nxt.freeze(OUT/'policy.json',stamp(),table)


@lru_cache(1)
def model():
    return data.read(OUT/'policy.json',stamp())['model']


def candidates(v,x,y):
    for score,raw in model()[str(x)]:
        if base.legal(raw,v.hand,v.next_card):
            p = data.tuples(raw)
            if h.lessons.available(v,cycle.translate(p,y,False)):
                yield p


def defend(v,probe=safe):
    if (v.played or len(v.seen)!=1 or v.tick!=w.DELAY or type(v.mana)!=int
            or not 0<=v.mana<=10000 or len(v.hand)!=4
            or len(set((*v.hand,v.next_card)))!=5 or len(v.seen[0])!=5
            or any(type(k)!=int or k not in range(8) for k in (*v.hand,v.next_card))):
        return None
    t,key,form,u,y = v.seen[0]
    if type(u)!=int or type(y)!=int or (t,key,form)!=(0,'minion-horde','base'):
        return None
    side = u>8
    x = 17-u if side else u
    if x not in cycle.LANES or not 17<=y<=28:
        return None
    plans = list(candidates(v,x,y))
    # Try cheaper plans before spending a spell. For a far-back deployment
    # where the straight-line estimate is off, adjust timing in both directions.
    for cost in sorted({nxt.cost(p) for p in plans}):
        for dt in (0,-1,1,-2,2,-4,4,-7,7,-11,11,-16,16,-21,21):
            for p in plans:
                if nxt.cost(p)!=cost:
                    continue
                moved = shift(p,dt)
                q = cycle.translate(moved,y,side)
                if h.lessons.available(v,q) and probe(x,y,moved):
                    return q
    return None


def trace(v):
    tests = []
    def record(x,y,p):
        ok = safe(x,y,p)
        tests.append(ok)
        return ok
    return defend(v,record),tests


if __name__=='__main__':
    run()
