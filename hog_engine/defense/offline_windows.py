"""Search late spell interrupts and split-cycle placements on local training deals."""
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from itertools import permutations, product
from pathlib import Path
import random

from . import data, offline_collect as pc, offline_options as op, offline_rescue as rescue, waves as w
from .offline_options import M, I, C, E, S, F, L
from .offline_review import check

OUT = pc.OUT / 'windows'
BASE = 1941000000
TOPICS = rescue.TOPICS


def air():
    # Stagger the freeze and knockback. Include both sides of the flight path.
    for a, b, x, y in product((21, 42, 65, 83, 101, 117), range(76, 170, 3),
                               (1, 2, 3, 4, 5), (6, 7, 8, 9, 10, 11, 12)):
        if a != b:
            yield tuple(sorted(((a, E, 3, 11), (b, F, x, y))))
    # A late Musketeer must get in range right after deployment.
    for a, b, x, y in product((21, 22, 35, 42, 54, 74, 89, 106), (42, 62, 65),
                               range(0, 7), range(8, 15)):
        if a != b:
            yield tuple(sorted(((a, E, 3, 10), (b, M, x, y))))
    for t, x, y in product((21, 22, 42), range(8), range(6, 15)):
        yield ((t, M, x, y),)
    for a, b, x, y in product((21, 42), range(42, 135, 8), (2, 3, 4), (8, 10, 12)):
        if a < b:
            yield (a, M, 3, 13), (b, F, x, y)


def royal():
    # Cast after the RG starts aiming. Test close and wide Log paths.
    rng = random.Random(BASE)
    for _ in range(6800):
        x, y = rng.choice(((2, 13), (3, 14), (4, 14), (3, 11), (3, 13)))
        a, b = rng.randint(38, 153), rng.randint(80, 175)
        if a != b:
            yield tuple(sorted(((21, M, x, y), (a, E, 3, rng.randint(9, 14)),
                                (b, L, rng.randint(2, 5), rng.randint(9, 14)))))
    for h, i in product(((4, 9), (4, 10), (4, 11), (5, 10), (6, 11), (7, 10)), (21, 22, 42)):
        for t, b in product((21, 22, 42, 61, 75, 92, 108), (62, 89, 110, 130, 150)):
            if len({t, b, i}) == 3:
                yield tuple(sorted(((i, C, *h), (t, E, 3, 11), (b, L, 3, 10))))
                yield tuple(sorted(((i, C, *h), (t, L, 3, 10), (b, E, 3, 11))))
    # Use early Skeletons, preserve the same first tap across alternative draws.
    pos = {M:(2, 13), S:(3, 14), C:(4, 9), E:(3, 11), I:(3, 14), L:(3, 10), F:(3, 13)}
    for cards in ((M, S, E), (M, S, L), (C, S, E), (M, C), (C, S), (C, S, L),
                  (S, L, E, F), (S, L, I, M), (S, L, E, M), (C, L, I, E), (S, I, E, M)):
        for seq in permutations(cards):
            for t, u, v in product((22, 32), (42, 50, 66), (70, 90, 110, 130)):
                yield tuple((at, k, *pos[k]) for at, k in zip((21, t, u, v), seq))


def old_rows(topic, side):
    return rescue.labels(topic, side) + data.tuples(
        data.read(rescue.OUT/'labels.json')['labels'][topic][side])


def tasks():
    for i, (topic, gen) in enumerate(zip(TOPICS, (air, royal), strict=True)):
        seen = set(dict(old_rows(topic, False)))
        groups = defaultdict(list)
        for p in gen():
            if p not in seen and rescue.affordable(p):
                seen.add(p)
                cards = tuple(sorted(a[1] for a in p))
                check(len(set(cards)) == len(p) <= 4, '重复用牌')
                groups[cards].append(p)
        seed = BASE + i*10000
        for cards, plans in groups.items():
            hand = (*cards, *(v for v in range(8) if v not in cards))[:4]
            for j in range(0, len(plans), 64):
                for side in pc.SIDES:
                    yield topic, seed, side, hand, plans[j:j+64]
                    seed += 1


def collect(out, jobs=4):
    stamp = data.signature(Path(__file__), *(Path(m.__file__) for m in (pc, op, rescue)),
                           rescue.OUT/'labels.json')
    batch = list(tasks())
    check(len({t[1] for t in batch}) == len(batch), '种子冲突')

    def path(t):
        return out/'train'/f'{t[1]}.json.gz'

    todo = [t for t in batch if not path(t).exists()]
    print('CPU windows', len(todo), 'pending blocks', sum(len(t[4]) for t in batch), 'plans', flush=True)
    if todo:
        with ProcessPoolExecutor(jobs) as pool:
            for n, (t, doc) in enumerate(zip(todo, pool.map(pc.collect, todo), strict=True), 1):
                data.write(path(t), dict(id=stamp, **doc))
                if n % 100 == 0:
                    print(t[0], n, len(todo), flush=True)
    result = {topic:[[], []] for topic in TOPICS}
    for t in batch:
        topic, seed, side, hand, plans = t
        doc = data.read(path(t), stamp)
        check(data.tuples(doc['wave']) == op.wave(topic, side, w.deal(seed, hand), seed), '训练起手不同')
        for p, (observed, hp) in zip(plans, doc['rows'], strict=True):
            check((op.mirror(p) if side else p) == data.tuples(observed), '训练出牌不同')
            if hp is not None:
                check(len(hp) == 2 and min(hp) >= 0, '未结算两席')
                result[topic][side].append((observed, hp))
    for topic, lanes in result.items():
        for lane in lanes:
            wins = defaultdict(int)
            for p, hp in lane:
                if not max(hp):
                    wins[''.join(map(str, sorted(a[1] for a in p)))] += 1
            print(topic, len(lane), dict(wins), flush=True)
    data.write(out/'labels.json', dict(id=stamp, labels=result))


if __name__ == '__main__':
    collect(OUT)
