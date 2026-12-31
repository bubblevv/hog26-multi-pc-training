"""A learned response table for the offline four-card drills.

The table transfers measured plans between hands via subset and resource
constraints. Prediction sees just an observed attack, four cards, mana and
reaction time. There is no simulation, peeking at draws or search in predict().
"""
from collections import defaultdict
from ctypes import c_float
from functools import lru_cache
import json

from defense import DECK, OUT, a

DIR = OUT / "learned"
MODEL = DIR / "policy.json"
COST = {c: a.CARDS[a.name(c)]["cost"] for c in DECK}
BITS = {c: 1 << i for i, c in enumerate(DECK)}
RATE = c_float(1 / 28).value


def route(rows):
    return tuple(tuple(row) for row in rows)


def mask(cards):
    bits = 0
    for c in cards:
        bits |= BITS[c]
    return bits


@lru_cache(maxsize=65536)
def regen(mana, ticks):
    # Reproduce single-precision rounding at the affordability boundary.
    for _ in range(ticks):
        if mana >= 10:
            return 10.0
        mana = c_float(mana + RATE).value
    return min(mana, 10.0)


def affordable(plan, start):
    t = 0
    mana = start
    for tick, c, _, _ in plan:
        mana = regen(mana, tick-t)
        if mana < COST[c]:
            return False
        mana -= COST[c]
        t = tick
    return True


@lru_cache(maxsize=32768)
def requirements(plan):
    cards = [c for _, c, _, _ in plan]
    if len(set(cards)) != len(cards) or len(cards) > 4:
        raise ValueError("A drill may use each opening card only once")
    if any(t < 1 or not (0 <= x <= 17 and 0 <= y <= 33) for t, _, x, y in plan):
        raise ValueError("Invalid move")
    if any(a[0]+10 > b[0] for a, b in zip(plan, plan[1:])):
        raise ValueError("Moves too close")
    total = 0
    minimum = 0
    for tick, c, _, _ in plan:
        total += COST[c]
        minimum = max(minimum, total - tick//28)
    while minimum <= 10 and not affordable(plan, minimum):
        minimum += 1
    return mask(cards), minimum, plan[0][0] if plan else 999, total


def overflow(plan, end):
    # In units of ticks, relative to starting at ten. The maximum prefix
    # excess is lost to the cap even if a card is played later.
    spent = peak = 0
    for t, c, _, _ in plan:
        peak = max(peak, t-28*spent)
        spent += COST[c]
    return max(peak, end-28*spent)


def outcome(r):
    return tuple(r[k] for k in ("damage", "remaining", "hostileHP", "friendlyHP", "end"))


class Option:
    __slots__ = ("plan", "value", "bits", "minimum", "first", "spent", "peak", "loss")

    def __init__(self, plan, value):
        self.plan = plan
        self.value = value
        self.bits, self.minimum, self.first, self.spent = requirements(plan)
        damage, left, hp, friendly, end = value
        self.peak = overflow(plan, end)
        self.loss = damage + (1500+min(3000, hp) if left else 0) + 16*self.spent

    def score(self, start):
        leak = max(0, self.peak - 28*(10-start))
        return (self.loss*28 + min(15*28, leak*5), self.value[0], self.spent,
                leak, -self.value[3], self.value[4], self.plan)


class Policy:
    def __init__(self):
        self.table = defaultdict(dict)

    def add(self, wave, plan, value):
        by_plan = self.table[wave]
        if plan in by_plan:
            if by_plan[plan].value != value:
                raise ValueError(f"Inconsistent observation for {wave} {plan}")
            return
        by_plan[plan] = Option(plan, value)

    def observe(self, q, r):
        plan = route(r["plan"])
        if r["damage"] > 13312 or not set(x[1] for x in plan).issubset(q.order[:4]):
            raise ValueError(f"Invalid training response {q.tag}")
        self.add(q.wave, plan, outcome(r))

    def choose(self, wave, hand, start, react, *, fixed=(), until=0):
        bits = mask(hand)
        if bits.bit_count() != 4 or len(hand) != 4:
            raise ValueError("Expected four distinct visible cards")
        best = None
        key = None
        for opt in self.table.get(wave, {}).values():
            if opt.minimum > start or opt.first < react or opt.bits & ~bits:
                continue
            if until and tuple(m for m in opt.plan if m[0] < until) != fixed:
                continue
            score = opt.score(start)
            if best is None or score < key:
                best, key = opt, score
        return best

    def predict(self, seen, hand, start, react):
        """Call again after observing another attack. Never change past actions."""
        if not seen:
            return ()
        if len(seen) > 1:
            prev = self.predict(seen[:-1], hand, start, react)
            until = seen[-1][0]+react
            prefix = tuple(m for m in prev if m[0] < until)
        else:
            prefix, until = (), 0
        opt = self.choose(seen, hand, start, react, fixed=prefix, until=until)
        # On an unknown follow-up stop committing new resources, retaining
        # only the irrevocable part of the earlier decision.
        return opt.plan if opt else prefix

    def decide(self, q):
        return self.predict(q.wave, q.order[:4], q.start, q.react)

    def pareto(self):
        """Remove dominated plans without deleting distinct combo prefixes."""
        for wave, options in self.table.items():
            horizon = wave[-1][0]+14 if len(wave)>1 else 0
            prefixes = defaultdict(list)
            keep = {}
            for r in sorted(options.values(), key=lambda o: (o.loss, o.peak, o.score(10))):
                prefix = tuple(m for m in r.plan if m[0]<horizon)
                for z in prefixes[prefix]:
                    if z.bits & ~r.bits or z.minimum > r.minimum or z.first < r.first:
                        continue
                    if z.loss + 15 < r.loss or (z.peak <= r.peak and z.score(0) <= r.score(0)):
                        break
                else:
                    keep[r.plan] = r
                    prefixes[prefix].append(r)
            self.table[wave] = keep

    def export(self, meta):
        return dict(version=1, meta=meta, deck=DECK, table=[
            [wave, [[plan, opt.value] for plan, opt in sorted(items.items())]]
            for wave, items in sorted(self.table.items())])

    @classmethod
    def load(cls, path=MODEL):
        data = json.loads(path.read_bytes())
        if data["version"] != 1 or tuple(data["deck"]) != DECK:
            raise ValueError("Wrong response table")
        self = cls()
        for wave, rows in data["table"]:
            for plan, value in rows:
                self.add(route(wave), route(plan), tuple(value))
        return self

