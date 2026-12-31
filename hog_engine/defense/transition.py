"""Compare a counterpush with holding the Hog against a matched defensive reply."""
from . import audit, policy, rank, search, waves as w


def choose(cases, rows, baseline):
    """Only change uncommitted taps. Do not consult an enemy reply when choosing."""
    options = []
    for plan, pair in rows:
        if not all(r.healthy and r.loss <= b.loss and r.cost <= b.cost
                   for r, b in zip(pair, baseline, strict=True)):
            continue
        push = policy.reinforce(cases, plan, pair)
        if not push or not push['accept']:
            continue
        if any(a[1] <= b.gain for a, b in zip(push['after'], baseline)):
            continue
        options.append(dict(plan=cases[0].prior+plan, push=push, pair=pair))
    if not options:
        return None

    def priority(option):
        results = option['pair']
        gain = [s[1] for s in option['push']['after']]
        return (*w.score(results)[:2], -min(gain), -sum(gain), *w.score(results)[2:])

    return min(options, key=priority)


def _reply(case, plan, reply):
    """Replay from the last reveal. Use the same enemy tap with and without the Hog."""
    case.b.load(case.snapshot)
    at, key, x, y = reply
    commands = [(t, case.seat, w.ORDER[c], u, v) for t, c, u, v in plan]
    commands.append((at, case.foe, key, x, y))
    for t, side, slug, px, py in commands:
        now = case.state()['tick'] - w.START
        if t < now:
            raise ValueError('反打与拦截时刻冲突')
        if t > now:
            case.b.step([], t-now)
        state = case.state()
        cid = w.e.keys()[slug]
        hand = state['players'][side]['hand']
        if state['game_over'] or cid not in hand:
            return None
        cmd = (side, hand.index(cid), *w.e.S.L.centre(px, py, case.seat))
        if case.b.check_deploy(*cmd):
            return None
        receipt, = case.b.step([cmd], 1)
        if tuple(receipt[:3]) != (cid, 0, w.START+t):
            raise ValueError('拦截复算的指令执行失败')
    return audit.settle(case, case.state())


def challenge(wave, plan, push):
    """Fixed stress test only. The branch is unknown to both model and chooser."""
    at, _, lane, _ = push['move']
    seen = {r[1] for r in wave.red}
    guard = next(k for k in ('archers', 'knight', 'bats', 'goblins') if k not in seen)
    reply = (at + w.DELAY, guard, 5 if lane == 3 else 12, 22)
    tick = wave.red[-1][0] + w.DELAY
    prior = tuple(m for m in plan if m[0] < tick)
    later = tuple(m for m in plan if m[0] >= tick)
    cases = w.pair(wave, prior)
    hold = [_reply(c, later, reply) for c in cases]
    hog = [_reply(c, later + (push['move'],), reply) for c in cases]
    if None in hold + hog:
        return None
    return dict(reply=reply, hold=hold, hog=hog,
                safe=all(h[0] <= a[0] and h[1] > a[1] for a, h in zip(hold, hog)))


def alternative(wave, plan, baseline, net, budget):
    start = wave.red[-1][0] + w.DELAY
    prior = tuple(m for m in plan if m[0] < start)
    cases = w.pair(wave, prior)
    def order(p, opts):
        if len(wave.red) == 1:
            return rank.sort(net, p, opts)
        remaining = plan[len(prior):]
        ranked = rank.sort(net, p, policy.followups(p, opts, remaining))
        return list(dict.fromkeys([(), remaining, *ranked]))
    rows = search.explore(cases, budget, order)
    option = choose(cases, rows, baseline)
    if option:
        option['pair'] = tuple(audit.replay(wave, option['plan'], seat, option['push'])
                               for seat in (0, 1))
        option['challenge'] = challenge(wave, option['plan'], option['push'])
    return option
