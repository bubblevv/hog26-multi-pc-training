"""Certification for 2.6 opening decisions with an unknown sixth card.

Historical comparisons reuse a native receipt only when the entire decision
(including every possible continuation) is identical. On new deals, run all
three possible second previews for every decision that uses a preview or
changed in either lane. No test outcome is used to select these deals.
"""
from dataclasses import replace
from itertools import groupby
import json

from . import duel, tactic_combos as cb, tactic_control as ctl, tactic_cycle as cycle
from . import tactic_coverage as cv, tactic_hands as h, tactic_redraw as rd, tactics as t
from . import tactic_train as tr


def protect(previous,current):
    """Identify the training rows added since the last certified policy."""
    added={}
    for key,rows in previous['hands'].items():
        prior={tuple(map(tuple,p)):r for r,p in rows}
        extra=[]
        for i,(rank,plan) in enumerate(current['hands'][key]):
            moves=tuple(map(tuple,plan))
            if moves in prior:
                duel.check(prior.pop(moves)==rank,'基础招式的训练分数改变')
            else:
                extra.append(i)
        duel.check(not prior,'旧策略中已有的防守动作丢失')
        if extra:
            added[key]=extra
    return dict(current,added_openings=added)


def rebuild(root,previous,conn=None):
    first=ctl.train(root,previous,conn)
    second=cycle.train(root,first,conn)
    model=protect(previous,second)
    cv.frozen(root/'v17/specialist.json',model,conn)
    return model


def related():
    labels=(('guard','皇家巨人过牌补防'),('block','野猪过牌补防'),
            ('catch','气球过牌补防'),('cover','正桶过牌补防'))
    for (source,_),(key,title) in zip(cb.courses(),labels,strict=True):
        yield source,replace(source,key='hand-'+key,title='任意起手 · 换第六张 · '+title,plans=())


def new_deal(topic,right,index,batch):
    """Keep a shuffled hand. Rotate the visible draw, then rotate the sixth."""
    if batch not in range(12):
        raise ValueError('超出四种首张预览和三种后续预览')
    first=h.test_deal(topic,right,index)
    if not batch:
        return topic,first
    c=replace(topic,key=topic.key+'-'+str(batch))
    d=h.test_deal(c,right,index)
    sixth,draw=divmod(batch,4)
    remaining=first.order[0][4:].copy()
    fifth=remaining.pop(draw)
    own=first.order[0][:4]+[fifth,remaining.pop(sixth)]+remaining
    return c,t.Deal(d.seed,[own,first.order[1]])


def selected(topic,models,hand,draw):
    # Deliberately no access to the other three cards or any test receipt.
    for right in (False,True):
        decisions=h.decisions(models,topic.public(right),hand,76020,draw)
        if decisions['old']!=decisions['new'] or isinstance(decisions['new'],rd.Pending):
            return True
    return False


def measured(folder,c,right,d,models,stamp,conn):
    f=folder/'test'/f'{d.seed}.json'
    if conn is not None and not f.exists():
        f.parent.mkdir(exist_ok=True,parents=True)
        row=h.play(c,right,d,conn,models,stamp)
        # Serialize before validating so tuples have their on-disk form.
        h.validate(c,right,d,json.loads(json.dumps(row)),models,stamp)
        tr.save(f,row)
    row=cv.read(f)
    return row,h.validate(c,right,d,row,models,stamp)


def historical(root,folder,models,conn=None):
    """Recompare exactly the previous 700 + 2800 pairs after the v14 audit."""
    origin=root/'v14/checked'
    out={}
    for label in ('original','draws'):
        all_rows=[]
        reused=0
        for prior,topic in cv.topics():
            rows=[]
            before=cv.read(origin/(prior.key+'-'+label+'.json'))['rows']
            topics=[prior] if label=='original' else list(cv.batches(topic))
            make=h.test_deal if label=='original' else cv.draw_deal
            for c in topics:
                stamp=duel.digest([tr.signature(c),models])
                cue={r:c.public(r) for r in (False,True)}
                for right in (False,True):
                    for i in range(70):
                        d=make(c,right,i)
                        orig=before[len(rows)]
                        duel.check(orig['seed']==d.seed and orig['hand']==sorted(d.order[0][:4])
                                   and orig['draw']==d.order[0][4] and orig['right']==right,
                                   '历史起手发生变化')
                        choices=h.decisions(models,cue[right],d.order[0][:4],76020,d.order[0][4])
                        if choices['old']==choices['new']:
                            reused+=1
                            rows.append(dict(orig,old=orig['new'],reused=True))
                        else:
                            record,r=measured(folder,c,right,d,models,stamp,conn)
                            cv.same_opening(record,cv.read(origin/'test'/f'{d.seed}.json'))
                            duel.check(r['old']==orig['new'],'上轮两席塔损或费用有变化')
                            rows.append(dict(r,reused=False))
            stats=cv.summary(rows)
            cv.frozen(folder/(prior.key+'-'+label+'.json'),dict(stats,rows=rows),conn)
            print('historical',label,prior.key,stats['old']['passed'],stats['new']['passed'],
                  'worse seat',len(stats['worse_seat']),flush=True)
            all_rows.extend(rows)
        out[label]=dict(cv.summary(all_rows),reused=reused,native=len(all_rows)-reused)
    return out


