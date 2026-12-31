"""Compare an expanded PC timing search to the original PC policy."""
import argparse
from concurrent.futures import ProcessPoolExecutor
from itertools import permutations
import json
from pathlib import Path
import random

from . import data, offline_collect as pc, offline_exam as exam, offline_options as op
from . import offline_policy as policy, offline_review as review, offline_timing as timing, waves as w
from .offline_review import check


def unpack(tree, sixth, seventh):
    result = ()
    for k in (sixth, seventh, None):
        prefix, children = tree
        result += data.tuples(prefix)
        if not children:
            return result
        tree = children[str(k)]
    raise ValueError('读取超过第七张')


def improve(base, rows, hand, draw, losses):
    """Averaging across hidden draws cannot offset a regression on one seat."""
    old = base[2]
    unknown = sorted(policy.CARDS-set(hand)-{draw})
    original = {}
    for pair in permutations(unknown, 2):
        p = unpack(old, *pair)
        original[pair] = p, losses[p]
    if all(policy.score(r)[:3] <= (0, 0, 1) for r in original.values()):
        return base
    proposals = policy.fit_opening(rows, hand, draw)
    safe = [p for p in proposals if all(policy.safe(p[k], r) for k, r in original.items())]
    best = min([original]+safe, key=policy.branch_score)
    if policy.branch_score(best)[:4] >= policy.branch_score(original)[:4]:
        return base
    return [*base[:2], policy.compress(best)]


def train(root):
    """Only training measurements and the old checkpoint are used here."""
    before = data.read(root/'policy.json')
    check(before['source'] == data.sha(root/'labels.json'), '旧模型与旧标签不符')
    model = before['model']
    original = data.read(root/'labels.json')['labels']
    extra = data.read(root/'timing/labels.json',
                      data.signature(Path(timing.__file__), Path(pc.__file__), Path(op.__file__)))['labels']
    for topic, lanes in extra.items():
        for right, additions in enumerate(lanes):
            rows = data.tuples(original[topic][right]+additions)
            losses = dict(rows)
            check(len(losses) == len(rows), '重复计入动作')
            table = model[topic][right]
            changes = 0
            for hand in w.HANDS:
                for draw in sorted(policy.CARDS-set(hand)):
                    key = policy.opening_key(hand, draw)
                    current = table[key]
                    table[key] = improve(current, rows, hand, draw, losses)
                    changes += int(table[key] is not current)
            print('timing', topic, right, 'changed', changes, flush=True)
    result = dict(source=[data.sha(root/'policy.json'), data.sha(root/'timing/labels.json')], model=model)
    file = root/'timing/policy.json'
    if file.exists():
        check(data.read(file) == json.loads(json.dumps(result)), '冻结策略不可复现')
    else:
        data.write(file, result)
    print('frozen timing', data.sha(file), flush=True)


