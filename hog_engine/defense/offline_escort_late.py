"""Late Skarmy: don't rely on a Log that has already travelled past the drop."""
from collections import Counter,defaultdict
from functools import lru_cache
from itertools import product
from pathlib import Path

from . import data, offline_angle_exam as exam, offline_escort_angles as aim
from . import offline_escort_guard as guard, offline_escort as attack, offline_escort_exam as old
from . import offline_next_wave as nxt, offline_collect as pc, waves as w
from .offline_options import F
from .offline_review import check

OUT = exam.OUT/'late'
BASE = 1983000000
TIMES = (64,68,70,71,72,73)
TARGETS = tuple(product((21,22,24,26), range(1,6),range(18,25)))
TASKS = tuple(product((0,1),pc.SIDES,(21,22),TIMES))


def stamp():
    return data.signature(Path(__file__),*(Path(m.__file__) for m in
        (exam,aim,guard,attack,old,pc,nxt)),aim.OUT/'policy.json',guard.OUT/'policy.json')


def sample(task):
    lead,side,y,t = task
    mana,order = old.HANDS[int(not lead)]
    seed = BASE+lead*10000+side*1000+y*10+TIMES.index(t)
    d = attack.wave(order,side,seed,mana,'skeleton-army',t,y)
    prefix = aim.start(side,26 if lead else 0)
    cases = w.pair(d,prefix)
    v = nxt.public(cases)
    rows = []
    for dt,x,z in TARGETS:
        p = attack.response(v,((dt,F,x,z),))
        check(p,'火球费用或落点不合法')
        pair = nxt.resolve(cases,p)
        rows.append([(s['loss'],attack.hit_count(s['gain']),s['gain']) for s in pair])
    return dict(view=v,rows=rows)


def fit(jobs=6):
    tag = stamp()
    groups = defaultdict(lambda:defaultdict(list))
    for task,r in nxt.blocks(OUT/'train',TASKS,tag,sample,jobs):
        lead,side,y,t = task
        v = w.Public(*data.tuples(r['view']))
        check(v.seen==((t,'skeleton-army','base',14 if side else 3,y),)
              and v.played==aim.start(side,26 if lead else 0),'训练预览错位')
        for target,pair in zip(TARGETS,r['rows'],strict=True):
            check(len(pair)==2,'训练缺席')
            for scope in ['all', 'near' if t<=70 else 'far',str(t)]:
                groups[f'{lead}-{y}-{scope}'][target].extend(pair)
    board = {}
    for key,rows in groups.items():
        choice = min(rows,key=lambda a:(aim.rank(rows[a]),a[0],abs(a[1]-3),a[2]))
        board[key] = dict(target=list(choice),score=list(aim.rank(rows[choice])))
        print(key,choice,board[key]['score'],flush=True)
    nxt.freeze(OUT/'table.json',tag,board)


if __name__=='__main__':
    fit()
