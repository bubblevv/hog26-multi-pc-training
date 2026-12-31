"""Two sequential decisions with an unannounced second threat.

The lesson format calls everything before the last decision 'observed'.
Friendly taps in that prefix are calculated by the first policy call. Verify
them separately, so a scripted first defence cannot pass as a policy decision.
"""
import json
from dataclasses import replace

from . import duel, skillbook, tactics as t, tactic_train as tr, tactic_review as review


def fit_follow(path,base,conn=None):
    """Learn a Log timing over several delays, without keying on the delay."""
    if conn is not None:
        path.mkdir(exist_ok=True,parents=True)
    groups=[]
    c=skillbook.series()[5]
    offers=tuple(((tick,t.L,x,y),) for tick in (22,26,30,34,38,42,46,50,54,58)
                 for x,y in ((1,2),(2,2),(2,3),(1,3),(1,1)))
    for i,gap in enumerate((76,90,105,120,140)):
        for right in (False,True):
            d=t.deal(c,right,'train',i)
            first,last=c.public(right)
            prior=t.wave_response(base,first,d.order[0][:4],76020,save_log=True)
            duel.check(prior==((20,0,t.C,t.reflect(8,right),11),),'原先架炮计划已改变')
            case=replace(c,cue=(c.cue[0],(20,t.C,8,11),(gap,*c.cue[-1][1:])),plans=offers)
            f=path/f'{d.seed}.json'
            if conn is not None and not f.exists():
                sample=tr.Trial(case,right,d,conn).sample()
                tr.save(f,dict(sample,version=tr.signature(case)))
            sample=json.loads(f.read_bytes())
            duel.check(sample['version']==tr.signature(case) and sample['seed']==d.seed and
                       sample['state']==t.visible(case.public(right)),'补防训练回执不匹配')
            options=[]
            for score,plan,pair in sample['actions']:
                cmd=tuple((gap+a,*m) for a,*m in plan)
                cost=sum(t.COST[m[2]] for m in plan)
                duel.check(cmd in case.choices(right) and len(pair)==2 and
                           round(t.loss(case,pair,cost),4)==score,'补防动作或代价有误')
                options.append((score,plan))
            duel.check(any(not p for _,p in options),'补防缺少对照')
            groups.append((t.visible([last]),options))
    model=t.fit(groups)
    result=path/'follow.json'
    if conn is not None and not result.exists():
        tr.save(result,model)
    saved=json.loads(result.read_bytes())
    duel.check(duel.digest(model)==duel.digest(saved),'补防模型无法还原')
    return saved


def gang_follow_key(history):
    """Pool delays only for a same-lane edge Barrel after the exact cheap defence."""
    if len(history)!=4:
        return None
    first,spirit,skeletons,last=history
    right=first[3]==14
    if (tuple(first[1:])!=(1,'goblin-gang',t.reflect(3,right),17)
            or tuple(last[1:])!=(1,'goblin-barrel',t.reflect(1,right),4)
            or not 75<=last[0]-first[0]<=145
            or tuple(spirit[1:3])!=(0,t.E) or tuple(skeletons[1:3])!=(0,t.S)
            or not first[0]<spirit[0]<skeletons[0]<last[0]):
        return None
    return json.dumps([t.visible(history[:-1]),t.visible([last])],separators=(',',':'))


def decide(model,history,hand,raw,save,follow):
    if not history:
        return ()
    if save and follow is not None:
        if len(history)==1 and tuple(history[0][1:3])==(1,'goblin-gang') and t.L in hand:
            opener=t.wave_response(follow,history[0],hand,raw,save_log=True)
            if opener:
                return opener
        key=gang_follow_key(history)
        if key in follow:
            moves=t.choose(follow,key,set(hand)&{t.L},raw)
            if moves:
                return tuple((history[-1][0]+dt,*m) for dt,*m in moves)
        reply=t.follow_barrel(follow,history,hand,raw)
        if reply is not None:
            return reply
    return t.wave_response(model,history[-1],hand,raw,save_log=save) or ()


