"""Train on distinct public starting hands. No knowledge of the 6th to 8th cards."""
from functools import lru_cache
from itertools import product
from pathlib import Path

from . import data, offline_horde_cycle as cycle, offline_next_wave as nxt, waves as w
from .offline_options import C,E,F,H,I,L,M,S
from .offline_review import check

h = cycle.h
OUT = h.OUT / 'hands'
BASE = 2003000000
VIEWS = tuple((hand,draw) for hand in w.HANDS for draw in range(8) if draw not in hand)
# Build on the cheaper alternatives in the cycle table. The first tap must
# come from the starting four. A drawn answer needs 20 ticks to fill its slot.
HAND = (S,E,I,M,C,H,F,L)
ROWS = (17,19,21)


def stamp():
    return data.signature(Path(__file__),Path(cycle.__file__),Path(h.__file__),
                          Path(nxt.__file__),Path(h.lessons.__file__),cycle.OUT/'policy.json')


def legal(p,hand,draw):
    return (p[0][1] in hand and (len(p)==1 or p[1][1] in hand
            or (p[1][1]==draw and p[1][0]>=p[0][0]+20)))


def candidates(x):
    # Fireball in hand or drawn. A lone Musketeer, then a single distraction.
    yield ((21,F,x,15),)
    for c in (S,E,I,C):
        yield ((21,c,8,6 if c!=C else 9),(43,F,x,14))
    for price in (2,3):
        for p in cycle.model()[f'{x}/{price}']['top'][:4]:
            yield data.tuples(p)
    for t,u,y in product((21,30,38,48),range(max(0,x-2),x+6),(5,7,9,11,13)):
        yield ((t,M,u,y),)
    # A delayed second deployment also works when the Spirit is the fifth card.
    for t,dt in product((21,30,37,42,48),(20,23,29,34)):
        for u,y in product((x+1,x+2,x+3,7,8),(9,11,13)):
            for a,b in ((x,9),(x+1,9),(x+2,10),(x+2,11),(x+3,11),(7,10)):
                yield (t,S,u,y),(t+dt,E,a,b)
                yield (t,I,u,y),(t+dt,E,a,b)
                yield (t,S,u,y),(t+dt,I,a,b)
    for t,dt in product((21,30,38,42,47),(20,25,32)):
        for u,y in product((x+1,x+2,x+3,7),(9,10,11,13)):
            for a,b in ((8,9),(9,8),(9,10),(10,9)):
                yield (t,E,u,y),(t+dt,S,a,b)
                yield (t,E,u,y),(t+dt,I,a,b)
                yield (t,I,u,y),(t+dt,S,a,b)
    for t,u,y in product((21,29,35),(x+1,x+2,6,7),(9,11,13)):
        for z,b in ((x,7),(x+1,8),(x,10),(x+2,10),(5,7)):
            for c in (S,E,I):
                yield (t,c,u,y),(t+21,M,z,b)
                yield (t,M,z,b),(t+21,c,u,y)


def preferred(p):
    _,k,x,y = p[0]
    return nxt.cost(p),len(p),int(any(c==F for _,c,_,_ in p)),abs(y-10),p


@lru_cache(32)
def pair(x,y,side,first,second):
    cards = tuple(dict.fromkeys((first,second,*HAND)))
    d = h.wave(BASE+x*1000+y*2+side,cards,side,x,y,7602)
    return w.pair(d,())


def clean(x,raw):
    for y,side in product(ROWS,h.ice.SIDES):
        p = cycle.translate(raw,y,side)
        for c in pair(x,y,side,p[0][1],p[-1][1]):
            try:
                c.b.load(c.snapshot)
                for m in p:
                    h.lessons.deploy(c,m)
                if h.lessons.pc.damage(c):
                    return False
            except w.Rejected:
                return False
    return True


def classes(p):
    return (p[0][1],p[-1][1],p[-1][0]-p[0][0]>=20)


def sample(task):
    x,typ = task
    best = []
    count = 0
    for p in sorted(pool(x)[typ],key=preferred):
        count += 1
        if clean(x,p):
            best.append(p)
            if len(best)==3:
                break
    return dict(tested=count,plans=best)


@lru_cache(None)
def pool(x):
    out = {}
    for p in dict.fromkeys(candidates(x)):
        out.setdefault(classes(p),[]).append(p)
    return out


def tasks():
    return tuple((x,typ) for x in cycle.LANES for typ in pool(x))


def run(jobs=5):
    table = {str(x):[] for x in cycle.LANES}
    for (x,typ),results in nxt.blocks(OUT/'train',tasks(),stamp(),sample,jobs):
        table[str(x)].extend(results['plans'])
    for x,options in table.items():
        options.sort(key=lambda p:preferred(data.tuples(p)))
        todo = [(a,b) for a,b in VIEWS if not any(legal(p,a,b) for p in options)]
        print(x,'missing',len(todo),todo[:5],flush=True)
    return nxt.freeze(OUT/'policy.json',stamp(),table)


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
    if x not in cycle.LANES or not 17<=y<=23:
        return None
    for raw in model()[str(x)]:
        if legal(raw,v.hand,v.next_card):
            p = cycle.translate(raw,y,side)
            if h.lessons.available(v,p):
                return p
    return None


if __name__=='__main__':
    run()
