"""Held-out scripted waves with identical draws, placement, costs and seats."""
from collections import Counter
from functools import lru_cache
from pathlib import Path
import argparse
import hashlib
import numpy as np

from hog_engine import specialist_train
from . import waves as w, data, combos, policy, rank

S=w.e.S


def held_out(variant):
    """Exclude taps that auto-snap onto a training deployment on either seat."""
    waves = w.singles(variant, 'test')
    if variant[0]=='goblin-drill':
        # On seat 1, taps (13,7) and (12,6) both resolve to (12,7).
        waves = [a._replace(red=((*a.red[0][:3],16,7),)) if a.red[0][3:]==(13,7) else a
                 for a in waves]
    return waves


@lru_cache(1)
def adapter():
    _,models=specialist_train.read(data.BASE.parent)
    return S.Match(1,0,'giant',forms=True),models['warmup']


def frozen_plan(case):
    """Original warmup logits, restricted to the same 4 + 1 defensive horizon.

    Abilities are disabled in both arms. Re-query every 0.5s after the same reveal.
    The standard actor can spend a Hog. Its ordinary actions have their usual taps.
    """
    match,net=adapter()
    seat=case.seat
    match.seat=seat
    match.battle=case.b
    match.battle.load(case.snapshot)
    match.events=[(w.START+t,act[0],match.api[receipt[0]],receipt[3]//18)
                  for t,act,receipt in case.actions]
    allowed=set(case.public.hand+(case.public.next_card,))
    plan=[]
    for dt in range(0,301,10):
        s=case.state()
        t=s['tick']-w.START
        if s['game_over'] or not w.threats(s,case.foe) or len(plan)==4:
            break
        x,bias=match.observe(s,seat)
        logits=rank.learning.forward(net,x[None])[0][0]+bias
        logits[S.ABILITY]=S.INVALID
        for i in set(range(8))-allowed:
            for n in (1,49):
                logits[n+6*i:n+6*i+6]=S.INVALID
        action=int(logits.argmax())
        commands=[]
        if action:
            c=((action-1)%48)//6
            slot=s['players'][seat]['hand'].index(match.by_slug[w.ORDER[c]])
            px,py=match.point(action,seat,s)
            plan.append((t,c,px//w.e.TILE,case.y(py)))
            commands=[(seat,slot,px,py)]
            allowed.remove(c)
        receipt=case.b.step(commands,10)
        if commands:
            cid,err,tick,x,_=receipt[0]
            if err or tick!=w.START+t or cid!=match.by_slug[w.ORDER[c]]:
                raise RuntimeError('冻结对照出牌异常')
            match.events.append((tick,seat,match.api[cid],x//18))
    w.validate(case.public,plan)
    return tuple(plan)


def frozen(wave,isolated):
    results=[]
    for seat in (0,1):
        prior=()
        for j in range(len(wave.red) if isolated else 1,len(wave.red)+1):
            case=w.Battle(w.prefix(wave,j),prior,seat)
            plan=frozen_plan(case)
            if j<len(wave.red):
                prior+=tuple(m for m in plan if m[0]<wave.red[j][0]+w.DELAY)
        results.append((prior+plan,case.play(plan)))
    return results


def metrics(rows,new,base=None):
    n=len(rows)
    pairs=[r[new] for r in rows]
    flat=[r for pair in pairs for r in pair]
    def average(key):
        return round(sum(getattr(r,key) for r in flat)/len(flat),3)
    d=dict(n=n,zero=sum(max(r.loss for r in p)==0 for p in pairs),
           healthy_both=sum(all(r.healthy for r in p) for p in pairs),
           counter_both=sum(all(r.counter for r in p) for p in pairs),
           loss_disagrees=sum(p[0].loss!=p[1].loss for p in pairs),
           avg_worst=round(sum(max(a.loss,b.loss) for a,b in pairs)/n,3),
           **{'avg_'+k:average(k) for k in ('loss','hp','cost','counter','gain','mana')})
    if base:
        changes=[(w.score(r[new]),w.score(r[base])) for r in rows]
        d.update(better=sum(a<b for a,b in changes),worse=sum(a>b for a,b in changes),
                 tie=sum(a==b for a,b in changes),
                 safer=sum(a[:2]<b[:2] for a,b in changes),
                 leakier=sum(a[:2]>b[:2] for a,b in changes),
                 same_loss_better=sum(a[:2]==b[:2] and a<b for a,b in changes))
        # Paired uncertainty over opening pairs; never count the two seats independently.
        rng=np.random.default_rng(232454)
        for key in ('loss','hp','counter','cost'):
            delta=np.array([sum(getattr(a,key)-getattr(b,key) for a,b in zip(r[new],r[base]))/2
                            for r in rows])
            samples=np.concatenate([rng.choice(delta,(100,n)).mean(1) for _ in range(20)])
            d[key+'_delta_ci']=np.quantile(samples,[.025,.975]).round(3).tolist()
    return d


def compare(wave,net,other,budget,isolated):
    # For combos the first response is frozen; only the later policy is switched.
    trained=policy.decide(wave,net,other,budget,follow=True,isolated=isolated)
    ref=policy.decide(wave,None if isolated else net,None if isolated else net,budget,isolated=isolated)
    old=frozen(wave,isolated)
    if not isolated and trained.turns[0]!=ref.turns[0]:
        raise RuntimeError('组合对照的首次决策不同')
    wait=[c.play(()) for c in w.pair(wave,())]
    plans=dict(trained=trained.plan,control=ref.plan,warmup=[a for a,b in old],wait=())
    pair=dict(trained=trained.results,control=ref.results,warmup=[b for a,b in old],wait=wait)
    if isolated:
        plans['first'],pair['first']=trained.raw
    else:
        # Keep the initial response exactly as executed. Let the opponent complete
        # the push without any further blue taps after seeing the second card.
        second = wave.red[1][0]+w.DELAY
        opening = tuple(m for m in trained.turns[0]['plan'] if m[0]<second)
        plans['opening'] = opening
        pair['opening'] = tuple(c.play(()) for c in w.pair(wave, opening))
    return dict(wave=wave,plans=plans,pair=pair,turns=trained.turns,push=trained.push)


@lru_cache(None)
def model(path):
    net,meta=rank.load(path)
    if meta['blocks']!=6:
        raise ValueError('不可用试训权重进入留出评测')
    return net


def evaluate_group(task):
    tag,dest,items,source,target,budget=task
    if dest.exists():
        rows=data.read(dest,tag)['rows']
    else:
        single=model(source)
        other=model(target) if target else None
        rows=[compare(s,single,other,budget,not target) for s in items]
        data.write(dest,dict(id=tag,rows=rows))
    if [data.tuples(r['wave']) for r in rows]!=list(items):
        raise ValueError('评测未保持相同起手')
    return Counter(pairs=len(rows),zero=sum(all(s[0]==0 for s in row['pair']['trained']) for row in rows),
                   support=sum(bool(r['push'] and r['push']['accept']) for r in rows))


def tasks(out,stage,budget):
    single=out/'single.npz'
    combo=out/'combo.npz' if stage==2 else None
    if data.read(out/'single-source.json')['warmup']!=data.sha(data.BASE):
        raise ValueError('冻结基准已修改')
    sources=[Path(__file__),Path(policy.__file__),Path(rank.__file__),single,data.BASE]
    if combo:
        sources.extend([Path(combos.__file__),combo])
        if rank.load(combo)[1]['base']!=data.sha(single):
            raise ValueError('两个阶段的模型不配套')
    tag=data.signature(*sources)+'-'+str(budget)
    dest=out/f'eval-{stage}'
    if stage==1:
        for variant in w.e.VARIANTS:
            yield (tag,dest/('-'.join(variant)+'.json.gz'),held_out(variant),single,None,budget)
    else:
        for i in range(len(combos.ALL)):
            yield (tag,dest/f'{i:02}.json.gz',combos.waves(i,'test'),single,combo,budget)


def results(jobs):
    for tag,path,*_ in jobs:
        for row in data.read(path,tag)['rows']:
            row['pair']={k:tuple(w.Outcome(*r) for r in v) for k,v in row['pair'].items()}
            yield row


def summary(records):
    scored=[r['pair'] for r in records]
    report={k:metrics(scored,k,'control' if k=='trained' else None) for k in scored[0]}
    report['versus_warmup']=metrics(scored,'trained','warmup')
    if 'opening' in scored[0]:
        report['versus_opening']=metrics(scored,'trained','opening')
    pushes=[r['push'] for r in records if r['push']]
    good=[p for p in pushes if p['accept']]
    report['support']=dict(attempts=len(pushes),accepted=len(good),
                          avg_delta=round(sum(sum(p['delta']) for p in good)/max(1,2*len(good)),2))
    return report


def report(out,stage,budget):
    jobs=list(tasks(out,stage,budget))
    rows=list(results(jobs))
    if len(rows)!=len({r['wave'][0] for r in rows}):
        raise ValueError('测试起手重复')
    doc=dict(id=jobs[0][0],stage=stage,budget=budget,overall=summary(rows),
             warmup=data.sha(data.BASE),policy=data.sha(out/('combo.npz' if stage==2 else 'single.npz')))
    if stage==2:
        limit=len(combos.PROGRAMS)*10
        doc['seen_combinations']=summary(rows[:limit])
        doc['novel_combinations']=summary(rows[limit:])
    else:
        doc['by_kind']={k:summary([r for r in rows if w.CAT[r['wave'][3][-1][1]]['type']==k])
                        for k in ('troop','spell','building')}
    data.write(out/f'stage-{stage}-results.json',doc)
    print('Paired results',doc['overall'],flush=True)
    return doc


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--stage',type=int,choices=(1,2),required=True)
    parser.add_argument('--out',type=Path,default=w.OUT)
    parser.add_argument('--jobs',type=int,default=5)
    parser.add_argument('--budget',type=int,default=8)
    args=parser.parse_args()
    pending=list(tasks(args.out,args.stage,args.budget))
    data.produce(pending,args.jobs,args.out/f'eval-{args.stage}-progress.json',evaluate_group)
    report(args.out,args.stage,args.budget)
