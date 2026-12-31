"""Fresh, matched replay of the four earlier batches plus new hands and timing windows."""
from collections import Counter, defaultdict
from functools import lru_cache
from itertools import product
from pathlib import Path

from . import data, offline_barrel_support as fit, offline_barrel_exam as old
from . import offline_next_wave as nxt, waves as w
from .offline_options import C,E,F,H,I,L,M,S
from .offline_review import check

OUT = fit.OUT/'test'
BASE = 2015000000
DELAYS = (61,90,137,193)
ORDERS = ((E,M,C,S,I,L,H,F),(S,E,C,M,H,F,I,L),(M,C,S,E,L,I,H,F))
EXTRA = tuple(product((4,),old.ice.LANES,old.ice.SIDES,(15,19,22),
                       (3300,4200,5020,6020),range(3)))
TASKS = old.TASKS+EXTRA
BLOCKS = tuple(dict.fromkeys(t[:4] for t in TASKS))
NAMES = (*old.NAMES,'heldout')


def stamp():
    return data.signature(Path(__file__),Path(fit.__file__),Path(old.__file__),
                          Path(fit.fit.__file__),Path(fit.old.__file__),Path(fit.edge.__file__),
                          Path(fit.ice.lessons.__file__),Path(nxt.__file__),
                          fit.fit.OUT/'policy.json',fit.edge.OUT/'policy.json',old.OUT/'verified.json')


def tasks(block):
    return (t for t in TASKS if t[:4]==block)


def deal(t):
    if t[0]!=4:
        return old.deal(t)
    _,x,side,gap,mana,j = t
    return old.ice.deal(BASE+EXTRA.index(t)*100,ORDERS[j],x,gap,side,mana)


def attacks(t,d):
    if t[0]!=4:
        yield from old.attacks(t,d)
        return
    for z,(dt,key,other) in enumerate(product(DELAYS,nxt.BARRELS,old.ice.SIDES)):
        yield nxt.append(d._replace(seed=d.seed+z+1),key,t[2]^other,t[3]+dt)


def play(t):
    d = deal(t)
    field = w.pair(d,())
    v = nxt.public(field)
    start = fit.first(v)
    alone = nxt.resolve(field,start)
    rows = []
    for wave in attacks(t,d):
        pair = w.pair(wave,start)
        view = nxt.public(pair)
        p,q,initial,probes = fit.trace(view)
        result = nxt.resolve(pair,p)
        prev = result if p==q else nxt.resolve(pair,q)
        rows.append(dict(wave=wave,view=view,move=p,old=q,initial=initial,probes=probes,
                         pair=result,prev=prev))
    return dict(task=t,wave=d,view=v,start=start,alone=alone,rows=rows)


def sample(block):
    return [play(t) for t in tasks(block)]


@lru_cache(1)
def old_tag():
    return old.stamp()


def previous(block):
    if block[0]==4:
        return [None]*len(list(tasks(block)))
    idx = old.BLOCKS.index(block)
    doc = data.read(old.OUT/'parts'/f'{idx:04}.json.gz',old_tag())
    check(data.tuples(doc['task'])==block,'旧分块错位')
    return doc['rows']


def verify(t,doc,prior):
    d = deal(t)
    v = w.Public(*data.tuples(doc['view']))
    start = fit.first(v)
    check(data.tuples(doc['task'])==t and data.tuples(doc['wave'])==d and v.seen==d.red
          and not v.units and not v.towers and v.hand==d.blue[:4] and v.next_card==d.blue[4]
          and start==data.tuples(doc['start']) and len(start)==1 and not v.played
          and len(doc['alone'])==2 and not any(s['loss'] for s in doc['alone']), '首手或单波有误')
    if prior:
        for name in ('wave','view','start','alone'):
            check(prior[name]==doc[name], '单波与原题不符')
    for z,(wave,r) in enumerate(zip(attacks(t,d),doc['rows'],strict=True)):
        view = w.Public(*data.tuples(r['view']))
        p,q = data.tuples(r['move']),data.tuples(r['old'])
        check(data.tuples(r['wave'])==wave and view.seen==wave.red and view.played==start
              and view.tick==wave.red[-1][0]+w.DELAY and not view.units and not view.towers
              and len(r['pair'])==len(r['prev'])==2 and start[0][0]<wave.red[-1][0],'追击顺序或席位有误')
        fit.old.verify(view,q,r['initial'])
        probes = iter(r['probes'])
        check(p==fit.choose(view,q,lambda m:next(probes)) and not list(probes)
              and fit.old.allowed(view,p),'新策略无法重建')
        if prior:
            row = prior['rows'][z]
            check(row['view']==r['view'] and row['wave']==r['wave'] and row['move']==r['old']
                  and row['pair']==r['prev'],'与原题不同')
        if p==q:
            check(r['pair']==r['prev'],'同招异分')
        before = [a['loss'] for a in r['prev']]
        loss = [a['loss'] for a in r['pair']]
        stats = Counter(groups=1,before=int(not any(before)),zero=int(not any(loss)),
                        old_loss=sum(before),loss=sum(loss),old_cost=nxt.cost(start+q),cost=nxt.cost(start+p),
                        old_gain=sum(a['gain'] for a in r['prev']),gain=sum(a['gain'] for a in r['pair']),
                        worse=sum(a>b for a,b in zip(loss,before,strict=True)),
                        better=sum(a<b for a,b in zip(loss,before,strict=True)),
                        changed=int(q!=p),dropped=int(not any(before) and any(loss)),
                        gained=int(any(before) and not any(loss)),
                        probes=len(r['probes']),forecast_error=int(bool(r['probes']) and r['probes'][0]!=before))
        yield z,wave,stats,loss,before


def run(jobs=7):
    tag = stamp()
    data.read(old.OUT/'verified.json',old_tag())
    check(not set(ORDERS).intersection(old.deal(t).blue for t in old.TASKS),'重复牌序')
    check(not set(DELAYS).intersection((*old.DELAYS,*old.prior.DELAYS,*old.prior.exam.DELAYS,
        *old.prior.relay.TIMES,*fit.fit.TRAIN,*(z for a in fit.old.old.WINDOWS for z in a))), '重复追击间隔')
    counts,seeds,misses,changes = defaultdict(Counter),set(),[],[]
    for block,docs in nxt.blocks(OUT/'parts',BLOCKS,tag,sample,jobs):
        for t,doc,prior in zip(tasks(block),docs,previous(block),strict=True):
            group = NAMES[t[0]]
            for z,wave,stats,loss,before in verify(t,doc,prior):
                check(wave.seed not in seeds and wave.seed!=fit.old.BASE,'种子冲突')
                seeds.add(wave.seed)
                k = ('same','other','offset-same','offset-other')[z%4]
                for scope in (group, 'original-four' if prior else 'new-timings',
                              f'{group}/mana{t[4]}', f'{group}/{k}',f'{group}/lane{t[1]}',
                              f'{group}/delay{wave.red[-1][0]-t[3]}'):
                    counts[scope].update(stats)
                entry = dict(seed=wave.seed,task=t,z=z,loss=loss,before=before)
                if any(loss):
                    misses.append(entry)
                if stats['changed']:
                    changes.append(entry)
    check(len(seeds)==9216, '缺测')
    for group in ('original-four','new-timings'):
        print(group,dict(counts[group]),flush=True)
    data.write(OUT/'verified.json',dict(id=tag,planner=fit.stamp(),scores=counts,
               misses=misses,changes=changes))


if __name__=='__main__':
    run()
