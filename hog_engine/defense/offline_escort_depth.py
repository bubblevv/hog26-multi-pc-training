"""Fit a slower Hog approach for waiting and a late backup for prediction Log."""
from collections import defaultdict
from functools import lru_cache
from itertools import product
from pathlib import Path

from . import data, offline_escort_late as late, offline_escort as attack
from . import offline_angle_exam as exam, offline_escort_angles as aim, offline_escort_guard as guard
from . import offline_next_wave as nxt, offline_push as push, offline_collect as pc, waves as w
from .offline_options import F,H
from .offline_review import check

OUT = late.OUT/'depth'
BASE = 1984000000
ENTRIES = ((0,11),(1,11),(4,11))
TICKS = (*aim.TICKS,70,71,72,73)
TRAINS = tuple(product(attack.DEFENSES,(0,1),TICKS))
TASKS = tuple(product(range(len(ENTRIES)),range(len(TRAINS))))
TARGETS = tuple(product((2,3,4),range(19,24)))


def stamp():
    return data.signature(Path(__file__),*(Path(m.__file__) for m in
        (late,aim,guard,attack,nxt,pc,push)),late.OUT/'table.json',aim.OUT/'policy.json',guard.OUT/'policy.json')


def sample(task):
    i,n = task
    defender,b,t = TRAINS[n]
    y = 21+b+2*(defender=='barbarians')
    rows = []
    for side in pc.SIDES:
        d = attack.wave(attack.SPARK,side,BASE+n*10+side,8500,defender,t,y)
        first = push.mirror(((0,H,*ENTRIES[i]),),side)
        pair = w.pair(d,first)
        v = nxt.public(pair)
        line = []
        for x,z in TARGETS:
            p = attack.response(v,((21,F,x,z),))
            results = nxt.resolve(pair,p)
            line.append([(s['loss'],attack.hit_count(s['gain']),s['gain']) for s in results])
        rows.append((v,line))
    return rows


def train(jobs=7):
    tag = stamp()
    table = defaultdict(lambda:defaultdict(lambda:defaultdict(list)))
    for (i,n),rows in nxt.blocks(OUT/'train',TASKS,tag,sample,jobs):
        defender,b,t = TRAINS[n]
        y = 21+b+2*(defender=='barbarians')
        for side,(v,line) in zip(pc.SIDES,rows,strict=True):
            v = w.Public(*data.tuples(v))
            check(v.seen==((t,defender,'base',14 if side else 3,y),) and v.tick==t+21 and
                  v.played==push.mirror(((0,H,*ENTRIES[i]),),side),'训练手牌错位')
            for target,pair in zip(TARGETS,line,strict=True):
                check(len(pair)==2,'换边有缺失')
                table[i][aim.key(v.seen[0])][target].extend(pair)
    board = {}
    for i,options in table.items():
        targets = {}
        summary = []
        for name,choices in options.items():
            def score(a):
                return aim.rank(choices[a]),abs(a[0]-3),abs(a[1]-21),a
            point = min(choices,key=score)
            targets[name] = list(point)
            summary.extend(choices[point])
        check(len(summary)==len(TRAINS)*4,'场次不符')
        board[i] = dict(targets=targets,score=list(aim.rank(summary)),entry=list(ENTRIES[i]))
        print(ENTRIES[i],board[i]['score'],flush=True)
    data.write(OUT/'scores.json',dict(id=tag,options=board))
    candidate = min(board.values(),key=lambda s:s['score'])
    table = data.read(late.OUT/'table.json',late.stamp())['model']
    candidate = dict(candidate,backup={str(y):table[f'1-{y}-all']['target'] for y in (21,22)})
    return nxt.freeze(OUT/'policy.json',tag,candidate)


@lru_cache(maxsize=1)
def model():
    return data.read(OUT/'policy.json',stamp())['model']


def start(side,lag):
    if lag:
        return aim.start(side,lag)
    return push.mirror(((0,H,*model()['entry']),),side)


def reinforce(v,lag):
    if len(v.seen)!=1 or v.tick!=v.seen[0][0]+w.DELAY:
        return None
    t,defender,form,x,y = v.seen[0]
    target = model()['targets'].get(aim.key(v.seen[0]))
    if not 27<=t<=73 or form!='base' or x not in (3,14) or not target or v.played!=start(x>8,lag):
        return None
    if lag:
        if defender!='skeleton-army' or t<64:
            return guard.old.reinforce(v,lag)
        dt,x,z = model()['backup'][str(y)]
        return attack.response(v,((dt,F,x,z),))
    return attack.response(v,((21,F,*target),))


if __name__=='__main__':
    train()
