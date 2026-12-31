"""Same-hand retest, paired with the original guide and last-card ablation."""
from collections import Counter, defaultdict
from functools import lru_cache
from itertools import product
from pathlib import Path
import random

from . import data, offline_guide_exam as guide, offline_ice_hog as ice
from . import offline_ice_support as fit, offline_next_wave as nxt, waves as w
from .offline_options import C, S
from .offline_review import check

BASE = 1987000000
OUT = fit.OUT/'test'
TOPICS = {1:'outer-ice',3:'combo'}
IDS = {x:next(i for i,c in enumerate(guide.lessons.book()) if c.key==key)
       for x,key in TOPICS.items()}
TASKS = (*((0,x,18,side,10000) for x,side in product(ice.LANES,ice.SIDES)),
         *product((1,2),ice.LANES,range(14,23),ice.SIDES,(6020,10000)))


def stamp():
    return data.signature(Path(__file__), Path(fit.__file__), Path(ice.__file__),
                          fit.OUT/'policy.json',guide.OUT/'verified.json',Path(nxt.__file__))


@lru_cache(maxsize=None)
def original(x,side):
    return data.read(guide.OUT/f'{IDS[x]:02}-{int(side)}.json.gz',guide.stamp())['rows']


@lru_cache(maxsize=None)
def orders(b,x):
    rng = random.Random(BASE+b*100+x)
    hand = ice.HANDS[b-1]
    used = set(guide.orders(IDS[x]))
    rows = []
    while len(rows)<8:
        deck = tuple(rng.sample(hand,4)+rng.sample(sorted(set(range(8))-set(hand)),4))
        if deck[:4]!=hand and deck not in used:
            rows.append(deck)
            used.add(deck)
    return rows


def deal(task,j):
    b,x,gap,side,mana = task
    if not b:
        return guide.scenario(IDS[x],side,j)[0]
    return ice.deal(BASE+TASKS.index(task)*10+j,orders(b,x)[j],x,gap,side,mana)


def control(task,j,plan):
    b,x,gap,side,mana = task
    if not b:
        return data.tuples(original(x,side)[j]['plan'])
    if b==1:
        return ice.action(((21,S,3,11),(31,C,6,11)),gap,side)
    return plan[:-1]


def simulate(task):
    rows = []
    for j in range(8):
        d = deal(task,j)
        cases = w.pair(d,())
        v = nxt.public(cases)
        p = fit.respond(v)
        check(p is not None,'未覆盖起手')
        q = control(task,j,p)
        rows.append(dict(wave=d,view=v,plan=p,base=q,pair=nxt.resolve(cases,p),
                         old=nxt.resolve(cases,q)))
    return rows


def validate(task,j,r):
    b,x,gap,side,mana = task
    d = deal(task,j)
    v = w.Public(*data.tuples(r['view']))
    check(data.tuples(r['wave'])==d and v.seen==d.red and v.tick==gap+w.DELAY and
          not v.played and v.hand==d.blue[:4] and v.next_card==d.blue[4] and
          not v.units and not v.towers,'看到隐藏信息或手牌不一致')
    p,q = map(data.tuples,(r['plan'],r['base']))
    check(p==fit.respond(v) and q==control(task,j,p) and len(r['pair'])==len(r['old'])==2,
          '样本不完整')
    if not b:
        check(r['old']==original(x,side)[j]['pair'],'旧回执不一致')
    return d,p,q


def score(p,q,pair,old):
    return Counter(groups=1,zero=int(not any(v['loss'] for v in pair)),
                   before=int(not any(v['loss'] for v in old)),
                   loss=sum(v['loss'] for v in pair),old_loss=sum(v['loss'] for v in old),
                   worse=sum(a['loss']>b['loss'] for a,b in zip(pair,old,strict=True)),
                   cost=nxt.cost(p),old_cost=nxt.cost(q),
                   gain=sum(v['gain'] for v in pair),old_gain=sum(v['gain'] for v in old))


def split(task):
    b,x,gap,side,mana = task
    if not b:
        return 'original'
    return ('cannon' if b==1 else 'support')+('-seen' if gap in ice.TRAIN else '-fresh')


def run(jobs=8):
    tag = stamp()
    totals,misses,seeds = defaultdict(Counter),[],set()
    for task,rows in nxt.blocks(OUT/'parts',TASKS,tag,simulate,jobs):
        for j,r in zip(range(8),rows,strict=True):
            d,p,q = validate(task,j,r)
            check(d.seed not in seeds,'题号重复')
            seeds.add(d.seed)
            key = split(task)
            s = score(p,q,r['pair'],r['old'])
            totals[key].update(s)
            totals[f'{key}/{task[1]}/{task[2]}'].update(s)
            if not s['zero']:
                misses.append(dict(task=task,j=j,seed=d.seed,loss=[v['loss'] for v in r['pair']]))
    check(len(seeds)==1184,'题数不对')
    data.write(OUT/'verified.json',dict(id=tag,policy=data.sha(fit.OUT/'policy.json'),
                                        scores=totals,misses=misses))
    for k,v in totals.items():
        if '/' not in k or v['zero']!=v['groups']:
            print(k,dict(v),flush=True)


if __name__=='__main__':
    run()
