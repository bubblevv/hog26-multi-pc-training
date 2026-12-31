"""Check saved drills and publish battle instructions to the shared replay library.

Run from the repository root with python -m tools.hog_lab.distill_review.
No training, live clients, remote assets or changes to existing runs.
"""
import argparse
from collections import Counter
from itertools import combinations
import json
from pathlib import Path

from hog_engine.defense import bridge_pair as bridge, data, distill, practice, rank, waves as w
from . import drills, matches

OUT = bridge.DEFAULT_OUT.parent / 'hog26_distill_review_1229'
CARDS = (*w.ORDER, 'giant')
NEW_SEED = 2026160000


def fresh_waves(seen_hands):
    """One representative order per unseen four-card set, draw, and approach."""
    others = sorted(set(range(8)) - {2, 4})
    seed = NEW_SEED
    for a, b in combinations(others, 2):
        hand = (2, 4, a, b)
        if frozenset(hand) in seen_hands:
            continue
        rest = sorted(set(others) - {a, b})
        for draw in rest:
            deck = (*hand, draw, *(card for card in rest if card != draw))
            for x in (1, 16):
                yield w.Wave(seed, deck, 10000, ((0, 'hog-rider', 'base', x, 17),))
                seed += 1


def compact(run):
    """Preserve every engine tick and the data needed by the tactical board."""
    ids = {w.e.keys()[key]: i for i, key in enumerate(CARDS)}
    frames = []
    last_enemy = None
    for tick, frame in enumerate(run['frames']):
        units = []
        for uid, side, _, card, x, y, hp, full, delay, *_ in frame['units']:
            units.append([uid, side, ids[card], x, y, hp, full, delay])
            if side:
                last_enemy = tick
        shots = [shot[:5] for shot in frame['shots']]
        spells = [[s[0], ids[s[1]], *s[3:]] for s in frame['spells']]
        frames.append([frame['mana'][0], units, shots, spells, frame['areas']])
    if last_enemy is None or last_enemy >= len(frames) - 1:
        raise ValueError('进攻单位未正常入场或尚未退场')
    return dict(frames=frames, hits=run['hits'], hp=run['frames'][0]['hp'],
                events=run['events'], clear=last_enemy+1)


class Review:
    def __init__(self, keep_traces=True):
        self.rows = []
        self.keep_traces = keep_traces
        self.traces = []
        self.index = {}

    def trace(self, wave, plan, pair, seat):
        row = dict(wave=wave, pair={'trained': pair}, plans={'trained': plan})
        run = drills.expand(row, None, 'trained', seat)
        if (tuple(run['frames'][0]['hand']) != wave.blue[:4] or
                run['frames'][0]['draw'] != wave.blue[4] or
                run['frames'][0]['mana'][0] != wave.mana):
            raise ValueError('逐刻回放起手不一致')
        trace = compact(run)
        # Identical traces may use one payload, only after independent engine verification.
        key = json.dumps(trace, separators=(',', ':'))
        if key not in self.index:
            self.index[key] = len(self.traces)
            self.traces.append(trace)
        return self.index[key]

    def add(self, kind, wave, cases, plans, *, lag=0, archived=None):
        row = dict(kind=kind, seed=wave.seed, blue=wave.blue, mana=wave.mana,
                   enemy=wave.red[0][1:], lag=lag, sides=[])
        for pos, plan in enumerate(plans):
            pair = tuple(bridge.play(case, plan) for case in cases)
            if None in pair:
                raise ValueError(f'{wave.seed} 非法出牌 {plan}')
            if archived is not None:
                raw = next(r for p, r in archived['actions'] if data.tuples(p) == plan)
                if [list(r[:3]) for r in pair] != [r[:3] for r in raw]:
                    raise ValueError(f'{wave.seed} 结算与原存档不一致')
                if pos == 1:
                    best = archived['actions'][archived['best']][1]
                    if w.score(pair) != w.score(tuple(w.Outcome(*v, ()) for v in best)):
                        raise ValueError('专项模型动作未达到原候选最优分数')
            side = dict(plan=plan, cost=pair[0].cost, loss=[r.loss for r in pair],
                        gain=[r.gain for r in pair])
            if self.keep_traces:
                side['traces'] = [self.trace(wave, plan, pair, seat) for seat in (0, 1)]
            row['sides'].append(side)
        self.rows.append(row)
        return row


