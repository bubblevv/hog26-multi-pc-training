"""Optional King activation drills on the PC. No client or device required."""
from concurrent.futures import ProcessPoolExecutor
from itertools import product
from pathlib import Path
import random

from . import data, offline_collect as pc, offline_options as op, waves as w
from .offline_options import C, I, S, E, L
from .offline_review import check
from tools.hog_lab import matches

OUT = pc.OUT / 'king'
TOPICS = {
    'jump': ('mega-knight', 3, 17, '超骑引跳'),
    'splash': ('firecracker', 3, 17, '烟花溅射'),
    'deep': ('goblin-barrel', 3, 2, '深桶拉扯'),
    'center': ('balloon', 8, 17, '中路气球'),
    'dragon': ('electro-dragon', 3, 17, '电龙连锁'),
    'spirit': ('electro-spirit', 3, 17, '电灵连锁'),
    'dash': ('bandit', 3, 17, '刺客冲刺'),
    'double': ('balloon', 3, 17, '桥头气球双炮'),
}
KING = 7728
PRINCESS = 4858
MANAS = (7602, 9200, 10000)


def options(topic):
    if topic == 'jump':
        for a, d, x, u in product((54, 66, 74, 82, 90, 98), (44, 54, 64, 70, 75, 83),
                                  (7, 8), (7, 8, 9)):
            for k, j in ((E, S), (S, E)):
                yield (a, k, x, 11), (a+d, j, u, 5)
    elif topic == 'splash':
        for a, k, x, y in product((21, 30, 40, 50, 60, 70, 80), (S, E, I), (5, 6, 7), (7, 8, 9)):
            yield ((a, k, x, y),)
    elif topic == 'deep':
        for a, x, y in product(range(21, 58, 2), (4, 5, 6), (1, 2, 3)):
            yield ((a, S, x, y),)
    elif topic == 'center':
        for a, x, y in product((21, 33, 48, 61, 81, 101), (7, 8, 9, 10), (5, 6, 7, 8)):
            yield ((a, C, x, y),)
    elif topic in ('spirit', 'dragon'):
        for a, k, x, y in product((21, 33, 45, 55, 68, 78, 90, 102), (S, I, E), (5, 6, 7), (5, 6, 7)):
            yield ((a, k, x, y),)
        for x, y, b, k, u in product((7, 8), (8, 9, 10), (54, 76, 96, 110, 125, 137), (S, E, I), (7, 8)):
            yield (21, C, x, y), (b, k, u, 6)
    elif topic == 'dash':
        for a, d, x, y, u in product((21, 30, 40, 50, 60), (27, 39, 51, 63),
                                     (7, 8), (9, 10, 11), (7, 8)):
            for k, j in ((E, S), (S, E)):
                yield (a, k, x, y), (a+d, j, u, 5)
    elif topic == 'double':
        for x, y, u, v, a, delay in product((5, 6, 7, 8), (8, 9, 10, 11, 12), (8, 9),
                                            (5, 6), (21, 35, 47), (94, 112, 132)):
            yield ((a, C, x, y), (a+14, S, 13, 6), (a+35, E, 13, 7),
                   (a+55, I, 13, 8), (a+75, L, 14, 10), (a+delay, C, u, v))
    else:
        raise KeyError(topic)


def wave(topic, right, split, index):
    name, x, y, _ = TOPICS[topic]
    seed = 1935000000 + 10000*list(TOPICS).index(topic) + 1000*right + split*100 + index
    cards = list(w.deal(seed, (C, S, I, E)))
    if topic == 'double':
        pos = cards.index(L)
        cards[4], cards[pos] = cards[pos], cards[4]
    mana = 10000 if topic == 'double' else MANAS[index%len(MANAS)]
    return w.Wave(seed, tuple(cards), mana, ((0, name, 'base', 17-x if right else x, y),))


def clean(hp):
    return 0 < hp[0] < KING and list(hp[1:]) == [PRINCESS, PRINCESS]


def outcome(case, plan):
    pc.play(case, plan)
    hp = case.state()['players'][case.seat]['tower_hp']
    check(not w.threats(case.state(), case.foe), '开王时仍有威胁')
    return hp


def controls(plan):
    tests = {'idle': ()}
    if len(plan) >= 2:
        tests['omit'] = plan[:-1]
    if len(plan) == 6:
        tests['first'] = plan[:1]
    return tests


def needed(results):
    return all(len(pair) == 2 and not any(map(clean, pair)) for pair in results.values())


def exercise(cases, plan):
    pair = [outcome(case, plan) for case in cases]
    tests = {label:[outcome(c, p) for c in cases] for label, p in controls(plan).items()}
    return dict(plan=plan, hp=pair, controls=tests, passed=all(map(clean, pair)) and needed(tests))


def sample(task):
    topic, right, index, plans = task
    deal = wave(topic, right, 0, index)
    cases = w.pair(deal, ())
    rows = []
    for raw in plans:
        p = op.mirror(raw) if right else raw
        try:
            first = outcome(cases[0], p)
            if not clean(first):
                rows.append(dict(plan=p, hp=[first], passed=False))
                continue
            rows.append(exercise(cases, p))
        except w.Rejected:
            rows.append(dict(plan=p, hp=[], passed=False))
    return dict(deal=deal, rows=rows)


