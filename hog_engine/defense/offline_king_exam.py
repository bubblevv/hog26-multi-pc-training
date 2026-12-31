"""Verify all 70 hands x four previews x three mana settings x both lanes on CPU."""
from concurrent.futures import ProcessPoolExecutor
from itertools import product
from pathlib import Path
import random

from . import data, offline_activation as king, offline_collect as pc, offline_king as k
from . import offline_policy as policy, waves as w
from .offline_review import check

OUT = k.OUT
BASE = 1937000000


def deals(topic, side, i):
    name,x,y,_ = king.TOPICS[topic]
    mana_values = (9400,9600,10000) if topic=='double' else king.MANAS
    seed = BASE + list(king.TOPICS).index(topic)*10000 + i*100
    hand = list(w.HANDS[i])
    random.Random(seed).shuffle(hand)
    for j,fifth in enumerate(sorted(set(range(8))-set(hand))):
        tail = sorted(set(range(8))-set(hand)-{fifth})
        random.Random(seed+j).shuffle(tail)
        for n,mana in enumerate(mana_values):
            yield w.Wave(seed+side*50+3*j+n,tuple(hand+[fifth]+tail),mana,
                         ((0,name,'base',17-x if side else x,y),))


def expected(wave, plan):
    # All mana levels in this test suffice for the frozen lines. A distinct
    # fifth card is available immediately after tap one. No sixth card needed.
    if plan[0][1] in wave.blue[:4] and all(m[1] in wave.blue[:5] for m in plan):
        return plan
    return None


def view(wave):
    return w.Public(21,21,wave.blue[:4],wave.blue[4],min(10000,wave.mana+375),wave.red,(),(),())


def trial(wave,model,plan):
    cases=w.pair(wave,())
    for case in cases:
        check(k.activation(model,case.public)==expected(wave,plan), '未按可见手牌决定是否开王')
    if expected(wave,plan) is None:
        return dict(wave=wave,plan=None)
    return dict(wave=wave,**king.exercise(cases,plan))


def batch(task):
    topic,side,i,model=task
    plan=data.tuples(model[topic][side])
    return [trial(wave,model,plan) for wave in deals(topic,side,i)]


def audit(out, jobs=6):
    model_file=out/'policy.json'
    model=data.read(model_file)['model']
    check(model.keys()==king.TOPICS.keys(),'题目不全')
    stamp=data.signature(*(Path(m.__file__) for m in (king,k,pc,policy)),Path(__file__),model_file)
    tasks=[(t,s,i,model) for t,s,i in product(king.TOPICS,pc.SIDES,range(70))]
    def path(t):
        return out/'exam'/f'{t[0]}-{int(t[1])}-{t[2]:02d}.json.gz'
    pending=[t for t in tasks if not path(t).exists()]
    print('PC King exam',len(pending),'blocks',flush=True)
    if pending:
        with ProcessPoolExecutor(jobs) as pool:
            for i,(t,rows) in enumerate(zip(pending,pool.map(batch,pending),strict=True),1):
                data.write(path(t),dict(id=stamp,rows=rows))
                if i%70==0:
                    print(t[0],i,'/',len(pending),flush=True)
    result=dict(policy=data.sha(model_file),id=stamp,topics={})
    seen=set()
    for topic,lanes in model.items():
        groups=passed=total=cycled=0
        failed=[]
        for key,side,i,_ in tasks:
            if key!=topic:
                continue
            rows=data.read(path((key,side,i)),stamp)['rows']
            plan=data.tuples(lanes[side])
            for wave,r in zip(deals(key,side,i),rows,strict=True):
                check(wave.seed not in seen and wave==data.tuples(r['wave']), '起手或种子错误')
                seen.add(wave.seed)
                total+=1
                p=expected(wave,plan)
                check(p==data.tuples(r['plan'])==k.activation(model,view(wave)),'选招不符')
                if p is None:
                    check(set(r)=={'wave','plan'},'弃权不能记为通过')
                    continue
                check(r['controls'].keys()==king.controls(p).keys() and len(r['hp'])==2,'缺少对照或席位')
                ok=all(map(king.clean,r['hp'])) and king.needed(r['controls'])
                check(ok==r['passed'],'判分错误')
                passed+=ok
                if not ok:
                    failed.append(wave.seed)
                groups+=1
                cycled+=any(m[1]==wave.blue[4] for m in p)
        stats=dict(offers=total,played=groups,passed=passed,used_preview=cycled,skipped=total-groups,failed=failed)
        result['topics'][topic]=stats
        print(topic,stats,flush=True)
    check(len(seen)==13440,'覆盖不完整')
    data.write(out/'verified.json',result)
    return result


if __name__=='__main__':
    audit(OUT)
