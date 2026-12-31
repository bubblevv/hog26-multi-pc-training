"""Matched regression and unseen timings. Separate the public simulation from the graded deal."""
from collections import Counter,defaultdict
from itertools import product
from pathlib import Path

from . import data, offline_barrel_plan as plan, offline_ice_retest as prior
from . import offline_ice_hog as ice, offline_next_wave as nxt, waves as w
from .offline_options import C,E,F,H,I,L,M,S
from .offline_review import check

BASE = 2007000000
OUT = plan.OUT/'test'
DELAYS = (63,91,135,189)
ORDERS = ((S,C,M,E,I,L,F,H),(C,S,M,E,H,I,F,L),(M,S,C,E,L,H,I,F))
TASKS = prior.TASKS+tuple(product((3,),ice.LANES,ice.SIDES,(16,18,22),(3300,4200,6020),range(3)))
NAMES = (*prior.NAMES,'new')
# Keep all hands at one position in a single worker for synthetic rollout reuse.
BLOCKS = tuple(dict.fromkeys(t[:4] for t in TASKS))


def stamp():
    return data.signature(Path(__file__),Path(prior.__file__),Path(plan.__file__),
                          Path(prior.exam.__file__),Path(nxt.__file__),Path(ice.__file__),
                          Path(ice.lessons.__file__),prior.OUT/'verified.json',plan.fit.OUT/'pool.json')


def tasks(block):
    return (t for t in TASKS if t[:4]==block)


def deal(task):
    b,x,side,gap,mana,j = task
    if b!=3:
        return prior.deal(task)
    return ice.deal(BASE+TASKS.index(task)*100,ORDERS[j],x,gap,side,mana)


def attacks(task,d):
    if task[0]!=3:
        yield from prior.attacks(task,d)
        return
    for z,(t,key,other) in enumerate(product(DELAYS,nxt.BARRELS,ice.SIDES)):
        yield nxt.append(d._replace(seed=d.seed+z+1),key,task[2]^other,task[3]+t)


def play(task):
    d = deal(task)
    pair = w.pair(d,())
    v = nxt.public(pair)
    p = plan.first(v)
    alone = nxt.resolve(pair,p)
    rows = []
    for wave in attacks(task,d):
        pair = w.pair(wave,p)
        obs = nxt.public(pair)
        q,estimates = plan.trace(obs)
        r = plan.old.defend(obs)
        s = plan.old.fit.defend(obs)
        outcomes = {move:nxt.resolve(pair,move) for move in dict.fromkeys((q,r,s))}
        rows.append(dict(wave=wave,view=obs,move=q,estimates=estimates,pair=outcomes[q],
                         old=r,prev=outcomes[r],reserve=s,first_trial=outcomes[s]))
    return dict(task=task,wave=d,view=v,start=p,alone=alone,rows=rows)


def sample(block):
    return [play(task) for task in tasks(block)]


def archive(task):
    idx = prior.TASKS.index(task)
    r = data.read(prior.OUT/'parts'/f'{idx:04}.json.gz',prior.stamp())
    check(data.tuples(r['task'])==task,'原题位置变化')
    return r['rows']


def inspect(task,doc):
    v = w.Public(*data.tuples(doc['view']))
    d = deal(task)
    p = plan.first(v)
    check(data.tuples(doc['task'])==task and data.tuples(doc['wave'])==d and v.seen==d.red
          and v.hand==d.blue[:4] and v.next_card==d.blue[4] and not v.units and not v.towers
          and not v.played and p==data.tuples(doc['start']) and len(p)==1
          and len(doc['alone'])==2 and not any(r['loss'] for r in doc['alone']),'无追击对照不符')
    if task[0]!=3:
        old = archive(task)
        check(old['alone']==doc['alone'] and old['opening']==doc['view'],'首手与存档不同')
    for z,(wave,r) in enumerate(zip(attacks(task,d),doc['rows'],strict=True)):
        obs = w.Public(*data.tuples(r['view']))
        q = data.tuples(r['move'])
        old_move = plan.old.defend(obs)
        reserve = plan.old.fit.defend(obs)
        check(obs.seen==wave.red and not obs.units and not obs.towers and obs.played==p
              and obs.tick==wave.red[-1][0]+w.DELAY and data.tuples(r['wave'])==wave
              and p[0][0]<wave.red[-1][0] and data.tuples(r['old'])==old_move
              and reserve==data.tuples(r['reserve']) and len(r['pair'])==len(r['prev'])==len(r['first_trial'])==2,
              '接桶局面、回执或可见动作不符')
        plan.verify(obs,q,r['estimates'])
        if task[0]!=3:
            old_line = old['rows'][z]['lines'][0]
            check(old_line['view']==r['view'] and old_line['pair']==r['prev']
                  and old_line['move']==r['old'],'前轮回执不一致')
        if q==old_move:
            check(r['pair']==r['prev'],'同动作结算不一致')
        s = prior.exam.exam.score(p+q,p+old_move,r['pair'],r['prev'])
        before = [a['loss'] for a in r['prev']]
        loss = [a['loss'] for a in r['pair']]
        s.update(changed=int(q!=old_move),gained=int(s['zero'] and not s['before']),
                 dropped=int(s['before'] and not s['zero']),reserve=int(not any(a['loss'] for a in r['first_trial'])),
                 reserve_loss=sum(a['loss'] for a in r['first_trial']),calls=len(r['estimates']),
                 forecast_error=int(bool(r['estimates']) and r['estimates'][0]!=before))
        yield z,wave,s,loss,before


def run(jobs=6):
    tag = stamp()
    check(not set(DELAYS).intersection((*prior.DELAYS,*prior.exam.DELAYS,*prior.relay.TIMES,
          *plan.fit.TIMES,*(t for window in plan.old.WINDOWS for t in window))),'新时机已出现')
    check(not set(ORDERS).intersection(prior.deal(t).blue for t in prior.TASKS),'新牌序与原题重复')
    scores,misses,seeds = defaultdict(Counter),[],set()
    for block,docs in nxt.blocks(OUT/'parts',BLOCKS,tag,sample,jobs):
        for t,doc in zip(tasks(block),docs,strict=True):
            b,x,side,gap,mana,j = t
            for z,d,s,loss,before in inspect(t,doc):
                check(d.seed not in seeds and d.seed!=plan.BASE,'种子重复')
                seeds.add(d.seed)
                kind = ('center-same','center-other','offset-same','offset-other')[z%4]
                for group in ('',f'/mana{mana}',f'/queue{j}',f'/lane{x}',f'/delay{d.red[-1][0]-gap}',
                              '/'+kind,f'/mana{mana}/'+kind):
                    scores[NAMES[b]+group].update(s)
                if any(loss):
                    misses.append(dict(seed=d.seed,task=t,z=z,loss=loss,before=before))
    check(len(seeds)==6912,'缺少追击题目')
    for name in NAMES:
        print(name,dict(scores[name]),flush=True)
    data.write(OUT/'verified.json',dict(id=tag,planner=plan.stamp(),scores=scores,misses=misses))


if __name__=='__main__':
    run()
