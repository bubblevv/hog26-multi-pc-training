"""Preserve each seat and each hidden draw when merging CPU defense lessons."""
from collections import defaultdict
from itertools import permutations
import json
from pathlib import Path

from . import data, offline_collect as pc, offline_policy as policy, offline_refit as prior
from . import offline_rescue as rescue, waves as w
from .offline_review import check

OUT = rescue.OUT


def previous(tree, hidden, scores):
    result={}
    for key in permutations(hidden,2):
        plan=prior.unpack(tree,*key)
        result[key]=plan,scores[plan]
    return result


def fit_branch(old, rows, hand, fifth):
    """Minimize worst and summed losses under an individual bound at every leaf.

    All six orders share the same first action. The two continuations of one
    sixth card require identical taps through the third play. Neither the
    inferred eighth card nor the enemy hand participates in a decision.
    """
    if all(not max(hp) for _,hp in old.values()):
        return old
    groups=defaultdict(lambda:defaultdict(lambda:defaultdict(dict)))
    worst=max(max(hp) for _,hp in old.values())
    for p,hp in rows:
        if not p or p[0][1] not in hand or max(hp)>worst:
            continue
        item=p,hp
        for key,baseline in old.items():
            if not policy.safe(item,baseline) or not policy.possible(p,hand,fifth,*key):
                continue
            bucket=groups[p[0]][key[0]][p[:3]]
            if key not in bucket or policy.score(item)<policy.score(bucket[key]):
                bucket[key]=item
    best=old
    for first in groups.values():
        if len(first)!=3:
            continue
        leaves={}
        for families in first.values():
            pairs=[g for g in families.values() if len(g)==2]
            if not pairs:
                break
            leaves.update(min(pairs,key=policy.branch_score))
        if len(leaves)==6 and policy.branch_score(leaves)[:4]<policy.branch_score(best)[:4]:
            best=leaves
    return best


def fit(out):
    base=pc.OUT/'timing/policy.json'
    model=data.read(base)['model']
    extra=data.read(out/'labels.json')['labels']
    for topic in rescue.TOPICS:
        for right in pc.SIDES:
            table=model[topic][right]
            rows=rescue.labels(topic,right)+data.tuples(extra[topic][right])
            scores=dict(rows)
            check(len(scores)==len(rows),'动作重复')
            changed=missed=original=0
            for hand in w.HANDS:
                for fifth in sorted(policy.CARDS-set(hand)):
                    hidden=sorted(policy.CARDS-set(hand)-{fifth})
                    key=policy.opening_key(hand,fifth)
                    entry=table[key]
                    old=previous(entry[2],hidden,scores)
                    picked=fit_branch(old,rows,hand,fifth)
                    if picked!=old:
                        changed+=1
                        entry[2]=policy.compress(picked)
                    check(all(policy.safe(picked[k],v) for k,v in old.items()), '分支出现退步')
                    check(previous(entry[2],hidden,scores)==picked,'压缩改变选招')
                    original+=sum(bool(max(hp)) for _,hp in old.values())
                    missed+=sum(bool(max(hp)) for _,hp in picked.values())
            print(topic,int(right),'changed',changed,'misses',original,'->',missed,flush=True)
    result=dict(source=[data.sha(base),data.sha(out/'labels.json')],model=model)
    dest=out/'policy.json'
    if dest.exists():
        check(data.read(dest)==json.loads(json.dumps(result)),'决策树变化')
    else:
        data.write(dest,result)
    print('frozen',data.sha(dest),flush=True)
    return model


if __name__=='__main__':
    fit(OUT)
