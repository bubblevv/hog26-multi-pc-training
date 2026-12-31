"""A visible Skeletons preview after Cannon. Train in the presence of the moving Musketeer."""
from itertools import product
from pathlib import Path

from . import data, offline_air_relay_exam as exam, offline_air_relay as relay
from . import offline_collect as pc, offline_next_wave as nxt, offline_lessons as lessons, waves as w
from .offline_options import E,F,S,L,C
from .offline_review import check

OUT = relay.OUT/'draw'
BASE = 1964000000
TRAIN = ((97,305),(111,318),(119,331),(126,340),(105,365),(121,382))
JOBS = tuple(product((30,43),pc.SIDES,range(len(TRAIN))))


def stamp():
    return data.signature(Path(__file__),*(Path(m.__file__) for m in (exam,relay,pc,nxt,lessons)),
                          relay.OUT/'policy.json',relay.budget.OUT/'policy.json',relay.air.OUT/'policy.json')


def situation(j,side,ice,at,offset):
    d,_ = relay.wave(j,side,0,False)
    order = d.blue[2:4]+d.blue[:2]+d.blue[4:]
    start = relay.air.scenario(order,side,BASE+offset,ice)
    return start,relay.incoming(start,at,0)


def trigger(v):
    if (len(v.seen)!=3 or len(v.played)!=2 or v.played[-1][1]!=C or
            v.next_card!=S or S in v.hand or v.seen[0][1]!='balloon' or
            v.seen[1][1]!='ice-spirit' or v.tick!=v.seen[-1][0]+w.DELAY):
        return None
    side = v.seen[0][3]>=9
    if nxt.identify(v.seen[-1])!=('hog',side):
        return None
    if F in v.hand:
        return 'fire'
    return 'freeze' if {E,L}.issubset(v.hand) else None


def candidates(key):
    if key=='fire':
        for t,y,lag,x,z in product((21,25,29,32,34),(10,11,12,13),(5,8,11),(2,3,4),(10,11,12)):
            yield ((t,F,3,y),(t+lag,S,x,z))
    else:
        for t,x,y,lag,z in product((21,23,25,27,31),(2,3,4),(8,9,10),(6,9,12),(10,11)):
            for late in (45,51,58):
                yield ((t,E,x,y),(t+lag,S,3,z),(late,L,3,7))


def absolute(v,plan):
    side = v.seen[0][3]>=9
    return relay.air.mirror(tuple((v.seen[-1][0]+t,k,x,y) for t,k,x,y in plan),side)


def train(task):
    j,side,n = task
    d,full = situation(j,side,*TRAIN[n],10*JOBS.index(task))
    _,a = relay.opening(d,side)
    plan = a.played+relay.attack(a,exam.model())
    cases = w.pair(full,plan)
    v = nxt.public(cases)
    key = trigger(v)
    check(key is not None,'没有触发翻牌')
    rows = []
    for raw in candidates(key):
        p = absolute(v,raw)
        try:
            loss = [pc.play(c,p) for c in cases]
        except w.Rejected:
            loss = None
        rows.append(loss)
    return dict(wave=full,view=v,key=key,loss=rows)


def fit(jobs=6):
    tag = stamp()
    boards = {}
    for task,r in nxt.blocks(OUT/'train',JOBS,tag,train,jobs):
        j,side,n = task
        _,full = situation(j,side,*TRAIN[n],10*JOBS.index(task))
        v = w.Public(*data.tuples(r['view']))
        key = trigger(v)
        check(full==data.tuples(r['wave']) and full.red==v.seen and key==r['key'], '训练题面不同')
        board = boards.setdefault(key,{})
        for p,vals in zip(candidates(key),r['loss'],strict=True):
            if vals is not None:
                check(len(vals)==2,'缺席位')
                board.setdefault(p,[]).extend(vals)
    model = {}
    for k,board in boards.items():
        clean = {p for p,hp in board.items() if len(hp)==4*len(TRAIN) and not any(hp)}
        def rank(p):
            stable = sum((*p[:i],(t+d,c,x,y),*p[i+1:]) in clean for i,(t,c,x,y) in enumerate(p)
                         for d in range(-8,9) if d)
            return -stable,abs(p[0][0]-24),p
        print(k,len(clean),'/',len(board),sorted(clean,key=rank)[:2],flush=True)
        check(clean,'缺少稳定补防')
        model[k] = [list(m) for m in min(clean,key=rank)]
    return nxt.freeze(OUT/'policy.json',tag,model)


def respond(v,model):
    if len(v.seen)!=3:
        return None
    key = trigger(v)
    side = v.seen[0][3]>=9
    if key is None:
        return relay.after(v,side)
    moves = absolute(v,model[key])
    if not lessons.available(v,moves):
        return relay.after(v,side)
    return moves,relay.counter(v.tick,v.hand,v.mana,moves,side)


if __name__=='__main__':
    fit()
