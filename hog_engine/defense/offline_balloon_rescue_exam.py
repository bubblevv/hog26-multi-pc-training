"""Recheck the 68 guide exercises and pressure-test the late Balloon response."""
from collections import Counter, defaultdict
from itertools import permutations, product
from pathlib import Path
from random import Random

from . import data, offline_balloon_rescue as fit, offline_next_wave as nxt, waves as w
from .offline_options import H,M,I,C,S,E,L
from .offline_review import check

guide, air, ls = fit.guide, fit.air, fit.ls
OUT = fit.OUT/'exam'
BASE = 2023100000
BRANCHES = (C,S,E,L)
TIMES = tuple(range(108,119))
TASKS = tuple(product(BRANCHES,TIMES,range(3)))


def trade(cases, plan, side):
    return [ls.simulate(case, plan, 'trade', side) for case in cases]


def stamp():
    return data.signature(Path(__file__), Path(fit.__file__), Path(nxt.__file__), Path(guide.__file__),
                          Path(ls.__file__), fit.OUT/'policy.json',guide.OUT/'verified.json')


def trace(cases, plan):
    out = []
    for c in cases:
        c.b.load(c.snapshot)
        timeline = []
        for t,k,x,y in plan:
            obs = ls.pc.observe(c,ls.pc.advance(c,t))
            check(k in obs[1] and obs[3] >= 1000*w.COST[k], '真实手牌或费用不足')
            timeline.append(obs)
            ls.deploy(c,(t,k,x,y))
        out.append(timeline)
    check(out[0] == out[1], '两席回手不同')
    return out[0]


def double_cycle(cases, v, side):
    """When the second draw is too late, record it without treating the tap as a rescue."""
    out = []
    for c in cases:
        c.b.load(c.snapshot)
        rows = []
        for t in range(v.tick,v.tick+22):
            state = ls.pc.advance(c,t)
            obs = ls.pc.observe(c,state)
            alive = any(e[1] == c.foe and e[3] == w.e.keys()['balloon'] and e[7] > 0 for e in state['entities'])
            rows.append((obs,alive))
            if t < v.tick+2:
                k = next(x for x in (S,E,L,I) if x in obs[1])
                ls.deploy(c,air.mirror(((t,k,3,9),),side)[0])
        out.append(rows)
    return out


def verify_book():
    scores = defaultdict(Counter)
    details = []
    for i,side,j,topic,r in guide.records():
        wave,prefix = guide.scenario(i,side,j)
        view = w.Public(*data.tuples(r['public']), (), ())
        plan = fit.rescue(view)
        old = data.tuples(r['plan'])
        result = r['pair']
        poked = topic.key == 'kite-loon'
        check(poked or plan is None, '其他题被覆盖')
        if poked:
            pair = w.pair(wave,prefix)
            check(nxt.public(pair) == view and trade(pair,old,side) == result
                  and trade(pair,(),side) == r['control'], '原题复算不一致')
            decision = fit.route(pair[0])
            check(decision == fit.route(pair[1]) == (plan or old,None), '两席选招有差异')
            selected = decision[0]
            timeline = trace(pair,selected)
            result = trade(pair,selected,side)
            diag = double_cycle(pair,view,side) if not plan else None
            details.append(dict(wave=wave,prior=prefix,view=view,plan=selected,pair=result,old=old,
                                before=r['pair'],control=r['control'],payments=timeline,draws=diag))
        current = plan or old
        before, after = (ls.success(topic.mode,res,r['control']) for res in (r['pair'],result))
        stats = Counter(groups=1, before=int(before), zero_or_pass=int(after), changed=int(current != old),
                        replay=int(poked), dropped=int(before and not after),
                        worse=sum(a['loss']>b['loss'] for a,b in zip(result,r['pair'],strict=True)),
                        loss=sum(a['loss'] for a in result), old_loss=sum(a['loss'] for a in r['pair']),
                        gain=sum(a['gain'] for a in result), old_gain=sum(a['gain'] for a in r['pair']),
                        cost=nxt.cost(current),old_cost=nxt.cost(old))
        for key in ('all',topic.key):
            scores[key].update(stats)
    total = scores['all']
    check(len(scores)==69 and total['groups']==1088 and len(details)==16 and total['before']==992
          and total['dropped']==total['worse']==0, '原题复核失败')
    print('book',dict(total),'late',dict(scores['kite-loon']),flush=True)
    return scores,details


