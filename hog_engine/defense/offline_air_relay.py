"""React to a third enemy card after defending Balloon. No hidden hand or future reads."""
from collections import Counter
from functools import lru_cache
from itertools import product
from pathlib import Path

from . import data, offline_air_cover as air, offline_budget_reply as budget, offline_collect as pc
from . import offline_lessons as lessons, offline_next_wave as nxt, offline_options as op, waves as w
from .offline_options import H, E, L, I, F, M
from .offline_review import check

OUT = budget.OUT/'relay'
BASE = 1962000000
KINDS = ('hog','barrel','offset')
MODES = ('both','ice','wait')
# Each opening is shared across the six possible third plays, including the mirror.
FOLLOW = tuple(product(KINDS,pc.SIDES))
TRAIN = (0,6,24,31,52,60,63,66,69,90,91,92,93,94,95)
TRAIN_AT = (309,353)
TEST = ((102,307),(113,332),(124,379))
SILENT = 420


def stamp():
    return data.signature(Path(__file__),*(Path(m.__file__) for m in (air,budget,pc,lessons,nxt,op)),
                          air.OUT/'policy.json',budget.OUT/'policy.json',nxt.LABELS)


@lru_cache(maxsize=1)
def replies():
    model = data.read(budget.OUT/'policy.json',budget.stamp())['model']
    # With Skeletons already used to draw Cannon, the Spirit may be in preview.
    # A deep Log buys time to draw it. The three cards cost seven elixir.
    extra = ((21,L,3,3),(26,E,2,9),(47,F,3,10))
    return {key: data.tuples(model[key])+((extra,) if key=='hog' else ()) for key in KINDS}


@lru_cache(maxsize=1)
def shields():
    return data.read(air.OUT/'policy.json',air.stamp())['model']


def wave(j,side,phase,train):
    ice,at = (110,TRAIN_AT[phase]) if train else TEST[phase]
    # Preserve the starting set and the queue. Never reuse the same complete
    # hand order from tuning in the final exam for a given queue.
    original = air.deal(j,False,113)
    if train:
        head = original.blue[1:4]+original.blue[:1]
    else:
        head = original.blue[:4]
    seed = BASE+int(train)*100000+phase*10000+j*100+side*10
    return air.scenario(head+original.blue[4:],side,seed,ice),at


def opening(d,side):
    first,obs = air.observe(d,side)
    prior = first+air.decide(obs,shields(),side)
    state = nxt.public(w.pair(d,prior))
    return obs,state


def branch(v):
    if (len(v.seen)!=2 or len(v.played) not in (2,3) or v.seen[0][1:3]!=('balloon','base')
            or v.tick!=v.seen[-1][0]+w.DELAY or v.mana<2500 or not {I,H}.issubset(v.hand)):
        return None
    side = v.seen[0][3]>=9
    if not air.offense(v,side):
        return None
    return str(v.played[-1][1])+str(int(len(v.played)==3))


def attack(v,model):
    name = model.get(branch(v))
    if name not in MODES:
        return None
    offer = air.offense(v,v.seen[0][3]>=9)
    return offer[:{'both':2,'ice':1,'wait':0}[name]]


def after(view,side):
    """Decide from the actual full hand after the third enemy play, then save two elixir."""
    if (len(view.seen)!=3 or view.tick!=view.seen[-1][0]+w.DELAY or
            len(view.hand)!=4 or len(set((*view.hand,view.next_card)))!=5):
        return None
    event = view.seen[-1]
    target = nxt.identify(event)
    if not target or target[0] not in KINDS:
        return None
    key,other = target
    move = ()
    for raw in replies()[key]:
        q = air.mirror(tuple((event[0]+t,k,x,y) for t,k,x,y in raw),other)
        if lessons.available(view,q):
            move = q
            break
    return move, counter(view.tick,view.hand,view.mana,move,side)


