"""Prepare compact, strictly pre-decision examples from prepare.py samples."""
from array import array
import gzip
import hashlib
import json
from itertools import groupby

import numpy as np

from prepare import base, split
from teacher import checked
from .env import TILES
from .features import INPUTS, HISTORY, OPPONENT, ORDER, history_features

WAIT_STRIDE = 6


def sources(folder):
    paths = sorted(folder.glob("part-*.jsonl.gz"))
    if not paths:
        raise ValueError("缺少训练回放。先运行 python prepare.py --fetch 1，或使用 --il-epochs 0。")
    h = hashlib.sha256()
    for path in paths:
        h.update(path.name.encode())
        h.update(path.read_bytes())
    return paths, h.hexdigest()


def rows(paths, part):
    if part not in ("train", "validation"):
        raise ValueError("The test split is reserved")
    for path in paths:
        with gzip.open(path, "rt", encoding="utf8") as stream:
            for line in stream:
                row = json.loads(line)
                if split(row["tag"]) != row["split"]:
                    raise ValueError("Mismatched replay partition")
                if row["split"] == part:
                    yield row


def examples(row, stride=WAIT_STRIDE):
    """Ten replay ticks form one 0.5s decision. Only labels use the y orientation."""
    events = []
    orientation = 0
    last = -1
    for tick, own, kind, card, x, y in row["actions"]:
        if (type(tick) is not int or not 0 <= tick <= 6000 or tick < last
                or own not in (0, 1) or kind not in ("play_card", "activate_ability")):
            raise ValueError("Invalid replay event or clock")
        last = tick
        if kind == "activate_ability":
            continue
        if not card or x is None or y is None or not (0 <= x < 18000 and 0 <= y < 32000):
            raise ValueError("Invalid replay placement")
        card = base(card)
        if own and card not in ORDER:
            raise ValueError("Unexpected card in specialist replay")
        if own and card not in ("fireball", "the-log"):
            orientation += 1 if y >= 16000 else -1
        events.append((tick//10, tick/2, own, card, x//1000, y//1000))
    if not orientation:
        return
    # Subsample empty decisions with a per-game phase and inverse-probability
    # weighting. Retain every single-play decision. Stop at the last event.
    phase = int.from_bytes(hashlib.blake2b(row["tag"].encode(), digest_size=4).digest(), "big") % stride
    groups = {i: list(batch) for i, batch in groupby(events, key=lambda a: a[0])}
    mine = [0]*4
    own_tick, own_x, enemy, enemy_tick, enemy_x = -1000, 0, -1, -1000, 0
    for i in sorted(set(groups) | set(range(phase, last//10, stride))):
        batch = groups.get(i, ())
        plays = [a for a in batch if a[2]]
        history = (i*5, *mine, own_tick, own_x, enemy, enemy_tick, enemy_x)
        if len(plays) == 1:
            _, _, _, card, x, y = plays[0]
            c = ORDER.index(card)
            # Move from the replay's 32 rows to the simulator's 34 rows.
            y = (31-y if orientation > 0 else y) + 1
            nearest = min(range(6), key=lambda j: (x-TILES[c,j,0])**2 + (y-TILES[c,j,1])**2)
            yield (*history, 1+c*6+nearest, 1)
        elif not plays and i % stride == phase and i < last//10:
            yield (*history, 0, stride)
        # Multi-play bins have no single target but still update later history.
        for _, tick, own, card, x, _ in batch:
            if own:
                mine = [1+ORDER.index(card)] + mine[:3]
                own_tick, own_x = tick, x
            else:
                enemy, enemy_tick, enemy_x = OPPONENT.get(card, -2), tick, x


def dataset(paths, part):
    records = array("f")
    views = 0
    for row in checked(rows(paths, part), part):
        start = len(records)
        for sample in examples(row):
            records.extend(sample)
        views += int(start < len(records))
    data = np.frombuffer(records, dtype=np.float32).reshape(-1, 12)
    if not len(data) or not np.any(data[:, 10]):
        raise ValueError(f"No usable {part} decisions")
    return data, dict(views=views, samples=len(data), plays=int((data[:, 10] > 0).sum()))


def inputs(batch):
    # Historical data has no true opening hand, live units or tower health.
    x = np.zeros((len(batch), INPUTS), np.float32)
    x[:, :HISTORY] = history_features(batch[:, :10])
    return x, batch[:, 10].astype(int), batch[:, 11]
