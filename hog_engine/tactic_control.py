"""Train timing, spell direction and replacement defences for 2.6 openings.

Screen a wide set on a development deal. Only fresh paired training receipts
can determine the scores used by the player. Test deals are never read here.
"""
from collections import defaultdict
from dataclasses import replace
from itertools import product

from . import duel, tactic_combos as cb, tactic_hands as h, tactic_train as tr, tactics as t
from .tactics import C, E, F, I, L, M, S
from .tactic_coverage import read, frozen


def giant():
    # Alternate freeze and knockback so that the defending troops gain shots.
    for k,x,y in ((M,2,13),(M,3,14),(M,4,12),(M,3,10),(S,3,14),(S,3,13),
                  (C,7,10),(C,6,10),(C,6,11),(C,5,12)):
        for a in ((6,22) if k==C else (2,7)):
            hit=(a,k,x,y)
            for b,d in product((10,21,32,43,54,65),(13,26,38,49)):
                if b>a:
                    yield hit,(b,E,3,13),(b+d,L,3,11)
                    yield hit,(b,L,3,12),(b+d,E,3,13)
                elif b<a:
                    yield (b,E,3,13),hit,(b+d,L,3,11)
                    yield (b,L,3,12),hit,(b+d,E,3,13)
            if k==M:
                for b in (5,10,16,23,32):
                    for u in (2,3,4):
                        if a!=b:
                            yield tuple(sorted((hit,(b,S,u,14))))
                for b in (10,20,36,50):
                    for at in (79,85,91,97):
                        yield hit,(b,E,3,13),(at,F,3,13)
                        yield hit,(b,F,3,15),(at,E,3,13)
            if k==S:
                for j in (L,E):
                    for b,d in product((10,18,27,38,49),(9,22,34,47)):
                        yield hit,(b,j,3,12),(b+d,F,3,13)
                        yield hit,(b,F,3,15),(b+d,j,3,12)
    # If the visible Cannon is card five, stagger the spell and Cannon.
    for k in (L,E):
        for a,b,d in product((2,6),(12,20,25,28,32),(36,51,66,81,96)):
            yield (a,k,3,12),(b,C,7,10),(d,E if k==L else L,3,12)
            yield (a,k,3,12),(b,C,7,10),(d,F,3,13)
    for a,b,d in product((3,10,17),(23,31,45,55),(60,72,82,95)):
        yield (a,E,3,13),(b,L,3,11),(d,F,3,13)
        yield (a,L,3,11),(b,E,3,13),(d,F,3,13)


def air():
    # Aim just below the Balloon so knockback sends it away from the tower.
    for at,b,y in product(range(5,86,8),range(18,117,7),range(8,16)):
        if at!=b:
            yield tuple(sorted(((at,E,3,11),(b,F,3,y))))
    for k,j in product((S,I,E,L),(S,I,E,L)):
        if k!=j:
            for a,b in ((2,5),(4,9)):
                start=((a,k,3,10 if k==E else 11),(b,j,3,10 if j==E else 11))
                for dt,x,y in ((25,9,12),(30,9,12),(32,8,12),(40,8,13),(41,9,12)):
                    yield (*start,(dt,C,x,y))
                for dt,x,y in ((25,2,13),(25,3,14),(25,4,12),(29,3,12)):
                    yield (*start,(dt,M,x,y))
                if E in (k,j):
                    for dt in (29,52,71,86):
                        yield (*start,(dt,F,3,11))


def hog():
    for a,b,d in product((3,9,15,22,30),(16,25,34,41,48),(42,50,58,65,72)):
        if a<b<d:
            for k,j,u in ((M,L,12),(L,M,12),(M,I,10),(I,M,10),(E,F,9),(F,E,9)):
                yield (a,k,3,13),(b,j,3,u)
            for k,j,z in ((E,L,F),(E,F,L),(L,E,F),(L,F,E),(I,E,F),(I,L,F),(E,I,F)):
                yield (a,k,3,12),(b,j,3,11),(d,z,3,8)
    for k,j in product((E,I,L),(E,I,L)):
        if k!=j:
            for a,b in ((3,8),(5,13)):
                for dt,z,x,y in ((26,C,6,10),(29,C,6,10),(30,S,3,10),(26,M,3,12),
                                 (34,S,3,11),(41,F,3,10)):
                    yield (a,k,3,12),(b,j,3,11),(dt,z,x,y)


