"""Second PC lesson. Probe placement, spell direction and freeze timing."""
from concurrent.futures import ProcessPoolExecutor
from itertools import islice, permutations, product
from pathlib import Path

from . import data, offline_collect as pc, offline_options as op, waves as w
from .offline_options import M, I, S, C, L, E, F

OUT = pc.OUT/'timing'
SEED = 1933000000


def air():
    # Test one more shot before the Balloon crosses the death damage radius.
    for x, y in product(range(8), range(6, 15)):
        yield ((21, M, x, y),)
    for a, x, y in ((21, 3, 14), (21, 3, 10), (21, 2, 10), (22, 4, 11), (34, 3, 9)):
        musk = (a, M, x, y)
        for b, v in product((29, 45, 63, 78, 91, 106, 122), range(8, 15, 2)):
            if b > a:
                yield musk, (b, F, 3, v)
                yield musk, (b, E, 3, min(v, 13))
        for b, v in product((21, 32, 45, 58, 71, 84), (9, 11, 13)):
            if b != a:
                yield tuple(sorted((musk, (b, E, 3, v))))
    for k in (I, S, L, E):
        first = (21, k, 3, 10)
        for b in (22, 29, 41):
            for j in (S, I, E, L):
                if k == j:
                    continue
                prefix = first, (b, j, 3, 10)
                for z, x, y in ((C, 8, 12), (C, 7, 11), (M, 3, 11), (M, 2, 10)):
                    yield (*prefix, (42, z, x, y))
                    for last in (S, E, L):
                        if last not in (k, j):
                            yield (*prefix, (42, last, 3, 11), (62, z, x, y))
                if E not in (k, j):
                    for c in (43, 49, 58):
                        for x, y in ((3, 12), (3, 9), (2, 10)):
                            yield (*prefix, (c, E, 3, 10), (62, M, x, y))
                    for c in (42, 54, 62):
                        yield (*prefix, (c, M, 3, 11), (c+15, E, 3, 11))
            if k != E:
                for v in (8, 10, 12):
                    yield first, (b, M, 3, 11), (42, E, 3, v)
                    yield first, (b, E, 3, v), (42, M, 3, 11)
                    yield first, (b, M, 2, 10), (56, E, 3, v)


def royal():
    # Centre a Cannon while the RG can still be pulled. The Log should
    # interrupt it after the freeze, not while the target is frozen.
    for k, x, y in ((C, 5, 11), (C, 6, 10), (C, 7, 10), (C, 4, 13),
                    (M, 3, 14), (M, 3, 11), (M, 4, 11), (S, 3, 14)):
        start = (21, k, x, y)
        for b, c in product((22, 30, 41, 54, 66), (42, 57, 72, 82, 98, 114)):
            if b >= c:
                continue
            for j, z in ((E, L), (L, E), (E, F), (L, F), (F, E)):
                pos = {L:(3, 10), E:(3, 12), F:(3, 13)}
                yield start, (b, j, *pos[j]), (c, z, *pos[z])
            if k == S or k == C:
                yield start, (b, E, 3, 12), (c, L, 3, 10), (max(81, c+12), F, 3, 13)
    pos = {M:(2, 13), S:(3, 14), C:(6, 11), E:(3, 12), L:(3, 10),
           I:(3, 14), F:(3, 13)}
    for k, j in permutations((S, E, L, I, M, C), 2):
        start = (21, k, *pos[k])
        for b in (23, 38):
            for z, d in ((C, 42), (M, 42), (S, 42), (L, 60), (E, 57)):
                if z in (k, j):
                    continue
                prefix = start, (b, j, *pos[j]), (d, z, *pos[z])
                yield prefix
                for last in (S, E, L, F):
                    if last not in (k, j, z):
                        yield (*prefix, (max(d+6, 62 if last != F else 81), last, *pos[last]))
                        yield (*prefix, (96, last, *pos[last]))
    for x, y in ((3, 14), (2, 14), (3, 12)):
        for b, c in product((22, 36, 45), (61, 75, 89)):
            for k, j in ((E, L), (L, E)):
                yield (21, S, x, y), (b, k, 3, 12), (c, j, 3, 11), (c+19, F, 3, 13)


