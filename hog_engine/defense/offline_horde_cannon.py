"""Use a Cannon as an air distraction when the opening five lack ranged damage."""
from collections import defaultdict
from functools import lru_cache
from itertools import product
from pathlib import Path

from . import data, offline_horde_hands as base, offline_next_wave as nxt, waves as w
from .offline_options import C,E,F,H,I,L,M,S
from .offline_review import check

h = base.h
OUT = base.OUT/'cannon'
ORDER = (C,E,I,S,F,L,H,M)
BASE = 2004000000


def stamp():
    return data.signature(Path(__file__),Path(base.__file__),Path(base.cycle.__file__),
                          Path(h.__file__),Path(nxt.__file__),Path(h.lessons.__file__),
                          base.OUT/'policy.json')


def legal(p,hand,draw):
    allowed = set(hand)
    if p[0][1] not in allowed:
        return False
    for t,c,x,y in p:
        if c in allowed:
            allowed.remove(c)
        elif c!=draw or t<p[0][0]+20:
            return False
        else:
            draw = None
    return True


def tasks():
    for x,plans in base.model().items():
        for hand,draw in base.VIEWS:
            if not any(legal(p,hand,draw) for p in plans):
                yield int(x),hand,draw


def tactics(x,hand,draw):
    c = I if I in (*hand,draw) else E
    # Accept both direct and reversed orders. A center Cannon offers a
    # building to attack but deals no damage to the Minions.
    for t,u in ((21,42),(21,48),(21,54),(28,49),(32,53),(21,61)):
        for a,b,v,y in product((7,6,8,5,4),(8,9,10,11),(x+2,x+1,5,6,7,8),(10,9,11,12)):
            yield ((t,C,a,b),(u,c,v,y))
            yield ((t,c,v,y),(u,C,a,b))
    for a,b,v,y in product((7,6,8,5),(8,9,10),(x+2,5,6,7,8),(10,9,11)):
        for d,e in ((8,9),(9,8),(10,9),(7,10),(7,12),(5,11),(6,10)):
            for t,u,z in ((21,42,65),(21,42,54),(21,48,68),(21,24,45),(21,28,54),(30,51,55)):
                yield ((t,C,a,b),(u,c,v,y),(z,S,d,e))
                yield ((t,c,v,y),(u,C,a,b),(z,S,d,e))
                yield ((t,S,d,e),(u,c,v,y),(z,C,a,b))
                yield ((t,C,a,b),(u,S,d,e),(z,c,v,y))
                yield ((t,S,d,e),(u,C,a,b),(z,c,v,y))


@lru_cache(8)
def pair(x,y,side):
    return w.pair(h.wave(BASE+x*100+y*2+side,ORDER,side,x,y,7602),())


def clean(x,raw):
    for y,side in product(base.ROWS,h.ice.SIDES):
        p = base.cycle.translate(raw,y,side)
        for c in pair(x,y,side):
            try:
                c.b.load(c.snapshot)
                for m in p:
                    h.lessons.deploy(c,m)
                if h.lessons.pc.damage(c):
                    return False
            except w.Rejected:
                return False
    return True


def family(x,hand,draw):
    # Filler cards never enter the search.
    return x,tuple(k for k in hand if k in ORDER[:4]),draw if draw in ORDER[:4] else None


def sample(task):
    x,hand,draw = task
    count = 0
    good = []
    for p in dict.fromkeys(tactics(x,hand,draw)):
        if not legal(p,hand,draw):
            continue
        count += 1
        if clean(x,p):
            good.append(p)
            if len(good)==2:
                break
    return dict(count=count,good=good)


def run(jobs=8):
    todo = list(dict.fromkeys(family(*t) for t in tasks()))
    table = {x:set(map(data.tuples,options)) for x,options in base.model().items()}
    for (x,held,d),r in nxt.blocks(OUT/'train',todo,stamp(),sample,jobs):
        print(x,held,d,r['count'],r['good'][:1],flush=True)
        table[str(x)].update(map(data.tuples,r['good']))
    model = {}
    for x,plans in table.items():
        model[x] = [[list(m) for m in p] for p in sorted(plans,key=base.preferred)]
        missing = [(a,b) for a,b in base.VIEWS if not any(legal(p,a,b) for p in plans)]
        print(x,'remaining',missing,flush=True)
    return nxt.freeze(OUT/'policy.json',stamp(),model)


@lru_cache(None)
def model():
    return data.read(OUT/'policy.json',stamp())['model']


def respond(v):
    if (v.played or len(v.seen)!=1 or v.tick!=w.DELAY or type(v.mana)!=int
            or not 0<=v.mana<=10000 or len(v.hand)!=4
            or len(set((*v.hand,v.next_card)))!=5
            or any(type(k)!=int or k not in range(8) for k in (*v.hand,v.next_card))):
        return None
    t,key,form,u,y = v.seen[0]
    if type(u)!=int or type(y)!=int or (t,key,form)!=(0,'minion-horde','base'):
        return None
    side = u>8
    x = 17-u if side else u
    if x not in base.cycle.LANES or not 17<=y<=23:
        return None
    for raw in model()[str(x)]:
        if legal(raw,v.hand,v.next_card):
            p = base.cycle.translate(raw,y,side)
            if h.lessons.available(v,p):
                return p
    return None


if __name__=='__main__':
    run()
