"""Map the 16 cells surrounding a tower, plus two deep placements, on local PC."""
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from itertools import product
from pathlib import Path

from . import data, offline_collect as pc, offline_lessons as lessons, offline_options as op, waves as w
from .offline_options import E, I, L, S
from .offline_review import check

OUT=lessons.OUT/'dig'/'verified_events'
BASE=1957000000
CELLS=tuple((x,y) for x,y in product(range(1,6),range(4,9))
            if x in (1,5) or y in (4,8))+((3,3),(3,9))
FRONT=(S,E,I,L)


def wave(index,side,j):
    seed=BASE+index*1000+j*10+side
    x,y=CELLS[index]
    return w.Wave(seed,w.deal(seed-side,FRONT),10000,
                  ((0,'goblin-drill','base',17-x if side else x,y),))


def options(x,y):
    yield ()
    points={(x,y),(x,max(1,y-1)),(x,y+1),(max(1,x-1),y),(min(x+1,5),y)}
    for u,v in sorted(points):
        for t in (49,65,76,84,97):
            yield ((t,S,u,v),)
            for delta in (15,32,49,68):
                yield ((t,S,u,v),(t+delta,E,x,y))
                yield ((t,S,u,v),(t+delta,L,x,3))
                yield ((t,I,u,v),(t+delta,S,x,y))
                yield ((t,I,u,v),(t+delta,L,x,3))
    for t in range(73,165,4):
        yield ((t,L,x,3),)
    for u in (2,3,4):
        for t in (88,99,111,122,137,150):
            for v in (1,3,4,6):
                yield ((76,S,u,y),(t,L,3,v))


def stamp():
    return data.signature(Path(__file__),Path(pc.__file__),Path(lessons.__file__),Path(op.__file__))


def train(task):
    i,side=task
    cases=w.pair(wave(i,side,0),())
    rows=[]
    for p in dict.fromkeys(options(*CELLS[i])):
        p=op.mirror(p) if side else p
        try:
            values=[pc.play(c,p) for c in cases]
        except w.Rejected:
            continue
        rows.append((p,values))
    return rows


def rank(row):
    plan,values=row
    return max(values),sum(values),sum(w.COST[k] for _,k,x,y in plan),plan


def key(d):
    _,k,form,x,y=d.red[0]
    return f'{k}-{form}-{x}-{y}'


def respond(model,public):
    if (public.tick!=21 or public.ready!=21 or public.played or len(public.seen)!=1
            or public.seen[0][0]!=0 or set(public.hand)!=set(FRONT) or public.mana!=10000):
        return None
    _,k,form,x,y=public.seen[0]
    raw=model.get(f'{k}-{form}-{x}-{y}')
    if raw is None:
        return None
    plan=data.tuples(raw)
    return plan if lessons.available(public,plan) else None


def trace(case,plan):
    case.b.load(case.snapshot)
    tick=case.now
    towers=case.initial['players'][case.seat]['tower_hp']
    dig=w.e.keys()['goblin-drill']
    moves=dict((a[0],a) for a in plan)
    hits=[]
    building=None
    spawn=None
    s=case.state()
    while w.threats(s,case.foe) or tick<=max(moves,default=0):
        check(tick<800,'钻机没有退场')
        if tick in moves:
            lessons.deploy(case,moves[tick])
        else:
            case.b.step([],1)
        tick+=1
        s=case.state()
        hp=s['players'][case.seat]['tower_hp']
        foes=[u for u in s['entities'] if u[1]==case.foe and u[4]<0 and u[7]>0]
        if building is None and any(u[3]==dig and u[2]==1 for u in foes):
            building=tick
        # Spawned goblins keep the parent card ID. A troop after the
        # building appears is a goblin, not the drill travelling underground.
        if building is not None and spawn is None and any(u[2]==0 for u in foes):
            spawn=tick
        for slot,(before,after) in enumerate(zip(towers,hp,strict=True)):
            if after<before:
                hits.append((tick,slot,before-after))
        towers=hp
    check(building is not None,'未看到钻机出土')
    # Measure the actual clean interval. Never subtract an assumed fixed amount.
    impact=[a for a in hits if building<=a[0] and (spawn is None or a[0]<spawn)]
    direct=sum(v for t,slot,v in impact)
    loss=w.e.HP-sum(towers)
    return dict(building=building,spawn=spawn,hits=hits,impact=impact,direct=direct,
                after=loss-direct,loss=loss)


def exam(task):
    i,side=task
    model=data.read(OUT/'policy.json',stamp())['model']
    rows=[]
    for j in range(1,5):
        d=wave(i,side,j)
        pair=w.pair(d,())
        plan=respond(model,pair[0].public)
        check(plan and plan==respond(model,pair[1].public),'无法复现两席选招')
        selected=[trace(c,plan) for c in pair]
        idle=[trace(c,()) for c in pair]
        rows.append(dict(wave=d,plan=plan,pair=selected,control=idle))
    return rows


def run(jobs=6):
    tag=stamp()
    tasks=list(product(range(len(CELLS)),pc.SIDES))
    def phase(fn):
        todo=[t for t in tasks if not path(fn,t).exists()]
        if todo:
            print(fn.__name__,len(todo),flush=True)
            with ProcessPoolExecutor(jobs) as pool:
                for t,rows in zip(todo,pool.map(fn,todo),strict=True):
                    data.write(path(fn,t),dict(id=tag,rows=rows))
    def path(fn,t):
        return OUT/fn.__name__/f'{t[0]:02}-{int(t[1])}.json.gz'
    phase(train)
    model={}
    for i,side in tasks:
        d=wave(i,side,0)
        rows=data.read(path(train,(i,side)),tag)['rows']
        best,loss=min(rows,key=rank)
        model[key(d)]=best
        print(CELLS[i],side,loss,sum(w.COST[k] for _,k,x,y in best),flush=True)
    dest=OUT/'policy.json'
    if dest.exists():
        check(data.read(dest,tag)['model']==model,'模型变化')
    else:
        data.write(dest,dict(id=tag,model=model))
    phase(exam)
    total=Counter()
    cells={}
    for i,side in tasks:
        rows=data.read(path(exam,(i,side)),tag)['rows']
        check(len(rows)==4,'缺验收回执')
        for j,r in enumerate(rows,1):
            d=wave(i,side,j)
            check(d==data.tuples(r['wave']) and r['plan']==model[key(d)],'出牌不同')
            check(len(r['pair'])==len(r['control'])==2,'缺少席位')
            a,b=r['pair'],r['control']
            check(all(v['spawn'] is not None and v['building']<v['spawn'] for v in b),
                  '对照局没有观察到钻机及随后哥布林')
            check(all(sum(z[2] for z in v['hits'])==v['loss'] for v in a+b),'塔损事件加总不符')
            cell=str(CELLS[i])
            counts=Counter(groups=1,zero=int(all(v['loss']==0 for v in a)),
                clean_after=int(all(v['after']==0 for v in a)),direct=sum(v['direct'] for v in a),
                extra=sum(v['after'] for v in a),idle=sum(v['loss'] for v in b),
                damage_events=sum(len(v['hits']) for v in a),cost=sum(w.COST[m[1]] for m in r['plan']),
                king=sum(sum(z[2] for z in v['impact'] if not z[1]) for v in a),
                changed_spawn=sum(x['impact']!=y['impact'] for x,y in zip(a,b,strict=True)))
            total.update(counts)
            cells.setdefault(cell,Counter()).update(counts)
    print(total,flush=True)
    data.write(OUT/'verified.json',dict(id=tag,policy=data.sha(dest),total=total,cells=cells))


if __name__=='__main__':
    run()
