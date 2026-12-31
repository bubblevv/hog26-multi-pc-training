"""CPU training labels for late Cannon pulls and the fourth refill.

Training starts with the required cards in hand or preview. The decision tree
later filters taps by their actual draw times in every possible starting deal.
"""
from collections import Counter, defaultdict
from itertools import permutations, product
from pathlib import Path

from . import data, offline_collect as pc, offline_options as op, offline_next_wave as nxt
from . import offline_windows as win, offline_rescue as rescue, waves as w
from .offline_options import M, I, C, E, S, F, L
from .offline_review import check

OUT = win.OUT / 'last'
BASE = 1966000000
CHEAP = (E,S,I,L)


def stamp():
    return data.signature(Path(__file__), *(Path(m.__file__) for m in (pc,op,nxt,win,rescue)))


def placements(topic):
    if topic == 'air':
        return {E:(3,10), S:(3,10), I:(3,10), L:(3,10), M:(2,10), C:(9,12), F:(3,12)}
    return {E:(3,11), S:(3,14), I:(3,14), L:(3,10), M:(2,13), C:(4,12), F:(3,13)}


def pulls(topic):
    pos = placements(topic)
    targets = ((8,8),(8,10),(8,11),(9,11),(9,12),(7,10),(6,10),(7,11)) if topic=='air' else (
        (4,7),(3,7),(4,9),(4,11),(4,12),(6,11),(7,10),(5,9))
    # First play reveals card six. Two taps are sufficient to see card
    # seven at tick 42. Card eight can only be played after four taps.
    for seq in permutations(CHEAP):
        for times in ((21,22,42,62),(21,32,42,62),(21,22,23,42),(21,32,42,74)):
            prefix = tuple((t,k,*pos[k]) for t,k in zip(times,seq))
            for n in (2,3,4):
                for dt in (0,7,15):
                    for x,y in targets:
                        yield prefix[:n]+((times[0]+1+n*20+dt-20,C,x,y),)
    # Also allow a three-card pull using the first two cards and Cannon
    # before choosing a final interrupt.
    if topic=='royal':
        for seq in permutations(CHEAP,3):
            for at,grid,late in product((42,50,62),targets,(77,97,119,133)):
                a,b,z = seq
                yield ((21,a,*pos[a]),(22,b,*pos[b]),(at,C,*grid),(late,z,*pos[z]))


def finishers(topic):
    pos = placements(topic)
    if topic=='air':
        for seq in permutations((E,S,I)):
            for t,at,x,y in product((22,32,41),(42,46,54,62),(1,2,3,4,5),(9,11,13,14)):
                p = ((21,seq[0],*pos[seq[0]]),(t,seq[1],*pos[seq[1]]))
                yield (*p,(at,M,x,y))
                if at>=62:
                    for u in (42,52):
                        for h in (8,10,12,14):
                            z = seq[2]
                            yield (*p,(u,z,3,h if z==E else 10),(at,M,x,y))
        # Test a late Musketeer plus knockback after two cheap taps.
        for a,b in permutations((S,E,I,L),2):
            for m,f,x,y in product((42,62),(83,106,136,154),(2,3,4),(8,10,12)):
                yield ((21,a,*pos[a]),(22,b,*pos[b]),(m,M,3,13),(f,F,x,y))
        return
    # If Cannon is last and Skeletons seventh, the three first plays
    # can already have stalled the Giant in tower range.
    for seq in permutations((M,E,I,L),3):
        if M not in seq:
            continue
        for at,x,y in product((62,71,84,94),(2,3,4),(12,13,14,15)):
            for times in ((21,22,42),(21,32,42),(21,22,58)):
                p = tuple((t,k,*pos[k]) for t,k in zip(times,seq))
                yield (*p,(at,S,x,y))
    for seq in permutations((M,E,L,S),4):
        for t,u,v in product((22,32),(42,54),(62,82,105,127,144)):
            yield tuple((at,k,*pos[k]) for at,k in zip((21,t,u,v),seq))
    for t,y,u,x,z in product((22,38,57,78,92,103,117),(9,11,13,14),(81,102,119,132,149),
                               (2,3,4),(11,12,13,14)):
        if t!=u:
            yield tuple(sorted(((21,M,2,13),(t,E,3,y),(u,F,x,z))))


def tasks():
    for topic in win.TOPICS:
        groups = defaultdict(list)
        seen = set()
        for gen in (pulls,finishers):
            for plan in gen(topic):
                if plan in seen or not rescue.affordable(plan):
                    continue
                seen.add(plan)
                cards = tuple(sorted(m[1] for m in plan))
                check(len(set(cards))==len(plan)<=5 and all(a[0]<b[0] for a,b in zip(plan,plan[1:])),
                      '训练牌序不合法')
                groups[cards].append(plan)
        for cards,plans in groups.items():
            for n in range(0,len(plans),64):
                yield topic,cards,n//64,tuple(plans[n:n+64])


def label(task):
    topic,cards,n,plans = task
    # The first card can change within this group. Put Cannon in preview
    # for five-card plans. None of these routes starts with Cannon.
    head = tuple(k for k in cards if k!=C) if len(cards)==5 else cards
    order = head + ((C,) if len(cards)==5 else ()) + tuple(sorted(set(range(8))-set(cards)))
    seed = BASE+1000000*win.TOPICS.index(topic)+sum(1<<k for k in cards)*1000+n*2
    cases = [w.pair(op.wave(topic,side,order,seed+side),()) for side in pc.SIDES]
    scores = []
    for p in plans:
        try:
            hits = [[pc.play(c,op.mirror(p) if side else p) for c in pair]
                    for side,pair in enumerate(cases)]
        except w.Rejected:
            hits = None
        scores.append(hits)
    return dict(order=order,seed=seed,scores=scores)


def train(jobs=8):
    tag = stamp()
    table = {topic:[[],[]] for topic in win.TOPICS}
    counts = {topic:Counter() for topic in win.TOPICS}
    batch = list(tasks())
    seeds = set()
    print('shapes',len(batch),'candidates',sum(len(t[3]) for t in batch),flush=True)
    for (topic,cards,n,plans),r in nxt.blocks(OUT/'paired',batch,tag,label,jobs):
        check(sorted(r['order'])==list(range(8)) and r['seed'] not in seeds,'训练组被重复计入')
        seeds.add(r['seed'])
        for plan,loss in zip(plans,r['scores'],strict=True):
            if loss is None:
                continue
            for side,pair in zip(pc.SIDES,loss,strict=True):
                check(len(pair)==2 and min(pair)>=0,'缺少席位')
                table[topic][side].append((op.mirror(plan) if side else plan,pair))
            if not any(map(max,loss)):
                counts[topic][''.join(map(str,cards))]+=1
    print(counts,flush=True)
    data.write(OUT/'labels.json.gz',dict(id=tag,labels=table))


if __name__ == '__main__':
    train()
