"""Paired, greedy Daybreak games. Keep the mirror opponent fixed for both policies."""
from contextlib import closing, contextmanager
from functools import partial
import json
from pathlib import Path

import numpy as np

import daybreak_check as check
import setup_daybreak
from . import android, native_battle as battle


@contextmanager
def session(serial):
    # Training stays offline. Use the verified local Python client, never fetch
    # missing dependencies while preparing a run.
    cache = setup_daybreak.LIB / setup_daybreak.PACKAGE
    if not all((cache / name).is_file() for name in setup_daybreak.FILES):
        raise ValueError("缺少离线客户端，请先运行 python setup_daybreak.py。")
    client = setup_daybreak.prepare()
    template = json.loads(Path(client.__file__).with_name("standard_match.json").read_text("utf8"))
    with check.offline_port(partial(android.adb, serial)) as port:
        with closing(client.Engine(port=port, timeout=10)) as engine:
            check.wait_ready(engine)
            print(f"Daybreak ready | {serial} | headless | offline", flush=True)
            yield engine, template


def summary(games):
    outcomes = [g["outcome"] for g in games]
    totals = {k: sum(g[k] for g in games) for k in ("plays", "missed", "other_plays", "other_missed")}
    for key in ("cards", "available"):
        totals[key] = np.sum([g[key] for g in games], axis=0).tolist()
    return dict(games=len(games), wins=outcomes.count(1), draws=outcomes.count(0),
                losses=outcomes.count(-1), score=.5 + sum(outcomes)/(2*len(games)), **totals)


def paired(before, after):
    if not before or len(before) != len(after) or len(before) % 2:
        raise ValueError("Incomplete native seat pairs")
    for i, (left, right) in enumerate(zip(before, after)):
        if (any(left[k] != right[k] for k in ("seed", "seat", "opponent", "opening"))
                or left["seat"] != i % 2 or any(left[k] != before[i-i%2][k] for k in ("seed", "opponent"))):
            raise RuntimeError("Native evaluation used different games or opening cards")
    a, b = summary(before), summary(after)
    changes = np.array([r["outcome"] - l["outcome"] for l, r in zip(before, after)]).reshape(-1, 2)
    differences = changes.sum(axis=1) / 4
    return dict(reference=a, candidate=b, delta=b["score"] - a["score"],
                better_pairs=int(sum(differences > 0)), worse_pairs=int(sum(differences < 0)),
                tied_pairs=int(sum(differences == 0)))


def compare(engine, template, reference, candidate, mirror, first_seed, deals):
    """Deal numbers are consecutive, with both seats and both actors per deal."""
    before, after, groups = [], [], {}
    for index, name in enumerate(battle.DECKS):
        start = len(before)
        for i in range(deals):
            seed = first_seed + index * deals + i
            for seat in (0, 1):
                for target, actor in ((before, reference), (after, candidate)):
                    game, _ = battle.play(engine, template, seed, seat, actor, name, mirror)
                    target.append(game)
        group = paired(before[start:], after[start:])
        groups[name] = group
        print(f"  {name} | {group['reference']['score']:.1%} -> {group['candidate']['score']:.1%}"
              f" | pairs={deals}", flush=True)
    return dict(first_seed=first_seed, deals=deals, groups=groups, **paired(before, after),
                reference_games=before, candidate_games=after)