def fresh_deal(wave):
    """A new seed and fresh hand order for the same visible cards and tail."""
    head = list(wave.blue[:4])
    seed = wave.seed + 2000000
    # Use the same shuffle for all six hidden continuations and both lanes.
    random.Random(seed//100).shuffle(head)
    if tuple(head) == wave.blue[:4]:
        head.reverse()
    return wave._replace(seed=seed, blue=tuple(head)+wave.blue[4:])


def compare(task):
    topic, index, right, models, selected = task
    results = []
    for wave in exam.deals(topic, index, right):
        if policy.opening_key(wave.blue[:4], wave.blue[4]) not in selected:
            continue
        for deal in (wave, fresh_deal(wave)):
            pairs = []
            for case in w.pair(deal, ()):
                pairs.append([exam.execute(case, policy.respond({topic:m}, case.public))
                              for m in models])
            entries = []
            for a, b in zip(*pairs, strict=True):
                check(all(a[k] == b[k] for k in ('plan','views','cost')), '两席选招不同')
                entries.append(dict(a, loss=[a['loss'],b['loss']]))
            results.append(dict(wave=deal, results=entries))
    return dict(topic=topic, index=index, right=right, rows=results)


def choices(models, topic):
    return {k for lane in (0,1) for k, old in models[0][topic][lane].items()
            if old != models[1][topic][lane][k]}


def run(root, jobs):
    folder = root/'timing'
    files = [root/'policy.json', folder/'policy.json']
    models = [data.read(f)['model'] for f in files]
    signature = data.signature(Path(__file__), Path(exam.__file__), Path(pc.__file__),
                               Path(policy.__file__), *files)
    chosen = {topic:choices(models, topic) for topic in op.TOPICS}
    todo = []
    for topic, selected in chosen.items():
        for i, hand in enumerate(w.HANDS):
            if not any(k[:4] == ''.join(map(str,hand)) for k in selected):
                continue
            for right in pc.SIDES:
                if not exam.filename(folder,topic,i,right).exists():
                    todo.append((topic,i,right,[m[topic] for m in models],selected))
    print('fixed openings per topic', {k:len(v) for k,v in chosen.items()}, flush=True)
    if todo:
        with ProcessPoolExecutor(jobs) as pool:
            for n, doc in enumerate(pool.map(compare, todo), 1):
                path = exam.filename(folder,doc['topic'],doc['index'],doc['right'])
                data.write(path, dict(doc, id=signature))
                if n % 10 == 0:
                    print('paired', doc['topic'], n, '/', len(todo), flush=True)
    return models, chosen, signature


def report(root, models, chosen, signature):
    folder = root/'timing'
    result = dict(policy=data.sha(folder/'policy.json'), topics={})
    historical, unseen = [], []
    for topic in op.TOPICS:
        original, _ = review.audit(root, topic, models[0])
        source = {r['wave'][0]:r for r in original}
        updated, fresh = {}, []
        for i, hand in enumerate(w.HANDS):
            for right in pc.SIDES:
                expected = [wave for wave in exam.deals(topic, i, right)
                            if policy.opening_key(hand, wave.blue[4]) in chosen[topic]]
                if not expected:
                    continue
                doc = data.read(exam.filename(folder,topic,i,right), signature)
                check((doc['topic'], doc['index'], doc['right'])==(topic,i,right), '批次不符')
                expected = [d for wave in expected for d in (wave, fresh_deal(wave))]
                for wave, row in zip(expected, doc['rows'], strict=True):
                    check(data.tuples(row['wave'])==wave, '起手或牌序变化')
                    old, new = row['results']
                    for model, entry in zip(models, (old,new), strict=True):
                        review.check_result(model, wave, 7, entry)
                    if wave.seed in source:
                        check(old == source[wave.seed]['results'][2], '原策略结算不可复现')
                        updated[wave.seed] = new
                    else:
                        fresh.append(row)
        check(len(updated)==len(fresh)==len(chosen[topic])*12, '未覆盖全部翻牌和左右路')
        rows = []
        for seed, row in source.items():
            old = row['results'][2]
            row['results'] = [old, updated.get(seed,old)]
            rows.append(row)
        result['topics'][topic] = dict(paired=summary(rows), fresh=summary(fresh),
                                      reused=len(rows)-len(updated))
        print(topic, result['topics'][topic], flush=True)
        historical.extend(rows)
        unseen.extend(fresh)
    check(len({r['wave'][0] for r in historical+unseen}) == len(historical)+len(unseen),
          '重复计算同一组')
    result.update(paired=summary(historical), fresh=summary(unseen))
    print('all',result['paired'],result['fresh'],flush=True)
    data.write(folder/'verified.json', result)


def summary(rows):
    def metrics(index):
        results = [r['results'][index] for r in rows]
        return dict(passed=sum(not max(r['loss']) for r in results),
                    loss=sum(sum(r['loss']) for r in results),
                    cost=sum(r['cost'] for r in results))
    pairs = [r['results'] for r in rows]
    return dict(pairs=len(rows), old=metrics(0), new=metrics(1),
                better=sum(sum(a['loss'])>sum(b['loss']) for a,b in pairs),
                worse_seats=sum(y>x for a,b in pairs for x,y in zip(a['loss'],b['loss'],strict=True)),
                regressed=[r['wave'][0] for r in rows if not max(r['results'][0]['loss'])
                           and max(r['results'][1]['loss'])])


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, default=pc.OUT)
    parser.add_argument('--jobs', type=int, default=4)
    args = parser.parse_args()
    train(args.out)
    report(args.out, *run(args.out, args.jobs))
