"""PC lane decisions at three difficult Cannon placements, including earned low towers."""
from collections import Counter
from itertools import permutations, product
from pathlib import Path

from . import data, offline_collect as pc, offline_lessons as lessons, offline_next_wave as nxt
from . import offline_options as op, offline_push as push, offline_push_fit as fit, waves as w
from .offline_options import H, S, E, F, I, C, L, M
from .offline_review import check

OUT = lessons.OUT/'lanes'
BASE = 1960000000
CELLS = ((7,22),(7,20),(8,21))
TASKS = tuple(product(range(3),pc.SIDES))
OPENINGS = tuple(permutations((H,S,E,M)))
LOW = tuple(permutations((H,F,I,L)))


def stamp():
    return data.signature(Path(__file__), *(Path(m.__file__) for m in (pc,lessons,op,nxt,push,fit)))


def setup(i,side,stage,index):
    seed = BASE+i*10000+stage*1000+index*2+side
    if stage < 2:
        order = OPENINGS[index if not stage else index+1]+(C,I,L,F)
        at, prefix = 0, ()
    else:
        # H F I C L cycles back to a real second Hog. Vary whether the first Log hits.
        order = LOW[index]+(C,M,S,E)
        at = 1060+index*7
        prefix = ((0,H,1,14),(223,F,3,25),(350,I,3,2),(415,C,8,9),(505,L,3,14 if stage==2 else 5))
    enemy = (at,*push.cue(CELLS[i],side)[1:])
    return w.Wave(seed,order,10000,(enemy,)),push.mirror(prefix,side)


def candidates():
    for x,y in product((1,2,3,14,15,16),(12,13,14)):
        yield ((21,H,x,y),)
    for k,u,x,y,dt in product((S,E),(1,2,3),(1,2,3),(13,14),(1,5,9)):
        yield ((21,k,u,y),(21+dt,H,x,y))


def train(task):
    i,side = task
    d,prefix = setup(i,side,0,0)
    cases = w.pair(d,prefix)
    rows = []
    for p in candidates():
        actual = push.mirror(p,side)
        try:
            vals = nxt.resolve(cases,actual)
        except w.Rejected:
            continue
        slot = 1+int((p[-1][2]>=9) ^ side)
        # Keep damage to the intended princess only. Do not count king chip.
        gain = []
        for c,v in zip(cases,vals,strict=True):
            c.b.load(c.snapshot)
            for a in actual:
                lessons.deploy(c,a)
            before = c.public.towers[slot+3]
            state = pc.advance(c,850)
            gain.append(before-state['players'][c.foe]['tower_hp'][slot])
        if all(not v['loss'] and v['gain']==n>0 for n,v in zip(gain,vals,strict=True)):
            rows.append((p,gain))
    return rows


def learn(tag,jobs):
    scores = {}
    for (i,side),rows in nxt.blocks(OUT/'train',TASKS,tag,train,jobs):
        for p,gain in rows:
            check(len(gain)==2,'缺少炮位训练席位')
            scores.setdefault((i,data.tuples(p)),[]).extend(gain)
    model = {}
    for i,(x,y) in enumerate(CELLS):
        routes = {}
        for name,other in (('press',False),('switch',True)):
            choices = [(p,hp) for (idx,p),hp in scores.items()
                       if i==idx and (p[-1][2]>=9)==other and len(hp)==4]
            check(choices,'缺少可选路线')
            p,hp = min(choices,key=lambda v:(-min(v[1]),nxt.cost(v[0]),-sum(v[1]),v[0]))
            routes[name] = dict(plan=list(map(list,p)),floor=min(hp))
        model[f'{x}-{y}'] = routes
    print('lane rules',model,flush=True)
    return nxt.freeze(OUT/'policy.json',tag,model)


def routes(model,v):
    if (len(v.seen)!=1 or v.seen[0][1:3]!=('cannon','base') or v.tick!=v.seen[0][0]+w.DELAY
            or v.tick!=v.ready or len(v.towers)!=6 or len(v.hand)!=4 or H not in v.hand
            or len(set((*v.hand,v.next_card)))!=5 or type(v.mana) is not int or not 0<=v.mana<=10000):
        return None
    at,_,_,x,y = v.seen[0]
    side = x>=9
    rules = model.get(f'{17-x if side else x}-{y}')
    if not rules or min(v.towers[4:])<=0:
        return None
    choices = {}
    for key in ('press','switch'):
        raw = rules[key]
        plan = push.mirror(tuple((at+t,k,u,z) for t,k,u,z in raw['plan']),side)
        if not lessons.available(v,plan) or v.mana < (3+nxt.cost(plan))*1000:
            continue
        life = v.towers[4+(side ^ (key=='switch'))]
        # Taking a tower has priority. With equal crowns, prefer a lower-cost
        # lethal or the highest guaranteed damage while retaining three elixir.
        lethal = raw['floor']>=life
        score = (not lethal,nxt.cost(plan) if lethal else -raw['floor'],nxt.cost(plan),key)
        choices[key] = (plan,score)
    if not choices:
        return None
    pick = min(choices,key=lambda k:choices[k][1])
    return pick,{k:item[0] for k,item in choices.items()}


