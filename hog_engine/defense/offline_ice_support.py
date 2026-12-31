"""Fit a common Cannon window and a no-Cannon response against Ice Golem + Hog."""
from collections import defaultdict
from functools import lru_cache
from itertools import product, permutations
from pathlib import Path

from . import data, offline_ice_hog as ice, offline_lessons as lessons
from . import offline_next_wave as nxt, waves as w
from .offline_options import C, E, I, M, S
from .offline_review import check

OUT = ice.OUT/'support'
SIZE = 32


def stamp():
    return data.signature(Path(__file__),Path(ice.__file__),ice.OUT/'policy.json',
                          Path(nxt.__file__),Path(lessons.__file__))


def candidates():
    for x,y in product(range(2,9),range(6,13)):
        gun = (21,M,x,y)
        yield (gun,)
        for dt,a,u,z in product((1,12,24),(S,E), (2,3,4,5), (9,11,13)):
            yield gun,(21+dt,a,u,z)
        for dt in (1,10,19):
            yield gun,(21+dt,S,3,11),(39+dt,E,3,9)
            yield gun,(21+dt,E,3,11),(39+dt,S,3,9)
    for (a,b,c),x,y,dt,wait in product(permutations((I,S,E)),range(2,6),range(9,14),
                                      (1,6,12),(1,6,12,18,25)):
        yield (21,a,x,y),(21+dt,b,x,y-1),(21+dt+wait,c,3,9)
    for a,dt,x,y,u,z in product((S,E),(1,5,10),(2,3,4),(10,12),(3,5,7),(8,11)):
        yield (21,a,x,y),(21+dt,M,u,z)


PLANS = tuple(dict.fromkeys(candidates()))
TASKS = tuple(product(ice.LANES,range(0,len(PLANS),SIZE)))


def sample(task):
    x,i = task
    field = sorted(ice.boards(1,x),key=lambda row:abs(row[0]-18))
    rows = []
    for p in PLANS[i:i+SIZE]:
        scores = []
        for gap,side,cases in field:
            try:
                pair = nxt.resolve(cases,ice.action(p,gap,side))
            except w.Rejected:
                scores = []
                break
            scores.extend((v['loss'],v['gain']) for v in pair)
            if gap==18 and any(r['loss'] for r in pair):
                break
        rows.append(scores)
    return rows


def cannon():
    # Rank identical, legal single-Cannon actions across BOTH Hog lanes.
    # Prefer the midpoint of a contiguous zero-loss timing window.
    safe = []
    for x in ice.LANES:
        group = ice.model()[f'0/{x}']
        safe.append({data.tuples(p)[0] for p,rank in group['choices'] if rank[0]==0})
    common = set.intersection(*safe)
    check(common,'两个位置没有共用炮位')
    def margin(move):
        t,k,x,y = move
        n = 0
        while all((t+dt,k,x,y) in common for dt in (n+2,-n-2)):
            n += 2
        return n
    return min(common,key=lambda m:(-margin(m),m))


def train(jobs=9):
    tag = stamp()
    board = defaultdict(dict)
    for (x,i),rows in nxt.blocks(OUT/'train',TASKS,tag,sample,jobs):
        for p, scores in zip(PLANS[i:i+SIZE],rows,strict=True):
            if len(scores)!=4*len(ice.TRAIN):
                continue
            check(not any(loss for loss,gain in scores[:4]),'原题未通过')
            a,b,c,d = ice.rank(scores)
            board[x][p] = a,b,c,nxt.cost(p),d
    model = {'cannon':list(cannon())}
    for x in ice.LANES:
        rows = board[x]
        top = sorted(rows,key=lambda p:(rows[p],p))
        choices = {}
        for p in top:
            tiers = [str(nxt.cost(p)), 'best']
            if M not in {m[1] for m in p}:
                tiers.append('small')
            for k in tiers:
                choices.setdefault(k,[[list(m) for m in p],list(rows[p])])
        model[str(x)] = dict(original=len(rows),clean=sum(not s[0] for s in rows.values()),
                             tested=len(PLANS),choices=choices)
    print(model,flush=True)
    return nxt.freeze(OUT/'policy.json',tag,model)


@lru_cache(maxsize=1)
def model():
    return data.read(OUT/'policy.json', stamp())['model']


def respond(view):
    if len(view.seen)!=2 or view.played:
        return None
    a, b = view.seen
    side = a[3]>8
    x = 17-b[3] if side else b[3]
    if (a!=(0,'ice-golem','base',14 if side else 3,17) or
            b[1:3]!=('hog-rider','base') or x not in ice.LANES or b[4]!=17 or
            not 14<=b[0]<=22 or view.tick!=b[0]+w.DELAY):
        return None
    options = model()[str(x)]['choices']
    plans = [((tuple(model()['cannon']),), (0,0,0,3,0))]
    plans.extend(sorted((data.tuples(item) for item in options.values()),key=lambda s:s[1]))
    for raw,score in plans:
        if score[0]:
            continue
        plan = ice.action(raw,b[0],side)
        if lessons.available(view,plan):
            return plan
    return None


if __name__ == '__main__':
    train()
