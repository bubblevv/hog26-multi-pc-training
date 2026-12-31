"""Evaluate lane choice against independently replayed same-lane responses."""
import json
from . import duel, skillbook, tactics as t, tactic_review as review, tactic_train as tr


def only_same(table,key,right):
    kept=[]
    for value,moves in table[key]:
        if moves and (moves[-1][3]>=9)==right:
            kept.append([value,moves])
    duel.check(kept,'同路对照缺少野猪动作')
    return {key:kept}


def run(path,conn=None,publish=False):
    book=skillbook.pressure()
    if conn is not None:
        for name in ('samples','test','same'):
            (path/name).mkdir(exist_ok=True,parents=True)
        policy=tr.train(conn,path,2,book)
        if not (path/'policy.json').exists():
            tr.save(path/'policy.json',policy)
    model=review.refit(path,book,2)
    if conn is not None:
        tr.evaluate(conn,path,model,3,book,70)
    reviewed=review.check_results(path,book,3,70,conn if publish else None)
    for c in book:
        for item in reviewed['courses'][c.key]['tests']:
            seed,right=item['seed'],item['right']
            d=t.deal(c,right,'test',seed%100)
            key=t.visible(c.public(right))
            restricted=only_same(model,key,right)
            choice=t.reserved_response(restricted,c.public(right),d.order[0][:4],76020)
            original=json.loads((path/'test'/f'{c.key}-{seed}.json').read_bytes())
            name=path/'same'/f'{seed}.json'
            if conn is not None and not name.exists():
                trial=tr.Trial(c,right,d,conn)
                alternate,pair=trial.infer(restricted)
                duel.check(alternate==choice and trial.perm==original['permutation'],'同路对照牌序或选招不符')
                enemies=tr.threats(trial)
                wait=trial.pair(())
                duel.check(wait==original['wait'],'同路对照与自由选路的空放结果不一致')
                tr.save(name,dict(original,pair=pair,plan=alternate,remaining=enemies,
                      version=duel.digest([tr.signature(c),restricted[key]])))
            row=json.loads(name.read_bytes())
            tr.validate_result(c,right,d,restricted,row)
            duel.check(row['wait']==original['wait'] and row['permutation']==original['permutation'],
                       '同路和自由选路对照不匹配')
            item['same']=list(map(tr.score,row['pair']))
            item['forced']=row['plan']
            item['same_cost']=sum(t.COST[m[2]] for m in row['plan'])
            item['changed_lane']=bool(item['plan']) and (item['plan'][-1][3]>=9)!=right
            item['net_difference']=[(b-a)-(y-x) for (a,b,_),(x,y,_) in zip(item['scores'],item['same'],strict=True)]
    if conn is not None:
        tr.save(path/'report.json',reviewed)
    return reviewed
