"""Train Hog escort and the Barrel response together, using only the PC simulator."""
from collections import Counter, defaultdict
from functools import lru_cache
from itertools import permutations, product
from pathlib import Path

from . import data, offline_bucket_draw as draw, offline_escort_exam as old
from . import offline_escort as escort, offline_next_wave as nxt, offline_lessons as lessons
from . import offline_push as push, offline_collect as pc, waves as w
from .offline_options import L, I, H, F, E, S
from .offline_review import check

OUT = draw.OUT/'paired'
BASE = 1979000000
TRAIN = (124, 151, 169, 211, 247)
DROPS = (*product(escort.DEFENSES, escort.DROPS), ('none', (0, 0)))
TASKS = tuple(product(range(len(old.HANDS)), range(2), pc.SIDES, range(len(DROPS))))


def stamp():
    return data.signature(Path(__file__), *(Path(m.__file__) for m in
        (draw, old, escort, nxt, lessons, push, pc, old.relay, old.relay.budget)),
        escort.OUT/'policy.json', draw.OUT/'policy.json', old.relay.budget.OUT/'policy.json')


def deal(task, drops=DROPS, base=BASE, rotation=5):
    i, j, side, n = task
    mana, cards = old.HANDS[i]
    head = tuple(permutations(cards[:4]))[rotation+j]
    blue = head+cards[4:6]+(cards[6:][::-1] if j else cards[6:])
    key, (at, y) = drops[n]
    seed = base+i*100000+j*20000+side*10000+n*100
    if key == 'none':
        return w.Wave(seed, blue, mana, ())
    return escort.wave(blue, side, seed, mana, key, at, y+2*(key=='barbarians'))


def bucket(d, side, at, n, k):
    topic, other = old.BUCKETS[k]
    return nxt.append(d._replace(seed=d.seed+n*4+k+1), topic, side^other, at)


def opening(d, side, lag):
    first = escort.opening(side, lag)
    if not d.red:
        return None, first, None
    pair = w.pair(d, first)
    observed = nxt.public(pair)
    moves = old.reinforce(observed, lag)
    return observed, first+moves, nxt.resolve(pair, moves)


def feature(hand, preview, mana):
    if old.commit(hand, preview, mana) is None:
        return None
    return ''.join(map(str, sorted(hand)))+f'/{preview}/{mana}'


@lru_cache(maxsize=1)
def draws():
    return data.tuples(data.read(draw.OUT/'policy.json', draw.stamp())['model']['plans'])


def alternatives(v):
    if not v.seen or v.tick != v.seen[-1][0]+w.DELAY:
        return
    target = nxt.identify(v.seen[-1])
    if not target or target[0] not in nxt.BARRELS:
        return
    key, side = target
    t = v.seen[-1][0]
    yield 'base', old.defend(v)
    if key == 'offset' and L in v.hand and I in v.hand and not {S,E}.intersection(v.hand):
        # Clear troops crossing the bridge as well as the offset Barrel.
        for dt in range(45,56,2):
            p = push.mirror(((t+dt,L,2,2),), side)
            if lessons.available(v,p):
                yield 'log'+str(dt), p
    if key == 'barrel' and L not in v.hand and S == v.next_card and I in v.hand:
        for i,raw in enumerate(draws()):
            p = push.mirror(tuple((t+dt,k,x,y) for dt,k,x,y in raw), side)
            if lessons.available(v,p):
                yield 'cycle'+str(i), p


def branch(v):
    key, side = nxt.identify(v.seen[-1])
    same = (v.played[0][2]>=9)==side
    return key+str(int(same))+'-'+''.join(map(str,sorted(v.hand)))+str(v.next_card)


def train_one(task):
    i, j, side, n = task
    d = deal(task)
    rows = []
    for lag in (0, old.model()['delay']):
        view,plan,isolated = opening(d,side,lag)
        trials = []
        for a,at in enumerate(TRAIN):
            for k in range(len(old.BUCKETS)):
                wave = bucket(d,side,at,a,k)
                cases = w.pair(wave,plan)
                v = nxt.public(cases)
                values = {}
                for name,p in alternatives(v):
                    if p not in values:
                        values[p] = nxt.resolve(cases,p)
                trials.append((v, [(p,r) for p,r in values.items()]))
        rows.append(dict(lag=lag,view=view,plan=plan,isolated=isolated,trials=trials))
    return dict(wave=d,rows=rows)


