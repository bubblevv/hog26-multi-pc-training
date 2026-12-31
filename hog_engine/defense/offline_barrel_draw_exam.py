"""Paired CPU test of paying for a late Barrel answer, including a preview Log."""
from collections import Counter, defaultdict
from functools import lru_cache
from itertools import product
from pathlib import Path

from . import data, offline_barrel_draw as fit, offline_barrel_support_exam as old
from . import offline_next_wave as nxt, waves as w
from .offline_options import C, E, F, H, I, L, M, S
from .offline_review import check

OUT = fit.OUT/'checked'
SOURCE = fit.OUT/'test'
SOURCE_ID = '75a7a2c41c667e78bf901ffb1a79dce758f5e44ce03bac9e39a8224c5ee42a75'
BASE = 2017000000
DELAYS = (60, 69, 97, 139, 186)
ORDERS = ((C, E, M, S, H, L, I, F), (C, M, S, E, I, L, H, F),
          (C, M, E, S, H, I, L, F), (S, M, E, C, F, H, I, L))
EXTRA = tuple(product((5,), fit.ice.LANES, fit.ice.SIDES, (14, 17, 21),
                      (3300, 3780, 4200, 5020), range(len(ORDERS))))
BLOCKS = old.BLOCKS + tuple(dict.fromkeys(t[:4] for t in EXTRA))
NAMES = old.NAMES + ('fresh',)


@lru_cache(1)
def old_tag():
    return old.stamp()


def stamp():
    return data.signature(Path(__file__), Path(old.__file__), Path(fit.__file__),
                          Path(fit.fit.__file__), Path(nxt.__file__), Path(fit.ice.lessons.__file__),
                          fit.fit.OUT/'policy.json', old.OUT/'verified.json')


def tasks(block):
    return (t for t in (EXTRA if block[0] == 5 else old.TASKS) if t[:4] == block)


def deal(t):
    if t[0] < 5:
        return old.deal(t)
    _, x, side, gap, mana, j = t
    return fit.ice.deal(BASE+EXTRA.index(t)*100, ORDERS[j], x, gap, side, mana)


def attacks(t, d):
    if t[0] < 5:
        yield from old.attacks(t, d)
        return
    for j, (dt, key, other) in enumerate(product(DELAYS, nxt.BARRELS, fit.ice.SIDES)):
        yield nxt.append(d._replace(seed=d.seed+j+1), key, t[2]^other, t[3]+dt)


def archive(block):
    if block[0] == 5:
        return [None]*len(list(tasks(block)))
    idx = old.BLOCKS.index(block)
    doc = data.read(old.OUT/'parts'/f'{idx:04}.json.gz', old_tag())
    check(data.tuples(doc['task']) == block, '旧起手分块错位')
    return doc['rows']


def play(t, prior):
    d = deal(t)
    if prior:
        v = w.Public(*data.tuples(prior['view']))
        start = fit.first(v)
        alone = prior['alone']
    else:
        field = w.pair(d, ())
        v = nxt.public(field)
        start = fit.first(v)
        alone = nxt.resolve(field, start)
    rows = []
    for j, wave in enumerate(attacks(t, d)):
        if prior:
            original = prior['rows'][j]
            view = w.Public(*data.tuples(original['view']))
            q = data.tuples(original['move'])
        else:
            pair = w.pair(wave, start)
            view = nxt.public(pair)
            q, base, initial, probes = fit.prev.trace(view)
        p, forecasts = fit.trace(view, q)
        if prior:
            old_pair = original['pair']
            evidence = None
            if p != q:
                pair = w.pair(wave, start)
                check(nxt.public(pair) == view, '改招时回手、费用或落点改变')
        else:
            old_pair = nxt.resolve(pair, q)
            evidence = (base, initial, probes)
        result = old_pair if p == q else nxt.resolve(pair, p)
        rows.append(dict(wave=wave, view=view, move=p, old=q, forecasts=forecasts,
                         pair=result, prev=old_pair, evidence=evidence))
    return dict(task=t, wave=d, view=v, start=start, alone=alone, rows=rows)


def sample(block):
    # The original simulation finished all blocks. Only the distinction
    # between an unexecuted proposal and an actual tap changed in review.
    src = SOURCE/'parts'/f'{BLOCKS.index(block):04}.json.gz'
    if src.exists():
        doc = data.read(src, SOURCE_ID)
        check(data.tuples(doc['task']) == block, '原始回执错位')
        return doc['rows']
    return [play(t, prior) for t, prior in zip(tasks(block), archive(block), strict=True)]


