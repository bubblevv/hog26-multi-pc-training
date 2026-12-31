"""Independent PC replays with unseen timings, both seats and the exact prior baselines."""
from collections import Counter, defaultdict
from itertools import product
from pathlib import Path

from . import data, offline_ice_hog as ice, offline_ice_relay as relay
from . import offline_ice_exam as exam, offline_ice_reserve as reserve, offline_next_wave as nxt, waves as w
from .offline_options import C,E,F,H,I,L,M,S
from .offline_review import check

OUT = reserve.OUT/'test'
BASE = 1993000000
ORDERS = ((M,C,E,S,I,F,L,H),(C,M,S,E,H,I,F,L),(E,S,M,C,L,H,F,I))
DELAYS = (68,96,138,185)
TASKS = tuple((0,*t) for t in relay.TASKS)+tuple(product((1,),ice.LANES,ice.SIDES,(16,17,21),
                                                        (3300,4200,6020),range(3)))


def stamp():
    return data.signature(Path(__file__),Path(reserve.__file__),Path(relay.__file__),
                          Path(exam.__file__),Path(ice.__file__),Path(nxt.__file__),
                          Path(ice.lessons.__file__),reserve.OUT/'policy.json',relay.OUT/'verified.json')


def deal(task):
    b,x,side,gap,mana,j=task
    if b==0:
        return relay.deal(task[1:])
    return ice.deal(BASE+TASKS.index(task)*100,ORDERS[j],x,gap,side,mana)


def attacks(task,d):
    b,x,side,gap,mana,j=task
    if b==0:
        yield from relay.attacks(task[1:],d)
        return
    for z,(dt,key,opp) in enumerate(product(DELAYS,nxt.BARRELS,ice.SIDES)):
        yield nxt.append(d._replace(seed=d.seed+z+1),key,side^opp,gap+dt)


def sample(task):
    d=deal(task)
    cases=w.pair(d,())
    v=nxt.public(cases)
    first=reserve.first(v)
    check(first,'未覆盖首手')
    a,b=relay.initial(task[1:],v)
    alone=nxt.resolve(cases,first)
    rows=[]
    for wave in attacks(task,d):
        groups={}
        lines=[]
        for p,fn in ((first,reserve.defend),(a,relay.replies.defend),(b,relay.replies.defend)):
            if p not in groups:
                groups[p]=w.pair(wave,p)
            pair=groups[p]
            seen=nxt.public(pair)
            q=fn(seen)
            check(q is not None,'追击未覆盖')
            lines.append(dict(view=seen,move=q,pair=nxt.resolve(pair,q)))
        rows.append(dict(wave=wave,lines=lines))
    return dict(wave=d,opening=v,plan=first,alone=alone,rows=rows)


def baseline(task):
    n=relay.TASKS.index(task[1:])
    doc=data.read(relay.OUT/'parts'/f'{n:04}.json.gz',relay.stamp())
    check(data.tuples(doc['task'])==task[1:],'原题错位')
    return relay.inspect(task[1:],doc['rows'])


def inspect(task,doc):
    b,x,side,gap,mana,j=task
    d=deal(task)
    v=w.Public(*data.tuples(doc['opening']))
    p=reserve.first(v)
    check(data.tuples(doc['wave'])==d and v.hand==d.blue[:4] and v.next_card==d.blue[4]
          and not v.units and not v.towers and v.seen==d.red and not v.played
          and len(doc['alone'])==2 and not any(r['loss'] for r in doc['alone'])
          and data.tuples(doc['plan'])==p and len(p)==1 and p[0][1]==C,'首波出牌或结算不符')
    if not b:
        before=baseline(task)
    else:
        check(d.blue not in reserve.ORDERS and d.blue not in [relay.deal(t).blue for t in relay.TASKS[:3]]
              and gap not in (15,20) and not set(DELAYS).intersection(reserve.DELAYS),'验收和训练重叠')
    for z,(wave,row) in enumerate(zip(attacks(task,d),doc['rows'],strict=True)):
        lines=[]
        check(wave==data.tuples(row['wave']) and p[-1][0]<wave.red[-1][0],'追击题面不同')
        for n,(opener,line) in enumerate(zip((p,*relay.initial(task[1:],v)),row['lines'],strict=True)):
            view=w.Public(*data.tuples(line['view']))
            q=data.tuples(line['move'])
            fn=relay.replies.defend if n else reserve.defend
            check(view.seen==wave.red and view.played==opener and
                  view.tick==wave.red[-1][0]+w.DELAY and not view.units and not view.towers
                  and fn(view)==q and ice.lessons.available(view,q) and len(line['pair'])==2,
                  '不能根据实际手牌和费用重现补防')
            lines.append((opener+q,line['pair']))
            if n and not b:
                check(lines[-1]==before[n-1][z],'旧记录与实际复测不同')
        yield z,wave,lines


def tally(lines):
    (p,res),(q,prev),(old,guide)=lines
    s=exam.score(p,q,res,prev)
    s.update(guide=int(not any(r['loss'] for r in guide)),guide_loss=sum(r['loss'] for r in guide),
             guide_cost=nxt.cost(old),guide_worse=sum(a['loss']>b['loss'] for a,b in zip(res,guide,strict=True)),
             better=sum(a['loss']<b['loss'] for a,b in zip(res,prev,strict=True)),
             gained=int(s['zero'] and not s['before']),dropped=int(s['before'] and not s['zero']),
             saved=int(s['cost']<s['old_cost']),higher=int(s['cost']>s['old_cost']))
    return s


def report(task_list,reader,dest,tag,inspect_row=inspect):
    scores,misses,seeds=defaultdict(Counter),[],set()
    for task,doc in reader:
        b,x,side,gap,mana,j=task
        group='original' if b==0 else 'fresh'
        for z,wave,lines in inspect_row(task,doc):
            check(wave.seed not in seeds,'重复题号')
            seeds.add(wave.seed)
            s=tally(lines)
            kind=('center-same','center-other','offset-same','offset-other')[z%4]
            for category in ('',f'/mana{mana}',f'/queue{j}',f'/lane{x}','/'+kind,
                             f'/delay{wave.red[-1][0]-gap}',f'/mana{mana}/'+kind):
                scores[group+category].update(s)
            if not s['zero'] or s['worse']:
                misses.append(dict(task=task,z=z,seed=wave.seed,
                                   loss=[[r['loss'] for r in pair] for _,pair in lines]))
    check(len(seeds)==16*len(task_list),'缺失换边题目')
    if 'original' in scores:
        old=data.read(relay.OUT/'verified.json',relay.stamp())['scores']['total']
        now=scores['original']
        check((now['before'],now['guide'],now['old_loss'],now['guide_loss'])==
              (old['zero'],old['before'],old['loss'],old['old_loss']),'基准不符')
    data.write(dest,dict(id=tag,scores=scores,misses=misses))
    for name,s in scores.items():
        if '/' not in name:
            print(name,dict(s),flush=True)


def run(jobs=10):
    tag=stamp()
    reader=nxt.blocks(OUT/'parts',TASKS,tag,sample,jobs)
    report(TASKS,reader,OUT/'verified.json',tag)


if __name__=='__main__':
    run()
