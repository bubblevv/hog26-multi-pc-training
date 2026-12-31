"""RG delays for a hand with neither Musketeer, Cannon nor one-cost cards."""
from itertools import product
from pathlib import Path
from collections import Counter,defaultdict
import json

from . import data, offline_royal_delay as delay, offline_refills as player
from . import offline_options as op, offline_policy as policy, offline_last_draw as training
from . import offline_next_wave as nxt, offline_collect as pc, offline_rescue as rescue, waves as w
from .offline_options import C,I,M,L,E,S
from .offline_review import check

OUT = delay.OUT/'cycle'
BASE = 1974000000
KEYS = ('02671','02673')


def stamp():
    return data.signature(Path(__file__),*(Path(m.__file__) for m in
        (delay,player,op,policy,training,nxt,pc,rescue)),delay.OUT/'policy.json')


def candidates():
    pos = training.placements('royal')
    # Pay the ninth elixir at 79 and the tenth at 135. Include both
    # fifth-card choices. The sixth and seventh remain unknown at spawn.
    for x,y in product(range(3,9),range(7,13)):
        for t in (22,32,41):
            for u in (79,88,103,117):
                yield ((21,L,3,10),(t,M,2,13),(u,C,x,y))
                yield ((21,I,3,14),(t,C,x,y),(u,M,2,13))
            for u in (42,52,64,80):
                yield ((21,I,3,14),(t,C,x,y),(u,E,3,11),(135,M,2,13))
                for k in (E,S):
                    yield ((21,I,3,14),(t,C,x,y),(u,k,*pos[k]),(135 if k==E else 110,L,3,10))
                    yield ((21,I,3,14),(t,C,x,y),(u,k,*pos[k]))
    # The sixth-card Cannon requires a second tap before it can be used.
    for a,b in ((L,I),(I,L)):
        for t,x,y in product((42,50,61,73,82,90,100,110),range(3,9),range(7,13)):
            for u in (62,77,92,105,117,132,147):
                if t!=u:
                    yield ((21,a,*pos[a]),(22,b,*pos[b]),*sorted(((t,C,x,y),(u,E,3,11))))
            yield ((21,a,*pos[a]),(22,b,*pos[b]),(t,C,x,y),(max(t+1,82),S,3,14))
            yield ((21,a,*pos[a]),(22,b,*pos[b]),(t,S,3,14),(max(t+1,82),C,x,y))
    # Tap Musketeer as soon as it is in hand. Vary Skeletons in the
    # Giant's approach line. Test a late Cannon or Log if affordable.
    for a,t,x,y,u,z in product((L,I),(22,25,32),range(1,6),(11,12,13,14),(42,44,49,55,63),(2,3,4)):
        p = ((21,a,*pos[a]),(t,M,x,y),(u,S,z,14))
        yield p
        if t==22 and z==3:
            yield (*p,(135,C,4,10))
            yield (*p,(82,E,3,11))
    for a,b in ((I,L),(L,I)):
        for t,x,y in product((22,32,38),range(3,8),range(7,13)):
            for c,k in ((E,S),(S,E)):
                yield ((21,a,*pos[a]),(t,b,*pos[b]),(42,c,*pos[c]),(62,k,*pos[k]),(82,C,x,y))


def tasks():
    groups = defaultdict(list)
    for p in dict.fromkeys(candidates()):
        if rescue.affordable(p):
            groups[tuple(sorted(a[1] for a in p))].append(p)
    for cards,plans in groups.items():
        for n in range(0,len(plans),64):
            yield cards,n//64,tuple(plans[n:n+64])


def label(task):
    cards,n,plans = task
    seed = BASE+sum(1<<k for k in cards)*1000+n*2
    order = tuple(k for k in cards if k!=C)+((C,) if C in cards else ())+tuple(sorted(policy.CARDS-set(cards)))
    pairs = [w.pair(op.wave('royal',s,order,seed+s),()) for s in pc.SIDES]
    rows = []
    for p in plans:
        try:
            rows.append([[pc.play(c,op.mirror(p) if s else p) for c in pairs[s]] for s in pc.SIDES])
        except w.Rejected:
            rows.append(None)
    return dict(seed=seed,rows=rows)


def score_table(jobs):
    batch = list(tasks())
    print('paired candidates',sum(len(t[-1]) for t in batch),flush=True)
    tables = [{},{}]
    clean = Counter()
    for (cards,n,plans),r in nxt.blocks(OUT/'train',batch,stamp(),label,jobs):
        for p,loss in zip(plans,r['rows'],strict=True):
            if loss is None:
                continue
            if not any(map(max,loss)):
                clean[''.join(map(str,cards))]+=1
            for side,hp in zip(pc.SIDES,loss,strict=True):
                check(len(hp)==2,'缺少换边结果')
                tables[side][op.mirror(p) if side else p]=tuple(hp)
    print(clean,flush=True)
    return tables


def fit(jobs=8):
    extra = score_table(jobs)
    older = delay.labels(jobs)
    model = data.read(delay.OUT/'policy.json',delay.stamp())['model']
    last = data.read(player.OUT/'labels.json.gz',training.stamp())['labels']
    for side in pc.SIDES:
        table = model['royal'][side]
        scores = player.training_rows('royal',side,last)
        for p,hp in (*older[side],*extra[side].items()):
            check(scores.setdefault(p,hp)==hp,'相同动作不能复现')
        rows = [(a,player.fills(a[0]),player.split(a[0],2)) for a in scores.items()
                if a[0] and max(a[1])<=980]
        for key in KEYS:
            head = tuple(map(int,key))
            base = delay.leaves(table[key],sorted(policy.CARDS-set(head)),scores)
            best = player.improve(base,rows,head)
            check(all(policy.safe(best[k],v) for k,v in base.items()),'单席退步')
            table[key]=player.compile_tree(head,best)
            print(key,side,'misses',[(k,p,hp) for k,(p,hp) in best.items() if max(hp)],flush=True)
    return nxt.freeze(OUT/'policy.json',stamp(),json.loads(json.dumps(model)))


if __name__=='__main__':
    fit()
