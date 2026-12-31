"""Re-deal both decks, check taps and measure guard health at the first clear tick."""
import argparse
from collections import Counter
from pathlib import Path

from . import waves as w, data, evaluate


def settle(case, state):
    while not state['game_over'] and any(w.e.active(state, side) or w.pending_damage(state, side)
                                         for side in (0, 1)):
        if state['tick'] - w.START >= 6200:
            raise RuntimeError('复核战斗未结束')
        case.b.step([], 100)
        state = case.state()
    return tuple(w.e.HP - sum(state['players'][s]['tower_hp']) for s in (case.seat, case.foe))


def check_push(case, push, turn, defenders, cost):
    seat = case.seat
    t, card, x, y = push['move']
    if card != 0 or t < turn:
        raise ValueError('野猪反打早于清场')
    if t > turn:
        case.b.step([], t - turn)
    s = case.state()
    p = s['players'][seat]
    ids = {d[5] for d in defenders}
    alive = [a for a in s['entities'] if a[0] in ids and a[7] > 0 and 2*a[7] >= a[8]]
    reserve = p['elixir_milli'] - 4000
    if (s['game_over'] or w.threats(s, case.foe) or not alive or reserve < 2000
            or reserve != push['reserve'][seat]
            or x != (3 if max(alive, key=lambda a: a[7])[5] < 9*w.e.TILE else 14)):
        raise ValueError('野猪没有健康参防部队配合或留费不足')
    hog = w.e.keys()['hog-rider']
    cmd = (seat, p['hand'].index(hog), *w.e.S.L.centre(x, y, seat))
    receipt, = case.b.step([cmd], 1)
    if tuple(receipt[:3]) != (hog, 0, t + w.START):
        raise ValueError('反打出牌失败')
    loss, gain = settle(case, case.state())
    if (loss, gain, cost + 4) != tuple(push['after'][seat][:3]):
        raise ValueError('反打结算不一致')
    return loss, gain


def replay(wave, plan, seat, push=None, isolated=False):
    """Independent timeline from tick zero, without using saved phase boundaries."""
    case = w.Battle(wave, (), seat)
    decks, flags, cycles, mana = w.sides(wave, seat)
    case.b.reset(wave.seed, decks, 0, w.START, mana, None, [], forms=flags,
                 evo_counts=cycles, levels=[[16]*8]*2, tower_levels=[16]*2, king_levels=[16]*2)
    red = {t: (k, x, y) for t, k, _, x, y in wave.red}
    blue = {t: (w.ORDER[c], x, y) for t, c, x, y in plan}
    reveals = {t+w.DELAY for t in red}
    if isolated:
        reveals = {max(reveals)}
    if len(blue) != len(plan) or any(b[0]-a[0] < 20 for a, b in zip(plan, plan[1:])):
        raise ValueError('出牌间隔错误')
    allowed, touched = set(), set()
    state = case.state()
    cost = 0
    clear = None
    for t in range(6201):
        if state['tick'] != w.START + t:
            raise ValueError('逐刻复核不同步')
        me = state['players'][seat]
        case.contact(state, touched)
        if clear is None and t >= max(reveals) and (state['game_over'] or not w.threats(state, case.foe)):
            clear = t
            alive = case.survivors(state, touched)
            before = w.e.HP - sum(state['players'][case.foe]['tower_hp'])
            balance = me['elixir_milli']
            if push:
                snapshot = case.b.save()
        if clear is not None and t > max(blue, default=-1):
            break
        if state['game_over']:
            raise ValueError('终局后仍有出牌')
        if t in reveals:
            allowed = set(me['hand'] + [me['next_card']])
        cmds, ids = [], []
        for team in (0, 1):
            action = (blue if team == seat else red).get(t)
            if action is None:
                continue
            key, x, y = action
            cid = w.e.keys()[key]
            if team == seat:
                if cid not in allowed:
                    raise ValueError('提前使用未亮明的手牌')
                allowed.remove(cid)
                cost += w.COST[w.ORDER.index(key)]
            slot = state['players'][team]['hand'].index(cid)
            cmds.append((team, slot, *w.e.S.L.centre(x, y, seat)))
            ids.append(cid)
        receipts = case.b.step(cmds, 1)
        for receipt, cid in zip(receipts, ids, strict=True):
            if tuple(receipt[:3]) != (cid, 0, w.START+t):
                raise ValueError(('复核出牌失败', wave, plan, seat, t, receipt))
        state = case.state()
    else:
        raise RuntimeError('逐刻复核超时')
    loss, gain = settle(case, state)
    stop = case.state()['tick'] - w.START
    if push:
        case.b.load(snapshot)
        after = check_push(case, push, clear, alive, cost)
        if (after[1]-gain != push['delta'][seat] or
                (push['accept'] and (after[0] > loss or after[1] <= gain))):
            raise ValueError('反打差值有误或以塔血换伤害')
    counter = max(0, gain-before) if alive and max(blue, default=-1) < clear else 0
    return w.Outcome(loss, gain, cost, sum(d[1] for d in alive),
                     sum(2*d[1] >= d[2] for d in alive), counter, balance,
                     before, clear, stop, alive)


