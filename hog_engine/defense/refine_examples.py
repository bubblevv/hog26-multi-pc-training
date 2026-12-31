"""Review the chosen single-card deals. Never change fitting or held-out results."""
import argparse
from collections import Counter
from itertools import combinations
from pathlib import Path

from . import data, evaluate, examples, search, waves as w


def best_on_hand(cases, before, standard):
    """Keep the original deal. Include the complete menu and try omitting taps."""
    menu = dict.fromkeys([(), before, standard, *search.options(cases[0].public)])
    rows = {}

    def consider(plan):
        pair = search.try_pair(cases, plan)
        if pair is not None:
            rows[plan] = pair

    for plan in menu:
        consider(plan)
    if any(p not in rows for p in ((), before, standard)):
        raise ValueError('原示范、常规模型或留费无法在两席重放')
    key = lambda p: examples.priority(rows[p], rows[()], cases[0].wave.seed)
    winner = min(rows, key=key)
    for line in (before, standard, winner):
        for n in range(1, len(line)):
            for sub in combinations(line, n):
                if sub not in menu:
                    menu[sub] = None
                    consider(sub)
    winner = min(rows, key=key)
    return winner, rows[winner], len(rows)


def delays(cases, plan):
    """Report, without selecting on, each 50 ms delay through half a second."""
    if not plan:
        return []
    result = []
    for i in range(1, 11):
        shifted = tuple((t+i, c, x, y) for t,c,x,y in plan)
        pair = search.try_pair(cases, shifted)
        result.append([r.loss for r in pair] if pair else None)
    return result


def verify(original, current):
    old, new = original['row'], current['row']
    if (old['wave'] != new['wave'] or original['source'] != current['source']
            or old['plans']['standard'] != new['plans']['standard']):
        raise ValueError('复查时起手、来源或常规模型出牌变化')
    seed = old['wave'][0]
    def priority(row, name):
        return examples.priority(row['pair'][name], row['pair']['wait'], seed)
    if priority(new, 'trained') > min(priority(old,'trained'), priority(old,'standard')):
        raise ValueError('示范比原路线或常规模型得分低')
    late = current['detail']['delays']
    if (len(late) != (10 if new['plans']['trained'] else 0)
            or any(v is not None and len(v) != 2 for v in late)):
        raise ValueError('延时记录缺少时刻或席位')


def read_example(path, tag, original):
    entry = data.read(path, tag)
    row = entry['row']
    row['pair'] = {k:tuple(w.Outcome(*data.tuples(o)) for o in pair)
                   for k,pair in row['pair'].items()}
    verify(original, entry)
    return entry


def shard(job):
    tag, dest, original, checkpoint = job
    row = original['row']
    if not dest.is_file():
        wave = w.Wave(*data.tuples(row['wave']))
        cases = w.pair(wave, ())
        plan, pair, count = best_on_hand(cases, data.tuples(row['plans']['trained']),
                                         data.tuples(row['plans']['standard']))
        entry = examples.recipe(wave, plan, pair, original['source'], count, evaluate.model(checkpoint))
        entry['detail']['delays'] = delays(cases, plan)
        data.write(dest, dict(entry, id=tag))
    entry = read_example(dest, tag, original)
    chosen = entry['row']
    pair = chosen['pair']['trained']
    return Counter(forms=1, plans=chosen['turns'][0]['options'],
                   changed=int(chosen['plans']['trained'] != row['plans']['trained']),
                   cheaper=int(pair[0].cost < row['pair']['trained'][0].cost),
                   zero=int(all(not r.loss for r in pair)),
                   complete=int(all(not r.loss and r.healthy and r.counter for r in pair)))


def jobs(out):
    tag = data.signature(Path(__file__), out/'examples.json')
    for seed, entry in examples.load(out).items():
        yield tag, out/'refined-examples'/f'{seed}.json.gz', entry, out/'single.npz'


def load(out):
    if not (out/'refined-examples.json').is_file():
        return examples.load(out)
    work = list(jobs(out))
    manifest = data.read(out/'refined-examples.json', work[0][0])
    results = {}
    for tag, path, original, _ in work:
        if manifest['files'][path.name] != data.sha(path):
            raise ValueError('示范复查分片已变化')
        entry = read_example(path, tag, original)
        results[entry['row']['wave'][0]] = entry
    return results


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out',type=Path,default=w.OUT)
    parser.add_argument('--jobs',type=int,default=4)
    args = parser.parse_args()
    work = list(jobs(args.out))
    if len(work) != len(w.e.VARIANTS):
        parser.error('请先生成每种形态的示范')
    counts = data.produce(work,args.jobs,args.out/'refined-examples-progress.json',shard)
    data.write(args.out/'refined-examples.json',dict(id=work[0][0],counts=counts,
               files={path.name:data.sha(path) for _,path,*_ in work}))
