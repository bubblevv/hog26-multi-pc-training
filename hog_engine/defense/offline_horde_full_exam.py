"""All four-card hands and previews on five Horde lanes, each with seven depths and two mirrors."""
from collections import Counter, defaultdict
from itertools import product
from pathlib import Path
from random import Random

from . import data, offline_horde_cannon as fit, offline_next_wave as nxt, waves as w
from .offline_options import C,E,F,H,I,L,M,S
from .offline_review import check

base, h = fit.base,fit.h
OUT = fit.OUT/'test'
BASE = 2005000000
TASKS = tuple(product(base.cycle.LANES,range(17,24),h.ice.SIDES,range(0,len(base.VIEWS),40)))


def stamp():
    return data.signature(Path(__file__),Path(fit.__file__),Path(base.__file__),
                          Path(h.__file__),Path(base.cycle.__file__),Path(h.lessons.__file__),
                          Path(nxt.__file__),fit.OUT/'policy.json',base.OUT/'policy.json')


def deals(task):
    x,y,side,i = task
    for j,(hand,draw) in enumerate(base.VIEWS[i:i+40]):
        seed = BASE+TASKS.index(task)*40+j
        rng = Random(seed)
        first,rest = list(hand),sorted(set(range(8))-set((*hand,draw)))
        rng.shuffle(first)
        rng.shuffle(rest)
        yield h.wave(seed,(*first,draw,*rest),side,x,y,7602)


def sample(task):
    rows = []
    for d in deals(task):
        pair = w.pair(d,())
        v = nxt.public(pair)
        p = fit.respond(v)
        old = base.respond(v)
        plan = p or ()
        result = nxt.resolve(pair,plan)
        before = result if old==p else nxt.resolve(pair,old or ())
        rows.append(dict(wave=d,view=v,plan=p,pair=result,previous=old,old=before))
    return rows


def inspect(d,row):
    v = w.Public(*data.tuples(row['view']))
    check(data.tuples(row['wave'])==d and v.tick==w.DELAY and v.ready==w.DELAY
          and not v.units and not v.towers and v.seen==d.red and not v.played
          and v.hand==d.blue[:4] and v.next_card==d.blue[4] and v.mana==7977,
          '起手、费用或已知事件不符')
    p,old = fit.respond(v),base.respond(v)
    check(p==data.tuples(row['plan']) and old==data.tuples(row['previous'])
          and len(row['pair'])==len(row['old'])==2,'策略或回执不符')
    if p:
        check(fit.legal(p,v.hand,v.next_card) and h.lessons.available(v,p),'未亮出、未回手或费用不足')
    if old==p:
        check(row['old']==row['pair'],'同出牌结算不符')
    loss = [a['loss'] for a in row['pair']]
    before = [a['loss'] for a in row['old']]
    cards = [m[1] for m in p or ()]
    return Counter(groups=1,covered=int(bool(p)),zero=int(bool(p) and not any(loss)),
        before=int(bool(old) and not any(before)),prior_covered=int(bool(old)),
        cost=nxt.cost(p or ()),loss=sum(loss),prior_loss=sum(before),
        worse=sum(a>b for a,b in zip(loss,before,strict=True)),
        draw=int(v.next_card in cards),cannon=int(C in cards),spell=int(F in cards),
        cycle=int(set(cards)=={E,S}),previously_missing=int(not old))


def run(jobs=6):
    totals,misses,ids = defaultdict(Counter),[],set()
    tag = stamp()
    for task,rows in nxt.blocks(OUT/'parts',TASKS,tag,sample,jobs):
        x,y,side,i = task
        for d,r in zip(deals(task),rows,strict=True):
            stats = inspect(d,r)
            check(d.seed not in ids,'重复题号')
            ids.add(d.seed)
            name = 'train_row' if y in base.ROWS else 'new_row'
            for k in ('all',name,f'x{x}',f'y{y}',f"price{stats['cost']}",
                      'missing' if not r['previous'] else 'covered'):
                totals[k].update(stats)
            if not stats['zero']:
                misses.append(dict(task=task,seed=d.seed,plan=r['plan'],loss=[a['loss'] for a in r['pair']]))
    check(len(ids)==70*4*5*7*2,'缺少手牌或镜像')
    data.write(OUT/'verified.json',dict(id=tag,policy=data.sha(fit.OUT/'policy.json'),
               scores=totals,misses=misses))
    for k in ('all','new_row','missing'):
        print(k,dict(totals[k]),flush=True)


if __name__=='__main__':
    run()