def hog():
    for k, j in permutations((I, E, L), 2):
        for a, b, c in ((21, 23, 42), (21, 31, 48), (21, 40, 53), (29, 41, 55)):
            for z, x, y in ((C, 5, 11), (C, 6, 12), (M, 3, 13), (S, 3, 10), (S, 2, 11),
                            (F, 3, 9), (F, 3, 10), (F, 3, 11), (F, 3, 12)):
                yield (a, k, 3, 12), (b, j, 3, 11), (c, z, x, y)
            for z in (S, M):
                u = next(k2 for k2 in (I, E, L) if k2 not in (k, j))
                yield (a, k, 3, 12), (b, j, 3, 11), (c, z, 3, 12), (c+8, u, 3, 10)


def barrel():
    for k, j in permutations((M, I, C, E), 2):
        for a, b, x, y in ((21, 36, 4, 8), (21, 32, 3, 8), (25, 40, 2, 4),
                           (28, 37, 3, 4), (30, 42, 4, 4)):
            prefix = (a, k, x, y), (b, j, 6-x, 12-y)
            yield prefix
            for c in (42, 46, 51):
                if b < c:
                    for z, u, v in ((L, 3, 4), (F, 3, 6), (S, 4, 8), (S, 2, 4), (S, 3, 4)):
                        yield (*prefix, (c, z, u, v))


def tasks():
    for n, (topic, options) in enumerate((('air', air), ('royal', royal), ('hog', hog), ('barrel', barrel))):
        groups = {}
        original = set(op.candidates(topic))
        for p in dict.fromkeys(options()):
            if p in original or any(op.MANA + t*1000//56 < 1000*sum(w.COST[v[1]] for v in p[:i+1])
                                    for i,(t,*_) in enumerate(p)):
                continue
            groups.setdefault(tuple(sorted(m[1] for m in p)), []).append(p)
        for i, (cards, plans) in enumerate(groups.items()):
            hand = (*cards, *islice((k for k in range(8) if k not in cards), 4-len(cards)))
            for j in range(0, len(plans), 40):
                for right in pc.SIDES:
                    yield topic, SEED+100000*n+1000*i+2*j+int(right), right, hand, plans[j:j+40]


def collect(folder=OUT, jobs=4):
    stamp = data.signature(Path(__file__), Path(pc.__file__), Path(op.__file__))
    work = list(tasks())
    if len(work) != len({x[1] for x in work}):
        raise ValueError('训练种子重复')
    todo = [t for t in work if not (folder/'train'/f'{t[1]}.json').exists()]
    print('PC timing', len(todo), 'batches', sum(len(t[-1]) for t in todo), 'options', flush=True)
    if todo:
        with ProcessPoolExecutor(jobs) as pool:
            for i, doc in enumerate(pool.map(pc.collect, todo), 1):
                data.write(folder/'train'/f"{doc['wave'].seed}.json", dict(doc, id=stamp))
                if i % 20 == 0:
                    print(doc['topic'], i, '/', len(todo), flush=True)
    labels = {}
    for topic, seed, right, hand, plans in work:
        doc = data.read(folder/'train'/f'{seed}.json', stamp)
        if data.tuples(doc['wave']) != op.wave(topic, right, w.deal(seed, hand), seed):
            raise ValueError('牌序不符')
        rows = labels.setdefault(topic, [[], []])[right]
        for (p, loss), q in zip(doc['rows'], plans, strict=True):
            if data.tuples(p) != (op.mirror(q) if right else q):
                raise ValueError('实际指令不符')
            if loss is not None:
                if len(loss) != 2:
                    raise ValueError('缺席')
                rows.append([p, loss])
    for k, lanes in labels.items():
        print(k, [(len(rows), sum(max(v)==0 for _,v in rows)) for rows in lanes])
    result = dict(id=stamp, labels=labels)
    path = folder/'labels.json'
    if path.exists() and data.read(path) != result:
        raise ValueError('已有不同的训练标签')
    data.write(path, result)


if __name__ == '__main__':
    collect()
