"""Re-evaluate the frozen Cannon counter on the original and new enemy timings."""
from collections import Counter
from functools import lru_cache
from itertools import product
from pathlib import Path

from . import data, offline_air_draw as draw, offline_air_relay as relay, offline_air_relay_exam as exam
from . import offline_collect as pc, offline_next_wave as nxt, offline_lessons as lessons, waves as w
from .offline_options import C, I, H, E, S, L
from .offline_review import check

OUT = draw.OUT/'test'
EXTRA = ((100,304),(116,346),(128,388))
BASE = 1965000000


def stamp():
    return data.signature(Path(__file__),*(Path(m.__file__) for m in (draw,relay,exam,nxt,lessons,pc)),
                          draw.OUT/'policy.json',relay.OUT/'policy.json',exam.OUT/'verified.json',
                          relay.budget.OUT/'policy.json',relay.air.OUT/'policy.json')


@lru_cache(maxsize=1)
def timings():
    return data.read(draw.OUT/'policy.json',draw.stamp())['model']


def answer(v):
    """Ice Golem can reveal Skeletons, or leave them in the preview after the draw."""
    if (len(v.seen)==3 and len(v.played)==3 and v.played[1][1]==C and v.played[2][1]==I
            and v.next_card==S and {H,E,L}.issubset(v.hand) and v.tick==v.seen[-1][0]+w.DELAY
            and v.seen[0][1]=='balloon' and v.seen[1][1]=='ice-spirit'
            and nxt.identify(v.seen[-1])==('hog',v.seen[0][3]>=9)):
        p = draw.absolute(v,timings()['freeze'])
        if lessons.available(v,p):
            return p,relay.counter(v.tick,v.hand,v.mana,p,v.seen[0][3]>=9)
    return draw.respond(v,timings())


def fight(d,prior):
    pair = w.pair(d,prior)
    v = nxt.public(pair)
    p,late = answer(v)
    return dict(view=v,reply=p,late=late,pair=nxt.resolve(pair,p+late))


def fit(tag):
    scores = {}
    # Re-score all three commitments from the same original training receipts.
    # No third card is known when selecting the commitment.
    for path in sorted((relay.OUT/'train').glob('*.json.gz')):
        r = data.read(path,relay.stamp())['rows']
        view = w.Public(*data.tuples(r['view']))
        if relay.branch(view)!='30':
            continue
        for row in r['rows']:
            sc = scores.setdefault(row['mode'],Counter())
            for index,ref in enumerate(row['cases']):
                public = w.Public(*data.tuples(ref['view']))
                new = answer(public)
                if new != (data.tuples(ref['reply']),data.tuples(ref['late'])):
                    d = relay.incoming(w.Wave(*data.tuples(r['wave'])),public.seen[-1][0],index)
                    pair = fight(d,public.played)['pair']
                else:
                    pair = ref['pair']
                sc.update(groups=1,loss=sum(v['loss'] for v in pair),gain=sum(v['gain'] for v in pair))
    check(set(scores)==set(relay.MODES) and len({s['groups'] for s in scores.values()})==1,
          '没有完整重打训练分支')
    model = dict(exam.model())
    model['30'] = min(scores,key=lambda k:(scores[k]['loss'],-scores[k]['gain']))
    print(model,scores,flush=True)
    data.write(OUT/'scores.json',dict(id=tag,scores=scores))
    return nxt.freeze(OUT/'policy.json',tag,model)


@lru_cache(maxsize=1)
def policy():
    return data.read(OUT/'policy.json',stamp())['model']


def scenario(j,side,phase):
    if phase<3:
        return exam.scenario(j,side,phase)
    ice,at = EXTRA[phase-3]
    d,_ = exam.scenario(j,side,0)
    order = d.blue[3:4]+d.blue[:3]+d.blue[4:]
    return relay.air.scenario(order,side,BASE+(phase-3)*20000+j*100+side*10,ice),at


def tasks():
    for j,side,phase in product(range(120),pc.SIDES,range(6)):
        # Only the old direct-Cannon response changed. All six follow-ups of
        # the new hands are evaluated, including the unchanged branches.
        if phase<3:
            d,_ = scenario(j,side,phase)
            first = tuple(k for k in d.blue[:5] if k!=relay.M)
            if relay.air.branch(first,d.blue[5])!=(C,False):
                continue
        yield j,side,phase


def trial(task):
    j,side,phase = task
    d,at = scenario(*task)
    obs,v = relay.opening(d,side)
    now = v.played+relay.attack(v,policy())
    prior = v.played+relay.attack(v,exam.model())
    fast = v.played+relay.air.offense(v,side)
    ref = data.read(exam.OUT/f'{6*j+3*side+phase:04}.json.gz')['rows'] if phase<3 else None
    rows = []
    for n in range(len(relay.FOLLOW)):
        full = relay.incoming(d,at,n)
        active = fight(full,now)
        if ref is None:
            old = active if now==prior and answer(active['view'])==relay.after(
                active['view'],side) else relay.fight(full,prior,side)
            base = old if prior==fast else relay.fight(full,fast,side)
        else:
            old = ref['rows'][n]['current']
            base = ref['rows'][n]['base']
        rows.append(dict(wave=full,current=active,base=base,previous=old))
    return dict(wave=d,obs=obs,view=v,now=now,fast=fast,rows=rows,
                quiet=exam.quiet(d,v.played,now,fast,side))


