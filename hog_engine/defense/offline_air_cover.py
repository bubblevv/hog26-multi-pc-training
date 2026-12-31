"""Early cover for the fixed Musketeer vs Balloon. Keep the original late exam separate."""
from concurrent.futures import ProcessPoolExecutor
from itertools import permutations, product
from pathlib import Path
import random

from . import data, offline_collect as pc, offline_lessons as lessons, offline_options as op, waves as w
from .offline_options import H, M, I, S, E, F, C, L
from .offline_review import check

OUT=lessons.OUT/'cover'
BASE=1956000000
SUPPORT=(E,C,F)


def mirror(p,side):
    return op.mirror(p) if side else p


def branch(hand,preview):
    if len(set((*hand,preview)))!=5 or not {H,I}.issubset(hand):
        return None
    for k in SUPPORT:
        if k in hand:
            return k,False
    if S in hand and preview in SUPPORT:
        return preview,True
    return None


def decide(observed,model,side):
    tick,hand,preview,mana=observed
    b=branch(hand,preview)
    if tick!=42 or not b or mana<6000:
        return None
    k,cycle=b
    return mirror(data.tuples(model[str(k)+str(int(cycle))]),side)


def observe(wave,side):
    # Give the controller only the first enemy play; the second is not visible yet.
    first=mirror(((21,M,4,10),),side)
    d=w.prefix(wave,1)
    check(d.red[0]==(0,'balloon','base',14 if side else 3,17) and M in d.blue[:4],
          '不是桥头气球或手里没有火枪手')
    observations=[]
    for c in w.pair(d,()):
        c.b.load(c.snapshot)
        lessons.deploy(c,first[0])
        observations.append(pc.observe(c,pc.advance(c,42)))
    check(observations[0]==observations[1], '同一手牌换边后观察不同')
    return first,observations[0]


def scenario(order,side,seed,t=113):
    return w.Wave(seed,order,10000,((0,'balloon','base',14 if side else 3,17),
                                  (t,'ice-spirit','base',13 if side else 4,26)))


def options(k,cycle):
    targets={E:((3,9),(3,10),(4,11)),C:((7,11),(6,11),(7,12)),F:((3,13),(3,14),(3,15))}
    for at,(x,y) in product((46,54,62,70,78),targets[k]):
        yield (((42,S,14,2),) if cycle else ())+((at,k,x,y),)


