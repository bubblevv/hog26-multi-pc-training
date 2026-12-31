"""Fit the next PC-only defense tree, checking all unchanged and new leaves."""
from concurrent.futures import ProcessPoolExecutor
from itertools import product
import json
from pathlib import Path
import random

from . import data, offline_collect as pc, offline_options as op, offline_policy as policy
from . import offline_exam as exam, offline_refit as prior, offline_repair as repair
from . import offline_review as review, offline_windows as win, waves as w
from .offline_review import check

OUT = win.OUT
OLD = repair.OUT
NEW_SEED = 1942000000


def fit(out):
    base = OLD/'policy.json'
    model = data.read(base)['model']
    labels = data.read(out/'labels.json')['labels']
    for topic, side in product(win.TOPICS, pc.SIDES):
        rows = win.old_rows(topic, side) + data.tuples(labels[topic][side])
        scores = dict(rows)
        check(len(scores) == len(rows), '新旧动作重复')
        changed = before = after = 0
        for key, entry in model[topic][side].items():
            hand = tuple(map(int, key[:4]))
            fifth = int(key[4])
            hidden = sorted(policy.CARDS-set(hand)-{fifth})
            old = repair.previous(entry[2], hidden, scores)
            new = repair.fit_branch(old, rows, hand, fifth)
            if new != old:
                entry[2] = policy.compress(new)
                changed += 1
            before += sum(bool(max(loss)) for _, loss in old.values())
            after += sum(bool(max(loss)) for _, loss in new.values())
            check(repair.previous(entry[2], hidden, scores) == new and
                  all(policy.safe(new[k], v) for k, v in old.items()), '隐藏分支或单席退步')
        print(topic, side, 'changes', changed, 'misses', before, after, flush=True)
    doc = dict(source=[data.sha(p) for p in (base, out/'labels.json')], model=model)
    dest = out/'policy.json'
    if dest.exists():
        check(data.read(dest) == json.loads(json.dumps(doc)), '不能覆盖已冻结的策略')
    else:
        data.write(dest, doc)


def deals(topic, i, side, chosen):
    for orig in exam.deals(topic, i, side):
        if policy.opening_key(orig.blue[:4], orig.blue[4]) in chosen:
            yield orig
            seed = NEW_SEED + orig.seed - exam.BASE
            head = list(orig.blue[:4])
            random.Random(seed//100).shuffle(head)
            if tuple(head) == orig.blue[:4]:
                head.reverse()
            yield orig._replace(seed=seed, blue=tuple(head)+orig.blue[4:])


def batch(task):
    topic, i, side, chosen, parts = task
    rows = []
    for deal in deals(topic, i, side, chosen):
        seats = [[exam.execute(c, policy.respond({topic:m}, c.public)) for m in parts]
                 for c in w.pair(deal, ())]
        results = []
        for a, b in zip(*seats, strict=True):
            check(all(a[k] == b[k] for k in ('plan', 'cost', 'views')), '两席选招不同')
            results.append(dict(a, loss=[a['loss'], b['loss']]))
        rows.append(dict(wave=deal, results=results))
    return rows


def audit(out, jobs=5):
    files = [OLD/'policy.json', out/'policy.json']
    report = data.read(OLD/'verified.json')
    check(report['models'][1] == data.sha(files[0]), '上轮策略不符')
    models = [data.read(f)['model'] for f in files]
    chosen = {topic:prior.choices(models, topic) for topic in op.TOPICS}
    stamp = data.signature(Path(__file__), *(Path(m.__file__) for m in (win, pc, op, policy, exam, repair)), *files)
    tasks = [(k, i, s, chosen[k], [m[k] for m in models])
             for k, i, s in product(op.TOPICS, range(70), pc.SIDES)
             if any(deals(k, i, s, chosen[k]))]

    def path(t):
        return exam.filename(out, *t[:3])

    todo = [t for t in tasks if not path(t).exists()]
    print('changed hands', {k:len(v) for k,v in chosen.items()}, 'pending', len(todo), flush=True)
    if todo:
        with ProcessPoolExecutor(jobs) as pool:
            for t, rows in zip(todo, pool.map(batch, todo), strict=True):
                data.write(path(t), dict(id=stamp, rows=rows))
    used = set()
    tested = {}
    for t in tasks:
        for wave, row in zip(deals(*t[:4]), data.read(path(t), stamp)['rows'], strict=True):
            check(data.tuples(row['wave']) == wave and wave.seed not in tested, '复测起手变化或重复')
            for model, entry in zip(models, row['results'], strict=True):
                review.check_result(model, wave, 7, entry)
            tested[wave.seed] = row
    result = dict(id=stamp, models=list(map(data.sha, files)), topics={})
    all_rows, fresh = [], []
    for k in op.TOPICS:
        paired = []
        extra = []
        for i, s in product(range(70), pc.SIDES):
            old = data.read(exam.filename(OLD,k,i,s), report['id'])['rows']
            stored = {r['wave'][0]:r for r in old}
            for wave in exam.deals(k,i,s):
                prev = stored[wave.seed]
                check(wave == data.tuples(prev['wave']) and wave.seed not in used, '前轮题目不符')
                used.add(wave.seed)
                entry = prev['results'][1]
                review.check_result(models[0], wave, 7, entry)
                if policy.opening_key(wave.blue[:4], wave.blue[4]) in chosen[k]:
                    r = tested.pop(wave.seed)
                    check(r['results'][0] == entry, '旧动作不能复现')
                    paired.append(r)
                    extra.append(tested.pop(NEW_SEED+wave.seed-exam.BASE))
                else:
                    review.check_result(models[1], wave, 7, entry)
                    paired.append(dict(wave=wave, results=[entry, entry]))
        check(len(paired) == 3360 and len(extra) == 12*len(chosen[k]), '补测牌序不全')
        scores = prior.summary(paired)
        check(scores['old'] == report['topics'][k]['paired']['new'], '第三轮成绩不符')
        result['topics'][k] = dict(paired=scores, fresh=prior.summary(extra))
        all_rows.extend(paired)
        fresh.extend(extra)
    check(not tested, '回执未使用')
    result.update(paired=prior.summary(all_rows), fresh=prior.summary(fresh), reused=len(all_rows)-len(fresh))
    check(not any(result[k]['worse_seats'] for k in ('paired','fresh')), '复测出现单席退步')
    data.write(out/'verified.json', result)
    print(result['paired'], result['fresh'], flush=True)
    return result


if __name__ == '__main__':
    fit(OUT)
    audit(OUT)
