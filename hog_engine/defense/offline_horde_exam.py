"""Evaluate drawn and unavailable Skeletons against a mirrored Minion Horde on PC."""
from collections import Counter, defaultdict
from itertools import product
from pathlib import Path

from . import data, offline_horde_cycle as fit, offline_next_wave as nxt, waves as w
from .offline_options import C,E,F,H,I,L,M,S
from .offline_review import check

h = fit.h
OUT = fit.OUT / 'test'
BASE = 2000000000
# The same four cards in the last two hands. Only one queue can draw
# Skeletons directly from Ice Spirit. Fireball is available for all controls.
ORDERS = ((F,I,E,S,C,L,M,H), (E,F,I,M,S,L,C,H), (E,F,I,M,L,H,S,C),
          (M,E,F,C,H,I,L,S), (S,F,I,E,L,H,C,M), (M,F,E,I,S,C,H,L))
GROUPS = ('held','draw','behind','neither','held','draw')
TASKS = tuple(product(fit.LANES,range(17,24),h.ice.SIDES,range(len(ORDERS))))


def stamp():
    return data.signature(Path(__file__),Path(fit.__file__),Path(h.__file__),
                          Path(nxt.__file__),Path(h.lessons.__file__),fit.OUT/'policy.json')


def field(task):
    x,y,side,j = task
    return h.wave(BASE+TASKS.index(task),ORDERS[j],side,x,y,(4200,7602,10000)[j%3])


def routes(v):
    _,_,_,u,y = v.seen[0]
    side = u>8
    x = 17-u if side else u
    p = fit.choose(v)
    check(p and h.lessons.available(v,p),'策略缺失或费用不足')
    yield 'cycle',p
    yield 'fire',fit.translate(((21,F,x,15),),y,side)
    if len(p)==2:
        yield 'first',p[:1]
        if p[-1][1] in v.hand:
            yield 'second',p[1:]
        if fit.timing(y):
            yield 'early',tuple((t-fit.timing(y),k,a,b) for t,k,a,b in p)
    yield 'wait',()


def sample(task):
    d = field(task)
    pair = w.pair(d,())
    v = nxt.public(pair)
    turns = {}
    for name,p in routes(v):
        result = nxt.resolve(pair,p)
        trace = [h.cross(c,p) for c in pair] if name=='cycle' else None
        turns[name] = dict(plan=p,pair=result,trace=trace)
    return dict(wave=d,view=v,turns=turns)


def inspect(task,doc):
    d = field(task)
    v = w.Public(*data.tuples(doc['view']))
    check(data.tuples(doc['wave'])==d and v.seen==d.red and not v.played and not v.units
          and not v.towers and v.tick==w.DELAY and v.hand==d.blue[:4]
          and v.next_card==d.blue[4],'题面或观察不符')
    turns = doc['turns']
    check(list(turns)==[k for k,p in routes(v)],'遗漏路线')
    stats = Counter(groups=1)
    for name,p in routes(v):
        line = turns[name]
        check(data.tuples(line['plan'])==p and h.lessons.available(v,p)
              and len(line['pair'])==2,'不可复算的手牌或费用')
        loss = [r['loss'] for r in line['pair']]
        stats.update({name:1,name+'_safe':int(not any(loss)),name+'_loss':sum(loss),
                      name+'_cost':2*nxt.cost(p)})
        if name=='cycle':
            counts,damage = zip(*line['trace'],strict=True)
            check(list(damage)==loss and all(0<=i<=6 for i in counts),'逐刻复算不符')
            stats.update(pull=int(min(counts)>0),three=int(min(counts)>=3),
                         saved=int(F not in [k for _,k,_,_ in p] and not any(loss)),
                         drawn=int(any(m[1] not in v.hand for m in p)))
            stats[f'cost{nxt.cost(p)}'] += 1
    return stats


def run(jobs=6):
    totals = defaultdict(Counter)
    failures = []
    check(len(set(ORDERS))==len(ORDERS) and fit.HAND not in ORDERS,'重复牌序')
    for task,doc in nxt.blocks(OUT/'parts',TASKS,stamp(),sample,jobs):
        x,y,side,j = task
        stats = inspect(task,doc)
        for k in ('all',GROUPS[j],f'x{x}',f'y{y}','train_row' if y in fit.ROWS else 'new_row'):
            totals[k].update(stats)
        if not stats['cycle_safe']:
            failures.append(task)
    check(totals['all']['groups']==len(TASKS),'漏题')
    data.write(OUT/'verified.json',dict(id=stamp(),scores=totals,misses=failures,
               policy=data.sha(fit.OUT/'policy.json')))
    for k in ('all','held','draw','behind','neither','new_row'):
        print(k,dict(totals[k]),flush=True)


if __name__=='__main__':
    run()
