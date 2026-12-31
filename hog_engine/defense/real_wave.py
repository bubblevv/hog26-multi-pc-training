"""Extract the first real-replay wave for Cannon timing distillation.

This file keeps the recorded teacher events separate from simulator labels.
The replay rows contain the observed card order, enemy timing and human tap.
They do not contain a complete hand snapshot, so they are used to describe
the first lesson and choose hypotheses. RoyaleSim still supplies the paired
outcomes used for the sidecar model.
"""
import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path

from hog_engine import replays, specialist_replays as human, specialist_train as whole

from . import data, waves as w


OUT = data.ROOT / "output/hog_engine/hog26_distill_timing_1229"
REPLAY_DIR = data.ROOT / "samples/hog26-v2"
CANNON = w.ORDER.index("cannon")
GIANT = human.S.PUBLIC[human.IDS["giant"]]


def extract(folder=REPLAY_DIR):
    meta, _ = whole.read(data.BASE.parent)
    paths, digest = replays.sources(folder)
    if digest != meta["data"]["sha256"]:
        raise ValueError("训练回放摘要与专项存档不一致")
    excluded = set(map(tuple, meta["reserved"]))
    compact, _ = human.extract(replays.rows(paths, "train"), "train", 10, 21, excluded)
    rows = compact[(compact[:, 10] == GIANT) & (compact[:, 15] == CANNON)]
    rows = rows[(rows[:, 0] - rows[:, 8] > 0) & (rows[:, 0] - rows[:, 8] <= 60)]
    records = []
    for index, row in enumerate(rows):
        delay = int(round(float(row[0] - row[8])))
        tile = int(row[16])
        records.append(dict(
            event=index + 1,
            decision_tick=int(round(float(row[0]))),
            enemy_tick=int(round(float(row[8]))),
            delay_ticks=delay,
            delay_seconds=delay * 0.05,
            enemy_x=int(row[9]),
            own_history=[int(v) for v in row[1:5]],
            recent_enemy=[int(v) for v in row[10:14]],
            deck_form=int(row[14]),
            card=CANNON,
            observed_tile=tile,
            representable=tile >= 0,
        ))
    delays = Counter(item["delay_ticks"] for item in records)
    tiles = Counter(item["observed_tile"] for item in records if item["representable"])
    payload = dict(
        batch=1,
        source=dict(split="train", replay_sha256=digest, files=len(paths),
                    excluded_reserved=True, reveal_delay=21, stride=10),
        lesson="giant-cannon-timing",
        counts=dict(events=len(records), representable=sum(item["representable"] for item in records),
                    unrepresentable=sum(not item["representable"] for item in records)),
        delay_histogram={str(k): v for k, v in sorted(delays.items())},
        observed_tiles={str(k): v for k, v in sorted(tiles.items())},
        rows=records,
    )
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    payload["content_sha256"] = hashlib.sha256(raw).hexdigest()
    return payload


def run(out=OUT):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    payload = extract()
    data.write(out / "real-wave.json", payload)
    print(dict(out=str(out / "real-wave.json"), **payload["counts"],
               source=payload["source"]["replay_sha256"]), flush=True)
    return payload


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    run(args.out)
