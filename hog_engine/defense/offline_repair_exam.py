"""Full CPU rerun of both policies. Shuffle modified front hands on separate seeds."""
from concurrent.futures import ProcessPoolExecutor
from itertools import product
from pathlib import Path
import random

from . import data, offline_collect as pc, offline_exam as exam, offline_options as op
from . import offline_policy as policy, offline_refit as prior, offline_repair as repair
from . import offline_review as review, waves as w
from .offline_review import check

OUT = repair.OUT


def cases(topic,index,side,chosen):
    for wave in exam.deals(topic,index,side):
        yield wave
        if policy.opening_key(wave.blue[:4],wave.blue[4]) in chosen:
            seed=wave.seed+7000000
            head=list(wave.blue[:4])
            random.Random(seed//100).shuffle(head)
            if tuple(head)==wave.blue[:4]:
                head.reverse()
            yield wave._replace(seed=seed,blue=tuple(head)+wave.blue[4:])


def batch(task):
    topic,i,side,parts,chosen=task
    rows=[]
    for wave in cases(topic,i,side,chosen):
        seats=[]
        for case in w.pair(wave,()):
            actions=[policy.respond({topic:m},case.public) for m in parts]
            old=exam.execute(case,actions[0])
            new=exam.execute(case,actions[1]) if actions[1]!=actions[0] else old
            seats.append((old,new))
        pairs=[]
        for a,b in zip(*seats,strict=True):
            check(all(a[k]==b[k] for k in ('plan','views','cost')),'两席动作不同')
            pairs.append(dict(a,loss=[a['loss'],b['loss']]))
        rows.append(dict(wave=wave,results=pairs))
    return rows


def run(out,jobs=6):
    files=[pc.OUT/'timing/policy.json',out/'policy.json']
    models=[data.read(p)['model'] for p in files]
    check(data.read(files[1])['source']==[data.sha(files[0]),data.sha(out/'labels.json')],'训练标签或起点变化')
    stamp=data.signature(*(Path(m.__file__) for m in (pc,exam,policy,op,repair)),Path(__file__),*files)
    old_report=data.read(pc.OUT/'timing/verified.json')
    check(old_report['policy']==data.sha(files[0]),'起点与上一轮不同')
    tasks=[]
    changed={topic:prior.choices(models,topic) for topic in op.TOPICS}
    for topic,i,side in product(op.TOPICS,range(70),pc.SIDES):
        tasks.append((topic,i,side,[m[topic] for m in models],changed[topic]))
    path=lambda t:exam.filename(out,*t[:3])
    todo=[t for t in tasks if not path(t).exists()]
    print('CPU full rerun',len(todo),{k:len(v) for k,v in changed.items()},flush=True)
    if todo:
        with ProcessPoolExecutor(jobs) as pool:
            for n,(t,rows) in enumerate(zip(todo,pool.map(batch,todo),strict=True),1):
                data.write(path(t),dict(id=stamp,rows=rows))
                if n%50==0:
                    print(t[0],n,len(todo),flush=True)
    result=dict(id=stamp,models=list(map(data.sha,files)),topics={})
    original,unseen=[],[]
    used=set()
    for topic in op.TOPICS:
        previous={}
        for i,side in product(range(70),pc.SIDES):
            for row in data.read(exam.filename(pc.OUT,topic,i,side))['rows']:
                previous[row['wave'][0]]=row['results'][2]
            updated=exam.filename(pc.OUT/'timing',topic,i,side)
            if updated.exists():
                for row in data.read(updated)['rows']:
                    if row['wave'][0] in previous:
                        previous[row['wave'][0]]=row['results'][1]
        fixed,fresh=[],[]
        for task in tasks:
            key,i,side,_,chosen=task
            if key!=topic:
                continue
            rows=data.read(path(task),stamp)['rows']
            for wave,row in zip(cases(topic,i,side,chosen),rows,strict=True):
                check(wave==data.tuples(row['wave']) and wave.seed not in used,'起手或种子错误')
                used.add(wave.seed)
                for model,record in zip(models,row['results'],strict=True):
                    review.check_result(model,wave,7,record)
                if wave.seed in previous:
                    check(previous[wave.seed]==row['results'][0],'第二轮结算不可复现')
                    fixed.append(row)
                else:
                    fresh.append(row)
        check(len(fixed)==3360 and len(fresh)==12*len(changed[topic]),'牌序未覆盖齐全')
        score=prior.summary(fixed)
        check(score['old']==old_report['topics'][topic]['paired']['new'],'旧成绩复算不符')
        result['topics'][topic]=dict(paired=score,fresh=prior.summary(fresh))
        print(topic,score,flush=True)
        original.extend(fixed)
        unseen.extend(fresh)
    result.update(paired=prior.summary(original),fresh=prior.summary(unseen))
    print('all',result['paired'],result['fresh'],flush=True)
    data.write(out/'verified.json',result)
    check(not any(result[n]['worse_seats'] for n in ('paired','fresh')),'出现单席塔损退步')
    return result


if __name__=='__main__':
    run(OUT)
