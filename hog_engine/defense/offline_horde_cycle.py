"""Fit Skeletons drawn by Ice Spirit. The two cards must be 20+ ticks apart."""
from functools import lru_cache
from itertools import product
from pathlib import Path

from . import data, offline_horde as h, offline_next_wave as nxt, waves as w
from .offline_options import C,E,F,H,I,L,M,S
from .offline_review import check

OUT=h.OUT/'cycle'
BASE=1998000000
HAND=(E,M,F,I,S,H,C,L)
LANES=tuple(range(1,6))
ROWS=(17,19,21)
SIZE=60


def stamp():
    return data.signature(Path(__file__),Path(h.__file__),Path(nxt.__file__),
                          Path(h.lessons.__file__),h.OUT/'policy.json')


def candidates(x):
    for t,a,b,dt,u,y in product((30,35,38,40,42,45,48),
                range(max(4,x+2),min(x+6,10)),(10,11,12,13),
                (20,21,23,25,28,32), (8,9,10),(8,9,11)):
        yield (t,E,a,b),(t+dt,S,u,y)
    for t,a,b,v,y in product((21,31,37),range(5,11),(9,11,13),(x,x+2,x+3),(9,11)):
        yield (t,I,a,b),(t+4,E,v,y)


POOLS={x:tuple(candidates(x)) for x in LANES}
TASKS=tuple((x,n) for x in LANES for n in range(0,len(POOLS[x]),SIZE))


def timing(y):
    return (57*(y-17))//5


def translate(raw,y,side):
    return h.ice.action(raw,timing(y),side)


@lru_cache(None)
def field(x,y,side):
    return w.pair(h.wave(BASE+x*1000+y*2+side,HAND,side,x,y,3500),())


def sample(task):
    x,n=task
    rows=[]
    for raw in POOLS[x][n:n+SIZE]:
        loss=[]
        for y,side in product(ROWS,h.ice.SIDES):
            p=translate(raw,y,side)
            for c in field(x,y,side):
                try:
                    c.b.load(c.snapshot)
                    for m in p:
                        h.lessons.deploy(c,m)
                    loss.append(h.lessons.pc.damage(c))
                except w.Rejected:
                    loss.append(-1)
                if loss[-1]:
                    break
            if loss[-1]:
                break
        rows.append(loss)
    return rows


def run(jobs=6):
    tag=stamp()
    safe={(x,k):set() for x,k in product(LANES,(2,3))}
    for (x,n),rows in nxt.blocks(OUT/'train',TASKS,tag,sample,jobs):
        for p,r in zip(POOLS[x][n:n+SIZE],rows,strict=True):
            if r==[0]*12:
                safe[x,nxt.cost(p)].add(p)
    table={}
    for (x,k),options in safe.items():
        def rank(p):
            (t,c,a,b),(u,d,z,y)=p
            neighbours=sum(((t,c,a,b),(u+off,d,z,y)) in options for off in (-5,-3,-2,-1,1,2,3,5))
            lanes=sum(p in safe[other,k] for other in LANES)
            return (-lanes,-neighbours,abs(u-t-23),abs(t-40),p)
        best=sorted(options,key=rank)
        table[f'{x}/{k}']=dict(count=len(best),top=[[list(m) for m in p] for p in best[:16]])
        print(x,k,len(best),best[:1],flush=True)
    return nxt.freeze(OUT/'policy.json',tag,table)


@lru_cache(None)
def model():
    return data.read(OUT/'policy.json',stamp())['model']


def choose(v):
    if (v.played or len(v.seen)!=1 or v.tick!=w.DELAY or len(v.hand)!=4
            or len(set((*v.hand,v.next_card)))!=5 or type(v.mana)!=int or not 0<=v.mana<=10000
            or any(type(c)!=int or c not in range(8) for c in (*v.hand,v.next_card))):
        return None
    t,key,form,u,y=v.seen[0]
    side=u>8
    x=17-u if side else u
    if (t,key,form)!=(0,'minion-horde','base') or x not in LANES or not 17<=y<=23:
        return None
    for k in (2,3):
        for p in model()[f'{x}/{k}']['top']:
            q=translate(p,y,side)
            if not {p[0][1],p[1][1]}.issubset(v.hand) and p[1][0]-p[0][0]<20:
                continue
            if h.lessons.available(v,q):
                return q
    p=translate(((21,F,x,15),),y,side)
    return p if h.lessons.available(v,p) else None


if __name__=='__main__':
    run()
