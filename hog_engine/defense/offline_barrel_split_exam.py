"""Check unchanged receipts, replay changes, and test unseen Barrel timings in full."""
from collections import Counter, defaultdict
from functools import lru_cache
from itertools import product
from pathlib import Path

from . import data, offline_barrel_split_guard as fit, offline_barrel_draw_exam as old
from . import offline_next_wave as nxt, waves as w
from .offline_options import C, E, F, H, I, L, M, S
from .offline_review import check

OUT = fit.OUT/'test'
BASE = 2019000000
ORDERS = ((E, S, M, C, I, L, F, H), (M, C, E, S, H, I, F, L),
          (S, C, E, M, F, H, L, I), (M, E, C, S, H, L, F, I))
DELAYS = (72, 88, 100, 128)
GAPS = (15, 20, 22)
NEW = tuple(product((6,), fit.ice.LANES, fit.ice.SIDES, GAPS, (3300, 3610, 4200), range(4)))
BLOCKS = old.BLOCKS + tuple(dict.fromkeys(t[:4] for t in NEW))


def stamp():
    return data.signature(Path(__file__), Path(fit.__file__), Path(old.__file__),
                          Path(fit.prev.__file__), Path(nxt.__file__), Path(fit.ice.lessons.__file__),
                          old.OUT/'verified.json', fit.prev.fit.OUT/'policy.json')


@lru_cache(1)
def prior_id():
    return old.stamp()


def inputs(block):
    if block[0] == 6:
        for t in NEW:
            if t[:4] != block:
                continue
            _, x, side, gap, mana, j = t
            d = fit.ice.deal(BASE+NEW.index(t)*100, ORDERS[j], x, gap, side, mana)
            events = tuple(nxt.append(d._replace(seed=d.seed+z+1), key, side^other, gap+dt)
                           for z, (dt, key, other) in enumerate(product(DELAYS, nxt.BARRELS, fit.ice.SIDES)))
            yield t, d, events, None
        return
    doc = data.read(old.OUT/'parts'/f'{old.BLOCKS.index(block):04}.json.gz', prior_id())
    check(data.tuples(doc['task']) == block, '旧题错位')
    for t, r in zip(old.tasks(block), doc['rows'], strict=True):
        d = old.deal(t)
        yield t, d, tuple(old.attacks(t, d)), r


def play(t, d, events, prior):
    if prior is None:
        pair = w.pair(d, ())
        v = nxt.public(pair)
        start = fit.first(v)
        alone = nxt.resolve(pair, start)
    else:
        v = w.Public(*data.tuples(prior['view']))
        start, alone = fit.first(v), prior['alone']
    rows = []
    for j, wave in enumerate(events):
        if prior is None:
            pair = w.pair(wave, start)
            view = nxt.public(pair)
            q = fit.prev.defend(view)
            before = nxt.resolve(pair, q)
        else:
            a = prior['rows'][j]
            view = w.Public(*data.tuples(a['view']))
            q, before = data.tuples(a['move']), a['pair']
        p, forecasts = fit.trace(view, q)
        if p != q and prior is not None:
            pair = w.pair(wave, start)
            check(nxt.public(pair) == view, '改招前的手牌或费用改变')
        result = before if p == q else nxt.resolve(pair, p)
        rows.append(dict(wave=wave, view=view, move=p, old=q, pair=result, prev=before, forecasts=forecasts))
    return dict(task=t, wave=d, view=v, start=start, alone=alone, rows=rows)


def sample(block):
    return [play(*args) for args in inputs(block)]


