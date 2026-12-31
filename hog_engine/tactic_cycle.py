"""Practice drawing a missing defender on the sixth card.

The first two taps come from the public five. The player may still fall back
to an ordinary defence after the first tap reveals a different card.
"""
from dataclasses import replace
from itertools import permutations, product

from . import tactic_control as ctl, tactic_hands as h, tactics as t
from .tactics import C, E, F, I, L, M, S


def giant():
    # A cheap first tap gives a Cannon drawn in slot six a chance to pull.
    pos={M:(2,13),S:(3,14),E:(3,12),L:(3,10),I:(3,14),C:(7,10),F:(3,14)}
    for k,j in permutations((M,S,E,L,I),2):
        if I in (k,j) and S not in (k,j) and E not in (k,j):
            continue
        for a in (2,6):
            prefix=(a,k,*pos[k]),(a+7,j,*pos[j])
            yield prefix
            for z,at in ((C,a+21),(C,30),(M,a+21),(S,a+21),(E,42),(L,58),(F,80)):
                if z in (k,j):
                    continue
                yield (*prefix,(at,z,*pos[z]))
            if {k,j}.issubset({E,S,L}):
                # Keep shooting while the Royal Giant is still walking.
                for z in (C,M):
                    for u in (E,S,L):
                        if u not in (k,j):
                            yield (*prefix,(a+21,z,*pos[z]),(52,u,*pos[u]))
                            yield (*prefix,(a+21,z,*pos[z]),(81,u,*pos[u]))
    for k,j in ((M,E),(E,M),(M,L),(S,M),(M,S),(E,S),(S,E),(L,S),(S,L)):
        for b in (12,22):
            prefix=(3,k,*pos[k]),(b,j,*pos[j])
            for z in (E,L,S,C,M):
                if z not in (k,j):
                    yield (*prefix,(25,z,*pos[z]))
    # Stagger both slows and a Fireball where no building can be drawn.
    for k,j,z in permutations((S,L,E)):
        for b,d,last in ((14,36,66),(22,47,81),(31,65,92)):
            yield (3,k,*pos[k]),(b,j,*pos[j]),(d,z,*pos[z]),(last,F,3,13)
    # Cheap body on the bridge, then knockback. Try either order of the
    # two small cards before the opposing unit comes into shooting range.
    for k in (M,S,C):
        for b,d in product((9,17,28),(39,51,66)):
            yield (3,k,*pos[k]),(b,I,3,14),(d,E,3,12)
            yield (3,I,3,14),(b,k,*pos[k]),(d,E,3,12)


def air():
    # A late Musketeer needs the freeze after the Balloon has crossed.
    for k in (S,I,L):
        for a in (2,4):
            first=(a,k,3,11 if k!=L else 9)
            for b,x,y in ((13,3,11),(21,3,10),(29,3,11),(36,3,10)):
                prefix=first,(b,E,x,y)
                for z,u,v in ((M,2,10),(M,3,12),(M,3,10),(C,9,12)):
                    yield (*prefix,(max(a+21,b+1),z,u,v))
                for at in (54,70,90):
                    yield (*prefix,(at,F,3,11))
            for j in (S,I,L):
                if k==j: continue
                prefix=first,(9,j,3,11)
                for z in (M,C):
                    for e in (42,58,76):
                        yield (*prefix,(a+21,z,3 if z==M else 9,10 if z==M else 12),(e,E,3,10))
    for a,b in ((2,7),(4,12),(6,15)):
        for x,y in ((2,10),(3,10),(3,11),(4,10)):
            for k in (I,L,S,E):
                yield (a,k,3,11),(b,M,x,y)


def hog():
    for k,j in permutations((L,E,I),2):
        for a in (2,5):
            prefix=(a,k,3,12),(a+5,j,3,10)
            for dt,z,x,y in ((24,C,6,10),(30,C,6,10),(32,C,7,10),
                             (27,M,3,13),(31,M,3,11),(26,S,3,10),
                             (31,S,4,10),(35,S,2,10),(42,F,3,10)):
                yield (*prefix,(max(a+21,dt),z,x,y))
            for z in (M,S):
                for u in (E,L):
                    if u not in (k,j):
                        yield (*prefix,(a+21,z,3,11),(48,u,3,9))
    for k in (I,L):
        for a in (2,5):
            for x,y in ((3,13),(4,13),(3,11),(3,10)):
                yield (a,k,3,12),(a+4,M,x,y)
                yield (a,k,3,12),(a+4,M,x,y),(40,E,3,10)
                yield (a,k,3,12),(a+4,M,x,y),(35,S,3,11)


def barrel():
    # S / L / F are the three unseen cards when starting with H M I C E.
    for k,j in permutations((I,C,E,M),2):
        for a,b in ((9,20),(12,29),(20,30)):
            prefix=(a,k,4,8),(b,j,2,4)
            for dt,x,y in ((34,3,8),(38,4,8),(44,2,4),(44,4,8),(47,2,4),(48,3,4)):
                yield (*prefix,(max(a+21,dt),S,x,y))
            yield (*prefix,(42,L,3,4))
            yield (*prefix,(48,F,3,6))


def courses(baseline):
    by_name={c.key:c for c in h.courses()}
    for i,(name,gen) in enumerate((('rg',giant),('loon',air),('hog',hog),('barrel',barrel))):
        c=by_name['hand-'+name]
        known={tuple((a,k,t.reflect(x,r),y) for a,_,k,x,y in plan)
               for r in (False,True) for _,plan in baseline['hands'][t.visible(c.public(r))]}
        plans=tuple(p for p in dict.fromkeys(gen()) if p not in known and ctl.affordable(p))
        yield replace(c,key=f'hand-cycle-{i}',plans=plans)


def train(root,baseline,conn=None):
    folder=root/'v16'
    model=ctl.cb.extend(folder,baseline,(ctl.screen(folder,c,conn) for c in courses(baseline)),conn)
    model=dict(model,opening_depth=4)
    ctl.frozen(folder/'specialist.json',model,conn)
    print('cycle',ctl.duel.digest(model),flush=True)
    return model
