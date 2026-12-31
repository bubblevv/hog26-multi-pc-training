"""Paired replays for the stable policy. All new depths use the same frozen public planner."""
from collections import Counter,defaultdict
from itertools import product
from pathlib import Path
from random import Random

from . import data, offline_horde_full_exam as prior, offline_horde_stable as fit
from . import offline_next_wave as nxt, waves as w
from .offline_options import C,E,F,H,I,L,M,S
from .offline_review import check

OUT = fit.OUT/'test'
BASE = 2010000000
TASKS = tuple(product(fit.cycle.LANES,range(17,29),fit.h.ice.SIDES,range(0,280,40)))


def stamp():
    return data.signature(Path(__file__),Path(prior.__file__),Path(fit.__file__),
                          Path(fit.base.__file__),Path(fit.h.__file__),Path(nxt.__file__),
                          Path(fit.h.lessons.__file__),fit.OUT/'policy.json',prior.OUT/'verified.json')


def deals(task):
    x,y,side,i = task
    if y in fit.DEPTHS:
        yield from prior.deals(task)
        return
    for j,(hand,draw) in enumerate(prior.base.VIEWS[i:i+40]):
        seed = BASE+TASKS.index(task)*40+j
        rng = Random(seed)
        f,r = list(hand),sorted(set(range(8))-set((*hand,draw)))
        rng.shuffle(f)
        rng.shuffle(r)
        yield fit.h.wave(seed,(*f,draw,*r),side,x,y,7602)


def sample(task):
    rows = []
    for d in deals(task):
        pair = w.pair(d,())
        v = nxt.public(pair)
        p,est = fit.trace(v)
        result = nxt.resolve(pair,p or ())
        rows.append(dict(wave=d,view=v,plan=p,est=est,pair=result))
    return rows


def previous(task):
    if task[1] not in fit.DEPTHS:
        return [None]*40
    doc = data.read(prior.OUT/'parts'/f'{prior.TASKS.index(task):04}.json.gz',prior.stamp())
    check(data.tuples(doc['task'])==task,'前轮题目错位')
    return doc['rows']


def inspect(d,r,old):
    v = w.Public(*data.tuples(r['view']))
    p = data.tuples(r['plan'])
    check(v.seen==d.red and not v.units and not v.towers and v.hand==d.blue[:4] and v.next_card==d.blue[4]
          and not v.played and v.ready==v.tick==w.DELAY and v.mana==7977 and data.tuples(r['wave'])==d
          and len(r['pair'])==2,'观察、题面或席位不符')
    est = iter(r['est'])
    check(p==fit.defend(v,lambda x,y,q:next(est)) and list(est)==[],'无法重建推演决策')
    if p:
        check(fit.base.legal(p,v.hand,v.next_card) and fit.h.lessons.available(v,p),'手牌或费用不符')
    loss = [a['loss'] for a in r['pair']]
    cards = [m[1] for m in p or ()]
    s = Counter(groups=1,covered=int(bool(p)),zero=int(bool(p) and not any(loss)),loss=sum(loss),
                cost=nxt.cost(p or ()),cannon=int(C in cards),spell=int(F in cards),musk=int(M in cards),
                cycle=int(set(cards)=={E,S}),draw=int(v.next_card in cards),probes=len(r['est']))
    if old is not None:
        check(old['wave']==r['wave'] and old['view']==r['view'],'前轮起手费用不同')
        if old['plan']==r['plan']:
            check(old['pair']==r['pair'],'相同路线结算变化')
        before = [a['loss'] for a in old['pair']]
        s.update(before=int(not any(before)),old_loss=sum(before),old_cost=nxt.cost(old['plan']),
                 worse=sum(a>b for a,b in zip(loss,before,strict=True)),
                 dropped=int(not any(before) and not s['zero']),gained=int(any(before) and s['zero']))
    return s


def run(jobs=6):
    scores,misses,seeds = defaultdict(Counter),[],set()
    tag = stamp()
    for task,rows in nxt.blocks(OUT/'parts',TASKS,tag,sample,jobs):
        x,y,side,i = task
        for d,r,old in zip(deals(task),rows,previous(task),strict=True):
            check(d.seed not in seeds and d.seed!=fit.BASE,'种子重复')
            seeds.add(d.seed)
            s = inspect(d,r,old)
            group = 'original' if old is not None else 'deeper'
            for scope in ('all',group,f'{group}/x{x}',f'y{y}',f"{group}/price{s['cost']}"):
                scores[scope].update(s)
            if not s['zero']:
                misses.append(dict(task=task,seed=d.seed,loss=s['loss'],plan=r['plan']))
    check(len(seeds)==33600,'缺少题目')
    for scope in ('original','deeper'):
        print(scope,dict(scores[scope]),flush=True)
    data.write(OUT/'verified.json',dict(id=tag,policy=data.sha(fit.OUT/'policy.json'),
               scores=scores,misses=misses))


if __name__=='__main__':
    run()
