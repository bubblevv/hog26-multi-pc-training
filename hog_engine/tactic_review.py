"""Audit a frozen conditional policy on fresh deals and publish paired lab records."""
import argparse
import json
from pathlib import Path

from . import duel, tactic_train as tr, tactics, native_lesson
from .native_duel import TOWERS_16


def refit(path,courses,rounds):
    """Rebuild from training receipts alone, before reading test outcomes."""
    duel.check(1<=rounds<=100,'训练轮次无效')
    pool=[]
    for c in courses:
        for right in (False,True):
            key=tactics.visible(c.public(right))
            start=c.cue[-1][0]
            allowed={tuple((a-start,*m) for a,*m in plan) for plan in c.choices(right)}
            for index in range(rounds):
                deal=tactics.deal(c,right,'train',index)
                data=json.loads((path/'samples'/f'{c.key}-{deal.seed}.json').read_bytes())
                duel.check(data['state']==key and data['seed']==deal.seed and data['version']==tr.signature(c),
                           '训练回执与局面或牌序不符')
                rows=[]
                for value,plan,pair in data['actions']:
                    duel.check(tuple(map(tuple,plan)) in allowed and len(pair)==2 and
                               all(len(r)==3 for r in pair),'训练动作或席位不符')
                    rows.append((value,plan))
                duel.check(any(not p for _,p in rows),'缺少不补牌训练对照')
                pool.append((key,rows))
    model=json.loads(json.dumps(tactics.fit(pool),allow_nan=False))
    duel.check(len(model)==2*len(courses) and model==json.loads((path/'policy.json').read_bytes()),
               '现有模型不能从训练回执还原')
    return model


def approaches():
    """Unseen spawn rows and start times, disjoint from the one-row development cues."""
    from dataclasses import replace
    for c in tactics.courses():
        if c.key in ('block','king','pekka','rg'):
            _,card,x,_=c.cue[0]
            for i,(y,when) in enumerate(((19,17),(20,34),(21,0),(22,68))):
                yield replace(c,title=f'到桥时机 · {c.title} · 后移{y-17}格',
                              cue=((when,card,x,y),),duration=c.duration+when+160),60+i


def confirm_setup(model,cue,hand):
    """Reconstruct a reserved-Log opener without showing the second threat."""
    if len(cue)<3 or cue[0][1:3]!=(1,'goblin-gang') or cue[-1][1:3]!=(1,'goblin-barrel'):
        return False
    raw=min(100000,76020+178*cue[0][0])
    plan=tactics.reserved_response(model,cue[:1],hand,raw,(tactics.L,))
    return plan==tuple(cue[1:-1]) and tactics.L in hand


def validate_approach(c,right,deal,model,rates,row):
    """Both timed and unadjusted responses must be implied by the frozen model."""
    cue=c.public(right)
    when,side,card,x,y=cue[0]
    duel.check(len(cue)==1 and side==1 and 19<=y<=22 and tactics.visible(cue) not in model,
               '出现重复题或非单兵题')
    hand=deal.order[0][:4]
    raw=min(100000,76020+178*when)
    plan=tactics.arrival_response(model,cue,hand,raw,rates)
    base=tactics.reserved_response(model,[(when,side,card,x,17)],hand,raw)
    duel.check(row['seed']==deal.seed and row['order']==deal.order and row['observed']==list(map(list,cue))
               and row['policy']==duel.digest([model,rates]) and plan is not None and base is not None
               and row['plan']==list(map(list,plan)) and row['base']==list(map(list,base)),
               '到桥动作、牌序、基线或模型不匹配')


def approach_summary(c,row):
    for key in ('pair','wait','early','remaining','base_remaining'):
        duel.check(len(row[key])==2,'到桥试验缺少对照席位')
    return dict(seed=row['seed'],title=c.title,plan=row['plan'],base=row['base'],
                cost=sum(tactics.COST[m[2]] for m in row['plan']),
                passed=passed(c.mode,row['pair'],row['wait'],row['remaining']),
                original=passed(c.mode,row['early'],row['wait'],row['base_remaining']),
                scores=list(map(tr.score,row['pair'])),early=list(map(tr.score,row['early'])))


def wave_observer(record):
    """Observe without feeding battle state back to the policy."""
    def observe(g,tick):
        if tick>duel.BRIDGE_END:
            return
        result=record.setdefault(g.seat,dict(damage=0))
        loss=sum(TOWERS_16)-sum(g.hp()[:3])
        result['damage']=max(result['damage'],loss)
        if 26000021 in tr.remaining(g.state['objects'],g.seat):
            duel.check('gone' not in result,'敌方野猪退场后重新出现')
            result.setdefault('first',tick)
        elif 'first' in result and 'gone' not in result:
            result.update(gone=tick,hp=g.hp()[:3])
    return observe


def variants():
    """Unseen one-cell or ten-tick offsets, with no change to friendly setup taps."""
    from dataclasses import replace
    result=[]
    for course in tactics.courses():
        if course.mode not in ('guard','activate','trade','attack') or course.key=='cycle':
            continue
        tick,k,x,y=course.cue[-1]
        if course.key in ('mini','bypass'):
            last=(tick,k,x-1,y)
        elif len(course.cue)==1:
            last=(tick,k,x,y+1)
        else:
            last=(tick+10,k,x,y)
        result.append(replace(course,cue=(*course.cue[:-1],last),title='变式 · '+course.title))
    return result


