"""Examine lower Cannon placements, even timings and a full three-card defense.
A first move is retained only with separate no-Barrel and same-lane tests.
"""
from itertools import product
from pathlib import Path

from . import data, offline_ice_hog as ice, offline_next_wave as nxt, waves as w
from .offline_options import C,E,S,M,H,I,F,L
from .offline_review import check

OUT = ice.OUT/'near'
BASE = 1994000000
HAND = (C,S,M,E,H,I,F,L)
TIMES = tuple(range(21,59))
CELLS = tuple(product(range(4,11),range(5,13)))
TASKS = tuple(product(ice.LANES,TIMES))
REPLIES = (
    ((21,S,3,4),(26,E,3,8)),((24,S,3,4),(32,E,3,9)),
    ((36,S,3,8),(60,E,3,4)),((39,S,3,8),(65,E,3,4)),
    ((21,S,2,4),(26,E,3,8)),((21,S,4,4),(26,E,3,8)),
    ((35,S,3,8),(37,E,3,4)),((37,S,3,4),(38,E,3,8)),
    ((21,E,3,9),(37,S,3,4)),((27,E,3,8),(35,S,3,4)),
    ((29,S,3,4),(38,E,2,8)),((39,S,3,4),(43,E,4,8))
)


def stamp():
    return data.signature(Path(__file__),Path(ice.__file__),Path(nxt.__file__),Path(ice.lessons.__file__))


def sample(task):
    x,t=task
    gap=15
    d=ice.deal(BASE+TASKS.index(task)*10,HAND,x,gap,False,3300)
    cases=w.pair(d,())
    v=nxt.public(cases)
    rows=[]
    for u,y in CELLS:
        p=ice.action(((t,C,u,y),),gap,False)
        check(ice.lessons.available(v,p),'训练牌序错误')
        try:
            loss=[ice.lessons.pc.play(c,p) for c in cases]
        except w.Rejected:
            rows.append(None)
            continue
        if max(loss)>507:  # Cannot leave multiple strikes for the second response.
            rows.append([loss,[]])
            continue
        trail=[]
        for dt in (64,92,132):
            wave=nxt.append(d,'barrel',False,gap+dt)
            pair=w.pair(wave,p)
            obs=nxt.public(pair)
            scores=[]
            for raw in REPLIES:
                q=ice.action(raw,gap+dt,False)
                check(ice.lessons.available(obs,q),'低费无法出手')
                scores.append([r['loss'] for r in nxt.resolve(pair,q)])
            trail.append(scores)
            if dt==64 and all(max(s) for s in scores):
                break
        rows.append([loss,trail])
    return rows


def run(jobs=5):
    tag=stamp()
    scores={x:[] for x in ice.LANES}
    for (x,t),rows in nxt.blocks(OUT/'train',TASKS,tag,sample,jobs):
        for pt,r in zip(CELLS,rows,strict=True):
            if not r or len(r[1])<3:
                continue
            damage=[min(map(max,group)) for group in r[1]]
            scores[x].append((sum(v>0 for v in damage),max(r[0]),sum(damage),(t,C,*pt),damage))
    for x,r in scores.items():
        r.sort()
        print(x,len(r),r[:5],flush=True)
    data.write(OUT/'screen.json',dict(id=tag,scores=scores))


if __name__=='__main__':
    run()
