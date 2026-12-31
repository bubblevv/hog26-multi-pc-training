"""Candidate taps for the fixed-deck PC opening course. No match data."""
from itertools import permutations, product

from . import waves as w

H, M, I, C, S, E, F, L = range(8)
TOPICS = {
    'air': ('balloon', 3, 17),
    'royal': ('royal-giant', 3, 17),
    'hog': ('hog-rider', 3, 17),
    'barrel': ('goblin-barrel', 3, 6),
    'offset': ('goblin-barrel', 1, 4),
}
MANA = 7602


def wave(topic, right, order, seed):
    key, x, y = TOPICS[topic]
    return w.Wave(seed, tuple(order), MANA, ((0, key, 'base', 17-x if right else x, y),))


def mirror(plan):
    return tuple((at, k, 17-x, y) for at, k, x, y in plan)


def air():
    # Freeze buys the first shot. Central pulls should also take the bomb away.
    for a in (21, 23, 32, 42, 50, 62, 70):
        for x, y in ((2, 11), (3, 10), (3, 13), (5, 10), (1, 9), (5, 12)):
            yield ((a, M, x, y),)
        for x, y in product((7, 8, 9), (10, 11, 12, 13)):
            yield ((a, C, x, y),)
    for a in (21, 40, 60, 80, 100):
        for y in (8, 10, 12, 14):
            yield ((a, F, 3, y),)
        yield ((a, E, 3, 10),)
    for a, b, y in product((21, 33, 45, 57), (32, 49, 65, 80, 95), (9, 10, 11, 12, 13)):
        if a != b:
            yield tuple(sorted(((a, E, 3, 10), (b, F, 3, y))))
    for k in (S, I, E, L):
        first = (21, k, 3, 10)
        for j, x, y in ((C, 8, 12), (C, 9, 12), (C, 7, 10), (M, 3, 12), (M, 2, 10)):
            for b in (22, 32, 41):
                yield first, (b, j, x, y)
            for second in (E, S, I, L):
                if second != k:
                    yield first, (32, second, 3, 10), (42, j, x, y)
        if k != E:
            for b in (25, 41, 57):
                yield first, (b, M, 3, 11), (b+20, E, 3, 10)
    # First three cycle cards remain the same whichever defender is seventh.
    for k, j, z in permutations((S, E, I, L), 3):
        if E not in (k, j, z):
            continue
        for b, c in ((27, 42), (41, 61), (32, 55), (22, 35)):
            opening = (21, k, 3, 10), (b, j, 3, 10), (c, z, 3, 10)
            for last, x, y in ((C, 7, 11), (C, 8, 12), (C, 9, 12), (C, 7, 13),
                               (M, 3, 12), (M, 2, 10), (M, 3, 10), (F, 3, 10)):
                yield (*opening, (62, last, x, y))
        yield (21, k, 3, 10), (32, j, 3, 10), (42, z, 3, 10), (85, F, 3, 10)


def royal():
    # Pull before lock. Separate the troop damage, freeze and knockback.
    for k, x, y in ((C, 6, 10), (C, 7, 10), (C, 5, 12), (C, 4, 14), (C, 6, 12),
                    (C, 7, 11), (M, 3, 13), (M, 2, 13), (M, 4, 11), (S, 3, 14)):
        first = (21, k, x, y)
        yield (first,)
        for j, u, v in ((S, 3, 14), (E, 3, 12), (M, 3, 12), (L, 3, 10), (F, 3, 13)):
            if j == k:
                continue
            for b in (22, 31, 41, 52):
                yield first, (b, j, u, v)
        for b, c in ((22, 42), (24, 56), (29, 72), (41, 61), (42, 85), (55, 94)):
            for j, z in permutations((S, E, L), 2):
                if k not in (j, z):
                    yield first, (b, j, 3, 14 if j == S else 11), (c, z, 3, 13 if z == S else 11)
    pos = {C: (7, 10), M: (2, 13), S: (3, 14), I: (3, 14),
           E: (3, 12), L: (3, 10), F: (3, 13)}
    for k, j in permutations((M, C, S, E, L, I), 2):
        first = (21, k, *pos[k])
        yield (first,)
        for b in (22, 30, 41):
            start = first, (b, j, *pos[j])
            yield start
            for z in (M, C, S, E, L, F):
                if z in (k, j):
                    continue
                for c in (42, 62):
                    yield (*start, (c, z, *pos[z]))
                if b == 30:
                    for last in (S, E, L, F):
                        if last not in (k, j, z):
                            yield (*start, (42, z, *pos[z]), (82, last, *pos[last]))


def hog():
    for a in (21, 25, 32, 40):
        for x, y in ((6, 10), (7, 10), (6, 12), (5, 11), (7, 11), (3, 12)):
            yield ((a, C, x, y),)
        for k in (S, E, I, L, M, F):
            yield ((a, k, 3, 11),)
    for k, j in permutations((S, E, I, L, M, F, C), 2):
        for a, b in ((21, 22), (21, 32), (21, 41), (26, 48), (34, 39)):
            yield (a, k, 3, 11), (b, j, 6 if j == C else 3, 10)
    for k, j in permutations((S, E, L, I), 2):
        for last in (M, C, S, L, E, F):
            if last not in (k, j):
                yield (21, k, 3, 11), (26, j, 3, 10), (42, last, 6 if last == C else 3, 10)


def bucket(x, y):
    target = (3, 4) if x == 3 else (2, 2)
    for t in range(21, 56, 2):
        yield ((t, L, *target),)
        yield ((t, F, x, y),)
        for k in (E, S, I):
            for dy in (-2, 2):
                yield ((t, k, x, y+dy),)
    for k in (S, E, I, C, M):
        for at in (39, 43, 47, 51):
            yield (21, k, 4, 8), (at, L, *target)
            yield (21, k, 4, 8), (at, F, x, y)
        for j in (S, E, I, M):
            if k == j:
                continue
            for a, b in ((21, 41), (26, 44), (33, 39), (38, 43), (40, 49)):
                yield (a, k, x+1, y+2), (b, j, x-1, y-2)
                yield (a, k, x, y+2), (b, j, x, y-2)
            for z, u, v in ((S, x, y-2), (L, *target), (F, x, y)):
                if z not in (k, j):
                    yield (21, k, x+1, y+2), (28, j, x-1, y-2), (45, z, u, v)


def candidates(topic):
    raw = {'air': air, 'royal': royal, 'hog': hog, 'barrel': lambda: bucket(3, 6),
           'offset': lambda: bucket(1, 4)}[topic]()
    yield ()
    for plan in dict.fromkeys(raw):
        # Cap at the native PC single-elixir income. The worker still verifies
        # affordability with live engine receipts, including rounding.
        if all(1000*sum(w.COST[m[1]] for m in plan[:i+1]) <= MANA + t*18
               for i, (t, *_) in enumerate(plan)):
            yield plan
