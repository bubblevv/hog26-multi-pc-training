"""Read-only scoring of one 2.6 observation with a frozen December policy.

Ticks are deciseconds since the start, team 0 is our side. Events must be
confirmed deployments or skill uses, never detections. Only prior events enter
the model. A proposal has no side effects and is not a confirmed deployment.
"""
from collections import Counter
from contextlib import AbstractContextManager
import math
import os
import subprocess

from dec_arena import BASE, CARDS, FORMS, INTERNAL, name, serial, teacher_data
from dec_eval import BEST, locked
from field_agent import COST, _board


def _int(value, lo, hi):
    if type(value) is not int or not lo <= value <= hi:
        raise ValueError("invalid integer")
    return value


def _number(value, lo, hi):
    if type(value) not in (float, int) or not lo <= value <= hi:
        raise ValueError("invalid numeric field")
    return float(value)


def _rate(t):
    # Same phase boundaries as december::Readout, in units of 1/28 elixir.
    return t + max(0, t - 1199) + max(0, t - 2399)


def _cost(event, card, previous):
    if "cost" in event:
        value = _number(event["cost"], 0, 10)
        return value, value
    if event.get("ability"):
        return 1, 3
    if card == "mirror":
        return (2, 10) if previous is None else tuple(min(10, v+1) for v in previous)
    if card == "spirit-empress":
        return 3, 6
    value = CARDS[card]["cost"]
    return value, value


def _cycle_length(card):
    # In the pinned simulation all 41 registered evolutions grant one use.
    # A confirmed evolved deployment anchors the next countdown. Plain card
    # IDs, detections and deck membership alone say nothing about activation.
    if "ev1" not in CARDS[card]["sim"]:
        return None
    return 2 if card == "executioner" else 3


def _history(frame):
    tick = _int(frame["tick"], 0, 2999)
    form = _int(frame["form"], 0, 2)
    complete = frame.get("complete_history", True)
    if type(complete) is not bool:
        raise ValueError("unknown history status")
    # One deployment per side at a given tick. Collapse repeated reports of
    # one event, but reject inconsistent reports instead of double spending.
    ledger = {}
    for event in frame.get("events", ()):
        if event.get("confirmed", True) is not True:
            continue
        at = _int(event["tick"], 0, 2999)
        if at >= tick:
            continue
        team = _int(event["team"], 0, 1)
        ability = event.get("ability", False)
        if type(ability) is not bool:
            raise ValueError("unknown event type")
        if "evolved" in event and (type(event["evolved"]) is not bool or
                                    (ability and event["evolved"])):
            raise ValueError("invalid evolution evidence")
        key = at, team, ability
        if ledger.setdefault(key, event) != event:
            raise ValueError("conflicting observations")

    low = high = 6.
    previous = None
    last = 0
    cycle = {}
    reliable = complete
    since_evolved = {}
    counts = Counter()
    own, enemy = [], []
    for (at, team, ability), event in sorted(ledger.items()):
        card = event.get("card")
        if type(card) is int:
            card = name(card)
        if not ability and card not in CARDS:
            raise ValueError("unknown card played")
        if team == 0:
            if not ability:
                if BASE.get(card) not in COST:
                    raise ValueError("foreign card in own history")
                counts[card] += 1
                own.append((at, BASE[card]))
            continue
        minimum, maximum = _cost(event, card, previous)
        gain = (_rate(at) - _rate(last)) / 28
        if min(10., high+gain) + 1e-6 < minimum:
            reliable = False
        low = max(0., min(10., low + gain) - maximum)
        high = max(0., min(10., high + gain) - minimum)
        last = at
        if not ability:
            if cycle.get(card,0)>0 or (card not in cycle and len(cycle)>=8):
                reliable = False
            if event.get("evolved"):
                since_evolved[card] = 0
            elif card in since_evolved and since_evolved[card] is not None:
                since_evolved[card] += 1
                period = _cycle_length(card)
                if period and since_evolved[card] % period == 0 and event.get("evolved") is False:
                    since_evolved[card] = None
            previous = minimum, maximum
            enemy.append((at, BASE.get(card, -1)))
            cycle = {k: max(0, v-1) for k, v in cycle.items()}
            cycle[card] = 4
    if max(len(own), len(enemy)) > 1000:
        raise ValueError("too many events")
    gain = (_rate(tick) - _rate(last)) / 28
    mana = [min(10., low+gain), min(10., high+gain)] if reliable else None
    # Both December loadouts with evolutions use Cannon and Skeletons.
    # Each has two regular deployments followed by one evolved deployment.
    evolved = {name(i): (counts[name(i)] % 3 == 2 if complete else None)
               for i in FORMS[form] if INTERNAL[i][1] == "ev1"}
    next_enemy = {}
    for card,n in since_evolved.items():
        period = _cycle_length(card)
        next_enemy[card] = ((n+1)%period==0 if reliable and period and n is not None else None)
    state = dict(mana=mana, cycle=cycle if reliable else {}, evolved_next=evolved,
                 enemy_evolved_next=next_enemy, enemy_history_reliable=reliable)
    # Do not let the native card scorer infer a building or air cycle from
    # a history that the public context has already rejected.
    return state, own, enemy if reliable else []