def validate(record):
    wave = w.Wave(*data.tuples(record['wave']))
    pool, pair = {}, {}
    isolated = 'first' in record['pair']
    for name, raw in record['pair'].items():
        scores = []
        for seat, old in enumerate(raw):
            plan = data.tuples(record['plans'][name])
            if name == 'warmup':
                plan = plan[seat]
            key = (seat, plan)
            push = record['push'] if name == 'trained' else None
            if key not in pool or push:
                pool[key] = replay(wave, plan, seat, push, isolated)
            r = pool[key]
            if r[:9] != tuple(old[:9]) or r.defenders != data.tuples(old[10]):
                raise ValueError(('逐刻复核的清场或结算不同', wave.seed, seat, name, r, old))
            scores.append(r)
        pair[name] = tuple(scores)
    return dict(record, pair=pair)


def shard(job):
    tag, dest, source_id, src, waves = job
    source = data.sha(src)
    original = data.read(src, source_id)['rows']
    if dest.exists():
        doc = data.read(dest, tag)
        if doc['source'] != source:
            raise ValueError('复核数据对应的原始评测已变动')
        rows = doc['rows']
    else:
        rows = [validate(row) for row in original]
    if [data.tuples(r['wave']) for r in rows] != list(waves):
        raise ValueError('复核场景与原始评测不符')
    if not dest.exists():
        data.write(dest, dict(id=tag, source=source, rows=rows))
    totals = Counter(pairs=len(rows))
    for old, row in zip(original, rows, strict=True):
        for name, pair in row['pair'].items():
            for a, b in zip(pair, old['pair'][name], strict=True):
                totals['seats'] += 1
                if name == 'trained':
                    totals['hp_changed'] += a[3] != b[3]
                    totals['healthy_changed'] += a[4] != b[4]
                    totals['counter_changed'] += a[5] != b[5]
                    totals['clear_changed'] += a[8] != b[8]
    return totals


def tasks(out, stage, budget):
    version = data.sha(Path(__file__))
    for tag, path, items, *_ in evaluate.tasks(out, stage, budget):
        yield (tag+'-'+version, out/f'audit-{stage}'/path.name, tag, path, items)


def report(out, stage, budget, totals):
    jobs = list(tasks(out, stage, budget))
    rows = list(evaluate.results(jobs))
    doc = data.read(out/f'stage-{stage}-results.json', jobs[0][2])
    doc.update(id=jobs[0][0], checks=dict(totals), overall=evaluate.summary(rows))
    if stage == 1:
        doc['by_kind'] = {
            k: evaluate.summary([r for r in rows if w.CAT[r['wave'][3][-1][1]]['type'] == k])
            for k in ('troop', 'building', 'spell')}
    else:
        from . import combos
        known = len(combos.PROGRAMS)*10
        doc['seen_combinations'] = evaluate.summary(rows[:known])
        doc['novel_combinations'] = evaluate.summary(rows[known:])
        for count in (2, 3):
            doc[f'cards_{count}'] = evaluate.summary([r for r in rows if len(r['wave'][3]) == count])
    data.write(out/f'stage-{stage}-audit.json', doc)
    print('Verified', totals, doc['overall']['trained'], flush=True)
    return doc


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--stage', type=int, choices=(1, 2), required=True)
    parser.add_argument('--out', type=Path, default=w.OUT)
    parser.add_argument('--jobs', type=int, default=4)
    parser.add_argument('--budget', type=int, default=8)
    args = parser.parse_args()
    work = list(tasks(args.out, args.stage, args.budget))
    counts = data.produce(work, args.jobs, args.out/f'audit-{args.stage}-progress.json', shard)
    report(args.out, args.stage, args.budget, counts)
