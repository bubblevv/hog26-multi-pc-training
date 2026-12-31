"""Hog 2.6. Train Cannon timing while our Hog crosses, then watch for a safe counter."""
from concurrent.futures import ProcessPoolExecutor
from itertools import product
from pathlib import Path

from . import data, offline_collect as pc, offline_counter as prior, offline_options as op
from . import offline_pressure as rule, offline_pressure_exam as base, offline_push as push
from . import offline_push_fit as fit, waves as w
from .offline_options import H, C, L, I
from .offline_review import check

OUT = rule.OUT/'transition'
TRAIN = (32, 33, 35, 37, 39, 45, 66, 78)
# Keep the last reaction within one more cycle of the original 320 tick window.
STOP = 480
FILE = prior.OUT/'policy.json'


def trials(task):
    i, right, other, model = task
    cases = []
    for t in TRAIN:
        seed = 1945000000 + 1000*i + 200*right + 100*other + t
        _, *air = op.wave('air', right ^ other, (), 0).red[0]
        wave = w.Wave(seed, w.deal(seed, (H, C, L, I)), 9000,
                      (push.cue(rule.CELLS[i], right), (t, *air)))
        plan = rule.attack(model, w.pair(w.prefix(wave, 1), ())[0].public, right)
        check(plan, '缺少过桥训练起手')
        pair = w.pair(wave, plan)
        outcomes = []
        for move in push.mirror(data.tuples(model['defend']['air']), right ^ other):
            tap = (t+move[0], *move[1:])
            scores = []
            for c in pair:
                c.b.load(c.snapshot)
                pc.tap(c, tap)
                scores.append(fit.finish(c))
            outcomes.append((tap, scores))
        cases.append(dict(wave=wave, plan=plan, scores=outcomes))
    return cases


def train(out=OUT, jobs=5):
    model = data.read(FILE)['model']
    stamp = data.signature(Path(__file__), FILE, *(Path(m.__file__) for m in
                           (pc, prior, op, rule, base, push, fit)))
    tasks = [(i, r, o, model) for i, r, o in product(range(len(rule.CELLS)), pc.SIDES, pc.SIDES)]
    path = out/'timings.json.gz'
    if not path.exists():
        with ProcessPoolExecutor(jobs) as pool:
            rows = [r for batch in pool.map(trials, tasks) for r in batch]
        data.write(path, dict(id=stamp, rows=rows))
    rows = data.read(path, stamp)['rows']
    check(len(rows) == len(tasks)*len(TRAIN) == len(set(r['wave'][0] for r in rows)), '训练样本重复或缺失')
    board = []
    for j, (dt, *_) in enumerate(model['defend']['air']):
        outcomes = []
        for row in rows:
            move, pair = row['scores'][j]
            check(move[0] == dt+row['wave'][3][-1][0] and len(pair) == 2, '炮位试验缺测')
            outcomes.extend(pair)
        board.append(dict(delay=dt, loss=sum(v[0] for v in outcomes), worst=max(v[0] for v in outcomes),
                          gain=sum(v[1] for v in outcomes), damaged=sum(bool(v[0]) for v in outcomes)))
    best = min(board, key=lambda z:(z['worst'], z['loss'], -z['gain'], z['delay']))
    check(not best['loss'], '过桥训练未找到零损炮位')
    # Preserve late options for a player who has not yet regenerated enough elixir.
    model['defend']['air'] = [m for m in model['defend']['air'] if m[0] >= best['delay']]
    print('training', len(rows), board, 'selected', best['delay'], flush=True)
    doc = dict(id=stamp, source=data.sha(FILE), board=board, model=model)
    dest = out/'policy.json'
    if dest.exists():
        check(data.read(dest) == doc, '冻结策略和训练表不同')
    else:
        data.write(dest, doc)
    return model


def respond(model, seen, right, view, spent, clear):
    """Only the current hand, mana, public attacks and pending threat status are inputs."""
    tick, hand, _, mana = view
    if (not clear or len(seen) != 2 or type(tick) is not int or tick > STOP or
            tick < seen[-1][0] + w.DELAY or type(right) is not bool or
            type(mana) is not int or not 0 <= mana <= 10000 or
            len(hand) != 4 or len(set(hand)) != 4 or H not in hand):
        return ()
    answer = next((card for k, card in rule.COUNTERS.items() for side in pc.SIDES
                   if seen[1][1:] == op.wave(k, side, (), 0).red[0][1:]), None)
    if spent not in (C,L) or answer != spent or spent in hand:
        return ()
    keep = C if spent == L else L
    if keep not in hand or mana < 1000*(w.COST[H]+w.COST[keep]):
        return ()
    for i, cell in enumerate(rule.CELLS):
        if seen[0] == push.cue(cell, right):
            for p in reversed(model['attack'][str(i)]):
                if len(p) == 1 and p[0][1] == H:
                    return push.mirror(((tick, H, *p[0][2:]),), right)
    return ()


def after_clear(c, reply, right, model):
    c.b.load(c.snapshot)
    pc.tap(c, reply[0])
    # Poll by game clock. No predicted detonation time or hidden card input.
    for t in range(reply[0][0]+1, STOP+1, 4):
        s = pc.advance(c, t)
        if not prior.cleared(s, c.foe):
            continue
        view = pc.observe(c, s)
        action = respond(model, c.public.seen, right, view, reply[0][1], True)
        if action:
            pc.tap(c, action[0])
            return reply + action, view
    return reply, None


def resolve(wave, right, model, attack):
    trials = []
    for c in w.pair(wave, attack):
        reply = rule.defend(model, c.public)
        check(reply, '亮牌后缺防守动作')
        if attack:
            c.b.load(c.snapshot)
            pc.tap(c, reply[0])
            plan, view = attack+reply, None
        else:
            plan, view = after_clear(c, reply, right, model)
        loss, gain = fit.finish(c)
        trials.append((plan, view, loss, gain))
    return dict(zip(('plans','views','loss','gain'), zip(*trials, strict=True), strict=True))


if __name__ == '__main__':
    train()
