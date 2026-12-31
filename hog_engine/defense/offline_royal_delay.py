"""Learn to buy the fourth tap with a freeze and a separate knockback."""
from collections import Counter,defaultdict
from itertools import permutations,product
from pathlib import Path
import json

from . import data, offline_last_draw as training, offline_refills as player
from . import offline_next_wave as nxt, offline_options as op, offline_collect as pc
from . import offline_rescue as rescue, offline_policy as policy
from .offline_options import M,I,C,E,L,S
from .offline_review import check

OUT = player.OUT/'royal'
BASE = 1970000000
OLD = player.OUT/'policy.json'


def stamp():
    return data.signature(Path(__file__),*(Path(m.__file__) for m in
        (training,player,nxt,op,pc,rescue,policy)),OLD,player.OUT/'labels.json.gz')


def candidates():
    pos = training.placements('royal')
    # Two cheap spells and Musketeer cost seven. In a 7.602 opening the
    # next three elixir are available no earlier than tick 135.
    for first in ((21,M,2,13),(21,M,3,14),(21,E,3,11),(21,E,3,12),(21,L,3,10),(21,I,3,14)):
        a = first[1]
        for b,k in permutations([v for v in (M,E,L,I) if v!=a],2):
            if {a,b,k} not in ({M,E,L},{M,E,I},{I,E,L}):
                continue
            for t,u in product((22,32,38,41,55,73,101),(42,62,73,83,97,110,117,126,130,133,137)):
                if u<=t:
                    continue
                pre = (first,(t,b,*pos[b]),(u,k,*pos[k]))
                cost = nxt.cost(pre)
                for z,locs in ((S,((3,14),(3,13),(2,14))), (C,((4,9),(7,10),(5,11),(3,7)))):
                    at = max(62,u+1, (1000*(cost+(1 if z==S else 3))-op.MANA)*56//1000+1)
                    for x,y in locs:
                        yield (*pre,(at,z,x,y))
        # A first spell can reveal Cannon sixth. Time the next one after
        # the Giant has walked into the crossfire.
        for b in (E,L,I,M):
            if a==b:
                continue
            for t,u,x,y in product((22,30,38,41),(42,48,54,62),range(4,9),(8,9,10,11,12)):
                pre = (first,(t,b,*pos[b]),(u,C,x,y))
                if M in (a,b):
                    yield pre
                elif (a,b) in ((L,I),(I,L),(E,I),(I,E)):
                    k = E if L in (a,b) else L
                    for v in (82,108,127,147):
                        yield (*pre,(v,k,*pos[k]))
        if a in (L,E):
            for t,u,y in product((22,25,30,38,41),(42,47,53,61),(13,14,15)):
                yield (first,(t,M,2,13),(u,S,3,y))
                yield (first,(t,M,2,13),(u,S,3,y),(119,L if a==E else E,3,11))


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
    order = cards+tuple(sorted(policy.CARDS-set(cards)))
    pairs = [pc.w.pair(op.wave('royal',s,order,seed+s),()) for s in pc.SIDES]
    rows = []
    for p in plans:
        try:
            rows.append([[pc.play(c,op.mirror(p) if s else p) for c in pairs[s]] for s in pc.SIDES])
        except pc.w.Rejected:
            rows.append(None)
    return dict(seed=seed,rows=rows)


def labels(jobs):
    seeds = set()
    table = [[],[]]
    clean = Counter()
    batch = list(tasks())
    print('RG plans',sum(len(t[-1]) for t in batch),flush=True)
    for (cards,n,plans),r in nxt.blocks(OUT/'train',batch,stamp(),label,jobs):
        check(r['seed'] not in seeds,'种子重复')
        seeds.add(r['seed'])
        for p,loss in zip(plans,r['rows'],strict=True):
            if loss is None:
                continue
            if not any(map(max,loss)):
                clean[''.join(map(str,cards))]+=1
            for side,pair in zip(pc.SIDES,loss,strict=True):
                check(len(pair)==2,'只有一席')
                table[side].append((op.mirror(p) if side else p,tuple(pair)))
    print(clean,flush=True)
    return table


def leaves(tree,hidden,scores):
    result = {}
    for tail in permutations(hidden):
        p,node = (),tree
        for k in (*tail,None):
            p += data.tuples(node[0])
            if not node[1]:
                break
            node = node[1][str(k)]
        check(not node[1],'超过三次翻牌')
        result[tail[:2]] = p,scores[p]
    return result


def fit(jobs=8):
    extra = labels(jobs)
    old = data.read(player.OLD)['model']
    model = data.read(OLD,player.stamp())['model']
    mid = data.read(player.OUT/'labels.json.gz',training.stamp())['labels']
    for side in pc.SIDES:
        scores = player.training_rows('royal',side,mid)
        for p,hp in extra[side]:
            check(scores.setdefault(p,hp)==hp,'相同动作结果不一致')
        rows = [(a,player.fills(a[0]),player.split(a[0],2)) for a in scores.items()
                if a[0] and max(a[1])<=980]
        table = model['royal'][side]
        misses = []
        changed = 0
        for key,entry in old['royal'][side].items():
            head = tuple(map(int,key))
            base = leaves(table.get(key,entry[2]),sorted(policy.CARDS-set(head)),scores)
            new = player.improve(base,rows,head)
            if new!=base:
                check(all(policy.safe(new[k],v) for k,v in base.items()),'一席退步')
                table[key] = player.compile_tree(head,new)
                changed += 1
            for k,(p,hp) in new.items():
                if max(hp):
                    misses.append((key,k,p,hp))
        print(side,'changed',changed,'misses',len(misses),misses[:4],flush=True)
        data.write(OUT/f'errors-{int(side)}.json',misses)
    return nxt.freeze(OUT/'policy.json',stamp(),json.loads(json.dumps(model)))


if __name__=='__main__':
    fit()
