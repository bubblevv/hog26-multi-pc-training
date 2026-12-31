"""Test a shared Hog decision against two defenders, no defense and a later barrel."""
from collections import Counter
from functools import lru_cache
from itertools import permutations,product
from pathlib import Path

from . import data, offline_air_relay as relay, offline_collect as pc
from . import offline_escort as attack, offline_next_wave as nxt, offline_lessons as lessons
from . import offline_push as push, waves as w
from .offline_options import H,L,F,E,S,M,I,C
from .offline_review import check

OUT = attack.OUT/'exam'
BASE = 1973000000
TEST = ((32,21),(37,21),(40,21),(54,22),(60,21),(65,22))
# The same commitment is used for all defender choices and barrel locations.
DEFENSE = (*product(attack.DEFENSES,TEST),('none',(0,0)))
HANDS = ((10000,attack.STANDARD),(8500,attack.SPARK),(10000,(H,F,L,M,I,C,S,E)))
TASKS = tuple(product(range(len(HANDS)),range(2),pc.SIDES,range(len(DEFENSE))))
BUCKETS = tuple(product(nxt.BARRELS,pc.SIDES))


def stamp():
    return data.signature(Path(__file__),*(Path(m.__file__) for m in
        (attack,pc,nxt,lessons,push,relay,relay.budget)),attack.OUT/'policy.json',relay.budget.OUT/'policy.json')


@lru_cache(maxsize=1)
def model():
    return data.read(attack.OUT/'policy.json',attack.stamp())['model']


def setup(task):
    i,j,side,n = task
    mana,base = HANDS[i]
    head = tuple(permutations(base[:4]))[j+1]
    order = head+base[4:6]+(base[6:] if not j else base[6:][::-1])
    key,(t,y) = DEFENSE[n]
    seed = BASE+i*100000+j*10000+side*1000+n*10
    if key=='none':
        return w.Wave(seed,order,mana,())
    return attack.wave(order,side,seed,mana,key,t,y+2*(key=='barbarians'))


def commit(hand,preview,mana):
    if not (type(mana)==int and 0<=mana<=10000 and len(set((*hand,preview)))==5
            and len(hand)==4 and all(type(k)==int and 0<=k<8 for k in (*hand,preview))
            and {H,L,F}.issubset(hand)):
        return None
    return model()['delay'] if mana==10000 and {S,E}.issubset((*hand,preview)) else 0


def reinforce(v,lag):
    if len(v.seen)!=1 or v.tick!=v.seen[0][0]+w.DELAY:
        return None
    t,key,form,x,y = v.seen[0]
    if form!='base' or key not in attack.DEFENSES or x not in (3,14):
        return None
    raw = model()['plans'][str(lag)][attack.branch(key,t)]
    move = attack.response(v,raw)
    if move is not None:
        return move
    # The forced low-elixir counterfactual cannot afford Fireball yet.
    for dt in range(1,80):
        p = tuple((a+dt,k,u,z) for a,k,u,z in raw)
        move = attack.response(v,p)
        if move is not None:
            return move
    return ()


def defend(v):
    identity = nxt.identify(v.seen[-1])
    if not identity or identity[0] not in nxt.BARRELS or v.tick!=v.seen[-1][0]+w.DELAY:
        return None
    key,side = identity
    for raw in relay.replies()[key]:
        p = push.mirror(tuple((v.seen[-1][0]+t,k,x,y) for t,k,x,y in raw),side)
        if lessons.available(v,p):
            return p
    return ()


def bucket(d,j,side,k):
    topic,other = BUCKETS[k]
    return nxt.append(d._replace(seed=d.seed+k+1),topic,side^other,(173,241)[j])


