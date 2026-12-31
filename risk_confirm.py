"""Confirm one observed 2.6 play without issuing inputs or retaining state."""
from arena import IDS, COST


_COST = dict(zip(IDS, COST))
_BAR_ERROR = .32  # combined before/after read error, in elixir
_MAX_DELAY = 7    # deciseconds from the before frame to actual charge


def _valid(frame):
    if not isinstance(frame, dict) or frame.get("band") is not True:
        return False
    tick, mana, hand = frame.get("tick"), frame.get("elixir"), frame.get("hand")
    if "match_id" in frame:
        key = frame["match_id"]
        if not ((type(key) is int and key >= 0) or (type(key) is str and key.strip())):
            return False
    return (type(tick) is int and 0 <= tick < 3000 and
            type(mana) in (int, float) and 0 <= mana <= 10 and
            isinstance(hand, (list, tuple)) and len(hand) == 4 and
            all(type(c) is int and c in _COST for c in hand) and len(set(hand)) == 4)


def _generated(tick):
    # Same phase boundaries as the December readout, including the first
    # accelerated tick. Subtraction works across changes in generation rate.
    return (tick + max(0, tick - 1199) + max(0, tick - 2399)) / 28


def confirmed(before, after, card, dt) -> bool:
    """Accept a unique replacement AND a plausible elixir debit.

    Both observations need hand (four base IDs), elixir, tick (elapsed
    deciseconds), and band (actual visible bar). Supply the same match_id on
    each frame, or scope the pending action strictly to one match. dt is the
    elapsed seconds between captures. Sample repeatedly at 0.45–1.6 s and
    discard the pending action on a screen transition or after 2.8 s.
    A False result is inconclusive and never a reason to repeat an input.
    """
    if not (_valid(before) and _valid(after) and type(card) is int and
            type(dt) in (int, float) and .12 <= dt <= 2.8):
        return False
    start, end = before["tick"], after["tick"]
    if (before.get("match_id") != after.get("match_id") or
            end <= start or abs((end-start)/10 - dt) > .35):
        return False
    # Four unique cards on both sides imply exactly one new arrival.
    if set(before["hand"]) - set(after["hand"]) != {card}:
        return False
    old, new, cost = before["elixir"], after["elixir"], _COST[card]
    if old < cost:
        return False
    gain = _generated(end) - _generated(start)
    # No discernible debit, e.g. a one-cost cycle which has already refilled.
    if min(10., old + gain) - new <= _BAR_ERROR:
        return False
    # At the cap, regeneration before the charge may be wasted. Bound that
    # loss by the charge delay instead of assuming a full interval at cap.
    early_gain = _generated(min(end, start + _MAX_DELAY)) - _generated(start)
    lost = max(0., old + early_gain - 10.)
    expected = old + gain - cost
    return (min(10., expected - lost) - _BAR_ERROR <= new <=
            min(10., expected) + _BAR_ERROR)
