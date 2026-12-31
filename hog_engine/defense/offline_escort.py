"""A blind Hog+Log commitment vs waiting for the actual defender on local PC.

Learn from several mixed defender timings and never send the follow-up to
the commitment selector. Spells alone cannot pass a Hog connection check.
"""
from collections import defaultdict
from itertools import product
from pathlib import Path
import json

from . import data, offline_collect as pc, offline_lessons as lessons, offline_next_wave as nxt
from . import offline_options as op, offline_push as push, waves as w
from .offline_options import H,L,F,S,E,M,I,C
from .offline_review import check

OUT = lessons.OUT/'escort'
BASE = 1972000000
DEFENSES = ('skeleton-army','barbarians')
DROPS = ((29,21),(35,22),(48,21),(56,22),(63,21),(68,22))
OPEN = (0,10,14,18,22,26)
STANDARD = (H,L,F,S,E,I,C,M)
SPARK = (H,L,F,E,S,M,I,C)


def stamp():
    return data.signature(Path(__file__),*(Path(m.__file__) for m in (pc,lessons,nxt,op,push)))


def wave(order,side,seed,mana,key,at,y):
    return w.Wave(seed,order,mana,((at,key,'base',14 if side else 3,y),))


def opening(side,lag):
    p = ((0,H,1,14),)
    return push.mirror(p+(((lag,L,3,14),) if lag else ()),side)


def candidates(key,lag):
    yield ()
    if not lag:
        for t in (21,25,30,36):
            yield ((t,L,3,14),)
    if not lag or key=='barbarians':
        for t,y in product((21,25,29,34,39,46),range(19,26)):
            yield ((t,F,3,y),)


def response(view,p):
    at,key,_,x,y = view.seen[-1]
    plan = push.mirror(tuple((at+t,k,u,v) for t,k,u,v in p),x>8)
    if not lessons.available(view,plan):
        return None
    return plan


def sample(task):
    key,side,n,lag = task
    at,y = DROPS[n]
    if key=='barbarians':
        y+=2
    seed = BASE+DEFENSES.index(key)*10000+n*100+side
    d = wave(STANDARD,side,seed,10000,key,at,y)
    prefix = opening(side,lag)
    cases = w.pair(d,prefix)
    v = nxt.public(cases)
    rows = []
    for raw in candidates(key,lag):
        p = response(v,raw)
        if p is not None:
            rows.append((raw,nxt.resolve(cases,p)))
    return dict(wave=d,view=v,rows=rows)


def hit_count(gain):
    # The only friendly troop in this isolated first wave is a Hog.
    values = [n for n in range(10) if gain-507*n in (0,56,253,309)]
    check(len(values)==1,'单波伤害来源无法分离')
    return values[0]


def branch(key,tick):
    return key+('-early' if tick<=42 else '-late')


def train(jobs=6):
    tag = stamp()
    table = defaultdict(lambda:defaultdict(list))
    tasks = product(DEFENSES,pc.SIDES,range(len(DROPS)),OPEN)
    for (key,side,n,lag),r in nxt.blocks(OUT/'train',tasks,tag,sample,jobs):
        view = w.Public(*data.tuples(r['view']))
        at,y = DROPS[n]
        check(view.played==opening(side,lag) and view.tick==at+w.DELAY and
              view.seen==((at,key,'base',14 if side else 3,y+2*(key=='barbarians')),),
              '训练使用了其他来牌')
        for raw,values in r['rows']:
            p = data.tuples(raw)
            check(response(view,p) is not None and len(values)==2,'训练动作无效')
            table[lag,branch(key,at)][p].extend((s['loss'],hit_count(s['gain']),s['gain']) for s in values)
    models = {}
    rank = {}
    for lag in OPEN:
        board = {}
        all_scores = []
        for (t,k),options in sorted(table.items()):
            if t!=lag:
                continue
            available = {p:s for p,s in options.items() if len(s)==(8 if k.endswith('-early') else 16)}
            def score(p):
                s = available[p]
                return (sum(x>0 for x,_,_ in s),sum(x for x,_,_ in s),sum(n==0 for _,n,_ in s),
                        -sum(n for _,n,_ in s),nxt.cost(p),-sum(g for _,_,g in s),p)
            choices = sorted(available,key=score)
            board[k] = choices[0]
            all_scores.extend(available[choices[0]])
        check(len(board)==4 and len(all_scores)==48,'缺少训练分支')
        models[str(lag)] = board
        rank[lag]=(sum(x>0 for x,_,_ in all_scores),sum(x for x,_,_ in all_scores),
                   sum(n==0 for _,n,_ in all_scores),-sum(n for _,n,_ in all_scores),lag)
        print(lag,rank[lag],board,flush=True)
    preferred = min(OPEN[1:],key=rank.get)
    data.write(OUT/'scores.json',dict(id=tag,scores=rank))
    model = dict(delay=preferred,plans={str(t):models[str(t)] for t in (0,preferred)})
    return nxt.freeze(OUT/'policy.json',tag,json.loads(json.dumps(model)))


if __name__=='__main__':
    train()