def records(tag,jobs):
    done = set()
    for task,r in nxt.blocks(OUT/'exam',tasks(),tag,trial,jobs):
        check(task not in done, '重复题面')
        done.add(task)
        yield task,r,True
    oldtag = exam.stamp()
    for n,task in enumerate(exam.TASKS):
        if task not in done:
            r = data.read(exam.OUT/f'{n:04}.json.gz',oldtag)['rows']
            yield task,r,False


def audit(tag,jobs):
    totals,quiet = {},{}
    ids = set()
    misses = []
    for task,r,replayed in records(tag,jobs):
        j,side,phase = task
        d,at = scenario(*task)
        key = 'original' if phase<3 else 'extra'
        v = relay.audit_start(d,side,r)
        now = v.played+relay.attack(v,policy())
        fast = v.played+relay.air.offense(v,side)
        old = v.played+relay.attack(v,exam.model())
        check(now==data.tuples(r['now']) and fast==data.tuples(r['fast']) and
              max(now[-1][0],fast[-1][0])<at and len(r['rows'])==6,'进攻用了追击信息')
        if phase>=3:
            check(d.blue not in {relay.wave(j,side,0,s)[0].blue for s in pc.SIDES}
                  and at not in (*relay.TRAIN_AT,*(x[1] for x in draw.TRAIN),*(x[1] for x in relay.TEST)),
                  '牌序或时机与旧题重合')
        for n,q in enumerate(r['rows']):
            full = relay.incoming(d,at,n)
            check(data.tuples(q['wave'])==full and full.seed not in ids, '追击错位或重复')
            ids.add(full.seed)
            base = relay.audit_result(full,fast,side,q['base'])
            previous = q.get('previous',q['current'])
            before = relay.audit_result(full,old,side,previous)
            a = q['current']
            pub = w.Public(*data.tuples(a['view']))
            moves = data.tuples(a['reply']),data.tuples(a['late'])
            check(pub.seen==full.red and pub.played==now and answer(pub)==moves and len(a['pair'])==2,
                  '补防无法从可见手牌重建')
            all_moves = now+moves[0]+moves[1]
            check(sum(m[1]==H for m in all_moves)==1,'野猪出牌次数错误')
            hit = all(not s['loss'] and s['gain']>0 for s in a['pair'])
            if not hit:
                misses.append(full.seed)
            delta = Counter(groups=1,replayed=int(replayed),hit=int(hit),answered=int(bool(moves[0])),
                  previous_hit=before['hit'],fast_hit=base['hit'],late=int(bool(moves[1])),
                  cost=nxt.cost(all_moves),previous_cost=before['cost'],fast_cost=base['cost'],
                  damage=sum(s['gain'] for s in a['pair']),previous_damage=before['damage'],
                  fast_damage=base['damage'],loss=sum(s['loss'] for s in a['pair']),
                  previous_loss=before['loss'],fast_loss=base['loss'])
            for s,p,b in zip(a['pair'],previous['pair'],q['base']['pair'],strict=True):
                delta['more_than_previous']+=int(s['loss']>p['loss'])
                delta['more_than_fast']+=int(s['loss']>b['loss'])
                delta['less_than_fast']+=int(s['gain']<b['gain'])
                delta['less_than_previous']+=int(s['gain']<p['gain'])
            totals.setdefault(key,Counter()).update(delta)
        q = r['quiet']
        t,hand,_,mana = data.tuples(q['obs'])
        check(t==relay.SILENT and relay.counter(t,hand,mana,(),side)==data.tuples(q['extra'])
              and sum(m[1]==H for m in now+data.tuples(q['extra']))==1 and len(q['pair'])==2,
              '无追击时未完成反打')
        quiet.setdefault(key,Counter()).update(groups=1,waited=int(bool(q['extra'])),
            hit=int(all(s['gain']>0 and not s['loss'] for s in q['pair'])),
            damage=sum(s['gain'] for s in q['pair']),fast_damage=sum(s['gain'] for s in q['base']))
    check(all(totals[k]['groups']==4320 and quiet[k]['groups']==720 for k in ('original','extra')),
          '缺测')
    print(totals,quiet,'misses',len(misses),misses[:6],flush=True)
    data.write(OUT/'verified.json',dict(id=tag,policy=data.sha(OUT/'policy.json'),scores=totals,
                                       quiet=quiet,misses=misses))


def run(jobs=8):
    tag = stamp()
    fit(tag)
    audit(tag,jobs)


if __name__=='__main__':
    run()
