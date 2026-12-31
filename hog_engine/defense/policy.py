"""Inference with a learned shortlist and two deterministic simulator seats."""
from typing import NamedTuple
from . import waves as w, rank, search


class Choice(NamedTuple):
    plan: tuple
    results: tuple
    considered: int
    raw: tuple


class Decision(NamedTuple):
    plan: tuple
    results: tuple
    turns: list
    raw: tuple
    push: dict | None


def followups(p, options, pending):
    """Keep the old continuation and both lanes available at a new reveal.

    Only change the focus for generating taps. Rank every line using the actual
    hand, elixir, units and complete public history at the new decision time.
    """
    w.validate(p, pending)
    plans = dict.fromkeys([(), pending, *options])
    latest = search.focus(p)
    for n in range(len(p.seen)-1, 0, -1):
        previous = p._replace(seen=p.seen[:n])
        prior = search.focus(previous)
        if prior == latest:
            continue
        old = search.options(previous)
        plans.update(dict.fromkeys(old))
        if (prior[3] >= 9) == (latest[3] >= 9):
            continue

        # Combine the first single-card response on each lane, in both orders.
        # Leave legality of the actual deployment to the engine in each seat.
        def singles(menu):
            choices = {}
            for plan in menu:
                if len(plan) == 1:
                    choices.setdefault(plan[0][1], plan[0])
            return choices.values()

        for a in singles(options):
            for b in singles(old):
                if a[1] == b[1]:
                    continue
                cost = w.COST[a[1]] + w.COST[b[1]]
                ready = p.tick + max(0, ((cost*1000-p.mana)*56+999)//1000)
                for first, second in ((a,b), (b,a)):
                    t = max(ready, first[0]+21, second[0])
                    if t <= p.tick+300:
                        plans[first, (t, *second[1:])] = None
    return list(plans)


def respond(cases,net,budget=8,pending=None):
    """Predict legal response order. Compare wait and a bounded shortlist in both seats."""
    def order(p, plans):
        if pending is not None:
            plans = followups(p, plans, pending)
        if net is None:
            return plans
        ranked = rank.sort(net, p, plans)
        # Reserve one rollout for finishing the old defence if it is still legal.
        return list(dict.fromkeys([(), pending, *ranked])) if pending else ranked

    rows=search.explore(cases,budget,order if net is not None or pending is not None else None)
    best=min(rows,key=lambda row:w.score(row[1]))
    if net is None:
        raw=rows[0]
    else:
        x=rank.features(cases[0].public,[a[0] for a in rows])
        raw=rows[int(rank.predict(net,x).argmax())]
    return Choice(best[0],best[1],len(rows),raw)


def decide(wave,single,combo,budget=8,follow=False,isolated=False):
    """Replan at each reveal, preserving every previous tap up to that point.

    The observed script is rebuilt from scratch at each decision. In particular, no
    unrevealed attacks exist in either simulator, even in the candidate rollouts.
    """
    prior=()
    pending=None
    turns=[]
    n=len(wave.red)
    for j in range(n if isolated else 1,n+1):
        current=w.prefix(wave,j)
        cases=w.pair(current,prior)
        net=single if j==1 or isolated else combo
        choice=respond(cases,net,budget,pending)
        turns.append(dict(tick=cases[0].now,hand=cases[0].public.hand,
                          mana=cases[0].public.mana,plan=choice.plan,options=choice.considered))
        if j<n:
            reveal=wave.red[j][0]+w.DELAY
            prior+=tuple(m for m in choice.plan if m[0]<reveal)
            pending=tuple(m for m in choice.plan if m[0]>=reveal)
    attack=reinforce(cases,choice.plan,choice.results) if follow else None
    return Decision(prior+choice.plan,choice.results,turns,choice.raw,attack)


def reinforce(cases,plan,base=None,reserve=2000):
    """Separate matched continuation. Try a same-lane Hog only behind healthy survivors."""
    if base is not None and any(not r.healthy for r in base):
        return None
    outcomes=[c.play(plan,save_clear=True) for c in cases]
    if base is not None and tuple(outcomes)!=base:
        raise RuntimeError('复核清场时刻失败')
    if any(not r.healthy for r in outcomes):
        return None
    last=(*cases[0].prior,*plan)
    earliest=max(max(r.clear for r in outcomes),last[-1][0]+20 if last else 0)
    at=earliest+max(0,max((4000+reserve-r.mana)*56+999 for r in outcomes)//1000)
    if at>earliest+60:
        return None
    after=[]
    balances=[]
    lanes=[]
    for case,r in zip(cases,outcomes):
        b=case.b
        b.load(case.transition)
        if at>r.clear:
            b.step([],at-r.clear)
        s=case.state()
        me=s['players'][case.seat]
        hog=w.e.keys()['hog-rider']
        survivors={a[5] for a in r.defenders}
        alive=[a for a in s['entities'] if a[0] in survivors and a[7]>0 and a[7]*2>=a[8]]
        if (s['game_over'] or not alive or hog not in me['hand'] or
                me['elixir_milli']<reserve+4000 or w.threats(s,case.foe)):
            return None
        lane=3 if max(alive,key=lambda a:a[7])[5]<9*w.e.TILE else 14
        lanes.append(lane)
        if lanes[0]!=lane:
            return None
        cmd=(case.seat,me['hand'].index(hog),*w.e.S.L.centre(lane,14,case.seat))
        if b.check_deploy(*cmd):
            return None
        (cid,error,tick,_,_),=b.step([cmd],1)
        if cid!=hog or error or tick!=w.START+at:
            raise RuntimeError('反打野猪与指令不符')
        balances.append(me['elixir_milli']-4000)
        while True:
            s=case.state()
            if s['game_over'] or not any(w.e.active(s,i) for i in (0,1)):
                break
            if s['tick']>w.START+6200:
                raise RuntimeError('反打未结算')
            b.step([],100)
        loss=w.e.HP-sum(s['players'][case.seat]['tower_hp'])
        gain=w.e.HP-sum(s['players'][case.foe]['tower_hp'])
        after.append((loss,gain,r.cost+4,s['tick']-w.START))
    delta=[a[1]-r.gain for a,r in zip(after,outcomes)]
    good=all(a[0]<=r.loss for a,r in zip(after,outcomes)) and min(delta)>0
    return dict(move=(at,0,lanes[0],14),after=after,reserve=balances,delta=delta,accept=good)
