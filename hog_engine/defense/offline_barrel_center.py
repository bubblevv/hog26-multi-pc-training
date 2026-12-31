"""Cover a centre Barrel without Skeletons. Fit the I/E split, then reserve a ranged defender."""
from pathlib import Path
from functools import lru_cache
from random import Random
from itertools import product

from . import data, offline_barrel_wait as wait, offline_next_wave as nxt, waves as w
from .offline_options import C, E, F, H, I, M
from .offline_review import check

base, ls = wait.base, wait.ls
OUT = wait.OUT/'center'
BASE = 2021200000
TASKS = ((I,E), (E,I), (I,F), (E,M), (M,E), (E,C), (C,E), (I,C), (C,I))
CELL = (3,6)


def stamp():
    return data.signature(Path(__file__), Path(base.__file__), Path(wait.__file__), Path(ls.__file__),
                          Path(wait.old.__file__), Path(nxt.__file__),wait.OUT/'policy.json')


def layouts(a,b):
    if b==F:
        for t,u,x,y in product((21,27,31,38),(55,56,57,58,59),(3,4),(6,5,7)):
            yield (t,I,3,4),(u,F,x,y)
        return
    spots = ((3,4),(3,8),(1,7),(5,7),(1,5),(5,5),(3,3),(3,9),(1,6),(5,6),(2,8),
             (4,8),(2,4),(4,4),(0,7),(6,7),(2,3),(4,3),(4,9),(2,9),(3,6))
    rng = Random(BASE+a*10+b)
    for j in range(3400):
        t = rng.randrange(21,50)
        u = rng.randrange(max(t+1,41),70)
        if j%2:
            p = rng.choice(spots)
            q = (rng.randrange(1,6),rng.choice((3,4,7,8,9)))
        else:
            p,q = rng.sample(spots,2)
        yield (t,a,*p),(u,b,*q)


def train_task(task):
    a,b = task
    deck = (a,b,H,*sorted(set(range(8))-{a,b,H}))
    boards = [w.pair(base.deal(BASE+TASKS.index(task)*2+s,deck,5020,CELL,s),()) for s in (False,True)]
    tried = 0
    solutions = {}
    for plan in layouts(a,b):
        if not ls.available(boards[0][0].public, plan):
            continue
        tried += 1
        if not wait.old.simulate(boards,plan):
            continue
        tier = 'draw' if plan[1][0] >= plan[0][0]+20 else 'held'
        solutions.setdefault(tier, plan)
        if tier == 'draw':
            break
    return dict(tried=tried,solutions=solutions)


def train(jobs=2):
    tag=stamp()
    rows=[]
    for task,row in nxt.blocks(OUT/'train', TASKS, tag, train_task, jobs):
        print(task,row,flush=True)
        rows.extend(row['solutions'].values())
    nxt.freeze(OUT/'policy.json',tag,rows)


@lru_cache(1)
def model():
    return tuple(sorted(data.tuples(data.read(OUT/'policy.json',stamp())['model']),key=nxt.cost))


def respond(v,activate=False):
    p=wait.respond(v,activate)
    info=base.identify(v)
    if p is None or not info or info[0]!=CELL:
        return p
    # Use only the public risk labels from training, never an exam seat.
    side=info[1]
    canonical=base.push.mirror(p,side)
    if any(r[-1]==canonical and r[1]==0 for r in wait.options(CELL,activate)):
        return p
    for q in model():
        if q[1][1]==v.next_card and q[1][0] < q[0][0]+20:
            continue
        if ls.available(v,q):
            return base.push.mirror(q,side)
    return p


if __name__=='__main__':
    train()
