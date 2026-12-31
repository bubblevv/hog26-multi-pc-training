"""Evaluate 2.6 defences on fixed hands and the four possible visible draws."""
from dataclasses import replace
from itertools import chain
import json

from . import duel, tactic_combos as combos, tactic_hands as h, tactics as t
from .tactic_certify import checked_export


def read(path):
    return json.loads(path.read_bytes())


def frozen(path,model,conn):
    if conn is not None:
        checked_export(path,model)
    duel.check(read(path)==model,'训练回执与冻结策略不符')


def same_opening(current,previous):
    """Compare the old policy with the exact native receipt it came from."""
    duel.check(all(previous[key]==current[key] for key in ('seed','order','permutation','observed'))
               and current['results']['old']==previous['results']['new'],
               '原题起手、牌序、敌方脚本或上一轮结算发生变化')


def replay_original(folder,old_folder,rows):
    for r in rows:
        name=f"{r['seed']}.json"
        same_opening(read(folder/'test'/name),read(old_folder/'test'/name))


def rebuild_royal(root,original,*,library=False):
    """Certify the twelfth round from its two training deals and two test batches."""
    folder=root/'v12'
    course=h.royal_course()
    model=combos.extend(folder,original,[course])
    frozen(folder/'specialist.json',model,None)
    result=dict(policy=duel.digest(model))
    models=dict(old=original,new=model)
    for c in (next(x for x in h.courses() if x.key=='hand-rg'),course):
        rows=h.evaluate(folder,c,models)
        if c!=course:
            replay_original(folder,root/'v11/hands',rows)
        stats=h.summary(rows)
        frozen(folder/(c.key+'.json'),dict(stats,rows=rows),None)
        result[c.key]=stats
    if library:
        result['examples']=h.check_library(folder,[course])
    return model,result


def topics():
    """The fifth topic keeps the one-card outer Barrel defence unchanged."""
    yield from combos.courses()
    c=next(x for x in h.courses() if x.key=='hand-trick')
    yield c,replace(c,key='hand-offset',title='任意起手 · 偏桶复测')


def batches(topic):
    for n in range(4):
        yield topic if not n else replace(topic,key=topic.key+f'-{n}')


def draw_deal(course,right,index):
    """Shuffle independently, then expose each possible fifth card exactly once.

    Keep the first batch's ordinary shuffled order for the shared replay viewer.
    The remaining batches get different seeds and fresh opponent permutations.
    """
    d=h.test_deal(course,right,index)
    if course.key.count('-')==1:
        return d
    base,n=course.key.rsplit('-',1)
    original=h.test_deal(replace(course,key=base),right,index)
    visible=original.order[0][4+int(n)]
    cards=d.order[0]
    i=cards.index(visible)
    cards[4],cards[i]=cards[i],cards[4]
    return d


def complete(rows):
    seen={(r['right'],tuple(r['hand']),r['draw']) for r in rows}
    expected={(right,hand,draw) for right in (False,True)
              for hand in h.HANDS for draw in range(8) if draw not in hand}
    duel.check(len(rows)==len(seen)==560 and seen==expected,'缺少起手或下一张，或重复计分')


def summary(rows):
    result=h.summary(rows)
    result['worse_seat']=[r['seed'] for r in rows if any(
        b>a for a,b in zip(r['old']['loss'],r['new']['loss'],strict=True))]
    result['by_lane']={}
    for side,lane in enumerate(('left','right')):
        stats=h.summary([r for r in rows if r['right']==side])
        result['by_lane'][lane]={k:stats[k] for k in ('old','new')}
    return result


def examples(folder,topic,models,first,conn):
    """Select demonstrations only after all scores have been computed."""
    chosen={}
    for right in (False,True):
        clean=[r for r in first if r['right']==right and r['new']['passed']]
        if not clean:
            continue
        def priority(r):
            row=read(folder/'test'/f"{r['seed']}.json")
            entry=row['results']['new']
            used_sixth=any(m[2]==row['order'][0][5] for m in entry['plan'])
            return (right and not used_sixth,r['old']['passed'],-sum(r['old']['loss']),
                    not r['new']['drew'],r['new']['cost'],r['seed'])
        best=min(clean,key=priority)
        seed=best['seed']
        chosen[str(seed)]=h.publish(folder,topic,models,seed,conn)
    checked_export(folder/(topic.key+'-published.json'),chosen)


def evaluate(root,folder,models,conn=None,*,publish=False,library=False):
    """Compare v12 to a challenger without using old test outcomes for training."""
    result=dict(policies={k:duel.digest(m) for k,m in models.items()},original={},draws={})
    unique=set()
    all_rows={'original':[],'draws':[]}
    for prior,topic in topics():
        for label in ('original','draws'):
            if label=='original':
                rows=h.evaluate(folder,prior,models,conn)
                base=root/('v12' if prior.key=='hand-rg' else 'v11/hands')
                replay_original(folder,base,rows)
            else:
                rows=list(chain.from_iterable(h.evaluate(folder,c,models,conn,make_deal=draw_deal)
                                              for c in batches(topic)))
                complete(rows)
            stats=summary(rows)
            result[label][prior.key]=stats
            print(label,prior.key,stats['old'],stats['new'],'worse seat',len(stats['worse_seat']),
                  flush=True)
            all_rows[label].extend(rows)
            frozen(folder/(prior.key+'-'+label+'.json'),dict(stats,rows=rows),conn)
            for r in rows:
                duel.check(r['seed'] not in unique,'重复种子')
                unique.add(r['seed'])
        if publish and conn is not None and prior.key!='hand-trick':
            examples(folder,topic,models,rows[:140],conn)
    for label,rows in all_rows.items():
        result[label]['total']=summary(rows)
    frozen(folder/'checked.json',result,conn)
    if library:
        result['examples']=h.check_library(folder,[topic for _,topic in combos.courses()])
    return result


def inspect_reveals(folder):
    """Count real second previews separately from actually playing that card."""
    out={}
    for label in ('original','draws'):
        summary={}
        for c,_ in topics():
            rows=read(folder/(c.key+'-'+label+'.json'))['rows']
            counts=dict(considered=0,played=0,passed=0,rescued=0,three_cards=0,first_same=0)
            for r in rows:
                row=read(folder/'test'/f"{r['seed']}.json")
                old=row['results']['old']
                new=row['results']['new']
                plan=new['plan']
                counts['first_same']+=int(old['plan'][:1]==plan[:1])
                counts['three_cards']+=int(len(plan)==3)
                sixth=row['order'][0][5]
                used=any(m[2]==sixth for m in plan)
                if 'reveal' in new:
                    counts['considered']+=1
                    duel.check(new['reveal']['draw']==sixth,'实际预览有误')
                if used:
                    duel.check('reveal' in new and len(plan)==3 and plan[2][2]==sixth,
                               '尚未过两张牌就使用了第六张')
                    counts['played']+=1
                    counts['passed']+=int(r['new']['passed'])
                    counts['rescued']+=int(r['new']['passed'] and not r['old']['passed'])
            summary[c.key]=counts
        out[label]=summary
    return out


def audit(root,original,*,library=False):
    base,royal=rebuild_royal(root,original,library=library)
    current=combos.train_reveal(root)
    folder=root/'v14/checked'
    checked=evaluate(root,folder,dict(old=base,new=current),library=library)
    checked['reveals']=inspect_reveals(folder)
    checked['royal']=royal
    return current,checked
