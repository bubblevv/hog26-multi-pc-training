"""Can the two cycle cards draw Minion Horde across the centre and save Fireball?"""
from functools import lru_cache
from itertools import product
from pathlib import Path

from . import data, offline_guide_exam as guide, offline_ice_hog as ice
from . import offline_lessons as lessons, offline_next_wave as nxt, waves as w
from .offline_options import C,E,F,H,I,M,S,L
from .offline_review import check

OUT = lessons.OUT/'horde'
BASE = 1995000000
SIZE = 60


def stamp():
    return data.signature(Path(__file__),Path(lessons.__file__),Path(nxt.__file__),
                          Path(ice.__file__),guide.OUT/'verified.json')


def candidates():
    for t,x,y in product(range(21,62,4), range(2,10),range(7,15)):
        yield ((t,E,x,y),)
    for t,x,y in product((21,26,33,41,49),range(4,11),(9,11,13,15)):
        for u,a,b in product((22,31,40,48,56,64,72),(3,5,7,9),(8,10,12)):
            if u!=t:
                yield tuple(sorted(((t,S,x,y),(u,E,a,b))))
    # Pull with a two-elixir body, keeping the Skeletons instead.
    for t,x,y in product((21,29,37), range(6,11),(9,11,13)):
        for u,a,b in product((31,41,52,64),(3,6,8),(9,11)):
            if t<u:
                yield (t,I,x,y),(u,E,a,b)


PLANS = tuple(dict.fromkeys(candidates()))
TASKS = tuple(range(0,len(PLANS),SIZE))


def wave(seed,order,side,x=3,y=17,mana=10000):
    return w.Wave(seed,order,mana,((0,'minion-horde','base',17-x if side else x,y),))


@lru_cache(None)
def field(side):
    return w.pair(wave(BASE+side,(S,E,M,I,F,C,L,H),side),())


def cross(c,p):
    """Count distinct opposing Minions entering the other half, from engine coordinates."""
    c.b.load(c.snapshot)
    ids=set()
    all_minions=set()
    moves={m[0]:m for m in p}
    right=c.wave.red[0][3]>8
    for t in range(c.now,600):
        if t in moves:
            lessons.deploy(c,moves[t])
        else:
            c.b.step([],1)
        state=c.state()
        for u in state['entities']:
            if u[1]!=c.foe or u[4]>=0 or not u[7]:
                continue
            all_minions.add(u[0])
            if (u[5]-9*w.e.TILE)*(-1 if right else 1)>0:
                ids.add(u[0])
        if not w.threats(state,c.foe) and t>=max(moves,default=c.now):
            break
    check(len(all_minions)==6 and not w.threats(state,c.foe),'未观察到完整的六只亡灵')
    return len(ids),w.e.HP-sum(state['players'][c.seat]['tower_hp'])


def sample(i):
    rows=[]
    for p in PLANS[i:i+SIZE]:
        loss=[]
        for side in ice.SIDES:
            plan=ice.action(p,0,side)
            for c in field(side):
                try:
                    c.b.load(c.snapshot)
                    for m in plan:
                        lessons.deploy(c,m)
                    loss.append(lessons.pc.damage(c))
                except w.Rejected:
                    loss.append(-1)
                if loss[-1]:
                    break
            if loss[-1]:
                break
        rows.append(loss)
    return rows


def run(jobs=6):
    tag=stamp()
    clean=[]
    for i,rows in nxt.blocks(OUT/'train',TASKS,tag,sample,jobs):
        for p,scores in zip(PLANS[i:i+SIZE],rows,strict=True):
            if scores==[0]*4:
                clean.append(p)
    print('trials',len(PLANS),'zero',len(clean),flush=True)
    model={}
    for k in (1,2,3):
        options=[p for p in clean if nxt.cost(p)==k]
        # Sample the kill path every tick to tell a real pull from a distraction.
        rows=[]
        for p in options:
            trace=[cross(c,ice.action(p,0,side)) for side in ice.SIDES for c in field(side)]
            check(all(loss==0 for count,loss in trace),'逐刻复核漏防')
            counts=[count for count,loss in trace]
            rows.append((-min(counts),-sum(counts),p))
        model[str(k)]=dict(count=len(rows),top=[[m,n,[list(r) for r in p]]
                                                for m,n,p in sorted(rows)[:48]])
        print(k,len(rows),sorted(rows)[:2],flush=True)
    return nxt.freeze(OUT/'policy.json',tag,model)


if __name__=='__main__':
    run()
