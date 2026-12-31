"""Paired PC Hog escort replays, including the known late Skarmy regression."""
from functools import lru_cache
from itertools import product
from pathlib import Path

from . import data, offline_angle_exam as prior, offline_escort_depth as depth
from . import offline_escort_guard as guard, offline_escort as escort
from . import offline_next_wave as nxt, waves as w
from .offline_review import check

OUT = depth.OUT / 'test'
BASE = 1985000000
NEW = ((27,21), (42,22), (44,21), (50,22), (51,21), (58,22))
LATE = ((65,21), (66,21), (67,21), (69,22))
BARRELS = (105, 135, 178, 235)
DROPS = (*product(escort.DEFENSES, NEW + LATE), ('none', (0,0)))
TASKS = (*prior.TASKS, *((3, t) for t in product(range(3),range(2),(False,True),range(len(DROPS)))))


@lru_cache(maxsize=1)
def stamp():
    return data.signature(Path(__file__), Path(depth.__file__), Path(prior.__file__),
                          depth.OUT/'policy.json', prior.OUT/'verified.json')


def deal(task):
    if task[0] < 3:
        return prior.deal(task)
    return guard.deal(task[1], DROPS, BASE, 20)


def waves(task, d):
    if task[0] < 3:
        yield from prior.waves(task, d)
    else:
        for i, t in enumerate(BARRELS):
            for k in range(4):
                yield guard.bucket(d, task[1][2], t, i, k)


def play(task, policy):
    d = deal(task)
    lag = prior.lag(d)
    first = policy.start(task[1][2], lag)
    v, plan, isolated = None, first, None
    if d.red:
        cases = w.pair(d, first)
        v = nxt.public(cases)
        p = policy.reinforce(v, lag)
        check(p is not None, '未匹配已知拦猪选项')
        plan = first + p
        isolated = nxt.resolve(cases, p)
    answers = []
    for wave in waves(task,d):
        pair = w.pair(wave, plan)
        obs = nxt.public(pair)
        move = guard.defend(obs)
        check(move is not None, '无法匹配接桶')
        answers.append(dict(wave=wave, view=obs, defense=move, pair=nxt.resolve(pair,move)))
    return dict(view=v,plan=plan,isolated=isolated,answers=answers)


def sample(task):
    rows = [play(task,depth)]
    if task[0] == 3:
        rows.append(play(task,prior.aim))
    return dict(wave=deal(task),rows=rows)


def records(jobs=9):
    return nxt.blocks(OUT/'parts', TASKS, stamp(), sample, jobs)


if __name__ == '__main__':
    for _ in records():
        pass
