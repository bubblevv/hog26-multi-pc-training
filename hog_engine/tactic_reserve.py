"""Learn a stable two-elixir Gang defence before revealing any follow-up.

The first decision is shared by every route and delay. Search only train/dev
deals, retaining both seats for every trial. A branch can be pruned after its
first miss because the admission criterion is *zero* tower loss on all deals.
"""
from dataclasses import replace
from collections import Counter
import json

from . import duel, skillbook, tactic_series as series, tactic_train as train, tactics as t

# Full short-delay range, plus spaced later arrivals. No test-file keys.
GAPS=(*range(75,91),98,107,116,128,138,145)
# The remaining delays use training indices not used for a previous action grid.
EXTRA_GAPS=tuple(gap for gap in range(75,146) if gap not in GAPS)
TRAIN_IDS=(*range(12,20),*range(31,40),*range(62,94))


def neighbourhood():
    # Local timing perturbations of the trained two-cost opener. Keep both
    # friendly taps strictly earlier than the earliest possible second tap.
    plans=[((first,t.E,3,11),(second,t.S,2,y))
           for first in (21,20,22,19,23,18,24,25,26,27)
           for second in range(61,75) for y in (11,10,12)]
    def rank(plan):
        (a,*_),(b,_,_,y)=plan
        return abs(a-21)+abs(b-69)+4*abs(y-11),abs(a-21),b,a,y
    return tuple(sorted(plans,key=rank))


def clean(result):
    scores,remaining=result
    duel.check(isinstance(scores,(list,tuple)) and isinstance(remaining,list)
               and len(scores)==len(remaining)==2
               and all(isinstance(x,(list,tuple)) and len(x)==3 and x[2] in (0,1)
                       and all(type(y) is int and y>=0 for y in x) for x in scores)
               and all(isinstance(ids,list) and all(type(i) is int and i>0 for i in ids)
                       for ids in remaining),
               '训练回执缺少席位或损伤字段')
    return all(x[0]==0 for x in scores) and remaining==[[],[]]


def _trial(path,case,right,deal,conn,plans):
    """Resume a single deal. A shortened prefix is allowed during elimination."""
    f=path/f'{deal.seed}.json'
    stamp=duel.digest([train.signature(case),right,deal,plans])
    rows=[]
    if f.exists():
        saved=json.loads(f.read_bytes())
        duel.check(saved['stamp']==stamp and saved['seed']==deal.seed,'两费解训练起手或候选变化')
        rows=saved['rows']
    if len(rows)<len(plans) and conn is not None:
        trial=train.Trial(case,right,deal,conn)
        trial.cue=case.public(right)[:1]
        for plan in plans[len(rows):]:
            result=trial.pair(plan)
            rows.append([list(map(train.score,result)),train.threats(trial)])
        train.save(f,dict(seed=deal.seed,stamp=stamp,rows=rows))
    duel.check(len(rows)==len(plans),'两费解训练回执不完整')
    return rows


def candidates(path,right,conn=None):
    """Find alternatives without showing a Barrel, one lane at a time."""
    c=t.Course('gang-cheap','团伙两费解时机复查','S1 E1',(t.S,t.E,t.I,t.L),
               ((0,'goblin-gang',3,17),),(),duration=420)
    all_plans=neighbourhood()
    winners=[]
    for batch in range(8):
        case=replace(c,plans=all_plans[batch*16:(batch+1)*16])
        d=t.deal(case,right,'dev',10+batch)
        plans=case.choices(right)[1:]
        results=_trial(path,case,right,d,conn,plans)
        winners.extend(p for p,result in zip(plans,results,strict=True) if clean(result))
        if len(winners)>=12:
            break
    duel.check(winners,'未复现任何两费解')
    print('unassisted',int(right),(batch+1)*16,len(winners),flush=True)
    return winners[:12]


