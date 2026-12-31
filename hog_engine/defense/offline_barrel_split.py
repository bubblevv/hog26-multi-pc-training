"""PC only. Learn placement on opposite edges of a tower while it is still occupied."""
from collections import defaultdict
from functools import lru_cache
from itertools import product
from pathlib import Path

from . import data, offline_ice_margin as margin, offline_ice_hog as ice
from . import offline_next_wave as nxt, waves as w
from .offline_options import C,E,F,H,I,L,M,S
from .offline_review import check

OUT = ice.OUT / 'tower'
BASE = 2001000000
ORDER = (C,S,E,M,I,H,L,F)
# Search only on training arrivals. The 3 regression bands are replayed later.
TIMES = (64,92,132)
CHUNK = 128


def stamp():
    return data.signature(Path(__file__),Path(ice.__file__),Path(margin.__file__),
                          Path(margin.fit.__file__),Path(ice.lessons.__file__),
                          Path(nxt.__file__),margin.OUT/'policy.json')


def layouts():
    # Skeletons delayed by the back wall should approach as the Barrel lands.
    for t,x,y in product(range(21,42,2),(2,3,4),(3,4)):
        for u,a,b in product(range(21,48,2),(2,3,4),(8,9,10)):
            if t!=u:
                yield tuple(sorted(((t,S,x,y),(u,E,a,b))))
    # Cover the two front Goblins first. Delay the Spirit to avoid an early jump.
    for t,x,y in product((21,26,31,34,36,38,40,42),(2,3,4),(8,9)):
        for u,a,b in product((21,26,31,35,39,42,45,48,55,59,62,65),(2,3,4),(3,4)):
            if t!=u:
                yield tuple(sorted(((t,S,x,y),(u,E,a,b))))
    for t,u in product((21,24,28,32,36,39),(22,29,34,37,41,47,54,60,65)):
        for x,y,a,b in ((3,4,3,8),(3,8,3,4),(3,8,3,3),(3,4,2,8),(3,4,4,8),
                        (3,4,5,7),(3,4,1,7),(4,4,1,7),(2,4,5,7)):
            for c in (E,S):
                yield tuple(sorted(((t,c,x,y),(u,I,a,b))))
    # Spend the third elixir on the far side if Ice Golem is not yet in hand.
    for t,u in product((21,25,29,34,37,40),(42,46,50,54,58,62,66)):
        if u>=t+20:
            for x,y,a,b in ((3,4,3,8),(3,8,3,4),(3,4,1,7),(3,4,5,7),(3,8,3,3)):
                yield ((t,S,x,y),(u,I,a,b))


PLANS = tuple(dict.fromkeys(layouts()))
FIELDS = tuple(product(ice.LANES,range(3),range(2)))
TASKS = tuple((f,i) for f in FIELDS for i in range(0,len(PLANS),CHUNK))


@lru_cache(16)
def field(x,i,k,dt,gap,side):
    seed = BASE+FIELDS.index((x,i,k))*10000+gap*300+dt*2+side
    d = ice.deal(seed,ORDER,x,gap,side,4200)
    p = margin.fit.first(nxt.public(w.pair(d,())))
    wave = nxt.append(d,'barrel',side^bool(k),gap+dt)
    pair = w.pair(wave,p)
    return nxt.public(pair),pair


def test(pair,p):
    losses = []
    try:
        for c in pair:
            c.b.load(c.snapshot)
            for move in p:
                ice.lessons.deploy(c,move)
            losses.append(ice.lessons.pc.damage(c))
    except w.Rejected:
        return None
    return losses


def sample(task):
    (x,i,k),j = task
    v,pair = field(x,i,k,TIMES[i],15,False)
    result = []
    for raw in PLANS[j:j+CHUNK]:
        p = margin.fit.act(v,raw)
        result.append(test(pair,p) if p else None)
    return result


def run(jobs=9):
    tags = stamp()
    table = defaultdict(list)
    for (f,j),rows in nxt.blocks(OUT/'screen',TASKS,tags,sample,jobs):
        for index,loss in enumerate(rows,j):
            if loss is not None:
                raw = PLANS[index]
                t,c,x,y = raw[0]
                u,d,a,b = raw[1]
                group = 'cycle' if nxt.cost(raw)==2 else ('draw' if d==I and u>=t+20 else 'held')
                table[f,group].append((max(loss),sum(loss),index))
    saved = {}
    for f in FIELDS:
        for band in ('cycle','held','draw'):
            rows = sorted(table[f,band])
            zeros = sum(not row[0] for row in rows)
            key = '/'.join(map(str,(*f,band)))
            # Keep independent solutions, including slightly different timings.
            best = sorted(rows,key=lambda r:(r[:2],(r[2]*257)%10007))[:96]
            saved[key] = dict(count=len(rows),zero=zeros,rows=best)
            print(key,len(rows),zeros,best[:1],flush=True)
    data.write(OUT/'pool.json',dict(id=tags,model=saved))


if __name__=='__main__':
    run()
