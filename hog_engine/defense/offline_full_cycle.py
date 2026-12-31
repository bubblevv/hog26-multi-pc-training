"""Fit last-card Skeletons after Cannon and audit all five opening threats."""
from collections import Counter
from functools import lru_cache
from itertools import product
from pathlib import Path
import random

from . import data, offline_collect as pc, offline_exam as exam, offline_options as op
from . import offline_delay_exam as delay_exam, offline_policy as policy, offline_refit as refit
from . import offline_refills as player, offline_refill_exam as prev, offline_royal_cycle as cycle
from . import offline_next_wave as nxt, offline_review as review, waves as w
from .offline_options import L,I,C,E,S
from .offline_review import check

OUT = cycle.OUT/'last'
BASE = 1976000000
FRESH = 1977000000


def stamp():
    return data.signature(Path(__file__),*(Path(m.__file__) for m in
        (pc,exam,op,delay_exam,policy,refit,player,prev,cycle,nxt,review)),cycle.OUT/'policy.json',
        cycle.delay.OUT/'verified.json',player.OLD,player.OUT/'policy.json')


def candidates():
    for (x,y),t,u in product(((3,7),(4,7),(4,9),(5,8),(6,9),(7,10)),(42,46,52),(82,85,89,93,97)):
        yield ((21,L,3,10),(22,I,3,14),(t,C,x,y),(62,E,3,11),(u,S,3,14))


def sample(task):
    side,i = task
    d = op.wave('royal',side,w.deal(BASE+i,(0,2,6,7))[:4]+(1,3,5,4),BASE+2*i+side)
    pair = w.pair(d,())
    scores = []
    for raw in candidates():
        p = op.mirror(raw) if side else raw
        scores.append([[pc.play(c,route) for c in pair] for route in (p,p[:-1])])
    return dict(wave=d,scores=scores)


def fit(jobs):
    model = data.read(cycle.OUT/'policy.json',cycle.stamp())['model']
    ok = Counter()
    for (side,i),r in nxt.blocks(OUT/'train',product(pc.SIDES,range(3)),stamp(),sample,jobs):
        for raw,(pair,base) in zip(candidates(),r['scores'],strict=True):
            if len(pair)==len(base)==2 and not max(pair) and min(base)>0:
                ok[raw]+=1
    safe = {p for p,n in ok.items() if n==6}
    check(safe,'没有两路都能通过的末位骷髅兵')
    def rank(p):
        steady = sum(other[:-1]==p[:-1] for other in safe)
        return -steady,abs(p[-1][0]-85),p
    best = min(safe,key=rank)
    print('last Skeletons',len(safe),best,flush=True)
    for side in pc.SIDES:
        p = list(map(list,op.mirror(best) if side else best))
        root = model['royal'][side]['02671']
        sixth = root[1]['3']
        check(root[0]+sixth[0]==p[:2] and set(sixth[1])=={'4','5'},'未亮出第七张时改变了动作')
        # After two refills, play Cannon. At the third refill the eighth
        # card must actually appear in the preview before we commit it.
        sixth[1]['5'] = [p[2:3],{'4':[p[3:],{}]}]
    return nxt.freeze(OUT/'policy.json',stamp(),model)


@lru_cache(maxsize=1)
def models():
    return data.read(OUT/'policy.json',stamp())['model'],prev.models()[1]


def respond(public):
    return player.respond(*models(),public)


def deals(task):
    for d in exam.deals(*task):
        yield d
        seed = FRESH+d.seed-exam.BASE
        head = list(d.blue[:4])
        seen = {d.blue[:4]}
        for prior in (prev.FRESH,delay_exam.FRESH):
            value = list(d.blue[:4])
            random.Random((prior+d.seed-exam.BASE)//100).shuffle(value)
            if tuple(value)==d.blue[:4]:
                value.reverse()
            seen.add(tuple(value))
        rng = random.Random(seed//100)
        while tuple(head) in seen:
            rng.shuffle(head)
        yield d._replace(seed=seed,blue=tuple(head)+d.blue[4:])


def trial(task):
    model,old = models()
    rows = []
    for d in deals(task):
        seats = []
        for c in w.pair(d,()):
            a = policy.respond(old,c.public)
            b = respond(c.public)
            before = exam.execute(c,a)
            after = exam.execute(c,b) if b!=a else before
            seats.append((before,after))
        results = []
        for u,v in zip(*seats,strict=True):
            check(all(u[k]==v[k] for k in ('plan','views','cost')),'换边动作或预览不同')
            results.append(dict(u,loss=[u['loss'],v['loss']]))
        rows.append(dict(wave=d,results=results))
    return rows


def run(jobs=8):
    fit(jobs)
    tag = stamp()
    model,old = models()
    ref = data.read(prev.OUT/'verified.json',prev.stamp())
    ids,rows,counts,misses = set(),{}, {}, []
    improved = []
    for task,part in nxt.blocks(OUT/'exam',prev.TASKS,tag,trial,jobs):
        topic,index,side = task
        original = data.read(prev.OUT/'exam'/f'{prev.TASKS.index(task):04}.json.gz',ref['id'])
        previous = {r['wave'][0]:r for r in original['rows']}
        for d,row in zip(deals(task),part,strict=True):
            check(data.tuples(row['wave'])==d and d.seed not in ids,'重复题面或来牌不同')
            ids.add(d.seed)
            split = 'fresh' if d.seed>=FRESH else 'paired'
            a,b = row['results']
            if split=='paired':
                check(previous[d.seed]['results'][0]==a,'第四轮对照出错')
            review.check_result(old,d,7,a)
            used = prev.audit(d,b,model,old)
            check(policy.safe((b['plan'],b['loss']),(a['plan'],a['loss'])),'单席退步或无益加费')
            counts.setdefault((topic,split),Counter()).update(last=int(used),
                 last_cannon=int(used and d.blue[-1]==C),last_skeletons=int(used and d.blue[-1]==S),
                 changed=int(a['plan']!=b['plan']))
            if max(b['loss']):
                misses.append(d.seed)
            if split=='paired' and a['loss']!=b['loss']:
                improved.append(dict(topic=topic,last=used,**row))
            rows.setdefault((topic,split),[]).append(row)
    scores = {}
    for split in ('paired','fresh'):
        batch = []
        for topic in op.TOPICS:
            group = rows[topic,split]
            check(len(group)==3360,'缺少起手或翻牌')
            scores.setdefault(topic,{})[split] = dict(refit.summary(group),**counts[topic,split])
            batch.extend(group)
        scores[split] = refit.summary(batch)
        print(split,scores[split],flush=True)
    check(len(ids)==33600 and scores['paired']['old']==ref['paired']['old'],'起点或数量不符')
    data.write(OUT/'improved.json.gz',dict(id=tag,rows=improved))
    data.write(OUT/'verified.json',dict(id=tag,models=[data.sha(player.OLD),data.sha(OUT/'policy.json')],
                                      scores=scores,misses=misses))


if __name__=='__main__':
    run()
