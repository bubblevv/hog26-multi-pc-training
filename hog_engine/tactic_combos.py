"""Extra opening defences trained against the same attacks, on separate deals.

All times are measured from the first enemy tap. These are hypotheses. Only
the paired native training run supplies their ranks.
"""
from dataclasses import replace
import json

from . import duel, tactic_hands as hands, tactic_train as tr, tactics as t
from .tactics import C, E, F, I, L, M, S


def royal():
    # Hold the royal giant on the Cannon, staggering freeze and knockback.
    for x,y in ((7,10),(6,10),(6,12),(5,12)):
        for k,b,u,v in ((E,40,3,12),(L,35,3,10),(E,65,3,12),(L,64,3,10)):
            first=(25,C,x,y)
            follow=(b,k,u,v)
            yield first,follow
            yield first,follow,(b+30,L if k==E else E,3,10 if k==E else 12)
        for k,u,v in ((E,3,12),(L,3,10),(F,3,14)):
            for j in (E,L,F):
                if k!=j:
                    yield (8,k,u,v),(25,C,x,y),(83,j,3,{L:11,F:14,E:12}[j])
        for a,b in ((25,66),(25,86),(12,50)):
            yield (a,C,x,y),(b,F,3,14)
    # When Cannon is unavailable, maximise the time spent in Musketeer range.
    for a,x,y in ((5,3,11),(8,4,12),(5,2,13),(6,3,14)):
        shoot=(a,M,x,y)
        for b in (14,24,35):
            bones=(b,S,3,14)
            yield shoot,bones
            for k,u,v in ((E,3,12),(L,3,10)):
                yield shoot,bones,(b+18,k,u,v)
                yield (6,S,3,14),(12,M,x,y),(b+18,k,u,v)
                yield shoot,(b,k,u,v),(b+36,L if k==E else E,3,11)
        for a,b in ((26,53),(44,75),(57,82)):
            yield shoot,(a,E,3,12),(b,F,3,14)
            yield shoot,(a,L,3,11),(b,F,3,14)
    for a,b in ((14,51),(25,60),(36,75),(45,86)):
        for k,u,v in ((E,3,12),(L,3,10),(F,3,14)):
            for j in (E,L,F):
                if j!=k:
                    yield (6,S,3,14),(a,k,u,v),(b,j,3,{L:11,F:14,E:12}[j])
        yield (8,E,3,12),(a,L,3,10),(b,F,3,14)


def mirror():
    # A cheap card can make the trained Musketeer or skeleton block available.
    for x,y in ((2,12),(4,12),(2,10)):
        for a,b in ((10,21),(13,15),(18,32),(19,37)):
            yield (a,S,x,y),(b,I,4,10)
            yield (a,I,4,10),(b,S,x,y)
    for a,b in ((5,18),(7,30),(13,33),(21,46),(27,50),(31,57),(36,65)):
        for k,j in ((M,S),(M,L),(M,F),(E,F),(S,E),(E,S),(E,M),(F,S)):
            yield (a,k,3,13 if k==M else 12),(b,j,3,10 if j!=F else 9)
        for k,j in ((S,E),(E,S),(S,L),(E,L)):
            last=({S,E,L}-{k,j}).pop()
            yield (a,k,3,12),(b,j,3,11),(b+22,last,3,9)
        yield (a,E,3,12),(b,L,3,9),(b+18,F,3,8)
        yield (a,M,3,13),(b,L,3,10),(b+24,F,3,9)


def air():
    # The central pull must also work after cycling the visible fifth card.
    for k,x,y in ((S,3,11),(E,3,10),(I,3,11),(L,3,9),(F,3,14)):
        for a,b in ((6,25),(10,28),(15,35)):
            yield (a,k,x,y),(b,C,9,12)
            yield (a,k,x,y),(b,M,3,12)
    for x in (1,2,3,4,5,6):
        for y in (10,11,12,13,14):
            for a in (3,7,13):
                yield ((a,M,x,y),)
    for a in (15,32,46,62,77):
        for b in (59,75,91,105):
            for y in (9,10,11):
                if a<b:
                    yield (a,E,3,11),(b,F,3,y)
                if a+12<b:
                    yield (a,F,3,y+2),(b,E,3,9)


def bait():
    # Cover the front and back goblins with different units.
    for k,j in ((S,E),(E,S),(I,S),(I,E),(E,I),(M,E),(M,S),(E,M)):
        for x,u in ((2,4),(4,2),(3,3),(4,3),(2,3)):
            for a,b in ((23,39),(28,44),(34,48),(40,46),(44,48)):
                yield (a,k,x,8),(b,j,u,4)
                yield (a,k,x,4),(b,j,u,8)


def courses():
    base={c.key:c for c in hands.courses()}
    for old,key,title,generate in (
            ('rg','siege','皇家巨人分段控场',royal),
            ('hog','mirror','缺炮挡猪',mirror),
            ('loon','air','过牌防气球',air),
            ('barrel','bait','缺滚木防正桶',bait)):
        c=base['hand-'+old]
        known=set(c.plans+hands.refine(c).plans)
        if old=='rg':
            known.update(hands.royal_course().plans)
        options=tuple(p for p in dict.fromkeys(generate()) if p not in known)
        yield c,replace(c,key='hand-'+key,title='任意起手 · '+title,plans=options)


