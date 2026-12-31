"""Post-evaluation diagnostics. Never feed these searches into fitting or selection."""
import argparse
from collections import Counter
from pathlib import Path

from . import audit, data, evaluate, policy, search, transition, waves as w


def check(row):
    wave = w.Wave(*data.tuples(row['wave']))
    plan = data.tuples(row['plans']['trained'])
    original = tuple(w.Outcome(*o) for o in row['pair']['trained'])
    loss = [r.loss for r in original]
    wider = reply = None
    if any(loss):
        # All earlier plays are immutable, including their exact timing and placement.
        start = wave.red[-1][0] + w.DELAY
        prior = tuple(m for m in plan if m[0] < start)
        cases = w.pair(wave, prior)
        options = search.options(cases[0].public)
        if len(wave.red) > 1 and 'first' not in row['pair']:
            options = policy.followups(cases[0].public, options, plan[len(prior):])
        rows = search.explore(cases, len(options), lambda p, menu: options)
        moves, pair = min(rows, key=lambda item: w.score(item[1]))
        if w.score(pair)[:2] > w.score(original)[:2]:
            raise ValueError('扩搜没有包含原有出牌')
        selected = prior + moves
        actual = tuple(audit.replay(wave, selected, seat) for seat in (0, 1))
        if any(a[:3] != b[:3] for a, b in zip(actual, pair)):
            raise ValueError('补搜的出牌无法重现')
        wider = dict(plan=selected, count=len(rows), loss=[r.loss for r in actual], pair=actual)
    push = row['push']
    if push and push['accept']:
        reply = transition.challenge(wave, plan, push)
    return dict(seed=wave.seed, loss=loss, wider=wider, reply=reply,
                supported=bool(push and push['accept']))


def shard(job):
    tag, dest, origin, src, items = job
    digest = data.sha(src)
    if dest.exists():
        doc = data.read(dest, tag)
        if doc['source'] != digest:
            raise ValueError('基础评测已变更')
        rows = doc['rows']
    else:
        rows = [check(r) for r in data.read(src, origin)['rows']]
        data.write(dest, dict(id=tag, source=digest, rows=rows))
    if [r['seed'] for r in rows] != [s.seed for s in items]:
        raise ValueError('复盘起手与预定评测不一致')
    counts = Counter()
    for row in rows:
        counts['pairs'] += 1
        counts['supported'] += row['supported']
        if row['wider']:
            old = row['loss']
            new = row['wider']['loss']
            counts['expanded'] += 1
            counts['plans'] += row['wider']['count']
            counts['recovered'] += not any(new)
            counts['less_damage'] += (max(new), sum(new)) < (max(old), sum(old))
        if row['reply']:
            counts['challenged'] += 1
            counts['safe'] += row['reply']['safe']
            counts['extra_damage'] += sum(b[1]-a[1] for a, b in zip(
                row['reply']['hold'], row['reply']['hog']))
    return counts


def tasks(out, stage, budget):
    version = data.signature(Path(__file__), Path(transition.__file__), Path(audit.__file__))
    for tag, path, items, *_ in evaluate.tasks(out, stage, budget):
        yield tag+'-'+version, out/f'review-{stage}'/path.name, tag, path, items


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, default=w.OUT)
    parser.add_argument('--stage', type=int, required=True, choices=(1, 2))
    parser.add_argument('--budget', type=int, default=8)
    parser.add_argument('--jobs', type=int, default=3)
    args = parser.parse_args()
    work = list(tasks(args.out, args.stage, args.budget))
    totals = data.produce(work, args.jobs, args.out/f'review-{args.stage}-progress.json', shard)
    data.write(args.out/f'stage-{args.stage}-review.json', dict(id=work[0][0], **totals))
