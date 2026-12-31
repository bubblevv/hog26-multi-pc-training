"""Paired king activation drills and controls for the base-card native rules."""
from dataclasses import replace
import json

from . import duel, native_lesson, tactic_review as review, tactic_scout as scout
from . import tactic_train as train, tactics as t


def clean(games, remaining):
    return (len(games)==2 and remaining==[[],[]]
            and all(train.score(game)[2] for game in games))


def controls(plan):
    """All commands are absolute and must have been issued by the policy."""
    if (len(plan)!=6 or plan[0][2]!=t.C or plan[-1][2]!=t.C
            or {m[2] for m in plan[1:5]}!={t.S,t.E,t.I,t.L}
            or any(side for _,side,*_ in plan)
            or any(a[0]>=b[0] for a,b in zip(plan,plan[1:]))):
        raise ValueError('需要先下炮，过四张不同的小牌，再下第二座炮')
    return {'one':plan[:1], 'cycle':plan[:-1]}


def certify(row, comparisons):
    """Credit the second Cannon only if *each* seat needs it for a clean result.

    A control may itself activate the King but damage a princess tower. The
    narrower claim being tested is clean activation with no threat remaining.
    """
    plans=controls(row['plan'])
    duel.check(comparisons.keys()==plans.keys(),'双炮对照不全')
    needed=[True,True]
    for label,plan in plans.items():
        record=comparisons[label]
        duel.check(record['plan']==plan and len(record['pair'])==len(record['remaining'])==2,
                   '双炮对照指令或席位错误')
        for seat,g in enumerate(record['pair']):
            duel.check(g['end']==row['pair'][seat]['end'],'双炮对照时长不同')
            if train.score(g)[2] and not record['remaining'][seat]:
                needed[seat]=False
    return clean(row['pair'],row['remaining']) and all(needed)


def compare(path, course, right, deal, row, conn=None):
    """Run the two additional controls after freezing, outside the fit."""
    f=path/f'{deal.seed}.json'
    stamp=duel.digest([train.signature(course),deal,row])
    if conn is not None and not f.exists():
        path.mkdir(exist_ok=True,parents=True)
        trial=train.Trial(course,right,deal,conn)
        duel.check(trial.perm==row['permutation'] and trial.pair(())==row['wait'],
                   '双炮对照洗牌或空放结果不一致')
        cases={}
        for label,plan in controls(row['plan']).items():
            pair=trial.pair(plan)
            cases[label]=dict(plan=plan,pair=pair,remaining=train.threats(trial))
        train.save(f,dict(seed=deal.seed,stamp=stamp,cases=cases))
    data=json.loads(f.read_bytes())
    duel.check(data['stamp']==stamp and data['seed']==deal.seed,'双炮对照起手不一致')
    for v in data['cases'].values():
        native_lesson.pack(course,dict(row,plan=v['plan'],pair=v['pair']))
    result={label:list(map(train.score,c['pair'])) for label,c in data['cases'].items()}
    result['necessary']=certify(row,data['cases'])
    return result


def train_course(root, course, conn=None, *, start=20, rounds=4, publish=False):
    """Intersect legal candidates by training deal, never by exam score."""
    path=root/course.key
    if conn is not None:
        for name in ('samples','test'):
            (path/name).mkdir(exist_ok=True,parents=True)
        table=train.train(conn,path,2,[course])
        if not (path/'policy.json').exists():
            train.save(path/'policy.json',table)
    model=review.refit(path,[course],2)
    if conn is not None:
        train.evaluate(conn,path,model,rounds,[course],start)
    report=review.check_results(path,[course],rounds,start)
    topic=report['courses'][course.key]
    for item in topic['tests']:
        side=item['right']
        d=t.deal(course,side,'test',item['seed']%100)
        row=json.loads((path/'test'/f'{course.key}-{d.seed}.json').read_bytes())
        if course.key=='king-loon' and row['plan']:
            item['controls']=compare(path/'control',course,side,d,row,conn)
        if publish and conn is not None and d.seed%100==start:
            item['matches']=review.publish(course,row,conn)
    if course.key=='king-loon':
        topic['necessary']=sum(bool(x.get('controls',{}).get('necessary')) for x in topic['tests'])
    if conn is not None:
        train.save(path/'exam.json',report)
    return report


def shortlist(root, course, conn=None, *, limit=360, quota=6):
    """A discovery in one lane is never counted as a pass in the other."""
    lanes=[scout.screen(root/'dev',course,r,conn,limit=limit,quota=quota)
           for r in (False,True)]
    if not all(lanes):
        return None
    return replace(course,plans=tuple(dict.fromkeys(lanes[0]+lanes[1])))
