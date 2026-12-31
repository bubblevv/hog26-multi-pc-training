"""Compare Cannon openings and tower-side Spirit interceptions on PC training deals."""
from itertools import product
from pathlib import Path

from . import data, offline_barrel_plan as old, offline_ice_hog as ice
from . import offline_next_wave as nxt, waves as w
from .offline_options import C, E, F, H, I, L, M, S
from .offline_review import check

OUT = old.OUT/'edges'
BASE = 2012001000
ORDER = (C, S, E, M, H, I, F, L)
CANNONS = {1: ((35,8,9),(47,7,8),(33,7,8),(29,7,9),(21,8,10),(45,8,9)),
           3: ((25,8,9),(23,8,9),(29,8,9),(31,9,11))}
TIMES = (64, 92, 132, 190)
TASKS = tuple((x,c,dt,k) for x in ice.LANES for c,dt,k in product(CANNONS[x],TIMES,(0,1)))


def stamp():
    return data.signature(Path(__file__), Path(ice.__file__), Path(ice.lessons.__file__),
                          Path(nxt.__file__), Path(old.__file__), old.fit.OUT/'pool.json')


def opening(c, gap, side):
    t,x,y = c
    return ice.action(((t,C,x,y),), gap, side)


def layouts():
    # Tower at (3,6). Cover the back Goblin and let Spirit jump to the
    # outer/front group. Try the reverse split as well.
    for t,u in ((21,26),(21,32),(21,38),(23,29),(26,37),(31,39),(36,44),(38,58)):
        for a,b in ((1,7),(1,6),(1,8),(2,8),(2,9),(3,8),(3,9),(4,8),(5,7)):
            yield ((t,S,3,4),(u,E,a,b))
    for t,u in ((21,32),(26,48),(32,58),(36,60),(38,59),(39,65),(40,61)):
        for a,b in ((2,8),(3,8),(4,8),(3,9),(1,7),(5,7)):
            yield ((t,S,a,b),(u,E,3,4))
    for t,u in ((21,25),(25,33),(31,37),(34,40),(37,41)):
        for a,b in ((3,4),(2,4),(1,7),(3,8),(2,8)):
            yield ((t,E,a,b),(u,S,3,8 if b<6 else 4))
    for t,u in ((21,22),(21,35),(23,38),(27,32)):
        for a,b in ((2,3),(3,3),(4,3),(2,4),(4,4)):
            for x,y in ((2,8),(3,8),(3,10)):
                yield ((t,S,a,b),(u,E,x,y))


PLANS = tuple(dict.fromkeys(layouts()))


def fast(c, p):
    """All taps here are distinct held cards. Reject partial or invalid plans."""
    c.b.load(c.snapshot)
    if p[0][0] > c.now:
        c.b.step([], p[0][0]-c.now)
    for (t,k,x,y), end in zip(p, [m[0] for m in p[1:]] + [c.now+106], strict=True):
        slot = c.public.hand.index(k)
        cmd = (c.seat,slot,*w.e.S.L.centre(x,y,c.seat))
        r, = c.b.step([cmd], end-t)
        if tuple(r[:3]) != (w.e.keys()[w.ORDER[k]],0,w.START+t):
            return None
    return ice.lessons.pc.damage(c)


def sample(task):
    x,c,dt,k = task
    gap = 15
    d = ice.deal(BASE+TASKS.index(task), ORDER, x, gap, False, 3300)
    start = opening(c, gap, False)
    alone = nxt.resolve(w.pair(d, ()), start)
    pair = w.pair(nxt.append(d, 'barrel', bool(k), gap+dt), start)
    v = nxt.public(pair)
    rows = []
    for j, raw in enumerate(PLANS):
        p = ice.action(raw, gap+dt, bool(k))
        check(old.allowed(v, p), '起手不满足训练条件')
        scores = [fast(case,p) for case in pair]
        if None not in scores:
            rows.append((max(scores),sum(scores),j))
    top = sorted(rows)
    check(top, '无可执行动作')
    for a,b,i in top[:2]:
        loss = old.fit.test(pair,ice.action(PLANS[i],gap+dt,bool(k)))
        check(loss and (max(loss),sum(loss))==(a,b), '分席复查不符')
    return dict(alone=alone, scores=rows)


def train(jobs=6):
    tag = stamp()
    summary = {}
    for task, doc in nxt.blocks(OUT/'train', TASKS, tag, sample, jobs):
        x,c,dt,k = task
        label = '/'.join(map(str, (x,*c)))
        scores = sorted(doc['scores'])
        row = summary.setdefault(label, dict(alone=[a['loss'] for a in doc['alone']], costs=[], best=[]))
        row['costs'].append(scores[0][0])
        row['best'].append([r[2] for r in scores[:10]])
    for label, row in summary.items():
        print(label, row['alone'], row['costs'], flush=True)
    return nxt.freeze(OUT/'policy.json', tag, summary)


if __name__ == '__main__':
    train()
