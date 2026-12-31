"""Check what the cheaper ice-Hog defense actually leaves for a surprise Barrel."""
from collections import Counter, defaultdict
from itertools import product
from pathlib import Path

from . import data, offline_ice_hog as ice, offline_ice_support as fit
from . import offline_ice_exam as exam, offline_escort_exam as replies
from . import offline_next_wave as nxt, waves as w
from .offline_options import C,E,F,H,I,L,M,S
from .offline_review import check

BASE = 1988000000
OUT = exam.OUT/'relay'
QUEUES = ((I,F,H,L), (H,I,L,F), (L,F,I,H))
TIMES = (65,93,133,191)
TASKS = tuple(product(ice.LANES,ice.SIDES,(14,18,19), (3300,4200,6020),range(3)))


def stamp():
    return data.signature(Path(__file__),Path(fit.__file__),Path(ice.__file__),Path(replies.__file__),
                          Path(nxt.__file__),Path(exam.__file__),fit.OUT/'policy.json',
                          replies.relay.budget.OUT/'policy.json')


def deal(task):
    x,side,gap,mana,i = task
    order = ((E,M,C,S),(S,C,E,M),(C,E,S,M))[i] + QUEUES[i]
    return ice.deal(BASE+TASKS.index(task)*100,order,x,gap,side,mana)


def attacks(task,d):
    for j,(dt,key,other) in enumerate(product(TIMES,nxt.BARRELS,ice.SIDES)):
        yield nxt.append(d._replace(seed=d.seed+j+1),key,task[1]^other,task[2]+dt)


def initial(task,view):
    plan = fit.respond(view)
    old = ice.action(((21,S,3,11),(31,C,6,11)), task[2],task[1])
    check(plan and len(plan)==1 and plan[0][1]==C and fit.lessons.available(view,old),
          '基线或候选无法实际支付')
    return plan,old


def sample(task):
    d = deal(task)
    cases = w.pair(d,())
    view = nxt.public(cases)
    rows = []
    for plan in initial(task,view):
        alone = nxt.resolve(cases,plan)
        answers = []
        for wave in attacks(task,d):
            pair = w.pair(wave,plan)
            v = nxt.public(pair)
            p = replies.defend(v)
            answers.append(dict(wave=wave,view=v,move=p,pair=nxt.resolve(pair,p)))
        rows.append(dict(plan=plan,alone=alone,answers=answers))
    return dict(wave=d,view=view,rows=rows)


def inspect(task,r):
    d = deal(task)
    view = w.Public(*data.tuples(r['view']))
    check(data.tuples(r['wave'])==d and view.seen==d.red and not view.played
          and view.tick==task[2]+w.DELAY and view.hand==d.blue[:4] and view.next_card==d.blue[4],
          '首波起手不符')
    result = []
    for p,row in zip(initial(task,view),r['rows'],strict=True):
        check(p==data.tuples(row['plan']) and len(row['alone'])==2 and
              not any(v['loss'] for v in row['alone']),'首波没有同时守住')
        lines = []
        for wave,a in zip(attacks(task,d),row['answers'],strict=True):
            v = w.Public(*data.tuples(a['view']))
            q = data.tuples(a['move'])
            check(data.tuples(a['wave'])==wave and v.played==p and v.seen==wave.red
                  and p[-1][0]<wave.red[-1][0] and v.tick==wave.red[-1][0]+w.DELAY
                  and q==replies.defend(v) and len(a['pair'])==2, '接桶指令无法复现')
            lines.append((p+q,a['pair']))
        result.append(lines)
    return result


def run(jobs=8):
    tag = stamp()
    scores,misses,seeds = defaultdict(Counter),[],set()
    for task,r in nxt.blocks(OUT/'parts',TASKS,tag,sample,jobs):
        now,old = inspect(task,r)
        for z,(wave,(p,pair),(q,base)) in enumerate(zip(attacks(task,deal(task)),now,old,strict=True)):
            check(wave.seed not in seeds, '重复题号')
            seeds.add(wave.seed)
            s = exam.score(p,q,pair,base)
            s.update(bones=int(any(k==S for _,k,x,y in p[1:])),
                     saved=int(nxt.cost(p)<nxt.cost(q)),empty=int(len(p)==1),
                     old_empty=int(len(q)==2),recovered=int(s['zero'] and not s['before']))
            key,side = nxt.identify(wave.red[-1])
            for bucket in ('total',key,key+('-same' if task[1]==side else '-opposite'),
                           str(task[3]), 'queue'+str(task[4]),'delay'+str(TIMES[z//4])):
                scores[bucket].update(s)
            if not s['zero']:
                misses.append(dict(task=task,z=z,seed=wave.seed,loss=[v['loss'] for v in pair]))
    check(len(seeds)==1728,'漏测追击')
    data.write(OUT/'verified.json',dict(id=tag,scores=scores,misses=misses,
                                        policy=data.sha(fit.OUT/'policy.json')))
    print(dict(scores['total']),misses[:2])


if __name__=='__main__':
    run()
