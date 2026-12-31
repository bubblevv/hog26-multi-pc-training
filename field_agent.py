"""Score observed frames with the trained 2.6 worker. No device input."""
from dataclasses import dataclass
import math
import os
import subprocess

import arena
from setup_arena import LIB


EXE = LIB / ("field_policy.exe" if os.name == "nt" else "field_policy")
COST = dict(zip(arena.IDS, arena.COST))
INT_MAX = (1 << 31) - 1
NO_PLAY = -1000  # Initial lastPlay and lastPush in hog_cpu.cpp


@dataclass(frozen=True)
class Action:
    card: int
    x: float
    y: float
    score: float


def _hand(cards, elixir):
    # Unknown and ambiguous IDs cannot be mapped back to a unique card.
    ids = [c.id for c in cards if c.id in COST]
    hand = list(dict.fromkeys(map(int, ids)))
    playable = {int(c.id) for c in cards if c.id in COST and ids.count(c.id) == 1
                and c.ready and COST[c.id] <= elixir}
    if len(hand) > 4 or not playable:
        return None
    # setHand requires four distinct deck IDs. The scorer checks for Hog
    # even in masked slots, so a placeholder must never introduce Hog.
    hand += [cid for cid in arena.IDS if cid != 15 and cid not in hand][:4-len(hand)]
    blocked = sum(1 << i for i, cid in enumerate(hand) if cid not in playable)
    return hand, blocked, playable


def _tick(value):
    if not 0 <= value <= INT_MAX + NO_PLAY or int(value) != value:
        raise ValueError("expected elapsed deciseconds")
    return int(value)


def _board(hp, bodies):
    # Validate the entire frame before writing. A truncated row would make
    # the stream parser wait for the next observation to fill missing fields.
    if len(hp) != 4 or any(not 0 <= h <= 3584 or int(h) != h for h in hp):
        raise ValueError("expected four princess tower HP values")
    if len(bodies) > 100:
        raise ValueError("too many markers")
    result = [*map(int, hp), len(bodies)]
    for team, x, y, health, kind in bodies:
        if (team not in (0, 1) or kind not in (0, 1, 2)
                or not 0 <= x <= 17 or not 0 <= y <= 33
                or not 1 <= health <= INT_MAX or int(health) != health):
            raise ValueError("invalid unit marker")
        result.extend((int(team), float(x), float(y), int(health), int(kind)))
    return result


class Policy:
    """Use one context per match. Times are deciseconds from match start."""
    def __init__(self, lane=(84 >> 2) & 1):
        # Same seat-0 lane tie-break as hog_cpu.cpp with the worker's seed.
        if lane not in (0, 1):
            raise ValueError("lane must be 0 or 1")
        self.lane = int(lane)
        self._proc = None

    def __enter__(self):
        if self._proc is not None:
            raise RuntimeError("policy is already running")
        model = arena.load_policy(arena.OUT / "hog26_03", "g0084")
        if model["generation"] != 84:
            raise ValueError("expected generation 84")
        if not EXE.is_file():
            raise FileNotFoundError("Build the policy worker with python build_field.py")
        self.last_play = self.last_push = NO_PLAY
        self._proc = subprocess.Popen(
            [str(EXE)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            text=True, encoding="ascii",
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
        try:
            if self._request(arena.serial(model["weights"])) != "ready":
                raise RuntimeError("field worker handshake failed")
        except BaseException:
            self.__exit__(None, None, None)
            raise
        return self

    def __exit__(self, *args):
        p, self._proc = self._proc, None
        if p is not None:
            try:
                p.communicate(timeout=2)
            except subprocess.TimeoutExpired:
                p.kill()
                p.communicate()

    def _request(self, line):
        p = self._proc
        p.stdin.write(line + "\n")
        p.stdin.flush()
        reply = p.stdout.readline()
        if not reply:
            raise RuntimeError("field worker closed its output")
        return reply.strip()

    def choose(self, tick, elixir, cards, hp, bodies) -> Action | None:
        """Return a proposal without committing. HP order is ours L/R, theirs L/R."""
        if self._proc is None:
            raise RuntimeError("use Policy as a context manager")
        tick = _tick(tick)
        if not 0 <= elixir <= 10:
            raise ValueError("expected 0 to 10 elixir")
        slots = _hand(cards, elixir)
        if slots is None:
            return None
        hand, mask, playable = slots
        row = [tick, self.last_play, self.last_push, self.lane, float(elixir),
               *hand, mask, *_board(hp, bodies)]
        reply = self._request(" ".join(map(str, row)))
        if reply == "-1 0 0 0":
            return None
        card, x, y, score = reply.split()
        a = Action(int(card), float(x), float(y), float(score))
        if (a.card not in playable or not 0 <= a.x <= 17 or not 0 <= a.y <= 33
                or not math.isfinite(a.score) or a.score <= 0):
            raise RuntimeError(f"invalid field action: {reply!r}")
        return a

    def commit(self, tick, action: Action):
        """Record the deployment tick only after the caller confirms success."""
        if self._proc is None:
            raise RuntimeError("use Policy as a context manager")
        tick = _tick(tick)
        if tick < self.last_play or action.card not in COST:
            raise ValueError("invalid deployment")
        self.last_play = tick
        if action.card == 15:
            self.last_push = tick
