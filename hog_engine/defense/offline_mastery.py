"""Second pass on PC skillbook misses. Rank by two deals and both seats, never by exam seeds."""
from concurrent.futures import ProcessPoolExecutor
from itertools import product
from pathlib import Path

from . import data, offline_lessons as lessons, offline_collect as pc, offline_options as op, waves as w
from .offline_options import H,M,I,C,S,E,F,L
from .offline_review import check

OUT = lessons.OUT/'practice'


def extras(key):
    if key=='rotate':
        # S/E/I/Log cycle the Hog. The returned Hog is public from our own play.
        for order,x,t in product(((S,E),(E,S)),(0,1,3,14,16,17),(350,380,410)):
            yield ((45,order[0],8,6),(75,order[1],3,14),(110,I,3,14),(158,L,3,14),(t,H,x,14))
    if key=='rg':
        for t,x,y in product((21,26,34,40),(6,7,8,9),(10,11,12)):
            for b,d in ((S,32),(E,40),(M,50)):
                yield ((t,C,x,y),(t+d,b,3,11 if b!=M else 8))
            for at in (45,68,88):
                yield ((t,C,x,y),(at,S,3,14),(at+23,E,4,13))
    if key=='pigs':
        for t,x,y in product((21,24,29,35),(2,3,4),(11,12,13,14,15)):
            for d in (3,18,30):
                yield ((t,F,x,y),(t+d,L,3,7))
                yield ((t,C,6,11),(t+d,F,x,y))
    if key=='trick':
        for t,x,y in product(range(31,57,2),(1,2,3),(1,2,3,4)):
            yield ((t,L,x,y),)
    if key in ('drill','drill-back'):
        for t,x,y,dt in product((25,36,46,60),(2,3,4),(7,8,9),(16,42,76)):
            yield ((t,S,x,y),(t+dt,L,3,5))
            yield ((t,I,x,y),(t+dt,E,3,6),(t+dt+30,L,3,5))
    if key in ('golem','lava'):
        for t,x,y,d in product((42,80,115,155,200),(1,3,5,7),(9,12),(20,48,82)):
            yield ((21,H,16,14),(t,M,x,y),(t+d,C,8,12) if key=='golem' else (t+d,E,3,13))
            if key=='golem':
                yield ((21,H,16,14),(t,C,7,12),(t+d,M,x,y))
    if key=='hog-kite':
        for t,x,y,dt in product((21,30,38,47,58),(6,8,9,10,12,14),(11,13,14),(5,22,39)):
            yield ((t,H,x,y),(t+dt,S,4,11))
            yield ((t,S,6,11),(t+dt,H,x,y))
    if key=='kite-loon':
        for t,x,y in product((134,141,152,170),(6,8,10,12),(9,11,13)):
            yield ((t,I,x,y),(t+10,H,1,14))
            yield ((t,H,x,y),(t+24,I,3,14))
    if key=='cycle':
        for x,t,k,y in product((0,3,14,17),(364,395,435),(C,M,S),(8,11,13)):
            yield ((t,H,x,14),(t+30,k,5,y))
            yield ((t,k,5,y),(t+75,H,x,14))
    if key=='finish':
        for x,t,z in product((0,1,3),(1161,1201,1240),(14,12,10)):
            yield ((t,H,x,14),(t+24,F,3,25),(t+68,L,3,14),(t+92,S,z,11))
            yield ((t,E,z,11),(t+8,H,x,14),(t+126,F,3,25),(t+161,L,3,14))
    if key in ('push-high','push-mid','push-deep'):
        for x,y,k,z,t in product((0,1),(12,13,14),(E,S),(1,2,3),(21,26,30)):
            yield ((t,k,z,13),(t+5,H,x,y))


