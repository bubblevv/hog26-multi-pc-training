"""Training-only deck census and causal, play-conditional human supervision."""
from array import array
from collections import Counter
from itertools import groupby

import numpy as np

from prepare import base
from teacher import checked
from . import features, learning, specialist as S
from .features import ORDER
from . import ladder as L

# One row per eligible own play. Compact until sampled to avoid a dense board-sized dataset.
COLS = 17
IDS = {k: v["id"] for k, v in S.CATALOG.items()}
STATIC = {k: list(L.CELLS[k]) + list(S.EXTRA[k]) for k in ORDER}
TARGET = {"hog-rider", "musketeer-hero", "ice-golem", "cannon-ev1",
          "skeletons-ev1", "ice-spirit", "fireball", "the-log"}


def extract(rows, part, stride, reveal_delay, exclude=()):
    if part not in ("train", "validation") or stride not in (5, 10) or not 0 <= reveal_delay <= 60:
        raise ValueError("专项训练仅接受训练或验证回放及有效时钟")
    pool, records = Counter(), array("f")
    for row in checked(rows, part):
        plays, shown = [], set()
        orientation, previous = 0, -1
        for tick, own, kind, raw, x, y in row["actions"]:
            if (type(tick) is not int or not previous <= tick <= 6000 or tick < 0 or own not in (0, 1)
                    or kind not in ("play_card", "activate_ability")):
                raise ValueError("回放时钟或动作错误")
            previous = tick
            if kind == "activate_ability":
                continue
            if not raw or x is None or y is None or not (0 <= x < 18000 and 0 <= y < 32000):
                raise ValueError("回放出牌缺少卡名或有效位置")
            key = base(raw)
            if own:
                if key not in ORDER:
                    raise ValueError("回放中有非速猪己方牌")
                if key not in ("fireball", "the-log"):
                    orientation += 1 if y >= 16000 else -1
            else:
                shown.add(key)
                tick += reveal_delay
            plays.append((tick, own, key, x//1000, y//1000))
        if part == "train":
            if tuple(sorted(shown)) in exclude:
                continue
            # Eight distinct observed base cards only. Never use a partial deck, nor feed it to the actor.
            if len(shown) == 8 and shown <= IDS.keys() and shown != set(ORDER):
                pool[tuple(sorted(shown))] += 1
            if row["result"] != 1:
                continue
        if not orientation:
            continue
        form = int(set(row["deck"]) == TARGET)
        mine, recent = [0]*4, [-1]*4
        own_t, own_x, enemy, enemy_t, enemy_x = -1000, 0, -1, -1000, 0
        plays.sort(key=lambda e: e[0])
        for window, batch in groupby(plays, key=lambda e: e[0]//stride):
            group = list(batch)
            labels = [e for e in group if e[1]]
            if len(labels) == 1:
                _, _, k, x, y = labels[0]
                pos = x, 31-y if orientation > 0 else y
                # No tower death timeline in these files. Supervise exact static hits only.
                tile = STATIC[k].index(pos) if pos in STATIC[k] else -1
                records.extend((window*stride/2, *mine, own_t, own_x, enemy, enemy_t, enemy_x,
                                *recent, form, ORDER.index(k), tile))
            for t, own, k, x, y in group:
                if own:
                    mine = [1+ORDER.index(k)] + mine[:3]
                    own_t, own_x = t/2, x
                else:
                    cid = IDS.get(k)
                    recent = [S.PUBLIC.get(cid, -1)] + recent[:3]
                    enemy, enemy_t, enemy_x = L.native.ENEMY.get(cid, -2), t/2, x
    return np.frombuffer(records, dtype="f4").reshape(-1, COLS), pool


def inputs(rows):
    x = np.zeros((len(rows), S.OBS), dtype="f4")
    x[:, :features.HISTORY] = features.history_features(rows[:, :10])
    # PUBLIC indices are small integers. Raw 8-digit card IDs would lose precision in float32.
    for age in reversed(range(4)):
        ids = rows[:, 10+age].astype(int)
        valid = ids >= 0
        if age == 0:
            x[valid, L.OBS + ids[valid]] = 1
        x[valid, L.OBS+len(S.PUBLIC)+ids[valid]] = 1-age/4
    x[:, -4] = rows[:, 14]
    return x, rows[:, 15].astype(int), rows[:, 16].astype(int)


def distribution(actor, rows):
    x, cards, tiles = inputs(rows)
    logits, hidden = learning.forward(actor, x)
    # Global actions are [wait, old 8x6, extra 8x6, skill]. Group by card for marginal loss.
    z = logits[:, 1:97].copy()
    z[:, 48:] -= 1.  # same extra-placement prior as in the rollout
    probs = np.exp(learning.log_probs(z)).reshape(-1, 2, 8, 6).transpose(0, 2, 1, 3).reshape(-1, 8, 12)
    return x, hidden, cards, tiles, probs


def score(actor, data):
    nll, tile_nll, correct, exact, tile_correct = 0., 0., 0, 0, 0
    for start in range(0, len(data), 1024):
        _, _, cards, tiles, probs = distribution(actor, data[start:start+1024])
        marginal = probs.sum(axis=2)
        target = np.arange(len(cards)), cards
        selected = np.maximum(marginal[target], 1e-30)
        nll -= np.log(selected).sum(dtype="f8")
        correct += int((marginal.argmax(axis=1) == cards).sum())
        mask = tiles >= 0
        conditional = probs[target] / selected[:, None]
        tile_nll -= np.log(np.maximum(conditional[mask, tiles[mask]], 1e-30)).sum(dtype="f8")
        exact += int(mask.sum())
        tile_correct += int((conditional.argmax(axis=1) == tiles).sum())
    return dict(plays=len(data), accuracy=correct/max(1, len(data)), nll=float(nll)/max(1, len(data)),
                exact=exact, tile_accuracy=tile_correct/max(1, exact), tile_nll=float(tile_nll)/max(1, exact))


def gradients(actor, rows):
    """One clipped expert step, marginal card CE plus conditional tile CE when actually observed."""
    if not len(rows):
        raise ValueError("缺少真人胜局监督样本")
    x, h, cards, tiles, probs = distribution(actor, rows)
    target = np.arange(len(rows)), cards
    cond = probs[target]
    cond /= np.maximum(cond.sum(axis=1, keepdims=True), 1e-30)
    probs[target] -= cond
    valid = tiles >= 0
    probs[valid, cards[valid]] += .5*cond[valid]
    probs[valid, cards[valid], tiles[valid]] -= .5
    grad = np.zeros((len(rows), S.MOVES), dtype="f4")
    grad[:, 1:97] = probs.reshape(-1, 8, 2, 6).transpose(0, 2, 1, 3).reshape(-1, 96)/len(rows)
    return learning.backward(actor, x, h, grad)


def pretrain(actor, data, epochs, seed):
    """Warm up on training wins only. Keep the original policy as the frozen control."""
    rng = np.random.default_rng([seed, 4021])
    optimizer = learning.optimizer(actor)
    steps = 0
    for _ in range(epochs):
        order = rng.permutation(len(data))
        for start in range(0, len(order), 512):
            steps += 1
            batch = data[order[start:start+512]]
            learning.adam(actor, optimizer, gradients(actor, batch), steps, .001)
    return dict(steps=steps, epochs=epochs)


def correct(actor, rows, rate=.02):
    grads = gradients(actor, rows)
    norm = sum(float(np.sum(g*g)) for g in grads.values())**.5
    for k, g in grads.items():
        actor[k] -= (rate / max(1., norm))*g
