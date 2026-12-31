"""Train opposite-lane Hog vs Lava Hound; re-observe the real hand before cycling."""
from concurrent.futures import ProcessPoolExecutor
from itertools import product
from pathlib import Path
import random

from . import data, offline_collect as pc, offline_lessons as lessons, offline_options as op, waves as w
from .offline_options import H, M, E, S, C
from .offline_review import check

OUT = lessons.OUT/'hound'
START = 1952000000
PREFIX = ((21, H, 16, 14), (145, M, 3, 14), (245, E, 3, 13))
READ = 280


def side_plan(plan, side):
    return op.mirror(plan) if side else plan


def wave(side, fourth, position, index):
    seed = START+fourth*10000+position*100+index*2+side
    rng = random.Random(seed-side)
    head = [H,M,E,fourth]
    rng.shuffle(head)
    tail = sorted(set(range(8))-set(head)-{C})
    rng.shuffle(tail)
    if fourth != C:
        tail.insert(position, C)
    return w.Wave(seed,tuple(head+tail),10000,((0,'lava-hound','base',14 if side else 3,27),))


def deals():
    for k in sorted(set(range(8))-{H,M,E}):
        for pos in ((0,) if k == C else range(4)):
            yield k,pos


def initial(public):
    if public.tick != 21 or public.ready != 21 or public.played or public.mana != 10000:
        return None
    if len(public.hand)!=4 or not {H,M,E}.issubset(public.hand):
        return None
    for side in pc.SIDES:
        if public.seen == ((0,'lava-hound','base',14 if side else 3,27),):
            return side_plan(PREFIX,side)
    return None


def follow(model, side, observation):
    tick,hand,preview,mana = observation
    if tick != READ or len(set(hand))!=4 or mana<4000:
        return None
    if C in hand:
        key='ready'
    elif S in hand and preview==C:
        key='cycle'
    else:
        return None
    return side_plan(data.tuples(model[key]),side)


def reveal(case):
    first = initial(case.public)
    check(first, '无法开始反路进攻')
    case.b.load(case.snapshot)
    for action in first:
        lessons.deploy(case,action)
    return pc.observe(case,pc.advance(case,READ))


def decide(case,model):
    opening = initial(case.public)
    if opening is None:
        return None
    observed = reveal(case)
    tail = follow(model,case.public.seen[0][3]>8,observed)
    return None if not tail else (opening+tail,observed)


def train_block(job):
    side, fourth, position = job
    d = wave(*job,0)
    pair = w.pair(d,())
    obs = [reveal(c) for c in pair]
    check(obs[0]==obs[1], '换边后第三手的补牌不一致')
    cycle = C not in obs[0][1]
    rows = []
    for t,x,y in product((300,310,320,330,340), (4,5,6,7,8), (10,11,12,13)):
        tail = (((280,S,3,13),) if cycle else ()) + ((t,C,x,y),)
        plan = side_plan(PREFIX+tail,side)
        result = [lessons.simulate(c,plan,'trade',side) for c in pair]
        rows.append((tail,result))
    return dict(wave=d,observed=obs[0],cycle=cycle,rows=rows)


def stamp():
    return data.signature(Path(__file__),Path(pc.__file__),Path(lessons.__file__),Path(op.__file__))


def train(out=OUT,jobs=5):
    token=stamp()
    tasks=[(r,k,p) for r in pc.SIDES for k,p in deals()]
    def path(t):
        return out/'train'/f'{int(t[0])}-{t[1]}-{t[2]}.json.gz'
    todo=[t for t in tasks if not path(t).exists()]
    if todo:
        with ProcessPoolExecutor(jobs) as pool:
            for t,doc in zip(todo,pool.map(train_block,todo),strict=True):
                data.write(path(t),dict(id=token,**doc))
    table={'ready':{},'cycle':{}}
    for t in tasks:
        r=data.read(path(t),token)
        check(data.tuples(r['wave'])==wave(*t,0),'天狗训练手牌变化')
        group=table['cycle' if r['cycle'] else 'ready']
        for plan,pair in r['rows']:
            check(len(pair)==2, '缺少换边')
            group.setdefault(data.tuples(plan),[]).extend(pair)
    model={}
    for key,group in table.items():
        valid={p:v for p,v in group.items() if len(v)==(16 if key=='cycle' else 52)
               and all(a['loss']==0 and a['gain']>0 for a in v)}
        check(valid, '未能跨起手复现防天狗')
        def rank(plan):
            t,k,x,y=plan[-1]
            neighbors=sum((*plan[:-1],(t+dt,k,x+dx,y+dy)) in valid
                          for dt,dx,dy in ((10,0,0),(-10,0,0),(0,1,0),(0,-1,0),(0,0,1),(0,0,-1)))
            return -neighbors,-min(r['gain'] for r in valid[plan]),plan
        model[key]=min(valid,key=rank)
        print(key,len(valid),model[key],rank(model[key]),flush=True)
    path=out/'policy.json'
    if path.exists():
        check(data.tuples(data.read(path,token)['model']['ready'])==model['ready']
              and data.tuples(data.read(path,token)['model']['cycle'])==model['cycle'],'补防选择变化')
    else:
        data.write(path,dict(id=token,model=model))
    return model


if __name__=='__main__':
    train()
