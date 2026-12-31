"""Check 0–10 ticks of response delay without saving frames or changing the base search."""
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, as_completed
import argparse
import gzip
import hashlib
import json
import os
import random
from functools import lru_cache
from pathlib import Path

from . import engine as e
from .check import PATH, recipes
from .refine import legal, low_cost, mutate, spots, try_plan
from .replay import trace, validate
from .search import dump


INDEX = e.OUT / 'windows.json.gz'
DELAYS = range(11)


def sweep(cases, plan, ceiling=None):
    """Sample every tick, including the interior. Reject a poor alternative early."""
    losses = [None] * len(DELAYS)
    order = DELAYS if ceiling is None else (10, 0, 5, 2, 8, 1, 3, 4, 6, 7, 9)
    for delay in order:
        shifted = [[t + delay, c, x, y] for t, c, x, y in plan]
        try:
            validate(shifted, cases[0].hand)
        except ValueError:
            if ceiling is not None:
                return None
            continue
        pair = []
        for seat, case in enumerate(cases):
            result = try_plan(case, shifted)
            if not result or result[4]:
                break
            if ceiling is not None and result[0] > ceiling[seat]:
                return None
            pair.append(result[0])
        if len(pair) == 2:
            losses[delay] = pair
        elif ceiling is not None:
            return None
    return losses


def alternatives(case, original, neighbours):
    """Prefer adjusting one timing, then one position, before changing the cards."""
    p = tuple(map(tuple, original))
    for dt in (-1, -2, -4, -6, -8, -10, 2, 4, 6, 8, 10, 15, 20):
        for i, (t, c, x, y) in enumerate(p):
            yield p[:i] + ((t + dt, c, x, y),) + p[i + 1:]
        yield tuple((t + dt, c, x, y) for t, c, x, y in p)
    for dx, dy in ((0, -1), (0, 1), (1, 0), (-1, 0), (1, -1), (-1, -1),
                   (1, 1), (-1, 1), (0, -2), (0, 2), (-2, 0), (2, 0)):
        for i, (t, c, x, y) in enumerate(p):
            yield p[:i] + ((t, c, x + dx, y + dy),) + p[i + 1:]
    for lane, other in neighbours:
        flip = (lane == 14) != (case.lane == 14)
        yield tuple((t, c, 17 - x if flip else x, y) for t, c, x, y in other)
    yield from low_cost(case, p)
    yield from case.plans()
    # A bridge pull or split defence may need a different tile *and* timing.
    targets = spots(case)
    for i, (t, c, x, y) in enumerate(p):
        if c == 0:
            continue
        lo = p[i-1][0] + 20 if i else 10
        hi = p[i+1][0] - 20 if i + 1 < len(p) else t + 60
        cells = [(x, y + dy) for dy in (0, -3, 3, -2, 2, -1, 1)] + targets[c]
        for tick in (lo, t, t - 10, t + 10, 20, 30, 40, 50, 60, 70):
            if lo <= tick <= hi:
                for u, v in cells:
                    yield p[:i] + ((tick, c, u, v),) + p[i + 1:]
    yield from case.refinements([p])
    rng = random.Random(f'{e.SEED}:{case.key}:{case.form}:{case.lane}:{case.hand}:delay')
    for _ in range(1800):
        other = mutate(case, p, targets, rng)
        if legal(case, other):
            yield other


def review(cases, row, neighbours):
    left, right = cases
    if left.deal != right.deal or (left.seat, right.seat) != (0, 1):
        raise ValueError('换边牌序不一致')
    original = row['p']
    cap = [s[0] for s in row['r']]
    losses = sweep(cases, original)
    if losses[0] != cap:
        raise ValueError(('初始塔损与对局库不一致', left.key, left.lane, left.hand))
    item = dict(loss=losses)
    if all(pair and all(a <= b for a, b in zip(pair, cap)) for pair in losses):
        return item
    seen = {tuple(map(tuple, original))}
    paid = {1: [], 2: []}
    for plan in alternatives(left, original, neighbours):
        if not plan or plan in seen:
            continue
        seen.add(plan)
        extra = sum(e.COSTS[c] for _, c, _, _ in plan) - row['r'][0][2]
        if extra > 0:
            if extra in paid:
                paid[extra].append(plan)
            continue
        safe = sweep(cases, plan, cap)
        if safe is not None:
            item.update(plan=list(map(list, plan)), safe=safe)
            return item
    # Only offer a more expensive comparison after testing all no-premium lines.
    for extra, plans in paid.items():
        for plan in plans:
            safe = sweep(cases, plan, cap)
            if safe is not None:
                item.update(plan=list(map(list, plan)), safe=safe, extra=extra)
                return item
    return item


