"""Fixed-lane CPU exam. Choose support using four held cards and a single preview."""
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from itertools import product
from pathlib import Path
import random

from . import data, offline_collect as pc, offline_options as op, offline_policy as policy
from . import offline_push as push, offline_push_fit as fit, waves as w
from .offline_options import H
from .offline_review import check

OUT = push.OUT
BASE = 1940200000


def choices(model, public, right):
    """The pressure lane is a caller's objective, never inferred from unseen plays."""
    if (public.played or public.tick != w.DELAY or public.ready != w.DELAY or
            type(right) is not bool or type(public.mana) is not int or not 0 <= public.mana <= 10000):
        return ()
    try:
        policy.opening_key(public.hand, public.next_card)
    except ValueError:
        return ()
    visible = set(public.hand) | {public.next_card}
    for i, cell in enumerate(push.CELLS):
        if public.seen != (push.cue(cell, right),):
            continue
        available = []
        for raw in model[i]:
            p = push.mirror(data.tuples(raw), right)
            if (p[0][1] not in public.hand or p[-1][1] != H or H not in visible or
                    len({a[1] for a in p}) != len(p) or len(p) not in (1, 2) or
                    any(b[0] <= a[0] for a, b in zip(p, p[1:]))):
                continue
            if policy.decision((p, {}), (), visible, public.tick, public.mana):
                available.append(p)
        return tuple(available)
    return ()


def deals(i, right, hand):
    seed = BASE + i*1000 + hand*10
    head = list(w.HANDS[hand])
    random.Random(seed).shuffle(head)
    for j, preview in enumerate(sorted(set(range(8)) - set(head))):
        tail = sorted(set(range(8)) - set(head) - {preview})
        random.Random(seed+j).shuffle(tail)
        yield w.Wave(seed+j+right*5, tuple(head+[preview]+tail), op.MANA, (push.cue(push.CELLS[i], right),))


def expected(wave, raw_plans, right):
    return next((push.mirror(data.tuples(p), right) for p in raw_plans
                 if p[0][1] in wave.blue[:4] and H in wave.blue[:5]), ())


def control(plan, wave, right):
    if H in wave.blue[:4]:
        return 'bare', plan[-1:]
    # Removing the first tap would strand the Hog in the preview. Spend the
    # same two elixir far from the attack, without changing the Hog tap.
    return 'cycle', ((plan[0][0], plan[0][1], 1 if right else 16, 2), plan[-1])


def run_hand(task):
    i, right, start, model = task
    rows = []
    for h in range(start, start+10):
        for wave in deals(i, right, h):
            view = w.Public(w.DELAY, w.DELAY, wave.blue[:4], wave.blue[4],
                            policy.RESPONSE_MANA, wave.red, (), (), ())
            plan = next(iter(choices(model, view, right)), ())
            row = dict(wave=wave, plan=plan)
            if plan:
                cases = w.pair(wave, ())
                check(all(c.public.hand == view.hand and choices(model, c.public, right)[0] == plan
                          for c in cases), '换边选招不同')
                row['pair'] = [fit.probe(c, plan, right) for c in cases]
                if len(plan) == 2:
                    tag, alt = control(plan, wave, right)
                    row[tag] = [fit.probe(c, alt, right) for c in cases]
            rows.append(row)
    return rows


def audit(out, jobs=5):
    file = out/'policy.json'
    model = data.read(file, data.signature(Path(fit.__file__), Path(push.__file__), out/'labels.json'))['model']
    stamp = data.signature(Path(__file__), *(Path(m.__file__) for m in (pc, op, policy, push, fit)), file)
    tasks = [(i, right, h, model) for i, right, h in product(range(len(push.CELLS)), pc.SIDES, range(0, 70, 10))]

    def path(t):
        return out/'paired'/f'{t[0]:02}-{int(t[1])}-{t[2]:02}.json.gz'

    todo = [t for t in tasks if not path(t).exists()]
    print('same lane', len(todo), 'remaining blocks', flush=True)
    if todo:
        with ProcessPoolExecutor(jobs) as pool:
            for n, (t, rows) in enumerate(zip(todo, pool.map(run_hand, todo), strict=True), 1):
                data.write(path(t), dict(id=stamp, rows=rows))
                if n % 50 == 0:
                    print(n, '/', len(todo), flush=True)
    counts = Counter()
    seen = set()
    failed = []
    per_cell = [Counter() for _ in push.CELLS]
    for task in tasks:
        i, right, start, _ = task
        rows = data.read(path(task), stamp)['rows']
        waves = (wave for h in range(start, start+10) for wave in deals(i, right, h))
        for wave, row in zip(waves, rows, strict=True):
            check(data.tuples(row['wave']) == wave and wave.seed not in seen, '缺测或重复计分')
            seen.add(wave.seed)
            p = expected(wave, model[i], right)
            check(data.tuples(row['plan']) == p, '手牌或下一张不符')
            c = per_cell[i]
            c['offered'] += 1
            if not p:
                check(set(row) == {'wave', 'plan'}, '未出招不得计分')
                c['skipped'] += 1
                continue
            c['played'] += 1
            c[w.ORDER[p[0][1]]] += 1
            c['preview'] += int(H == wave.blue[4])
            ok = (len(row['pair']) == 2 and all(r['hits'] and r['loss'] == 0 and
                  r['gain'] >= push.HIT*len(r['hits']) for r in row['pair']))
            if len(p) == 2:
                tag, _ = control(p, wave, right)
                c[tag+'_controls'] += 1
                ok &= len(row[tag]) == 2 and all(not r['hits'] and r['gain'] < q['gain']
                                                for r, q in zip(row[tag], row['pair'], strict=True))
            if ok:
                c['passed'] += 1
                c['assisted' if len(p) == 2 else 'naked'] += 1
            else:
                failed.append(wave.seed)
    for cell, c in zip(push.CELLS, per_cell, strict=True):
        check(c['offered'] == 560, '四卡起手或下一张不全')
        counts.update(c)
        if c['played']:
            print(cell, dict(c), flush=True)
    doc = dict(id=stamp, policy=data.sha(file), totals=counts, cells=list(zip(push.CELLS, per_cell)), failed=failed)
    data.write(out/'verified.json', doc)
    print('total', dict(counts), 'failed', len(failed), flush=True)
    return doc


if __name__ == '__main__':
    audit(OUT)
