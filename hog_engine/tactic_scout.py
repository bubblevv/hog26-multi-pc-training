"""Generate 2.6 defence candidates on development deals only.

The shortlist is an input to training. Test outcomes must never enter it.
"""
from dataclasses import replace
import json
import random
from . import duel, tactics as t, tactic_train as tr
from .tactics import Course, E, S, I, L, C


def balloon():
    """Play the first Cannon after filling to ten. The second costs 12 in total."""
    plans=[]
    for x,y in ((6,10),(6,11),(7,10),(7,11),(5,10),(6,9),(7,9),(7,12)):
        for u,v in ((8,5),(8,6),(7,5),(9,5),(7,6),(9,6)):
            for a,spirit,end in ((14,65,132),(24,74,142),(21,69,152),
                                 (10,60,127),(16,78,161),(30,88,151)):
                plans.append(((a,C,x,y),(a+18,S,12,5),(spirit,E,4,11),
                              (spirit+13,I,13,9),(spirit+33,L,14,10),(end,C,u,v)))
    return Course('king-loon','双炮拉气球开王','C1 C3 S2 E1',(C,S,E,I),
                  ((145,'balloon',3,17),),tuple(plans),'activate',810)


def options():
    """Guide suggestions expanded over time and tile, before any seat results."""
    rng=random.Random(6719)
    def shuffle(items):
        items=list(dict.fromkeys(items))
        rng.shuffle(items)
        return items
    combo=shuffle(((a,E,x,y),(b,S,u,v)) for a,x,y in (
        (21,3,11),(26,3,11),(30,3,11),(30,4,12),(32,3,12),(35,3,13),
        (38,3,13),(40,3,13),(40,4,12),(44,4,13),(46,3,12),(48,3,13))
        for b in (43,49,55,60,64,69,72) if b>=a+4
        for u,v in ((3,10),(3,11),(4,11),(4,12),(3,12),(3,13),(4,13),(2,11)))
    reverse=shuffle(((a,S,x,y),(b,E,u,v)) for a in (21,32,40,48)
        for x,y in ((3,11),(3,12),(4,11),(4,12),(4,13),(3,13))
        for b,u,v in ((50,3,11),(54,3,12),(62,3,11),(68,4,11),(70,3,11)))
    yield Course('gang-cheap','两费留滚木 · 冰灵骷髅接团伙','E1 S1 L2',(S,E,I,L),
                 ((0,'goblin-gang',3,17),),tuple(combo[:180]+reverse+combo[180:]),duration=500)
    for y,key in ((8,'drill-save'),(9,'drill-deep-save')):
        # Tank the first Goblin with the Golem, then catch the death spawn.
        pool=shuffle(((a,I,x,v),(b,S,u,w),(d,E,m,n))
            for a,x,v in ((53,3,y),(60,3,y-1),(66,3,y),(72,2,y),(72,3,y),(76,4,y))
            for b,u,w in ((75,3,y),(80,3,y),(84,2,y),(86,4,y),(92,3,y),(95,3,y+1))
            for d,m,n in ((101,3,y),(109,3,y),(115,3,y),(124,3,y),(127,3,y-1),(134,3,y))
            if b>a+3)
        cheap=shuffle(((a,I,x,v),(b,k,u,w)) for a in (53,62,68,74,79)
            for x,v in ((3,y),(3,y-1),(2,y),(4,y))
            for k,b,u,w in ((S,83,3,y),(S,91,3,y),(S,107,3,y),(E,110,3,y),
                            (E,118,3,y),(E,126,3,y),(E,132,3,y)))
        yield Course(key,f'留滚木防钻机 · 第{y+1}行','I1 E1 S1 L2',(S,E,I,L),
                     ((0,'goblin-drill',3,y),),tuple(cheap+pool))
    for key,name,slug in [('king-spirit','电豆','electro-spirit'),('king-dragon','电龙','electro-dragon')]:
        one=shuffle(((a,k,x,y),) for a in (22,33,44,55,65,75,85,95,105,115,125)
                    for k in (S,I,E) for x in (5,6,7) for y in (4,5,6,7))
        yield Course(key,name+'连锁开王','S1 I1 E3',(S,I,E,C),((0,slug,3,17),),tuple(one),'activate')
    bare=shuffle(((a,S,x,y),) for a in range(22,62,3) for x in (4,5,6) for y in (1,2,3,4))
    spirit=shuffle(((a,E,3,3),(b,S,x,y)) for a in (19,26,31,36)
                   for b in (33,41,46,52) if a<b for x in (5,6) for y in (1,2,3))
    yield Course('king-barrel','深桶骷髅兵开王','S1 E1 L2',(S,E,I,L),
                 ((0,'goblin-barrel',3,2),),tuple(bare+spirit),'activate')
    block=shuffle(((a,S,x,y),) for a in range(20,135,3)
                  for x,y in ((6,6),(6,5),(7,6),(7,5),(8,5),(8,6),(7,7),(8,7),(6,7)))
    yield Course('king-mortar','骷髅兵引迫击炮开王','S1',(S,E,I,C),
                 ((0,'mortar',4,18),),tuple(block),'activate',900)


def good(c,pair,remaining):
    if len(pair)!=2 or remaining!=[[],[]]:
        return False
    if c.mode=='activate':
        return all(k and damage<2500 for damage,_,k in pair)
    if c.cue[0][1]=='goblin-drill':
        return all(damage<=41 for damage,_,_ in pair)
    return all(damage==0 for damage,_,_ in pair)


def screen(path,c,right,conn=None,*,quota=6,limit=360):
    """Keep actions that worked in both seats of the same development deal."""
    d=t.deal(c,right,'dev',0)
    f=path/f'{c.key}-{d.seed}.json'
    sig=duel.digest([tr.signature(c),d,quota,limit])
    if conn is not None and not f.exists():
        path.mkdir(parents=True,exist_ok=True)
        trial=tr.Trial(c,right,d,conn)
        rows=[]
        count=0
        for idx,moves in enumerate(c.choices(right)[1:limit+1]):
            try:
                scores=list(map(tr.score,trial.pair(moves)))
            except tr.Illegal:
                rows.append(None)
                continue
            alive=tr.threats(trial)
            rows.append([scores,alive])
            if good(c,scores,alive):
                count+=1
                if count>=quota:
                    break
        tr.save(f,dict(version=sig,seed=d.seed,rows=rows))
    data=json.loads(f.read_bytes())
    duel.check(data['version']==sig and data['seed']==d.seed,'开发题版本不符')
    found=[c.plans[i] for i,row in enumerate(data['rows']) if row and good(c,*row)]
    duel.check(len(data['rows'])==min(limit,len(c.plans)) or len(found)==quota,'缺少开发动作')
    print('scout',c.key,int(right),len(data['rows']),len(found),found[:1],flush=True)
    return found


def shortlist(path,conn=None,only=None):
    ready=[]
    for c in options():
        if only is not None and c.key not in only:
            continue
        selections=[screen(path,c,r,conn) for r in (False,True)]
        if all(selections):
            ready.append(replace(c,plans=tuple(dict.fromkeys(selections[0]+selections[1]))))
    return ready
