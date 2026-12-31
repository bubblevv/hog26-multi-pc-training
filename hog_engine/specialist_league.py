"""Deterministic deck sampling, frozen sparring partners and seat-paired comparisons."""
from collections import Counter
import hashlib
import random

import numpy as np

from . import ladder as L
from .specialist import Match as SpecialistMatch

MIX = ("hard", "common", "broad", "hard", "broad", "common", "hard", "broad", "common", "broad")
FIXED = tuple(L.native.DECKS)
FOCUS = ("royal-giant", "graveyard")
# When an observed deck is used by the script, try its win condition before support cards.
PRESSURE = ("royal-giant", "graveyard", "giant", "hog-rider", "royal-hogs", "battle-ram", "balloon",
            "goblin-barrel", "golem", "goblin-drill", "ram-rider", "lava-hound", "x-bow", "mortar")


class Match(SpecialistMatch):
    def scripted(self, state, owner):
        # The ladder script starts spending at 4.8. Let a six-cost win condition
        # in hand come online instead of cycling cheaper support cards forever.
        p = state["players"][owner]
        for cid in self.decks[owner]:
            if self.names[cid] in PRESSURE and cid in p["hand"]:
                if p["hand_costs"][p["hand"].index(cid)]*1000 > p["elixir_milli"]:
                    return None
                break
        return super().scripted(state, owner)


class RotatingMatch(Match):
    """Keep pressure on cycle, but don't leave the same three support cards in hand."""

    def scripted(self, state, owner):
        if state["players"][owner]["elixir_milli"] < 4800:
            return None
        last = {cid: tick for tick, side, cid, _ in self.events if side == owner}
        roster = self.decks[owner]
        # The ladder script walks the Python roster in priority order. Only
        # change that lookup during selection, never the engine deck or queue.
        self.decks[owner] = sorted(roster, key=lambda c: (
            self.names[c] not in PRESSURE, last.get(self.api[c], -1)))
        try:
            return super().scripted(state, owner)
        finally:
            self.decks[owner] = roster


SPARRING = {"fixed": Match, "rotate": RotatingMatch}


def split_pool(counts):
    """Keep whole unordered deck sets out of scheduling. No test replays are needed."""
    train, reserved = {}, {}
    fixed = {tuple(sorted(L.slugs(name))) for name in FIXED}
    for deck, n in sorted(counts.items()):
        key = tuple(sorted(deck))
        if key in fixed:
            continue
        bucket = hashlib.sha256(",".join(key).encode()).digest()[0]
        target = reserved if bucket < 51 else train
        target[key] = target.get(key, 0) + n
    return train, reserved


def job(seed, opponent, bucket, rival="initial", deck=None):
    if deck:
        deck = list(deck)
        random.Random(seed).shuffle(deck)
        deck.sort(key=lambda k: k not in PRESSURE)
    return dict(seed=seed, opponent=opponent, bucket=bucket, deck=deck, rival=rival)


def record(history, games):
    for g in games:
        key = ",".join(sorted(g["deck"])) if g["deck"] else g["opponent"]
        history[key] = (history.get(key, []) + [(g["outcome"]+1)/2])[-32:]