def fit_gang_follow(path,base,openers,conn=None):
    """Test Log starts and offsets against the actual two-cost first policy.

    Train on separate deals with a fixed public first play. The same action
    must work across the delay range. Save both seat scores and check costs.
    """
    if conn is not None:
        path.mkdir(parents=True,exist_ok=True)
    c=skillbook.series()[1]
    groups=[]
    for right in (False,True):
        for i,gap in enumerate((75,80,83,86,90,96,104,113,125,136,145),20):
            d=t.deal(c,right,'train',i)
            case=replace(c,cue=(c.cue[0],(gap,*c.cue[1][1:])))
            first,last=case.public(right)
            prior=decide(base,[first],d.order[0][:4],76020,True,openers)
            key=gang_follow_key([first,*prior,last])
            duel.check(key is not None,'前置动作非低费团伙解法')
            offers=[((dt,0,t.L,t.reflect(x,right),y),)
                    for x,y in ((1,1),(2,1),(1,2),(2,2),(1,3),(2,3))
                    for dt in (38,40,42,44,46,48,50)]
            version=duel.digest([tr.signature(case),d,key,offers])
            f=path/f'{d.seed}.json'
            if conn is not None and not f.exists():
                q=tr.Trial(case,right,d,conn)
                q.cue=(first,*prior,last)
                data=[]
                for (move,) in offers:
                    pair=q.pair([(gap+move[0],*move[1:])])
                    data.append([list(map(tr.score,pair)),tr.threats(q)])
                tr.save(f,dict(seed=d.seed,version=version,results=data))
            sample=json.loads(f.read_bytes())
            duel.check(sample['seed']==d.seed and sample['version']==version and
                       len(sample['results'])==len(offers),'滚木训练回执不符')
            choices=[]
            for action,(scores,alive) in zip(offers,sample['results'],strict=True):
                duel.check(len(scores)==len(alive)==2 and all(len(z)==3 and min(z)>=0
                           for z in scores),'滚木训练缺少完整两席')
                choices.append((t.loss(case,scores,t.COST[t.L])+4000*any(alive),action))
            groups.append((key,choices))
    table=t.fit(groups)
    f=path/'logs.json'
    if conn is not None and not f.exists():
        tr.save(f,table)
    saved=json.loads(f.read_bytes())
    duel.check(duel.digest(saved)==duel.digest(table),'滚木落点表与训练数据不符')
    return saved


def prefer_log_margin(table, stride=2):
    """Rank tied single-Log actions by timing tolerance, using training costs only.

    A missing sample ends the window. Keep locations separate and prefer
    the later middle sample in an even-length run. Never displace a better
    measured score, or mix these decisions with the generic Barrel table.
    """
    if type(stride) is not int or stride<=0:
        raise ValueError('滚木训练步长应为正整数')
    result={}
    for key,rows in table.items():
        samples={}
        for score,plan in rows:
            if len(plan)!=1 or tuple(plan[0][1:3])!=(0,t.L):
                raise ValueError('滚木窗口限单手补防')
            at,_,_,x,y=plan[0]
            if (at,x,y) in samples:
                raise ValueError('同一滚木方案重复计分')
            samples[at,x,y]=score

        def rank(row):
            score,((at,_,_,x,y),)=row
            def span(step):
                n=0
                while samples.get((at+(n+1)*step,x,y))==score:
                    n+=1
                return n
            early,late=span(-stride),span(stride)
            return score,-min(early,late),-(early+late),-early,at,x,y

        result[key]=sorted(rows,key=rank)
    return result


def fit_openers(path,model,conn=None,*,extra=None):
    """Price each first defence over a mixture of future attacks, never by attack.

    Only use no-damage, Log-free candidates from the single Gang training task.
    At the Barrel, use the existing single-card response with the updated hand.
    Neither the time nor the target of the second tap enters the first key.
    """
    if conn is not None:
        path.mkdir(parents=True,exist_ok=True)
    groups=[]
    for c in skillbook.series():
        if c.cue[0][1]!='goblin-gang':
            continue
        for right in (False,True):
            first=c.public(right)[0]
            key=t.visible([first])
            pool=[*model[key],*(extra or {}).get(key,())]
            options=list(dict.fromkeys(tuple(map(tuple,p)) for score,p in pool if score<4000 and p
                                       and all(m[2]!=t.L for m in p)))
            duel.check(options and max(p[-1][0] for p in options)<75,'第一波候选无效')
            for i,gap in enumerate((75,80,86,91,97,103,108,114,119,126,134,141)):
                case=replace(c,cue=(c.cue[0],(gap,*c.cue[1][1:])))
                d=t.deal(case,right,'train',i)
                events=case.public(right)
                f=path/f'{d.seed}.json'
                plans=[expected(model,events,d.order,True,{key:[[0,p]]}) for p in options]
                duel.check(all(q==p and len(last)==1 and last[0][2]==t.L
                               for p,(q,last) in zip(options,plans,strict=True)),'训练首手或补防无法重建')
                version=duel.digest([tr.signature(case),events,d,plans])
                if conn is not None and not f.exists():
                    trial=tr.Trial(case,right,d,conn)
                    trial.cue=(first,)
                    results=[]
                    for prior,last in plans:
                        pair=trial.pair((*prior,events[-1],*last))
                        results.append(dict(scores=list(map(tr.score,pair)),remaining=tr.threats(trial)))
                    tr.save(f,dict(seed=d.seed,version=version,results=results))
                sample=json.loads(f.read_bytes())
                duel.check(sample['seed']==d.seed and sample['version']==version and
                           len(sample['results'])==len(options),'首波训练回执不符')
                rows=[]
                for result,(prior,last) in zip(sample['results'],plans,strict=True):
                    scores=result['scores']
                    duel.check(len(scores)==len(result['remaining'])==2 and
                               all(len(s)==3 and min(s)>=0 for s in scores),'缺失训练席位')
                    cost=sum(t.COST[m[2]] for m in prior+last)
                    value=t.loss(case,scores,cost)+4000*any(result['remaining'])
                    rows.append((value,prior))
                groups.append((key,rows))
    trained=t.fit(groups)
    f=path/'openers.json'
    if conn is not None and not f.exists():
        tr.save(f,trained)
    saved=json.loads(f.read_bytes())
    duel.check(duel.digest(trained)==duel.digest(saved),'首波动作表无法还原')
    return saved