def order(k,j):
    # Three unseen full orders per visible trigger, shared across both lanes.
    items = []
    deck = fit.order(k)
    banned = set(guide.orders(42)) | {fit.order(c) for c in BRANCHES}
    for head,tail in product(permutations(deck[:4]),permutations(deck[6:])):
        seq = (*head,*deck[4:6],*tail)
        if seq not in banned:
            items.append(seq)
    Random(BASE+k).shuffle(items)
    return items[j]


def scenario(task,side):
    k,t,j = task
    return air.scenario(order(k,j),side,BASE+2*TASKS.index(task)+side,t)


def sample(task):
    k,t,j = task
    rows = []
    for side in fit.SIDES:
        d=scenario(task,side)
        prefix=fit.prefix(side)
        pair=w.pair(d,prefix)
        v=nxt.public(pair)
        p=fit.rescue(v)
        check(fit.branch(v)==k and p and fit.rescue(pair[1].public)==p, '决策未触发')
        paid=trace(pair,p)
        rows.append(dict(wave=d,view=v,plan=p,pair=trade(pair,p,side),control=trade(pair,(),side),
                         omit=trade(pair,tuple(m for m in p if m[1]!=C),side),paid=paid))
    return rows


def run(jobs=2):
    tag=stamp()
    check(data.read(fit.OUT/'policy.json',fit.stamp())['model']==fit.model(), '策略变化')
    scores,details=verify_book()
    tests=defaultdict(Counter)
    seeds=set()
    for task,rows in nxt.blocks(OUT/'parts',TASKS,tag,sample,jobs):
        k,t,j=task
        for side,r in zip(fit.SIDES,rows,strict=True):
            d=scenario(task,side)
            v=w.Public(*data.tuples(r['view']))
            p=fit.rescue(v)
            check(d==data.tuples(r['wave']) and d.seed not in seeds and v.seen==d.red
                  and v.played==fit.prefix(side) and v.tick==t+21 and not v.units and not v.towers
                  and p==data.tuples(r['plan']) and ls.available(v,p) and fit.branch(v)==k
                  and len(r['pair'])==len(r['control'])==len(r['omit'])==2, '错题、错位或策略变化')
            seeds.add(d.seed)
            for m,obs in zip(p,r['paid'],strict=True):
                check(m[0]==obs[0] and m[1] in obs[1] and obs[3]>=1000*w.COST[m[1]], '回手或费用不符')
            stats=Counter(groups=1,passed=int(ls.success('trade',r['pair'],r['control'])),
                          omit=int(ls.success('trade',r['omit'],r['control'])),
                          loss=sum(a['loss'] for a in r['pair']), gain=sum(a['gain'] for a in r['pair']),
                          control_gain=sum(a['gain'] for a in r['control']),cost=nxt.cost(p))
            for key in ('all',w.ORDER[k],str(t)):
                tests[key].update(stats)
    check(len(seeds)==2*len(TASKS), '外测组数不完整')
    misses={k:v['groups']-v['zero_or_pass'] for k,v in scores.items()
            if k!='all' and v['groups']!=v['zero_or_pass']}
    print('unseen',dict(tests['all']),'misses',misses,flush=True)
    data.write(OUT/'verified.json',dict(id=tag,policy=fit.stamp(),book=scores,details=details,misses=misses,
               complete=68-len(misses),unseen=tests))


if __name__=='__main__':
    run()