def bridge_checks(review):
    path = bridge.DEFAULT_OUT
    student, meta = bridge.load()
    general = practice.load(bridge.BASE, False)[0]
    fit = data.read(path / 'bridge-pair-fit.json')
    if fit['sha256'] != data.sha(path / 'bridge-pair.npz'):
        raise ValueError('专项权重与原报告不一致')
    saved = data.read(path / 'bridge-pair-data.json.gz', meta['source'])
    trained = saved['train'] + saved['development']
    hands = {frozenset(row['wave'][1][:4]) for row in trained}
    public = {data.public(row) for row in trained}
    reused = {row['wave'][0] for row in trained} & {row['wave'][0] for row in saved['test']}
    known = {row['wave'][0] for row in trained + saved['test']}
    markers = {}
    for row in saved['test']:
        wave = w.Wave(*data.tuples(row['wave']))
        cases = w.pair(wave, ())
        if cases[0].public != data.public(row):
            raise ValueError('引擎与原存档的可见局面不一致')
        plans = [bridge.choose(cases[0].public, net) for net in (general, student)]
        review.add('archive', wave, cases, plans, archived=row)
        if wave.seed in (2026134006, 2026135006):
            markers[wave.seed] = wave, plans[1]
    print('原存档与两席回放已核对', flush=True)
    for i, wave in enumerate(fresh_waves(hands), 1):
        cases = w.pair(wave, ())
        if wave.seed in known or cases[0].public in public:
            raise ValueError('新起手与原样本重复')
        plans = [bridge.choose(cases[0].public, net) for net in (general, student)]
        review.add('fresh', wave, cases, plans)
        if i % 20 == 0:
            print('新起手', i, flush=True)
    for wave, plan in markers.values():
        for lag in (1, 2, 10):
            later = tuple((t + lag, *move) for t, *move in plan)
            review.add('delay', wave, w.pair(wave, ()), [plan, later], lag=lag)
        x = wave.red[0][3]
        shifted = wave._replace(red=((0, 'hog-rider', 'base', 2 if x == 1 else 15, 17),))
        cases = w.pair(shifted, ())
        if bridge.choose(cases[0].public, student) is not None:
            raise ValueError('邻格误触发专项')
        # Compare to the same general ranking without offering out-of-scope routes.
        options = bridge.candidates(cases[0].public)
        scores = rank.predict(general, rank.features(cases[0].public, options))
        review.add('shift', shifted, cases, [options[int(scores.argmax())], plan])
    return dict(repeatedSeeds=sorted(reused), uniquePublic=len({data.public(r) for r in saved['test']}),
                seenPublic=sum(data.public(r) in public for r in saved['test']),
                trainedHands=len(hands), baseHash=meta['base'], modelHash=fit['sha256'])


def giant_checks(review):
    path = distill.OUT
    report = data.read(path / 'timing-evaluation.json')
    model = path / 'timing-pilot.npz'
    net, meta = rank.load(model)
    if report['parent'] != data.sha(model) or meta['parent'] != data.sha(distill.PILOT):
        raise ValueError('巨人时机权重与原报告不一致')
    waves = distill.source_waves('test', distill.HELD_OUT_RANGE)
    records = distill.evaluate(waves, distill.load_pilot(), net, distill.timing_offsets())
    if json.loads(json.dumps(records)) != report['rows']:
        raise ValueError('巨人对照与原报告不一致')
    for wave, record in zip(waves, records, strict=True):
        methods = [record[name] for name in ('warmup', 'distilled')]
        plans = [data.tuples(m['plan']) for m in methods]
        row = review.add('giant', wave, w.pair(wave, ()), plans)
        for actual, expected in zip(row['sides'], methods, strict=True):
            if actual['loss'] != expected['loss'] or actual['cost'] != expected['cost']:
                raise ValueError('巨人逐刻复核与原报告不一致')
    return dict(baseHash=meta['parent'], modelHash=report['parent'])


def summary(rows):
    result = {}
    for kind in ('archive', 'fresh', 'giant'):
        part = [row for row in rows if row['kind'] == kind]
        sides = []
        for pos in (0, 1):
            methods = [row['sides'][pos] for row in part]
            costs = Counter(m['cost'] for m in methods)
            sides.append(dict(zero=sum(not any(m['loss']) for m in methods),
                              cost=sum(m['cost'] for m in methods), costs=costs,
                              loss=sum(sum(m['loss']) for m in methods)))
        result[kind] = dict(n=len(part), hands=len({frozenset(r['blue'][:4]) for r in part}),
                            sides=sides)
    return result


def run(out):
    review = Review(keep_traces=False)
    info = bridge_checks(review)
    print('正在复算巨人时机模型', flush=True)
    giant = giant_checks(review)
    report = dict(engine=w.e.S.L.VERSION, bridge=info, giant=giant, rows=review.rows,
                  summary=summary(review.rows), cards=[w.CAT[k]['name_zh'] for k in CARDS])
    data.write(out / 'review-data.json', report)
    print(report['summary'], flush=True)
    return report