def verify(t, doc, prior):
    d = deal(t)
    v = w.Public(*data.tuples(doc['view']))
    start = fit.first(v)
    check(data.tuples(doc['task']) == t and data.tuples(doc['wave']) == d and v.seen == d.red
          and not v.units and not v.towers and v.hand == d.blue[:4] and v.next_card == d.blue[4]
          and start == data.tuples(doc['start']) and len(start) == 1 and not v.played
          and len(doc['alone']) == 2 and not any(s['loss'] for s in doc['alone']), '单波未守住')
    if prior:
        list(old.verify(t, prior, None))
        for name in ('wave', 'view', 'start', 'alone'):
            check(prior[name] == doc[name], '单波基线改变')
    for j, (wave, r) in enumerate(zip(attacks(t, d), doc['rows'], strict=True)):
        view = w.Public(*data.tuples(r['view']))
        p, q = data.tuples(r['move']), data.tuples(r['old'])
        check(data.tuples(r['wave']) == wave and view.seen == wave.red and view.played == start
              and view.tick == wave.red[-1][0]+w.DELAY and not view.units and not view.towers
              and len(r['pair']) == len(r['prev']) == 2 and start[0][0] < wave.red[-1][0],
              '敌方脚本、先手或换边缺失')
        rejected = False
        if prior:
            a = prior['rows'][j]
            check(a['view'] == r['view'] and a['move'] == r['old'] and a['pair'] == r['prev']
                  and a['wave'] == r['wave'] and r['evidence'] is None, '旧回执改变')
        else:
            base, initial, probes = r['evidence']
            base = data.tuples(base)
            seq = iter(initial)
            check(base == fit.prev.old.decide(view, lambda m: next(seq)) and not list(seq),
                  '第一轮推演无法复现')
            rejected = not fit.prev.old.allowed(view, base)
            seq = iter(probes)
            check(q == fit.prev.choose(view, base, lambda m: next(seq)) and not list(seq),
                  '旧策略推演未复现')
            if rejected:
                # Reject a simulator-only early draw as a playable plan.
                # Both real strategies must have used a different legal line.
                check(base not in (q, p) and any(k == view.next_card and t < base[0][0]+20
                      for t, k, _, _ in base), '旧推演的提前回手进入了执行方案')
                pair = w.pair(wave, start)
                check(nxt.public(pair) == view and fit.defend(view) == p
                      and nxt.resolve(pair, q) == r['prev'] and nxt.resolve(pair, p) == r['pair'],
                      '回手边界样本的实打结果不同')
        evidence = iter(r['forecasts'])
        predicted = {}

        def probe(plan):
            hp = next(evidence)
            predicted[plan] = hp
            return hp

        check(p == fit.choose(view, q, probe) and not list(evidence)
              and all(fit.prev.old.allowed(view, m) for m in (p, q)), '选招或实际支付不符')
        before = [a['loss'] for a in r['prev']]
        loss = [a['loss'] for a in r['pair']]
        if p == q:
            check(r['pair'] == r['prev'], '同招异分')
        else:
            check(nxt.identify(view.seen[-1])[0] == 'barrel', '改变了偏桶动作')
        err = bool(predicted) and (predicted[q] != before or predicted[p] != loss)
        stats = Counter(groups=1, before=int(not any(before)), zero=int(not any(loss)),
                        old_loss=sum(before), loss=sum(loss), old_cost=nxt.cost(start+q), cost=nxt.cost(start+p),
                        old_gain=sum(a['gain'] for a in r['prev']), gain=sum(a['gain'] for a in r['pair']),
                        worse=sum(a > b for a, b in zip(loss, before, strict=True)),
                        better=sum(a < b for a, b in zip(loss, before, strict=True)),
                        changed=int(q != p), dropped=int(not any(before) and any(loss)),
                        gained=int(any(before) and not any(loss)), fresh_pair=int(not prior or p != q),
                        probes=len(r['forecasts']), forecast_error=int(err), early_proposal=int(rejected))
        yield j, wave, stats, loss, before, view, p


def run(jobs=4):
    tag = stamp()
    data.read(old.OUT/'verified.json', old_tag())
    check(not set(ORDERS).intersection(old.deal(t).blue for t in old.TASKS), '新牌序与回归重叠')
    old_dt = {w0.red[-1][0]-t[3] for t in old.TASKS for w0 in old.attacks(t, old.deal(t))}
    old_dt.update(z for window in fit.prev.old.old.WINDOWS for z in window)
    check(not set(DELAYS).intersection(old_dt | set(fit.fit.TIMES)), '出桶时机已见')
    counts, seeds, misses, changes, rejected = defaultdict(Counter), set(), [], [], []
    for block, docs in nxt.blocks(OUT/'parts', BLOCKS, tag, sample, jobs):
        for t, doc, prior in zip(tasks(block), docs, archive(block), strict=True):
            group = 'recheck' if prior else 'fresh'
            for j, wave, stats, loss, before, v, p in verify(t, doc, prior):
                check(wave.seed not in seeds and wave.seed not in (fit.BASE, fit.prev.old.BASE), '种子重复')
                seeds.add(wave.seed)
                k = ('same', 'other', 'offset-same', 'offset-other')[j%4]
                hand = 'held-log' if L in v.hand else 'next-log' if L == v.next_card else 'no-log'
                for scope in ('all', group, 'set/'+NAMES[t[0]], f'{group}/mana{t[4]}', f'{group}/{k}',
                              f'{group}/{hand}', f'{group}/lane{t[1]}', f'{group}/delay{wave.red[-1][0]-t[3]}'):
                    counts[scope].update(stats)
                entry = dict(seed=wave.seed, task=t, j=j, loss=loss, before=before, hand=hand, plan=p)
                if any(loss):
                    misses.append(entry)
                if stats['changed']:
                    changes.append(entry)
                if stats['early_proposal']:
                    rejected.append(dict(entry, skipped=doc['rows'][j]['evidence'][0]))
    check(len(seeds) == 9216+len(EXTRA)*len(DELAYS)*4, '缺组')
    for scope in ('recheck', 'fresh', 'all'):
        print(scope, dict(counts[scope]), flush=True)
    data.write(OUT/'verified.json', dict(id=tag, policy=fit.stamp(), scores=counts,
               misses=misses, changes=changes, rejected_proposals=rejected))


if __name__ == '__main__':
    run()