def counter(tick,hand,mana,move,side):
    if H not in hand:
        return ()
    balance = mana*56
    for t,k,x,y in move:
        balance = min(560000,balance+(t-tick)*1000)-w.COST[k]*56000
        tick = t
    dt = max(21,(336000-balance+999)//1000)
    return air.mirror(((tick+dt,H,1,14),),side)


def incoming(d,at,index):
    key,other = FOLLOW[index]
    return nxt.append(d._replace(seed=d.seed+index+1),key,(d.red[0][3]>=9) ^ other,at)


def fight(d,plan,side):
    pair = w.pair(d,plan)
    v = nxt.public(pair)
    reply,late = after(v,side)
    final = plan+reply+late
    check(sum(m[1]==H for m in final)==1, '反打野猪次数不符')
    outcome = nxt.resolve(pair,reply+late)
    return dict(view=v,reply=reply,late=late,pair=outcome)


def sample(task):
    j,side,phase = task
    d,at = wave(j,side,phase,True)
    obs,view = opening(d,side)
    key = branch(view)
    rows = []
    for mode in MODES:
        plan = view.played+attack(view,{key:mode})
        check(plan[-1][0]<at,'反攻和追击时机重叠')
        cases = [fight(incoming(d,at,n),plan,side) for n in range(len(FOLLOW))]
        rows.append(dict(mode=mode,plan=plan,cases=cases))
    return dict(wave=d,obs=obs,view=view,rows=rows)


def audit_start(d,side,r):
    obs = data.tuples(r['obs'])
    v = w.Public(*data.tuples(r['view']))
    check(d==data.tuples(r['wave']) and obs[0]==42 and set(obs[1])==set(d.blue[:5])-{M}
          and obs[2]==d.blue[5], '第一手后可见牌有误')
    prior = air.mirror(((21,M,4,10),),side)+air.decide(obs,shields(),side)
    check(v.played==prior and v.seen==d.red and v.tick==d.red[-1][0]+w.DELAY
          and set(v.hand)==set(d.blue[:4+len(prior)])-{m[1] for m in prior}
          and v.next_card==d.blue[4+len(prior)], '第二波前手牌不符')
    return v


def audit_result(d,plan,side,r):
    v = w.Public(*data.tuples(r['view']))
    check(v.played==plan and v.seen==d.red and len(r['pair'])==2 and plan[-1][0]<d.red[-1][0],
          '追击出现前改变了进攻')
    check(after(v,side)==(data.tuples(r['reply']),data.tuples(r['late'])), '追击选招不同')
    loss = [s['loss'] for s in r['pair']]
    damage = [s['gain'] for s in r['pair']]
    return Counter(groups=1,clean=int(not any(loss)),hit=int(not any(loss) and min(damage)>0),
                   loss=sum(loss),damage=sum(damage),cost=nxt.cost(plan)+nxt.cost(r['reply'])+nxt.cost(r['late']),
                   late=int(bool(r['late'])),answered=int(bool(r['reply'])))


def fit(tag,jobs):
    board = {}
    tasks = product(TRAIN,pc.SIDES,range(len(TRAIN_AT)))
    for (j,side,phase),r in nxt.blocks(OUT/'train',tasks,tag,sample,jobs):
        d,at = wave(j,side,phase,True)
        check(d.blue!=wave(j,side,0,False)[0].blue,'训练牌序和留出牌序相同')
        v = audit_start(d,side,r)
        key = branch(v)
        for name,row in zip(MODES,r['rows'],strict=True):
            plan = v.played+attack(v,{key:name})
            check(row['mode']==name and data.tuples(row['plan'])==plan and len(row['cases'])==len(FOLLOW),
                  '训练分支缺失')
            s = board.setdefault(key,{}).setdefault(name,Counter())
            for n,outcome in enumerate(row['cases']):
                s.update(audit_result(incoming(d,at,n),plan,side,outcome))
    def rank(score):
        return (-score['hit'],score['loss'],-score['damage'],score['cost'],score['late'])
    model = {k:min(row,key=lambda m:rank(row[m])) for k,row in board.items()}
    check(set(model)==set(shields()),'未覆盖全部补防手牌')
    print(model,flush=True)
    for k,row in board.items():
        print(k,[(name,v['groups'],v['hit'],v['loss'],v['damage']) for name,v in row.items()],flush=True)
    data.write(OUT/'scores.json',dict(id=tag,board=board))
    return nxt.freeze(OUT/'policy.json',tag,model)


if __name__=='__main__':
    fit(stamp(),6)