def group(variant, rows):
    key, form = variant.split(':')
    n = len(e.HANDS)
    neighbours = [(e.LANES[i // n], row[k]) for i, row in enumerate(rows)
                  for k in ('p', 'a') if row.get(k)]
    checks = []
    for i, row in enumerate(rows):
        if not row['p']:
            checks.append(None)
            continue
        line, hand = divmod(i, n)
        cases = [e.Case(key, form, e.LANES[line], hand, seat) for seat in (0, 1)]
        checks.append(review(cases, row, neighbours))
    return share_defences(variant, rows, checks)


@lru_cache(maxsize=1)
def defences():
    # Candidate taps from reviewing difficult waves. No stored scores or hand overrides.
    data = json.loads(Path(__file__).with_name('defences.json').read_bytes())
    return {variant: [tuple((t, e.S.ORDER.index(card), x, y) for t, card, x, y in plan)
                      for plan in plans] for variant, plans in data.items()}


def share_defences(variant, rows, checks):
    """Retry successful alternatives after *all* hands have finished their first pass."""
    n = len(e.HANDS)
    offers = [(e.LANES[j // n], item['plan']) for j, item in enumerate(checks)
              if item and item.get('plan')]
    # The extra examples use left-side coordinates, including the opposite tower.
    offers.extend((3, plan) for plan in defences().get(variant, []))
    updated = list(checks)
    for i, (row, item) in enumerate(zip(rows, checks, strict=True)):
        if not item or ('plan' in item and not item.get('extra')):
            continue
        cap = [s[0] for s in row['r']]
        if not any(pair and any(a > b for a, b in zip(pair, cap)) for pair in item['loss']):
            continue
        lane, hand = e.LANES[i // n], i % n
        cases = [e.Case(*variant.split(':'), lane, hand, seat) for seat in (0, 1)]
        if cases[0].deal != cases[1].deal:
            raise ValueError('换边牌序不一致')
        options = {}
        for source, plan in offers:
            flip = (source == 14) != (lane == 14)
            moves = tuple((t, c, 17-x if flip else x, y) for t, c, x, y in plan)
            extra = sum(e.COSTS[c] for _, c, _, _ in moves) - row['r'][0][2]
            if extra < item.get('extra', 3) and legal(cases[0], moves):
                options[moves] = extra
        for moves in sorted(options, key=options.get):
            safe = sweep(cases, moves, cap)
            if safe is not None:
                found = dict(loss=item['loss'], plan=list(map(list, moves)), safe=safe)
                if options[moves] > 0:
                    found['extra'] = options[moves]
                elif item.get('extra'):
                    # A more expensive defence may leave a stronger counterpush.
                    found['paid'] = {k: item[k] for k in ('extra', 'plan', 'safe')}
                updated[i] = found
                break
    return updated


def summary(groups):
    counts = Counter()
    for checks in groups.values():
        for item in checks:
            if not item:
                continue
            losses = item['loss']
            cap = losses[0]
            bad = [bool(pair and any(a > b for a, b in zip(pair, cap))) for pair in losses]
            counts['responses'] += 1
            counts['unavailable'] += losses.count(None)
            counts['sensitive'] += any(bad)
            counts['at_half'] += bad[-1]
            counts['interior_only'] += any(bad) and not bad[-1]
            counts['also_paid'] += 'paid' in item
            if item.get('extra'):
                counts['extra_' + str(item['extra'])] += 1
            elif 'plan' in item:
                counts['recovered'] += 1
                counts['recovered_at_half'] += bad[-1]
                counts['recovered_zero'] += not any(cap)
    return counts


def read_index(digest, path=INDEX):
    if not path.is_file():
        return {}
    book = json.loads(gzip.decompress(path.read_bytes()))
    return book['rows'] if book['sha256'] == digest else {}


def verify_group(variant, rows, checks):
    """Rebuild both seats from scratch. Check every indexed result and expand new lines."""
    key, form = variant.split(':')
    counts = Counter()
    full = os.getenv('HOG_ALL_TRACES') == '1'
    for i, (row, item) in enumerate(zip(rows, checks, strict=True)):
        if not row['p'] and item is None:
            continue
        if not row['p'] or not item:
            raise ValueError((variant, i, '缺少出牌或延时记录'))
        line, hand = divmod(i, len(e.HANDS))
        cases = [e.Case(key, form, e.LANES[line], hand, seat) for seat in (0, 1)]
        if cases[0].deal != cases[1].deal:
            raise ValueError((variant, i, '换边牌序不同'))
        lines = [('loss', row['p'], item['loss'], 0)]
        if 'plan' in item or 'safe' in item:
            lines.append(('safe', item['plan'], item['safe'], item.get('extra', 0)))
        if 'paid' in item:
            paid = item['paid']
            if item.get('extra') or 'plan' not in item or paid.get('extra') not in (1, 2):
                raise ValueError((variant, i, '加费对照缺少对应的不加费方案或费用错误'))
            lines.append(('paid', paid['plan'], paid['safe'], paid['extra']))
        for label, plan, losses, extra in lines:
            cost = sum(e.COSTS[c] for _, c, _, _ in plan)
            if not plan or extra not in (0, 1, 2) or max(0, cost - row['r'][0][2]) != extra:
                raise ValueError((variant, i, '费用或出牌错误'))
            for lag, pair in zip(DELAYS, losses, strict=True):
                shifted = [[t + lag, c, x, y] for t, c, x, y in plan]
                validate(shifted, hand)
                for case in cases:
                    result = case.run(shifted)
                    cap = row['r'][case.seat][0]
                    if (result[4] or not pair or result[0] != pair[case.seat]
                            or (label != 'loss' and result[0] > cap)
                            or (label == 'loss' and lag == 0 and result[0] != cap)):
                        raise ValueError((variant, i, label, case.seat, lag, '塔损或结算不符'))
                    counts['runs'] += 1
                    if full or label != 'loss' or lag == 5:
                        trace(case, shifted, result)
                        counts['traces'] += 1
    return counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--verify', action='store_true', help='重新推演索引中每个时刻的两个席位')
    args = parser.parse_args()
    digest = hashlib.sha256(PATH.read_bytes()).hexdigest()
    doc = recipes()
    groups = {}
    with ProcessPoolExecutor(max_workers=int(os.getenv('HOG_JOBS', 6))) as pool:
        if args.verify:
            groups = read_index(digest)
            if groups.keys() != doc['rows'].keys():
                raise RuntimeError('延时表与解法库不匹配，请先运行 python -m tools.hog_lab.windows')
            total = Counter()
            jobs = [pool.submit(verify_group, v, rows, groups[v]) for v, rows in doc['rows'].items()]
            for i, future in enumerate(as_completed(jobs), 1):
                total.update(future.result())
                if i % 20 == 0:
                    print(i, total, flush=True)
            print('Verified', total, summary(groups), INDEX.stat().st_size, 'bytes')
            return
        jobs = {pool.submit(group, v, rows): v for v, rows in doc['rows'].items()}
        for future in as_completed(jobs):
            groups[jobs[future]] = future.result()
            if len(groups) % 20 == 0:
                print(len(groups), summary(groups), flush=True)
    if hashlib.sha256(PATH.read_bytes()).hexdigest() != digest:
        raise RuntimeError('搜索期间解法库有变动，请重新运行')
    counts = summary(groups)
    dump(dict(sha256=digest, summary=counts, rows=groups), INDEX)
    print(counts, INDEX.stat().st_size, 'bytes')


if __name__ == '__main__':
    main()
