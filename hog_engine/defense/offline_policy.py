"""Train a small decision tree from measured PC actions, without hidden cards."""
from collections import defaultdict
from dataclasses import dataclass
from itertools import permutations

from . import data, offline_options as op, waves as w

CARDS = frozenset(range(8))
RESPONSE_MANA = 7977  # 7.602 starting elixir, observed 21 ticks later
REFILL = 20


def opening_key(hand, draw):
    if (len(hand) != 4 or any(type(k) != int or k not in CARDS for k in (*hand, draw))
            or len({*hand, draw}) != 5):
        raise ValueError('开局手牌或下一张无效')
    return ''.join(map(str, sorted(hand))) + str(draw)


def refill_ticks(plan):
    """First tick the sixth and then the seventh card can be played."""
    sixth = max(plan[0][0]+1+REFILL, plan[1][0]+1)
    return sixth, max(sixth+REFILL, plan[2][0]+1)


def possible(plan, hand, fifth, sixth, seventh):
    if not plan:
        return True
    if plan[0][1] not in hand or len(set(m[1] for m in plan)) != len(plan):
        return False
    visible = {*hand, fifth}
    for i, (at, k, *_xy) in enumerate(plan):
        if k in visible:
            continue
        if i < 2:
            return False
        ready6, ready7 = refill_ticks(plan)
        if k == sixth and at >= ready6:
            continue
        if k == seventh and i == 3 and at >= ready7:
            # Require a visible preview before the last refill. Do not use
            # the eighth card or infer the seventh from another player's data.
            if plan[2][0]+1 < ready7:
                continue
        return False
    return True


def score(item):
    plan, loss = item
    return max(loss), sum(loss), sum(w.COST[m[1]] for m in plan), len(plan), plan


def branch_score(leaves):
    items = list(leaves.values())
    return (max(max(v) for _, v in items), sum(sum(v) for _, v in items),
            sum(score(row)[2] for row in items), sum(len(p) for p, _ in items),
            tuple(p for p, _ in items))


def safe(item, previous):
    # Never trade a tower hit on one seat for a better average. Only spend
    # more if at least one seat actually benefits on this branch.
    return (all(a <= b for a, b in zip(item[1], previous[1], strict=True)) and
            (item[1] != previous[1] or score(item)[2] <= score(previous)[2]))


def fit_opening(rows, hand, fifth):
    """Use the same first tap across six orders, same first three across two.

    Each deeper policy is compared to the shallower one on every permutation.
    The comparator is trained on the same candidates and can use the fifth card.
    """
    unknown = sorted(CARDS - set(hand) - {fifth})
    pairs = list(permutations(unknown, 2))
    visible = set(hand) | {fifth}
    allowed = [(plan, loss) for plan, loss in rows if not plan or plan[0][1] in hand]
    static = min((r for r in allowed if all(m[1] in visible for m in r[0])), key=score)
    baseline = dict.fromkeys(pairs, static)
    if score(static)[:3] <= (0, 0, 1):
        return [baseline]*3
    choices = defaultdict(lambda: defaultdict(list))
    for item in allowed:
        plan, _ = item
        if not plan or not safe(item, static):
            continue
        for a, b in pairs:
            if possible(plan, hand, fifth, a, b):
                choices[plan[:1]][a, b].append(item)

    policies = [baseline]
    for depth in (6, 7):
        incumbent = policies[-1]
        options = [incumbent]
        for by_pair in choices.values():
            if len(by_pair) != len(pairs):
                continue
            candidate = {}
            for a in unknown:
                keys = [p for p in pairs if p[0] == a]
                # A sixth-card response must be identical for both seventh
                # cards. With a second reveal only the fourth tap may vary.
                family = defaultdict(dict)
                for key in keys:
                    for item in by_pair[key]:
                        if not safe(item, incumbent[key]):
                            continue
                        prefix = item[0][:3] if depth == 7 else item[0]
                        group = family[prefix]
                        if key not in group or score(item) < score(group[key]):
                            group[key] = item
                valid = [g for g in family.values() if len(g) == 2]
                if not valid:
                    break
                candidate.update(min(valid, key=branch_score))
            if len(candidate) == 6:
                options.append(candidate)
        policies.append(min(options, key=branch_score))
    return policies


