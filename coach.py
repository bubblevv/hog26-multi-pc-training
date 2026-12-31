"""Paired December matches, delayed deployment and counterfactual replays."""
from dataclasses import dataclass
from itertools import combinations
import math
import random
from statistics import pstdev

import numpy as np

import arena
from hog_engine import build, env, rollout

D = 64
EXE = build.CORRECTED


@dataclass(frozen=True)
class Job:
    seed: int
    seat: int
    deck: tuple
    form: int
    mirror: int
    lag: int = 0
    hold: int = -1

    @property
    def opponent(self):
        return "rule0" if self.mirror else "rule1"

    def task(self):
        return self

    def pack(self, trace, active):
        import dec_arena as dec
        dec.validate_job((self.seed, self.seat, self.form, self.deck))
        if (self.mirror != int(self.deck in dec.FORMS) or not 0 <= self.lag <= 50
                or not -1 <= self.hold < 3000):
            raise ValueError("Invalid opponent or delay")
        return (self.seed, self.seat, self.form, *self.deck, self.lag, self.hold+1, int(trace), *active)


def direction(noise, values):
    """Antithetic finite differences, with the positive perturbation first."""
    if (not noise or not noise[0] or len(values) != 2*len(noise)
            or any(len(v) != len(noise[0]) or not all(map(math.isfinite, v)) for v in noise)
            or not all(map(math.isfinite, values))):
        raise ValueError("Invalid perturbations")
    scale = max(.001, pstdev(values))*len(values)
    diffs = [p-m for p, m in zip(values[::2], values[1::2])]
    return [sum(d*v for d, v in zip(diffs, col))/scale for col in zip(*noise)]


def deals(part, pairs, index):
    import dec_arena as dec
    if not 1 <= pairs <= 10000 or not 0 <= index < 90000:
        raise ValueError("Invalid deal count or index")
    start = (100000, 1000000000, 2000000000)[dec.SPLITS.index(part)] + 10000*index
    if part == "test":
        rng = random.Random(f"coach:test:{start}")
        pool, weights = dec.draws(part)
        decks = rng.choices(pool, cum_weights=weights, k=pairs)
        jobs = [(start+i, seat, i % 3, deck) for i, deck in enumerate(decks) for seat in (0, 1)]
    else:
        jobs = dec.schedule(part, start, pairs)
    return [Job(s, seat, deck, form, int(deck in dec.FORMS)) for s, seat, form, deck in jobs]


def scenario(seed, seat, group, neural):
    """Map the PPO schedule to frequency-weighted December decks without crossing splits."""
    import dec_arena as dec
    if not (0 <= seed < 2**32 and seat in (0, 1) and neural in (0, 1)):
        raise ValueError("Invalid deal")
    rng = random.Random(f"coach:deal:{seed}")
    if seed < 2000000000:
        part = "train" if seed < 1000000000 else "validation"
        if group not in (0, 1, 2) or (neural and group):
            raise ValueError("Invalid training group")
        form = rng.choice((0, 1, 1, 2))
        if group == 0:
            return Job(seed, seat, dec.FORMS[form], form, 1)
        stress = group == 2
    else:
        if neural or group not in range(6):
            raise ValueError("Expected a fixed December test group")
        part, form, stress = "test", group % 3, group >= 3
    pool, weights = dec.draws(part)
    deck, = rng.choices(pool, cum_weights=weights)
    if stress:
        deck = dec.upgrade(deck, rng)
    return Job(seed, seat, deck, form, int(deck in dec.FORMS))


def summary(frames):
    return [[*r[:2], *r[5:8], *r[11:14], r[3], r[9], r[4], r[10]] for r in env.result_rows(frames)]