def context(frame):
    """Estimate resources and rotation. Only confirmed events may set evolved=True."""
    return _history(frame)[0]


def _units(units, hp):
    if len(units) > 100:
        raise ValueError("too many units")
    markers = []
    ids = []
    for unit in units:
        u = unit if isinstance(unit, dict) else vars(unit)
        team = _int(u["team"], 0, 1)
        if u["kind"] is None:
            if team == 1:
                raise ValueError("unknown enemy")
            continue
        markers.append([team, _number(u["x"], 0, 17), _number(u["y"], 0, 33),
                        _int(u["hp"], 1, 2**31-1), _int(u["kind"], 0, 2)])
        ids.append(BASE.get(u.get("card"), -1))
    row = _board([_int(h, 0, 3584) for h in hp], markers)
    values = row[:5]
    for i, cid in enumerate(ids):
        values.extend(row[5+5*i:10+5*i])
        values.append(cid)
    return values


def prepare(frame):
    """Validate the full frame before writing any data to the native process."""
    state = None
    try:
        if frame.get("board", True) is not True:
            raise ValueError("no board")
        state, own, enemy = _history(frame)
        if own and frame["tick"] - own[-1][0] < 10:
            raise ValueError("cooldown")
        lane = _int(frame.get("lane", 1), 0, 1)
        elixir = _number(frame["elixir"], 0, 10)
        hand = frame["hand"]
        if len(hand) != 4 or len(set(hand)) != 4 or any(
                type(i) is not int or i not in COST for i in hand):
            raise ValueError("invalid hand")
        ready = frame.get("ready", hand)
        if any(type(i) is not int or i not in hand for i in ready):
            raise ValueError("invalid ready list")
        allowed = [i for i in hand if i in ready and COST[i] <= elixir]
        if not allowed:
            raise ValueError("no affordable ready card")
        blocked = sum(1 << j for j, i in enumerate(hand) if i not in allowed)
        # Disable the elixir-lead feature when a skill, form or gap makes
        # spending ambiguous. The score never uses hidden opponent elixir.
        mana = state["mana"]
        estimate = mana[0] if mana and mana[0] == mana[1] else -1
        row = [frame["tick"], frame["form"], lane, elixir, estimate,
               *hand, blocked, *_units(frame["units"], frame["hp"])]
        for history in (own, enemy):
            row.append(len(history))
            for entry in history:
                row.extend(entry)
        return dict(context=state, proposal=None, reason=None, allowed=allowed,
                    line=" ".join(map(str, row)))
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        return dict(context=state, proposal=None,
                    reason=str(exc) if isinstance(exc, ValueError) else "invalid observation")


class Observer(AbstractContextManager):
    """Reuse one worker. All history is supplied by each independent frame."""

    def __init__(self, weights=None):
        values = locked(BEST)["weights"] if weights is None else weights
        self.weights = serial(tuple(float(w) for w in values))
        self.proc = None

    def __enter__(self):
        from build_observer import EXE, verify
        if self.proc is not None:
            raise RuntimeError("observer already running")
        verify()
        payload = teacher_data() + self.weights
        self.proc = subprocess.Popen(
            [str(EXE)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            text=True, encoding="ascii",
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
        try:
            if self._request(payload) != "ready":
                raise RuntimeError("observer handshake failed")
        except BaseException:
            self.__exit__(None, None, None)
            raise
        return self

    def __exit__(self, *args):
        p, self.proc = self.proc, None
        if p is not None:
            try:
                p.communicate(timeout=3)
            except subprocess.TimeoutExpired:
                p.kill()
                p.communicate()

    def _request(self, line):
        self.proc.stdin.write(line + "\n")
        self.proc.stdin.flush()
        reply = self.proc.stdout.readline()
        if not reply:
            raise RuntimeError("observer closed its output")
        return reply.strip()

    def score(self, frame):
        if self.proc is None:
            raise RuntimeError("use Observer as a context manager")
        result = prepare(frame)
        if result["reason"]:
            return result
        reply = self._request(result.pop("line"))
        allowed = result.pop("allowed")
        if reply in ("error", "-1 0 0 0"):
            result["reason"] = "native rejection" if reply == "error" else "wait"
            return result
        raw, *values = reply.split()
        cid = int(raw)
        x, y, score = map(float, values)
        if (cid not in allowed or not 0 <= x <= 17 or not 0 <= y <= 33
                or not math.isfinite(score) or score <= 0):
            raise RuntimeError(f"invalid observer response {reply!r}")
        result["proposal"] = dict(id=cid, x=x, y=y, score=score)
        return result
