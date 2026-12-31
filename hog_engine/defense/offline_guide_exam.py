"""Blind deck permutations for the guide exercises. PC only; no client required."""
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from functools import lru_cache
from itertools import product
from pathlib import Path
import random

from . import data, offline_collect as pc, offline_drills as drills, offline_hound as hound
from . import offline_lessons as lessons, offline_mastery as practice, waves as w
from .offline_options import H, E, F, L, S, C, I, M
from .offline_review import check

OUT = lessons.OUT/'exam'
BASE = 1953000000
N = 8


@lru_cache(maxsize=None)
def orders(i):
    course = lessons.book()[i]
    excluded = {lessons.start(i,False,j)[0].blue for j in (0,1)}
    if course.key=='lava':
        excluded.update(hound.wave(False,k,p,0).blue for k,p in hound.deals())
    rng = random.Random(BASE+i)
    values = []
    while len(values)<N:
        rest = sorted(set(range(8))-set(course.hand))
        rng.shuffle(rest)
        take = 4-len(course.hand)
        head = list(course.hand)+rest[:take]
        rng.shuffle(head)
        tail = rest[take:]
        if course.key in ('rotate','cycle'):
            tail.remove(L)
            tail.insert(0,L)
        if course.key=='finish':
            tail = [S,C,I,M]
        order = tuple(head+tail)
        if order not in excluded and order not in values:
            values.append(order)
    return tuple(values)


def scenario(i,side,j):
    sample,prior = lessons.start(i,side,0)
    return sample._replace(blue=orders(i)[j],seed=BASE+100*i+2*j+side),prior


@lru_cache(maxsize=1)
def models():
    return (data.read(practice.OUT/'policy.json')['model'],
            data.read(drills.OUT/'policy.json',drills.stamp())['model'],
            data.read(hound.OUT/'policy.json',hound.stamp())['model'])


def stamp():
    return data.signature(Path(__file__),*(Path(m.__file__) for m in (lessons,practice,drills,hound)),
                          *(m.OUT/'policy.json' for m in (practice,drills,hound)))


def route(case):
    old,model,lava=models()
    if hound.initial(case.public):
        return hound.decide(case,lava)
    return practice.choose(model,case.public),None


def trial(i,side,j):
    wave,prior=scenario(i,side,j)
    cases=w.pair(wave,prior)
    view=cases[0].public
    check(view[:7]==cases[1].public[:7], '换边手牌、费用或可见事件不同')
    prev=practice.choose(models()[0],view)
    plan,reveal=route(cases[0])
    check((plan,reveal)==route(cases[1]) and prev==practice.choose(models()[0],cases[1].public),
          '换边改变公开选招')
    check(plan is not None and prev is not None, '未知题面')
    mode=lessons.book()[i].mode
    def play(p):
        return [lessons.simulate(c,p,mode,side) for c in cases]
    control=play(())
    old=play(prev)
    current=play(plan) if plan!=prev else old
    return dict(wave=wave,prior=prior,public=view[:7],reveal=reveal,prev=prev,plan=plan,
                control=control,old=old,pair=current)


def run_group(task):
    i,side=task
    return [trial(i,side,j) for j in range(N)]


def records(out=OUT):
    token=stamp()
    for i,course in enumerate(lessons.book()):
        for side in pc.SIDES:
            rows=data.read(out/f'{i:02}-{int(side)}.json.gz',token)['rows']
            check(len(rows)==N,'有漏测或重复')
            for j,row in enumerate(rows):
                wave,prior=scenario(i,side,j)
                check((data.tuples(row['wave']),data.tuples(row['prior']))==(wave,prior),'验收题面变更')
                public=w.Public(*data.tuples(row['public']),(),())
                check(public.seen==wave.red and public.played==prior and public.tick==wave.red[-1][0]+w.DELAY,
                      '可见出牌不符')
                old,model,lava=models()
                check(practice.choose(old,public)==data.tuples(row['prev']),'旧策略不符')
                if course.key=='lava':
                    observation=data.tuples(row['reveal'])
                    hand=set(wave.blue[:7])-{H,M,E}
                    check(set(observation[1])==hand and observation[2]==wave.blue[7],'第三手后的真实补牌不同')
                    plan=hound.initial(public)+hound.follow(lava,side,observation)
                else:
                    check(row['reveal'] is None, '多余观察')
                    plan=practice.choose(model,public)
                check(plan==data.tuples(row['plan']), '验收决策无法复现')
                for k in ('control','old','pair'):
                    check(len(row[k])==2 and all(0<=v['loss']<=w.e.HP and 0<=v['gain']<=w.e.HP
                          and v['king']>=0 and v['princess']>=0 for v in row[k]), '回执不完整')
                yield i,side,j,course,row


def verify(out=OUT):
    seen=set()
    total=Counter()
    scores={}
    for i,side,j,c,r in records(out):
        old,new=(lessons.success(c.mode,r[k],r['control']) for k in ('old','pair'))
        seed=r['wave'][0]
        check(seed not in seen,'重复种子')
        seen.add(seed)
        delta=Counter(groups=1,old=int(old),passed=int(new),worse=int(old and not new),
                      more_loss=sum(b['loss']>a['loss'] for a,b in zip(r['old'],r['pair'],strict=True)),
                      old_loss=sum(a['loss'] for a in r['old']),loss=sum(a['loss'] for a in r['pair']),
                      old_cost=sum(w.COST[m[1]] for m in r['prev']),cost=sum(w.COST[m[1]] for m in r['plan']),
                      changed=int(r['prev']!=r['plan']))
        if r['reveal']:
            delta['cycle']=int(len(r['plan'])==5)
        total.update(delta)
        scores.setdefault(c.key,Counter()).update(delta)
    check(len(seen)==N*2*len(lessons.book()), '验收记录数不符')
    misses={k:v['groups']-v['passed'] for k,v in scores.items() if v['groups']!=v['passed']}
    doc=dict(id=stamp(),engine=w.e.S.L.VERSION,policies=[data.sha(m.OUT/'policy.json')
             for m in (practice,drills,hound)],total=total,scores=scores,misses=misses,
             complete=len(scores)-len(misses),previous=sum(v['old']==v['groups'] for v in scores.values()))
    print(total,misses,doc['previous'],doc['complete'],flush=True)
    data.write(out/'verified.json',doc)
    return doc


def exam(out=OUT,jobs=6):
    token=stamp()
    def path(t):
        return out/f'{t[0]:02}-{int(t[1])}.json.gz'
    todo=[t for t in product(range(len(lessons.book())),pc.SIDES) if not path(t).exists()]
    print('PC guide exam',len(todo),'remaining blocks',flush=True)
    if todo:
        with ProcessPoolExecutor(jobs) as pool:
            for n,(t,rows) in enumerate(zip(todo,pool.map(run_group,todo),strict=True),1):
                data.write(path(t),dict(id=token,rows=rows))
                if n%16==0:
                    print(n,'/',len(todo),flush=True)
    verify(out)


if __name__=='__main__':
    exam()
