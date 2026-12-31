"""Original + regression + unseen arrival windows. All policies share the same first observation."""
from collections import Counter, defaultdict
from itertools import product
from pathlib import Path

from . import data, offline_ice_verify as exam, offline_ice_margin as fit
from . import offline_ice_hog as ice, offline_ice_relay as relay, offline_next_wave as nxt, waves as w
from .offline_options import C,E,F,H,I,L,M,S
from .offline_review import check

OUT=fit.OUT/'test'
BASE=1997000000
DELAYS=(66,94,134,188)
ORDERS=((M,E,S,C,I,F,H,L),(S,M,E,C,H,I,L,F),(E,C,M,S,L,F,H,I))
TASKS=exam.TASKS+tuple(product((2,),ice.LANES,ice.SIDES,(14,17,21),(3300,4200,6020),range(3)))
NAMES=('original','regression','unseen')


def stamp():
    return data.signature(Path(__file__),*(Path(m.__file__) for m in
                          (exam,fit,fit.fit,relay,nxt,ice,ice.lessons)),
                          fit.OUT/'policy.json',exam.OUT/'verified.json')


def deal(task):
    b,x,side,gap,mana,j=task
    if b<2:
        return exam.deal(task)
    return ice.deal(BASE+TASKS.index(task)*100,ORDERS[j],x,gap,side,mana)


def attacks(task,d):
    b,x,side,gap,mana,j=task
    if b<2:
        yield from exam.attacks(task,d)
        return
    for z,(dt,key,other) in enumerate(product(DELAYS,nxt.BARRELS,ice.SIDES)):
        yield nxt.append(d._replace(seed=d.seed+z+1),key,side^other,gap+dt)


def prior(task):
    n=exam.TASKS.index(task)
    doc=data.read(exam.OUT/'parts'/f'{n:04}.json.gz',exam.stamp())
    check(data.tuples(doc['task'])==task,'前轮分块错位')
    return doc['rows']


def score_view(cases,fn):
    v=nxt.public(cases)
    q=fn(v)
    check(q is not None and ice.lessons.available(v,q),'无法执行接桶')
    return dict(view=v,move=q,pair=nxt.resolve(cases,q))


def sample(task):
    b=task[0]
    d=deal(task)
    cases=w.pair(d,())
    v=nxt.public(cases)
    p=fit.fit.first(v)
    alone=nxt.resolve(cases,p)
    rows=[]
    for wave in attacks(task,d):
        cases=w.pair(wave,p)
        lines=[score_view(cases,fit.defend)]
        if b==2:
            lines.append(score_view(cases,fit.fit.defend))
            for q in relay.initial(task[1:],v):
                lines.append(score_view(w.pair(wave,q),relay.replies.defend))
        rows.append(dict(wave=wave,lines=lines))
    return dict(wave=d,opening=v,plan=p,alone=alone,rows=rows)


def inspect(task,doc):
    b,x,side,gap,mana,j=task
    d=deal(task)
    v=w.Public(*data.tuples(doc['opening']))
    p=fit.fit.first(v)
    check(data.tuples(doc['wave'])==d and v.hand==d.blue[:4] and v.next_card==d.blue[4]
          and v.seen==d.red and not v.played and not v.units and not v.towers and
          data.tuples(doc['plan'])==p and len(doc['alone'])==2 and
          not any(r['loss'] for r in doc['alone']),'未守住无追击题')
    if b<2:
        old=prior(task)
        check(doc['alone']==old['alone'] and doc['opening']==old['opening'],'首手回执不符')
        archive=list(exam.inspect(task,old))
    for z,(wave,row) in enumerate(zip(attacks(task,d),doc['rows'],strict=True)):
        check(data.tuples(row['wave'])==wave and p[-1][0]<wave.red[-1][0],'题面不符')
        def read(line,fn,opening):
            view=w.Public(*data.tuples(line['view']))
            q=data.tuples(line['move'])
            check(view.played==opening and view.seen==wave.red and view.tick==wave.red[-1][0]+w.DELAY
                  and not view.units and not view.towers and q==fn(view) and len(line['pair'])==2
                  and ice.lessons.available(view,q),'可见信息不能重建决策')
            return opening+q,line['pair']
        cur=read(row['lines'][0],fit.defend,p)
        if b<2:
            check(archive[z][:2]==(z,wave) and row['lines'][0]['view']==old['rows'][z]['lines'][0]['view'],
                  '两轮题目或手牌费用不同')
            previous=archive[z][2]
        else:
            check(len(row['lines'])==4 and row['lines'][0]['view']==row['lines'][1]['view'],
                  '缺少对照或手牌不一致')
            previous=[read(row['lines'][1],fit.fit.defend,p)]
            previous.extend(read(line,relay.replies.defend,plan) for line,plan in
                            zip(row['lines'][2:],relay.initial(task[1:],v),strict=True))
        if previous[0][0]==cur[0]:
            check(previous[0][1]==cur[1],'相同动作结算不一致')
        yield z,wave,(cur,*previous)


def run(jobs=7):
    check(set(DELAYS).isdisjoint((*relay.TIMES,*exam.DELAYS,*fit.fit.DELAYS,
          *(t for group in fit.WINDOWS for t in group))),'新出桶时机重复')
    orders={exam.deal(task).blue for task in exam.TASKS}
    check(set(ORDERS).isdisjoint(orders.union(fit.fit.ORDERS,{fit.ORDER})),'起手顺序重复')
    tag=stamp()
    scores,misses,seeds=defaultdict(Counter),[],set()
    for task,doc in nxt.blocks(OUT/'parts',TASKS,tag,sample,jobs):
        b,x,side,gap,mana,j=task
        for z,d,lines in inspect(task,doc):
            check(d.seed not in seeds,'题号重复')
            seeds.add(d.seed)
            cur,prev,basic,guide=lines
            s=exam.tally([cur,basic,guide])
            compare=exam.exam.score(cur[0],prev[0],cur[1],prev[1])
            s.update(prior=compare['before'],prior_loss=compare['old_loss'],prior_cost=compare['old_cost'],
                     prior_worse=compare['worse'],prior_drop=int(compare['before'] and not s['zero']))
            kind=('center-same','center-other','offset-same','offset-other')[z%4]
            for key in ('',f'/mana{mana}',f'/queue{j}',f'/lane{x}',f'/delay{d.red[-1][0]-gap}',
                        '/'+kind,f'/mana{mana}/'+kind):
                scores[NAMES[b]+key].update(s)
            if not s['zero']:
                misses.append(dict(task=task,z=z,seed=d.seed,
                                   loss=[[r['loss'] for r in pair] for _,pair in lines]))
    check(len(seeds)==5184,'漏题')
    for name in NAMES:
        print(name,dict(scores[name]),flush=True)
    data.write(OUT/'verified.json',dict(id=tag,scores=scores,misses=misses,policy=data.sha(fit.OUT/'policy.json')))


if __name__=='__main__':
    run()
