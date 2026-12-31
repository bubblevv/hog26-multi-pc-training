"""Passive elixir lost at the cap. Diagnostic only, never an actor input."""

SINGLE = 1000 / 56
CAP = 10000


def fee_overflow(before, after, ticks, spend=0, regen=SINGLE):
    """Approximate the capped fraction of a step, using recorded milli-elixir."""
    if ticks < 0 or not 0 <= before <= CAP or not 0 <= after <= CAP or spend < 0 or regen <= 0:
        raise ValueError("费用溢出输入无效")
    if after < CAP:
        return 0.
    return max(0., before - spend + regen*ticks - CAP)


def losses(state, after, commands):
    """Return passive milli-elixir lost by engine seat during one interval.

    Single-card simulations stay in single elixir. Full matches use 5/10 tick
    decisions aligned with the engine's rate boundaries at 2400 and 4800.
    Ignore the non-playable tiebreak and any excess from bonus elixir grants.
    """
    end = state['regular_ticks'] + state['overtime_ticks']
    ticks = min(end, after['tick']) - state['tick']
    lost = [0., 0.]
    if ticks <= 0:
        return lost
    for side, player in enumerate(after['players']):
        if player['elixir_milli'] < CAP:
            continue
        before = state['players'][side]
        spent = 0
        for owner, slot, *_ in commands:
            if owner == side:
                # Slot 4 is the active Musketeer ability. Cost is in abilities[2].
                cost = before['abilities'][0][2] if slot == 4 else before['hand_costs'][slot]
                spent += cost * 1000
        lost[side] = fee_overflow(before['elixir_milli'], CAP, ticks, spent,
                                  SINGLE * state['elixir_rate'])
    return lost