def expected(model,events,order,save,follow=None):
    """Independently reconstruct hand and mana at each enemy tap."""
    deck=list(order[0])
    time,raw=0,76020
    plans=[]
    history=[]
    for event in events:
        duel.check(time<=event[0] and event[1]==1,'敌方事件早于前一轮动作结束')
        raw=min(100000,raw+178*(event[0]-time))
        time=event[0]
        history.append(event)
        plan=decide(model,history,deck[:4],raw,save,follow)
        history.extend(plan)
        for tick,side,k,_,_ in plan:
            raw=min(100000,raw+178*(tick-time))-10000*t.COST[k]
            duel.check(time<tick and not side and k in deck[:4] and raw>=0,'两波选招手牌或费用不符')
            deck[deck.index(k)]=deck.pop(4)
            deck.append(k)
            time=tick
        plans.append(plan)
    return plans


def play(c,right,deal,conn,model,save,follow=None):
    trial=tr.Trial(c,right,deal,conn)
    first,second=c.public(right)
    trial.cue=(first,)
    pair=[]
    for seat in (0,1):
        game=trial.begin(seat)
        actions=[]
        history=[]
        for event in (first,second):
            if event==second:
                tr.play(game,[event])
            player=game.state['players'][seat]
            hand=[tr.nb.HOG.index(o['cardId']) for o in player['hand']]
            history.append(event)
            moves=decide(model,history,hand,player['elixirRaw']-178,save,follow)
            history.extend(moves)
            actions.append(moves)
            tr.play(game,moves)
        duel.check(actions==expected(model,(first,second),deal.order,save,follow),'实机选招和离线复核不一致')
        pair.append(trial.finish(game,()))
    prior,plan=actions
    enemies=tr.threats(trial)
    idle=trial.pair((*prior,second))
    return dict(seed=deal.seed,order=deal.order,permutation=trial.perm,observed=[first,*prior,second],
                plan=plan,pair=pair,remaining=enemies,wait=idle,
                policy=duel.digest(model if follow is None else [model,follow]),save=save)


def run(path,model,conn=None,publish=False,follow=None,*,start=None,gaps=None):
    from .native_lesson import pack
    summary=[]
    if conn is not None:
        path.mkdir(exist_ok=True,parents=True)
    prefixes={}
    stamp=duel.digest(model if follow is None else [model,follow])
    if start is None and gaps is None:
        start,gaps=(50,(84,99,132)) if follow is None else (60,(78,95,115,84,99,132))
    duel.check(isinstance(start,int) and gaps and 0<=start<start+len(gaps)<=100 and
               all(75<=dt<=145 for dt in gaps),'两波验收区间或间隔无效')
    for c in skillbook.series():
        for right in (False,True):
            for i,dt in enumerate(gaps,start):
                # The route and Barrel variant are never sent to the first call.
                case=replace(c,cue=(c.cue[0],(dt,*c.cue[1][1:])))
                d=t.deal(case,right,'test',i)
                a,b=case.public(right)
                result=dict(seed=d.seed,key=c.key,right=right,first=a,second=b)
                permutation=None
                for save in (False,True):
                    f=path/f'{d.seed}-{int(save)}.json'
                    if conn is not None and not f.exists():
                        tr.save(f,play(case,right,d,conn,model,save,follow))
                    row=json.loads(f.read_bytes())
                    if permutation is None:
                        permutation=row['permutation']
                    duel.check(row['permutation']==permutation,'两波对照的洗牌映射不同')
                    prior,plan=expected(model,(a,b),d.order,save,follow)
                    duel.check(row['save']==save and row['order']==d.order and row['seed']==d.seed and
                               row['policy']==stamp and row['observed']==list(map(list,(a,*prior,b)))
                               and row['plan']==list(map(list,plan)),'连续动作无法重建')
                    key=(a,save,tuple(sorted(d.order[0][:4])))
                    duel.check(prefixes.setdefault(key,prior)==prior,'第一步受到后续题设影响')
                    for idle in (False,True):
                        record=pack(case,row,wait=idle)
                        duel.check(record['games'][0]['end']==case.duration,'提前结束')
                    passed=review.passed('guard',row['pair'],row['wait'],row['remaining'])
                    if save:
                        duel.check(prior and t.L not in {m[2] for m in prior} and
                                   plan and t.L in {m[2] for m in plan},'没有按预期留滚木接桶')
                    entry=dict(prior=prior,plan=plan,passed=passed,scores=list(map(tr.score,row['pair'])),
                               spent=sum(t.COST[m[2]] for m in prior+plan))
                    if save and publish and i==start:
                        entry['matches']=review.publish(case,row,conn)
                    result['reserve' if save else 'free']=entry
                summary.append(result)
    if conn is not None:
        tr.save(path/'summary.json',summary)
    print('series',len(summary),{k:sum(v[k]['passed'] for v in summary) for k in ('reserve','free')},flush=True)
    return summary