def train_lane(path,right,conn=None):
    """Require one fixed response for all delays. Keep the earliest robust
    opener in neighbourhood order. Compare Log starts after the public tap.
    """
    c=skillbook.series()[1]
    openers=candidates(path,right,conn)
    actions=[(dt,0,t.L,t.reflect(x,right),y)
             for dt,x,y in ((44,1,1),(46,2,2),(42,2,2),(50,2,3),(43,3,2),(40,3,1))]
    pool=[(p,action) for action in actions for p in openers]
    # Start with the first few short delays; stop evaluating a plan only on
    # paired evidence. A survivor has played every training gap in both seats.
    counts=[]
    for i,dt in enumerate(GAPS,40):
        case=replace(c,cue=(c.cue[0],(dt,*c.cue[-1][1:])))
        _,barrel=case.public(right)
        d=t.deal(case,right,'train',i)
        plans=[(*p,barrel,(dt+move[0],*move[1:])) for p,move in pool]
        results=_trial(path,case,right,d,conn,plans)
        pool=[candidate for candidate,z in zip(pool,results,strict=True) if clean(z)]
        counts.append(len(pool))
        if not pool:
            break
    print('pooled',int(right),counts,flush=True)
    return pool


def ranked(pool):
    """Prefer a Log that tolerates more opener variation, then the original timings."""
    counts=Counter(move for _,move in set(pool))
    def priority(entry):
        ((a,_,_,_,_),(b,_,_,_,_)),move=entry
        return -counts[move],abs(a-21)+abs(b-69),entry
    return sorted(set(pool),key=priority)


def complete(path, right, pool, conn=None):
    """Verify one fixed pair of actions at *every* delay before admitting it.

    Eliminate a candidate on the first failing pair, without looking at any
    test results. Each candidate has a separate resumable receipt directory.
    """
    c=skillbook.series()[1]
    for opener,move in ranked(pool):
        folder=path/duel.digest([opener,move])
        if conn is not None:
            folder.mkdir(parents=True,exist_ok=True)
        for i,gap in zip(TRAIN_IDS,EXTRA_GAPS,strict=True):
            case=replace(c,cue=(c.cue[0],(gap,*c.cue[-1][1:])))
            deal=t.deal(case,right,'train',i)
            barrel=case.public(right)[-1]
            plan=(*opener,barrel,(gap+move[0],*move[1:]))
            row,=_trial(folder,case,right,deal,conn,[plan])
            if not clean(row):
                break
        else:
            print('all delays',right,opener,move,flush=True)
            return [(opener,move)]
    return []


def fit(path,base,prior,conn=None,*,complete_path=None):
    """Return None if either lane lacks a clean training solution."""
    if conn is not None:
        path.mkdir(exist_ok=True,parents=True)
    choices=[train_lane(path,right,conn) for right in (False,True)]
    if complete_path is not None:
        choices=[complete(complete_path,right,choices[int(right)],conn) for right in (False,True)]
    if not all(choices):
        return None
    result=dict(prior)
    for right,pool in enumerate(choices):
        first,last=skillbook.series()[1].public(right)
        # Prefer a first defence with more than one viable follow-up.
        opener,move=max(pool,key=lambda q:sum(p==q[0] for p,_ in pool))
        key=t.visible([first])
        result[key]=[[180,list(map(list,opener))]]+[
            row for row in prior[key] if tuple(map(tuple,row[1]))!=opener]
        follow=series.gang_follow_key([first,*opener,last])
        duel.check(follow is not None,'未识别两费首波')
        result[follow]=[[180,[list(move)]]]
        for gap in (GAPS if complete_path is None else range(75,146)):
            event=(gap,*last[1:])
            hand=t.deal(skillbook.series()[1],right,'train',40).order
            planned=series.expected(base,(first,event),hand,True,result)
            duel.check(planned==[opener,((gap+move[0],*move[1:]),)],'首波或滚木动作无法重建')
    return result
