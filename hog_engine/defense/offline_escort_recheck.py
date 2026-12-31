"""PC Hog escort regression, shifted defender ticks and unseen Barrel timings."""
from collections import Counter
from itertools import product
from pathlib import Path

from . import data, offline_escort_guard as guard, offline_escort_exam as old
from . import offline_escort as escort, offline_next_wave as nxt, offline_collect as pc, waves as w
from .offline_review import check

OUT = guard.OUT/'check'
BASE = 1980000000
NEW = ((30,21),(34,22),(41,21),(49,22),(55,21),(67,22))
DROPS = (*product(escort.DEFENSES, NEW), ('none',(0,0)))
BUCKETS = (122,138,158,184,216,254)
TASKS = tuple(product(range(2), old.TASKS))


def stamp():
    return data.signature(Path(__file__),Path(guard.__file__),Path(old.__file__),
                          guard.OUT/'policy.json',old.OUT/'verified.json',Path(nxt.__file__))


def deal(task):
    fresh,base = task
    if not fresh:
        return old.setup(base)
    return guard.deal(base,DROPS,BASE,10)


def waves(task,d):
    fresh,(_,j,side,_) = task
    if fresh:
        for n,at in enumerate(BUCKETS):
            for k in range(4):
                yield guard.bucket(d,side,at,n,k)
    else:
        for k in range(4):
            yield old.bucket(d,j,side,k)


def trial(task):
    _,(_,j,side,n) = task
    d = deal(task)
    rows = []
    for lag in (0,old.model()['delay']):
        view,plan,isolated = guard.opening(d,side,lag)
        answers = []
        for wave in waves(task,d):
            cases = w.pair(wave,plan)
            v = nxt.public(cases)
            plans = (old.defend(v),guard.defend(v))
            answers.append(dict(wave=wave,view=v,
                values=[(p,nxt.resolve(cases,p)) for p in dict.fromkeys(plans)]))
        rows.append(dict(lag=lag,view=view,plan=plan,isolated=isolated,answers=answers))
    return dict(wave=d,rows=rows)


def select(d):
    args = d.blue[:4],d.blue[4],d.mana
    lag = guard.commit(*args)
    check(lag in (0,old.model()['delay']),'未覆盖起手')
    return dict(policy=(int(bool(lag)),1), previous=(int(bool(old.commit(*args))),0),
                wait=(0,1), always=(1,1))


def original(task,tag):
    return data.read(old.OUT/'parts'/f'{old.TASKS.index(task[1]):04}.json.gz',tag)['rows']


def resolve(v,answer):
    plans = old.defend(v),guard.defend(v)
    values = {data.tuples(p):pair for p,pair in answer['values']}
    check(set(plans)==set(values) and all(len(pair)==2 for pair in values.values()),'缺失防守路线')
    return [(p,values[p]) for p in plans]


def verify(task,r,baseline):
    fresh,(_,j,side,n) = task
    d = deal(task)
    check(data.tuples(r['wave'])==d and d.blue!=guard.deal(task[1]).blue,'错用训练起手')
    if fresh:
        check(d.blue!=old.setup(task[1]).blue,'复用旧题')
    routes = []
    for rid,(lag,row) in enumerate(zip((0,old.model()['delay']),r['rows'],strict=True)):
        plan = guard.check_first(d,side,lag,row)
        hits = [escort.hit_count(s['gain']) for s in row['isolated']] if d.red else None
        if baseline:
            prior = baseline['rows'][rid]
            check(all(prior[key]==row[key] for key in ('lag','view','plan','isolated')),'首次结算改变')
        choices = []
        for z,(wave,a) in enumerate(zip(waves(task,d),row['answers'],strict=True)):
            v = w.Public(*data.tuples(a['view']))
            check(data.tuples(a['wave'])==wave and v.seen==wave.red and v.played==plan
                  and plan[-1][0]<wave.red[-1][0] and v.tick==wave.red[-1][0]+w.DELAY,'提前读取飞桶')
            both = resolve(v,a)
            if baseline:
                prev = prior['answers'][z]
                check(prev['wave']==a['wave'] and prev['view']==a['view'] and
                      (data.tuples(prev['defense']),prev['pair'])==both[0],'旧题回执不符')
            choices.append(both)
        routes.append((plan,hits,choices))
    return routes


def run(jobs=8):
    tag = stamp()
    check(not set(t for t,y in NEW).intersection(t for t,y in (*escort.DROPS,*old.TEST)) and
          not set(BUCKETS).intersection((*guard.TRAIN,173,241)),'验收时机重复')
    orig_tag = old.stamp()
    scores,misses,ids,openings = {},[],set(),{}
    for task,r in nxt.blocks(OUT/'parts',TASKS,tag,trial,jobs):
        fresh,(i,j,side,n) = task
        split = 'new' if fresh else 'paired'
        d = deal(task)
        actions = select(d)
        visible = (tuple(sorted(d.blue[:4])),d.blue[4],d.mana)
        check(actions==openings.setdefault(visible,actions),'同起手提前换招')
        rows = verify(task,r,None if fresh else original(task,orig_tag))
        ranges = [split,split+'-'+('ready','low','no_small')[i],split+'-'+(d.red[0][1] if d.red else 'none')]
        for name,(a,b) in actions.items():
            plan,hits,choices = rows[a]
            if hits:
                for key in ranges:
                    s = scores.setdefault(key,{}).setdefault(name,Counter())
                    s.update(isolated=1,hog_both=int(min(hits)>0),hog_hits=sum(hits))
        for z,wave in enumerate(waves(task,d)):
            check(wave.seed not in ids,'验收种子重复')
            ids.add(wave.seed)
            previous = rows[actions['previous'][0]][2][z][0][1]
            for name,(a,b) in actions.items():
                plan,hits,choices = rows[a]
                p,pair = choices[z][b]
                score = guard.report(p,pair)
                score.update(cost=nxt.cost(plan),worse=sum(x['loss']>y['loss'] for x,y in zip(pair,previous)),
                             less=sum(x['gain']<y['gain'] for x,y in zip(pair,previous)))
                if name=='policy' and not score['zero']:
                    misses.append(dict(seed=wave.seed,task=task,index=z,plan=plan,defense=p,
                                       loss=[s['loss'] for s in pair]))
                for key in (*ranges,split+'-'+str(wave.red[-1][0])):
                    scores.setdefault(key,{}).setdefault(name,Counter()).update(score)
    check(len(ids)==len(old.TASKS)*4*(1+len(BUCKETS)),'验收数量有误')
    for key in ('paired','new'):
        print(key,scores[key],flush=True)
    print('misses',len(misses),misses[:3],flush=True)
    data.write(OUT/'verified.json',dict(id=tag,policy=data.sha(guard.OUT/'policy.json'),
                                        scores=scores,misses=misses))


if __name__=='__main__':
    run()
