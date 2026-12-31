"""Re-evaluate a frozen reserve policy with matched historical and new deals."""
import json
from dataclasses import replace

from . import duel, native_lesson, skillbook, tactic_exam as exam, tactic_reserve as reserve
from . import tactic_review as review, tactic_series as series, tactic_specialist as specialist
from . import tactic_train as tr, tactics as t

# First 68 reproduce the matched v7/v8 comparison. Different historical
# collections have their own controls. New deals reuse no historical seeds.
HISTORY=(
    ('v7/old',60,(78,95,115,84,99,132)),
    ('v7/repeat',82,(77,81,89,94,101,107,112,117,122,129,137,143)),
    ('v7/fresh',0,(79,85,87,92,98,102,106,109,116,121,124,127,131,135,139,142)),
    ('v8/fresh',16,(91,97,103,108,110,114,119,120,126,128,133,134,140,141)),
    ('v5/fresh',70,(76,82,88,93,100,105,111,118,123,130,138,144)),
)
NEW_START=30
NEW_GAPS=(77,78,75,80,83,86,90,96,104,113,125,136,145)
FULL_BATCHES=((43,(77,78,92,75,80,83,86)),(53,(90,96,104,113,125,136,145)))


def refit(root,*,complete=False,conn=None):
    model=specialist.build(root)
    out=root/('v10' if complete else 'v9')
    follow=reserve.fit(root/'v9/fit',model['base'],model['follow'],conn,
                       complete_path=out/'fit' if complete else None)
    duel.check(follow is not None,'尚无通过训练的双路首波')
    model['follow']=follow
    frozen=out/'specialist.json'
    if conn is not None and not frozen.exists():
        tr.save(frozen,model)
    duel.check(model==json.loads(frozen.read_bytes()),'候选与训练回执不符')
    return model


def verify(case,right,d,row,model,save=True):
    """Check both decisions, duration, public events, and separate seat outcomes."""
    a,b=case.public(right)
    first,second=series.expected(model['base'],(a,b),d.order,save,model['follow'])
    duel.check(row['save'] is save and row['seed']==d.seed and row['order']==d.order
               and row['policy']==duel.digest([model['base'],model['follow']])
               and row['observed']==list(map(list,(a,*first,b)))
               and row['plan']==list(map(list,second)),'两波回执动作、起手或策略不符')
    for idle in (False,True):
        replay=native_lesson.pack(case,row,wait=idle)
        duel.check(replay['games'][0]['end']==case.duration,'两波回执提前结束')
    if save:
        duel.check(first and all(m[2]!=t.L for m in first) and len(second)==1
                   and second[0][2]==t.L,'未留滚木或未实际接桶')
    scores=list(map(tr.score,row['pair']))
    ok=reserve.clean((scores,row['remaining']))
    return dict(passed=ok,damage=[s[0] for s in scores],cost=sum(t.COST[k] for _,_,k,*_ in first+second))


def matched(root,model,conn=None,*,full=False,out=None,edge_only=False):
    """Do not overwrite an old lesson or count a repeated deal as a new test."""
    path=(out or root/'v9')/'matched'
    if conn is not None:
        path.mkdir(parents=True,exist_ok=True)
    cases=skillbook.series()
    results=[]
    first_seen={}
    old_models={}
    for index in ([1,0,2,3] if full and not edge_only else [1]):
        c=cases[index]
        for folder,start,gaps in (HISTORY if full else HISTORY[:3]):
            version=folder.split('/')[0]
            if version not in old_models:
                old_models[version]=dict(base=model['base'],follow=json.loads(
                    (root/version/'response.json').read_bytes()))
            for right in (False,True):
                for i,gap in enumerate(gaps,start):
                    case=replace(c,cue=(c.cue[0],(gap,*c.cue[1][1:])))
                    d=t.deal(case,right,'test',i)
                    prior=json.loads((root/folder/f'{d.seed}-1.json').read_bytes())
                    target=path/f'{d.seed}.json'
                    if conn is not None and not target.exists():
                        row=series.play(case,right,d,conn,model['base'],True,model['follow'])
                        tr.save(target,row)
                    row=json.loads(target.read_bytes())
                    current=verify(case,right,d,row,model)
                    duel.check(exam.prediction(model,row,two=True),'统一入口与连续决策不一致')
                    signature=(right,tuple(sorted(d.order[0][:4])))
                    opener=row['observed'][1:-1]
                    duel.check(first_seen.setdefault(signature,opener)==opener,'首波使用了未公开的信息')
                    duel.check(all(row[k]==prior[k] for k in ('seed','order','permutation','save'))
                               and all(row['observed'][j]==prior['observed'][j] for j in (0,-1)),
                               '对照双方起手、换边映射或敌方动作不同')
                    old=verify(case,right,d,prior,old_models[version])
                    results.append(dict(seed=d.seed,side=right,key=c.key,gap=gap,source=folder,
                                        previous=old,current=current))
            print('matched',c.key,folder,len(results),sum(r['current']['passed'] for r in results),flush=True)
    if conn is not None:
        tr.save(path/('same68.json' if not full else 'edge.json' if edge_only else 'gang.json'),results)
    return results


def fresh(root,model,conn=None,*,publish=False,path=None,start=NEW_START,gaps=NEW_GAPS):
    path=path or root/'v9/fresh'
    rows=series.run(path,model['base'],conn,False,model['follow'],start=start,gaps=gaps)
    for r in rows:
        data=json.loads((path/f"{r['seed']}-1.json").read_bytes())
        duel.check(exam.prediction(model,data,two=True),'统一选招入口未能重现两波')
        if conn and publish and (r['seed']%100==start or
                                (r['key']=='series-1' and r['seed']%100==start+1)):
            case=next(c for c in skillbook.series() if c.key==r['key'])
            r['reserve']['matches']=review.publish(case,data,conn)
    if conn and publish:
        tr.save(path/'published.json',rows)
    return rows