def inspect(t, d, events, prior, doc):
    v = w.Public(*data.tuples(doc['view']))
    start = fit.first(v)
    check(data.tuples(doc['task']) == t and data.tuples(doc['wave']) == d and v.seen == d.red
          and not v.units and not v.towers and v.hand == d.blue[:4] and v.next_card == d.blue[4]
          and start == data.tuples(doc['start']) and len(start) == 1 and not v.played
          and len(doc['alone']) == 2 and not any(a['loss'] for a in doc['alone']), '单波记录错误')
    if prior:
        check(all(prior[k] == doc[k] for k in ('task', 'wave', 'view', 'start', 'alone')), '单波变化')
    for j, (wave, r) in enumerate(zip(events, doc['rows'], strict=True)):
        view = w.Public(*data.tuples(r['view']))
        p, q = data.tuples(r['move']), data.tuples(r['old'])
        check(data.tuples(r['wave']) == wave and view.seen == wave.red and view.played == start
              and view.tick == wave.red[-1][0]+w.DELAY and not view.units and not view.towers
              and len(r['pair']) == len(r['prev']) == 2 and start[0][0] < wave.red[-1][0],
              '换边、敌方动作或出牌顺序错误')
        if prior:
            a = prior['rows'][j]
            check(a['wave'] == r['wave'] and a['view'] == r['view'] and a['pair'] == r['prev']
                  and a['move'] == r['old'], '对照变动')
        seq = iter(r['forecasts'])
        predictions = {}

        def probe(m):
            predictions[m] = next(seq)
            return predictions[m]

        check(p == fit.choose(view, q, probe) and not list(seq)
              and all(fit.prev.prev.old.allowed(view, m) for m in (p, q)), '回手或推演未复现')
        hp, before = ([z['loss'] for z in r[k]] for k in ('pair', 'prev'))
        check(p != q or r['pair'] == r['prev'], '同招异分')
        stats = Counter(groups=1, before=int(not any(before)), zero=int(not any(hp)), loss=sum(hp),
                        old_loss=sum(before), cost=nxt.cost(start+p), old_cost=nxt.cost(start+q),
                        gain=sum(a['gain'] for a in r['pair']), old_gain=sum(a['gain'] for a in r['prev']),
                        worse=sum(i > k for i, k in zip(hp, before, strict=True)),
                        better=sum(i < k for i, k in zip(hp, before, strict=True)),
                        dropped=int(any(hp) and not any(before)), gained=int(not any(hp) and any(before)),
                        forecast_error=int(predictions[p] != hp or predictions[q] != before),
                        changed=int(p != q), fresh_pair=int(not prior or p != q))
        yield j, wave, stats, hp, before, p, view


def run(jobs=5):
    tag = stamp()
    prior = data.read(old.OUT/'verified.json', prior_id())
    check(prior['policy'] == fit.prev.stamp(), '基线已改变')
    known = {old.deal(t).blue for t in (*old.old.TASKS, *old.EXTRA)}
    delays = {int(k.split('delay')[1]) for k in prior['scores'] if '/delay' in k}
    delays.update(z for window in fit.prev.prev.old.old.WINDOWS for z in window)
    check(not set(ORDERS) & known and not set(DELAYS) & delays, '新牌序或时机重复')
    counts, seeds, misses, changes = defaultdict(Counter), set(), [], []
    for block, docs in nxt.blocks(OUT/'parts', BLOCKS, tag, sample, jobs):
        for args, doc in zip(inputs(block), docs, strict=True):
            t = args[0]
            group = 'recheck' if args[-1] else 'fresh'
            for j, wave, stats, hp, before, p, v in inspect(*args, doc):
                check(wave.seed not in seeds and wave.seed not in (fit.prev.BASE, fit.prev.prev.old.BASE),
                      '种子冲突')
                seeds.add(wave.seed)
                k = ('same', 'other', 'offset-same', 'offset-other')[j%4]
                hand = 'held-log' if L in v.hand else 'next-log' if L == v.next_card else 'no-log'
                for scope in ('all', group, f'set/{t[0]}', f'{group}/mana{t[4]}', f'{group}/{k}',
                              f'{group}/{hand}', f'{group}/lane{t[1]}', f'{group}/delay{wave.red[-1][0]-t[3]}'):
                    counts[scope].update(stats)
                entry = dict(seed=wave.seed, task=t, j=j, loss=hp, before=before, plan=p, hand=hand)
                if any(hp):
                    misses.append(entry)
                if stats['changed']:
                    changes.append(entry)
    check(len(seeds) == 13056+len(NEW)*len(DELAYS)*4, '缺组')
    for key in ('groups', 'loss', 'cost', 'gain', 'zero'):
        check(counts['recheck'][{'groups':'groups', 'zero':'before'}.get(key, 'old_'+key)] ==
              prior['scores']['all'][key], '未复现上轮整体成绩')
    for group in ('recheck', 'fresh', 'all'):
        print(group, dict(counts[group]), flush=True)
    data.write(OUT/'verified.json', dict(id=tag, policy=fit.stamp(), scores=counts,
               misses=misses, changes=changes))


if __name__ == '__main__':
    run()
