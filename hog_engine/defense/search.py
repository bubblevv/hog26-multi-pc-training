"""Generate legal defences from the four visible cards plus the next draw."""
from itertools import permutations
import math
from . import waves as w

AIR = frozenset(k for k,c in w.CAT.items() if any(
    u.get('movement')=='air' for u in c['forms']['base']['units'])) | {'clone'}
TARGET = w.DIRECT | {'clone','barbarian-barrel','royal-delivery'}
# A defence can cycle into a musketeer, but never consult the sixth card.
PAIRS = ((3,1),(1,3),(1,5),(1,4),(2,1),(3,4),(3,5),(2,4),(2,5),(5,1),
         (4,1),(4,3),(5,3),(4,5),(5,4),(7,1),(1,7),(7,5),(3,7),(4,7),
         (5,7),(6,5),(6,4),(3,6),(2,7),(7,4),(5,6),(1,2),(7,3),(6,1))
TRIPLES = ((4,1,3),(5,1,3),(3,1,5),(1,3,4),(1,3,5),(1,5,4),(1,4,5),
           (4,3,1),(5,3,1),(1,2,4),(2,1,5),(3,4,5),(3,5,4),(1,7,5),
           (4,7,5),(3,7,5),(1,5,7),(7,4,5),(5,7,4),(7,3,4),(3,5,6))


def focus(p):
    # Aim at a continuing push, even if the latest card was a support spell.
    return next((r for r in reversed(p.seen) if r[1] in TARGET or
                 w.CAT[r[1]]['type']!='spell'),p.seen[-1])


def options(p):
    _,key,form,x,y=focus(p)
    right=x>=9
    tower,mid,inner,near=(14,9,10,12) if right else (3,8,7,5)
    front=tower if x not in (8,9) else x
    direct=key in w.DIRECT
    split=any((v[3]>=9)!=right for v in p.seen)
    if w.placement_profile(key)=='split':
        lanes={u[1]>=9 for u in p.units if u[0] and not u[5]}
        split |= len(lanes)==2
    opposite=17-tower
    double=(key in ('mirror','goblin-barrel') and form=='ev1') or split
    # Entries are (delay from readiness, tap x, tap y).
    lag=min(50,max(0,y-17)*9) if not direct else 0
    catch=19 if key=='goblin-barrel' else 0
    pos={
        1:[(0,near,9),(0,mid,7),(lag,near,11),(0,tower,4),(0,inner,11)],
        2:[(0,17-mid,13),(8,inner,12),(lag,near,9),(0,tower,8)],
        3:[(0,mid,10),(0,mid,9),(lag,inner,11),(lag,mid,11),(0,near,12)],
        4:[(6+lag,front,13),(0,near,11),(25+lag,tower,9),(0,mid,13)],
        5:[(0,front,14),(lag+14,tower,11),(lag+25,near,10),(0,mid,13)],
        6:[(0,x,min(21,y)),(0,front,14),(14,tower,11),(0,near,11)],
        7:[(0,front,11),(14,tower,8),(lag+26,tower,6),(0,tower,4)]}
    if direct:
        pos.update({
            1:[(0,x,4),(0,near,9),(0,mid,7),(0,tower,3)],
            2:[(0,x,8),(0,tower,4),(14,x,5)],
            3:[(0,tower,9),(0,mid,9),(0,tower,4)],
            4:[(0,x,7),(12,tower,5),(19,x,6),(0,tower,4)],
            5:[(0,x,4),(15,tower,8),(30,x,5),(0,tower,7)],
            6:[(0,x,y),(14,tower,6),(0,opposite,6)],
            7:[(catch,x,4),(0,tower,3),(19,tower,4),(40,x,4),(70,tower,4)]})
    if double:
        for c,v in {1:(0,12 if not right else 5,9),4:(0,opposite,5),5:(0,opposite,8),
                    7:(19,opposite,4),6:(0,opposite,6),3:(0,17-mid,10)}.items():
            pos[c].insert(1,v)
    if key in w.e.SIEGE:
        pos[6].insert(0,(0,x,y))
        pos[3].insert(0,(0,x,13))
    cards=set(p.hand+(p.next_card,))-{0}
    out={():None}

    def add(seq,idx=0,spacing=21):
        if not set(seq)<=cards or seq[0] not in p.hand:
            return
        moves=[]
        spent=0
        for i,c in enumerate(seq):
            spent+=w.COST[c]
            need=max(0,math.ceil((spent*1000-p.mana)*56/1000))
            dt,u,v=pos[c][(idx if i==0 else (idx+int(double and i==1)))%len(pos[c])]
            t=max(p.tick+need,p.ready+dt,moves[-1][0]+spacing if moves else p.ready)
            if key=='graveyard' and i==len(seq)-1 and c in (4,5,7) and i:
                t=max(t,p.tick+123+idx*17)
            if t-p.tick>min(290,115+lag+(100 if direct else 0)):
                return
            moves.append((t,c,u,v))
        out[tuple(moves)]=None

    for c in sorted(cards):
        add((c,))
    for seq in PAIRS:
        add(seq)
    for c in sorted(cards):
        for i in range(1,len(pos[c])):
            add((c,),i)
    for seq in TRIPLES:
        add(seq)
    for seq in PAIRS:
        add(seq,1,30)
        add(seq,2,42)
    for seq in TRIPLES:
        add(seq,1,35)
    if double:
        for c,d in permutations(sorted(cards),2):
            if (c,d) not in PAIRS:
                add((c,d),1)
    return list(out)


def try_pair(cases,plan):
    try:
        results=tuple(case.play(plan) for case in cases)
    except w.Rejected:
        return None
    # Never give a plan credit for arbitrary taps thrown after the wave has ended.
    if plan and any(plan[-1][0]>=r.clear for r in results):
        return None
    return results


def explore(cases,budget=24,order=None,overflow=None):
    """Run exactly the requested number of legal pairs, or exhaust the visible options."""
    p=cases[0].public
    plans=options(p)
    if order is not None:
        plans=order(p,plans)
    else:
        # Round-robin between single cards, pairs, cycle chains and alternate taps.
        buckets=[[],[],[],[]]
        for v in plans[1:]:
            if len(v)==1:
                b=0 if not any(u[0][1]==v[0][1] for u in buckets[0]) else 3
            else:
                b=1 if len(v)==2 else 2
            buckets[b].append(v)
        plans=[()]
        while any(buckets):
            for j in (0,1,0,1,2,3,1,3,2,1):
                if buckets[j]:
                    plans.append(buckets[j].pop(0))
    results=[]
    for plan in plans:
        r=try_pair(cases,plan)
        if r:
            results.append((plan,r))
            if overflow is not None:
                overflow.append(tuple(c.overflow_milli for c in cases))
            if len(results)>=budget or (not plan and all(item.clear==p.tick for item in r)):
                break
    return results
