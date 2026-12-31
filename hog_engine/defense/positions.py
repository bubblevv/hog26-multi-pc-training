"""Move each attack to three other cells without changing the deal or random seed."""
import argparse
from collections import Counter
from pathlib import Path

from . import audit, data, evaluate, policy, rank, waves as w


def grid(variant):
    # Keep the mandatory setup for clone, collector and mirror aligned with the attack.
    test = evaluate.held_out(variant)
    return [(a, [a._replace(red=b.red) for b in test[:4] if b.red != a.red])
            for a in test[:2]]


def compare(anchor, others, net, budget):
    fixed = policy.respond(w.pair(anchor, ()), net, budget).plan
    rows = []
    for wave in others:
        if wave[:3] != anchor[:3]:
            raise ValueError('落点对照中起手、种子或费用变化')
        chosen = policy.respond(w.pair(wave, ()), net, budget)
        adapt = tuple(audit.replay(wave, chosen.plan, s, isolated=True) for s in (0, 1))
        if any(a[:3] != b[:3] for a, b in zip(adapt, chosen.results)):
            raise ValueError('变位后复算不一致')
        # The original line must actually be executed, even if it now misses the target.
        copied = adapt if chosen.plan == fixed else tuple(
            audit.replay(wave, fixed, s, isolated=True) for s in (0, 1))
        rows.append(dict(anchor=anchor.red, wave=wave, fixed=fixed, adapt=chosen.plan,
                         pair=dict(fixed=copied, adapt=adapt)))
    return rows


def shard(job):
    tag, dest, variant, path, budget = job
    if dest.exists():
        rows = data.read(dest, tag)['rows']
    else:
        net = evaluate.model(path)
        rows = [r for a, b in grid(variant) for r in compare(a, b, net, budget)]
        data.write(dest, dict(id=tag, rows=rows))
    if [data.tuples(r['wave']) for r in rows] != [s for _, group in grid(variant) for s in group]:
        raise ValueError('样本与预定变位不符')
    return Counter(pairs=len(rows), changed=sum(r['fixed'] != r['adapt'] for r in rows))


def tasks(out, budget):
    path = out/'single.npz'
    tag = data.signature(path, *(Path(m.__file__) for m in (audit, policy, rank, evaluate)),
                         Path(__file__)) + '-' + str(budget)
    for variant in w.e.VARIANTS:
        yield tag, out/'positions'/('-'.join(variant)+'.json.gz'), variant, path, budget


def report(jobs):
    rows = list(evaluate.results(jobs))
    pairs = [r['pair'] for r in rows]
    # The three relocations share a seed. Report counts, not an independent-trial interval.
    diff = [(w.score(p['adapt'])[:2], w.score(p['fixed'])[:2]) for p in pairs]
    return dict(id=jobs[0][0], openings=len({r['wave'][0] for r in rows}), n=len(rows),
                changed=sum(r['fixed'] != r['adapt'] for r in rows),
                safer=sum(a < b for a, b in diff), leakier=sum(a > b for a, b in diff),
                fixed=evaluate.metrics(pairs, 'fixed'), adapt=evaluate.metrics(pairs, 'adapt'))


def deployments():
    """Verify actual receipt coordinates, including automatic building displacement."""
    details = []
    for variant in w.e.VARIANTS:
        train = w.singles(variant,'train')
        test = evaluate.held_out(variant)
        if (len({frozenset(v.blue[:4]) for v in train+test})!=70 or
                len({v.red[-1][3:] for v in train})!=6 or len({v.red[-1][3:] for v in test})!=4):
            raise ValueError(('训练与评测起手或点按格重复',variant))
        points = []
        for wave in train[:6]+test[:4]:
            actual = []
            for case in w.pair(wave,()):
                x,y = case.actions[-1][-1][3:]
                actual.append((x, 32*w.e.TILE-y if case.seat else y))
            points.append(dict(tap=wave.red[-1][3:],actual=actual))
        if (len({p['tap'] for p in points})!=10 or
                any(len({p['actual'][i] for p in points})!=10 for i in (0,1))):
            raise ValueError(('引擎修正落点后与已有位置重复',variant))
        details.append(dict(key=variant[0],form=variant[1],points=points))
    return dict(id=data.signature(Path(__file__),Path(evaluate.__file__)),tile=w.e.TILE,details=details)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, default=w.OUT)
    parser.add_argument('--budget', type=int, default=8)
    parser.add_argument('--jobs', type=int, default=3)
    args = parser.parse_args()
    data.write(args.out/'verified-deployments.json.gz', deployments())
    jobs = list(tasks(args.out, args.budget))
    data.produce(jobs, args.jobs, args.out/'positions-progress.json', shard)
    results = report(jobs)
    data.write(args.out/'positions.json', results)
    print(results)