def measure(c,p,side):
    c.b.load(c.snapshot)
    for act in p:
        lessons.deploy(c,act)
    slot = 1+side
    s = c.state()
    events = []
    while any(w.e.active(s,k) or w.pending_damage(s,k) for k in (0,1)):
        check(not s['game_over'] and s['tick']<w.START+c.now+1500, '绕炮结算超时')
        start = c.b.save()
        c.b.step([],24)
        end = c.state()
        if s['players'][c.foe]['tower_hp']!=end['players'][c.foe]['tower_hp']:
            c.b.load(start)
            for _ in range(24):
                c.b.step([],1)
                after = c.state()
                for j,(a,b) in enumerate(zip(s['players'][c.foe]['tower_hp'],
                                             after['players'][c.foe]['tower_hp'],strict=True)):
                    if a>b:
                        active = any(u[1]==c.foe and u[3]==w.e.keys()['cannon'] and u[7]>0
                                     for u in after['entities'])
                        hit = j==slot and fit.confirm(s,after,c.seat,side)
                        events.append((after['tick']-w.START,j,a-b,active,hit))
                s = after
        s = end
    home,away = (s['players'][k]['tower_hp'] for k in (c.seat,c.foe))
    return dict(loss=w.e.HP-sum(home),gain=w.e.HP-sum(away),events=events,slot=slot,
                damage=c.public.towers[slot+3]-away[slot],kill=away[slot]==0)


def exam(task):
    i,side,stage = task
    model = data.read(OUT/'policy.json')['model']
    rows = []
    for j in range(8):
        d,prefix = setup(i,side,stage,j)
        cases = w.pair(d,prefix)
        v = cases[0].public
        check(v==cases[1].public and len(v.units)==1, '开局未清干净或换边观察不同')
        pick,plans = routes(model,v)
        check(len(plans)==2, '缺少同手对照')
        controls = {'bare':plans['press'][-1:]}
        result = {}
        for name,p in {**plans,**controls}.items():
            pair = [measure(c,p,side ^ (name=='switch')) for c in cases]
            result[name] = dict(plan=p,pair=pair)
        rows.append(dict(wave=d,prefix=prefix,view=v,pick=pick,routes=result))
    return rows


def run(jobs=6):
    tag = stamp()
    model = learn(tag,jobs)
    results = {}
    ids = set()
    tasks = [(i,s,stage) for i,s in TASKS for stage in (1,2,3)]
    for (i,side,stage),rows in nxt.blocks(OUT/'exam',tasks,tag,exam,jobs):
        check(len(rows)==8,'牌序数不同')
        for j,r in enumerate(rows):
            d,prefix = setup(i,side,stage,j)
            check((data.tuples(r['wave']),data.tuples(r['prefix']))==(d,prefix)
                  and d.seed not in ids, '题面重复或不同')
            ids.add(d.seed)
            view = w.Public(*data.tuples(r['view']))
            pick,plans = routes(model,view)
            check(view.played==prefix and view.seen==d.red and pick==r['pick'],'选路变化')
            plans['bare'] = plans['press'][-1:]
            hp = view.towers[4+side]
            group = results.setdefault(str(hp),Counter())
            group.update(groups=1, switched=int(pick=='switch'),cost=nxt.cost(plans[pick]))
            for name in (*plans,'chosen'):
                route = r['routes'][pick if name=='chosen' else name]
                check(data.tuples(route['plan']) == plans[pick if name=='chosen' else name]
                      and len(route['pair'])==2,'路线或席位缺失')
                for v in route['pair']:
                    check(v['gain']==w.e.HP-sum(view.towers[3:])+sum(h[2] for h in v['events'])
                          and v['damage']==sum(h[2] for h in v['events'] if h[1]==v['slot'])
                          and v['kill']==(view.towers[3+v['slot']]==v['damage']),'塔损事件不符')
                group[name+'_kill'] += int(all(v['kill'] for v in route['pair']))
                group[name+'_hit'] += int(all(v['damage']>0 and not v['loss'] for v in route['pair']))
                group[name+'_live'] += int(all(any(h[-1] for h in v['events']) for v in route['pair']))
                group[name+'_damage'] += sum(v['damage'] for v in route['pair'])
    print(results,flush=True)
    data.write(OUT/'verified.json',dict(id=tag,policy=data.sha(OUT/'policy.json'),scores=results))


if __name__=='__main__':
    run()
