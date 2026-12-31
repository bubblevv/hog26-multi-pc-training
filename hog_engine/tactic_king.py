"""King-tower drills. Development and training never read the exam directory."""
from dataclasses import replace
import random

from . import duel, tactic_activation as activation, tactic_scout as scout, tactic_review as review
from .tactics import C, E, F, I, L, S, Course


def options():
    """Candidate timings in 20 Hz defender coordinates, before any evaluation."""
    def shuffled(plans):
        plans=list(dict.fromkeys(plans))
        random.Random(260931).shuffle(plans)
        return tuple(plans)

    # Middle spawns and a bridge Balloon are different public observations.
    # A single Cannon pull cannot earn credit for executing two cannons.
    center=shuffled(((tick,C,x,y),) for x in (8,9,7,10) for y in (5,6,7,8)
                    for tick in (10,27,49,72,90,110,130))
    yield Course('king-loon-center','中路气球 · 单炮开王','C1 C3',(C,S,E,I),
                 ((0,'balloon',8,17),),center,'activate',600)

    # Vary pull distance and whether the Spirit meets the Balloon. The Log
    # is the known next draw. No other unseen draw is needed by this plan.
    chain=shuffled(((a,C,x,y),(a+14,S,13,5),(s,E,ex,ey),(s+14,I,13,9),
                    (s+28,L,14,10),(b,C,u,v))
                   for x,y in ((7,9),(7,10),(7,11),(7,8),(8,10),(8,11),(6,10),(6,11))
                   for u,v in ((8,5),(9,5),(8,6),(9,6))
                   for ex,ey in ((14,6),(4,11),(6,10))
                   for a,s,b in ((12,62,120),(26,78,137),(28,82,168),(48,93,145)))
    yield replace(scout.balloon(),plans=chain)

    for slug,key,label in (('electro-dragon','king-dragon-chain','电龙'),('electro-spirit','king-spirit-chain','电豆')):
        links=shuffled(((a,C,x,y),(b,k,u,v))
                       for a,x,y in ((12,7,9),(20,7,10),(12,8,9),(30,7,10),(20,7,8))
                       for b in (41,53,65,77,89,101,113,125)
                       for k in (S,I,E)
                       for u,v in ((7,5),(7,6),(8,5),(8,6),(6,5),(6,6)))
        yield Course(key,label+'连锁 · 炮后搭桥开王','C1 S1 E3',(C,I,E,S),
                     ((0,slug,3,17),),links,'activate')

    # Pull into the middle first, then move the next target beside the King.
    for slug,key,label,x in (('bandit','king-bandit','刺客',3),('baby-dragon','king-baby','飞龙宝宝',8)):
        lure=shuffled(((a,k,u,v),(a+delta,j,m,n))
                      for a in (10,20,30,40,50,60,70,80)
                      for k,j in ((S,E),(E,S))
                      for u,v in ((7,10),(7,11),(8,10),(8,11),(8,8),(7,9))
                      for delta in (18,30,42,54,66,78)
                      for m,n in ((8,5),(8,6),(9,5),(7,5),(8,4)))
        yield Course(key,label+'二次拉扯开王','S1 E3',(S,E,I,C),
                     ((0,slug,x,17),),lure,'activate')

    # A miner on the inner side of the tower can be redirected by a spell.
    shove=shuffled(((at,k,x,y),) for at in range(56,116,3) for k in (L,F)
                   for x,y in ((4,5),(4,6),(3,6),(4,7),(3,7),(4,4),(5,4)))
    yield Course('king-miner','内侧矿工 · 法术击退开王','L1 F1',(F,L,S,E),
                 ((0,'miner',5,5),),shove,'activate')


def run(root, key, conn=None, *, limit=180, quota=4, publish=False):
    course=next(c for c in options() if c.key==key)
    c=activation.shortlist(root,course,conn,limit=limit,quota=quota)
    if c is None:
        return None
    result=activation.train_course(root,c,conn,publish=publish)
    topic=result['courses'][key]
    if key=='king-loon':
        print('second cannon needed',topic['necessary'],flush=True)
    return topic


def learn(root, courses, *, limit=180, quota=4):
    """Rebuild a named activation repertoire using only development and train data.

    Keep activations separate from ordinary damage prevention. For every
    position retain only commands that achieved clean King activation in
    both seats in both training deals.
    """
    import json
    from . import tactics as t
    table={}
    for topic in courses:
        source=next(c for c in options() if c.key==topic)
        course=activation.shortlist(root,source,limit=limit,quota=quota)
        duel.check(course is not None,'没有双路候选，不能加入开王策略')
        model=review.refit(root/topic,[course],2)
        for right in (False,True):
            key=t.visible(course.public(right))
            duel.check(key not in table,'开王训练局面重复')
            allowed=set(course.choices(right)[1:])
            start=course.cue[-1][0]
            for i in range(2):
                d=t.deal(course,right,'train',i)
                receipt=json.loads((root/topic/'samples'/f'{topic}-{d.seed}.json').read_bytes())
                clean=set()
                for _,plan,pair in receipt['actions']:
                    if plan and len(pair)==2 and all(k==1 for _,_,k in pair):
                        clean.add(tuple((start+at,*move) for at,*move in plan))
                allowed.intersection_update(clean)
            table[key]=[row for row in model[key]
                        if tuple((start+at,*move) for at,*move in row[1]) in allowed]
            duel.check(table[key],'未找到两路训练均能复现的开王解法')
    return table

