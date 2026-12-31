"""Fit Hog entry and observed Fireball aim for the reserve-Log opening."""
from collections import defaultdict
from functools import lru_cache
from itertools import product
from pathlib import Path

from . import data, offline_escort as attack, offline_escort_exam as old
from . import offline_escort_guard as guard, offline_collect as pc, offline_push as push
from . import offline_next_wave as nxt, offline_lessons as lessons, waves as w
from .offline_options import F,H
from .offline_review import check

OUT = guard.OUT/'angles'/'legal'
BASE = 1981000000
TICKS = (28,31,36,39,43,46,48,52,53,56,59,62,64,68)
ENTRIES = tuple(p for p in product(range(5),range(12,15)) if p!=(0,14))
TRAIN = tuple(product(attack.DEFENSES,range(2),TICKS))
TARGETS = tuple(product((2,3,4),range(19,25)))
TASKS = tuple(product(range(len(ENTRIES)),range(len(TRAIN))))


def stamp():
    return data.signature(Path(__file__), *(Path(m.__file__) for m in
        (attack,old,guard,pc,push,nxt,lessons)), guard.OUT/'policy.json',attack.OUT/'policy.json')


def key(event):
    t,defender,_,_,y = event
    return f'{defender}/{y}/{sum(t>b for b in (33,42,50,58))}'


def sample(task):
    i,n = task
    defender,dy,t = TRAIN[n]
    entry = ENTRIES[i]
    scores = []
    for side in pc.SIDES:
        y = 21+dy+2*(defender=='barbarians')
        d = attack.wave(old.HANDS[1][1],side,BASE+100*n+side,8500,defender,t,y)
        first = push.mirror(((0,H,*entry),),side)
        cases = w.pair(d,first)
        view = nxt.public(cases)
        row = []
        for x,z in TARGETS:
            p = attack.response(view,((21,F,x,z),))
            check(p is not None,'无法按时补火球')
            pair = nxt.resolve(cases,p)
            row.append([(s['loss'],attack.hit_count(s['gain']),s['gain']) for s in pair])
        scores.append((view,row))
    return scores


def rank(values):
    return (sum(hp>0 for hp,h,g in values),sum(hp for hp,h,g in values),
            sum(h==0 for hp,h,g in values),-min(h for hp,h,g in values),
            -sum(h for hp,h,g in values),-sum(g for hp,h,g in values))


def train(jobs=6):
    tag = stamp()
    table = defaultdict(lambda:defaultdict(lambda:defaultdict(list)))
    for (i,n),samples in nxt.blocks(OUT/'train',TASKS,tag,sample,jobs):
        defender,dy,t = TRAIN[n]
        for side,(v,rows) in zip(pc.SIDES,samples,strict=True):
            obs = w.Public(*data.tuples(v))
            y = 21+dy+2*(defender=='barbarians')
            check(obs.played==push.mirror(((0,H,*ENTRIES[i]),),side) and
                  obs.seen==((t,defender,'base',14 if side else 3,y),) and obs.tick==t+w.DELAY,
                  '训练时机不符')
            for target,values in zip(TARGETS,rows,strict=True):
                check(len(values)==2,'缺席')
                table[i][key(obs.seen[0])][target].extend(values)
    board = {}
    for i,buckets in table.items():
        aims = {}
        combined = []
        for name,options in buckets.items():
            def penalty(point):
                x,y = point
                return rank(options[point]),abs(3-x),abs(y-21),point
            target = min(options,key=penalty)
            aims[name] = list(target)
            combined.extend(options[target])
        check(len(combined)==4*len(TRAIN),'训练覆盖不足')
        board[i] = dict(entry=list(ENTRIES[i]),targets=aims,score=list(rank(combined)))
        print(ENTRIES[i],rank(combined),flush=True)
    i = min(board,key=lambda j:(board[j]['score'],-ENTRIES[j][1],j))
    data.write(OUT/'scores.json',dict(id=tag,entries=board))
    print('chosen',ENTRIES[i],flush=True)
    return nxt.freeze(OUT/'policy.json',tag,board[i])


@lru_cache(maxsize=1)
def model():
    return data.read(OUT/'policy.json',stamp())['model']


def start(side,lag):
    if lag:
        return attack.opening(side,lag)
    return push.mirror(((0,H,*model()['entry']),),side)


def reinforce(v,lag):
    if len(v.seen)!=1 or v.tick!=v.seen[0][0]+w.DELAY:
        return None
    at,defender,form,x,y = v.seen[0]
    if not 27<=at<=69 or form!='base' or x not in (3,14) or v.played!=start(x>8,lag):
        return None
    target = model()['targets'].get(key(v.seen[0]))
    if target is None:
        return None
    if lag:
        return old.reinforce(v,lag)
    return attack.response(v,((21,F,*target),))


if __name__=='__main__':
    train()