def endgames():
    """Change tower HP and mana only by legal placements, draws and time."""
    from dataclasses import replace
    c=next(c for c in tactics.courses() if c.key=='finish')
    prefix=c.cue[:-1]
    cases=[
        ('双法术',prefix,1220),
        ('火球收尾',(*prefix,(1100,tactics.L,3,14)),1220),
        ('滚木收尾',(*prefix,(1100,tactics.F,3,25)),1220),
        ('暂时不够费',prefix,1040)]
    return [replace(c,title='读塔血 · '+title,cue=(*cue,(tick,'knight',14,30)),duration=tick+120)
            for title,cue,tick in cases]


def passed(mode, pair, wait, remaining=None, bypass=None):
    """Seatwise thresholds. Numerical improvement never certifies a particular move."""
    if len(pair)!=2 or len(wait)!=2:
        return False
    if mode in ('guard','activate') and remaining is not None and remaining != [[],[]]:
        return False
    for action, idle in zip(pair, wait, strict=True):
        damage, gain, king = tr.score(action)
        baseline, passive, _ = tr.score(idle)
        if mode == 'guard':
            ok = damage == 0
        elif mode == 'activate':
            ok = bool(king)
        elif mode in ('attack','push'):
            ok = gain > passive and damage <= baseline and (mode=='attack' or bypass==[True,True])
        elif mode == 'trade':
            ok = gain - damage > passive - baseline and min(action['hp'][:3]) > 0
        elif mode == 'finish':
            target=4 if idle['hp'][4]<idle['hp'][5] else 5
            ok = (0<idle['hp'][target]<TOWERS_16[1] and action['hp'][target]==0
                  and min(action['hp'][:3])>0)
        else:
            raise ValueError('未知题型')
        if not ok:
            return False
    return True


def clean_block(row):
    """Certify the specific three-elixir drill, including a damaging control."""
    from .skillbook import BRIDGE_CELLS
    if len(row['observed'])!=1 or len(row['plan'])!=2:
        return False
    start,side,card,x,y=row['observed'][0]
    a,b=row['plan']
    return (side==1 and card=='hog-rider' and (min(x,17-x),y) in BRIDGE_CELLS
            and start<a[0]<b[0] and a[1]==b[1]==0 and {a[2],b[2]}=={tactics.S,tactics.I}
            and row.get('remaining')==[[],[]]
            and all(tr.score(idle)[0]>0 for idle in row['wait'])
            and passed('guard',row['pair'],row['wait'],row['remaining']))


def assisted(row):
    """The same-time bare Hog must fail in both seats at the same Cannon."""
    plan=row['plan']
    return (row['bypass']==[True,True] and row['bare']==[False,False] and len(plan)==2
            and plan[0][2] in (tactics.S,tactics.E,tactics.I) and plan[1][2]==tactics.H
            and (plan[0][3]<9)==(plan[1][3]<9))


def publish(c, row, conn):
    """Resimulate model and control in both seats before exposing either file."""
    from tools.hog_lab import matches
    records = {}
    for wait in (False, True):
        record = native_lesson.pack(c,row,wait=wait)
        name = f"full-native-16-skill-{c.key}-{row['seed']}" + ('-wait' if wait else '')
        for seat in (0,1):
            duel.replay(record,seat,conn)
        records[name] = record
    for name,record in records.items():
        matches.save(name,record)
        duel.check(matches.read(name)==record, '发布后专项指令不符')
    return list(records)


def check_results(path, courses, rounds, start=0, conn=None):
    model = json.loads((path/'policy.json').read_bytes())
    summary = dict(policy=duel.digest(model), first=start, rounds=rounds, courses={})
    for c in courses:
        details = []
        for right in (False,True):
            for i in range(start,start+rounds):
                deal = tactics.deal(c,right,'test',i)
                row = json.loads((path/'test'/f'{c.key}-{deal.seed}.json').read_bytes())
                tr.validate_result(c,right,deal,model,row)
                pair, wait = row['pair'], row['wait']
                duel.check('remaining' in row,'旧报告缺少敌军退场读数，请重新结算验收起手')
                item = dict(seed=deal.seed, right=right, plan=row['plan'],
                            cost=sum(tactics.COST[m[2]] for m in row['plan']),
                            remaining=row['remaining'],passed=passed(c.mode,pair,wait,row['remaining'],row.get('bypass')),
                            scores=list(map(tr.score,pair)), idle=list(map(tr.score,wait)))
                if c.mode=='push':
                    item.update(bypass=row['bypass'],bare=row['bare'],
                                assisted=item['passed'] and assisted(row))
                if conn is not None and i==start:
                    item['matches']=publish(c,row,conn)
                details.append(item)
        count=sum(item['passed'] for item in details)
        print(c.key,c.title,count,'/',len(details),flush=True)
        summary['courses'][c.key]=dict(title=c.title,mode=c.mode,rules=c.rules,
                                      passed=count,tests=details)
    return summary


def main():
    import contextlib
    from tools.hog_lab import mumu
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out',type=Path,default=tr.OUT)
    parser.add_argument('--report',type=Path)
    parser.add_argument('--publish-mumu',help='复算每题每路首个样本和不补牌对照后入库')
    parser.add_argument('--only',nargs='+')
    parser.add_argument('--start',type=int,default=0)
    parser.add_argument('--rounds',type=int,default=3)
    args=parser.parse_args()
    courses=[c for c in tactics.courses() if not args.only or c.key in args.only]
    duel.check(courses and (not args.only or len(courses)==len(args.only)), '未知专项')
    duel.check(0<=args.start<args.start+args.rounds<=100,'验收区间越界')
    session=(mumu.offline(args.publish_mumu,rendered=False,background=True)
             if args.publish_mumu else contextlib.nullcontext())
    with session as conn:
        result=check_results(args.out,courses,args.rounds,args.start,conn)
    if args.report:
        tr.save(args.report,result)


if __name__=='__main__':
    main()
