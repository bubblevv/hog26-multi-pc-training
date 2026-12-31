"""Deterministic, resumable offline teacher runs. No device or network I/O."""
import argparse
from dataclasses import replace
import hashlib
from itertools import combinations
import json
from pathlib import Path
import random
import time

import defense as d
import train_defense as td
from build_coach import fingerprint

HANDS = list(combinations(d.DECK, 4))
ROOT = d.OUT / "curriculum"
SPLITS = {"train": (2, 4, 6, 8, 10, 12, 14), "validation": (3, 7, 11), "test": (5, 9, 13)}
SEEDS = {"train": 20261226, "validation": 78694791, "test": 59778973}


def atomic(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":")), "utf8")
    tmp.replace(path)


def task(data):
    return d.Task(**{**data, "order": tuple(data["order"]),
                     "wave": tuple(tuple(x) for x in data["wave"])})


def situations():
    for cid in sorted(d.a.BASE.values()):
        # Keep alternative zones distinct. Include the canonical opener for
        # cards such as three musketeers whose default is a backline deployment.
        seen = set()
        extra = ("back",) if cid == 45 else ()
        for z in (None, *d.zones(cid), *extra):
            for side in (0, 1):
                q = d.problem(cid, zone=z, side=side)
                if q.wave not in seen:
                    seen.add(q.wave)
                    yield q
    for q in d.syllabus():
        if q.zone == "combo":
            yield q
            yield replace(q, side=1, tag=q.tag+"-right",
                          wave=tuple((t, c, 17-x, y) for t, c, x, y in q.wave))


def cases(split, cycle=0, group="all"):
    """Independently shuffle hands, mana and reaction, for each placement."""
    times = SPLITS[split]
    tasks = []
    for i, q in enumerate(situations()):
        category = "combo" if len(q.wave)>1 else "core" if q.wave[0][1] in d.CORE else "other"
        if group != "all" and category != group:
            continue
        rng = random.Random(SEEDS[split]+10000*cycle+i)
        hands = HANDS.copy()
        rng.shuffle(hands)
        mana = [3+(j+cycle+i)%8 for j in range(len(hands))]
        delays = [times[(j+cycle+i)%len(times)] for j in range(len(hands))]
        rng.shuffle(mana)
        rng.shuffle(delays)
        for j, cards in enumerate(hands):
            hand = list(cards)
            rest = [c for c in d.DECK if c not in cards]
            rng.shuffle(hand)
            rng.shuffle(rest)
            tasks.append(replace(q, order=tuple(hand+rest), start=mana[j], react=delays[j],
                                 tag=f"{split}-{cycle}-{i}-{j}"))
    random.Random(SEEDS[split]-cycle).shuffle(tasks)
    return tasks


def signature(q):
    return (q.wave, tuple(sorted(q.order[:4])), q.start, q.react)


def chunks(tasks, size):
    for i in range(0, len(tasks), size):
        yield i, tasks[i:i+size]


def train(args):
    todo = cases("train", args.cycle, args.group)
    folder = ROOT / f"{args.group}_w{args.width}_r{args.cycle}"
    ident = dict(engine=fingerprint(), width=args.width, group=args.group,
                 cycle=args.cycle, size=args.chunk, count=len(todo),
                 tasks=hashlib.sha256(repr(todo).encode()).hexdigest())
    if (folder/"manifest.json").exists():
        if json.loads((folder/"manifest.json").read_bytes()) != ident:
            raise RuntimeError("Existing teacher batches are incompatible")
    else:
        atomic(folder/"manifest.json", ident)
    summary = dict(workers=args.workers, completed=0, clean=0, damage=0, simulated=0)
    start = time.monotonic()
    print(f"teacher {folder.name} workers={args.workers} tasks={len(todo)}", flush=True)
    with d.Lab(args.workers) as lab:
        for i, batch in chunks(todo, args.chunk):
            path = folder/f"batch_{i:06d}.json"
            if path.exists():
                rows = json.loads(path.read_bytes())
                if [task(r["task"]) for r in rows] != batch:
                    raise RuntimeError(f"Bad checkpoint {path}")
            else:
                rows = lab.map(lambda q: td._run(lab, q, args.width), batch)
                atomic(path, rows)
            for row in rows:
                best = row["best"]
                summary["completed"] += 1
                summary["damage"] += best["damage"]
                summary["clean"] += int(not best["damage"] and not best["remaining"])
                summary["simulated"] += best["tested"]
            n = summary["completed"]
            atomic(folder/"progress.json", summary)
            print(f"{n}/{len(todo)} clean={summary['clean']} damage={summary['damage']} "
                  f"simulations={summary['simulated']} time={time.monotonic()-start:.1f}s", flush=True)
    if summary["completed"] != len(todo):
        raise RuntimeError("Incomplete teacher run")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--workers", type=int, default=16, choices=range(2, 21))
    p.add_argument("--cycle", type=int, default=0)
    p.add_argument("--width", type=int, default=8, choices=range(1, 19))
    p.add_argument("--group", default="all", choices=("all", "core", "other", "combo"))
    p.add_argument("--chunk", type=int, default=256)
    args = p.parse_args()
    if args.chunk < 1 or args.cycle < 0:
        p.error("Invalid batch size or cycle")
    train(args)

