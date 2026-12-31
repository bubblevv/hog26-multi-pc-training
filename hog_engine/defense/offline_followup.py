"""Test the reserved Log or Cannon against a live third card after a Hog counter."""
from concurrent.futures import ProcessPoolExecutor
from itertools import product
from pathlib import Path

from . import data, offline_collect as pc, offline_options as op, offline_pressure as rule
from . import offline_transition as change, offline_push as push, offline_push_fit as fit
from . import offline_transition_exam as exam, offline_pressure_exam as base, waves as w
from .offline_options import H, C, L
from .offline_review import check

OUT = change.OUT/'followup'
LAGS = (2, 24, 64)
START = 1948000000


def setups():
    return product(range(len(rule.CELLS)), (0,2), pc.SIDES, rule.COUNTERS, pc.SIDES)


def setup(n, task):
    i, h, right, first, side = task
    start = base.opening(4000+n,(i,h,5000,right))
    _, *args = op.wave(first,side,(),0).red[0]
    return start._replace(seed=START+n*100, red=(*start.red, (31 if h==0 else 73,*args)))


def incoming(wave, first, launch):
    choices = ('barrel','offset') if rule.COUNTERS[first]==C else ('hog','air')
    for j,(key,side,lag) in enumerate(product(choices,pc.SIDES,LAGS),1):
        _, *args = op.wave(key,side,(),0).red[0]
        yield key, wave._replace(seed=wave.seed+j,red=(*wave.red,(launch+lag,*args)))


def answer(model, public):
    if (len(public.seen)!=3 or len(public.played)!=2 or public.played[1][1]!=H or
            public.seen[2][0]<=public.played[1][0] or public.played[0][1] not in (C,L)):
        return ()
    keep = C if public.played[0][1] == L else L
    if keep not in public.hand:
        return ()
    reply = rule.defend(model,public._replace(seen=public.seen[::2]))
    return reply if reply and reply[0][1]==keep else ()


def fight(wave, plan, model):
    rows = []
    for c in w.pair(wave,plan):
        move = answer(model,c.public)
        check(move,'预留解牌没有回手或不匹配')
        c.b.load(c.snapshot)
        ignored = fit.finish(c)
        c.b.load(c.snapshot)
        pc.tap(c,move[0])
        result = fit.finish(c)
        rows.append((move,c.public.hand,c.public.mana,ignored,result))
    check(rows[0][:3]==rows[1][:3],'换边动作、手牌或余费不同')
    return dict(wave=wave,move=rows[0][0],held=rows[0][1],mana=rows[0][2],
                idle=[s[3] for s in rows],reply=[s[4] for s in rows])


def block(args):
    n, task, model = args
    wave = setup(n,task)
    check(exam.opening(wave,task[2],model)==(), '低费起手应先防')
    start = change.resolve(wave,task[2],model,())
    plan = start['plans'][0]
    check(len(plan)==2 and plan==start['plans'][1] and not max(start['loss']), '先防后攻未达标')
    rows = [fight(next_wave,plan,model) for _,next_wave in incoming(wave,task[3],plan[1][0])]
    return dict(start=wave,info=start,rows=rows)


def summary(rows):
    def stats(key):
        return dict(safe=sum(not any(loss for loss,_ in r[key]) for r in rows),
                    clean=sum(all(not loss and gain for loss,gain in r[key]) for r in rows),
                    loss=sum(a for r in rows for a,_ in r[key]), gain=sum(b for r in rows for _,b in r[key]))
    return dict(pairs=len(rows),ignore=stats('idle'),respond=stats('reply'),
                worse=sum(a[0]>b[0] for r in rows for a,b in zip(r['reply'],r['idle'],strict=True)),
                missed=[r['wave'][0] for r in rows if any(loss or not gain for loss,gain in r['reply'])])


def audit(out=OUT, jobs=5):
    file=change.OUT/'policy.json'
    model=data.read(file)['model']
    stamp=data.signature(Path(__file__),file,*(Path(m.__file__) for m in (pc,op,rule,change,push,fit,base,exam)))
    tasks=list(setups())

    def path(n):
        return out/'exam'/f'{n:03}.json.gz'

    todo=[(i,t,model) for i,t in enumerate(tasks) if not path(i).exists()]
    print('third card blocks',len(todo),flush=True)
    if todo:
        with ProcessPoolExecutor(jobs) as pool:
            for i,(t,doc) in enumerate(zip(todo,pool.map(block,todo),strict=True),1):
                data.write(path(t[0]),dict(id=stamp,**doc))
                if i%12==0:
                    print(i,len(todo),flush=True)
    groups={k:[] for k in rule.COUNTERS}
    ids=set()
    for n,task in enumerate(tasks):
        doc=data.read(path(n),stamp)
        wave=setup(n,task)
        check(wave==data.tuples(doc['start']),'起手、牌序、费用或开局威胁有变')
        first=doc['info']
        exam.validate(dict(wave=wave,topic=task[3],early=[],new=first),wave,task[3],task[2],model)
        plan=data.tuples(first['plans'][0])
        check(plan==data.tuples(first['plans'][1]) and len(plan)==2,'反打必须固定')
        for (key,next_wave),row in zip(incoming(wave,task[3],plan[1][0]),doc['rows'],strict=True):
            check(next_wave==data.tuples(row['wave']) and next_wave.seed not in ids,'重复或不一致')
            ids.add(next_wave.seed)
            t=next_wave.red[-1][0]+w.DELAY
            keep=rule.COUNTERS[key]
            view=w.Public(t,t,tuple(row['held']),None,row['mana'],next_wave.red,plan,(),())
            check(len(row['held'])==4 and set(row['held'])==set(next_wave.blue[:6])-{plan[0][1],H},
                  '补防时的手牌不符')
            check(keep in row['held'] and row['mana']>=w.COST[keep]*1000 and
                  answer(model,view)==data.tuples(row['move']) and row['move'][0][1]==keep,'余费或响应不符')
            check(all(len(row[k])==2 and all(len(p)==2 and min(p)>=0 for p in row[k])
                      for k in ('reply','idle')),'两席缺测')
            groups[key].append(row)
    total=summary([r for group in groups.values() for r in group])
    print({k:v for k,v in total.items() if k!='missed'},flush=True)
    data.write(out/'verified.json', dict(id=stamp,policy=data.sha(file),total=total,
               topics={k:summary(group) for k,group in groups.items()}))


if __name__=='__main__':
    audit()