def check_first(d,side,lag,r):
    first = escort.opening(side,lag)
    plan = data.tuples(r['plan'])
    check(r['lag']==lag and plan[:len(first)]==first,'先手错误')
    if d.red:
        v = w.Public(*data.tuples(r['view']))
        check(first[-1][0]<d.red[0][0] and v.played==first and v.seen==d.red
              and first+old.reinforce(v,lag)==plan,'拦猪应对不匹配')
        check(len(r['isolated'])==2,'缺少单波结算')
    else:
        check(plan==first and r['view'] is None and r['isolated'] is None,'无拦截误判')
    return plan


def options(v,values):
    table = {data.tuples(p):pair for p,pair in values}
    offered = dict(alternatives(v))
    check(set(table)==set(offered.values()) and all(len(q)==2 for q in table.values()),'缺少训练对照')
    return {name:(p,table[p]) for name,p in offered.items()}


def report(p,pair):
    loss = [s['loss'] for s in pair]
    return Counter(groups=1,zero=int(max(loss)==0),loss=sum(loss),answered=int(bool(p)),
                   cost=nxt.cost(p),damage=sum(s['gain'] for s in pair))


def rank(score):
    return (-score['zero'],score['loss'],-score['answered'],score['cost'],-score['damage'])


def fit(jobs=8):
    tag = stamp()
    totals = defaultdict(lambda:defaultdict(Counter))
    records = []
    for task, r in nxt.blocks(OUT/'train', TASKS, tag, train_one, jobs):
        i,j,side,n = task
        d = deal(task)
        check(data.tuples(r['wave'])==d and d.blue!=old.setup(task).blue,'训练题面不符')
        start = feature(d.blue[:4],d.blue[4],d.mana)
        for lag,row in zip((0,old.model()['delay']),r['rows'],strict=True):
            plan = check_first(d,side,lag,row)
            hits = [] if not d.red else [escort.hit_count(s['gain']) for s in row['isolated']]
            tests = []
            for z,(raw,values) in enumerate(row['trials']):
                a,k = divmod(z,4)
                wave = bucket(d,side,TRAIN[a],a,k)
                v = w.Public(*data.tuples(raw))
                check(v.seen==wave.red and v.played==plan and plan[-1][0]<TRAIN[a],'提前看到飞桶')
                key = branch(v)
                choices = options(v,values)
                # A learned alternative falls back to the ordinary defense when
                # the live hand or elixir cannot pay for it. Include those cases.
                names = ['base', *('cycle'+str(n) for n in range(len(draws())))]
                names.extend('log'+str(dt) for dt in range(45,56,2))
                for name in names:
                    p,pair = choices.get(name,choices['base'])
                    totals[key][name].update(report(p,pair))
                tests.append((key,choices))
            check(len(tests)==len(TRAIN)*4,'漏测接桶')
            records.append((start,lag,plan,hits,tests))
    responses = {}
    for key,table in totals.items():
        complete = [name for name,s in table.items() if s['groups']==table['base']['groups']]
        responses[key] = min(complete,key=lambda name:rank(table[name]))
    board = defaultdict(lambda:defaultdict(Counter))
    for start,lag,plan,hits,tests in records:
        s = board[start][str(lag)]
        if hits:
            s.update(isolated=1,hog_both=int(min(hits)>0),hog_hits=sum(hits))
        for key,choices in tests:
            p,pair = choices.get(responses[key],choices['base'])
            turn = report(p,pair)
            turn.update(cost=nxt.cost(plan))
            s.update(turn)
    def score(s):
        return -s['zero'],s['loss'],-s['hog_both'],-s['hog_hits'],-s['damage'],s['cost']
    opening_lags = {k:int(min(group,key=lambda lag:score(group[lag]))) for k,group in board.items()}
    data.write(OUT/'scores.json',dict(id=tag,branches=totals,starts=board))
    print('training',dict(board),flush=True)
    policy = dict(opening=opening_lags,answers={k:v for k,v in responses.items() if v!='base'})
    print(policy,flush=True)
    return nxt.freeze(OUT/'policy.json', tag, policy)


@lru_cache(maxsize=1)
def policy():
    return data.read(OUT/'policy.json',stamp())['model']


def commit(hand,preview,mana):
    return policy()['opening'].get(feature(hand,preview,mana))


def defend(v):
    available = dict(alternatives(v))
    if not available:
        return None
    return available.get(policy()['answers'].get(branch(v)),available['base'])


if __name__=='__main__':
    fit()
