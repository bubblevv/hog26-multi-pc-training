"""Matched public-hand regression and independent, lower-elixir evaluation."""
from collections import Counter, defaultdict
from functools import lru_cache
from itertools import product
from pathlib import Path
from random import Random

from . import data, offline_horde_reserve as fit, offline_horde_retest as old
from . import offline_next_wave as nxt, waves as w
from .offline_options import C, E, F, M, S
from .offline_review import check

BASE = 2011000000
OUT = fit.OUT/'test'
TASKS = tuple(product(fit.TASKS, (False, True), range(0, 280, 40)))


def stamp():
    return data.signature(Path(__file__), Path(fit.__file__), Path(old.__file__),
                          Path(nxt.__file__), Path(fit.prior.h.lessons.__file__),
                          fit.OUT/'policy.json', fit.spacing.OUT/'policy.json',
                          Path(fit.spacing.__file__), old.OUT/'verified.json')


@lru_cache(1)
def previous_tag():
    return old.stamp()


def previous(task):
    (x, y), side, i = task
    if y > 28:
        return []
    k = (x, y, side, i)
    doc = data.read(old.OUT/'parts'/f'{old.TASKS.index(k):04}.json.gz', previous_tag())
    check(data.tuples(doc['task']) == k and len(doc['rows']) == 40, '原题回执错位')
    return doc['rows']


def deals(task):
    (x, y), side, i = task
    for j, (hand, draw) in enumerate(fit.VIEWS[i:i+40]):
        seed = BASE + TASKS.index(task)*40 + j
        rng = Random(seed)
        first, rest = list(hand), sorted(set(range(8))-set((*hand, draw)))
        rng.shuffle(first)
        rng.shuffle(rest)
        yield fit.prior.h.wave(seed, (*first, draw, *rest), side, x, y, 5020)


def play(d):
    pair = w.pair(d, ())
    v = nxt.public(pair)
    p = fit.defend(v)
    return dict(wave=d, view=v, plan=p, pair=nxt.resolve(pair, p or ()))


def sample(task):
    rows = []
    for doc in previous(task):
        v = w.Public(*data.tuples(doc['view']))
        if fit.defend(v) != data.tuples(doc['plan']):
            rows.append(play(w.Wave(*data.tuples(doc['wave']))))
    return dict(changed=rows, fresh=[play(d) for d in deals(task)])


def inspect(d, row, before=None):
    v = w.Public(*data.tuples(row['view']))
    check(data.tuples(row['wave']) == d and v.seen == d.red and not v.played
          and v.mana == d.mana + 375 and v.ready == v.tick == w.DELAY and not v.units
          and not v.towers and v.hand == d.blue[:4] and v.next_card == d.blue[4]
          and len(row['pair']) == 2, '起手、观察或分席不符')
    p = fit.defend(v)
    check(p == data.tuples(row['plan']), '无法复原出牌')
    loss = [r['loss'] for r in row['pair']]
    cards = {k for t, k, x, y in p or ()}
    score = Counter(groups=1, covered=int(bool(p)), zero=int(bool(p) and not any(loss)),
                    loss=sum(loss), cost=nxt.cost(p or ()), fire=int(F in cards),
                    musk=int(M in cards), cannon=int(C in cards), draw=int(v.next_card in cards),
                    cheap=int(cards == {S, E}))
    if before is not None:
        check(row['wave'] == before['wave'] and row['view'] == before['view'], '非同一局')
        was = [r['loss'] for r in before['pair']]
        score.update(before=int(bool(before['plan']) and not any(was)), old_loss=sum(was),
                     old_cost=nxt.cost(before['plan'] or ()), replayed=int(row is not before),
                     worse=sum(a > b for a, b in zip(loss, was, strict=True)))
    return score


def run(jobs=6):
    tag = stamp()
    data.read(old.OUT/'verified.json', previous_tag())
    stats, seeds, misses = defaultdict(Counter), set(), []

    def record(d, row, batch, before=None):
        check(d.seed not in seeds and d.seed != fit.prior.BASE, '重复种子')
        seeds.add(d.seed)
        s = inspect(d, row, before)
        for k in (batch, f'{batch}/y{d.red[0][-1]}', f"{batch}/cost{s['cost']}"):
            stats[k].update(s)
        if not s['zero']:
            misses.append((batch, d.seed, d.blue, d.red, row['plan'], s['loss']))

    for task, rows in nxt.blocks(OUT/'parts', TASKS, tag, sample, jobs):
        (x, y), side, i = task
        changed = {r['wave'][0]: r for r in rows['changed']}
        if y <= 28:
            for d, before in zip(old.deals((x, y, side, i)), previous(task), strict=True):
                record(d, changed.pop(d.seed, before), 'original' if y <= 23 else 'deeper', before)
        check(not changed, '多出变更局')
        for d, row in zip(deals(task), rows['fresh'], strict=True):
            record(d, row, 'low' if y <= 28 else 'back')
    check(len(seeds) == 72800, '缺少题目')
    for batch in ('original', 'deeper', 'low', 'back'):
        print(batch, dict(stats[batch]), flush=True)
    data.write(OUT/'verified.json', dict(id=tag, scores=stats, misses=misses,
               policy=data.sha(fit.OUT/'policy.json')))


if __name__ == '__main__':
    run()