def match_for(task):
    row, delays = task
    kind, seed = row['kind'], row['seed']
    key, form, x, y = row['enemy']
    wave = w.Wave(seed, tuple(row['blue']), row['mana'], ((0,key,form,x,y),))
    general, special = row['sides']
    lane = 'left' if x < 9 else 'right'
    side = '左桥' if x < 9 else '右桥'
    tag = f'bridge-{lane}-{seed}'
    title = side+' · 冰人＋小骷髅防野猪'
    note = ('小骷髅先出，冰人点在同一格。' if x < 9 else '冰人先放外侧，小骷髅往中间移两格、向前一格。')
    note += '两次点击相隔 0.05 秒。对手只出一张野猪。'
    labels = ('专项模型', '通用单牌')
    if kind == 'giant':
        tag = f'giant-{seed}'
        title = '巨人 · 防守时机对照'
        labels = ('时机蒸馏', '原模型')
        note = '比较同牌序下的两套防守，查看塔损、架炮时机和用费。'
    elif kind == 'shift':
        tag = f'shift-{lane}-{seed}'
        title = side+' · 野猪内移一格'
        labels = ('照搬卡位', '通用单牌')
        note = '专项在邻格不触发。这里人为照搬原落点，检验野猪换格后会掉多少血。'
    elif kind == 'fresh':
        tag = f'fresh-{lane}-{seed}'
        title = side+' · 新起手卡位'
        note += '这组四张起手没有参与专项拟合。'
    elif kind != 'archive':
        raise ValueError(f'未知对照类型 {kind}')
    plans = {'model':(labels[0],special['plan']), 'base':(labels[1],general['plan'])}
    expected = {'model':special, 'base':general}
    if kind == 'archive':
        for delay in delays:
            lag = delay['lag']
            if (delay['enemy'] != row['enemy'] or delay['blue'] != row['blue']
                    or delay['mana'] != wave.mana or delay['sides'][0]['plan'] != special['plan']):
                raise ValueError('延时对照与原对局起手不一致')
            name = 'late' if lag == 2 else f'late{lag}'
            expected[name] = delay['sides'][1]
            plans[name] = (f'晚 {lag/20:.2f} 秒', expected[name]['plan'])
        plans.setdefault('late', ('晚 0.10 秒', [(t+2,*rest) for t,*rest in special['plan']]))
        plans['wait'] = ('不出牌', ())
    record = matches.certify(matches.from_wave(wave, title, plans, note))
    for route in record['routes']:
        old = expected.get(route['id'])
        if old and [v[:3] for v in route['pair']] != [
                [old['loss'][s],old['gain'][s],old['cost']] for s in (0,1)]:
            raise ValueError(f'{tag} 与已存档的对局结果不同')
    return tag, record


def publish(report, folder=None, jobs=1):
    """One JSON per deal. Fold timing variations into the original deal."""
    from concurrent.futures import ProcessPoolExecutor
    if report.get('engine') != w.e.S.L.VERSION:
        raise ValueError('对照数据与当前引擎不一致')
    delays = {}
    for row in report['rows']:
        if row['kind'] == 'delay':
            delays.setdefault(row['seed'], []).append(row)
    tasks = [(row,delays.get(row['seed'], [])) for row in report['rows'] if row['kind'] != 'delay']
    if jobs > 1:
        with ProcessPoolExecutor(max_workers=jobs) as pool:
            records = list(pool.map(match_for, tasks))
    else:
        records = list(map(match_for, tasks))
    for name, record in records:
        matches.save(name, record, folder)
    print(f'已复核 {len(records)} 份对局，含 {sum(len(r["routes"]) for _,r in records)} 套双席方案。')


def read_report(out):
    path = out / 'review-data.json'
    return data.read(path if path.is_file() else out / 'review.json')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, default=OUT)
    parser.add_argument('--jobs', type=int, default=2)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--publish', '--render-only', action='store_true', help='从已有对照数据发布到对局库')
    mode.add_argument('--data-only', action='store_true', help='只更新对照数据')
    mode.add_argument('--open', action='store_true', help='用对战平台打开已核验的对局')
    args = parser.parse_args()
    if args.open:
        from . import serve
        key = 'bridge-left-2026134006'
        if not (matches.LIBRARY / (key+'.json')).exists():
            publish(read_report(args.out), jobs=args.jobs)
        serve.main(['--match', key, '--port', '8773', '--idle-minutes', '240'])
    else:
        doc = read_report(args.out) if args.publish else run(args.out)
        if not args.data_only:
            publish(doc, jobs=args.jobs)
