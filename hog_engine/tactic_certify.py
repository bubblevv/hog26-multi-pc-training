"""Offline audit of the 2.6 repertoire. No emulator is opened by this command."""
import argparse
import json
from pathlib import Path

from . import duel, native_lesson, skillbook, tactic_activation as activation, tactic_exam as exam
from . import tactic_king as king, tactic_recheck as waves, tactic_specialist as specialist
from . import tactic_train as tr, tactics as t


def checked_export(path, obj):
    if path.exists():
        duel.check(json.loads(path.read_bytes())==obj,'已有不同内容，请换一个导出路径')
    else:
        path.parent.mkdir(parents=True,exist_ok=True)
        tr.save(path,obj)


def aggregate(rows,key):
    return dict(pairs=len(rows),passed=sum(r[key]['passed'] for r in rows),
                loss=sum(sum(r[key]['damage']) for r in rows),
                elixir=sum(r[key]['cost'] for r in rows),
                failed=[r['seed'] for r in rows if not r[key]['passed']])


def comparisons(rows,left,right):
    return {left:aggregate(rows,left),right:aggregate(rows,right),
            'improved':sum(r[right]['passed'] and not r[left]['passed'] for r in rows),
            'regressed':sum(r[left]['passed'] and not r[right]['passed'] for r in rows)}


def coverage(history,new):
    """Count unique intervals per lane. Duplicate timing with new seeds is a repeat."""
    ids=[row['seed'] for row in history+new]
    duel.check(len(ids)==len(set(ids)),'验收起手有重复')
    counts=[]
    for side in (False,True):
        selected=[r for r in history+new if r['side']==side and r['key']=='series-1']
        gaps={r['gap'] for r in selected}
        duel.check(gaps==set(range(75,146)),'同路偏桶有遗漏的间隔')
        passed=gaps-{r['gap'] for r in selected if not r['current']['passed']}
        counts.append(dict(right=side,distinct=len(gaps),passed=len(passed),repeats=len(selected)-len(gaps)))
    return counts


def audit_waves(root,model):
    out=root/'v10'
    old=waves.matched(root,model,out=out,full=True,edge_only=True)
    new=[]
    for start,gaps in waves.FULL_BATCHES:
        path=out/f'fresh{start}'
        batch=waves.fresh(root,model,path=path,start=start,gaps=gaps)
        for row in batch:
            entry=dict(seed=row['seed'],side=row['right'],key=row['key'],gap=row['second'][0])
            for source,target in (('free','generic'),('reserve','current')):
                item=row[source]
                entry[target]=dict(passed=item['passed'],cost=item['spent'],
                                   damage=[s[0] for s in item['scores']])
            new.append(entry)
    groups={c.key:comparisons([r for r in new if r['key']==c.key],'generic','current')
            for c in skillbook.series()}
    return dict(original68=comparisons(old[:68],'previous','current'),
                historical=comparisons(old,'previous','current'),
                fresh=comparisons(new,'generic','current'),by_case=groups,intervals=coverage(old,new))


def published(root):
    """Check the four switchable examples against all four saved alternatives."""
    from tools.hog_lab import matches
    folder=root/'v10/matched'
    index=json.loads((folder/'published.json').read_bytes())
    result=[]
    for seed in (1961811260,1961810282,1961810203,1961811203):
        scenarios=[]
        for tail,path in (('',folder),('-prior',root/('v8/pairs' if seed%100 in (60,82) else 'v9/matched'))):
            row=json.loads((path/f'{seed}.json').read_bytes())
            ids=index[str(seed)+tail]
            duel.check(len(ids)==2,'缺少不补牌对照')
            for idle,name in enumerate(ids):
                data=matches.read(name)
                lesson=data['lesson']
                course=skillbook.series()[1]
                expected=native_lesson.pack(course,row,wait=bool(idle))
                duel.check(lesson['title'].startswith('两波选招') and
                           all(data[k]==expected[k] for k in ('seed','order','games','level','engine')) and
                           dict(lesson,title=expected['lesson']['title'])==expected['lesson'],
                           '已发布的指令或结算与存档不一致')
            scenarios.append(row)
        a,b=scenarios
        duel.check(all(a[k]==b[k] for k in ('order','permutation','seed')) and
                   [m for m in a['observed'] if m[1]]==[m for m in b['observed'] if m[1]],
                   '新旧对局起手或敌方指令不同')
        result.append(dict(seed=seed,ids=index[str(seed)],prior=index[str(seed)+'-prior'],
                           losses=[[tr.score(g)[0] for g in r['pair']] for r in scenarios]))
    return result