def tasks():
    for topic in TOPICS:
        options_list = list(dict.fromkeys(options(topic)))
        random.Random(311226).shuffle(options_list)
        for i in range(0, len(options_list), 32):
            for side in pc.SIDES:
                yield topic, side, i//32, options_list[i:i+32]


def train(out, jobs=4):
    stamp = data.signature(Path(__file__), Path(pc.__file__), Path(op.__file__))
    batch = list(tasks())
    todo = [t for t in batch if not (out/'train'/f'{wave(*t[:2],0,t[2]).seed}.json.gz').exists()]
    print('CPU activations',len(todo),'blocks',sum(len(t[-1]) for t in todo),'plans',flush=True)
    if todo:
        with ProcessPoolExecutor(jobs) as pool:
            for n, doc in enumerate(pool.map(sample, todo), 1):
                data.write(out/'train'/f"{doc['deal'].seed}.json.gz", dict(doc,id=stamp))
                if n % 10 == 0:
                    print(doc['deal'].red[0][1],n,'/',len(todo),flush=True)
    model = {}
    for topic in TOPICS:
        actions = []
        for side in pc.SIDES:
            rows = []
            for key, right, index, plans in batch:
                if key != topic or right != side:
                    continue
                deal = wave(topic, right, 0, index)
                doc = data.read(out/'train'/f'{deal.seed}.json.gz',stamp)
                check(data.tuples(doc['deal']) == deal, '训练种子或牌序有变化')
                for raw, row in zip(plans, doc['rows'], strict=True):
                    plan = op.mirror(raw) if right else raw
                    check(data.tuples(row['plan']) == plan, '训练动作不同')
                    if row['passed']:
                        check(len(row['hp']) == 2 and all(map(clean,row['hp'])) and
                              row['controls'].keys() == controls(plan).keys() and needed(row['controls']),
                              '开王缺少条件或必要性对照')
                    rows.append(row)
            valid = [r for r in rows if r['passed']]
            print(topic, int(side), 'paired clean',len(valid),'tested',len(rows),
                  'rejected',sum(not r['hp'] for r in rows),flush=True)
            if valid:
                def rank(r):
                    return (sum(w.COST[m[1]] for m in r['plan']),
                            max(KING-hp[0] for hp in r['hp']),r['plan'])
                actions.append(min(valid, key=rank)['plan'])
        if len(actions) == 2:
            model[topic] = actions
    target = out/'policy.json'
    if target.exists():
        check(data.read(target) == model, '开王策略有变化')
    else:
        data.write(target, model)
    return model


def activate(model, public):
    """Explicit opt-in. Match only a confirmed cue and a legal own hand."""
    if public.tick != 21 or public.played or public.ready != 21:
        return None
    for key, lanes in model.items():
        for side in pc.SIDES:
            if wave(key,side,0,0).red != public.seen:
                continue
            plan = data.tuples(lanes[side])
            if key == 'double':
                if (set(public.hand)!={C,S,E,I} or public.next_card != L or public.mana != 10000
                        or tuple(v[1] for v in plan) != (C,S,E,I,L,C)):
                    return None
            elif not set(m[1] for m in plan) <= set(public.hand):
                return None
            mana, last = public.mana, public.tick
            for at, card, *_ in plan:
                mana = min(10000,mana+(at-last)*1000//56)-1000*w.COST[card]
                if at < last or mana < 0:
                    return None
                last = at
            return plan
    return None


def verify(out, model):
    report = {}
    for topic, actions in model.items():
        trials = []
        ids = []
        for right in pc.SIDES:
            for i in range(6):
                deal = wave(topic, right, 1, i)
                cases = w.pair(deal, ())
                plan = activate(model, cases[0].public)
                check(plan and plan == activate(model, cases[1].public), '开王选招随席位变化')
                row = exercise(cases, plan)
                trials.append(dict(wave=deal, **row))
        passed = sum(r['passed'] for r in trials)
        print(topic, 'verified', passed, '/', len(trials), flush=True)
        if passed == len(trials):
            for row in trials[::6]:
                deal, plan = row['wave'], row['plan']
                name = TOPICS[topic][3]
                routes = dict(king=('开王', plan))
                for label, p in controls(plan).items():
                    routes[label] = ({'idle':'不出牌', 'omit':'少最后一手', 'first':'只下首炮'}[label],p)
                note = ('目标是国王塔受伤但存活、两座公主塔完好，且敌方威胁清空。'
                        f"这局国王塔两席损血 {KING-row['hp'][0][0]} / {KING-row['hp'][1][0]}。"
                        '普通防守不会自动使用开王策略。')
                result = matches.certify(matches.from_wave(deal, '离线开王 · '+name, routes, note))
                for label, p in routes.items():
                    hp = row['hp'] if label == 'king' else row['controls'][label]
                    expected = [w.e.HP - sum(a) for a in hp]
                    route = next(r for r in result['routes'] if r['id'] == label)
                    check([v[0] for v in route['pair']] == expected, '复算塔损不同')
                stem = f'pc-king-{topic}-{deal.seed}'
                matches.save(stem,result)
                ids.append(stem)
        report[topic] = dict(passed=passed, trials=trials, matches=ids)
    data.write(out/'verified.json',dict(model=data.sha(out/'policy.json'), topics=report,
                                      unsolved=sorted(set(TOPICS)-set(model))))


if __name__ == '__main__':
    verify(OUT, train(OUT))
