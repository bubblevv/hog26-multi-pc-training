"""PC only. Can we separate the enemy Ice Golem and Hog while saving a card?"""
from collections import defaultdict
from functools import lru_cache
from itertools import permutations, product
from pathlib import Path

from . import data, offline_lessons as lessons, offline_next_wave as nxt
from . import offline_push as push, waves as w
from .offline_options import C, E, F, H, I, L, M, S
from .offline_review import check

OUT = lessons.OUT / 'ice-hog'
BASE = 1986000000
HANDS = ((M,C,S,E), (M,I,S,E))
LANES = (1,3)
TRAIN = (15,18,21)
SIDES = (False, True)


def stamp():
    return data.signature(Path(__file__), Path(lessons.__file__), Path(nxt.__file__),
                          Path(push.__file__), Path(lessons.pc.__file__))


def deal(seed, hand, lane, gap, side, mana=10000, row=17):
    return w.Wave(seed, hand, mana,
        ((0,'ice-golem','base',14 if side else 3,17),
         (gap,'hog-rider','base',17-lane if side else lane,row)))


def candidates(branch):
    if not branch:
        for t, x, y in product(range(21,66,2),range(3,10),range(8,15)):
            yield ((t,C,x,y),)
        return
    # Try two cheap cards first. The three-card extension is a separate
    # comparison so we can tell when the Spirit actually matters.
    for (a,b), t, dt, x, y, (dx,dy) in product(
            permutations((I,S,E),2), (21,26), (1,7,16), range(2,6), range(10,14),
            ((0,0),(0,-2),(1,-1),(-1,1),(0,2))):
        yield ((t,a,x,y),(t+dt,b,x+dx,y+dy))


PLANS = tuple(tuple(candidates(b)) for b in range(2))
SIZE = 36
TASKS = tuple((b,x,i) for b in range(2) for x in LANES for i in range(0,len(PLANS[b]),SIZE))


def action(p, gap, side):
    return push.mirror(tuple((gap+t,k,x,y) for t,k,x,y in p),side)


def boards(b,x):
    hand = HANDS[b] + ((I if not b else C), F,H,L)
    for gap,side in product(TRAIN,SIDES):
        seed = BASE + b*10000+x*1000+gap*2+side
        wave = deal(seed,hand,x,gap,side)
        cases = w.pair(wave,())
        view = nxt.public(cases)
        check(view.seen==wave.red and not view.played and view.hand==hand[:4], '训练场景不符')
        yield gap, side, cases


def sample(task):
    b,x,i = task
    # The first test is the original delay. Keep losses from rejected
    # candidates and require actual two-seat wins before expanding a line.
    field = sorted(boards(b,x),key=lambda row:abs(row[0]-18))
    rows = []
    for p in PLANS[b][i:i+SIZE]:
        scores = []
        for gap,side,cases in field:
            try:
                pair = nxt.resolve(cases,action(p,gap,side))
            except w.Rejected:
                scores = []
                break
            scores.append(tuple((v['loss'],v['gain']) for v in pair))
            if gap==18 and max(r['loss'] for r in pair):
                break
        rows.append(scores)
    return rows


def rank(line):
    return (sum(loss>0 for loss,gain in line),max(loss for loss,gain in line),
            sum(loss for loss,gain in line),-sum(gain for loss,gain in line))


def train(jobs=8):
    tag = stamp()
    board = defaultdict(dict)
    for (b,x,i),rows in nxt.blocks(OUT/'train',TASKS,tag,sample,jobs):
        for p, scores in zip(PLANS[b][i:i+SIZE], rows, strict=True):
            if len(scores) != len(TRAIN)*len(SIDES):
                continue
            values = [r for pair in scores for r in pair]
            check(len(values)==len(TRAIN)*4 and not any(s[0] for s in values[:4]),
                  '漏测换边')
            board[b,x][p] = (*rank(values)[:3],nxt.cost(p),rank(values)[3])
    policy = {}
    for b,x in product(range(2),LANES):
        rows = board[b,x]
        name = f'{b}/{x}'
        top = sorted(rows,key=lambda p:(rows[p],p))
        policy[name] = dict(tested=len(PLANS[b]),original=len(rows),
                            clean=sum(not v[0] for v in rows.values()),
                            choices=[[[list(m) for m in p],list(rows[p])] for p in top[:32]])
        print(name, len(PLANS[b]),len(rows),policy[name]['clean'],top[:1],flush=True)
    return nxt.freeze(OUT/'policy.json',tag,policy)


@lru_cache(maxsize=1)
def model():
    return data.read(OUT/'policy.json',stamp())['model']


if __name__ == '__main__':
    train()