def barrel():
    # Cover the goblins on both sides of the Princess Tower independently.
    for k,j in ((I,E),(E,I),(C,E),(M,E),(E,C),(E,M)):
        for x,u in ((2,4),(4,2),(3,3)):
            for a,b in ((5,28),(12,35),(20,43),(26,37),(31,41),(36,44),(40,45)):
                for y,v in ((8,4),(4,8)):
                    yield (a,k,x,y),(b,j,u,v)
    for k in (I,E,C,M):
        for j in (I,E,C,M):
            if k!=j:
                for a,b in ((6,12),(10,20),(17,31)):
                    yield (a,k,4,8),(b,j,2,4),(42,L,3,4)
                    yield (a,k,4,8),(b,j,2,4),(48,F,3,6)


def affordable(plan):
    balance=76020
    last=0
    for at,k,_,_ in plan:
        balance=min(100000,balance+178*(at-last))-10000*t.COST[k]
        if at<=last or balance<0:
            return False
        last=at
    return True


def courses(baseline):
    base={x.key:x for x in h.courses()}
    for i,(name,generate) in enumerate((('rg',giant),('loon',air),('hog',hog),('barrel',barrel))):
        c=base['hand-'+name]
        known={tuple((a,k,t.reflect(x,r),y) for a,_,k,x,y in plan)
               for r in (False,True) for _,plan in baseline['hands'][t.visible(c.public(r))]}
        options=tuple(p for p in dict.fromkeys(generate()) if p not in known and affordable(p))
        yield replace(c,key=f'hand-control-{i}',plans=options)


def screen(folder,course,conn=None):
    """One seat for pruning only. Keep multiple timings for each card order."""
    path=folder/'dev'
    if conn is not None:
        path.mkdir(parents=True,exist_ok=True)
    selected=set()
    stats={}
    for n,group in enumerate(h.groups(course)):
        d=t.deal(group,False,'dev',n)
        choices=group.choices(False)[1:]
        trial=None
        ranked=defaultdict(list)
        for i in range(0,len(choices),48):
            f=path/f'{d.seed}-{i}.json'
            batch=choices[i:i+48]
            stamp=duel.digest([tr.signature(replace(group,plans=())),d,batch])
            if conn is not None and not f.exists():
                trial=trial or tr.Trial(group,False,d,conn)
                losses=[]
                for plan in batch:
                    try:
                        row=trial.finish(trial.begin(0),plan)
                        losses.append(tr.score(row)[0])
                    except tr.Illegal:
                        losses.append(None)
                tr.save(f,dict(stamp=stamp,losses=losses))
            data=read(f)
            duel.check(data['stamp']==stamp,'初筛动作或牌序改变')
            for plan,loss in zip(group.plans[i:i+48],data['losses'],strict=True):
                if loss is not None:
                    ranked[tuple(m[1] for m in plan)].append((loss,plan))
        for cards,rows in ranked.items():
            # Early first taps can access a previously unavailable sixth card.
            # Preserve diverse prefixes even when the static result is tied.
            rows.sort()
            stats[''.join('HMICSEFL'[k] for k in cards)]=rows[0][0]
            prefixes=set()
            for loss,plan in rows:
                if loss>rows[0][0] or len(prefixes)>=6:
                    break
                if plan[0] not in prefixes:
                    prefixes.add(plan[0])
                    selected.add(plan)
            selected.update(p for value,p in rows[:3] if value==rows[0][0])
        print(course.key,'screen',n,len(choices),len(selected),flush=True)
    print(course.key,'best development losses',stats,flush=True)
    return replace(course,plans=tuple(sorted(selected)))


def train(root,baseline,conn=None):
    folder=root/'v15'
    model=cb.extend(folder,baseline,(screen(folder,c,conn) for c in courses(baseline)),conn)
    frozen(folder/'specialist.json',model,conn)
    print('control',duel.digest(model),flush=True)
    return model