class League(env.BattleBatch):
    """None selects the frozen policy. A 64-vector perturbs its decision weights."""
    library = build.CORRECTED

    def __init__(self, workers=2):
        from dec_eval import BEST, locked
        self.frozen = np.array(locked(BEST)["weights"], dtype="f8")
        self.recording = False
        super().__init__(workers)

    def weights(self, delta):
        if delta is None:
            return self.frozen
        d = np.asarray(delta, dtype="f8")
        if d.shape != (D,) or not np.isfinite(d).all():
            raise ValueError("Expected 64 finite residual weights")
        return self.frozen+d

    def _start(self, jobs, pair, trace=False):
        if len(pair) != 2 or not 1 <= len(jobs) <= 512:
            raise ValueError("Invalid batch")
        active = [int(d is not None) for d in pair]
        tasks = np.array([j.pack(trace, active) for j in jobs])
        if tasks.dtype.kind not in "iu":
            raise ValueError("Expected integer task fields")
        return self._create(tasks, np.concatenate([self.weights(d) for d in pair]))

    def reset(self, tasks, guide=None):
        # Inference on the corrected rules uses the same frozen guide for
        # both policies. The PPO actor supplies the learned logit adjustments.
        if guide is not None:
            raise ValueError("December jobs use the frozen December guide")
        jobs = [task if isinstance(task, Job) else scenario(*task) for task in tasks]
        return self._start(jobs, (None, None), self.recording)

    def _play(self, jobs, pair, trace=False):
        frames = self._start(jobs, pair, trace)
        actions = np.full(frames.shape, -1, dtype="i4")
        while not frames["done"].all():
            frames = self.step(actions)
        return summary(frames)

    def evaluate(self, models, jobs):
        if not jobs or not models:
            raise ValueError("Empty schedule")
        return [[row for i in range(0, len(jobs), 128)
                 for row in self._play(jobs[i:i+128], model)] for model in models]

    def trace(self, model, job):
        row, = self._play([job], model, True)
        return self._recorded(row)

    def trace_actor(self, actor, job):
        self.recording = True
        try:
            rollout.play(self, actor, None, [job])
            return self._recorded(summary(self._frames)[0])
        finally:
            self.recording = False

    def _recorded(self, row):
        game = dict(row=row, frames=[], events=[])
        for line in self.api.trace_log(self.handle).decode("ascii").splitlines():
            kind, *fields = line.split()
            if kind == "F":
                game["frames"].append(list(map(int, fields)))
            elif kind == "E":
                game["events"].append([*map(int, fields[:3]), *map(float, fields[3:5]), *map(int, fields[5:])])
            else:
                raise ValueError("Unrecognized replay row")
        validate_trace(game)
        return game

    def openings(self, weights):
        result = []
        policy = self.weights(weights)
        for cards in combinations(arena.IDS, 4):
            choice = self.api.opening(np.array(cards, dtype="i4"), policy)
            if choice not in cards:
                raise RuntimeError("Invalid opening action")
            result.append((*cards, choice))
        return result


def validate_trace(game):
    row, frames = game["row"], game["frames"]
    if (len(row) != 12 or row[0] not in (-1, 0, 1) or not 0 < row[1] <= 3000 or not frames
            or frames[0][:9] != [0, 600, 600, 6144, 3584, 3584, 6144, 3584, 3584]
            or frames[-1][0] != row[1] or frames[-1][3:9] != row[2:8]):
        raise ValueError("Replay endpoints disagree")
    prev = None
    for f in frames:
        if (len(f) != 17 or not all(0 <= v <= 1000 for v in f[1:3]) or min(f[3:9]) < 0
                or prev and (not 0 < f[0]-prev[0] <= 2 or any(i < j for i,j in zip(prev[3:9], f[3:9])))):
            raise ValueError("Invalid replay state")
        prev = f
    last = -1
    plays, spent = [0, 0], [0, 0]
    for tick, side, card, x, y, cost, before, ability in game["events"]:
        if (not 0 <= tick < row[1] or tick < last or side not in (0, 1)
                or not 0 < cost*100 <= before <= 1000 or (card < 0) != (ability >= 0)
                or not 0 <= x <= 17 or not 0 <= y <= 33):
            raise ValueError("Invalid replay action")
        last = tick
        plays[side] += int(card >= 0)
        spent[side] += cost
    if plays+spent != row[8:]:
        raise ValueError("Replay counts or spending disagree")


def compare(schedule, baseline, learned):
    from dec_arena import LABELS
    size = len(schedule[0])
    by_group = []
    for d in range(6):
        block = slice(d*size, (d+1)*size)
        by_group.append(dict(form=LABELS[d%3], stress=d >= 3,
                             **arena.comparison(baseline[block], learned[block])))
    return dict(matchups=by_group, total=arena.comparison(baseline, learned),
                base=arena.comparison(baseline[:3*size], learned[:3*size]),
                stress=arena.comparison(baseline[3*size:], learned[3*size:]))
