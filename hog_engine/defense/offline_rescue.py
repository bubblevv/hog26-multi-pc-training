"""Late interruptions and refill options for the last two PC opening threats."""
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from itertools import permutations, product
from pathlib import Path

from . import data, offline_collect as pc, offline_options as op, waves as w
from .offline_options import C,E,F,I,L,M,S
from .offline_review import check

OUT = pc.OUT/'interrupt'
TOPICS = ('air','royal')
BASE = 1938000000


def air():
    # Keep the same first tap for a direct defense and a late draw.
    for t,x,y in ((21,3,10),(21,1,9),(21,3,13),(22,4,11),(21,2,10),(21,2,13)):
        for k,j in permutations((I,S,E,L,F,M),2):
            if M not in (k,j) and E not in (k,j):
                continue
            for b in (23,32,49):
                pair=((t,k,x,y),(b,j,3,12 if j==F else 10))
                yield pair
                for z in (C,E,F,M):
                    if z in (k,j):
                        continue
                    if z==C:
                        for u,v in ((9,11),(9,12),(7,11)):
                            yield *pair,(max(42,b+1),C,u,v)
                    if z==E:
                        for at in (51,65,87):
                            yield *pair,(at,E,3,10)
                    if z==F:
                        for at in (82,102,126):
                            yield *pair,(at,F,3,10)
                    if z==M:
                        yield *pair,(max(42,b+1),M,3,12)
    for t,y,at,v in product(range(21,116,9),(9,11,13),range(70,168,6),(7,8,9,10,11)):
        if t<at:
            yield (t,E,3,y),(at,F,3,v)
    for first,second,third in permutations((E,S,L,I,F),3):
        for b,at in ((22,35),(32,42),(49,52)):
            p=((21,first,3,10),(b,second,3,12 if second==F else 10),(at,third,3,10))
            for x,y in ((9,11),(9,12),(8,11),(7,11)):
                yield *p,(max(62,at+1),C,x,y)
                yield *p,(82,C,x,y)
            if E in (first,second,third):
                for x,y in ((3,14),(3,11),(2,13),(4,13)):
                    yield *p,(62,M,x,y)
            if E not in (first,second,third) and F not in (first,second,third):
                for x,y in ((7,10),(8,10),(7,12),(9,13)):
                    yield *p,(70,C,x,y)


def royal():
    # Interrupt the first wind-up, not just the approach.
    for x,y in ((2,13),(3,14),(3,10),(4,14)):
        first=(21,M,x,y)
        for b,c in product(range(35,116,8),range(85,169,7)):
            if b<c:
                yield first,(b,E,3,11),(c,L,3,10)
                yield first,(b,L,3,10),(c,E,3,11)
                yield first,(b,E,3,11),(c,F,3,12)
        for b in (22,31,42,63,78,96,112):
            for j,u,v in ((S,3,14),(I,3,14),(L,3,10),(E,3,11),(F,3,12)):
                p=(first,(b,j,u,v))
                for z,x1,y1 in ((S,3,14),(E,3,11),(C,7,10),(C,6,11),(C,6,13),(C,4,12),(L,3,10)):
                    if j==z:
                        continue
                    for d in (42,63,85,114):
                        if b<d:
                            yield *p,(d,z,x1,y1)
    pos={C:(7,10),I:(3,14),L:(3,10),E:(3,11),S:(3,14),M:(2,13),F:(3,12)}
    for k,j in permutations((E,S,L,I,C,M),2):
        for b in (22,30,41):
            p=((21,k,*pos[k]),(b,j,*pos[j]))
            for z,d in ((S,42),(L,42),(E,42),(C,42),(M,42),(L,78),(E,78)):
                if z in (k,j):
                    continue
                mid=(*p,(d,z,*pos[z]))
                for r in (C,M,S,E,L,F):
                    if r in (k,j,z):
                        continue
                    for at in (62,83,107,128):
                        if d<at:
                            yield *mid,(at,r,*pos[r])
                    if r==C:
                        for h in ((5,11),(6,10),(6,12),(5,13),(7,12)):
                            yield *mid,(max(82,d+1),C,*h)
    for x,y,b in product(range(4,9),range(9,14),(21,31,42)):
        for j,z in ((E,L),(L,E),(S,L),(S,E),(L,S),(E,S)):
            for c,d in ((55,113),(88,136),(47,90),(67,130)):
                yield (b,C,x,y),(c,j,*pos[j]),(d,z,*pos[z])
    for first,second in ((S,E),(S,L),(E,S),(L,S)):
        for b,c,d in product((22,32,45,63),(74,92,112,132),(100,116,135,152)):
            if c>=d:
                continue
            for z,r in ((L,F),(F,L),(E,F),(F,E)):
                if z not in (first,second) and r not in (first,second):
                    yield (21,first,*pos[first]),(b,second,*pos[second]),(c,z,*pos[z]),(d,r,*pos[r])


def labels(topic,right):
    return data.tuples(data.read(pc.OUT/'labels.json')['labels'][topic][right]+
                       data.read(pc.OUT/'timing/labels.json')['labels'][topic][right])


def affordable(plan):
    balance=op.MANA
    for t,k,*_ in plan:
        balance-=w.COST[k]*1000
        if balance + t*1000//56<3:
            return False
    return True


def batches():
    for n,(topic,gen) in enumerate(zip(TOPICS,(air,royal),strict=True)):
        seen=set(dict(labels(topic,False)))
        groups=defaultdict(list)
        for p in gen():
            if p in seen or not affordable(p):
                continue
            seen.add(p)
            cards=tuple(sorted(m[1] for m in p))
            check(len(set(cards))==len(p)<=4,'出牌数错误')
            groups[cards].append(p)
        index=0
        for cards,plans in groups.items():
            hand=(*cards,*(v for v in range(8) if v not in cards))[:4]
            for i in range(0,len(plans),64):
                for side in pc.SIDES:
                    yield topic, BASE+n*10000+index,side,hand,plans[i:i+64]
                    index+=1


def run(out,jobs=6):
    stamp=data.signature(Path(__file__),Path(pc.__file__),Path(op.__file__),
                         pc.OUT/'labels.json',pc.OUT/'timing/labels.json')
    tasks=list(batches())
    path=lambda t:out/'train'/f'{t[1]}.json.gz'
    todo=[t for t in tasks if not path(t).exists()]
    print('CPU',len(todo),'blocks',sum(len(t[-1]) for t in todo),'plans',flush=True)
    if todo:
        with ProcessPoolExecutor(jobs) as pool:
            for i,(t,doc) in enumerate(zip(todo,pool.map(pc.collect,todo),strict=True),1):
                data.write(path(t),dict(id=stamp,**doc))
                if i%50==0:
                    print(t[0],i,len(todo),flush=True)
    result={topic:[[],[]] for topic in TOPICS}
    for t in tasks:
        topic,seed,side,hand,plans=t
        doc=data.read(path(t),stamp)
        check(data.tuples(doc['wave'])==op.wave(topic,side,w.deal(seed,hand),seed),'起手错误')
        for p,(observed,hp) in zip(plans,doc['rows'],strict=True):
            check((op.mirror(p) if side else p)==data.tuples(observed),'出牌错误')
            if hp is not None:
                check(len(hp)==2 and min(hp)>=0,'结算缺失')
                result[topic][side].append((observed,hp))
    for key,lanes in result.items():
        print(key,[(len(v),sum(not max(h) for p,h in v)) for v in lanes],flush=True)
    data.write(out/'labels.json',dict(id=stamp,labels=result))


if __name__=='__main__':
    run(OUT)
