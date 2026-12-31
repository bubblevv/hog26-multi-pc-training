"""Train staggered defenders across the front and back of a busy Princess Tower."""
from functools import lru_cache
from itertools import product
from pathlib import Path

from . import data, offline_barrel_edges as edge, offline_barrel_plan as old
from . import offline_ice_hog as ice, offline_next_wave as nxt, waves as w
from .offline_options import C, E, F, H, I, L, M, S
from .offline_review import check

OUT = edge.OUT/'cover'
BASE = 2014000000
ORDER = (C,S,E,M,I,H,L,F)
TRAIN = (64, 92, 132, 190)
GAPS = (15, 20)
TASKS = tuple(product(ice.LANES, range(4), range(2), GAPS, ice.SIDES))


def layouts():
    # Separate front and rear coverage. Ice Golem can enter on a cycle.
    for t,u in ((21,41),(21,48),(21,55),(21,60),(21,66),(26,46),(30,55),(36,58),(38,65)):
        for x,y,a,b in ((3,4,3,8),(3,8,3,4),(3,4,1,7),(3,4,5,7),(3,9,3,4),(3,4,2,8)):
            for c in (E,S):
                yield ((t,c,x,y),(u,I,a,b))
    for t,u,z in ((21,26,42),(21,31,48),(21,36,55),(21,34,61),
                  (21,42,53),(21,43,60),(26,47,58),(31,51,60),(37,57,65)):
        for x,y,a,b,r,s in ((3,4,2,8,5,7),(3,4,1,7,5,7),(3,4,5,7,1,7),(3,4,3,8,1,7),
                            (3,4,3,8,5,7),(3,8,3,4,1,7),(3,8,3,4,5,7),(3,8,1,7,3,4),
                            (3,8,3,4,3,9),(1,7,3,4,5,7)):
            for c,d in ((S,E),(E,S)):
                yield ((t,c,x,y),(u,d,a,b),(z,I,r,s))
                if u-t>=20:
                    yield ((t,c,x,y),(u,I,a,b),(z,d,r,s))
    # A ranged defender between lanes shoots the inner Goblin. Time the
    # cheaper card as late as possible when the fifth elixir is short.
    for t,x,y in product((21,27,33,39), (3,5,6,7), (4,6,8)):
        yield ((t,M,x,y),)
        for u,c,a,b in ((35,S,3,8),(42,S,3,4),(55,E,1,7),(60,E,3,4),(66,E,3,8)):
            if u>t:
                yield ((t,M,x,y),(u,c,a,b))
    for t,u in ((21,42),(21,55),(21,62),(28,49),(33,54),(39,60)):
        for a,b in ((3,4),(3,8),(2,8),(1,7)):
            for x,y in ((3,4),(3,8),(5,7)):
                yield ((t,S,a,b),(u,M,x,y))


PLANS = tuple(dict.fromkeys(layouts()))


def stamp():
    return data.signature(Path(__file__),Path(edge.__file__),Path(old.__file__),
                          Path(ice.__file__),Path(ice.lessons.__file__),Path(nxt.__file__),
                          edge.OUT/'policy.json',old.fit.OUT/'pool.json')


def sample(task):
    x,i,k,gap,side = task
    dt = TRAIN[i]
    d = ice.deal(BASE+TASKS.index(task), ORDER, x, gap, side, 10000)
    first = old.first(nxt.public(w.pair(d, ())))
    pair = w.pair(nxt.append(d,'barrel',side^bool(k),gap+dt),first)
    v = nxt.public(pair)
    result = []
    for j,raw in enumerate(PLANS):
        q = ice.action(raw,gap+dt,side^bool(k))
        check(old.allowed(v,q), '计划不合法')
        losses = [edge.fast(c,q) for c in pair]
        if None not in losses:
            result.append((max(losses),sum(losses),j))
    for cost in (3,4,5):
        rows = [r for r in result if nxt.cost(PLANS[r[2]])==cost]
        for a,b,j in sorted(rows)[:1]:
            exact = old.fit.test(pair,ice.action(PLANS[j],gap+dt,side^bool(k)))
            check(exact and (max(exact),sum(exact))==(a,b), '快速结算与逐张复核不符')
    return result


def key(x,i,k,gap,side):
    return '/'.join(map(str,(x,i,k,gap,int(side))))


def train(jobs=7):
    tag = stamp()
    table = {}
    for task, result in nxt.blocks(OUT/'train',TASKS,tag,sample,jobs):
        choices = []
        for cost in (3,4,5):
            scores = sorted(r for r in result if nxt.cost(PLANS[r[2]])==cost)
            unique = set()
            for a,b,j in scores:
                p = PLANS[j]
                # Vary coordinates and available time for the final payment.
                shape = tuple(m[1:] for m in p),p[-1][0]//10
                if shape not in unique:
                    unique.add(shape)
                    choices.append((a,b,j))
                if len(unique)>=10:
                    break
        table[key(*task)] = sorted([list(r) for r in choices])
    print('two-seat clean by budget', [sum(any(not a and nxt.cost(PLANS[j])<=cost
          for a,b,j in row) for row in table.values()) for cost in (3,4,5)])
    return nxt.freeze(OUT/'policy.json',tag,table)


@lru_cache(1)
def model():
    return data.read(OUT/'policy.json', stamp())['model']


if __name__ == '__main__':
    train()
