"""Rebuild the single-card opening and verify every subsequent training decision."""
import argparse
from collections import Counter
from pathlib import Path

from . import combos, data, policy, waves as w


def verify(wave, groups, net, first):
    """Stop each plan at the next reveal, before inspecting the next label."""
    if len(groups) != len(wave.red)-1:
        raise ValueError('组合训练决策缺失或重复')
    start = w.prefix(wave, 1)
    planned = policy.respond(w.pair(start, ()), net, first).plan
    prior = ()
    counts = Counter(waves=1)
    for n, group in enumerate(groups, 2):
        current = w.prefix(wave, n)
        tick = current.red[-1][0] + w.DELAY
        prior += tuple(m for m in planned if m[0] < tick)
        pending = tuple(m for m in planned if m[0] >= tick)
        p = data.public(group)
        if data.tuples(group['wave']) != current or p.seen != current.red or p.tick != tick:
            raise ValueError(('组合脚本或亮牌时刻不符', wave.seed, n))
        if p.played != prior:
            raise ValueError(('组合训练改动了已出牌的时间、位置或顺序', wave.seed, n))
        planned = data.tuples(group['actions'][group['best']][0])
        w.validate(p, planned)
        counts['decisions'] += 1
        counts['third'] += n == 3
        counts['has_prior'] += bool(prior)
        counts['changed'] += planned != pending
        counts['new_response'] += bool(planned and not pending)
        counts['replaced'] += bool(pending and planned and planned != pending)
        counts['cancelled'] += bool(pending and not planned)
    return counts


def shard(job):
    version, dest, task = job
    tag, src, items, _, first, checkpoint = task
    source = data.sha(src)
    if dest.exists():
        saved = data.read(dest, version)
        if source != saved['source']:
            raise ValueError('组合训练分片已改变')
        return Counter(saved['checks'])
    groups = data.read(src, tag)['groups']
    net = combos.parent(checkpoint)
    pos, counts = 0, Counter()
    for wave in items:
        end = pos + len(wave.red) - 1
        counts.update(verify(wave, groups[pos:end], net, first))
        pos = end
    if pos != len(groups):
        raise ValueError('多余的组合训练样本')
    data.write(dest, dict(id=version, source=source, checks=counts))
    return counts


def run(out, workers):
    spec = data.read(out/'combo-source.json')
    tasks = list(combos.jobs(out, spec['budget'], spec['first']))
    if spec['id'] != tasks[0][0] or spec['parent'] != data.sha(out/'single.npz'):
        raise ValueError('单牌模型与组合训练版本不符')
    version = spec['id']+'-'+data.sha(Path(__file__))
    ready = [(version, out/'chains'/job[1].name, job) for job in tasks if job[1].is_file()]
    if not ready:
        raise ValueError('还没有组合训练分片')
    counts = data.produce(ready, workers, out/'chains-progress.json', shard)
    if len(ready) == len(tasks):
        data.write(out/'chains.json', dict(id=version, checks=counts))
    print('Verified consecutive choices', len(ready), 'of', len(tasks), counts)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, default=w.OUT)
    parser.add_argument('--jobs', type=int, default=3)
    args = parser.parse_args()
    run(args.out, args.jobs)
