"""CPU search for the three unsolved King activations, followed by paired controls."""
from concurrent.futures import ProcessPoolExecutor
from itertools import product
from pathlib import Path

from . import data, offline_activation as king, offline_collect as pc, offline_options as op, waves as w
from .offline_options import I, C, S, E, L
from .offline_review import check

OUT = pc.OUT / 'pull'
TOPICS = ('double', 'spirit', 'dash')


def cycle(t, x, y, u, wait, frost=35):
    return ((t,C,x,y), (t+14,S,13,6), (t+frost,E,13,7),
            (t+55,I,13,8), (t+75,L,14,10), (t+wait,C,u,5))


def generator(topic):
    if topic == 'double':
        for t, x, y, u, wait in product(range(21, 44, 2), (8, 9), (12, 13), (8, 9), range(114, 163, 4)):
            yield cycle(t, x, y, u, wait)
    elif topic == 'spirit':
        # Try to reach King via two links, keeping the bridge Princess out of range.
        for t, x, y, k, j in product((21, 31, 41, 49), (5,6,7), (8,9,10),
                                      (C,I,S), (S,E,I,C)):
            if k != j:
                for b,u,v in product((35,43,49,54), (7,8), (5,6,7)):
                    if b > t:
                        yield (t,k,x,y), (b,j,u,v)
                    elif b < t:
                        yield (b,j,u,v), (t,k,x,y)
    elif topic == 'dash':
        # One decoy to draw the first dash. Time the second just in front of King.
        for t, x, y, k, j in product((21,30,39,47,53,58), (6,7,8,9), (9,10,11,12),
                                      (S,E), (S,E)):
            if k != j:
                for b,u,v in product(range(60,131,5), (7,8,9), (4,5,6)):
                    yield (t,k,x,y), (b,j,u,v)
    else:
        raise KeyError(topic)


def deal(topic, side, phase, index):
    seed = 1936000000 + TOPICS.index(topic)*100000 + 10000*side + phase*2000 + index
    original = king.wave(topic, side, 0, 0)
    blue = list(w.deal(seed, (C,S,E,I)))
    if topic == 'double':
        pos = blue.index(L)
        blue[pos], blue[4] = blue[4], blue[pos]
    return original._replace(seed=seed, blue=tuple(blue), mana=10000)


def batches():
    for topic in TOPICS:
        plans = tuple(dict.fromkeys(generator(topic)))
        for i in range(0,len(plans),96):
            yield topic, i//96, plans[i:i+96]


def controls(plan):
    variants = king.controls(plan)
    variants['last'] = plan[-1:]
    if len(plan) == 6:
        variants['late'] = plan[:5] + ((plan[-1][0]+32, *plan[-1][1:]),)
    return variants


def evaluate(cases, plan):
    pair = [king.outcome(c, plan) for c in cases]
    results = {name:[king.outcome(c, p) for c in cases] for name,p in controls(plan).items()}
    necessary = {k:r for k,r in results.items() if k != 'late'}
    return dict(plan=plan, hp=pair, controls=results,
                passed=all(map(king.clean, pair)) and king.needed(necessary))


def block(task):
    topic, idx, plans = task
    wave = deal(topic, False, 0, idx)
    cases = w.pair(wave, ())
    rows = []
    for p in plans:
        try:
            hp = king.outcome(cases[0], p)
        except w.Rejected:
            rows.append(None)
            continue
        rows.append(hp)
    return dict(wave=wave, plans=plans, hp=rows)


def candidates(out, jobs=6):
    stamp = data.signature(*(Path(m.__file__) for m in (king, pc, op)), Path(__file__))
    def path(task):
        return out/'search'/f'{task[0]}-{task[1]:04d}.json.gz'
    tasks = list(batches())
    todo = [t for t in tasks if not path(t).exists()]
    print('CPU',len(todo),'blocks',sum(len(t[2]) for t in todo),'proposals',flush=True)
    if todo:
        with ProcessPoolExecutor(jobs) as pool:
            for i,(t,doc) in enumerate(zip(todo,pool.map(block,todo),strict=True),1):
                data.write(path(t), dict(id=stamp, **doc))
                if i % 40 == 0:
                    print(t[0],i,len(todo),flush=True)
    result = {}
    for topic in TOPICS:
        passed = []
        total = rejected = 0
        for task in tasks:
            key, idx, plans = task
            if topic != key:
                continue
            saved = data.read(path(task),stamp)
            check(data.tuples(saved['wave'])==deal(key,False,0,idx) and
                  data.tuples(saved['plans'])==plans, '训练分块不符')
            for plan,hp in zip(plans,saved['hp'],strict=True):
                total += 1
                if hp is None:
                    rejected += 1
                elif king.clean(hp):
                    passed.append(plan)
        print(topic, 'single',len(passed), 'tested', total, 'rejected',rejected,flush=True)
        result[topic] = dict(total=total,rejected=rejected,passed=passed)
    data.write(out/'candidates.json',dict(id=stamp,topics=result))
    return result


if __name__ == '__main__':
    candidates(OUT)
