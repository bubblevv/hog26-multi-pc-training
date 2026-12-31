"""Train opt-in PC King activation decisions from labelled pulls and timing tolerance."""
from concurrent.futures import ProcessPoolExecutor
import json
from pathlib import Path

from . import data, offline_activation as king, offline_chain as chain, offline_collect as pc
from . import offline_king_search as ks, offline_options as op, offline_policy as policy, waves as w
from .offline_options import C,S,E,I,L
from .offline_review import check

OUT = pc.OUT/'activation'
NEW = ks.TOPICS
DOUBLE = (C,S,E,I,L,C)


def controls(topic, plan):
    tests = king.controls(plan)
    if len(plan) >= 2:
        tests['last'] = plan[-1:]
    if len(plan) == 3:
        tests.update(no_first=plan[1:], no_middle=plan[:1]+plan[-1:])
    if topic == 'double':
        tests['late'] = plan[:5]+((plan[-1][0]+32, *plan[-1][1:]),)
        tests['plain'] = ((21,C,8 if plan[0][2]==9 else 9,12),)
    return tests


def evaluate(cases, topic, plan):
    pair = [king.outcome(c,plan) for c in cases]
    refs = {name:[king.outcome(c,p) for c in cases] for name,p in controls(topic,plan).items()}
    required = {k:v for k,v in refs.items() if k not in ('late','plain')}
    return dict(plan=plan,hp=pair,controls=refs,passed=all(map(king.clean,pair)) and king.needed(required))


def neighbors(plan):
    for i, (t,k,x,y) in enumerate(plan):
        for offset in (-4,-2,2,4):
            yield plan[:i]+((t+offset,k,x,y),)+plan[i+1:]


def viable(cases, plan):
    if plan[0][0]<w.DELAY or any(a[0]>=b[0] for a,b in zip(plan,plan[1:])):
        return False
    try:
        return all(king.clean(king.outcome(c,plan)) for c in cases)
    except w.Rejected:
        return False


def measure(task):
    topic, index, plans = task
    cases = [w.pair(ks.deal(topic,side,1,index),()) for side in pc.SIDES]
    rows = []
    for plan in plans:
        pair = (plan,op.mirror(plan))
        try:
            trials = [evaluate(c,topic,p) for c,p in zip(cases,pair,strict=True)]
        except w.Rejected:
            rows.append(dict(plan=plan,accepted=False))
            continue
        ok = all(t['passed'] for t in trials)
        if topic == 'double':
            # Require enough time to refill at 9.4 starting elixir and a genuine late miss.
            ok &= plan[-1][0] >= 148 and all(not any(map(king.clean,r['controls']['late'])) for r in trials)
        row = dict(plan=plan,accepted=ok,paired=trials)
        if ok:
            row['steady'] = [all(viable(c,p) for c,p in zip(cases,(q,op.mirror(q)),strict=True))
                             for q in neighbors(plan)]
        rows.append(row)
    return dict(topic=topic,index=index,rows=rows)


def rank(row):
    p = row['plan']
    return (sum(w.COST[m[1]] for m in p),max(king.KING-h[0] for r in row['paired'] for h in r['hp']),
            -sum(row['steady']),p)


def train(out, jobs=6):
    files = [king.OUT/'policy.json',ks.OUT/'candidates.json',chain.OUT/'candidates.json']
    stamp = data.signature(*(Path(m.__file__) for m in (king,ks,chain,pc,op)),Path(__file__),*files)
    model = data.read(files[0])
    check(set(model)==set(king.TOPICS)-set(NEW),'首轮开王题变化')
    proposals = data.read(files[1])['topics']
    proposals['spirit'] = data.read(files[2])
    batch = []
    for topic in NEW:
        items=data.tuples(proposals[topic]['passed'])
        for i in range(0,len(items),6):
            batch.append((topic,i//6,items[i:i+6]))
    def path(t):
        return out/'train'/f'{t[0]}-{t[1]}.json.gz'
    todo=[t for t in batch if not path(t).exists()]
    print('train timing robustness',len(todo),'blocks',flush=True)
    if todo:
        with ProcessPoolExecutor(jobs) as pool:
            for task, block in zip(todo,pool.map(measure,todo),strict=True):
                data.write(path(task),dict(id=stamp,**block))
    for topic in NEW:
        valid = []
        for t in batch:
            if topic != t[0]:
                continue
            doc=data.read(path(t),stamp)
            check((doc['topic'],doc['index'])==t[:2], '训练分组错误')
            for p,r in zip(t[2],doc['rows'],strict=True):
                check(p==data.tuples(r['plan']),'计划不同')
                if r['accepted']:
                    check(len(r['paired'])==2 and all(u['passed'] for u in r['paired']) and
                          len(r['steady'])==4*len(p),'候选数据不完整')
                    valid.append(r)
        check(valid, f'{topic} 没有两路均通过的候选')
        best = min(valid,key=rank)
        model[topic]=[r['plan'] for r in best['paired']]
        print(topic,'eligible',len(valid),'neighbors',sum(best['steady']),'/',len(best['steady']),
              'choice',best['plan'],flush=True)
    result = dict(id=stamp,model=model)
    file = out/'policy.json'
    if file.exists():
        check(data.read(file)==result, '开王策略重建不同')
    else:
        data.write(file,result)
    print('frozen', data.sha(file),flush=True)
    return model


def activation(model, public):
    """Only confirmed fixed cues. No seat, seed, hidden queue or assumed sixth card."""
    if public.tick!=w.DELAY or public.ready!=public.tick or public.played:
        return None
    try:
        policy.opening_key(public.hand,public.next_card)
    except ValueError:
        return None
    if type(public.mana) is not int or not 0<=public.mana<=10000:
        return None
    for topic, lanes in model.items():
        key,x,y,_ = king.TOPICS[topic]
        for right in pc.SIDES:
            if public.seen!=((0,key,'base',17-x if right else x,y),):
                continue
            plan=data.tuples(lanes[right])
            cards=tuple(m[1] for m in plan)
            visible=set(public.hand)|{public.next_card}
            if not cards or cards[0] not in public.hand or not set(cards)<=visible:
                return None
            if topic=='double':
                if cards!=DOUBLE or visible!=set(DOUBLE):
                    return None
                # Four other cards must be committed, then the original Cannon must refill.
                ready=0
                for t,*_ in plan[:5]:
                    ready=max(t+1,ready+policy.REFILL)
                if plan[5][0]<ready:
                    return None
            elif len(cards)!=len(set(cards)):
                return None
            mana, last=public.mana,public.tick
            for i,(at,card,u,v) in enumerate(plan):
                if at<last+int(i>0) or not 0<=u<18 or not 0<=v<32:
                    return None
                mana=min(10000,mana+(at-last)*1000//56)-w.COST[card]*1000
                if mana<0:
                    return None
                last=at
            return plan
    return None


if __name__=='__main__':
    train(OUT)
