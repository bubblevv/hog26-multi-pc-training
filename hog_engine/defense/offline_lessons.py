"""Learn public-history responses for the existing Hog 2.6 guide exercises on PC."""
from concurrent.futures import ProcessPoolExecutor
from functools import lru_cache
from itertools import product
from pathlib import Path
import random

from hog_engine import skillbook, tactics
from . import data, offline_collect as pc, offline_push_fit as fit, waves as w
from .offline_options import H, M, I, C, S, E, F, L
from .offline_review import check

OUT = pc.OUT/'lessons'
START = 1951000000


@lru_cache(maxsize=1)
def book():
    merged={c.key:c for c in (*skillbook.advanced(),*skillbook.rotation_and_push())}
    check(len({c.public(side) for c in merged.values() for side in pc.SIDES})==len(merged)*2,
          '重复的公开牌局需要合并')
    return tuple(merged.values())


def start(i, right, index):
    lesson=book()[i]
    seed=START+1000*i+100*index+int(right)
    # Mirror the same deal. No seed or lesson identifier goes into choose().
    rng=random.Random(seed-int(right))
    head=list(lesson.hand)
    rest=sorted(set(range(8))-set(head))
    rng.shuffle(rest)
    head.extend(rest[:4-len(head)])
    rng.shuffle(head)
    tail=[k for k in rest if k not in head]
    if lesson.key in ('rotate','cycle'):
        tail.remove(L)
        tail.insert(0,L)
    if lesson.key=='finish':
        tail=[S,C,I,M]
    seq=lesson.public(right)
    base=seq[0][0]
    red=tuple((t-base,k,'base',x,y) for t,enemy,k,x,y in seq if enemy)
    prior=tuple((t-base,k,x,y) for t,enemy,k,x,y in seq if not enemy)
    return w.Wave(seed,tuple(head+tail),10000,red),prior


def options(lesson,right):
    base=lesson.cue[0][0]
    unique={}
    for moves in lesson.choices(right):
        shift=max(0,lesson.cue[-1][0]+w.DELAY-moves[0][0]) if moves else 0
        plan=tuple((t-base+shift,k,x,y) for t,_,k,x,y in moves)
        unique[plan]=None
    return tuple(unique)


def history(public):
    events=[(t,1,k,x,y) for t,k,form,x,y in public.seen if form=='base']
    if not events or len(events)!=len(public.seen):
        return None
    events.extend((t,0,k,x,y) for t,k,x,y in public.played)
    return tactics.visible(sorted(events))


def available(public,plan):
    if not plan:
        return True
    # Only the one preview is known. Each tap returns its own card after four others.
    hand=set(public.hand)
    queue=[public.next_card,None,None,None]
    mana=public.mana*56
    prev=public.tick
    for j,(tick,k,x,y) in enumerate(plan):
        if (k not in hand or tick<public.ready or tick<prev+int(j>0) or
                not (0<=x<18 and 0<=y<32)):
            return False
        mana=min(560000,mana+1000*(tick-prev))-w.COST[k]*56000
        if mana<0:
            return False
        prev=tick
        hand.remove(k)
        draw=queue.pop(0)
        if draw is not None:
            hand.add(draw)
        queue.append(k)
    return True


def choose(model, public):
    if (type(public.mana) is not int or not 0<=public.mana<=10000 or not public.seen or
            public.seen[-1][0]+w.DELAY!=public.tick or len(public.hand)!=4 or
            len(set((*public.hand,public.next_card)))!=5 or any(type(k) is not int or
            not 0<=k<8 for k in (*public.hand,public.next_card))):
        return None
    branch=model.get(history(public))
    if branch is None:
        return None
    for raw in branch:
        plan=tuple((public.tick+dt,k,x,y) for dt,k,x,y in raw)
        if available(public,plan):
            return plan
    return None


def deploy(c,m):
    tick,k,x,y=m
    s=pc.advance(c,tick)
    p=s['players'][c.seat]
    cid=w.e.keys()[w.ORDER[k]]
    if cid not in p['hand'] or p['elixir_milli']<w.COST[k]*1000:
        raise w.Rejected('实际手牌或费用不足')
    cmd=(c.seat,p['hand'].index(cid),*w.e.S.L.centre(x,y,c.seat))
    receipt,=c.b.step([cmd],1)
    if tuple(receipt[:3])!=(cid,0,w.START+tick):
        raise w.Rejected('点击未执行')


