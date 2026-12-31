"""Isolate the four held cards, visible draw and hidden queue in a single defence."""
import argparse
from collections import Counter
from pathlib import Path

from . import audit, data, evaluate, policy, rank, waves as w


def swap(wave, i, j):
    blue = list(wave.blue)
    blue[i], blue[j] = blue[j], blue[i]
    return wave._replace(blue=tuple(blue))


def deals(variant):
    """Select on deal alone, before measuring either response.

    Keep the original fifth card if possible. Otherwise put a different card
    fifth in both preparations before exchanging it with one starting card.
    """
    items = evaluate.held_out(variant)
    held = {frozenset(s.blue[:4]) for s in items}
    pairs = {}
    for j in range(4,8):
        for wave in items:
            if wave.seed in pairs:
                continue
            a = swap(wave,4,j)
            for i in range(4):
                b = swap(a,i,4)
                if frozenset(b.blue[:4]) in held:
                    pairs[wave.seed] = (a,b)
                    break
            if len(pairs)==2:
                return list(pairs.values())
    raise ValueError(('缺少两组可以互换下一张的留出起手', variant))


def solve(wave, net, budget):
    cases = w.pair(wave, ())
    choice = policy.respond(cases, net, budget)
    hidden = wave._replace(blue=wave.blue[:5]+wave.blue[5:][::-1])
    unseen = w.pair(hidden, ())
    if (any(a.public != b.public for a,b in zip(cases, unseen)) or
            choice != policy.respond(unseen, net, budget)):
        raise ValueError(('未显示的轮转影响了当前决策', wave.seed))
    pair = tuple(audit.replay(wave, choice.plan, seat, isolated=True) for seat in (0,1))
    if any(a[:9] != b[:9] or a.defenders != b.defenders for a,b in zip(choice.results,pair)):
        raise ValueError(('换牌后的重放与选择不一致', wave.seed))
    return dict(wave=wave, plan=choice.plan, pair=pair)


def compare(a,b,net,budget):
    if not any(swap(a,i,4)==b for i in range(4)):
        raise ValueError('只允许一张起手和下一张互换')
    return dict(original=solve(a,net,budget), swapped=solve(b,net,budget))


def shard(job):
    tag, path, items, checkpoint, budget = job
    if path.exists():
        rows = data.read(path,tag)['rows']
    else:
        net = evaluate.model(checkpoint)
        rows = [compare(a,b,net,budget) for a,b in items]
        data.write(path,dict(id=tag,rows=rows))
    totals = Counter()
    for row, waves in zip(rows, items, strict=True):
        plans, scores = [], []
        for name, wave in zip(('original','swapped'), waves):
            line = row[name]
            if data.tuples(line['wave']) != wave:
                raise ValueError('对照起手、费用或进攻不一致')
            plan = data.tuples(line['plan'])
            plans.append(plan)
            outcome = tuple(w.Outcome(*s) for s in line['pair'])
            scores.append(w.score(outcome))
            totals['hands'] += 1
            totals['uses_draw'] += any(m[1]==wave.blue[4] for m in plan)
            totals['zero'] += all(r.loss==0 for r in outcome)
            totals['all_three'] += all(not r.loss and r.healthy and r.counter for r in outcome)
        totals['pairs'] += 1
        totals['changed'] += plans[0]!=plans[1]
        totals['changed_cards'] += [m[1] for m in plans[0]]!=[m[1] for m in plans[1]]
        totals['changed_loss'] += scores[0][:2]!=scores[1][:2]
        totals['zero_only_one'] += (scores[0][0]==0)!=(scores[1][0]==0)
    return totals


def jobs(out, budget):
    model = out/'single.npz'
    tag = data.signature(model,Path(__file__),*(Path(m.__file__) for m in
                         (policy,rank,evaluate,audit)))+'-'+str(budget)
    for variant in w.e.VARIANTS:
        yield tag,out/'hands'/('-'.join(variant)+'.json.gz'),deals(variant),model,budget


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out',type=Path,default=w.OUT)
    parser.add_argument('--jobs',type=int,default=4)
    parser.add_argument('--budget',type=int,default=8)
    args = parser.parse_args()
    work = list(jobs(args.out,args.budget))
    totals = data.produce(work,args.jobs,args.out/'hands-progress.json',shard)
    data.write(args.out/'hands.json',dict(id=work[0][0],checks=totals))
