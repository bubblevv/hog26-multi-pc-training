"""Independent Hog connection and full-wave checks with frozen escort openings."""
from collections import Counter,defaultdict
from functools import lru_cache
from itertools import product
from pathlib import Path

from . import data, offline_escort_recheck as prev, offline_escort_guard as guard
from . import offline_escort_angles as aim, offline_escort as escort, offline_escort_exam as old
from . import offline_next_wave as nxt, waves as w
from .offline_review import check

OUT = aim.OUT/'check'
BASE = 1982000000
THIRD = ((33,22),(38,21),(45,22),(47,21),(57,22),(61,21),(66,22),(69,21))
DROPS = (*product(escort.DEFENSES,THIRD), ('none',(0,0)))
TIMES = (116,144,194,249)
DEALS = tuple(product(range(3),range(2),(False,True),range(len(DROPS))))
TASKS = (*prev.TASKS,*((2,t) for t in DEALS))
NAMES = ('paired','new','held')


@lru_cache(maxsize=1)
def stamp():
    return data.signature(Path(__file__), *(Path(m.__file__) for m in
        (aim,prev,guard,old,escort,nxt)), aim.OUT/'policy.json',guard.OUT/'policy.json',
        prev.OUT/'verified.json')


def deal(task):
    if task[0]==2:
        return guard.deal(task[1],DROPS,BASE,16)
    return prev.deal(task)


def waves(task,d):
    _,(_,_,side,_) = task
    if task[0]==2:
        for i,tick in enumerate(TIMES):
            for k in range(4):
                yield guard.bucket(d,side,tick,i,k)
    else:
        yield from prev.waves(task,d)


def lag(d):
    selected = guard.commit(d.blue[:4],d.blue[4],d.mana)
    check(selected in (0,old.model()['delay']),'无先手')
    return selected


def sample(task):
    _,(_,_,side,_) = task
    d = deal(task)
    delay = lag(d)
    first = aim.start(side,delay)
    if d.red:
        pair = w.pair(d,first)
        view = nxt.public(pair)
        p = aim.reinforce(view,delay)
        plan = first+p
        isolated = nxt.resolve(pair,p)
    else:
        view,plan,isolated = None,first,None
    # The earlier two batches have full matched receipts from both choices.
    routes = [(view,plan,isolated)]
    if task[0]==2:
        routes.append(guard.opening(d,side,delay))
    rows = []
    for v,moves,alone in routes:
        answers = []
        for wave in waves(task,d):
            pair = w.pair(wave,moves)
            obs = nxt.public(pair)
            play = guard.defend(obs)
            answers.append(dict(wave=wave,view=obs,defense=play,pair=nxt.resolve(pair,play)))
        rows.append(dict(view=v,plan=moves,isolated=alone,answers=answers))
    return dict(wave=d,rows=rows)


@lru_cache(maxsize=1)
def previous_tag():
    return data.read(prev.OUT/'verified.json',prev.stamp())['id']


def previous(task,d):
    row = data.read(prev.OUT/'parts'/f'{prev.TASKS.index(task):04}.json.gz',previous_tag())['rows']
    check(data.tuples(row['wave'])==d,'基线牌序有误')
    r = row['rows'][int(bool(lag(d)))]
    answers = []
    for a in r['answers']:
        v = w.Public(*data.tuples(a['view']))
        move,pair = prev.resolve(v,a)[1]
        answers.append(dict(wave=a['wave'],view=a['view'],defense=move,pair=pair))
    return dict(r,answers=answers)


def inspect(task,d,row,new):
    side = task[1][2]
    delay = lag(d)
    first = aim.start(side,delay) if new else escort.opening(side,delay)
    plan = data.tuples(row['plan'])
    hits = None
    if d.red:
        v = w.Public(*data.tuples(row['view']))
        p = aim.reinforce(v,delay) if new else old.reinforce(v,delay)
        check(v.seen==d.red and v.played==first and first[-1][0]<d.red[0][0] and plan==first+p,
              '进攻提前查看解牌')
        hits = [escort.hit_count(s['gain']) for s in row['isolated']]
        check(len(hits)==2,'单波结果不全')
    else:
        check(plan==first and row['view'] is None and row['isolated'] is None,'空路误判')
    answers = []
    for wave,a in zip(waves(task,d),row['answers'],strict=True):
        v = w.Public(*data.tuples(a['view']))
        p = data.tuples(a['defense'])
        check(data.tuples(a['wave'])==wave and v.seen==wave.red and v.played==plan and
              plan[-1][0]<wave.red[-1][0] and guard.defend(v)==p and len(a['pair'])==2,
              '接桶使用了隐藏信息或回执不全')
        answers.append((plan+p,a['pair']))
    return hits,answers


def evaluate(task,r):
    d = deal(task)
    check(data.tuples(r['wave'])==d,'验收波次改变')
    new = r['rows'][0]
    base = previous(task,d) if task[0]!=2 else r['rows'][1]
    return inspect(task,d,new,True),inspect(task,d,base,False)


def run(jobs=7):
    check(not {t for t,y in THIRD}.intersection((*aim.TICKS,*(t for t,y in (*old.TEST,*prev.NEW))))
          and not set(TIMES).intersection((*guard.TRAIN,*prev.BUCKETS,173,241)),'第三组时机重复')
    counts,misses,ids = defaultdict(Counter),[],set()
    for task,r in nxt.blocks(OUT/'parts',TASKS,stamp(),sample,jobs):
        d = deal(task)
        (hits,now),(before,base) = evaluate(task,r)
        split = NAMES[task[0]]
        total = counts[split]
        if hits:
            total.update(isolated=1,hog_both=int(min(hits)>0),old_both=int(min(before)>0),
                         hits=sum(hits),old_hits=sum(before),fewer_hits=sum(a<b for a,b in zip(hits,before)))
            if min(hits)==0:
                misses.append(dict(task=task,isolated=hits))
        for z,(wave,(p,pair),(q,control)) in enumerate(zip(waves(task,d),now,base,strict=True)):
            check(wave.seed not in ids,'种子重复')
            ids.add(wave.seed)
            score = guard.report(p,pair)
            score.update(old_zero=int(not any(s['loss'] for s in control)),
                         old_loss=sum(s['loss'] for s in control),old_cost=nxt.cost(q),
                         old_damage=sum(s['gain'] for s in control),
                         less=sum(a['gain']<b['gain'] for a,b in zip(pair,control)),
                         worse=sum(a['loss']>b['loss'] for a,b in zip(pair,control)))
            total.update(score)
            if not score['zero']:
                misses.append(dict(task=task,z=z,seed=wave.seed,loss=[s['loss'] for s in pair]))
    check(len(ids)==624+3744+len(DEALS)*len(TIMES)*4,'验收题数错误')
    print(dict(counts),'misses',len(misses),misses[:4],flush=True)
    data.write(OUT/'verified.json',dict(id=stamp(),scores=counts,misses=misses,
                                        policy=data.sha(aim.OUT/'policy.json')))


if __name__=='__main__':
    run()
