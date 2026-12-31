"""Train a three-elixir Hog defence and audit both shared and held-out taps."""
from collections import Counter
from pathlib import Path
import argparse
import json

from . import duel, skillbook as book, tactic_review as review, tactic_train as train, tactics as t


def complete_courses():
    return book.bridge_courses(complete=True)


def fixture(model,x,y,when):
    """Construct the expected actions, before any evaluation data is read."""
    plans=[]
    for right in (False,True):
        cue=[(when,1,'hog-rider',t.reflect(x,right),y)]
        moves=t.block_hog(model,cue,[t.S,t.I],min(100000,76020+178*when))
        duel.check(moves is not None,'未覆盖的单猪落点')
        plans.append(tuple((tick-when,k,t.reflect(u,right),v) for tick,_,k,u,v in moves))
    return book.bridge_course(x,y,plans,when)


def audit(path,model,connection=None,publish=False,complete=False):
    """The model is frozen. Only the public timestamp changes between deals."""
    start=40 if complete else 30
    offsets=(9,36,79) if complete else (0,17,68)
    report=dict(policy=duel.digest(model),first=start,entries=[])
    counts=Counter()
    for n,when in enumerate(offsets,start):
        for x,y in book.BRIDGE_CELLS:
            c=fixture(model,x,y,when)
            expanded={}
            group='exact' if (x,y) in book.BRIDGE_ANCHORS else ('added' if complete else 'transfer')
            for right in (False,True):
                cue=c.public(right)
                key=t.visible(cue)
                duel.check((key in model)==(group!='transfer'),'训练和外推点不符')
                plan=t.block_hog(model,cue,[t.I,t.S],76020)
                expanded[key]=[[0,[[a-when,*m] for a,*m in plan]]]
            if connection is not None:
                train.evaluate(connection,path,expanded,1,[c],n)
            for right in (False,True):
                d=t.deal(c,right,'test',n)
                row=json.loads((path/'test'/f'{c.key}-{d.seed}.json').read_bytes())
                train.validate_result(c,right,d,expanded,row)
                actual=t.block_hog(model,c.public(right),d.order[0][:4],min(100000,76020+178*when))
                duel.check(actual and list(map(list,actual))==row['plan'],'专项输出不符合原模型')
                won=review.clean_block(row)
                item=dict(seed=d.seed,group=group,observed=row['observed'][0],plan=row['plan'],
                          scores=[list(train.score(s)) for s in row['pair']],
                          idle=[list(train.score(s)) for s in row['wait']],
                          remaining=row['remaining'],passed=won)
                if n==start and publish:
                    item['matches']=review.publish(c,row,connection)
                counts[group]+=1
                counts[group+'_clean']+=int(won)
                report['entries'].append(item)
    report['counts']=dict(counts)
    return report


def run(path,connection=None,publish=False,complete=False):
    courses=complete_courses() if complete else book.bridge_courses()
    if connection is not None:
        for sub in ('samples','test'):
            (path/sub).mkdir(parents=True,exist_ok=True)
        learned=train.train(connection,path,2,courses)
        target=path/'policy.json'
        if target.exists():
            duel.check(duel.digest(learned)==duel.digest(json.loads(target.read_bytes())),'请为新模型另选路径')
        else:
            train.save(target,learned)
    model=review.refit(path,courses,2)
    summary=audit(path,model,connection,publish,complete)
    if connection is not None:
        if publish:
            train.save(path/'published.json',summary)
        checked=dict(summary,entries=[{k:v for k,v in item.items() if k!='matches'} for item in summary['entries']])
        train.save(path/'checked.json',checked)
    else:
        stored=json.loads((path/'checked.json').read_bytes())
        duel.check(stored==summary,'训练或双席验收报告变化')
    print('bridge',summary['policy'],summary['counts'],flush=True)
    return summary


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--out',type=Path,required=True)
    p.add_argument('--mumu')
    p.add_argument('--publish',action='store_true')
    p.add_argument('--complete',action='store_true',help='补练全部35处有效落点，另用验收序号40至42')
    args=p.parse_args()
    if args.mumu is None:
        if args.publish:
            p.error('发布前须在离线实例上复算')
        run(args.out,complete=args.complete)
    else:
        from tools.hog_lab import mumu
        with mumu.offline(args.mumu,rendered=False,background=True) as conn:
            run(args.out,conn,args.publish,args.complete)