def offense(view,side):
    if (view.seen[-1][1:]!=('ice-spirit','base',13 if side else 4,26) or
        not {I,H}.issubset(view.hand) or view.tick!=view.seen[-1][0]+w.DELAY):
        return ()
    # Ice Golem covers the surviving Musketeer. Wait for the Hog's four elixir.
    t=view.tick
    dt=max(12,((6000-view.mana)*56+999)//1000)
    return mirror(((t,I,3,14),(t+dt,H,1,14)),side)


def train_job(task):
    k,cycle,side=task
    head=(M,H,I,S,L,k) if cycle else (M,H,I,k,L,S)
    order=head+tuple(sorted(set(range(8))-set(head)))
    d=scenario(order,side,BASE+k*100+cycle*2+side)
    first,obs=observe(d,side)
    check(branch(obs[1],obs[2])==(k,cycle),'分支不匹配')
    rows=[]
    for raw in options(k,cycle):
        prior=first+mirror(raw,side)
        try:
            cases=w.pair(d,prior)
            attacks=[offense(c.public,side) for c in cases]
            check(attacks[0]==attacks[1],'反攻选招不同')
            scores=[lessons.simulate(c,a,'trade',side) for c,a in zip(cases,attacks,strict=True)]
            controls=[lessons.simulate(c,(),'trade',side) for c in cases]
        except w.Rejected:
            continue
        rows.append((raw,scores,controls))
    return dict(wave=d,obs=obs,rows=rows)


def stamp():
    return data.signature(Path(__file__),Path(lessons.__file__),Path(pc.__file__),Path(op.__file__))


def train(out=OUT,jobs=5):
    token=stamp()
    tasks=list(product(SUPPORT,pc.SIDES,pc.SIDES))
    def path(t):
        k,c,r=t
        return out/'train'/f'{k}-{int(c)}-{int(r)}.json.gz'
    todo=[t for t in tasks if not path(t).exists()]
    if todo:
        with ProcessPoolExecutor(jobs) as pool:
            for task,row in zip(todo,pool.map(train_job,todo),strict=True):
                data.write(path(task),dict(id=token,**row))
    model={}
    for k,cycle in product(SUPPORT,pc.SIDES):
        viable={}
        for side in pc.SIDES:
            for plan,pair,controls in data.read(path((k,cycle,side)),token)['rows']:
                if lessons.success('trade',pair,controls):
                    viable.setdefault(data.tuples(plan),[]).extend(s['gain'] for s in pair)
        order=sorted((p for p,s in viable.items() if len(s)==4),
                     key=lambda p:(-min(viable[p]),-sum(viable[p]),p))
        print(k,cycle,len(order),order[:1],flush=True)
        check(order,'缺少两路都能保护火枪手的动作')
        model[str(k)+str(int(cycle))]=order[0]
    dest=out/'policy.json'
    if dest.exists():
        check({k:data.tuples(v) for k,v in data.read(dest,token)['model'].items()}==model,'训练不可复现')
    else:
        data.write(dest,dict(id=token,model=model))
    return model


def deal(j,side,t):
    # Use all five possible fourth cards and all 24 queue permutations.
    tail=tuple(permutations((E,C,F,S,L)))[j]
    head=list((H,M,I,tail[0]))
    seed=BASE+10000+t*1000+j*2
    random.Random(seed).shuffle(head)
    if head[:3]==[M,H,I]:
        head[0],head[1]=head[1],head[0]
    return scenario(tuple(head)+tail[1:],side,seed+side,t)


def trial(task):
    wave=deal(*task)
    _,side,_=task
    model=data.read(OUT/'policy.json',stamp())['model']
    first,obs=observe(wave,side)
    prior=first+decide(obs,model,side)
    cases=w.pair(wave,prior)
    plan=offense(cases[0].public,side)
    check(plan and plan==offense(cases[1].public,side),'反打决策不同')
    def pair(p):
        return [lessons.simulate(c,p,'trade',side) for c in cases]
    baseline=w.pair(wave,first)
    late=[lessons.simulate(c,plan,'trade',side) for c in baseline]
    return dict(wave=wave,obs=obs,prior=prior,plan=plan,control=pair(()),pair=pair(plan),
                without_ice=pair(plan[-1:]),late=late)


def run(jobs=5):
    model=train(jobs=jobs)
    token=stamp()
    target=OUT/'policy.json'
    tasks=list(product(range(120),pc.SIDES,(113,102,124)))
    def path(t):
        return OUT/'exam'/f'{t[0]:03}-{int(t[1])}-{t[2]}.json.gz'
    todo=[t for t in tasks if not path(t).exists()]
    if todo:
        with ProcessPoolExecutor(jobs) as pool:
            for task,row in zip(todo,pool.map(trial,todo,chunksize=4),strict=True):
                data.write(path(task),dict(id=token,**row))
    scores={}
    for task in tasks:
        _,side,t=task
        r=data.read(path(task),token)
        check(data.tuples(r['wave'])==deal(*task),'防空牌序不同')
        p=decide(data.tuples(r['obs']),model,side)
        check(p==data.tuples(r['prior'][1:]),'补防计划不同')
        stats=scores.setdefault(t,dict(groups=0,passed=0,late=0,cycle=0,ice_better=0))
        stats['groups']+=1
        stats['cycle']+=int(len(p)==2)
        stats['passed']+=int(lessons.success('trade',r['pair'],r['control']))
        stats['late']+=int(all(v['loss']==0 for v in r['late']))
        stats['ice_better']+=int(lessons.success('trade',r['pair'],r['without_ice']))
    print(scores,flush=True)
    data.write(OUT/'verified.json',dict(id=token,policy=data.sha(target),scores=scores))


if __name__=='__main__':
    run()