def simulate(c,plan,mode,right):
    if mode=='push':
        r=fit.probe(c,plan,right)
        return dict(loss=r['loss'],gain=r['gain'],hits=r['hits'],king=0,princess=r['loss'],kill=False)
    c.b.load(c.snapshot)
    for action in plan:
        deploy(c,action)
    s=c.state()
    while not s['game_over'] and any(w.e.active(s,k) or w.pending_damage(s,k) for k in (0,1)):
        check(s['tick']<w.START+3000,'单波结算超时')
        c.b.step([],32)
        s=c.state()
    ours,south=s['players'][c.seat]['tower_hp'],s['players'][c.foe]['tower_hp']
    khp=c.initial['players'][c.seat]['tower_hp'][0]
    loss=w.e.HP-sum(ours)
    king=khp-ours[0]
    return dict(loss=loss,gain=w.e.HP-sum(south),king=king if ours[0]>0 else 0,
                princess=loss-king,kill=south[1+int(right)]<=0)


def success(mode,pair,control):
    if mode=='activate':
        return all(r['king']>0 and r['princess']==0 for r in pair)
    if any(r['loss'] for r in pair):
        return False
    if mode=='guard':
        return True
    if mode=='push':
        return all(r['hits'] for r in pair)
    if mode=='finish':
        return all(r['kill'] and not old['kill'] for r,old in zip(pair,control,strict=True))
    return all(r['gain']>old['gain'] for r,old in zip(pair,control,strict=True))


def rank(mode,plan,pair,control):
    damage=[r['loss'] for r in pair]
    gain=[r['gain'] for r in pair]
    cost=sum(w.COST[m[1]] for m in plan)
    ok=success(mode,pair,control)
    if mode=='guard':
        return not ok,max(damage),sum(damage),cost,-min(gain),plan
    if mode=='activate':
        return not ok,max(r['princess'] for r in pair),cost,max(damage),plan
    if mode=='finish':
        return not ok,max(damage),cost,-min(gain),plan
    return not ok,max(damage),sum(damage),-min(gain),cost,-sum(gain),plan


def collect(args):
    i,right,index=args
    lesson=book()[i]
    wave,prior=start(i,right,index)
    cases=w.pair(wave,prior)
    check(cases[0].public==cases[1].public or cases[0].public[:7]==cases[1].public[:7],
          '选招前的可见手牌、费用、落牌不同')
    view=cases[0].public
    results=[]
    for plan in options(lesson,right):
        if not available(view,plan):
            continue
        try:
            pair=[simulate(c,plan,lesson.mode,right) for c in cases]
        except w.Rejected:
            continue
        results.append((plan,pair))
    check(results and not results[0][0],'没有不补牌对照')
    return dict(wave=wave,prior=prior,public=view,results=results)


def stamp():
    return data.signature(*(Path(m.__file__) for m in (skillbook,tactics,pc,fit)),Path(__file__))


def train(out=OUT,jobs=5):
    token=stamp()
    tasks=list(product(range(len(book())),pc.SIDES,(0,1)))
    def path(t):
        return out/'train'/f'{t[0]:02}-{int(t[1])}-{t[2]}.json.gz'
    todo=[t for t in tasks if not path(t).exists()]
    print(len(book()),'topics',len(todo),'remaining',flush=True)
    if todo:
        with ProcessPoolExecutor(jobs) as pool:
            for t,row in zip(todo,pool.map(collect,todo),strict=True):
                data.write(path(t),dict(id=token,**row))
    model={}
    count=0
    for i,right in product(range(len(book())),pc.SIDES):
        tables=[]
        for index in (0,1):
            r=data.read(path((i,right,index)),token)
            check((data.tuples(r['wave']),data.tuples(r['prior']))==start(i,right,index),'起手不符')
            tables.append({data.tuples(p):v for p,v in r['results']})
            public=data.public(r)
            count+=len(r['results'])
        score={p:tables[0][p]+tables[1][p] for p in tables[0] if p in tables[1]}
        order=sorted(score,key=lambda p:rank(book()[i].mode,p,score[p],score[()]))
        model[history(public)]=[[(t-public.tick,k,x,y) for t,k,x,y in p] for p in order]
    check(len(model)==2*len(book()),'未能唯一识别所有公开题面')
    target=out/'policy.json'
    if target.exists():
        check(data.read(target,token)['model']=={k:[[list(m) for m in plan] for plan in v]
                for k,v in model.items()},'策略无法从训练数据重建')
    else:
        data.write(target,dict(id=token,model=model))
    print('frozen',len(model),'responses',count,'paired options',flush=True)
    return data.read(target)['model']


if __name__=='__main__':
    train()
