"""Human decision diagnostics. Only wins in the train split supply gradient targets."""
from array import array

import numpy as np

from prepare import base
from teacher import checked
from . import learning, replays
from .features import ORDER


def extract(rows, part):
    if part not in ("train", "validation"):
        raise ValueError("Test replays are reserved")
    records = array("f")
    matchups = {name: [0, 0] for name in ("giant", "royal-giant", "graveyard")}
    for row in checked(rows, part):
        revealed = {base(c) for _, own, kind, c, _, _ in row["actions"] if not own and kind == "play_card" and c}
        for name in revealed.intersection(matchups):
            matchups[name][0] += 1
            matchups[name][1] += int(row["result"] < 0)
        if part == "train" and row["result"] != 1:
            continue
        for sample in replays.examples(row):
            if sample[10] > 0:
                records.extend(sample)
    if not records:
        raise ValueError(f"No usable human decisions for {part}")
    return np.frombuffer(records, dtype="f4").reshape(-1, 12), matchups


def distribution(actor, data):
    x, labels, _ = replays.inputs(data)
    logits, h = learning.forward(actor, x)
    # Conditional on a play. Sum over six possible tiles, ignoring the wait logit.
    probs = np.exp(learning.log_probs(logits[:, 1:])).reshape(-1, 8, 6)
    return x, h, (labels-1)//6, probs


def audit(actor, data):
    matrix = np.zeros((8, 8), dtype=int)
    loss = 0.
    for start in range(0, len(data), 2048):
        _, _, target, probs = distribution(actor, data[start:start+2048])
        cards = probs.sum(axis=2)
        np.add.at(matrix, (target, cards.argmax(axis=1)), 1)
        loss -= np.log(np.maximum(1e-30, cards[np.arange(len(target)), target])).sum(dtype="f8")
    support = matrix.sum(axis=1)
    recall = matrix.diagonal() / np.maximum(1, support)
    return dict(plays=len(data), support=support.tolist(), recall=recall.tolist(),
                accuracy=float(matrix.trace()/len(data)), nll=float(loss/len(data)))


def focus(human, plays):
    """Combine missing share of real winning plays with observed card confusion."""
    target = np.asarray(human["support"]) / sum(human["support"])
    actual = np.asarray(plays) / max(1, sum(plays))
    # Relative deficits keep rare cards visible even when a frequently cycled
    # card is also underused. Ignore classes missing from the training split.
    deficit = np.maximum(0, target - actual) / np.maximum(target, 1e-9)
    priority = np.where(target > 0, deficit + .5 * (1 - np.asarray(human["recall"])), -1)
    return ORDER[int(priority.argmax())]


def correct(actor, train, card, rng):
    """Small clipped supervised updates on a mixture of focused and ordinary human plays."""
    index = ORDER.index(card)
    group = np.flatnonzero((train[:, 10]-1)//6 == index)
    if not len(group):
        raise ValueError("No training examples for focus card")
    focused = train[rng.choice(group, 512)]
    def mean_probability():
        return float(distribution(actor, focused)[3][:, index].sum(axis=1).mean())
    before = mean_probability()
    steps = 0
    while steps < 24:
        chunk = train[rng.choice(group, 128)]
        rows = np.concatenate((chunk, train[rng.choice(len(train), 384)]))
        x, h, target, probs = distribution(actor, rows)
        # Derivative of -log(sum of target card probabilities) over placement logits.
        selected = np.arange(len(rows)), target
        target_probs = probs[selected]
        probs[selected] -= target_probs / np.maximum(target_probs.sum(axis=1, keepdims=True), 1e-30)
        grad = np.zeros((len(rows), 49), dtype="f4")
        grad[:, 1:] = probs.reshape(len(rows), -1) / len(rows)
        updates = learning.backward(actor, x, h, grad)
        scale = .02 / max(1., np.sqrt(sum(float((g*g).sum()) for g in updates.values())))
        for name, g in updates.items():
            actor[name] -= scale * g
        steps += 1
        if steps % 4 == 0 and mean_probability() >= .20:
            break
    return dict(card=card, examples=len(group), steps=steps, before=before, after=mean_probability())
