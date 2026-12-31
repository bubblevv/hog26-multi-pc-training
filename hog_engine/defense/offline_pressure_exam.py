"""Paired counterattack test. One visible opening, all four replies on either lane."""
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from itertools import product
from pathlib import Path
import random

from . import data, offline_collect as pc, offline_options as op, offline_pressure as rule
from . import offline_push as push, offline_push_fit as fit, waves as w
from .offline_options import H, C, L, I, S
from .offline_review import check

OUT = rule.OUT
BASE = 1943100000
HANDS = ((H, C, L, I), (H, C, L, S), (I, C, L, S))
MANA = (5000, 5750, 6500, 7602, 7750, 9000)
TIMES = (31, 58, 93)
ROUTES = ('reserve', 'eager', 'hold')


def opening(n, task):
    i, h, mana, right = task
    seed = BASE + 100*n
    head = list(HANDS[h])
    rng = random.Random(seed//200)
    rng.shuffle(head)
    tail = sorted(set(range(8))-set(head))
    rng.shuffle(tail)
    if H in tail:
        tail.remove(H)
        tail.insert(0, H)
    return w.Wave(seed, tuple(head+tail), mana, (push.cue(rule.CELLS[i], right),))


def challenges(start, right):
    for j, (t, topic, other) in enumerate(product(TIMES, rule.COUNTERS, pc.SIDES), 1):
        _, k, form, x, y = op.wave(topic, right ^ other, (), 0).red[0]
        yield topic, start._replace(seed=start.seed+j, red=(*start.red, (t, k, form, x, y)))


def select(model, public, right):
    return (rule.attack(model, public, right), rule.attack(model, public, right, False), ())


def resolve(wave, prior, model):
    seats = []
    for c in w.pair(wave, prior):
        reply = rule.defend(model, c.public)
        check(reply is not None, '反击亮牌后缺少可用防守')
        c.b.load(c.snapshot)
        for move in reply:
            pc.tap(c, move)
        loss, gain = fit.finish(c)
        seats.append((reply, c.public.mana, loss, gain))
    a,b = seats
    check(a[:2] == b[:2], '补防选招或回费不一致')
    return dict(plan=prior+a[0], mana=a[1], loss=[a[2],b[2]], gain=[a[3],b[3]])


def batch(args):
    n, task, model = args
    start = opening(n, task)
    right = task[-1]
    # Select these once, before generating any of the subsequent opponent plays.
    a,b = w.pair(start, ())
    attacks = select(model, a.public, right)
    check(attacks == select(model, b.public, right) and None not in attacks, '换边进攻决策不同')
    rows = []
    for topic, wave in challenges(start, right):
        cache = {p:resolve(wave, p, model) for p in dict.fromkeys(attacks)}
        rows.append(dict(wave=wave, topic=topic, results=[cache[p] for p in attacks]))
    return dict(start=start, attacks=attacks, rows=rows)


def validate(wave, topic, row, attacks, model):
    check(wave == data.tuples(row['wave']) and topic == row['topic'], '反击脚本不一致')
    for prior, r in zip(attacks, row['results'], strict=True):
        plan = data.tuples(r['plan'])
        check(plan[:-1] == prior and plan[-1][1] == rule.COUNTERS[topic], '偷看后续或补防牌错误')
        tick = wave.red[-1][0] + w.DELAY
        mana = min(10000, wave.mana + tick*1000//56 - sum(w.COST[m[1]]*1000 for m in prior))
        check(r['mana'] == mana, '回费不符')
        hand = tuple(k for k in wave.blue[:4] if k not in {a[1] for a in prior})
        view = w.Public(tick, tick, hand, None, mana, wave.red, prior, (), ())
        check(rule.defend(model, view) == plan[-1:] and plan[-1][0] >= tick, '未按亮牌和费用补防')
        check(len(r['loss']) == len(r['gain']) == 2 and
              all(type(v) is int and 0 <= v <= w.e.HP for v in r['loss']+r['gain']), '缺少两席结果')


def score(rows):
    result = {}
    for i, name in enumerate(ROUTES):
        records = [r['results'][i] for r in rows]
        result[name] = dict(passed=sum(not max(r['loss']) for r in records),
                            loss=sum(sum(r['loss']) for r in records),
                            gain=sum(sum(r['gain']) for r in records),
                            cost=sum(w.COST[a[1]] for r in records for a in r['plan']),
                            attacked=sum(len(r['plan'])>1 for r in records),
                            clean_pressure=sum(not max(r['loss']) and min(r['gain'])>0 for r in records))
    changes = Counter()
    for row in rows:
        safe, eager, hold = row['results']
        changes['different'] += safe['plan'] != eager['plan']
        changes['gained_clean'] += bool(max(eager['loss'])) and not max(safe['loss'])
        for a,b,c in zip(safe['loss'], eager['loss'], hold['loss'], strict=True):
            changes['worse_than_eager'] += a>b
            changes['worse_than_hold'] += a>c
    return dict(pairs=len(rows), **result, changes=changes)


def audit(out, jobs=6):
    file = out/'policy.json'
    model = data.read(file)['model']
    tasks = list(product(range(len(rule.CELLS)), range(len(HANDS)), MANA, pc.SIDES))
    stamp = data.signature(Path(__file__), *(Path(m.__file__) for m in (rule, pc, op, push, fit)), file)

    def path(n):
        return out/'exam'/f'{n:03}.json.gz'

    todo = [(n,t,model) for n,t in enumerate(tasks) if not path(n).exists()]
    print(len(tasks), 'openings', len(todo), 'remaining', flush=True)
    if todo:
        with ProcessPoolExecutor(jobs) as pool:
            for count, (args, doc) in enumerate(zip(todo,pool.map(batch,todo),strict=True), 1):
                data.write(path(args[0]), dict(id=stamp, **doc))
                if count % 24 == 0:
                    print(count, len(todo), flush=True)
    rows = []
    orders = Counter()
    seen = set()
    for n, task in enumerate(tasks):
        doc = data.read(path(n), stamp)
        start = opening(n, task)
        right = task[-1]
        view = w.Public(w.DELAY,w.DELAY,start.blue[:4],start.blue[4],start.mana+375,start.red,(),(),())
        attacks = select(model, view, right)
        check(start == data.tuples(doc['start']) and attacks == data.tuples(doc['attacks']), '首手不符')
        p = attacks[0]
        orders['hold' if not p else 'other' if (p[-1][2]>=9) != right else 'same'] += 1
        for (topic,wave), row in zip(challenges(start,right), doc['rows'], strict=True):
            check(wave.seed not in seen, '种子重复')
            seen.add(wave.seed)
            validate(wave, topic, row, attacks, model)
            rows.append(row)
    result = dict(id=stamp, policy=data.sha(file), openings=len(tasks), orders=orders, total=score(rows),
                  topics={k:score([r for r in rows if r['topic']==k]) for k in rule.COUNTERS},
                  by_mana={str(m):score([r for r in rows if r['wave'][2]==m]) for m in MANA})
    print(orders, result['total'], flush=True)
    data.write(out/'verified.json', result)
    return result


if __name__ == '__main__':
    audit(OUT)
