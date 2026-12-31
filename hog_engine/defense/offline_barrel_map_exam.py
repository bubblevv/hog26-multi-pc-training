"""Paired CPU-only exam on all four-card combinations and fifth cards, both lanes."""
from collections import Counter, defaultdict
from functools import lru_cache
from itertools import product
from pathlib import Path
from random import Random

from . import data, offline_barrel_pairs as policy, offline_next_wave as nxt, waves as w
from .offline_options import L
from .offline_review import check

base, ls = policy.base, policy.ls
OUT = policy.OUT/'test'
SEED = 2020500000
MANAS = (5020, 2020)
TASKS = tuple(product(range(len(MANAS)), range(len(base.CELLS)), range(2)))


def stamp():
    return data.signature(Path(__file__), Path(base.__file__), Path(policy.__file__),
                          Path(nxt.__file__), Path(ls.__file__), base.OUT/'policy.json', policy.OUT/'policy.json')


@lru_cache(2)
def deals(b):
    out = []
    rng = Random(SEED+b)
    for four in w.HANDS:
        rest = sorted(set(range(8))-set(four))
        for fifth in rest:
            head = list(four)
            tail = [i for i in rest if i != fifth]
            while True:
                rng.shuffle(head)
                rng.shuffle(tail)
                order = (*head, fifth, *tail)
                if order not in base.ORDERS and order not in out and (not b or order not in deals(0)):
                    out.append(order)
                    break
    check(len({(tuple(sorted(p[:4])), p[4]) for p in out}) == 280, '起手有缺失')
    return tuple(out)


def waves(task):
    b, i, side = task
    for j, order in enumerate(deals(b)):
        seed = SEED+100000*b+1000*i+2*j+side
        yield base.deal(seed, order, MANAS[b], base.CELLS[i], side)


def choices(v):
    return policy.respond(v), policy.respond(v, True), base.respond(v)


def sample(task):
    rows = []
    for wave in waves(task):
        cases = w.pair(wave, ())
        v = nxt.public(cases)
        plans = choices(v)
        output = {}
        for p in plans:
            if p not in output:
                output[p] = [[o['princess'], o['king'], o['gain']] for o in nxt.resolve(cases, p)]
        rows.append([wave.seed, v.mana, [[p, output[p]] for p in plans]])
    return rows


def inspect(task, wave, row):
    b, i, side = task
    seed, mana, lines = row
    expected = min(10000, wave.mana+w.DELAY*1000//56)
    check(seed == wave.seed and mana == expected and len(lines) == 3, '费用、题号或路线错误')
    v = w.Public(w.DELAY, w.DELAY, wave.blue[:4], wave.blue[4], mana, wave.red, (), (), ())
    g, a, raw = choices(v)
    results = {}
    for (p, hp), plan in zip(lines, (g,a,raw), strict=True):
        check(plan == data.tuples(p) and ls.available(v, plan) and len(hp) == 2 and
              all(len(h) == 3 and min(h) >= 0 and h[1] < 7728 for h in hp), '选招或分席结果不符')
        check(plan not in results or results[plan] == hp, '同招异分')
        results[plan] = hp
    before, after = ([r[0]+r[1] for r in results[p]] for p in (raw,g))
    tile = base.key(base.CELLS[i])
    ctrl = policy.model()[tile]
    chosen = a != g
    if chosen:
        check(not ctrl['natural'] and all(not p and 0 < k < 7728 for p,k,_ in results[a])
              and all(not r['king'] for r in ctrl['control']), '开王未达标或无须引导')
    stats = Counter(groups=1, zero=int(not any(after)), before=int(not any(before)),
                    loss=sum(after), old_loss=sum(before), cost=nxt.cost(g), old_cost=nxt.cost(raw),
                    dropped=int(not any(before) and any(after)), worse=sum(y>x for x,y in zip(before,after)),
                    improved=int(any(before) and not any(after)), activated=int(chosen),
                    king_loss=sum(k for _,k,_ in results[a]) if chosen else 0,
                    natural=int(ctrl['natural']), cheap=int(nxt.cost(g)==1 and not any(after)),
                    preview=int(any(m[1]==v.next_card for m in g)), pair=int(len(g)==2), skip=int(not g),
                    roll=int(any(m[1]==L for m in g)), saved_log=int(L in v.hand and not any(after) and
                             all(m[1] != L for m in g)), fresh=len(results))
    return stats, tile, g, a, results


def run(jobs=3):
    version = stamp()
    counts = defaultdict(Counter)
    seeds = set()
    missed = []
    for task, rows in nxt.blocks(OUT/'parts', TASKS, version, sample, jobs):
        b, i, side = task
        for wave, row in zip(waves(task), rows, strict=True):
            check(wave.seed not in seeds, '重复验收')
            seeds.add(wave.seed)
            stats, tile, g, a, results = inspect(task, wave, row)
            name = str(MANAS[b])
            for key in ('all', name, name+'/'+tile, name+'/side'+str(side)):
                counts[key].update(stats)
            if not stats['zero']:
                missed.append([wave.seed, tile, wave.blue, g, results[g]])
    check(len(seeds) == len(TASKS)*280, '验收不完整')
    for key in ('all', *map(str, MANAS)):
        print(key, dict(counts[key]), flush=True)
    data.write(OUT/'verified.json', dict(id=version, policy=policy.stamp(), scores=counts, misses=missed))


if __name__ == '__main__':
    run()
