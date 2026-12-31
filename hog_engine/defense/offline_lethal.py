"""Calibrate spell range on legal PC positions and defend the opposite Knight."""
from concurrent.futures import ProcessPoolExecutor
from itertools import permutations, product
from pathlib import Path

from . import data, offline_collect as pc, offline_finish_search as prefix
from . import offline_lessons as lessons, offline_options as op, waves as w
from .offline_options import H, M, I, C, S, E, F, L
from .offline_review import check

OUT=prefix.OUT/'knight'
BASE=1955100000
# (initial tower HP after the first eight taps, Log lane, Ice Golem lane)
SCENES=((557,False,True),(557,True,False),(825,False,True),(1000,True,True))
KNIGHT_TIMES=(2050,2080,2060,2070,2100,2120)
HANDS=tuple(permutations((H,E,F,L)))


def setup(n,side,j):
    initial,log,ice=SCENES[n]
    tag=data.signature(Path(prefix.__file__))
    prior=data.tuples(data.read(prefix.OUT/'prefixes.json',tag)['table'][str(initial)])
    prior+=((1190,F,3,25),(1222,L,3,14 if log else 5),(1312,S,14,1),(1404,C,8,10),
            (1505,I,3 if ice else 14,1),(1665,M,14,1))
    wave=w.Wave(BASE+n*1000+j*10+side,HANDS[4*j]+(S,C,I,M),10000,
                ((KNIGHT_TIMES[j],'knight','base',3 if side else 14,30),))
    return wave,op.mirror(prior) if side else prior


def measure():
    rows=[]
    for side in pc.SIDES:
        for c in w.pair(*setup(3,side,0)):
            t=c.now
            hp=c.public.towers[4+side]
            check(hp>310,'以未溢出的单法术测量伤害')
            damage=[]
            for plan in ((),((t,L,3,14),),((t,F,3,25),),((t,F,3,25),(t+13,L,3,14))):
                c.b.load(c.snapshot)
                for a in op.mirror(plan) if side else plan:
                    lessons.deploy(c,a)
                state=pc.advance(c,t+190)
                damage.append(hp-state['players'][c.foe]['tower_hp'][1+side])
            check(damage[0]==0 and damage[3]==damage[1]+damage[2] and 0<damage[1]<damage[2]<damage[3]<hp,
                  '无法隔离法术伤害')
            rows.append(damage)
    check(all(r==rows[0] for r in rows),'法术换边伤害不同')
    return dict(log=rows[0][1],ball=rows[0][2],both=rows[0][3])


def plans(t,side):
    guard=((t+214,S,11,9),(t+224,E,14,10))
    for name,seq in (('log',((t,L,3,14),)),('ball',((t,F,3,25),)),
                     ('both',((t,F,3,25),(t+13,L,3,14))),('hog',((t,H,1,14),))):
        yield name,op.mirror(seq+guard) if side else seq+guard


def decide(model,v):
    if (len(v.seen)!=1 or v.seen[0][1:] not in (('knight','base',3,30),('knight','base',14,30))
            or v.seen[0][0]+w.DELAY!=v.tick or v.ready!=v.tick or set(v.hand)!={H,E,L,F}
            or v.next_card!=S or v.mana<6000 or len(v.towers)!=6):
        return None
    side=v.seen[0][3]==3
    hp=v.towers[4+side]
    if hp<=0 or hp>model['max_hp']:
        return None
    for key,plan in plans(v.tick,side):
        if (key=='hog' or hp<=model[key]) and lessons.available(v,plan):
            return key,plan
    return None


def resolve(case,plan,side):
    """The prior push has already taken 100 seconds. Bound the remaining wave."""
    case.b.load(case.snapshot)
    for action in plan:
        lessons.deploy(case,action)
    state=case.state()
    while not state['game_over'] and any(w.e.active(state,k) or w.pending_damage(state,k)
                                         for k in (0,1)):
        check(state['tick']<w.START+case.now+2200, '残局收尾未结算')
        case.b.step([],32)
        state=case.state()
    home=state['players'][case.seat]['tower_hp']
    away=state['players'][case.foe]['tower_hp']
    return dict(loss=w.e.HP-sum(home),gain=w.e.HP-sum(away),kill=away[1+side]==0,
                target=away[1+side],end=state['tick']-w.START)


def trial(task):
    n,side,j=task
    wave,prior=setup(*task)
    cases=w.pair(wave,prior)
    view=cases[0].public
    check(view[:7]==cases[1].public[:7] and view.towers==cases[1].public.towers,'换边状态有变化')
    check(view.towers[:4]==(7728,4858,4858,7728) and min(view.towers[4:])>0,'非双塔残局')
    name,plan=decide(data.read(OUT/'policy.json',stamp())['model'],view)
    def result(p):
        return [resolve(c,p,side) for c in cases]
    routes={k:dict(plan=p,pair=result(p)) for k,p in plans(view.tick,side)}
    routes['skip']=dict(plan=plan[:-2],pair=result(plan[:-2]))
    routes['hold']=dict(plan=(),pair=result(()))
    return dict(wave=wave,prior=prior,visible=view[:7],towers=view.towers,choice=name,routes=routes)


def stamp():
    return data.signature(Path(__file__),Path(prefix.__file__),Path(lessons.__file__),prefix.OUT/'prefixes.json')


def run(jobs=5):
    token=stamp()
    model=dict(**measure(),max_hp=1000)
    print('calibration',model,flush=True)
    target=OUT/'policy.json'
    if target.exists():
        check(data.read(target,token)['model']==model, '法术模型变化')
    else:
        data.write(target,dict(id=token,model=model))
    tasks=list(product(range(4),pc.SIDES,range(len(KNIGHT_TIMES))))
    def path(t):
        n,side,j=t
        return OUT/('train' if j<2 else 'exam')/f'{n}-{int(side)}-{j}.json.gz'
    todo=[t for t in tasks if not path(t).exists()]
    if todo:
        with ProcessPoolExecutor(jobs) as pool:
            for t,row in zip(todo,pool.map(trial,todo),strict=True):
                data.write(path(t),dict(id=token,**row))
    result={}
    for t in tasks:
        n,side,j=t
        r=data.read(path(t),token)
        check((data.tuples(r['wave']),data.tuples(r['prior']))==setup(*t),'残局牌序变化')
        public=w.Public(*data.tuples(r['visible']),(),tuple(r['towers']))
        name,plan=decide(model,public)
        check(r['choice']==name and data.tuples(r['routes'][name]['plan'])==plan,'选招无法还原')
        hp=public.towers[4+side]
        routes=r['routes']
        check(all(len(v['pair'])==2 for v in routes.values()),'缺少末局回执')
        picked=routes[name]['pair']
        ok=lessons.success('finish',picked,routes['hold']['pair'])
        if j>=2:
            score=result.setdefault(hp,dict(choice=name,groups=0,passed=0,skip_loss=0,spell_kill=0))
            check(score['choice']==name,'相同塔血的选择不一致')
            score['groups']+=1
            score['passed']+=int(ok)
            score['skip_loss']+=int(all(v['loss'] for v in routes['skip']['pair']))
            score['spell_kill']+=int(all(v['kill'] for v in routes['both']['pair']))
    print(result,flush=True)
    data.write(OUT/'verified.json',dict(id=token,policy=data.sha(target),damage=model,scores=result))


if __name__=='__main__':
    run()