def sample(task):
    i,j,side,n = task
    d = setup(task)
    selected = commit(d.blue[:4],d.blue[4],d.mana)
    rows = []
    for lag in (0,model()['delay']):
        prefix = attack.opening(side,lag)
        view = None
        plan = prefix
        isolated = None
        if d.red:
            cases = w.pair(d,prefix)
            view = nxt.public(cases)
            play = reinforce(view,lag)
            plan += play
            isolated = nxt.resolve(cases,play)
        answers = []
        for k in range(len(BUCKETS)):
            wave = bucket(d,j,side,k)
            cases = w.pair(wave,plan)
            obs = nxt.public(cases)
            p = defend(obs)
            answers.append(dict(wave=wave,view=obs,defense=p,pair=nxt.resolve(cases,p)))
        rows.append(dict(lag=lag,view=view,plan=plan,isolated=isolated,answers=answers))
    return dict(wave=d,chosen=selected,rows=rows)


def inspect(task,d,r):
    i,j,side,n = task
    lag = r['lag']
    first = attack.opening(side,lag)
    plan = data.tuples(r['plan'])
    if d.red:
        v = w.Public(*data.tuples(r['view']))
        check(v.seen==d.red and v.played==first and first[-1][0]<d.red[0][0]
              and plan==first+reinforce(v,lag),'提前使用拦猪信息')
        isolated = r['isolated']
        hits = [attack.hit_count(s['gain']) for s in isolated]
        check(len(hits)==2,'缺席')
    else:
        check(plan==first and r['view'] is None,'对手未拦猪却补法术')
        hits = None
    outcomes = []
    for k,q in zip(range(len(BUCKETS)),r['answers'],strict=True):
        wave = bucket(d,j,side,k)
        v = w.Public(*data.tuples(q['view']))
        p = data.tuples(q['defense'])
        check(data.tuples(q['wave'])==wave and v.seen==wave.red and v.played==plan and
              plan[-1][0]<wave.red[-1][0] and defend(v)==p and len(q['pair'])==2,
              '接桶前读取了追击或遗漏防守')
        loss = [s['loss'] for s in q['pair']]
        # Count Hog hits only in the isolated comparison. Skeletons from
        # defending the barrel can themselves get tower damage later.
        outcomes.append(dict(loss=loss,cost=nxt.cost(plan+p),answer=bool(p),
                 gain=sum(s['gain'] for s in q['pair'])))
    return hits,outcomes


def run(jobs=8):
    tag = stamp()
    totals = {}
    ids = set()
    opening = {}
    misses = []
    check(not set(TEST)&set(attack.DROPS),'验收时机与训练相同')
    for task,r in nxt.blocks(OUT/'parts',TASKS,tag,sample,jobs):
        i,j,side,n = task
        d = setup(task)
        check(data.tuples(r['wave'])==d and d.blue!=attack.STANDARD,'牌序重复或变更')
        pick = commit(d.blue[:4],d.blue[4],d.mana)
        check(pick==r['chosen']==opening.setdefault((d.blue,d.mana),pick),'未共用先手')
        check([v['lag'] for v in r['rows']]==[0,model()['delay']],'对照缺失')
        both = [inspect(task,d,v) for v in r['rows']]
        for k in range(len(BUCKETS)):
            seed = bucket(d,j,side,k).seed
            check(seed not in ids,'重复题面')
            ids.add(seed)
            if max(both[int(bool(pick))][1][k]['loss']):
                misses.append(seed)
        for name,idx in (('policy',int(bool(pick))),('wait',0),('always',1)):
            hits,answers = both[idx]
            for split in ('total',DEFENSE[n][0],('ready','low','no_small')[i]):
                sc = totals.setdefault(split,{}).setdefault(name,Counter())
                if hits is not None:
                    sc.update(isolated=1,hog_both=int(min(hits)>0),hog_hits=sum(hits))
                for a in answers:
                    sc.update(groups=1,zero=int(not max(a['loss'])),loss=sum(a['loss']),
                              answered=int(a['answer']),cost=a['cost'],damage=a['gain'])
    check(len(ids)==len(TASKS)*len(BUCKETS),'遗漏脚本')
    print(totals['total'],'misses',len(misses),misses[:10],flush=True)
    data.write(OUT/'verified.json',dict(id=tag,policy=data.sha(attack.OUT/'policy.json'),
                                       scores=totals,misses=misses))


if __name__=='__main__':
    run()
