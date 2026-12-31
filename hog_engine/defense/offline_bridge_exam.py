"""Retest the learned bridge opening, plus independent mirror Hog timings."""
from itertools import product
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from . import data, offline_bridge as bridge, offline_transition as change, offline_collect as pc
from . import offline_options as op, offline_pressure as rule, offline_pressure_exam as base
from . import offline_transition_exam as exam, offline_push as push, offline_push_fit as fit, waves as w
from .offline_review import check

OUT = bridge.OUT


def extra(n,task):
    i,h,_,right=task
    start=base.opening(7000+n,(i,h,(5400,5720,6240,7400,8100,9300)[base.MANA.index(task[2])],right))
    for j,t in enumerate(bridge.HELD):
        cue=(t,'hog-rider','base',3 if right else 14,17)
        yield start._replace(seed=1950000000+n*100+j,red=(*start.red,cue))


def scripts(n,task):
    for tag,topic,wave in exam.all_waves(n,task):
        yield tag,topic,wave
    for wave in extra(n,task):
        yield 'held','hog',wave


def for_phase(models, early):
    """Bridge training only covers an immediate opening. Keep the tested post-clear route."""
    return models[1] if early else models[0]


def batch(args):
    n,task,models=args
    rows=[]
    for tag,topic,wave in scripts(n,task):
        p,q=[exam.opening(wave,task[-1],model) for model in models]
        if tag!='held' and p==q:
            continue
        new=change.resolve(wave,task[-1],for_phase(models,q),q)
        row=dict(wave=wave,topic=topic,new=new,early=q)
        if tag=='held':
            row['old']=change.resolve(wave,task[-1],models[0],p) if p!=q else new
        rows.append(row)
    return rows


def audit(out=OUT,jobs=6):
    model=bridge.train(out,jobs)
    parent=data.read(change.OUT/'verified.json')
    check(parent['policy']==data.sha(bridge.POLICY),'起点策略变化')
    check(not set(bridge.HELD) & set(bridge.TRAIN),'过桥时机泄漏')
    models=[data.read(bridge.POLICY)['model'],model]
    path_policy=out/'policy.json'
    stamp=data.signature(Path(__file__),bridge.POLICY,path_policy,
                         *(Path(m.__file__) for m in (bridge,change,pc,op,rule,base,exam,push,fit)))
    tasks=list(product(range(len(rule.CELLS)),range(len(base.HANDS)),base.MANA,pc.SIDES))

    def path(n):
        return out/'phases'/f'{n:03}.json.gz'

    todo=[(n,t,models) for n,t in enumerate(tasks) if t[0]==bridge.INDEX and not path(n).exists()]
    print('bridge paired blocks remaining',len(todo),flush=True)
    if todo:
        with ProcessPoolExecutor(jobs) as pool:
            for args,rows in zip(todo,pool.map(batch,todo),strict=True):
                data.write(path(args[0]),dict(id=stamp,rows=rows))
    result=dict(id=stamp,policy=data.sha(path_policy),source=parent['policy'],reused=0,changed=0)
    groups={k:[] for k in ('paired','previous','fresh','held')}
    ids=set()
    for n,t in enumerate(tasks):
        rows=iter(data.read(path(n),stamp)['rows'] if t[0]==bridge.INDEX else ())
        earlier=iter(data.read(change.OUT/'exam'/path(n).name,parent['id'])['rows'])
        for tag,key,wave in scripts(n,t):
            if tag=='held' and t[0]!=bridge.INDEX:
                continue
            check(wave.seed not in ids,'重复计分')
            ids.add(wave.seed)
            p,q=[exam.opening(wave,t[-1],m) for m in models]
            check(bool(p)==bool(q),'留费选择变化')
            if tag!='held':
                old=next(earlier)
                check(old['early']==[list(a) for a in p] and wave==data.tuples(old['wave']),'旧策略无法复现')
                if p==q:
                    result['reused']+=1
                    row=dict(old,old=old['new'])
                else:
                    result['changed']+=1
                    row=dict(next(rows),old=old['new'])
            else:
                row=next(rows)
                exam.validate(dict(row,early=p,new=row['old']),wave,key,t[-1],models[0])
            exam.validate(row,wave,key,t[-1],for_phase(models,q))
            groups[tag].append(row)
        check(next(rows,None) is None and next(earlier,None) is None,'回执有未用数据')
    for name,rows in groups.items():
        stats=exam.score(rows)
        if name!='held':
            check(stats['old']==parent[name]['new'],'与上轮结算不同')
        result[name]=stats
        print(name,{k:v for k,v in stats.items() if k!='misses'},flush=True)
    data.write(out/'verified.json',result)
    return result


if __name__=='__main__':
    audit()