def extend(path,baseline,courses,conn=None):
    """Rebuild from paired training samples only. Never read the test folder."""
    table=dict(baseline['hands'])
    for course in courses:
        for key,rows in hands.fit(path,course,conn).items():
            entries=table[key]+[r for r in rows if r[1]]
            duel.check(len({tuple(map(tuple,p)) for _,p in entries})==len(entries),
                       '重复候选动作')
            table[key]=sorted(entries)
    return dict(baseline,hands=table)


def train(root,conn=None):
    from .tactic_certify import checked_export
    baseline=json.loads((root/'v12/specialist.json').read_bytes())
    model=extend(root/'v13',baseline,(c for _,c in courses()),conn)
    file=root/'v13/specialist.json'
    if conn is not None:
        checked_export(file,model)
    duel.check(json.loads(file.read_bytes())==model,'三牌组合策略未复现')
    print('frozen',duel.digest(model),flush=True)
    return model


def reveal_options(key):
    # In the absence of both Cannon and Musketeer, two of the three still
    # unknown cards provide air defence. Buy two draws before the pull.
    if key=='hand-loon':
        moves={I:(3,11),E:(3,10),S:(3,11),L:(3,9),F:(3,14)}
        for k in (S,E,I,L):
            for j in moves:
                if k==j:
                    continue
                for a,b in ((4,9),(9,16)):
                    start=((a,k,*moves[k]),(b,j,*moves[j]))
                    yield start
                    yield (*start,(25,C,9,12))
                    yield (*start,(b+4,M,2,10))
                    if E not in (k,j):
                        yield (*start,(40,E,3,11))
                    if F not in (k,j):
                        yield (*start,(86,F,3,10))
    elif key=='hand-hog':
        for k in (E,L,I,S):
            for j in (E,L,I,S):
                if k==j:
                    continue
                for a,b in ((5,10),(9,17)):
                    start=((a,k,3,12),(b,j,3,10))
                    yield start
                    for card,x,y,dt in ((C,6,10,26),(M,3,13,b+4),(S,3,12,25),
                                         (E,3,11,35),(F,3,9,53),(L,3,10,48)):
                        if card not in (k,j):
                            yield (*start,(dt,card,x,y))
    elif key=='hand-rg':
        for k in (S,E,L):
            for j in (M,S,E,L,F,C):
                if j==k:
                    continue
                for a,b in ((6,13),(8,25)):
                    pos={S:(3,14),E:(3,12),L:(3,10),M:(3,11),C:(7,10),F:(3,14)}
                    start=((a,k,*pos[k]),(b,j,*pos[j]))
                    yield start
                    for card,dt in ((C,25),(M,b+5),(S,b+3),(E,b+29),(L,b+27),(F,80)):
                        if card not in (k,j) and dt>b:
                            yield (*start,(dt,card,*pos[card]))
        # Freeze and push back at the end of the building's life.
        for a in (8,20,25):
            for x,y in ((7,10),(6,10),(6,12)):
                for b in (42,62,82):
                    yield (a,C,x,y),(b,E,3,12),(b+31,L,3,11)
                    yield (a,C,x,y),(b,L,3,11),(b+31,E,3,12)
    else:
        # Stagger attacks on a central Barrel. A freshly revealed Log or
        # Fireball can replace the third unit, but never either earlier tap.
        for k in (S,E,I,C,M):
            for j in (E,S,I,C,M):
                if k==j or {k,j}=={M,C}:
                    continue
                for a,b in ((9,20),(20,30)):
                    start=((a,k,4,8),(b,j,2,4))
                    yield start
                    yield (*start,(42,L,3,4))
                    yield (*start,(48,F,3,6))
        for k in (C,M):
            for x,y in ((5,7),(1,7),(3,9),(3,3)):
                for a,b in ((20,38),(29,44),(36,48)):
                    for j,u,v in ((S,4,8),(E,2,4)):
                        yield (10,k,x,y),(a,j,u,v),(b,E if j==S else S,6-u,12-v)


def reveal_courses():
    for i,(old,previous) in enumerate(courses()):
        known=set(old.plans+hands.refine(old).plans+previous.plans)
        if old.key=='hand-rg':
            known.update(hands.royal_course().plans)
        options=tuple(p for p in dict.fromkeys(reveal_options(old.key)) if p not in known)
        yield replace(old,key=f'hand-reveal-{i}',plans=options)


def train_reveal(root,conn=None):
    from .tactic_certify import checked_export
    base=train(root)
    model=dict(extend(root/'v14',base,reveal_courses(),conn),redraw=True)
    file=root/'v14/specialist.json'
    if conn is not None:
        checked_export(file,model)
    duel.check(json.loads(file.read_bytes())==model,'动态过牌策略未复现')
    samples=json.loads((root/'v14/deal-delay.json').read_bytes())
    # Use only timing probes. The original model and interrupted trial remain
    # in v14; the new checkpoint includes the measured native refill rule.
    delays={elapsed-1 for a,b,seat,tick,elapsed,lag in samples if lag>1}
    duel.check(len(delays)==1 and len(samples)==32,'补牌冷却测量不一致')
    delay,=delays
    duel.check({(a,b,s) for a,b,s,*_ in samples}==
               {(a,b,s) for a,b,*_ in samples for s in (0,1)}
               and all(tick==max(a+delay+1,b+1) and elapsed==tick-a and lag==tick-b
                       for a,b,s,tick,elapsed,lag in samples),'两席补牌时刻不符')
    model=dict(model,refill_ticks=delay)
    file=root/'v14/checked/specialist.json'
    if conn is not None:
        checked_export(file,model)
    duel.check(json.loads(file.read_bytes())==model,'实测补牌时间未复现')
    print('frozen redraw',duel.digest(model),flush=True)
    return model