def compress(leaves, offset=0):
    plans = {p for p, _ in leaves.values()}
    if len(plans) == 1:
        return next(iter(plans))[offset:], {}
    if offset not in (0, 1):
        raise ValueError('策略试图读取第八张')
    end, index = (1, 0) if offset == 0 else (3, 1)
    prefixes = {p[:end] for p in plans}
    if len(prefixes) != 1 or len(next(iter(prefixes))) != end:
        raise ValueError('首手或过牌动作依赖未亮明的牌')
    children = {}
    for k in sorted({p[index] for p in leaves}):
        child = {key: row for key, row in leaves.items() if key[index] == k}
        children[str(k)] = compress(child, end)
    return next(iter(prefixes))[offset:], children


def fit(labels):
    result = {}
    for topic, lanes in labels.items():
        tables = []
        for raw in lanes:
            rows = data.tuples(raw)
            entries = {}
            for hand in w.HANDS:
                for fifth in sorted(CARDS-set(hand)):
                    policies = fit_opening(rows, hand, fifth)
                    entries[opening_key(hand, fifth)] = [compress(p) for p in policies]
            tables.append(entries)
        result[topic] = tables
        print('fit', topic, *(len(r) for r in tables), flush=True)
    return result


@dataclass(frozen=True)
class Decision:
    actions: tuple
    branches: dict
    played: tuple
    visible: frozenset

    @property
    def observe_at(self):
        if not self.branches:
            return None
        if len(self.played) == 1:
            return self.played[0][0]+1
        return max(self.played[-1][0]+1, refill_ticks(self.played)[0])

    def resume(self, tick, hand, next_card, mana):
        if (not self.branches or tick != self.observe_at or type(next_card) is not int
                or next_card in self.visible or next_card not in CARDS or
                str(next_card) not in self.branches or
                len(set(hand)) != len(hand) or any(type(k) is not int for k in hand) or
                set(hand) != self.visible - {m[1] for m in self.played}):
            return None
        return decision(self.branches[str(next_card)], self.played,
                        self.visible | {next_card}, tick, mana)


def decision(tree, prior, visible, tick, mana):
    actions, branches = tree
    actions = data.tuples(actions)
    if type(mana) is not int or not 0 <= mana <= 10000:
        return None
    seen = {m[1] for m in prior}
    for at, card, x, y in actions:
        if (at < tick or card in seen or card not in visible or
                not 0 <= x < 18 or not 0 <= y < 32):
            return None
        # Conservative check in milli-elixir, followed by a live receipt
        # on every tap. Natural recovery is 1000/56 per tick.
        mana = min(10000, mana + (at-tick)*1000//56) - 1000*w.COST[card]
        if mana < 0:
            return None
        tick = at
        seen.add(card)
    return Decision(actions, branches, prior+actions, visible)


def respond(model, public, depth=7):
    """A single confirmed PC opening. No deck order, test index, seed or seat."""
    if (public.played or public.tick != w.DELAY or public.ready != public.tick
            or public.mana != RESPONSE_MANA or depth not in (5, 6, 7)):
        return None
    try:
        key = opening_key(public.hand, public.next_card)
    except ValueError:
        return None
    for topic, lanes in model.items():
        for right in (False, True):
            if public.seen != op.wave(topic, right, (), 0).red:
                continue
            tree = lanes[right][key][depth-5]
            if tree[0] and tree[0][0][1] not in public.hand:
                return None
            return decision(tree, (), frozenset((*public.hand, public.next_card)),
                            public.tick, public.mana)
    return None
