"""Paired matchmaking, collection of full trajectories and promotion matches."""
from collections import defaultdict
from dataclasses import dataclass
import random

import numpy as np

import arena
from .env import MOVES, result_rows
from .features import INPUTS, encode
from .learning import forward, log_probs, sample

STEPS = 600
RULES = tuple(f"rule{i}" for i in range(len(arena.NAMES)))


@dataclass(frozen=True)
class Game:
    seed: int
    seat: int
    opponent: str

    def task(self):
        if self.opponent in RULES:
            return self.seed, self.seat, RULES.index(self.opponent), 0
        return self.seed, self.seat, 0, 1


def pair(seed, opponent):
    return [Game(seed, seat, opponent) for seat in (0, 1)]


def priority(results):
    # Beta(2,2) smoothing in score space, plus a floor for easy opponents.
    score = (2+sum((r+1)/2 for r in results))/(4+len(results))
    return .05 + (1-score)**2


def schedule(seed, update, pairs, rivals, results):
    """Keep self-play and fixed benchmarks represented even before PFSP has data."""
    rng = random.Random(f"hog-ppo:{seed}:{update}")
    first = 100_000 + (update-1)*999
    deals = rng.sample(range(first, first+999), pairs)
    pool = [*RULES[:3], *sorted(rivals)]
    weights = [priority(results.get(name, [])) for name in pool]
    games = []
    for i in range(pairs):
        if i % 4 == 0:
            name = "current"
        elif i % 4 == 1:
            name = RULES[(update-1+i//4) % 3]
        else:
            name = rng.choices(pool, weights)[0]
        games.extend(pair(deals[i], name))
    return games


def _record(events, frames, game, tick):
    for side in (0, 1):
        f = frames[0, side]
        if int(f["history"][5]) == tick:
            card, x, y, mana = map(float, f["event"])
            events.append(dict(tick=tick, side=side, card=arena.CARD_NAMES[int(card)],
                               card_id=int(card), x=x, y=33-y if game.seat else y,
                               elixir_before=round(mana, 3)))


def rewards(before, after, actions):
    change = after["hp"] - before["hp"]
    damage = change[:, :3].sum(axis=1) - change[:, 3:].sum(axis=1)
    leak = (actions == 0) & (before["elixir"] >= 9.999)
    return after["outcome"] + .15*damage/3584 - .005*leak


def play(env, actor, guide, games, rivals=None, rng=None, events=None):
    """With an RNG, sample on-policy actions and keep the exact log probabilities.

    Frozen opponents and all evaluation actors run greedily. The returned
    training tensors are time-major, padded only after a battle has ended.
    """
    n = len(games)
    train = rng is not None
    frames = env.reset([g.task() for g in games], guide)
    groups = defaultdict(list)
    for i, game in enumerate(games):
        if game.opponent not in RULES:
            groups[game.opponent].append(i)
    groups = {name: np.array(ids) for name, ids in groups.items()}
    batch = None
    if train:
        dims = (STEPS, n)
        x = np.zeros((*dims, INPUTS), "f4")
        bias = np.zeros((*dims, MOVES), "f4")
        chosen = np.zeros(dims, "i4")
        old = np.zeros(dims, "f4")
        reward = np.zeros(dims, "f4")
        done = np.ones(dims, bool)
        valid = np.zeros(dims, bool)
        batch = (x, bias, chosen, old, reward, done, valid)
    for t in range(STEPS):
        active = frames["done"][:, 0] == 0
        if not active.any():
            break
        actions = np.full((n, 2), -1, dtype="i4")
        if actor is not None:
            obs, offset = encode(frames[active, 0])
            logits = forward(actor, obs)[0]+offset
        if train:
            logp = log_probs(logits)
            a = sample(logp, rng)
            x[t, active], bias[t, active] = obs, offset
            valid[t], chosen[t, active] = active, a
            old[t, active] = logp[np.arange(len(a)), a]
            actions[active, 0] = a
        elif actor is not None:
            actions[active, 0] = logits.argmax(axis=1)
        for name, ids in groups.items():
            live = ids[active[ids]]
            if not len(live):
                continue
            other = actor if name == "current" else rivals[name]
            ox, ob = encode(frames[live, 1])
            scores = forward(other, ox)[0]+ob
            actions[live, 1] = (sample(log_probs(scores), rng) if train and name == "current"
                                else scores.argmax(axis=1))
        after = env.step(actions)
        if events is not None:
            _record(events, after, games[0], t*5)
        if train:
            reward[t, active] = rewards(frames[active, 0], after[active, 0], actions[active, 0])
            done[t] = after["done"][:, 0]
        frames = after
    return result_rows(frames), batch


def evaluate(env, actor, guide, games, rivals=None):
    results = []
    for start in range(0, len(games), 128):
        rows, _ = play(env, actor, guide, games[start:start+128], rivals)
        results.extend(rows)
    return results


def gate(env, actor, champion, guide, update, deals):
    """Challenger must win head-to-head and preserve the fixed benchmark score."""
    start = 1_000_000_000 + (update-1)*512
    duel = [g for i in range(deals) for g in pair(start+i, "champion")]
    fixed = [g for d in range(3) for i in range(deals)
             for g in pair(start+(d+1)*128+i, RULES[d])]
    challenger = evaluate(env, actor, guide, duel+fixed, {"champion": champion})
    reference = evaluate(env, champion, guide, fixed)
    direct = arena.stats(challenger[:len(duel)])["score"]
    bench = arena.stats(challenger[len(duel):])["score"]
    previous = arena.stats(reference)["score"]
    return dict(first_seed=start, deals=deals, games=len(challenger)+len(reference),
                duel=direct, benchmark=bench, previous=previous,
                promote=direct >= .55 and bench >= previous-.03)
