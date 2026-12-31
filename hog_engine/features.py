"""Shared causal history features for sparse human replays and the simulator."""
import numpy as np

import arena
from prepare import DECK

ORDER = tuple(DECK["cards"])
OPPONENT = dict(zip(ORDER, arena.IDS))
OPPONENT.update({
    "knight": 0, "giant": 2, "mini-pekka": 5, "bomber": 9, "valkyrie": 10,
    "pekka": 13, "royal-giant": 18, "inferno-tower": 28, "zap": 29,
    "rocket": 30, "minions": 41, "baby-dragon": 44, "princess": 61,
    "flying-machine": 67, "witch": 71, "electro-spirit": 75, "guards": 76,
    "royal-recruits": 77, "royal-hogs": 82, "goblin-cage": 97,
    "barbarian-barrel": 101, "goblin-barrel": 109, "goblin-gang": 112,
})
# Unknown, no prior opponent play, then recognized cards.
ENEMY_INDEX = np.zeros(max(OPPONENT.values())+3, dtype=int)
ENEMY_INDEX[1] = 1
ENEMY_INDEX[np.array(list(OPPONENT.values()))+2] = np.arange(len(OPPONENT))+2
AGE = np.array([5, 10, 20, 35, 50, 75, 100, 150])
HISTORY = 32 + len(OPPONENT) + 2 + 2*(len(AGE)+1) + 5
INPUTS = HISTORY + 6 + 1 + 16 + 16


def history_features(history):
    # tick, most recent four own cards (1..8), own tick and x,
    # last enemy id (-1 unseen, -2 unknown), enemy tick and x. Clock in 10 Hz.
    n = len(history)
    x = np.zeros((n, HISTORY), np.float32)
    rows = np.arange(n)
    tick = history[:, 0]
    for i in range(4):
        card = history[:, 1+i].astype(int)
        known = card > 0
        x[rows[known], i*8 + card[known]-1] = 1
    ids = history[:, 7].astype(int)+2
    # The larger December catalog can reveal a card outside the classic vocabulary.
    enemy = ENEMY_INDEX[np.where((ids >= 0) & (ids < len(ENEMY_INDEX)), ids, 0)]
    x[rows, 32+enemy] = 1
    start = 32 + len(OPPONENT) + 2
    for i, col in enumerate((5, 8)):
        age = np.searchsorted(AGE, tick-history[:, col])
        x[rows, start + i*(len(AGE)+1) + age] = 1
        x[:, -5+i] = np.where(history[:, col] < 0, 0, np.sign(history[:, col+1]-8.5))
    x[:, -3] = tick/3000
    x[:, -2] = tick >= 1200
    x[:, -1] = tick >= 1800  # overtime, independent of the regeneration schedule
    return x


def encode(view):
    """One player's public state + own hand. The rule agent supplies a soft prior."""
    x = np.empty((len(view), INPUTS), np.float32)
    x[:, :HISTORY] = history_features(view["history"])
    x[:, HISTORY:] = np.column_stack((
        view["hp"] / np.array([6144, 3584, 3584]*2, np.float32),
        view["elixir"]/10, view["hand"], view["next"],
        np.minimum(view["lanes"].reshape(len(view), 16), 3),
    ))
    bias = np.where(view["mask"] > 0, np.float32(0), np.float32(-1e9))
    # A marginal suggestion is easy to override. An urgent defense is harder
    # to delay. Falling back to waiting becomes costly near the elixir cap.
    guide = view["guide"].astype(int)
    bias[:, 0] += 1.4 - 3*np.clip(view["elixir"]-9, 0, 1)
    strength = np.where(guide == 0, 4., 2.6 + 1.7*np.minimum(view["priority"], 2))
    bias[np.arange(len(view)), guide] += strength
    return x, bias