def check_groups(rows):
    """Prove that every sixth card was tried with exactly the same initial move."""
    def key(r):
        return tuple(r['hand']),r['draw']
    seen=set()
    for (hand,draw),items in groupby(sorted(rows,key=key),key=key):
        group=list(items)
        remaining=set(range(8))-set(hand)-{draw}
        duel.check(len(group)==6 and len(remaining)==3 and
                   {(r['right'],r['sixth']) for r in group}==
                   {(side,k) for side in (False,True) for k in remaining},'第六张或左右路覆盖不全')
        for side in (False,True):
            for name in ('old','new'):
                first={tuple(r['first'][name]) for r in group if r['right']==side}
                duel.check(len(first)==1,'第一次落牌使用了隐藏信息')
        for r in group:
            duel.check(r['seed'] not in seen,'种子重复')
            seen.add(r['seed'])
    return len(seen)//6


def show_branches(folder,topic,rows,models,conn):
    """Publish an entire triple per lane, including unsuccessful continuations."""
    ids={}
    for right in (False,True):
        candidates=[r for r in rows if r['right']==right]
        if not candidates:
            continue
        def key(r):
            return tuple(r['hand']),r['draw']
        groups=[list(g) for _,g in groupby(sorted(candidates,key=key),key=key)]
        def priority(group):
            saved=sum(sum(r['old']['loss'])-sum(r['new']['loss']) for r in group)
            return (sum(r['new']['passed'] and not r['old']['passed'] for r in group),
                    sum(r['used'] for r in group),saved,sum(r['four'] for r in group),
                    -min(r['seed'] for r in group))
        triple=max(groups,key=priority)
        for r in triple:
            seed=r['seed']
            c,d=new_deal(topic,right,seed%100,r['batch'])
            ids[str(seed)]=h.publish(folder,c,models,seed,conn,deal=d,display=topic)
    cv.checked_export(folder/(topic.key+'-published.json'),ids)


def verify_library(folder):
    topics=[topic for _,topic in related()]
    ids=h.check_library(folder,topics)
    for topic in topics:
        shown=cv.read(folder/(topic.key+'-published.json'))
        for lane in (0,1):
            rows=[cv.read(folder/'test'/f'{s}.json') for s in shown if int(s)//1000%10==lane]
            if not rows:
                continue
            original=rows[0]
            order,enemy=original['order']
            duel.check(len(rows)==3 and {r['order'][0][5] for r in rows}==set(order[5:]) and
                       all(r['order'][0][:5]==order[:5] and r['order'][1]==enemy and
                           r['observed']==original['observed'] for r in rows),'对照组未固定前五张或对手')
            for name in ('old','new'):
                duel.check(all(r['results'][name]['plan'][:1]==original['results'][name]['plan'][:1]
                               for r in rows),'换第六张影响首手')
    return ids


def fresh(folder,models,conn=None,*,publish=False):
    result={}
    total=[]
    for prior,topic in related():
        chosen={(i,draw) for i,hand in enumerate(h.HANDS)
                for draw in range(8) if draw not in hand and selected(topic,models,hand,draw)}
        rows=[]
        for b in range(12):
            c,_=new_deal(topic,False,0,b)
            stamp=duel.digest([tr.signature(c),models])
            for right in (False,True):
                for i in range(70):
                    c,d=new_deal(topic,right,i,b)
                    if (i,d.order[0][4]) not in chosen:
                        continue
                    record,r=measured(folder,c,right,d,models,stamp,conn)
                    entry=record['results']['new']
                    plan=entry['plan']
                    sixth=d.order[0][5]
                    used=any(m[2]==sixth for m in plan)
                    if used:
                        duel.check('reveal' in entry and entry['reveal']['draw']==sixth
                                   and any(m[2]==sixth for m in plan[2:]),'第六张未实际预览')
                    first={n:(e['plan'][0] if e['plan'] else []) for n,e in record['results'].items()}
                    rows.append(dict(r,batch=b,sixth=sixth,first=first,used=used,
                                     four=len(plan)==4,preview='reveal' in entry))
        groups=check_groups(rows)
        duel.check(groups==len(chosen),'缺少有分支的起手')
        stats=dict(cv.summary(rows),openings=groups,preview=sum(r['preview'] for r in rows),
                   sixth=sum(r['used'] for r in rows),four=sum(r['four'] for r in rows))
        result[prior.key]=stats
        print('fresh',prior.key,stats['pairs'],stats['old'],stats['new'],
              'worse seat',len(stats['worse_seat']),flush=True)
        cv.frozen(folder/(topic.key+'.json'),dict(stats,rows=rows),conn)
        if publish and conn is not None:
            show_branches(folder,topic,rows,models,conn)
        total.extend(rows)
    result['total']=cv.summary(total)
    return result


def assess(root,previous,model,conn=None,*,publish=False,library=False):
    models=dict(old=previous,new=model)
    folder=root/'v17'
    report=dict(models={k:duel.digest(m) for k,m in models.items()})
    report.update(historical(root,folder/'history',models,conn))
    report['fresh']=fresh(folder/'fresh',models,conn,publish=publish)
    cv.frozen(folder/'verified.json',report,conn)
    if library:
        report['examples']=verify_library(folder/'fresh')
    return report