def _hard(rng, index, history):
    # One of every three hard slots guarantees alternating practice, even
    # when a few new opponents dominate the empirical loss history.
    if index % 3 == 0:
        return FOCUS[(index//3) % len(FOCUS)]
    if index == 1:
        return FOCUS[1]
    weights = {k: .0025 for k in FOCUS}
    for key in sorted(history):
        if key == "mirror":
            continue
        scores = history[key]
        n = len(scores)
        gap = .55 - (sum(scores)+2)/(n+4)
        if gap > 0:
            weights[key] = weights.get(key, 0) + (gap*n/(n+4))**2
    keys = sorted(weights, key=lambda k: -weights[k])[:128]
    return rng.choices(keys, weights=[weights[k] for k in keys])[0]


def schedule(seed, update, pairs, pool, history, snapshots):
    rng = random.Random((seed << 20) + update)
    # At most 100,000 rounds and 32 pairs. No wraparound inside a run.
    first = 100_000 + seed % 900_000_000 + 32*(update-1)
    rival = ("initial", "champion", "history", "initial", "champion")[(update-1) % 5]
    if rival == "history":
        rival = rng.choice(snapshots) if snapshots else "initial"
    jobs = [job(first, "mirror", "mirror", rival)]
    popular = sorted(pool, key=lambda k: (-pool[k], k))
    for i in range(pairs-1):
        q = (update-1)*(pairs-1)+i
        bucket = MIX[q % len(MIX)]
        deck = None
        if bucket == "hard":
            key = _hard(rng, (q//10)*3 + MIX[:q%10].count("hard"), history)
            if "," in key:
                deck = tuple(key.split(","))
                if deck not in pool:
                    raise ValueError("困难卡组不在训练池内")
                key = "pool"
        elif popular and (bucket == "common" or q%10 != 2):
            decks = popular[:20] if bucket == "common" else popular
            deck = rng.choices(decks, weights=[pool[k] for k in decks])[0]
            key = "pool"
        else:
            key = ("giant", "royal-giant", "graveyard")[q%3]
        jobs.append(job(first+1+i, key, bucket, deck=deck))
    return jobs


def panel(first, deals, reserved=None):
    jobs = [job(first + group*deals + i, name, "fixed") for group, name in enumerate(FIXED)
            for i in range(deals)]
    if reserved:
        keys = sorted(reserved)
        random.Random(first).shuffle(keys)
        for key in keys[:deals]:
            jobs.append(job(first+len(jobs), "unseen", "unseen", deck=key))
    return jobs


def play_pair(task):
    """Worker job. Only learner trajectories leave the worker, never the rival hand as a feature."""
    spec, config, actor, rival, legacy, training = task
    style = config.get("sparring", "fixed")
    factory = SPARRING[style]
    both, paths = [], []
    for seat in (0, 1):
        key = spec["opponent"]
        opponent = key if key in FIXED else "giant"
        match = factory(spec["seed"], seat, opponent, L.Side(**config["mine"]), L.Side(**config["enemy"]),
                        forms=config["forms"], deck=spec["deck"])
        rng = np.random.default_rng([config["seed"], spec["seed"], seat]) if training else None
        result, path = match.play(actor, rival, rng=rng, stride=config["stride"], legacy=legacy,
                                  rival_legacy=spec["rival"] == "initial" and config["legacy"])
        both.append({**result, **spec, "sparring": style})
        if training:
            # Pack before process transfer, instead of pickling each observation separately.
            paths.append(tuple(np.asarray(a) for a in zip(*path)))
    return both, paths


def rollouts(executor, jobs, config, models):
    tasks = [(spec, config, models["actor"], models[spec["rival"]], False, True) for spec in jobs]
    games, paths = [], []
    for pair, packed in executor.map(play_pair, tasks):
        games.extend(pair)
        paths.extend([list(zip(*p)) for p in packed])
    return games, paths


def summary(games):
    counts = [g["outcome"] for g in games]
    opposing = Counter()
    for game in games:
        opposing.update(game.get("opponent_cards", {}))
    # Older assessments predate telemetry. Preserve their exact summary schema.
    fields = ("overflow_milli", "overflow_ticks", "overflow_seconds", "capped_decisions", "capped_waits")
    metrics = {}
    for prefix in ("", "opponent_"):
        for name in fields:
            key = prefix + name
            if all(key in g for g in games):
                metrics[key] = sum(g[key] for g in games)
    return dict(games=len(games), wins=counts.count(1), losses=counts.count(-1), draws=counts.count(0),
                opponent_cards=dict(opposing),
                score=.5 + .5*sum(counts)/len(games), cards=np.sum([g["cards"] for g in games], axis=0).tolist(),
                **{k: sum(g[k] for g in games) for k in ("plays", "extra", "abilities", "decisions")},
                **{k: sum(g.get(k, 0) for g in games) for k in ("skill_ready", "fireball_ready")},
                **metrics)


def compare(before, after):
    if not before or len(before) != len(after) or len(before)%2:
        raise ValueError("缺少换边对局")
    seen, diffs = set(), []
    for i, (a, b) in enumerate(zip(before, after)):
        if any(a[k] != b[k] for k in ("seed", "opponent", "seat", "opening", "queues", "deck")):
            raise ValueError("两个策略使用了不同起手或对手")
        if a["seat"] != i%2 or any(a[k] != before[i-i%2][k] for k in ("opponent", "seed", "deck")):
            raise ValueError("不是同一起手的双边对局")
        if i%2:
            if a["seed"] in seen:
                raise ValueError("重复的评测起手")
            seen.add(a["seed"])
            diffs.append((b["outcome"]-a["outcome"] + after[i-1]["outcome"]-before[i-1]["outcome"])/4)
    groups = {}
    for k in dict.fromkeys(g["opponent"] for g in before):
        ref, candidate = [summary([r for r in games if r["opponent"] == k]) for games in (before, after)]
        groups[k] = dict(reference=ref, candidate=candidate, delta=candidate["score"]-ref["score"])
    mean = sum(diffs)/len(diffs)
    interval = None
    if len(diffs) > 1:
        margin = float(1.96*np.std(diffs, ddof=1)/np.sqrt(len(diffs)))
        interval = [mean-margin, mean+margin]
    return dict(reference=summary(before), candidate=summary(after), groups=groups, pairs=len(diffs),
                delta=mean, interval=interval)


def promote(report):
    return (report["delta"] > 0 and set(report["groups"]) == set(FIXED)
            and all(v["delta"] >= 0 for v in report["groups"].values()))


def evaluate(executor, jobs, cfg, reference, candidate, initial, old_reference, old_candidate=False):
    tasks = [(j, cfg, actor, initial, legacy, False) for j in jobs
             for actor, legacy in ((reference, old_reference), (candidate, old_candidate))]
    a, b = [], []
    for idx, (pair, _) in enumerate(executor.map(play_pair, tasks)):
        (b if idx%2 else a).extend(pair)
    return dict(**compare(a, b), reference_games=a, candidate_games=b)
