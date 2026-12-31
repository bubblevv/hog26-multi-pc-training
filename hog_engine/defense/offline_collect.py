"""Collect paired opening labels on CPU with the existing RoyaleSim engine."""
import argparse
import json
from concurrent.futures import ProcessPoolExecutor
from itertools import islice
from pathlib import Path

from . import data, offline_options as op, waves as w

OUT = w.e.OUT.parent / 'hog26_pc_1231'
SIDES = (False, True)
SEED = 1931000000


def advance(case, end):
    state = case.state()
    delta = end + w.START - state['tick']
    if delta < 0 or state['game_over']:
        raise w.Rejected('已经错过出牌时间')
    if delta:
        case.b.step([], delta)
        state = case.state()
    if state['tick'] != end + w.START or state['game_over']:
        raise w.Rejected('对局提前结束')
    return state


def observe(case, state):
    p = state['players'][case.seat]
    return (state['tick'] - w.START, tuple(case.by_id[k] for k in p['hand'] if k != -1),
            case.by_id[p['next_card']], p['elixir_milli'])


def tap(case, action):
    at, card, x, y = action
    state = advance(case, at)
    if not w.threats(state, case.foe):
        raise w.Rejected('本波已经清场')
    p = state['players'][case.seat]
    cid = w.e.keys()[w.ORDER[card]]
    if cid not in p['hand'] or p['elixir_milli'] < w.COST[card]*1000:
        raise w.Rejected('尚未回手或费用不足')
    cmd = (case.seat, p['hand'].index(cid), *w.e.S.L.centre(x, y, case.seat))
    receipt, = case.b.step([cmd], 1)
    if tuple(receipt[:3]) != (cid, 0, w.START+at):
        raise w.Rejected('实际落牌失败')


def damage(case):
    """Finish enemy units, pending hits and death effects. No second wave here."""
    state = case.state()
    while w.threats(state, case.foe):
        if state['game_over'] or state['tick'] >= w.START+1800:
            raise RuntimeError('单波未能结算')
        case.b.step([], 64)
        state = case.state()
    return w.e.HP - sum(state['players'][case.seat]['tower_hp'])


def play(case, plan):
    case.b.load(case.snapshot)
    for action in plan:
        tap(case, action)
    return damage(case)


def tasks():
    for n, topic in enumerate(op.TOPICS):
        groups = {}
        for plan in op.candidates(topic):
            cards = tuple(sorted(m[1] for m in plan))
            if len(set(cards)) != len(cards) or len(cards) > 4:
                raise ValueError('同一动作重复使用卡牌或超过四张')
            groups.setdefault(cards, []).append(plan)
        for index, (cards, plans) in enumerate(groups.items()):
            hand = (*cards, *islice((k for k in range(8) if k not in cards), 4-len(cards)))
            for offset in range(0, len(plans), 40):
                for rev in SIDES:
                    seed = SEED + n*100000 + index*1000 + offset*2 + int(rev)
                    yield topic, seed, rev, hand, plans[offset:offset+40]


def collect(task):
    topic, seed, rev, hand, plans = task
    wave = op.wave(topic, rev, w.deal(seed, hand), seed)
    cases = w.pair(wave, ())
    rows = []
    for raw in plans:
        plan = op.mirror(raw) if rev else raw
        try:
            losses = tuple(play(c, plan) for c in cases)
        except w.Rejected:
            losses = None
        rows.append((plan, losses))
    return dict(wave=wave, topic=topic, right=rev, rows=rows)


def train(out, jobs):
    signature = data.signature(Path(__file__), Path(op.__file__))
    folder = out / 'train'
    batch = list(tasks())
    if len({item[1] for item in batch}) != len(batch):
        raise ValueError('训练种子重复')
    missing = [item for item in batch if not (folder / f'{item[1]}.json').exists()]
    print('CPU RoyaleSim', w.e.S.L.VERSION, 'jobs', jobs, 'tasks', len(batch),
          'remaining', len(missing), 'plans', sum(len(t[-1]) for t in batch), flush=True)
    if missing:
        with ProcessPoolExecutor(jobs) as pool:
            for i, result in enumerate(pool.map(collect, missing), 1):
                seed = result['wave'].seed
                data.write(folder / f'{seed}.json', dict(result, id=signature))
                if i % 20 == 0:
                    print(result['topic'], i, '/', len(missing), flush=True)
    labels = {}
    for topic, seed, right, hand, plans in batch:
        doc = data.read(folder / f'{seed}.json', signature)
        wave = op.wave(topic, right, w.deal(seed, hand), seed)
        if (data.tuples(doc['wave']) != wave or doc['topic'] != topic or
                doc['right'] != right):
            raise ValueError('训练起手变化')
        table = labels.setdefault(topic, [[], []])[right]
        for raw, (stored, loss) in zip(plans, doc['rows'], strict=True):
            plan = op.mirror(raw) if right else raw
            if plan != data.tuples(stored):
                raise ValueError('训练动作变化')
            if loss is not None:
                if len(loss) != 2 or any(type(v) != int or v < 0 for v in loss):
                    raise ValueError('缺少两席结算')
                table.append((plan, loss))
    for key, tables in labels.items():
        print(key, [(len(rows), sum(max(v)==0 for _, v in rows)) for rows in tables])
        for rows in tables:
            if not rows or rows[0][0] or len({plan for plan, _ in rows}) != len(rows):
                raise ValueError('候选重复或缺少对照')
    doc = dict(id=signature, labels=labels)
    path = out / 'labels.json'
    if path.exists():
        if data.read(path) != json.loads(json.dumps(doc)):
            raise ValueError('已有不同的训练标签')
    else:
        data.write(path, doc)
    print('frozen', data.sha(path))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, default=OUT)
    parser.add_argument('--jobs', type=int, default=3)
    args = parser.parse_args()
    train(args.out, args.jobs)