def audit_king(path,keys,model):
    result={}
    for key in keys:
        source=next(c for c in king.options() if c.key==key)
        c=activation.shortlist(path,source,limit=180,quota=4)
        report=activation.train_course(path,c)
        group=report['courses'][key]
        tests=[]
        for test in group['tests']:
            seed=test['seed']
            row=json.loads((path/key/'test'/f'{key}-{seed}.json').read_bytes())
            hand,raw=exam.hand_at(row['order'][0],row['observed'])
            next_card=row['order'][0][4] if key=='king-loon' else None
            action=specialist.respond(model,row['observed'],hand,raw,activate=True,next_card=next_card)
            duel.check(action and action==tuple(map(tuple,row['plan'])),'开王选招未复现')
            ok=activation.clean(row['pair'],row['remaining'])
            if key=='king-loon':
                ok=ok and test['controls']['necessary']
            tests.append(dict(seed=seed,passed=ok,action=row['plan'],cost=test['cost'],
                              own=[g['hp'][:3] for g in row['pair']],idle=[g['hp'][:3] for g in row['wait']]))
        result[key]=dict(pairs=len(tests),passed=sum(r['passed'] for r in tests),tests=tests)
    return result


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root',type=Path,default=tr.OUT)
    parser.add_argument('--king',nargs='*',default=['king-loon-center','king-dragon-chain'])
    parser.add_argument('--hands',action='store_true',help='复核五类全起手训练、选招和换边结算')
    parser.add_argument('--draws',action='store_true',help='继续复核皇家巨人、三牌防守和逐手动态过牌')
    parser.add_argument('--branches',action='store_true',help='复核四牌补防与三种第六张分支，包含 --draws')
    parser.add_argument('--export',type=Path)
    parser.add_argument('--report',type=Path)
    parser.add_argument('--library',action='store_true')
    args=parser.parse_args()
    if args.branches:
        args.draws=True
    root=args.root
    path=root/'v9/king'
    # No test result has been loaded before the complete model is frozen.
    model=waves.refit(root,complete=True)
    model['activation']=king.learn(path,args.king)
    if args.hands or args.draws:
        from . import tactic_hands as hands
        folder=root/'v11/hands'
        hand_report=hands.run(folder,model)
        model=json.loads((folder/'specialist.json').read_bytes())
    if args.draws:
        from . import tactic_coverage
        model,coverage=tactic_coverage.audit(root,model,library=args.library)
    if args.branches:
        from . import tactic_branches
        previous=model
        model=tactic_branches.rebuild(root,previous)
        branches=tactic_branches.assess(root,previous,model,library=args.library)
    if args.export:
        checked_export(args.export,model)
    result=dict(policy=duel.digest(model),waves=audit_waves(root,model),
                king=audit_king(path,args.king,model),other=exam.audit(root,model)['groups'])
    if args.library:
        result['published']=published(root)
    if args.hands or args.draws:
        result['hands']=hand_report['total']
        if args.library:
            result['hand_examples']=hands.check_library(folder)
        print('hands',result['hands']['old'],result['hands']['new'])
    if args.draws:
        result['coverage']=coverage
        for name in ('original','draws'):
            s=coverage[name]['total']
            print(name,s['old'],s['new'],'worse seat',len(s['worse_seat']))
    if args.branches:
        result['branches']=branches
        for label in ('original','draws','fresh'):
            s=branches[label] if label!='fresh' else branches[label]['total']
            print('branches',label,s['old'],s['new'],'worse seat',len(s['worse_seat']))
    if args.report:
        checked_export(args.report,result)
    print('verified',result['policy'],result['waves']['intervals'])
    for key in ('original68','historical','fresh'):
        print(key,{k:{i:v for i,v in s.items() if i!='failed'} if isinstance(s,dict) else s
                   for k,s in result['waves'][key].items()})


if __name__=='__main__':
    main()