def legal(view,plan):
    if lessons.available(view,plan):
        return True
    if not (len(plan)==5 and len(view.played)==1 and view.played[0][1]==H and
            view.tick-view.played[0][0]>=21 and plan[-1][1]==H and
            H not in view.hand and H!=view.next_card and
            len({m[1] for m in plan})==5 and lessons.available(view,plan[:-1])):
        return False
    # A single prior Hog followed by four different cards. No hidden draws
    # need to be predicted. Stay conservative about the card return delay.
    if plan[-1][0]<plan[-2][0]+21:
        return False
    balance=view.mana*56
    last=view.tick
    for tick,k,x,y in plan:
        balance=min(560000,balance+1000*(tick-last))-56000*w.COST[k]
        last=tick
        if balance<0:
            return False
    return True


def choose(model,view):
    if lessons.choose(model,view) is None:
        return None
    for raw in model[lessons.history(view)]:
        plan=tuple((view.tick+t,k,x,y) for t,k,x,y in raw)
        if legal(view,plan):
            return plan
    return None


def supplement(job):
    i,right=job
    course=lessons.book()[i]
    existing=set(lessons.options(course,right)) if course.key!='rotate' else set()
    raw=tuple(dict.fromkeys((*extras(course.key),*(lessons.options(course,False) if course.key=='rotate' else ()))))
    pairs=[w.pair(*lessons.start(i,right,j)) for j in (0,1)]
    results=[]
    for p in raw:
        plan=op.mirror(p) if right else p
        if plan in existing or not all(legal(a[0].public,plan) for a in pairs):
            continue
        try:
            values=[lessons.simulate(c,plan,course.mode,right) for group in pairs for c in group]
        except w.Rejected:
            continue
        results.append((plan,values))
    return results


def fit(out=OUT,jobs=6):
    tag=data.signature(Path(__file__),lessons.OUT/'policy.json',Path(op.__file__))
    tasks=[(i,r) for i,c in enumerate(lessons.book()) if next(extras(c.key),None) for r in pc.SIDES]
    def path(t):
        return out/'train'/f'{t[0]:02}-{int(t[1])}.json.gz'
    todo=[t for t in tasks if not path(t).exists()]
    print('training',len(tasks),'topics/lanes, remaining',len(todo),flush=True)
    if todo:
        with ProcessPoolExecutor(jobs) as pool:
            for task,r in zip(todo,pool.map(supplement,todo),strict=True):
                data.write(path(task),dict(id=tag,results=r))
                print(task,len(r),flush=True)
    model={}
    score=[]
    token=lessons.stamp()
    for i,side in product(range(len(lessons.book())),pc.SIDES):
        course=lessons.book()[i]
        base=[]
        for j in (0,1):
            row=data.read(lessons.OUT/'train'/f'{i:02}-{int(side)}-{j}.json.gz',token)
            check((data.tuples(row['wave']),data.tuples(row['prior']))==lessons.start(i,side,j),'训练起手不同')
            base.append({data.tuples(p):v for p,v in row['results']})
        table={p:v+base[1][p] for p,v in base[0].items() if p in base[1]}
        if (i,side) in tasks:
            for p,v in data.read(path((i,side)),tag)['results']:
                check(len(v)==4,'缺少训练席位')
                table[data.tuples(p)]=v
        order=sorted(table,key=lambda p:lessons.rank(course.mode,p,table[p],table[()]))
        v=data.public(row)
        model[lessons.history(v)]=[[[t-v.tick,k,x,y] for t,k,x,y in p] for p in order]
        top=order[0]
        score.append(dict(key=course.key,right=side,options=len(order),best=top,results=table[top],
                          passed=lessons.success(course.mode,table[top],table[()])))
    check(len(model)==len(lessons.book())*2,'缺少策略分支')
    dest=out/'policy.json'
    if dest.exists():
        check(data.read(dest,tag)['model']==model,'训练分支变化')
    else:
        data.write(dest,dict(id=tag,model=model))
    data.write(out/'summary.json',score)
    print('training misses',[(r['key'],r['right']) for r in score if not r['passed']],flush=True)
    return model


if __name__=='__main__':
    fit()
